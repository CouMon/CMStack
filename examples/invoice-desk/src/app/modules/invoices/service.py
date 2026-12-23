"""Business operations for the invoices module."""

import time
import uuid
from datetime import UTC, datetime

from cmstack.errors import reject
from sqlalchemy import delete, select, update

from .models import Record


def list_records(db, owner_id, limit, offset, *, overdue=False):
    query = select(Record).where(Record.owner_id == owner_id)
    if overdue:
        today = datetime.now(UTC).date()
        query = query.where(Record.paid.is_(False), Record.due_date < today)
    rows = list(db.scalars(query.order_by(Record.id).offset(offset).limit(limit + 1)))
    return rows[:limit], offset + limit if len(rows) > limit else None


def create_record(db, owner_id, values):
    now = int(time.time())
    row = Record(id=str(uuid.uuid4()), owner_id=owner_id, version=1,
                 created_at=now, updated_at=now, **values)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def get_record(db, owner_id, record_id):
    row = db.scalar(select(Record).where(Record.id == str(record_id), Record.owner_id == owner_id))
    if row is None:
        reject(404, "not_found", "Record not found")
    return row


def update_record(db, owner_id, record_id, values):
    version = values["version"]
    changes = {key: value for key, value in values.items() if key != "version"}
    if not changes:
        row = get_record(db, owner_id, record_id)
        if row.version != version:
            reject(409, "version_conflict", "Record changed; reload before saving")
        return row
    result = db.execute(
        update(Record)
        .where(Record.id == str(record_id), Record.owner_id == owner_id, Record.version == version)
        .values(**changes, version=Record.version + 1, updated_at=int(time.time()))
    )
    if result.rowcount != 1:
        db.rollback()
        if db.scalar(select(Record.id).where(Record.id == str(record_id), Record.owner_id == owner_id)) is None:
            reject(404, "not_found", "Record not found")
        reject(409, "version_conflict", "Record changed; reload before saving")
    db.commit()
    return get_record(db, owner_id, record_id)


def delete_record(db, owner_id, record_id, version):
    result = db.execute(delete(Record).where(
        Record.id == str(record_id), Record.owner_id == owner_id, Record.version == version
    ))
    if result.rowcount != 1:
        db.rollback()
        if db.scalar(select(Record.id).where(Record.id == str(record_id), Record.owner_id == owner_id)) is None:
            reject(404, "not_found", "Record not found")
        reject(409, "version_conflict", "Record changed; reload before deleting")
    db.commit()
