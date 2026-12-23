"""Project-owned configuration. Framework imports never name a consuming app."""

import json
import os
import tomllib
from importlib import import_module
from pathlib import Path

from .manifest import ModuleManifest, order_modules


def configuration(root=Path(".")):
    return tomllib.loads((root / "cmstack.toml").read_text(encoding="utf-8"))


def catalog(root=Path(".")):
    config = configuration(root)
    result = {}
    for name in config.get("modules", {}).get("manifests", []):
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Manifest path escapes project")
        declaration = ModuleManifest.model_validate_json(path.read_text(encoding="utf-8"))
        if declaration.id in result:
            raise ValueError(f"Duplicate module registration: {declaration.id}")
        result[declaration.id] = declaration
    return result


def enabled_modules(root=Path(".")):
    value = os.getenv("CM_MODULES")
    return (
        tuple(filter(None, value.split(",")))
        if value is not None
        else tuple(configuration(root).get("modules", {}).get("enabled", []))
    )


def write_module_state(config, enabled, manifests, root=Path(".")):
    # JSON arrays and quoted strings are valid TOML values.
    path = root / "cmstack.toml"
    text = path.read_text(encoding="utf-8")
    import re

    section = (
        "[modules]\nenabled = "
        + json.dumps(enabled)
        + "\nmanifests = "
        + json.dumps(manifests)
        + "\n"
    )
    text = re.sub(r"(?ms)^\[modules\]\n.*?(?=^\[|\Z)", "", text)
    temporary = path.with_suffix(".toml.tmp")
    temporary.write_text(text.rstrip() + "\n\n" + section, encoding="utf-8")
    temporary.replace(path)


def migration_config(path="alembic.ini", root=Path(".")):
    from alembic.config import Config

    config = Config(str(root / path))
    locations = [str((root / config.get_main_option("script_location")).resolve() / "versions")]
    for declaration in catalog(root).values():
        for relative in declaration.migrations:
            location = (root / relative).resolve()
            if not location.is_relative_to(root.resolve()) or not location.is_dir():
                raise ValueError(f"Invalid module migration directory: {relative}")
            locations.append(str(location))
    if len(locations) > 1:
        config.set_main_option("version_locations", os.pathsep.join(locations))
        config.set_main_option("version_path_separator", "os")
    return config


def migration_heads(root=Path(".")):
    # Read literal revision metadata without importing Alembic or executing any
    # disabled module's migration code in the API process.
    import ast
    import configparser

    ini = configparser.ConfigParser(defaults={"here": str(root.resolve())})
    ini.read(root / "alembic.ini", encoding="utf-8")
    base = root / ini["alembic"]["script_location"] / "versions"
    locations = [
        base,
        *(root / path for module in catalog(root).values() for path in module.migrations),
    ]
    revisions, parents = set(), set()
    for location in locations:
        if not location.resolve().is_relative_to(root.resolve()) or not location.is_dir():
            raise ValueError(f"Invalid migration directory: {location}")
        for path in sorted(location.glob("*.py")):
            fields = {}
            for node in ast.parse(path.read_text(encoding="utf-8")).body:
                names = (
                    node.targets
                    if isinstance(node, ast.Assign)
                    else ([node.target] if isinstance(node, ast.AnnAssign) else [])
                )
                for name in names:
                    if isinstance(name, ast.Name) and name.id in {"revision", "down_revision"}:
                        fields[name.id] = ast.literal_eval(node.value)
            if "revision" not in fields:
                continue
            revision = fields["revision"]
            if revision in revisions:
                raise ValueError(f"Duplicate migration revision: {revision}")
            revisions.add(revision)
            parent = fields.get("down_revision")
            parents.update([parent] if isinstance(parent, str) else parent or [])
    if parents - revisions:
        raise ValueError("Missing installed migration parent")
    return sorted(revisions - parents)


def assemble_project(settings=None):
    from dataclasses import replace

    from .application import create_application
    from .config import Settings

    settings = settings or Settings.from_env()
    settings = replace(settings, enabled_modules=enabled_modules())
    config = configuration()
    return create_application(
        settings,
        catalog(),
        migration_heads(),
        title=config.get("project", {}).get("name", "CMStack Application"),
    )


def import_models_for_migrations(root=Path(".")):
    """Explicit migration tooling includes disabled installed schema to preserve data."""
    for declaration in catalog(root).values():
        for entry in declaration.models:
            import_module(entry)


def validate_project(root=Path("."), database="sqlite"):
    declarations = catalog(root)
    return order_modules(declarations, enabled_modules(root), database)


def migration_metadata(root=Path(".")):
    """Only this application's installed declarations participate in autogeneration."""
    from sqlalchemy import MetaData

    from .database import Base

    import_models_for_migrations(root)
    entries = {entry for declaration in catalog(root).values() for entry in declaration.models}
    metadata = MetaData()
    for mapper in sorted(Base.registry.mappers, key=lambda item: item.local_table.name):
        if mapper.class_.__module__ in entries:
            mapper.local_table.to_metadata(metadata)
    return metadata
