import uuid
from typing import Annotated

from cmstack.auth.dependencies import DB
from cmstack.auth.permissions import allowed_permissions, require_permission
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, owned_listing, owned_page, page
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .models import Job, Schedule, Worker
from .queue import enqueue, payload_digest, timestamp
from .registry import handlers

router = APIRouter(prefix="/api/v1/automation/tasks", tags=["tasks"])
Reader = Annotated[tuple, require_permission("tasks.read")]
Writer = Annotated[tuple, require_permission("tasks.write")]


class JobIn(StrictModel):
    handler: str = Field(min_length=1, max_length=100)
    payload: dict = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    priority: int = Field(default=0, ge=-100, le=100)
    available_at: int | None = Field(default=None, ge=0, le=32503680000000)
    max_attempts: int = Field(default=3, ge=1, le=10)
    timeout_seconds: int = Field(default=60, ge=1, le=3600)


class JobOut(Record):
    id: str
    handler: str
    status: str
    priority: int
    available_at: int
    created_at: int
    attempts: int
    max_attempts: int
    timeout_seconds: int
    error_code: str | None


class ScheduleIn(StrictModel):
    handler: str = Field(min_length=1, max_length=100)
    payload: dict = Field(default_factory=dict)
    interval_seconds: int = Field(ge=60, le=31536000)
    next_run_at: int = Field(ge=0, le=32503680000000)


class ScheduleOut(Record):
    id: str
    handler: str
    interval_seconds: int
    next_run_at: int
    enabled: bool


class WorkerOut(Record):
    id: str
    heartbeat_at: int
    stop_requested: bool
    status: str


def check_handler(request, db, user, name, payload):
    handler = handlers().get(name)
    if handler is None:
        reject(422, "unknown_handler", "Handler is not registered by an enabled module")
    if handler.permission not in allowed_permissions(request, db, user):
        reject(403, "permission_denied", "Handler permission required")
    try:
        payload_digest(name, payload)
    except ValueError:
        reject(422, "invalid_payload", "Task payload exceeds limits")


@router.get("/handlers", response_model=list[str], operation_id="tasks_handlers")
def registered(request: Request, db: DB, who: Reader):
    permissions = allowed_permissions(request, db, who[0])
    return sorted(name for name, handler in handlers().items() if handler.permission in permissions)


JOBS_LISTING = owned_listing(Job, JobOut, Job.__table__.c.owner_id)


@router.get("/jobs", response_model=Page[JobOut], operation_id="tasks_list")
def jobs(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
         offset: int = Query(0, ge=0, le=100000)):
    return owned_page(db, JOBS_LISTING, JobOut, who[0].id, limit, offset)


@router.get("/jobs/{job_id}", response_model=JobOut, operation_id="tasks_get")
def get_job(job_id: str, db: DB, who: Reader):
    row = db.scalar(select(Job).where(Job.id == job_id, Job.owner_id == who[0].id))
    if row is None:
        reject(404, "not_found", "Task not found")
    return row


@router.post("/jobs", response_model=JobOut, status_code=201, operation_id="tasks_create")
def create_job(body: JobIn, request: Request, db: DB, who: Writer):
    check_handler(request, db, who[0], body.handler, body.payload)
    try:
        row = enqueue(db, owner_id=who[0].id, **body.model_dump())
    except ValueError:
        db.rollback()
        reject(409, "idempotency_conflict", "Idempotency key was used for another task")
    except IntegrityError:
        # Concurrent same-key submissions converge on the committed winner.
        db.rollback()
        row = db.scalar(select(Job).where(
            Job.owner_id == who[0].id, Job.idempotency_key == body.idempotency_key
        )) if body.idempotency_key else None
        if row is None or row.payload_hash != payload_digest(body.handler, body.payload):
            reject(409, "idempotency_conflict", "Task conflicts with an existing submission")
    commit(request, db, who[0], "tasks.enqueue", row.id)
    return row


@router.post("/jobs/{job_id}/cancel", response_model=JobOut, operation_id="tasks_cancel")
def cancel_job(job_id: str, request: Request, db: DB, who: Writer):
    row = db.scalar(select(Job).where(
        Job.id == job_id, Job.owner_id == who[0].id
    ).with_for_update())
    if row is None:
        reject(404, "not_found", "Task not found")
    if row.status in {"queued", "running"}:
        row.status = "cancelled"
        row.lease_token = row.lease_until = row.worker_id = None
        row.updated_at = timestamp()
    commit(request, db, who[0], "tasks.cancel", row.id)
    return row


@router.get("/schedules", response_model=Page[ScheduleOut], operation_id="tasks_schedules")
def schedules(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
              offset: int = Query(0, ge=0, le=100000)):
    return page(db, select(Schedule).where(Schedule.owner_id == who[0].id).order_by(
        Schedule.next_run_at, Schedule.id), ScheduleOut, limit, offset)


@router.post("/schedules", response_model=ScheduleOut, status_code=201,
             operation_id="tasks_schedule_create")
def schedule_create(body: ScheduleIn, request: Request, db: DB, who: Writer):
    check_handler(request, db, who[0], body.handler, body.payload)
    row = Schedule(id=str(uuid.uuid4()), owner_id=who[0].id, enabled=True, **body.model_dump())
    db.add(row)
    commit(request, db, who[0], "tasks.schedule", row.id)
    return row


@router.delete("/schedules/{schedule_id}", status_code=204, operation_id="tasks_schedule_disable")
def schedule_disable(schedule_id: str, request: Request, db: DB, who: Writer):
    row = db.scalar(select(Schedule).where(
        Schedule.id == schedule_id, Schedule.owner_id == who[0].id
    ).with_for_update())
    if row is None:
        reject(404, "not_found", "Schedule not found")
    row.enabled = False
    commit(request, db, who[0], "tasks.schedule_disable", row.id)


@router.get("/workers", response_model=Page[WorkerOut], operation_id="tasks_workers")
def workers(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
            offset: int = Query(0, ge=0, le=100000)):
    return page(db, select(Worker).order_by(Worker.heartbeat_at.desc(), Worker.id),
                WorkerOut, limit, offset)
