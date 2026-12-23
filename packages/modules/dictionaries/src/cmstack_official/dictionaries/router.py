import uuid
from typing import Annotated

from cmstack.auth.dependencies import DB
from cmstack.auth.permissions import require_permission
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, found, page
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import select

from .models import Category, Entry

router = APIRouter(prefix="/api/v1/system/dictionaries", tags=["dictionaries"])
Reader = Annotated[tuple, require_permission("dictionaries.read")]
Writer = Annotated[tuple, require_permission("dictionaries.write")]


class CategoryIn(StrictModel):
    code: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    label: str = Field(min_length=1, max_length=100)
    enabled: bool = True


class CategoryOut(CategoryIn, Record):
    pass


class EntryIn(StrictModel):
    category: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=100)
    label: str = Field(min_length=1, max_length=100)
    order: int = Field(default=0, ge=-10000, le=10000)
    enabled: bool = True


class EntryOut(EntryIn, Record):
    id: str


@router.get("/categories", response_model=Page[CategoryOut], operation_id="dictionaries_categories")
def categories(
    db: DB,
    who: Reader,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    return page(db, select(Category).order_by(Category.code), CategoryOut, limit, offset)


@router.post(
    "/categories",
    response_model=CategoryOut,
    status_code=201,
    operation_id="dictionaries_create_category",
)
def create_category(body: CategoryIn, request: Request, db: DB, who: Writer):
    row = Category(**body.model_dump())
    db.add(row)
    commit(request, db, who[0], "dictionaries.create_category", row.code)
    return row


@router.put(
    "/categories/{code}", response_model=CategoryOut, operation_id="dictionaries_update_category"
)
def update_category(code: str, body: CategoryIn, request: Request, db: DB, who: Writer):
    if code != body.code:
        reject(422, "immutable_code", "Category code cannot change")
    row = found(db, Category, code)
    row.label, row.enabled = body.label, body.enabled
    commit(request, db, who[0], "dictionaries.update_category", code, {"enabled": body.enabled})
    return row


@router.get("/entries", response_model=Page[EntryOut], operation_id="dictionaries_entries")
def entries(
    db: DB,
    who: Reader,
    category: str | None = Query(None, max_length=64),
    active_only: bool = True,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    query = (
        select(Entry)
        .join(Category, Category.code == Entry.category)
        .order_by(Entry.order, Entry.id)
    )
    if category is not None:
        query = query.where(Entry.category == category)
    if active_only:
        query = query.where(Entry.enabled.is_(True), Category.enabled.is_(True))
    return page(db, query, EntryOut, limit, offset)


@router.post(
    "/entries", response_model=EntryOut, status_code=201, operation_id="dictionaries_create_entry"
)
def create_entry(body: EntryIn, request: Request, db: DB, who: Writer):
    found(db, Category, body.category)
    row = Entry(id=str(uuid.uuid4()), **body.model_dump())
    db.add(row)
    commit(request, db, who[0], "dictionaries.create_entry", row.id)
    return row


@router.put(
    "/entries/{entry_id}", response_model=EntryOut, operation_id="dictionaries_update_entry"
)
def update_entry(entry_id: uuid.UUID, body: EntryIn, request: Request, db: DB, who: Writer):
    row = found(db, Entry, entry_id)
    found(db, Category, body.category)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    commit(
        request,
        db,
        who[0],
        "dictionaries.update_entry",
        row.id,
        {"enabled": body.enabled, "order": body.order},
    )
    return row
