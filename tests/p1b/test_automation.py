from decimal import Decimal
from unittest.mock import Mock

from alembic import command
from cmstack.database import session_factory
from cmstack.project import migration_config
from cmstack_official.ai import service
from cmstack_official.ai.adapters import Completion
from cmstack_official.ai.service import reserve, settle
from cmstack_official.tasks.worker import TaskWorker

from .conftest import sign_in


def test_job_feed_pagination_and_ownership(automation):
    client, _, _ = automation
    url = "/api/v1/automation/tasks/jobs"
    created = []
    for number in range(3):
        response = client.post(url, json={"handler": "tasks.echo", "payload": {"index": number}})
        assert response.status_code == 201
        created.append(response.json())
    first = client.get(url, params={"limit": 2}).json()
    assert first["next_offset"] == 2
    second = client.get(url, params={"limit": 2, "offset": first["next_offset"]}).json()
    assert second["next_offset"] is None
    assert first["items"] + second["items"] == sorted(
        created, key=lambda job: (-job["created_at"], job["id"])
    )
    sign_in(client, "other")
    assert client.get(url).json() == {"items": [], "next_offset": None}


def test_tasks_http_and_explicit_worker(automation):
    client, engine, _ = automation
    response = client.post("/api/v1/automation/tasks/jobs", json={
        "handler": "tasks.echo", "payload": {"hello": "world"}, "idempotency_key": "one"
    })
    assert response.status_code == 201, response.text
    job = response.json()
    assert job["status"] == "queued" and job["attempts"] == 0
    TaskWorker(engine).run(once=True)
    result = client.get("/api/v1/automation/tasks/jobs/" + job["id"]).json()
    assert result["status"] == "succeeded", result
    sign_in(client, "other")
    assert client.get("/api/v1/automation/tasks/jobs/" + job["id"]).status_code == 404
    sign_in(client, "reader")
    assert client.post("/api/v1/automation/tasks/jobs", json={"handler": "tasks.echo"}).status_code == 403


def test_messages_read_state_and_external_default_off(automation):
    client, _, _ = automation
    response = client.post("/api/v1/automation/notify/messages", json={
        "recipient_id": "other", "title": "Hello", "body": "New notice"
    })
    assert response.status_code == 201, response.text
    message = response.json()
    assert client.get("/api/v1/automation/notify/messages").json()["items"] == []
    sign_in(client, "other")
    assert len(client.get("/api/v1/automation/notify/messages?unread_only=true").json()["items"]) == 1
    assert client.post(f'/api/v1/automation/notify/messages/{message["id"]}/read').status_code == 200
    assert client.get("/api/v1/automation/notify/messages?unread_only=true").json()["items"] == []
    channel = client.post("/api/v1/automation/notify/channels", json={
        "name": "test", "adapter": "webhook", "url_reference": "TEST_WEBHOOK", "enabled": True
    }).json()
    assert client.post("/api/v1/automation/notify/send", json={
        "channel_id": channel["id"], "title": "External", "body": "Must not send",
        "idempotency_key": "one"
    }).status_code == 403


def test_channel_reactivation_requires_manager_and_preserves_external_guard(automation):
    client, _, _ = automation
    base = "/api/v1/automation/notify"
    channel = client.post(f"{base}/channels", json={
        "name": "alerts", "adapter": "webhook", "url_reference": "ALERTS_URL",
    }).json()
    assert channel["enabled"] is False
    path = f"{base}/channels/{channel['id']}"
    sign_in(client, "reader")
    assert client.post(path + "/enable").status_code == 403
    sign_in(client)
    assert client.post(f"{base}/channels/missing/enable").status_code == 404
    assert client.post(path + "/enable").json() == {**channel, "enabled": True}
    assert client.delete(path).status_code == 204
    assert client.get(f"{base}/channels").json()["items"] == [channel]
    assert client.post(path + "/enable").json() == {**channel, "enabled": True}
    response = client.post(f"{base}/send", json={
        "channel_id": channel["id"], "title": "Check", "body": "Local", "idempotency_key": "check",
    })
    assert response.status_code == 403 and response.json()["code"] == "external_sending_disabled"
    assert client.get(f"{base}/deliveries").json()["items"] == []


def configure_ai(client, **overrides):
    provider = client.post("/api/v1/automation/ai/providers", json={
        "name": "test", "adapter": "mock", "enabled": True, "token_budget": 10000,
        "money_budget": "1", **overrides
    })
    assert provider.status_code == 201, provider.text
    model = client.post("/api/v1/automation/ai/models", json={
        "provider_id": provider.json()["id"], "name": "mock-text",
        "input_price_per_million": "1", "output_price_per_million": "2"
    })
    assert model.status_code == 201, model.text
    return provider.json(), model.json()


def test_ai_mock_structured_usage_budget_and_concurrency(automation):
    client, engine, _ = automation
    provider, model = configure_ai(client)
    response = client.post("/api/v1/automation/ai/calls", json={
        "model_id": model["id"], "prompt": "hello", "max_output_tokens": 10,
        "output_schema": {"type": "object", "properties": {"answer": {"type": "integer"}},
                          "required": ["answer"], "additionalProperties": False}
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["structured"] == {"answer": 1}
    assert result["record"]["actual_usage"]["simulated"] is True
    assert result["record"]["total_tokens"] == 8
    assert Decimal(result["record"]["estimated_cost"]) == Decimal("0.000011")
    call_id, _, _ = reserve(engine, "owner", model["id"], "pending", 10)
    limited = client.post("/api/v1/automation/ai/calls", json={"model_id": model["id"], "prompt": "blocked"})
    assert limited.status_code == 429 and limited.json()["code"] == "concurrency_limit"
    settle(engine, call_id, completion=Completion("", None, None, None, None, None))
    unknown = client.post("/api/v1/automation/ai/calls", json={"model_id": model["id"], "prompt": "blocked"})
    assert unknown.status_code == 503 and unknown.json()["code"] == "accounting_unknown"
    state = client.get(f'/api/v1/automation/ai/providers/{provider["id"]}/budget').json()
    assert state["active_calls"] == 0 and state["reserved_tokens"] == 0


def test_ai_zero_budget_denies_before_call(automation):
    client, _, _ = automation
    _, model = configure_ai(client, token_budget=0)
    response = client.post("/api/v1/automation/ai/calls", json={"model_id": model["id"], "prompt": "hello"})
    assert response.status_code == 429 and response.json()["code"] == "token_budget_exceeded"
    assert client.get("/api/v1/automation/ai/calls").json()["items"] == []


def test_ai_rejects_invalid_schema_before_reservation(automation, monkeypatch):
    client, _, _ = automation
    provider, model = configure_ai(client)
    calls = "/api/v1/automation/ai/calls"
    budget = f'/api/v1/automation/ai/providers/{provider["id"]}/budget'
    before = client.get(budget).json()
    admit = Mock(wraps=service.reserve)
    adapter = Mock(wraps=service.get_adapter)
    monkeypatch.setattr(service, "reserve", admit)
    monkeypatch.setattr(service, "get_adapter", adapter)
    deep = {"type": "integer"}
    for _ in range(11):
        deep = {"type": "array", "items": deep}
    invalid = [
        *({"type": kind} for kind in ("string", "integer", "number", "boolean", "null")),
        {}, {"type": ["object", "null"]}, {"type": "object", "properties": None},
        {"type": "object", "properties": {"x": None}, "enum": [{}]},
        {"type": "object", "properties": {"x": {"type": "object", "properties": []}}},
        {"type": "object", "required": "x", "properties": {"x": {"type": "string"}}},
        {"type": "object", "required": ["x", "x"], "properties": {"x": {"type": "null"}}},
        {"type": "object", "required": ["missing"]}, {"type": "object", "required": [None]},
        {"type": "object", "additionalProperties": {}}, {"type": "object", "items": {}},
        {"type": "object", "description": 42}, {"type": "object", "enum": []},
        {"type": "object", "enum": [{}, 1]}, {"type": "object", "enum": [{}, {}]},
        {"type": "array"}, {"type": "array", "items": None, "enum": [[]]},
        {"type": "array", "items": {"type": "string", "enum": "abc"}},
        {"type": "array", "items": {"type": "integer", "enum": [1, True]}},
        {"type": "array", "items": {"type": "number", "minimum": 0}}, deep,
    ]
    for schema in invalid:
        response = client.post(calls, json={
            "model_id": model["id"], "prompt": "hello", "output_schema": schema,
        })
        assert response.status_code == 422, (schema, response.text)
        assert response.json()["code"] == "unsupported_schema", schema
    admit.assert_not_called()
    adapter.assert_not_called()
    assert client.get(calls).json()["items"] == []
    assert client.get(budget).json() == before


def test_ai_array_schema_supports_nested_scalars_and_enums(automation):
    client, _, _ = automation
    _, model = configure_ai(client)
    schema = {"type": "array", "items": {
        "type": "object", "properties": {
            "label": {"type": "string", "enum": ["one", "two"]},
            "enabled": {"type": "boolean", "enum": [False, True]},
            "score": {"type": "number"}, "extra": {"type": "null"},
        }, "required": ["label"], "additionalProperties": False,
    }}
    response = client.post("/api/v1/automation/ai/calls", json={
        "model_id": model["id"], "prompt": "hello", "output_schema": schema,
    })
    assert response.status_code == 200, response.text
    assert response.json()["structured"] == [
        {"label": "one", "enabled": False, "score": 1.0, "extra": None}
    ]
    assert response.json()["record"]["status"] == "succeeded"


def test_combined_schema_matches_migrations(automation):
    _, engine, _ = automation
    command.check(migration_config())
    with session_factory(engine)() as db:
        assert db.bind.dialect.name in {"sqlite", "postgresql"}
