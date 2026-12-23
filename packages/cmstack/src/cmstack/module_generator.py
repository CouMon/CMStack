"""Generate a project-owned CRUD module from a validated declaration."""

from __future__ import annotations

import json
import keyword
import re
import tomllib
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .manifest import ModuleManifest

_TEMPLATE_ROOT = Path(__file__).parent / "templates" / "agent_module"
_FIELD_TYPES = {
    "string": ("String", "str", "text"),
    "integer": ("Integer", "int", "number"),
    "boolean": ("Boolean", "bool", "checkbox"),
}


class ModuleField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    type: Literal["string", "integer", "boolean"] = "string"
    label: str | None = Field(default=None, min_length=1, max_length=80)
    required: bool = True
    max_length: int = Field(default=120, ge=1, le=4000)

    @field_validator("name")
    @classmethod
    def valid_name(cls, value):
        if (
            keyword.iskeyword(value)
            or value in {"metadata", "registry"}
            or hasattr(BaseModel, value)
        ):
            raise ValueError(f"Reserved field name: {value}")
        return value

    @field_validator("max_length")
    @classmethod
    def length_only_for_string(cls, value, info):
        if info.data.get("type", "string") != "string" and value != 120:
            raise ValueError("max_length applies only to string fields")
        return value


class ModuleDeclaration(BaseModel):
    """Small business declaration accepted by :func:`generate_module`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,23}$")
    title: str = Field(min_length=1, max_length=80)
    version: str = "1.0.0"
    fields: list[ModuleField] = Field(min_length=1, max_length=32)

    @field_validator("id")
    @classmethod
    def valid_id(cls, value):
        if keyword.iskeyword(value) or value == "auth":
            raise ValueError(f"Reserved module ID: {value}")
        return value

    @field_validator("fields")
    @classmethod
    def distinct_fields(cls, value):
        names = [field.name for field in value]
        if len(names) != len(set(names)):
            raise ValueError("Field names must be unique")
        if {"id", "owner_id", "version", "created_at", "updated_at"} & set(names):
            raise ValueError("Field name is reserved by the generated CRUD contract")
        return value

    @field_validator("version")
    @classmethod
    def valid_version(cls, value):
        from .manifest import version_tuple

        version_tuple(value)
        return value


# Short aliases make the declaration and planning API convenient for callers
# that use "spec" terminology while keeping the descriptive class names.
ModuleSpec = ModuleDeclaration


@dataclass(frozen=True)
class GenerationPlan:
    module_id: str
    files: tuple[str, ...]
    dry_run: bool
    manifest: dict

    def as_dict(self):
        return {
            "module_id": self.module_id,
            "files": list(self.files),
            "dry_run": self.dry_run,
            "manifest": self.manifest,
        }


def _render(template: str, values: dict[str, str]) -> str:
    # Never expand a template token that came from a user label or title.
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda match: values[match[1]], template)


def _template(name: str, values: dict[str, str]) -> str:
    return _render((_TEMPLATE_ROOT / name).read_text(encoding="utf-8"), values)


def _snake_to_title(value: str) -> str:
    return " ".join(part.capitalize() for part in value.split("_"))


def _vue_text(value: str) -> str:
    return escape(value).replace("{", "&#123;").replace("}", "&#125;")


def _build(declaration: ModuleDeclaration) -> tuple[dict[str, bytes], dict]:
    module_id = declaration.id
    raw_title = declaration.title
    table = f"{module_id}_records"
    endpoint = f"/api/v1/{module_id}"
    component_name = "".join(part.capitalize() for part in module_id.split("_"))
    read_permission = f"{module_id}.read"
    write_permission = f"{module_id}.write"
    model_fields, migration_fields, schema_fields, update_fields, form_fields = [], [], [], [], []
    header_cells, row_cells, form_defaults, form_values = [], [], [], []
    sql_imports = {"BigInteger", "Integer", "String"}
    for field in declaration.fields:
        sql_type, py_type, html_type = _FIELD_TYPES[field.type]
        sql_imports.add(sql_type)
        name = field.name
        label = _vue_text(field.label or _snake_to_title(name))
        column = f"{sql_type}({field.max_length if field.type == 'string' else ''})"
        annotation = py_type + ("" if field.required else " | None")
        model_fields.append(f"    {name}: Mapped[{annotation}] = mapped_column({column})")
        migration_fields.append(
            f"        sa.Column({name!r}, sa.{column}, nullable={not field.required}),"
        )
        constraints = ["strict=True"]
        attrs = [f'type="{html_type}"']
        if field.required and field.type != "boolean":
            attrs.append("required")
        value = f"form.{name}"
        if field.type == "string":
            if field.required:
                constraints.append("min_length=1")
            constraints.append(f"max_length={field.max_length}")
            attrs.append(f'maxlength="{field.max_length}"')
            initial = "''"
            if not field.required:
                value += " || null"
        elif field.type == "integer":
            constraints.extend(["ge=-2147483648", "le=2147483647"])
            attrs.append('min="-2147483648" max="2147483647" step="1"')
            initial = "''"
            value = f"Number(form.{name})"
            if not field.required:
                value = f"form.{name} === '' ? null : {value}"
        else:
            initial = "false" if field.required else "null"
        create_args = constraints if field.required else ["default=None", *constraints]
        update_args = (
            ["default_factory=lambda: None", *constraints] if field.required else create_args
        )
        schema_fields.append(f"    {name}: {annotation} = Field({', '.join(create_args)})")
        update_fields.append(f"    {name}: {annotation} = Field({', '.join(update_args)})")
        binding = f'id="{module_id}-{name}" v-model="form.{name}"'
        control = f"<input {binding} {' '.join(attrs)} />"
        if field.type == "boolean" and not field.required:
            control = (
                f'<select {binding}><option :value="null">Unset</option>'
                '<option :value="true">Yes</option><option :value="false">No</option></select>'
            )
        form_fields.append(
            f'      <label for="{module_id}-{name}">{label}</label>\n      {control}'
        )
        header_cells.append(f'<th scope="col">{label}</th>')
        row_cells.append(f"<td>{{{{ row.{name} ?? '—' }}}}</td>")
        form_defaults.append(f"    {name}: row?.{name} ?? {initial},")
        form_values.append(f"    {name}: {value},")

    manifest = {
        "schema_version": 1,
        "id": module_id,
        "version": declaration.version,
        "requires": {"auth": "^1.0.0"},
        "router": f"app.modules.{module_id}.router",
        "models": [f"app.modules.{module_id}.models"],
        "permissions": {read_permission: ["user", "admin"], write_permission: ["admin"]},
        "operations": {
            f"{module_id}_list": read_permission,
            f"{module_id}_get": read_permission,
            f"{module_id}_create": write_permission,
            f"{module_id}_update": write_permission,
            f"{module_id}_delete": write_permission,
        },
        "frontend": [
            {
                "path": f"/{module_id}",
                "name": module_id,
                "component": f"modules/{module_id}/{component_name}View.vue",
                "permission": read_permission,
                "label": raw_title,
            }
        ],
        "migrations": [f"src/app/modules/{module_id}/migrations"],
    }
    ModuleManifest.model_validate(manifest)
    values = {
        "MODULE_ID": module_id,
        "TITLE": _vue_text(raw_title),
        "TITLE_JSON": json.dumps(raw_title),
        "VERSION": declaration.version,
        "TABLE": table,
        "SQL_IMPORTS": ", ".join(sorted(sql_imports)),
        "ENDPOINT": endpoint,
        "READ_PERMISSION": read_permission,
        "WRITE_PERMISSION": write_permission,
        "MODEL_FIELDS": "\n".join(model_fields),
        "MIGRATION_FIELDS": "\n".join(migration_fields),
        "SCHEMA_FIELDS": "\n".join(schema_fields),
        "UPDATE_FIELDS": "\n".join(update_fields),
        "FORM_FIELDS": "\n".join(form_fields),
        "COLUMNS": "".join(header_cells),
        "ROW_CELLS": "".join(row_cells),
        "FORM_VALUES": "\n".join(form_values),
        "FORM_DEFAULTS": "\n".join(form_defaults),
        "TYPE_NAME": component_name,
        "COMPONENT_NAME": component_name,
        "PYTHON_MODULE": f"app.modules.{module_id}.router",
    }
    templates = {
        f"src/app/modules/{module_id}/models.py": "models.py.tpl",
        f"src/app/modules/{module_id}/schemas.py": "schemas.py.tpl",
        f"src/app/modules/{module_id}/service.py": "service.py.tpl",
        f"src/app/modules/{module_id}/router.py": "router.py.tpl",
        f"src/app/modules/{module_id}/migrations/0002_{module_id}.py": "migration.py.tpl",
        f"src/app/modules/{module_id}/tests/test_{module_id}.py": "test_module.py.tpl",
        f"web/src/modules/{module_id}/{component_name}View.vue": "view.vue.tpl",
        f"web/src/modules/{module_id}/{component_name}Form.vue": "form.vue.tpl",
        f"web/src/modules/{module_id}/menu.ts": "menu.ts.tpl",
        f"sdk/src/{module_id}.ts": "sdk.ts.tpl",
        f"permissions/{module_id}.json": "permissions.json.tpl",
    }
    files = {
        path: _template(template, values).encode("utf-8") for path, template in templates.items()
    }
    files[f"modules/{module_id}.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    files[f"src/app/modules/{module_id}/__init__.py"] = b""
    files[f"src/app/modules/{module_id}/migrations/__init__.py"] = b""
    return files, manifest


def _config_with_module(original: bytes, module_id: str) -> bytes:
    """Only insert strings. Reparse to verify that no other TOML value changed."""
    text = original.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    config = tomllib.loads(text)
    if "modules" not in config:
        text += newline + "[modules]" + newline
    modules = config.setdefault("modules", {})
    if not isinstance(modules, dict):
        raise ValueError("Expected a [modules] table")
    for key, value in (("enabled", module_id), ("manifests", f"modules/{module_id}.json")):
        existing = modules.get(key, [])
        if not isinstance(existing, list) or any(not isinstance(x, str) for x in existing):
            raise ValueError(f"Expected an array of strings for modules.{key}")
        if value in existing:
            raise ValueError(f"Module is already registered: {module_id}")
        if key not in modules:
            header = re.search(
                r"(?m)^[ \t]*\[[ \t]*modules[ \t]*\][ \t]*(?:#.*)?(?:\r?\n|\Z)", text
            )
            if not header:
                raise ValueError("Registration requires an explicit [modules] table")
            pos = header.end()
            prefix = "" if header[0].endswith("\n") else newline
            text = text[:pos] + f"{prefix}{key} = [{json.dumps(value)}]{newline}" + text[pos:]
            modules[key] = [value]
        else:
            # Match only complete array assignments, including multiline arrays. A
            # closing bracket in a comment or quoted string cannot pass the reparse.
            modules[key] = [*existing, value]
            text = _append_registration(text, key, value, config)
        if tomllib.loads(text) != config:
            raise ValueError(f"Cannot safely edit modules.{key}")
    return text.encode("utf-8")


def _append_registration(text: str, key: str, value: str, expected: dict) -> str:
    assignment = rf"(?m)^[ \t]*{key}[ \t]*=[ \t]*\["
    for start in re.finditer(assignment, text):
        for closing in re.finditer(r"(?m)\](?=[ \t]*(?:#.*)?\r?$)", text[start.end() :]):
            pos = start.end() + closing.start()
            for separator in (", ", ""):
                candidate = text[:pos] + separator + json.dumps(value) + text[pos:]
                try:
                    if tomllib.loads(candidate) == expected:
                        return candidate
                except tomllib.TOMLDecodeError:
                    continue
            # A well-formed array ends here. Do not scan unrelated following tables.
            try:
                tomllib.loads(text[start.start() : pos + 1])
            except tomllib.TOMLDecodeError:
                continue
            break
    raise ValueError(f"Cannot safely edit modules.{key}")


def generate_module(
    declaration, root: str | Path = ".", *, dry_run: bool = False
) -> GenerationPlan:
    """Generate a CRUD module and register it in ``cmstack.toml``.

    ``dry_run=True`` validates the declaration, root and all destinations, then
    returns the planned relative paths without creating or changing anything.
    Existing generated files are never replaced.
    """
    model = ModuleDeclaration.model_validate(declaration)
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ValueError("Project root must be an existing directory")
    config_path = root_path / "cmstack.toml"
    if not config_path.is_file() or config_path.resolve() != config_path:
        raise ValueError("Project root must contain a cmstack.toml file")
    files, manifest = _build(model)
    original = config_path.read_bytes()
    config_bytes = _config_with_module(original, model.id)
    files["cmstack.toml"] = config_bytes
    targets = {}
    for relative, content in files.items():
        target = root_path / relative
        if target.resolve() != target:
            raise ValueError(f"Destination escapes project or uses linked paths: {relative}")
        if relative != "cmstack.toml" and target.exists():
            raise ValueError(f"Destination already exists: {relative}")
        if any(parent.exists() and not parent.is_dir() for parent in target.parents):
            raise ValueError(f"Destination parent is not a directory: {relative}")
        targets[relative] = (target, content)
    plan = GenerationPlan(model.id, tuple(files), dry_run, manifest)
    if dry_run:
        return plan

    # Create all source files with exclusive creation. The registration file is
    # replaced only after source writes have completed successfully.
    written: list[Path] = []
    try:
        for relative, (target, content) in targets.items():
            if relative == "cmstack.toml":
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.resolve() != target:
                raise ValueError(f"Destination escapes project: {relative}")
            with target.open("xb") as stream:
                written.append(target)
                stream.write(content)
        temporary = config_path.with_name("cmstack.toml.module-generator.tmp")
        with temporary.open("xb") as stream:
            written.append(temporary)
            stream.write(config_bytes)
        if config_path.resolve() != config_path or config_path.read_bytes() != original:
            raise ValueError("cmstack.toml changed during module generation")
        temporary.replace(config_path)
    except Exception:
        for path in reversed(written):
            path.unlink(missing_ok=True)
        raise
    return plan


def plan_module(declaration, root: str | Path = ".") -> GenerationPlan:
    """Validate and return a generation plan without writing files."""
    return generate_module(declaration, root, dry_run=True)
