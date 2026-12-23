"""Short durable transactions, fenced leases and bounded at-least-once retries."""

import time
import uuid
from contextlib import contextmanager

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .execution import Claim as Claim
from .execution import payload_digest as payload_digest
from .models import Job, Schedule


def timestamp():
    return int(time.time() * 1000)


@contextmanager
def transaction(engine):
    # SQLite serializes the read/claim/write transaction before reading eligibility.
    # PostgreSQL locks only selected rows and skips those owned by other claimers.
    with engine.connect() as connection:
        if engine.dialect.name == "sqlite":
            connection.execute(text("BEGIN IMMEDIATE"))
        else:
            connection.begin()
        with Session(bind=connection, expire_on_commit=False) as db:
            try:
                yield db
                db.flush()
                connection.commit()
            except BaseException:
                connection.rollback()
                raise


def locked(query, db):
    if db.bind.dialect.name == "postgresql":
        return query.with_for_update(skip_locked=True)
    return query


def enqueue(db, *, owner_id, handler, payload, idempotency_key=None, priority=0,
            available_at=None, max_attempts=3, timeout_seconds=60):
    """Caller owns commit, permitting atomic business update plus enqueue."""
    if not isinstance(payload, dict):
        raise ValueError("Task payload must be an object")
    if not -100 <= priority <= 100 or not 1 <= max_attempts <= 10:
        raise ValueError("Task priority or retry limit out of range")
    if not 1 <= timeout_seconds <= 3600:
        raise ValueError("Task timeout out of range")
    if idempotency_key is not None and not 1 <= len(idempotency_key) <= 128:
        raise ValueError("Invalid idempotency key")
    digest = payload_digest(handler, payload)
    if idempotency_key is not None:
        existing = db.scalar(select(Job).where(
            Job.owner_id == owner_id, Job.idempotency_key == idempotency_key
        ))
        if existing:
            if existing.payload_hash != digest:
                raise ValueError("Idempotency key already used for a different task")
            return existing
    now = timestamp()
    job = Job(id=str(uuid.uuid4()), owner_id=owner_id, handler=handler, payload=payload,
              payload_hash=digest, idempotency_key=idempotency_key, status="queued",
              priority=priority, available_at=now if available_at is None else available_at,
              created_at=now, updated_at=now, attempts=0, max_attempts=max_attempts,
              timeout_seconds=timeout_seconds)
    if idempotency_key is None:
        db.add(job)
        db.flush()
    else:
        if db.get_bind().dialect.name == "sqlite":
            # sqlite3's legacy mode does not start a transaction for a SELECT.
            # Releasing an outermost SAVEPOINT would commit the job before its caller.
            connection = db.connection()
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            # Keep the caller's outer business transaction usable after a
            # competing producer wins the unique owner/idempotency constraint.
            with db.begin_nested():
                db.add(job)
                db.flush()
        except IntegrityError:
            existing = db.scalar(select(Job).where(
                Job.owner_id == owner_id, Job.idempotency_key == idempotency_key
            ))
            if existing is None:
                raise
            if existing.payload_hash != digest:
                raise ValueError("Idempotency key already used for a different task") from None
            return existing
    return job


def recover(db, now, limit=100):
    expired = db.scalars(locked(select(Job).where(
        Job.status == "running", Job.lease_until <= now
    ).order_by(Job.lease_until, Job.id).limit(limit), db)).all()
    for job in expired:
        job.status = "failed" if job.attempts >= job.max_attempts else "queued"
        job.error_code = "lease_expired"
        job.available_at = now
        job.updated_at = now
        job.lease_token = job.lease_until = job.worker_id = None
    db.flush()
    return len(expired)


def claim(engine, worker_id, now=None, lease_seconds=30):
    if not 5 <= lease_seconds <= 3600:
        raise ValueError("Lease must be between 5 and 3600 seconds")
    now = timestamp() if now is None else now
    with transaction(engine) as db:
        recover(db, now)
        job = db.scalar(locked(select(Job).where(
            Job.status == "queued", Job.available_at <= now,
            Job.attempts < Job.max_attempts,
        ).order_by(Job.priority.desc(), Job.available_at, Job.id).limit(1), db))
        if job is None:
            return None
        job.status = "running"
        job.attempts += 1
        job.lease_token = str(uuid.uuid4())
        job.lease_until = now + lease_seconds * 1000
        job.worker_id = worker_id
        job.updated_at = now
        return Claim(job.id, job.owner_id, job.handler, job.payload,
                     job.lease_token, job.timeout_seconds, job.attempts)


def leased(db, task, now):
    return db.scalar(locked(select(Job).where(
        Job.id == task.id, Job.status == "running", Job.lease_token == task.token,
        Job.lease_until > now,
    ), db))


def renew(engine, task, lease_seconds=30, now=None):
    now = timestamp() if now is None else now
    with transaction(engine) as db:
        job = leased(db, task, now)
        if job is None:
            return False
        job.lease_until = now + lease_seconds * 1000
        job.updated_at = now
        return True


def finish(engine, task, *, result=None, error_code=None, retryable=True, now=None):
    now = timestamp() if now is None else now
    if result is not None:
        payload_digest("result", result)
    if error_code is not None and (len(error_code) > 64 or not error_code.replace('_', '').isalnum()):
        raise ValueError("Use a bounded public error code, never exception text")
    with transaction(engine) as db:
        job = leased(db, task, now)
        if job is None:
            return False
        if error_code is None:
            job.status, job.result = "succeeded", result
        else:
            job.status = "queued" if retryable and job.attempts < job.max_attempts else "failed"
            job.available_at = now + min(300, 2 ** job.attempts) * 1000
        job.error_code = error_code
        job.lease_token = job.lease_until = job.worker_id = None
        job.updated_at = now
        return True


def cancel(engine, job_id, owner_id):
    with transaction(engine) as db:
        job = db.scalar(locked(select(Job).where(Job.id == job_id, Job.owner_id == owner_id), db))
        if job is None:
            return False
        if job.status in {"queued", "running"}:
            job.status = "cancelled"
            job.lease_token = job.lease_until = job.worker_id = None
            job.updated_at = timestamp()
        return True


def dispatch_schedules(engine, now=None, limit=100):
    """Fixed UTC intervals, one coalesced run after downtime. No catch-up storm."""
    now = timestamp() if now is None else now
    with transaction(engine) as db:
        due = db.scalars(locked(select(Schedule).where(
            Schedule.enabled.is_(True), Schedule.next_run_at <= now
        ).order_by(Schedule.next_run_at, Schedule.id).limit(limit), db)).all()
        for schedule in due:
            # The locked schedule and its next run advance in the same transaction as
            # the new job. A caller's key must never suppress or abort a scheduled run.
            enqueue(db, owner_id=schedule.owner_id, handler=schedule.handler,
                    payload=schedule.payload)
            interval = schedule.interval_seconds * 1000
            schedule.next_run_at += ((now - schedule.next_run_at) // interval + 1) * interval
        return len(due)
