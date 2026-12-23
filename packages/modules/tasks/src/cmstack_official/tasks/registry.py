"""Explicit trusted handler registration. HTTP payloads never specify Python imports."""

import re
from dataclasses import dataclass
from importlib import import_module


@dataclass(frozen=True)
class Handler:
    name: str
    entry: str
    permission: str


def handlers():
    from cmstack.project import configuration, validate_project

    modules = validate_project()
    enabled = {module.id for module in modules}
    if "tasks" not in enabled:
        raise ValueError("Tasks module is disabled")
    result = {"tasks.echo": Handler("tasks.echo", "cmstack_official.tasks.registry:echo", "tasks.write")}
    declared = {
        permission for module in modules for permission in module.permissions
    }
    for module in modules:
        for name, spec in module.task_handlers.items():
            if name in result:
                raise ValueError("Duplicate task handler")
            result[name] = Handler(name, spec["entry"], spec["permission"])
    for name, spec in configuration().get("tasks", {}).get("handlers", {}).items():
        module = spec["module"]
        if module not in enabled:
            continue
        if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,99}", name):
            raise ValueError("Invalid handler name")
        if name in result or spec["permission"] not in declared:
            raise ValueError("Duplicate handler or undeclared handler permission")
        entry = spec["entry"]
        if not re.fullmatch(r"[a-zA-Z_]\w*(\.[a-zA-Z_]\w*)*:[a-zA-Z_]\w*", entry):
            raise ValueError("Invalid handler entry")
        result[name] = Handler(name, entry, spec["permission"])
    return result


def resolve(handler):
    module, attribute = handler.entry.split(":")
    return getattr(import_module(module), attribute)


def echo(payload, context):
    # Useful for protocol tests without returning arbitrary payload secrets.
    return {"job_id": context["job_id"], "accepted_keys": len(payload)}
