"""Database-serialized admission and conservative budget reservation."""

import json
import time
import uuid
from contextlib import contextmanager
from decimal import ROUND_UP, Decimal

from cmstack.outbound import OutboundError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .adapters import ProviderOutputError, get_adapter, schema_sample
from .models import Call, Model, Provider


@contextmanager
def transaction(engine):
    with engine.connect() as connection:
        if engine.dialect.name == "sqlite":
            connection.execute(text("BEGIN IMMEDIATE"))
        else:
            connection.begin()
        with Session(bind=connection, expire_on_commit=False) as db:
            try:
                yield db
                db.flush()
                connection.commit()
            except BaseException:
                connection.rollback()
                raise


def cost(input_tokens, output_tokens, input_price, output_price):
    if None in (input_tokens, output_tokens, input_price, output_price):
        return None
    return ((Decimal(input_tokens) * input_price + Decimal(output_tokens) * output_price)
            / Decimal(1000000)).quantize(Decimal("0.00000001"), rounding=ROUND_UP)


def expire_calls(db, provider, now):
    stale = db.scalars(select(Call).where(
        Call.provider_id == provider.id, Call.status == "running", Call.deadline <= now
    ).with_for_update()).all()
    for row in stale:
        row.status, row.error_code = "unknown", "process_interrupted"
        provider.active_calls = max(0, provider.active_calls - 1)
        provider.reserved_tokens -= row.reserved_tokens
        provider.reserved_money -= row.reserved_money
        provider.accounting_unknown = True
    return len(stale)


def admission_error(provider, model, tokens, money):
    if provider.accounting_unknown and (provider.token_budget is not None or provider.money_budget is not None):
        return "accounting_unknown"
    if provider.active_calls >= provider.max_concurrency:
        return "concurrency_limit"
    if provider.money_budget is not None:
        if model.input_price_per_million is None or model.output_price_per_million is None:
            return "price_unknown"
        if provider.consumed_money + provider.reserved_money + money > provider.money_budget:
            return "money_budget_exceeded"
    if provider.token_budget is not None:
        if provider.consumed_tokens + provider.reserved_tokens + tokens > provider.token_budget:
            return "token_budget_exceeded"
    return None


def reserve(engine, owner_id, model_id, prompt, max_output_tokens, schema=None):
    now = int(time.time() * 1000)
    # Provider-independent safe allowance. This is an admission estimate, never actual usage.
    schema_bytes = len(json.dumps(schema, ensure_ascii=False).encode()) if schema else 0
    reservation_tokens = len(prompt.encode()) + schema_bytes + max_output_tokens + 256
    with transaction(engine) as db:
        model = db.get(Model, model_id)
        if model is None or not model.enabled:
            raise OutboundError("model_unavailable")
        provider = db.scalar(select(Provider).where(Provider.id == model.provider_id).with_for_update())
        if provider is None or not provider.enabled:
            raise OutboundError("provider_unavailable")
        expire_calls(db, provider, now)
        reservation_money = cost(reservation_tokens, 0, max(
            model.input_price_per_million or Decimal(0), model.output_price_per_million or Decimal(0)
        ), Decimal(0))
        failure = admission_error(provider, model, reservation_tokens, reservation_money)
        if not failure:
            row = Call(id=str(uuid.uuid4()), owner_id=owner_id, provider_id=provider.id,
                       model_id=model.id, created_at=now,
                       deadline=now + (provider.timeout_seconds + 10) * 1000, status="running",
                       reserved_tokens=reservation_tokens, reserved_money=reservation_money,
                       input_price=model.input_price_per_million, output_price=model.output_price_per_million)
            db.add(row)
            provider.active_calls += 1
            provider.reserved_tokens += reservation_tokens
            provider.reserved_money += reservation_money
            db.flush()
    # Commit interrupted-call recovery even when the next admission is denied.
    if failure:
        raise OutboundError(failure)
    return row.id, provider, model


def settle(engine, call_id, completion=None, error_code=None, request=None):
    with transaction(engine) as db:
        provider_id = db.scalar(select(Call.provider_id).where(Call.id == call_id))
        provider = db.scalar(select(Provider).where(Provider.id == provider_id).with_for_update())
        # Read the call only after the provider lock: another settlement or lease
        # recovery may have finished it while this transaction waited.
        row = db.scalar(select(Call).where(Call.id == call_id).with_for_update())
        if row.status != "running":
            return row
        provider.active_calls -= 1
        provider.reserved_tokens -= row.reserved_tokens
        provider.reserved_money -= row.reserved_money
        row.error_code = error_code
        row.status = "failed" if error_code else "succeeded"
        if completion:
            row.actual_usage = completion.usage
            row.input_tokens, row.output_tokens, row.total_tokens = (
                completion.input_tokens, completion.output_tokens, completion.total_tokens
            )
            row.estimated_cost = cost(row.input_tokens, row.output_tokens, row.input_price, row.output_price)
            if (row.total_tokens is not None and row.input_tokens is not None
                    and row.output_tokens is not None
                    and row.total_tokens != row.input_tokens + row.output_tokens):
                # Unclassified tokens (e.g. reasoning/cache categories) cannot
                # honestly be priced using only the configured input/output rates.
                row.estimated_cost = None
            # Mock simulated counts are labelled in usage and never claimed as provider billing.
            if row.total_tokens is not None:
                provider.consumed_tokens += row.total_tokens
            if row.estimated_cost is not None:
                provider.consumed_money += row.estimated_cost
            if row.total_tokens is None or row.estimated_cost is None:
                provider.accounting_unknown = True
            if row.total_tokens is not None and row.total_tokens > row.reserved_tokens:
                provider.accounting_unknown = True
        elif error_code not in {"external_provider_disabled", "secret_unavailable", "invalid_secret_reference", "destination_rejected"}:
            # A timeout/error may follow a billed request. Block further budgeted calls.
            provider.accounting_unknown = True
        if request is not None:
            from cmstack.auth.models import User
            from cmstack.events import emit

            emit(request, db, db.get(User, row.owner_id), "ai.call", row.id,
                 {"status": row.status, "total_tokens": row.total_tokens,
                  "error_code": row.error_code})
        db.flush()
        return row


def invoke(engine, owner_id, model_id, prompt, max_output_tokens, schema=None, request=None):
    if schema is not None:
        try:
            schema_sample(schema)
        except (ValueError, RecursionError):
            raise OutboundError("unsupported_schema") from None
    call_id, provider, model = reserve(engine, owner_id, model_id, prompt, max_output_tokens, schema)
    try:
        completion = get_adapter(provider.adapter).complete(provider, model, prompt, max_output_tokens, schema)
    except OutboundError as exc:
        accounting = exc.accounting if isinstance(exc, ProviderOutputError) else None
        settle(engine, call_id, completion=accounting, error_code=exc.code, request=request)
        raise
    except (ValueError, TypeError, KeyError):
        settle(engine, call_id, error_code="invalid_provider_response", request=request)
        raise OutboundError("invalid_provider_response") from None
    record = settle(engine, call_id, completion=completion, request=request)
    return completion, record
