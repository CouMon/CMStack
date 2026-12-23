"""Server-side resolution only; secret material is never exposed by the HTTP API."""

import json
import os

from .models import Setting
from .router import validate_value


def resolve(db, key):
    row = db.get(Setting, key)
    if row is None:
        raise KeyError(key)
    value = row.value if row.overridden else row.default_value
    if not row.sensitive:
        return value
    raw = os.environ[value["env"]]
    parsed = raw if row.kind == "string" else json.loads(raw)
    validate_value(row.kind, False, parsed)
    return parsed
