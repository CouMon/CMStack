"""Small shared helpers for optional modules; no business models or service imports."""

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict
from sqlalchemy import bindparam, select
from sqlalchemy.exc import IntegrityError

from .errors import reject
from .events import emit

T = TypeVar("T")


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_offset: int | None


def page(db, query, model, limit, offset):
    rows = list(db.scalars(query.offset(offset).limit(limit + 1)))
    return Page[model](
        items=[model.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


def owned_listing(entity, model, owner_column):
    """Build a reusable public-column projection for a chronological owner feed."""
    table = entity.__table__
    return (
        select(*(table.c[name] for name in model.model_fields))
        .where(owner_column == bindparam("listing_owner"))
        .order_by(table.c.created_at.desc(), table.c.id)
        .offset(bindparam("listing_offset"))
        .limit(bindparam("listing_count"))
    )


def owned_page(db, query, model, owner_id, limit, offset):
    rows = db.execute(query, {
        "listing_owner": owner_id, "listing_offset": offset, "listing_count": limit + 1,
    }).mappings().all()
    return Page[model](
        items=rows[:limit], next_offset=offset + limit if len(rows) > limit else None,
    )


def found(db, model, key):
    row = db.get(model, str(key))
    if row is None:
        reject(404, "not_found", "Record not found")
    return row


def commit(request, db, actor, action, target, changes=None):
    try:
        emit(request, db, actor, action, str(target), changes)
        db.commit()
    except IntegrityError:
        db.rollback()
        reject(409, "conflict", "Record conflicts with existing data")
