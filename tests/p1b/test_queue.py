import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from cmstack.auth.models import User
from cmstack_official.tasks.models import Job, Schedule
from cmstack_official.tasks.queue import (
    cancel,
    claim,
    dispatch_schedules,
    enqueue,
    finish,
    renew,
    transaction,
)
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(params=["sqlite", "postgresql"])
def queue_engine(request, tmp_path):
    if request.param == "postgresql":
        url = os.getenv("CM_P1B_POSTGRES_URL")
        if not url:
            pytest.skip("Dedicated P1-B PostgreSQL unavailable; not certified")
        if not url.split("?")[0].endswith("/cmstack_p1b_test"):
            pytest.fail("Only dedicated cmstack_p1b_test is allowed")
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP SCHEMA public CASCADE")
            connection.exec_driver_sql("CREATE SCHEMA public")
    else:
        engine = create_engine("sqlite:///" + str(tmp_path / "queue.db"),
                               connect_args={"timeout": 10, "check_same_thread": False})

        @event.listens_for(engine, "connect")
        def configure(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA synchronous=FULL")

    paths = [ROOT / "packages/cmstack/src/cmstack/templates/0001_auth.py.txt",
             ROOT / "packages/modules/tasks/src/cmstack_official/tasks/assets/migrations/p1b_tasks_001.py"]
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            for path in paths:
                namespace = {"__name__": "migration"}
                exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)
                namespace["upgrade"]()
    with transaction(engine) as db:
        db.add(User(id="owner", username="owner", password_hash="test-only", role="admin"))
        db.add(User(id="other", username="other", password_hash="test-only", role="user"))
    yield engine
    engine.dispose()


def add(engine, **kwargs):
    with transaction(engine) as db:
        return enqueue(db, owner_id="owner", handler="tasks.echo", payload={"value": 1}, **kwargs).id


def test_concurrent_claims_are_unique_and_fenced(queue_engine):
    engine = queue_engine
    expected = {add(engine, available_at=0) for _ in range(24)}

    def take(index):
        result = []
        while job := claim(engine, str(index), now=1000):
            result.append(job)
        return result

    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [job for group in pool.map(take, range(6)) for job in group]
    assert len(jobs) == 24
    assert {job.id for job in jobs} == expected
    assert all(finish(engine, job, result={"ok": True}, now=2000) for job in jobs)
    assert not finish(engine, jobs[0], result={"duplicate": True}, now=2001)


def test_concurrent_producers_converge_on_idempotency_key(queue_engine):
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: add(queue_engine, idempotency_key="concurrent"), range(12)))
    assert len(set(ids)) == 1
    with transaction(queue_engine) as db:
        assert len(db.scalars(select(Job)).all()) == 1


def test_priority_delay_idempotency_and_cancellation(queue_engine):
    engine = queue_engine
    low = add(engine, priority=0, available_at=0, idempotency_key="same")
    assert add(engine, priority=0, available_at=0, idempotency_key="same") == low
    with pytest.raises(ValueError), transaction(engine) as db:
        enqueue(db, owner_id="owner", handler="tasks.echo", payload={"different": 1},
                idempotency_key="same")
    high = add(engine, priority=10, available_at=0)
    later = add(engine, priority=100, available_at=10000)
    assert claim(engine, "w", now=1000).id == high
    assert claim(engine, "w", now=1000).id == low
    assert claim(engine, "w", now=1000) is None
    assert not cancel(engine, later, "other")
    assert cancel(engine, later, "owner")
    assert claim(engine, "w", now=11000) is None


def test_lease_recovery_rejects_old_worker_and_limits_attempts(queue_engine):
    engine = queue_engine
    identity = add(engine, available_at=0, max_attempts=2)
    first = claim(engine, "dead-worker", now=1000, lease_seconds=5)
    assert first.id == identity
    assert renew(engine, first, lease_seconds=5, now=2000)
    assert claim(engine, "replacement", now=6500, lease_seconds=5) is None
    second = claim(engine, "replacement", now=7001, lease_seconds=5)
    assert second.id == first.id and second.token != first.token and second.attempt == 2
    assert not finish(engine, first, result={"stale": True}, now=7002)
    assert not renew(engine, first, now=7002)
    assert claim(engine, "third", now=13000) is None
    with transaction(engine) as db:
        job = db.get(Job, identity)
        assert job.status == "failed" and job.attempts == 2 and job.error_code == "lease_expired"


def test_retry_backoff_and_cancel_running(queue_engine):
    engine = queue_engine
    identity = add(engine, available_at=0, max_attempts=2)
    first = claim(engine, "w", now=1000)
    assert finish(engine, first, error_code="temporary_failure", now=2000)
    assert claim(engine, "w", now=3999) is None
    second = claim(engine, "w", now=4000)
    assert second.id == identity
    assert cancel(engine, identity, "owner")
    assert not finish(engine, second, result={"late": True}, now=4001)
    with transaction(engine) as db:
        assert db.get(Job, identity).status == "cancelled"


def test_schedules_coalesce_and_concurrent_dispatch_is_unique(queue_engine):
    engine = queue_engine
    with transaction(engine) as db:
        db.add(Schedule(id="schedule", owner_id="owner", handler="tasks.echo", payload={},
                        interval_seconds=60, next_run_at=1000, enabled=True))
    with ThreadPoolExecutor(max_workers=4) as pool:
        counts = list(pool.map(lambda _: dispatch_schedules(engine, now=181000), range(4)))
    assert sum(counts) == 1
    with transaction(engine) as db:
        jobs = list(db.scalars(select(Job)))
        assert len(jobs) == 1 and jobs[0].idempotency_key is None
        assert db.get(Schedule, "schedule").next_run_at == 241000


@pytest.mark.parametrize("payload", [{"value": 1}, {"different": 2}])
def test_schedule_runs_independently_of_existing_user_key(queue_engine, payload):
    key = "schedule:legacy:1000"
    original = add(queue_engine, idempotency_key=key)
    with transaction(queue_engine) as db:
        db.add(Schedule(id="legacy", owner_id="owner", handler="tasks.echo", payload=payload,
                        interval_seconds=60, next_run_at=1000, enabled=True))
        db.add(Schedule(id="second", owner_id="other", handler="tasks.echo", payload={},
                        interval_seconds=60, next_run_at=1000, enabled=True))
    assert dispatch_schedules(queue_engine, now=1000) == 2
    assert dispatch_schedules(queue_engine, now=1000) == 0
    assert add(queue_engine, idempotency_key=key) == original
    with transaction(queue_engine) as db:
        runs = db.scalars(select(Job).where(Job.id != original).order_by(Job.owner_id)).all()
        assert [(run.owner_id, run.payload) for run in runs] == [("other", {}), ("owner", payload)]
        assert all(row.next_run_at == 61000 for row in db.scalars(select(Schedule)))


def test_business_rollback_also_rolls_back_enqueue(queue_engine):
    with pytest.raises(RuntimeError), transaction(queue_engine) as db:
        enqueue(db, owner_id="owner", handler="tasks.echo", payload={})
        raise RuntimeError("business write failed")
    with transaction(queue_engine) as db:
        assert db.scalar(select(Job)) is None


def test_keyed_enqueue_rolls_back_with_plain_session(queue_engine):
    with Session(queue_engine) as db:
        # HTTP callers read the actor before enqueueing, then write business/audit rows.
        actor = db.get(User, "owner")
        job = enqueue(db, owner_id=actor.id, handler="tasks.echo", payload={"n": 1},
                      idempotency_key="rollback")
        job_id = job.id
        actor.username = "changed"
        db.flush()
        db.rollback()
    with Session(queue_engine) as db:
        assert db.get(User, "owner").username == "owner"
        assert db.get(Job, job_id) is None
        replacement = enqueue(db, owner_id="owner", handler="tasks.echo", payload={"n": 2},
                              idempotency_key="rollback")
        assert replacement.id != job_id
        db.commit()


def test_plain_session_key_conflict_preserves_caller_transaction(queue_engine):
    key = "same-key"
    original = add(queue_engine, idempotency_key=key)
    with Session(queue_engine) as db:
        actor = db.get(User, "owner")
        actor.username = "changed"
        with pytest.raises(ValueError, match="different task"):
            enqueue(db, owner_id=actor.id, handler="tasks.echo", payload={"value": 2},
                    idempotency_key=key)
        duplicate = enqueue(db, owner_id=actor.id, handler="tasks.echo", payload={"value": 1},
                            idempotency_key=key)
        assert duplicate.id == original
        other = enqueue(db, owner_id="other", handler="tasks.echo", payload={"value": 2},
                        idempotency_key=key)
        assert other.id != original
        db.commit()
    with Session(queue_engine) as db:
        assert db.get(User, "owner").username == "changed"
        assert db.get(Job, original).payload == {"value": 1}
        assert set(db.scalars(select(Job.owner_id))) == {"owner", "other"}
