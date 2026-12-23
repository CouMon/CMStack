import time
import uuid
from typing import Annotated

from cmstack.auth.dependencies import DB
from cmstack.auth.permissions import require_permission
from cmstack.errors import reject
from fastapi import APIRouter, Query
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from .models import StockItem
from .schemas import StockIn, StockOut, StockPage, StockUpdate

router = APIRouter(prefix="/api/v1/inventory", tags=["inventory"])
Reader = Annotated[tuple, require_permission("inventory.read")]
Writer = Annotated[tuple, require_permission("inventory.write")]


def owned(user):
    return True if user.role == "admin" else StockItem.owner_id == user.id


def find(db, item_id, user):
    item = db.scalar(select(StockItem).where(StockItem.id == str(item_id), owned(user)))
    if item is None:
        reject(404, "not_found", "Stock item not found")
    return item


def commit(db):
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        reject(409, "sku_conflict", "SKU already exists for this owner")


@router.get("", response_model=StockPage, operation_id="inventory_list")
def list_stock(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
               offset: int = Query(0, ge=0, le=100000)):
    rows = list(db.scalars(select(StockItem).where(owned(who[0])).order_by(StockItem.id)
                           .offset(offset).limit(limit + 1)))
    return StockPage(items=[StockOut.model_validate(x) for x in rows[:limit]],
                     next_offset=offset + limit if len(rows) > limit else None)


@router.get("/{item_id}", response_model=StockOut, operation_id="inventory_get")
def get_stock(item_id: uuid.UUID, db: DB, who: Reader):
    return find(db, item_id, who[0])


@router.post("", status_code=201, response_model=StockOut, operation_id="inventory_create")
def create_stock(body: StockIn, db: DB, who: Writer):
    now = int(time.time())
    item = StockItem(id=str(uuid.uuid4()), owner_id=who[0].id, created_at=now,
                     updated_at=now, **body.model_dump())
    db.add(item)
    commit(db)
    return item


@router.patch("/{item_id}", response_model=StockOut, operation_id="inventory_update")
def update_stock(item_id: uuid.UUID, body: StockUpdate, db: DB, who: Writer):
    find(db, item_id, who[0])
    try:
        result = db.execute(update(StockItem).where(StockItem.id == str(item_id),
            owned(who[0]), StockItem.version == body.version).values(
                **body.model_dump(exclude={"version"}), version=StockItem.version + 1,
                updated_at=int(time.time())))
    except IntegrityError:
        db.rollback()
        reject(409, "sku_conflict", "SKU already exists for this owner")
    if result.rowcount != 1:
        db.rollback()
        reject(409, "version_conflict", "Stock item changed; reload before saving")
    commit(db)
    return find(db, item_id, who[0])


@router.delete("/{item_id}", status_code=204, operation_id="inventory_delete")
def delete_stock(item_id: uuid.UUID, db: DB, who: Writer, version: int = Query(ge=1)):
    find(db, item_id, who[0])
    result = db.execute(delete(StockItem).where(StockItem.id == str(item_id),
        owned(who[0]), StockItem.version == version))
    if result.rowcount != 1:
        db.rollback()
        reject(409, "version_conflict", "Stock item changed; reload before deleting")
    db.commit()
