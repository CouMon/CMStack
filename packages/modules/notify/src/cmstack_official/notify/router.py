import hashlib
import os
import uuid
from typing import Annotated, Literal

from cmstack.auth.dependencies import DB
from cmstack.auth.models import User
from cmstack.auth.permissions import require_permission
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, found, owned_listing, owned_page, page
from cmstack.schemas import StrictModel
from cmstack_official.tasks.models import Job
from cmstack_official.tasks.queue import enqueue, timestamp
from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .models import Channel, Delivery, Message

router = APIRouter(prefix="/api/v1/automation/notify", tags=["notify"])
Reader = Annotated[tuple, require_permission("notify.read")]
Writer = Annotated[tuple, require_permission("notify.write")]
Sender = Annotated[tuple, require_permission("notify.send")]
Manager = Annotated[tuple, require_permission("notify.manage")]


class MessageIn(StrictModel):
    recipient_id: str = Field(min_length=1, max_length=36)
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=8000)


class MessageOut(Record):
    id: str
    title: str
    body: str
    created_at: int
    read_at: int | None


class ChannelIn(StrictModel):
    name: str = Field(min_length=1, max_length=100)
    adapter: Literal["webhook", "feishu"]
    url_reference: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,127}$")
    token_reference: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]{0,127}$")
    enabled: bool = False


class ChannelOut(ChannelIn, Record):
    id: str


class SendIn(StrictModel):
    channel_id: str = Field(min_length=1, max_length=36)
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=8000)
    idempotency_key: str = Field(min_length=1, max_length=80)


class DeliveryOut(Record):
    id: str
    channel_id: str
    job_id: str
    status: str
    attempts: int
    created_at: int
    sent_at: int | None
    error_code: str | None

    @classmethod
    def from_job(cls, delivery, status, error_code):
        result = cls.model_validate(delivery)
        # Cancellation or a Worker rejection can bypass the notification handler.
        # A confirmed remote send remains authoritative even if the lease later expires.
        if result.status != "sent" and status in {"failed", "cancelled"}:
            result.status = status
            result.error_code = error_code if status == "failed" else None
        return result


MESSAGES_LISTING = owned_listing(Message, MessageOut, Message.__table__.c.recipient_id)
UNREAD_LISTING = MESSAGES_LISTING.where(Message.__table__.c.read_at.is_(None))


@router.get("/messages", response_model=Page[MessageOut], operation_id="notify_list")
def messages(db: DB, who: Reader, unread_only: bool = False,
             limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=100000)):
    return owned_page(db, UNREAD_LISTING if unread_only else MESSAGES_LISTING, MessageOut, who[0].id, limit, offset)


@router.post("/messages", response_model=MessageOut, status_code=201, operation_id="notify_create")
def create(body: MessageIn, request: Request, db: DB, who: Writer):
    target = db.get(User, body.recipient_id)
    if target is None or target.disabled:
        reject(404, "recipient_unavailable", "Recipient not available")
    row = Message(id=str(uuid.uuid4()), sender_id=who[0].id, created_at=timestamp(), **body.model_dump())
    db.add(row)
    commit(request, db, who[0], "notify.message", row.id)
    return row


@router.post("/messages/{message_id}/read", response_model=MessageOut, operation_id="notify_read")
def mark_read(message_id: str, request: Request, db: DB, who: Reader):
    row = db.scalar(select(Message).where(Message.id == message_id, Message.recipient_id == who[0].id))
    if row is None:
        reject(404, "not_found", "Message not found")
    row.read_at = row.read_at or timestamp()
    commit(request, db, who[0], "notify.read", row.id)
    return row


@router.get("/channels", response_model=Page[ChannelOut], operation_id="notify_channels")
def channels(db: DB, who: Manager, limit: int = Query(20, ge=1, le=100),
             offset: int = Query(0, ge=0, le=100000)):
    return page(db, select(Channel).order_by(Channel.name, Channel.id), ChannelOut, limit, offset)


@router.post("/channels", response_model=ChannelOut, status_code=201, operation_id="notify_channel_create")
def channel_create(body: ChannelIn, request: Request, db: DB, who: Manager):
    row = Channel(id=str(uuid.uuid4()), **body.model_dump())
    db.add(row)
    commit(request, db, who[0], "notify.channel_create", row.id)
    return row


@router.post("/channels/{channel_id}/enable", response_model=ChannelOut, operation_id="notify_channel_enable")
def channel_enable(channel_id: str, request: Request, db: DB, who: Manager):
    row = found(db, Channel, channel_id)
    row.enabled = True
    commit(request, db, who[0], "notify.channel_enable", row.id)
    return row


@router.delete("/channels/{channel_id}", status_code=204, operation_id="notify_channel_disable")
def channel_disable(channel_id: str, request: Request, db: DB, who: Manager):
    row = found(db, Channel, channel_id)
    row.enabled = False
    commit(request, db, who[0], "notify.channel_disable", row.id)


def _existing_delivery(db, identifier, owner_id, body):
    record = db.execute(
        select(Delivery, Job.status, Job.error_code).join(Job, Delivery.job_id == Job.id)
        .where(Delivery.id == identifier, Delivery.owner_id == owner_id, Job.owner_id == owner_id)
    ).one_or_none()
    if record is None:
        return None
    row = record[0]
    if (row.channel_id, row.title, row.body) != (body.channel_id, body.title, body.body):
        reject(409, "idempotency_conflict", "Notification idempotency key conflicts")
    return DeliveryOut.from_job(*record)


@router.post("/send", response_model=DeliveryOut, status_code=202, operation_id="notify_send")
def send(body: SendIn, request: Request, db: DB, who: Sender):
    if os.environ.get("CM_NOTIFY_EXTERNAL_ENABLED") != "1":
        reject(403, "external_sending_disabled", "External sending is disabled")
    channel = db.get(Channel, body.channel_id)
    if channel is None or not channel.enabled:
        reject(404, "channel_unavailable", "Channel is unavailable")
    # Delivery IDs also identify legacy sends. Task keys are shared with ordinary jobs.
    owner_id = who[0].id
    identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, owner_id + ":" + body.idempotency_key))
    existing = _existing_delivery(db, identifier, owner_id, body)
    if existing is not None:
        return existing
    payload = {"delivery_id": identifier, "content_hash": hashlib.sha256(
        (body.channel_id + "\0" + body.title + "\0" + body.body).encode()).hexdigest()}
    job = enqueue(db, owner_id=owner_id, handler="notify.deliver", payload=payload,
                  max_attempts=5, timeout_seconds=20)
    row = Delivery(id=identifier, owner_id=owner_id, channel_id=body.channel_id,
                   job_id=job.id, title=body.title, body=body.body, status="queued",
                   attempts=0, created_at=timestamp())
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # A competing insert can win after our lookup. Discard our job before replaying it.
        db.rollback()
        existing = _existing_delivery(db, identifier, owner_id, body)
        if existing is None:
            reject(409, "conflict", "Record conflicts with existing data")
        return existing
    commit(request, db, who[0], "notify.enqueue", identifier)
    return DeliveryOut.from_job(row, job.status, job.error_code)


@router.get("/deliveries", response_model=Page[DeliveryOut], operation_id="notify_deliveries")
def deliveries(db: DB, who: Sender, limit: int = Query(20, ge=1, le=100),
               offset: int = Query(0, ge=0, le=100000)):
    rows = db.execute(
        select(Delivery, Job.status, Job.error_code).join(Job, Delivery.job_id == Job.id)
        .where(Delivery.owner_id == who[0].id, Job.owner_id == who[0].id)
        .order_by(Delivery.created_at.desc(), Delivery.id).offset(offset).limit(limit + 1)
    ).all()
    return Page[DeliveryOut](
        items=[DeliveryOut.from_job(*row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )
