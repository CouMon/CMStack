import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from cmstack.project import assemble_project
from cmstack_official.notify import router
from cmstack_official.notify.models import Delivery
from cmstack_official.tasks.models import Job
from cmstack_official.tasks.queue import enqueue, timestamp, transaction
from fastapi.testclient import TestClient
from sqlalchemy import select

from .conftest import sign_in

NOTIFY = "/api/v1/automation/notify"
JOBS = "/api/v1/automation/tasks/jobs"


def channel(client, name):
    response = client.post(f"{NOTIFY}/channels", json={
        "name": name, "adapter": "webhook", "url_reference": "LOCAL_WEBHOOK_URL", "enabled": True,
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
def notification(automation, monkeypatch):
    client, _, _ = automation
    monkeypatch.setenv("CM_NOTIFY_EXTERNAL_ENABLED", "1")
    return {
        "channel_id": channel(client, "Primary"), "title": "Notice", "body": "Test",
        "idempotency_key": "shared",
    }


def test_send_is_independent_of_task_keys_and_scoped_to_owner(automation, notification):
    client, engine, _ = automation
    task = {"handler": "tasks.echo", "idempotency_key": "notify:shared"}
    original = client.post(JOBS, json=task)
    assert original.status_code == 201
    sent = client.post(f"{NOTIFY}/send", json=notification)
    assert sent.status_code == 202, sent.text
    assert sent.json()["job_id"] != original.json()["id"]
    assert client.post(JOBS, json=task).json()["id"] == original.json()["id"]
    assert client.post(f"{NOTIFY}/send", json=notification).json() == sent.json()
    for change in ({"title": "New"}, {"body": "New"}, {"channel_id": channel(client, "Other")}):
        conflict = client.post(f"{NOTIFY}/send", json=notification | change)
        assert conflict.status_code == 409 and conflict.json()["code"] == "idempotency_conflict"

    sign_in(client, "other")
    other = client.post(f"{NOTIFY}/send", json=notification)
    assert other.status_code == 202 and other.json()["id"] != sent.json()["id"]
    with transaction(engine) as db:
        jobs = db.scalars(select(Job).where(Job.handler == "notify.deliver")).all()
        assert {job.id for job in jobs} == {sent.json()["job_id"], other.json()["job_id"]}
        assert all(job.idempotency_key is None for job in jobs)


def test_send_reuses_legacy_delivery_and_linked_job(automation, notification):
    client, engine, _ = automation
    identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, "owner:shared"))
    with transaction(engine) as db:
        job = enqueue(db, owner_id="owner", handler="notify.deliver",
                      payload={"delivery_id": identifier}, idempotency_key="notify:shared")
        job.status = "cancelled"
        db.add(Delivery(id=identifier, owner_id="owner", job_id=job.id, created_at=timestamp(),
                        channel_id=notification["channel_id"], title="Notice", body="Test"))
    replay = client.post(f"{NOTIFY}/send", json=notification)
    assert replay.status_code == 202, replay.text
    assert replay.json()["id"] == identifier and replay.json()["job_id"] == job.id
    assert replay.json()["status"] == "cancelled"
    assert client.post(f"{NOTIFY}/send", json=notification | {"body": "New"}).status_code == 409
    with transaction(engine) as db:
        assert db.scalars(select(Job.id)).one() == job.id
        assert db.scalars(select(Delivery.id)).one() == identifier


@pytest.mark.parametrize("changed", [False, True])
def test_competing_sends_leave_one_delivery_and_no_orphan_job(
    automation, notification, monkeypatch, changed,
):
    client, engine, _ = automation
    # Separate app instances have independent SQLite writer gates. Force both requests
    # past the initial lookup before either transaction inserts its job.
    ready = Barrier(2, timeout=10)

    def concurrent_enqueue(*args, **kwargs):
        ready.wait()
        return enqueue(*args, **kwargs)

    monkeypatch.setattr(router, "enqueue", concurrent_enqueue)
    second = notification | {"body": "Changed"} if changed else notification
    with TestClient(assemble_project()) as peer, ThreadPoolExecutor(max_workers=2) as pool:
        peer.cookies.update(client.cookies)
        peer.headers.update(client.headers)
        futures = [pool.submit(app.post, f"{NOTIFY}/send", json=body)
                   for app, body in ((client, notification), (peer, second))]
        responses = [future.result() for future in futures]
    accepted, replay = sorted(responses, key=lambda response: response.status_code)
    assert accepted.status_code == 202, accepted.text
    if changed:
        assert replay.status_code == 409 and replay.json()["code"] == "idempotency_conflict"
    else:
        assert replay.status_code == 202 and replay.json() == accepted.json()
    with transaction(engine) as db:
        delivery = db.scalars(select(Delivery)).one()
        job = db.scalars(select(Job)).one()
        assert delivery.id == accepted.json()["id"] == job.payload["delivery_id"]
        assert delivery.job_id == job.id == accepted.json()["job_id"]
        assert delivery.body == (notification, second)[responses.index(accepted)]["body"]
