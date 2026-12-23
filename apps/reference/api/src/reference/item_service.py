"""User-owned item rules and transaction boundaries."""

import time
import uuid

from cmstack.errors import reject
from sqlalchemy import delete, select, update

from .item_models import Item


def owned_filter(user):
    return True if user.role == "admin" else Item.owner_id == user.id


def get_owned(db, item_id, user):
    item = db.scalar(select(Item).where(Item.id == item_id, owned_filter(user)))
    if not item:
        reject(404, "not_found", "Item not found")
    return item


def list_owned(db, user, limit, offset):
    return list(
        db.scalars(
            select(Item).where(owned_filter(user)).order_by(Item.id).offset(offset).limit(limit + 1)
        )
    )


def create(db, user, body):
    now = int(time.time())
    item = Item(
        id=str(uuid.uuid4()), owner_id=user.id, created_at=now, updated_at=now, **body.model_dump()
    )
    db.add(item)
    db.commit()
    return item


def change(db, user, item_id, body):
    get_owned(db, item_id, user)
    result = db.execute(
        update(Item)
        .where(Item.id == item_id, owned_filter(user), Item.version == body.version)
        .values(
            **body.model_dump(exclude={"version"}),
            version=Item.version + 1,
            updated_at=int(time.time()),
        )
    )
    if result.rowcount != 1:
        db.rollback()
        reject(409, "version_conflict", "Item changed; reload before saving")
    db.commit()
    return get_owned(db, item_id, user)


def remove(db, user, item_id, version):
    get_owned(db, item_id, user)
    result = db.execute(
        delete(Item).where(Item.id == item_id, owned_filter(user), Item.version == version)
    )
    if result.rowcount != 1:
        db.rollback()
        reject(409, "version_conflict", "Item changed; reload before deleting")
    db.commit()
