import re
from typing import Annotated, Literal

from cmstack.auth.dependencies import DB
from cmstack.auth.permissions import require_permission
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, found
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Query, Request
from pydantic import Field, JsonValue, model_validator
from sqlalchemy import select

from .models import Setting

router = APIRouter(prefix="/api/v1/system/configuration", tags=["configuration"])
Reader = Annotated[tuple, require_permission("configuration.read")]
Writer = Annotated[tuple, require_permission("configuration.write")]


def validate_value(kind, sensitive, value):
    if sensitive:
        if (
            not isinstance(value, dict)
            or set(value) != {"env"}
            or not isinstance(value["env"], str)
            or not re.fullmatch(r"APP_SECRET_[A-Z0-9_]{1,80}", value["env"])
        ):
            raise ValueError("Sensitive settings require an APP_SECRET_* environment reference")
    elif not {
        "string": isinstance(value, str),
        "integer": type(value) is int,
        "boolean": type(value) is bool,
        "json": True,
    }[kind]:
        raise ValueError("Value does not match the declared type")


class SettingCreate(StrictModel):
    key: str = Field(min_length=1, max_length=100, pattern=r"^[a-z][a-z0-9_.-]*$")
    category: str = Field(min_length=1, max_length=80)
    kind: Literal["string", "integer", "boolean", "json"]
    sensitive: bool = False
    default_value: JsonValue

    @model_validator(mode="after")
    def validate_default(self):
        validate_value(self.kind, self.sensitive, self.default_value)
        return self


class SettingUpdate(StrictModel):
    value: JsonValue


class SettingOut(Record):
    key: str
    category: str
    kind: str
    sensitive: bool
    default_value: JsonValue
    value: JsonValue
    overridden: bool
    protected: bool


def output(row):
    return SettingOut(
        key=row.key,
        category=row.category,
        kind=row.kind,
        sensitive=row.sensitive,
        default_value=None if row.sensitive else row.default_value,
        value=None if row.sensitive else row.value if row.overridden else row.default_value,
        overridden=row.overridden,
        protected=row.sensitive,
    )


@router.get("", response_model=Page[SettingOut], operation_id="configuration_list")
def settings(
    db: DB,
    who: Reader,
    category: str | None = Query(None, max_length=80),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    query = select(Setting).order_by(Setting.category, Setting.key)
    if category is not None:
        query = query.where(Setting.category == category)
    rows = list(db.scalars(query.offset(offset).limit(limit + 1)))
    return Page[SettingOut](
        items=[output(x) for x in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.post("", response_model=SettingOut, status_code=201, operation_id="configuration_create")
def create(body: SettingCreate, request: Request, db: DB, who: Writer):
    row = Setting(**body.model_dump(), overridden=False)
    db.add(row)
    commit(
        request,
        db,
        who[0],
        "configuration.create",
        row.key,
        {"category": row.category, "sensitive": row.sensitive},
    )
    return output(row)


@router.put("/{key}", response_model=SettingOut, operation_id="configuration_update")
def update(key: str, body: SettingUpdate, request: Request, db: DB, who: Writer):
    row = found(db, Setting, key)
    try:
        validate_value(row.kind, row.sensitive, body.value)
    except ValueError as exc:
        reject(422, "invalid_setting", str(exc))
    row.value, row.overridden = body.value, True
    commit(request, db, who[0], "configuration.update", key, {"sensitive": row.sensitive})
    return output(row)


@router.post("/{key}/reset", response_model=SettingOut, operation_id="configuration_reset")
def reset(key: str, request: Request, db: DB, who: Writer):
    row = found(db, Setting, key)
    row.value, row.overridden = None, False
    commit(request, db, who[0], "configuration.reset", key)
    return output(row)
