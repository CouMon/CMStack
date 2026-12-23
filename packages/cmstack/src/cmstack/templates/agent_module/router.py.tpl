from typing import Annotated

from cmstack.auth.dependencies import DB
from cmstack.auth.permissions import require_permission
from fastapi import APIRouter, Query

from . import service
from .schemas import RecordIn, RecordOut, RecordPage, RecordUpdate

router = APIRouter(prefix="{{ENDPOINT}}", tags=["{{MODULE_ID}}"])
Reader = Annotated[tuple, require_permission("{{READ_PERMISSION}}")]
Writer = Annotated[tuple, require_permission("{{WRITE_PERMISSION}}")]


@router.get("", response_model=RecordPage, operation_id="{{MODULE_ID}}_list")
def list_records(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
                 offset: int = Query(0, ge=0, le=100000)):
    rows, next_offset = service.list_records(db, who[0].id, limit, offset)
    return RecordPage(items=[RecordOut.model_validate(row) for row in rows],
                      next_offset=next_offset)


@router.get("/{record_id}", response_model=RecordOut, operation_id="{{MODULE_ID}}_get")
def get_record(record_id: str, db: DB, who: Reader):
    return service.get_record(db, who[0].id, record_id)


@router.post("", status_code=201, response_model=RecordOut,
             operation_id="{{MODULE_ID}}_create")
def create_record(body: RecordIn, db: DB, who: Writer):
    return service.create_record(db, who[0].id, body.model_dump())


@router.patch("/{record_id}", response_model=RecordOut, operation_id="{{MODULE_ID}}_update")
def update_record(record_id: str, body: RecordUpdate, db: DB, who: Writer):
    return service.update_record(db, who[0].id, record_id, body.model_dump(exclude_unset=True))


@router.delete("/{record_id}", status_code=204, operation_id="{{MODULE_ID}}_delete")
def delete_record(record_id: str, db: DB, who: Writer, version: int = Query(ge=1, le=2147483647)):
    service.delete_record(db, who[0].id, record_id, version)
