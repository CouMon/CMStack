"""Explicit worker with a killable child, renewable lease and no API startup hook."""

import multiprocessing
import os
import signal
import time
import uuid

from cmstack.auth.models import User
from cmstack.database import session_factory
from sqlalchemy import select

from .execution import TaskFailure as TaskFailure
from .execution import child_main
from .models import Worker
from .queue import claim, dispatch_schedules, finish, renew, timestamp, transaction
from .registry import handlers

# Worker liveness is independent of each process's polling interval and job lease.
HEARTBEAT_SECONDS = 1
WORKER_STALE_MS = 5000


def authorized(engine, job, handler):
    # Re-read identity and grants before a delayed operation executes.
    from cmstack.project import validate_project

    modules = validate_project(database=engine.dialect.name)
    permissions = {key: roles for module in modules for key, roles in module.permissions.items()}
    with session_factory(engine)() as db:
        user = db.get(User, job.owner_id)
        if user is None or user.disabled or handler.permission not in permissions:
            return False
        if user.role == "admin":
            return True
        if any(m.id == "rbac" for m in modules):
            from cmstack_official.rbac.permissions import PERMISSIONS_FOR_USER

            return handler.permission in set(db.scalars(PERMISSIONS_FOR_USER, {"user_id": user.id}))
        return user.role in permissions[handler.permission]


class TaskWorker:
    def __init__(self, engine, *, worker_id=None, poll_seconds=1, lease_seconds=30):
        if not 0.1 <= poll_seconds <= 60 or not 5 <= lease_seconds <= 3600:
            raise ValueError("Invalid worker polling or lease interval")
        self.engine = engine
        self.id = worker_id or str(uuid.uuid4())
        self.poll_seconds, self.lease_seconds = poll_seconds, lease_seconds
        self.stopping = False

    def heartbeat(self):
        with transaction(self.engine) as db:
            row = db.get(Worker, self.id)
            if row is None:
                row = Worker(id=self.id, heartbeat_at=timestamp(), status="running")
                db.add(row)
            row.heartbeat_at = timestamp()
            if row.stop_requested:
                self.stopping = True
            return not self.stopping

    def execute(self, job):
        handler = handlers().get(job.handler)
        if handler is None or not authorized(self.engine, job, handler):
            finish(self.engine, job, error_code="handler_unavailable", retryable=False)
            return
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=child_main, args=(handler, job, sender, os.getpid()))
        started = time.monotonic()
        process.start()
        sender.close()
        next_renewal = started
        outcome = (None, "worker_child_exit", True)
        try:
            while True:
                # A child can publish and exit between poll and is_alive.
                # Once it exits, drain the pipe before treating EOF as failure.
                if receiver.poll(0.1) or not process.is_alive():
                    try:
                        outcome = receiver.recv()
                    except EOFError:
                        pass
                    break
                now = time.monotonic()
                if now - started >= job.timeout_seconds:
                    outcome = (None, "task_timeout", True)
                    break
                if now >= next_renewal:
                    if not self.heartbeat() or not renew(self.engine, job, self.lease_seconds):
                        outcome = (None, "execution_interrupted", True)
                        break
                    next_renewal = now + HEARTBEAT_SECONDS
        finally:
            if process.is_alive():
                process.terminate()
            process.join(timeout=3)
            if process.is_alive():
                process.kill()
                process.join(timeout=3)
            receiver.close()
        # A cancelled/reclaimed job is fenced out by finish, even if the child completed.
        finish(self.engine, job, result=outcome[0], error_code=outcome[1], retryable=outcome[2])

    def run(self, once=False):
        # Explicit starts acknowledge a previous stop request for this Worker ID.
        # Do not clear a stop request belonging to a still-active process.
        with transaction(self.engine) as db:
            row = db.scalar(select(Worker).where(Worker.id == self.id).with_for_update())
            now = timestamp()
            if row is not None:
                if row.status == "running" and row.heartbeat_at > now - WORKER_STALE_MS:
                    raise ValueError("Worker ID is already active")
                row.stop_requested = False
                row.status = "running"
                row.heartbeat_at = now
            else:
                db.add(Worker(id=self.id, heartbeat_at=now, status="running"))

        def stop(_signal, _frame):
            self.stopping = True

        previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            next_poll = 0
            while self.heartbeat():
                remaining = next_poll - time.monotonic()
                if remaining > 0:
                    time.sleep(min(remaining, HEARTBEAT_SECONDS))
                    continue
                dispatch_schedules(self.engine)
                job = claim(self.engine, self.id, lease_seconds=self.lease_seconds)
                if job is not None:
                    self.execute(job)
                if once:
                    break
                if job is None:
                    next_poll = time.monotonic() + self.poll_seconds
                    time.sleep(min(self.poll_seconds, HEARTBEAT_SECONDS))
        finally:
            with transaction(self.engine) as db:
                row = db.get(Worker, self.id)
                if row:
                    row.status = "stopped"
                    row.heartbeat_at = timestamp()
            for sig, value in previous.items():
                signal.signal(sig, value)


def request_stop(engine, worker_id):
    with transaction(engine) as db:
        row = db.scalar(select(Worker).where(Worker.id == worker_id))
        if row is None:
            raise ValueError("Worker not found")
        row.stop_requested = True
