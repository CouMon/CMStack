from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from unittest.mock import Mock

import pytest
from cmstack.outbound import OutboundError
from cmstack_official.ai import adapters
from cmstack_official.ai.adapters import Completion
from cmstack_official.ai.models import Call, Provider
from cmstack_official.ai.service import reserve, settle, transaction
from cmstack_official.audit.models import Event
from sqlalchemy import select

from .test_automation import configure_ai


def test_parallel_admission_and_duplicate_settlement(automation):
    client, engine, _ = automation
    provider, model = configure_ai(client, max_concurrency=1)

    def admit(_):
        try:
            return reserve(engine, "owner", model["id"], "hello", 10)[0]
        except OutboundError as exc:
            assert exc.code == "concurrency_limit"
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        admitted = [item for item in pool.map(admit, range(6)) if item]
    assert len(admitted) == 1
    completion = Completion("answer", None, {"simulated": True}, 5, 3, 8)
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda _: settle(engine, admitted[0], completion), range(6)))
    with transaction(engine) as db:
        row = db.get(Provider, provider["id"])
        assert row.active_calls == 0
        assert row.reserved_tokens == 0
        assert row.reserved_money == 0
        assert row.consumed_tokens == 8


def test_schema_bytes_participate_in_budget(automation):
    client, engine, _ = automation
    _, model = configure_ai(client, token_budget=300)
    with pytest.raises(OutboundError, match="token_budget_exceeded"):
        reserve(engine, "owner", model["id"], "hello", 10,
                {"type": "string", "description": "x" * 1000})


def test_interrupted_call_recovery_commits_when_budget_is_blocked(automation):
    client, engine, _ = automation
    provider, model = configure_ai(client)
    call_id, _, _ = reserve(engine, "owner", model["id"], "hello", 10)
    with transaction(engine) as db:
        db.get(Call, call_id).deadline = 0
    with pytest.raises(OutboundError, match="accounting_unknown"):
        reserve(engine, "owner", model["id"], "hello", 10)
    with transaction(engine) as db:
        assert db.get(Call, call_id).status == "unknown"
        row = db.get(Provider, provider["id"])
        assert row.active_calls == 0 and row.reserved_tokens == 0 and row.reserved_money == 0
    settle(engine, call_id, Completion("late", None, {}, 5, 3, 8))
    with transaction(engine) as db:
        assert db.get(Provider, provider["id"]).consumed_tokens == 0


def test_unclassified_usage_keeps_cost_unknown(automation):
    client, engine, _ = automation
    provider, model = configure_ai(client)
    call_id, _, _ = reserve(engine, "owner", model["id"], "hello", 10)
    row = settle(engine, call_id, Completion("hello", None, {"totalTokenCount": 20}, 5, 3, 20))
    assert row.total_tokens == 20 and row.estimated_cost is None
    with transaction(engine) as db:
        assert db.get(Provider, provider["id"]).accounting_unknown


@pytest.mark.parametrize("adapter", ["openai_compatible", "gemini"])
@pytest.mark.parametrize(("output", "code"), [
    (None, "invalid_provider_response"),
    ("private-output", "invalid_structured_output"),
    ('{"answer":"private-output"}', "invalid_structured_output"),
])
def test_failed_output_preserves_billed_usage(automation, monkeypatch, adapter, output, code):
    client, engine, _ = automation
    monkeypatch.setenv("CM_AI_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("AI_TEST_KEY", "local-test-only")
    provider, model = configure_ai(client, adapter=adapter, credential_reference="AI_TEST_KEY")
    if adapter == "openai_compatible":
        usage = {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}
        data = {"usage": {**usage, "body": "private-output"},
                "choices": [] if output is None else [{"message": {"content": output}}]}
    else:
        usage = {"promptTokenCount": 5, "candidatesTokenCount": 3, "totalTokenCount": 8}
        data = {"usageMetadata": {**usage, "body": "private-output"},
                "candidates": [] if output is None else [{"content": {"parts": [{"text": output}]}}]}
    monkeypatch.setattr(adapters, "post_json", Mock(return_value=data))
    calls = "/api/v1/automation/ai/calls"
    response = client.post(calls, json={
        "model_id": model["id"], "prompt": "private-prompt",
        "output_schema": {"type": "object", "properties": {"answer": {"type": "integer"}}},
    })
    assert response.status_code == 503 and response.json()["code"] == code
    history = client.get(calls)
    assert "private-" not in response.text + history.text
    record, = history.json()["items"]
    assert record["status"] == "failed" and record["error_code"] == code
    assert record["actual_usage"] == usage
    assert (record["input_tokens"], record["output_tokens"], record["total_tokens"]) == (5, 3, 8)
    assert Decimal(record["estimated_cost"]) == Decimal("0.000011")
    # A late duplicate must not change the failure or charge it a second time.
    assert settle(engine, record["id"], Completion("late", None, usage, 5, 3, 8)).status == "failed"
    with transaction(engine) as db:
        row = db.get(Provider, provider["id"])
        assert row.active_calls == row.reserved_tokens == row.reserved_money == 0
        assert row.consumed_tokens == 8 and row.consumed_money == Decimal("0.000011")
        assert not row.accounting_unknown
        event = db.scalars(select(Event).where(Event.action == "ai.call")).one()
        assert event.target == record["id"] and "private-" not in str(event.changes)


@pytest.mark.parametrize("timeout", [False, True])
def test_failed_call_with_uncertain_cost_blocks_budget(automation, monkeypatch, timeout):
    client, engine, _ = automation
    monkeypatch.setenv("CM_AI_EXTERNAL_ENABLED", "1")
    monkeypatch.setenv("AI_TEST_KEY", "local-test-only")
    provider, model = configure_ai(client, adapter="openai_compatible", credential_reference="AI_TEST_KEY")
    transport = Mock(return_value={"usage": {"total_tokens": 8, "prompt_tokens": True,
                                             "completion_tokens": -1, "body": "private-output"}})
    if timeout:
        transport.side_effect = OutboundError("remote_timeout", True)
    monkeypatch.setattr(adapters, "post_json", transport)
    calls = "/api/v1/automation/ai/calls"
    body = {"model_id": model["id"], "prompt": "hello"}
    response = client.post(calls, json=body)
    code = "remote_timeout" if timeout else "invalid_provider_response"
    assert response.status_code == 503 and response.json()["code"] == code
    assert client.post(calls, json=body).json()["code"] == "accounting_unknown"
    transport.assert_called_once()
    with transaction(engine) as db:
        record = db.scalars(select(Call)).one()
        assert record.status == "failed" and record.error_code == code
        assert record.actual_usage == (None if timeout else {"total_tokens": 8})
        assert record.total_tokens == (None if timeout else 8)
        assert record.input_tokens is record.output_tokens is record.estimated_cost is None
        row = db.get(Provider, provider["id"])
        assert row.active_calls == row.reserved_tokens == row.reserved_money == 0
        assert row.consumed_tokens == (0 if timeout else 8)
        assert row.consumed_money == 0 and row.accounting_unknown
