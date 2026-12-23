"""Lightweight spawned execution entry point; database code loads only when a handler needs it."""

import hashlib
import json
import os
import signal
import sys
from dataclasses import dataclass

from .registry import resolve


def payload_digest(handler, payload):
    data = json.dumps([handler, payload], sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(data.encode()) > 65536:
        raise ValueError("Task payload exceeds 64 KiB")
    return hashlib.sha256(data.encode()).hexdigest()


@dataclass(frozen=True)
class Claim:
    id: str
    owner_id: str
    handler: str
    payload: dict
    token: str
    timeout_seconds: int
    attempt: int


def child_main(handler, job, sender, parent_pid):
    try:
        if sys.platform == "linux":
            # A SIGKILLed worker cannot clean up in finally. Ask Linux to kill
            # its current execution child too, then close the fork/spawn race.
            import ctypes

            libc = ctypes.CDLL(None, use_errno=True)
            if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
                raise OSError(ctypes.get_errno(), "Cannot set parent death signal")
            if os.getppid() != parent_pid:
                return
        result = resolve(handler)(job.payload, {
            "job_id": job.id, "owner_id": job.owner_id, "attempt": job.attempt,
            "lease_token": job.token,
        })

        if not isinstance(result, dict):
            raise ValueError("Handlers must return an object")
        payload_digest("result", result)
        sender.send((result, None, False))
    except TaskFailure as exc:
        sender.send((None, exc.code, exc.retryable))
    except BaseException:
        # Exception text may contain credentials or message bodies.
        sender.send((None, "handler_failed", True))
    finally:
        sender.close()


class TaskFailure(Exception):
    def __init__(self, code, retryable=True):
        if not code or len(code) > 64 or not code.replace("_", "").isalnum():
            raise ValueError("Invalid public failure code")
        self.code, self.retryable = code, retryable
        super().__init__(code)


