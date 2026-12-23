import uuid

from fastapi import APIRouter, Query

from . import item_service as service
from .dependencies import DB, Identity
from .schemas import ItemIn, ItemOut, ItemPage, ItemUpdate

router = APIRouter(prefix="/api/v1/items", tags=["items"])


@router.get("", response_model=ItemPage, operation_id="items_list")
def list_items(
    db: DB,
    who: Identity,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    rows = service.list_owned(db, who[0], limit, offset)
    return ItemPage(
        items=[ItemOut.model_validate(x) for x in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.post("", status_code=201, response_model=ItemOut, operation_id="items_create")
def create_item(body: ItemIn, db: DB, who: Identity):
    return service.create(db, who[0], body)


@router.get("/{item_id}", response_model=ItemOut, operation_id="items_get")
def read_item(item_id: uuid.UUID, db: DB, who: Identity):
    return service.get_owned(db, str(item_id), who[0])


@router.patch("/{item_id}", response_model=ItemOut, operation_id="items_update")
def update_item(item_id: uuid.UUID, body: ItemUpdate, db: DB, who: Identity):
    return service.change(db, who[0], str(item_id), body)


@router.delete("/{item_id}", status_code=204, operation_id="items_delete")
def delete_item(item_id: uuid.UUID, db: DB, who: Identity, version: int = Query(ge=1)):
    service.remove(db, who[0], str(item_id), version)
