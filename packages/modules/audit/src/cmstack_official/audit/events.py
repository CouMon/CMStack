import re
import time
import uuid

from .models import Event

SENSITIVE = re.compile(r"password|secret|token|cookie|authorization|credential|value|body", re.I)


def redact(value, depth=0):
    if depth > 5:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        return {
            str(k)[:100]: "[REDACTED]" if SENSITIVE.search(str(k)) else redact(v, depth + 1)
            for k, v in list(value.items())[:32]
        }
    if isinstance(value, list):
        return [redact(v, depth + 1) for v in value[:64]]
    if isinstance(value, str):
        return value[:500]
    if value is None or type(value) in {bool, int, float}:
        return value
    return "[REDACTED]"


def record(request, db, actor, action, target, changes):
    db.add(
        Event(
            id=str(uuid.uuid4()),
            created_at=int(time.time()),
            actor_id=actor.id,
            action=action[:100],
            target=target[:120],
            request_id=getattr(request.state, "request_id", "offline")[:64],
            changes=redact(changes),
        )
    )
