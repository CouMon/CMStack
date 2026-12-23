"""Declarative startup module graph. Reading a manifest never imports its code."""

import re
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

IDENTIFIER = r"^[a-z][a-z0-9_]{0,23}$"
VERSION = r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$"
ENTRY = r"^[a-zA-Z_]\w*(\.[a-zA-Z_]\w*)*(:[a-zA-Z_]\w*)?$"


class Declaration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FrontendRoute(Declaration):
    path: str = Field(pattern=r"^/[a-zA-Z0-9/_-]*$")
    name: str = Field(pattern=IDENTIFIER)
    component: str
    permission: str | None = None
    label: str | None = Field(default=None, max_length=80)
    order: int = 0

    @field_validator("component")
    @classmethod
    def relative_component(cls, value):
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value or path.suffix != ".vue":
            raise ValueError("Component must be a relative Vue source path")
        return value


def version_tuple(value):
    if not re.fullmatch(VERSION, value):
        raise ValueError(f"Expected stable semantic version: {value}")
    return tuple(map(int, value.split(".")))


def matches_version(version, requirement):
    """Small explicit grammar: exact, caret, or comma-separated comparison bounds."""
    actual = version_tuple(version)
    if not all(
        re.fullmatch(r"(\^|>=|<=|==|>|<)?(\d+\.\d+\.\d+)", clause.strip())
        for clause in requirement.split(",")
    ):
        raise ValueError(f"Unsupported version requirement: {requirement}")
    for clause in requirement.split(","):
        match = re.fullmatch(r"(\^|>=|<=|==|>|<)?(\d+\.\d+\.\d+)", clause.strip())
        if not match:
            raise ValueError(f"Unsupported version requirement: {requirement}")
        operator, value = match.groups()
        expected = version_tuple(value)
        if operator == "^":
            major, minor, patch = expected
            upper = (
                (major + 1, 0, 0) if major else ((0, minor + 1, 0) if minor else (0, 0, patch + 1))
            )
            okay = expected <= actual < upper
        else:
            okay = {
                None: actual == expected,
                "==": actual == expected,
                ">=": actual >= expected,
                "<=": actual <= expected,
                ">": actual > expected,
                "<": actual < expected,
            }[operator]
        if not okay:
            return False
    return True


class ModuleManifest(Declaration):
    schema_version: Literal[1] = 1
    id: str = Field(pattern=IDENTIFIER)
    version: str = Field(pattern=VERSION)
    core: str = ">=0.2.0,<0.3.0"
    requires: dict[str, str] = Field(default_factory=dict)
    router: str | None = Field(default=None, pattern=ENTRY)
    models: list[str] = Field(default_factory=list)
    databases: list[Literal["sqlite", "postgresql"]] = Field(
        default_factory=lambda: ["sqlite", "postgresql"], min_length=1
    )
    permissions: dict[str, list[Literal["user", "admin"]]] = Field(default_factory=dict)
    operations: dict[str, str] = Field(default_factory=dict)
    frontend: list[FrontendRoute] = Field(default_factory=list)
    migrations: list[str] = Field(default_factory=list)
    permission_resolver: str | None = Field(default=None, pattern=ENTRY)
    audit_sink: str | None = Field(default=None, pattern=ENTRY)
    streaming_bodies: dict[str, int] = Field(default_factory=dict)
    independent_transactions: list[str] = Field(default_factory=list)
    task_handlers: dict[str, dict[str, str]] = Field(default_factory=dict)

    @field_validator("task_handlers")
    @classmethod
    def task_entries(cls, values):
        for name, spec in values.items():
            if (not re.fullmatch(r"[a-z][a-z0-9_.-]{0,99}", name)
                    or set(spec) != {"entry", "permission"}
                    or not re.fullmatch(ENTRY, spec["entry"]) or ":" not in spec["entry"]):
                raise ValueError("Invalid task handler declaration")
        return values

    @field_validator("streaming_bodies")
    @classmethod
    def streaming_limits(cls, values):
        if any(not name or not 65536 <= size <= 1073741824 for name, size in values.items()):
            raise ValueError("Streaming bodies require operation IDs and limits from 64 KiB to 1 GiB")
        return values

    @field_validator("models")
    @classmethod
    def model_entries(cls, values):
        if any(not re.fullmatch(ENTRY, value) or ":" in value for value in values):
            raise ValueError("Models must name Python modules")
        return values

    @field_validator("core")
    @classmethod
    def core_requirement(cls, value):
        matches_version("0.2.0", value)
        return value

    @field_validator("requires")
    @classmethod
    def dependency_requirements(cls, values):
        for name, requirement in values.items():
            if not re.fullmatch(IDENTIFIER, name):
                raise ValueError("Invalid module dependency ID")
            matches_version("0.0.0", requirement)
        return values


def order_modules(catalog, enabled, database="sqlite"):
    from . import __version__

    if len(enabled) != len(set(enabled)):
        raise ValueError("Duplicate enabled module")
    ordered, active, visited = [], set(), set()

    def visit(name):
        if name in active:
            raise ValueError(f"Module cycle: {name}")
        if name in visited:
            return
        if name not in catalog or name not in enabled:
            raise ValueError(f"Module not enabled or unknown: {name}")
        module = catalog[name]
        if module.id != name:
            raise ValueError(f"Catalog ID mismatch: {name}")
        if not matches_version(__version__, module.core):
            raise ValueError(f"Core version incompatible with module: {name}")
        if database not in module.databases:
            raise ValueError(f"Unsupported database for module: {name}: {database}")
        active.add(name)
        for dependency, requirement in module.requires.items():
            visit(dependency)
            if not matches_version(catalog[dependency].version, requirement):
                raise ValueError(f"Module dependency version mismatch: {name}: {dependency}")
        active.remove(name)
        visited.add(name)
        ordered.append(module)

    for name in enabled:
        visit(name)
    permissions, routes, route_names = {}, set(), set()
    for module in ordered:
        for permission, roles in module.permissions.items():
            if not permission.startswith(module.id + ".") or not roles or permission in permissions:
                raise ValueError(f"Invalid or duplicate permission: {permission}")
            permissions[permission] = tuple(roles)
        if any(value not in module.permissions for value in module.operations.values()):
            raise ValueError(f"Undeclared operation permission: {module.id}")
        if (len(module.independent_transactions) != len(set(module.independent_transactions))
                or set(module.independent_transactions) - set(module.operations)):
            raise ValueError(f"Independent transactions require unique protected operations: {module.id}")
        if any(spec["permission"] not in module.permissions for spec in module.task_handlers.values()):
            raise ValueError(f"Undeclared task permission: {module.id}")
        for route in module.frontend:
            if route.path in routes or route.name in route_names:
                raise ValueError(f"Duplicate frontend route: {route.path}")
            if route.permission and route.permission not in module.permissions:
                raise ValueError(f"Undeclared frontend permission: {route.permission}")
            routes.add(route.path)
            route_names.add(route.name)
    return ordered
