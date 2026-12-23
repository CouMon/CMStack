import time
from typing import Annotated

from cmstack.auth.dependencies import DB
from cmstack.auth.permissions import require_permission
from cmstack.module_support import Page, Record, commit, page
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Query, Request
from pydantic import Field, JsonValue
from sqlalchemy import delete, select

from .models import Event

router = APIRouter(prefix="/api/v1/system/audit", tags=["audit"])
Reader = Annotated[tuple, require_permission("audit.read")]
Manager = Annotated[tuple, require_permission("audit.retain")]


class EventOut(Record):
    id: str
    created_at: int
    actor_id: str
    action: str
    target: str
    request_id: str
    changes: dict[str, JsonValue]


class Retention(StrictModel):
    days: int = Field(default=90, ge=7, le=3650)
    batch_size: int = Field(default=500, ge=1, le=1000)


class Purged(Record):
    deleted: int
    cutoff: int
    more: bool


@router.get("", response_model=Page[EventOut], operation_id="audit_list")
def events(
    db: DB,
    who: Reader,
    action: str | None = Query(None, max_length=100),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    query = select(Event).order_by(Event.created_at.desc(), Event.id)
    if action is not None:
        query = query.where(Event.action == action)
    return page(db, query, EventOut, limit, offset)


@router.post("/retention", response_model=Purged, operation_id="audit_retention")
def retain(body: Retention, request: Request, db: DB, who: Manager):
    cutoff = int(time.time()) - body.days * 86400
    ids = list(
        db.scalars(
            select(Event.id)
            .where(Event.created_at < cutoff)
            .order_by(Event.created_at, Event.id)
            .limit(body.batch_size + 1)
        )
    )
    db.execute(delete(Event).where(Event.id.in_(ids[: body.batch_size])))
    commit(
        request,
        db,
        who[0],
        "audit.retention",
        "events",
        {"days": body.days, "deleted": min(len(ids), body.batch_size)},
    )
    return Purged(
        deleted=min(len(ids), body.batch_size), cutoff=cutoff, more=len(ids) > body.batch_size
    )
