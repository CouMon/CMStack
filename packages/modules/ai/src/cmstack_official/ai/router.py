import uuid
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import urlsplit

import anyio
from cmstack.auth.dependencies import DB, identity
from cmstack.auth.permissions import allowed_permissions, require_permission
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, found, owned_listing, owned_page, page
from cmstack.outbound import OutboundError
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, field_validator
from sqlalchemy import select

from .models import Call, Model, Provider
from .service import invoke

router = APIRouter(prefix="/api/v1/automation/ai", tags=["ai"])
Reader = Annotated[tuple, require_permission("ai.read")]
Manager = Annotated[tuple, require_permission("ai.manage")]


class ProviderIn(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    adapter: Literal["mock", "openai_compatible", "gemini"]
    base_url: str = Field(default="", max_length=512)
    credential_reference: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{0,127}$")
    enabled: bool = False
    timeout_seconds: int = Field(default=30, ge=1, le=120)
    max_concurrency: int = Field(default=1, ge=1, le=8)
    token_budget: int | None = Field(default=None, ge=0, le=10**12)
    money_budget: Decimal | None = Field(default=None, ge=0, le=1000000, decimal_places=8)

    @field_validator("base_url")
    @classmethod
    def safe_base(cls, value):
        if value:
            parsed = urlsplit(value)
            if (parsed.scheme not in {"https", "http"} or not parsed.hostname
                    or parsed.username or parsed.password or parsed.query or parsed.fragment):
                raise ValueError("Base URL must not contain credentials, query or fragment")
        return value


class ProviderOut(ProviderIn, Record):
    id: str
    consumed_tokens: int
    consumed_money: Decimal
    reserved_tokens: int
    reserved_money: Decimal
    active_calls: int
    accounting_unknown: bool


class ModelIn(StrictModel):
    provider_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.:/-]+$")
    enabled: bool = True
    input_price_per_million: Decimal | None = Field(default=None, ge=0, le=100000, decimal_places=8)
    output_price_per_million: Decimal | None = Field(default=None, ge=0, le=100000, decimal_places=8)


class ModelOut(ModelIn, Record):
    id: str


class CallIn(StrictModel):
    model_id: str = Field(min_length=1, max_length=36)
    prompt: str = Field(min_length=1, max_length=8000)
    max_output_tokens: int = Field(default=256, ge=1, le=4096)
    output_schema: dict | None = None


class CallOut(Record):
    id: str
    model_id: str
    provider_id: str
    created_at: int
    status: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    actual_usage: dict | None
    estimated_cost: Decimal | None
    error_code: str | None


class CompletionOut(StrictModel):
    text: str
    structured: dict | list | None
    record: CallOut


@router.get("/providers", response_model=Page[ProviderOut], operation_id="ai_providers")
def providers(db: DB, who: Manager, limit: int = Query(20, ge=1, le=100),
              offset: int = Query(0, ge=0, le=100000)):
    return page(db, select(Provider).order_by(Provider.name, Provider.id), ProviderOut, limit, offset)


@router.post("/providers", response_model=ProviderOut, status_code=201, operation_id="ai_provider_create")
def provider_create(body: ProviderIn, request: Request, db: DB, who: Manager):
    row = Provider(id=str(uuid.uuid4()), **body.model_dump())
    db.add(row)
    commit(request, db, who[0], "ai.provider_create", row.id)
    return row


@router.put("/providers/{provider_id}", response_model=ProviderOut, operation_id="ai_provider_update")
def provider_update(provider_id: str, body: ProviderIn, request: Request, db: DB, who: Manager):
    row = db.scalar(select(Provider).where(Provider.id == provider_id).with_for_update())
    if row is None:
        reject(404, "not_found", "Provider not found")
    if ((body.token_budget is not None and body.token_budget < row.consumed_tokens + row.reserved_tokens)
            or (body.money_budget is not None and body.money_budget < row.consumed_money + row.reserved_money)):
        reject(409, "budget_already_committed", "Budget cannot be below consumed and reserved usage")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    commit(request, db, who[0], "ai.provider_update", row.id)
    return row


@router.get("/models", response_model=Page[ModelOut], operation_id="ai_models")
def models(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
           offset: int = Query(0, ge=0, le=100000)):
    return page(db, select(Model).order_by(Model.name, Model.id), ModelOut, limit, offset)


@router.post("/models", response_model=ModelOut, status_code=201, operation_id="ai_model_create")
def model_create(body: ModelIn, request: Request, db: DB, who: Manager):
    found(db, Provider, body.provider_id)
    row = Model(id=str(uuid.uuid4()), **body.model_dump())
    db.add(row)
    commit(request, db, who[0], "ai.model_create", row.id)
    return row


@router.put("/models/{model_id}", response_model=ModelOut, operation_id="ai_model_update")
def model_update(model_id: str, body: ModelIn, request: Request, db: DB, who: Manager):
    row = found(db, Model, model_id)
    if row.provider_id != body.provider_id:
        reject(422, "immutable_provider", "Model provider cannot change")
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    commit(request, db, who[0], "ai.model_update", row.id)
    return row


def authorize(request):
    with request.app.state.sessions() as db:
        who = identity(request, db)
        if "ai.call" not in allowed_permissions(request, db, who[0]):
            reject(403, "permission_denied", "AI call permission required")
        return who[0].id


async def caller(request: Request):
    async with request.app.state.db_slots:
        return await anyio.to_thread.run_sync(authorize, request)


caller.cmstack_permission = "ai.call"
Caller = Annotated[str, Depends(caller)]


@router.post("/calls", response_model=CompletionOut, operation_id="ai_call")
async def call(body: CallIn, request: Request, owner_id: Caller):
    try:
        completion, record = await anyio.to_thread.run_sync(
            invoke, request.app.state.engine, owner_id, body.model_id,
            body.prompt, body.max_output_tokens, body.output_schema, request
        )
    except OutboundError as exc:
        if exc.code == "unsupported_schema":
            reject(422, exc.code, "Unsupported or invalid structured schema")
        status = 429 if exc.code in {"concurrency_limit", "money_budget_exceeded", "token_budget_exceeded"} else 503
        if exc.code == "external_provider_disabled":
            status = 403
        reject(status, exc.code, "AI request could not be completed")
    return CompletionOut(text=completion.text, structured=completion.structured,
                         record=CallOut.model_validate(record))


CALLS_LISTING = owned_listing(Call, CallOut, Call.__table__.c.owner_id)


@router.get("/calls", response_model=Page[CallOut], operation_id="ai_calls")
def calls(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
          offset: int = Query(0, ge=0, le=100000)):
    return owned_page(db, CALLS_LISTING, CallOut, who[0].id, limit, offset)


@router.get("/providers/{provider_id}/budget", response_model=ProviderOut, operation_id="ai_budget")
def budget(provider_id: str, db: DB, who: Manager):
    return found(db, Provider, provider_id)
