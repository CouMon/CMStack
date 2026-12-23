import json
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from cmstack.outbound import OutboundError, destination, post_json
from cmstack_official.ai.adapters import generate
from cmstack_official.notify.models import Delivery
from cmstack_official.notify.sender import deliver
from cmstack_official.tasks.models import Job
from cmstack_official.tasks.queue import claim, finish, transaction
from cmstack_official.tasks.worker import TaskFailure
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def protocol_server(monkeypatch):
    state = {"requests": [], "status": 200, "response": {}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append({"path": self.path, "body": payload,
                                      "headers": dict(self.headers)})
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            body = json.dumps(state["response"]).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("CM_ENV", "test")
    monkeypatch.setenv("CM_PROTOCOL_TEST_LOCAL", "1")
    yield f"http://127.0.0.1:{server.server_port}", state
    server.shutdown()
    thread.join()
    server.server_close()


def test_ssrf_rejects_every_private_or_mixed_dns_answer(monkeypatch):
    for ip in ["127.0.0.1", "10.1.2.3", "169.254.169.254", "::1", "fc00::1", "0.0.0.0"]:
        monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, value=ip, **_k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (value, 443))
        ])
        with pytest.raises(OutboundError, match="destination_rejected"):
            destination("https://public.example/webhook")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443)),
    ])
    with pytest.raises(OutboundError, match="destination_rejected"):
        destination("https://public.example/webhook")
    for url in ["file:///etc/passwd", "https://user:secret@example.com/", "http://example.com/",
                "https://example.com:8080/", "https://example.com/#secret"]:
        with pytest.raises(OutboundError):
            destination(url)


def test_pinned_connection_ignores_proxy_and_rejects_redirect(protocol_server, monkeypatch):
    url, state = protocol_server
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    assert post_json(url, {"hello": 1}, allow_local_test=True) == {}
    assert len(state["requests"]) == 1
    state["status"] = 302
    with pytest.raises(OutboundError, match="redirect_rejected"):
        post_json(url, {}, allow_local_test=True)
    monkeypatch.setenv("CM_ENV", "production")
    with pytest.raises(OutboundError, match="destination_rejected"):
        post_json(url, {}, allow_local_test=True)


def test_openai_and_gemini_wire_formats_and_unknown_usage(protocol_server, monkeypatch):
    url, state = protocol_server
    monkeypatch.setenv("CM_AI_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("LOCAL_PROTOCOL_SECRET", "test-secret")
    provider = SimpleNamespace(adapter="openai_compatible", credential_reference="LOCAL_PROTOCOL_SECRET",
                               timeout_seconds=5, base_url=url + "/v1")
    model = SimpleNamespace(name="test-model")
    state["response"] = {"choices": [{"message": {"content": "hello"}}],
                         "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}}
    response = generate(provider, model, "request", 20)
    assert response.text == "hello" and response.total_tokens == 15
    assert state["requests"][-1]["path"] == "/v1/chat/completions"
    assert state["requests"][-1]["headers"]["Authorization"] == "Bearer test-secret"
    state["response"].pop("usage")
    response = generate(provider, model, "request", 20)
    assert response.usage is None and response.total_tokens is None
    schema = {"type": "object", "properties": {"result": {"type": "integer"}},
              "required": ["result"], "additionalProperties": False}
    state["response"] = {"choices": [{"message": {"content": '{"result":1}'}}]}
    response = generate(provider, model, "request", 20, schema)
    assert response.structured == {"result": 1} and response.usage is None
    assert state["requests"][-1]["body"]["response_format"] == {
        "type": "json_schema", "json_schema": {"name": "response", "strict": True, "schema": schema},
    }
    provider.adapter = "gemini"
    state["response"] = {"candidates": [{"content": {"parts": [{"text": '{"result":2}'}]}}],
                         "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 6,
                                           "totalTokenCount": 16}}
    response = generate(provider, model, "request", 20, schema)
    assert response.structured == {"result": 2} and response.total_tokens == 16
    wire = state["requests"][-1]
    assert wire["path"] == "/v1/models/test-model:generateContent"
    assert wire["headers"]["x-goog-api-key"] == "test-secret"
    assert wire["body"]["generationConfig"]["responseJsonSchema"] == schema
    monkeypatch.delenv("CM_AI_EXTERNAL_ENABLED")
    before = len(state["requests"])
    with pytest.raises(OutboundError, match="external_provider_disabled"):
        generate(provider, model, "request", 20)
    assert len(state["requests"]) == before


def test_notification_terminal_job_and_audit_rollback(automation, monkeypatch):
    client, engine, _ = automation
    monkeypatch.setenv("CM_NOTIFY_EXTERNAL_ENABLED", "1")
    base = "/api/v1/automation/notify"
    channel = client.post(base + "/channels", json={
        "name": "Job state", "adapter": "webhook", "url_reference": "LOCAL_WEBHOOK_URL",
        "enabled": True,
    }).json()
    body = {"channel_id": channel["id"], "title": "State", "body": "Test", "idempotency_key": "cancel"}

    def reject_audit(*_args):
        raise IntegrityError("audit", {}, ValueError("audit failure"))

    with monkeypatch.context() as patch:
        patch.setattr("cmstack.module_support.emit", reject_audit)
        assert client.post(base + "/send", json=body).status_code == 409
    with transaction(engine) as db:
        assert db.scalar(select(Job)) is None
        assert db.scalar(select(Delivery)) is None

    record = client.post(base + "/send", json=body).json()
    cancel = client.post(f"/api/v1/automation/tasks/jobs/{record['job_id']}/cancel")
    assert cancel.json()["status"] == "cancelled"
    assert client.post(base + "/send", json=body).json()["status"] == "cancelled"
    body["idempotency_key"] = "rejected"
    rejected = client.post(base + "/send", json=body).json()
    job = claim(engine, "worker")
    assert job.id == rejected["job_id"]
    assert finish(engine, job, error_code="handler_unavailable", retryable=False)
    results = client.get(base + "/deliveries").json()["items"]
    states = {row["id"]: (row["status"], row["error_code"]) for row in results}
    assert states == {record["id"]: ("cancelled", None), rejected["id"]: ("failed", "handler_unavailable")}


def test_notification_retry_dedupe_and_feishu_protocol(automation, protocol_server, monkeypatch):
    client, engine, _ = automation
    url, state = protocol_server
    monkeypatch.setenv("CM_NOTIFY_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("LOCAL_WEBHOOK_URL", url)
    channel = client.post("/api/v1/automation/notify/channels", json={
        "name": "Retry target", "adapter": "webhook", "url_reference": "LOCAL_WEBHOOK_URL",
        "enabled": True
    }).json()
    body = {"channel_id": channel["id"], "title": "Test", "body": "Message", "idempotency_key": "wire-test"}
    response = client.post("/api/v1/automation/notify/send", json=body)
    assert response.status_code == 202, response.text
    record = response.json()
    assert client.post("/api/v1/automation/notify/send", json=body).json()["id"] == record["id"]
    state["status"] = 503
    job = claim(engine, "worker")
    context = {"owner_id": job.owner_id, "job_id": job.id, "lease_token": job.token}
    with pytest.raises(TaskFailure) as failure:
        deliver(job.payload, context)
    assert failure.value.retryable
    finish(engine, job, error_code=failure.value.code)
    state["status"] = 200
    with transaction(engine) as db:
        db.get(Job, job.id).available_at = 0
    retry = claim(engine, "replacement")
    context["lease_token"] = retry.token
    assert deliver(retry.payload, context)["status"] == "sent"
    before = len(state["requests"])
    assert deliver(retry.payload, context)["status"] == "sent"
    assert len(state["requests"]) == before
    assert state["requests"][-1]["headers"]["Idempotency-Key"] == record["id"]
    with transaction(engine) as db:
        assert db.get(Delivery, record["id"]).attempts == 2


def test_notification_retries_across_real_worker_processes(automation, protocol_server, monkeypatch):
    client, engine, project = automation
    url, state = protocol_server
    monkeypatch.setenv("CM_NOTIFY_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("LOCAL_WEBHOOK_URL", url)
    api = "/api/v1/automation/notify"
    channel = client.post(api + "/channels", json={
        "name": "Local worker", "adapter": "webhook", "url_reference": "LOCAL_WEBHOOK_URL",
        "enabled": True,
    }).json()
    body = {"channel_id": channel["id"], "title": "Check", "body": "Retry", "idempotency_key": "restart"}
    record = client.post(api + "/send", json=body).json()
    for status, expected in ((503, "retrying"), (200, "sent")):
        state["status"] = status
        subprocess.run([sys.executable, "-m", "cmstack_official.tasks.cli", "start", "--once",
                        "--worker-id", "notification-worker"], cwd=project, check=True, timeout=35)
        item, = client.get(api + "/deliveries").json()["items"]
        assert item["id"] == record["id"] and item["status"] == expected
        with transaction(engine) as db:
            job = db.get(Job, record["job_id"])
            if status == 503:
                assert job.status == "queued" and job.available_at > job.updated_at
                job.available_at = 0
            else:
                assert job.status == "succeeded" and job.attempts == 2
    assert [request["headers"]["Idempotency-Key"] for request in state["requests"]] == [record["id"]] * 2
    assert client.post(api + "/send", json=body).json()["status"] == "sent"


def test_feishu_success_and_retry_exhaustion(automation, protocol_server, monkeypatch):
    client, engine, _ = automation
    url, state = protocol_server
    monkeypatch.setenv("CM_NOTIFY_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("LOCAL_FEISHU_URL", url)
    channel = client.post("/api/v1/automation/notify/channels", json={
        "name": "Feishu", "adapter": "feishu", "url_reference": "LOCAL_FEISHU_URL", "enabled": True
    }).json()
    body = {"channel_id": channel["id"], "title": "Title", "body": "Body", "idempotency_key": "feishu"}
    assert client.post("/api/v1/automation/notify/send", json=body).status_code == 202
    job = claim(engine, "worker")
    state["response"] = {"code": 0}
    context = {"owner_id": job.owner_id, "job_id": job.id, "lease_token": job.token}
    result = deliver(job.payload, context)
    assert finish(engine, job, result=result)
    assert state["requests"][-1]["body"] == {"msg_type": "text", "content": {"text": "Title\nBody"}}
    body["idempotency_key"] = "exhaust"
    response = client.post("/api/v1/automation/notify/send", json=body)
    record = response.json()
    state["status"] = 503
    for attempt in range(1, 6):
        job = claim(engine, "worker")
        assert job.attempt == attempt
        context.update(job_id=job.id, lease_token=job.token)
        with pytest.raises(TaskFailure) as failure:
            deliver(job.payload, context)
        assert finish(engine, job, error_code=failure.value.code, retryable=failure.value.retryable)
        with transaction(engine) as db:
            db.get(Job, job.id).available_at = 0
    assert claim(engine, "worker") is None
    with transaction(engine) as db:
        delivery = db.get(Delivery, record["id"])
        assert delivery.status == "failed" and delivery.attempts == 5
        assert db.get(Job, record["job_id"]).status == "failed"


def test_queued_notification_respects_later_disable(automation, protocol_server, monkeypatch):
    client, engine, _ = automation
    url, state = protocol_server
    monkeypatch.setenv("CM_NOTIFY_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("LOCAL_WEBHOOK_URL", url)
    channel = client.post("/api/v1/automation/notify/channels", json={
        "name": "Disabled later", "adapter": "webhook", "url_reference": "LOCAL_WEBHOOK_URL", "enabled": True
    }).json()
    response = client.post("/api/v1/automation/notify/send", json={
        "channel_id": channel["id"], "title": "Title", "body": "Body", "idempotency_key": "disable"
    })
    assert response.status_code == 202
    monkeypatch.delenv("CM_NOTIFY_EXTERNAL_ENABLED")
    job = claim(engine, "worker")
    with pytest.raises(TaskFailure) as failure:
        deliver(job.payload, {"owner_id": job.owner_id, "job_id": job.id, "lease_token": job.token})
    assert not failure.value.retryable and failure.value.code == "external_sending_disabled"
    assert not state["requests"]
    with transaction(engine) as db:
        assert db.get(Delivery, response.json()["id"]).status == "failed"


def test_outbound_deadline_kills_slow_header_connection(monkeypatch):
    monkeypatch.setenv("CM_ENV", "test")
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    stop = threading.Event()

    def slow_headers():
        peer, _ = server.accept()
        with peer:
            peer.recv(65536)
            peer.sendall(b"HTTP/1.1 200 OK\r\n")
            stop.wait(5)

    thread = threading.Thread(target=slow_headers, daemon=True)
    thread.start()
    started = time.monotonic()
    try:
        with pytest.raises(OutboundError, match="remote_timeout"):
            post_json(f"http://127.0.0.1:{server.getsockname()[1]}", {}, timeout=1,
                      allow_local_test=True)
        assert time.monotonic() - started < 3
    finally:
        stop.set()
        server.close()
        thread.join(timeout=3)
