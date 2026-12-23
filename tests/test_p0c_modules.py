"""P0-C module boundaries and tooling safety, without new runtime services."""

import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from cmstack.context import write_context
from cmstack.contracts import breaking_changes, export_contract
from cmstack.manifest import ModuleManifest, matches_version, order_modules
from cmstack.project import migration_heads
from cmstack.recovery import backup_database, restore_database, verify_receipt
from cmstack.scaffold import add_module, create_project


def scaffold(tmp_path, monkeypatch):
    root = tmp_path / "application"
    create_project(
        SimpleNamespace(
            directory=root,
            name="isolated-app",
            framework_wheel=Path(__file__).resolve().parents[1]
            / "dist/p1a/cmstack-0.2.1-py3-none-any.whl",
            cmvue_package=None,
            sdk_package=None,
        )
    )
    monkeypatch.chdir(root)
    return root


def test_create_default_does_not_use_sdk_archive_as_framework(tmp_path, monkeypatch):
    import cmstack.scaffold as generator

    wheel = (
        Path(__file__).resolve().parents[1] / "dist/p1a/cmstack-0.2.1-py3-none-any.whl"
    )
    carried = []

    def carry_installed(target):
        carried.append(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(wheel, target)

    monkeypatch.setattr(generator, "installed_framework_wheel", carry_installed)
    root = tmp_path / "default-app"
    create_project(
        SimpleNamespace(
            directory=root,
            name="default-app",
            framework_wheel=None,
            cmvue_package=None,
            sdk_package=None,
        )
    )
    installed_name = f"cmstack-{generator.__version__}-py3-none-any.whl"
    assert carried == [root / "vendor" / installed_name]
    assert (root / "vendor" / installed_name).is_file()
    assert (root / "vendor/cmstack-sdk-0.1.0.tgz").is_file()
    assert f"pip install --no-deps vendor/{installed_name}" in (root / "README.md").read_text()


def test_graph_before_import_and_version_validation():
    a = ModuleManifest(
        id="a", version="1.0.0", router="not_installed.router", requires={"b": "^1.0.0"}
    )
    b = ModuleManifest(id="b", version="1.1.0")
    assert [m.id for m in order_modules({"a": a, "b": b}, ["a", "b"])] == ["b", "a"]
    with pytest.raises(ValueError, match="not enabled"):
        order_modules({"a": a, "b": b}, ["a"])
    with pytest.raises(ValueError, match="version mismatch"):
        order_modules({"a": a, "b": b.model_copy(update={"version": "2.0.0"})}, ["a", "b"])
    with pytest.raises(ValueError, match="cycle"):
        order_modules({"a": a, "b": b.model_copy(update={"requires": {"a": "^1.0.0"}})}, ["a", "b"])
    with pytest.raises(ValueError, match="Unsupported database"):
        order_modules({"b": b.model_copy(update={"databases": ["sqlite"]})}, ["b"], "postgresql")
    with pytest.raises(ValueError):
        ModuleManifest(id="x", version="1.0.0", requires={"a": ">=1.0.0,garbage"})
    assert matches_version("0.2.9", "^0.2.0")
    assert not matches_version("0.3.0", "^0.2.0")


def test_disabled_module_has_no_route_import_or_migration_execution(tmp_path, monkeypatch):
    root = scaffold(tmp_path, monkeypatch)
    add_module(SimpleNamespace(name="inventory", disable=False, enable=False))
    revision = root / "src/app/modules/inventory/migrations/0002_inventory.py"
    revision.write_text(
        revision.read_text() + "\nraise RuntimeError('must not execute at startup')\n"
    )
    assert migration_heads() == ["0002_inventory"]
    add_module(SimpleNamespace(name="inventory", disable=True, enable=False))
    from cmstack.project import assemble_project

    app = assemble_project()
    assert all("inventory" not in path for path in app.openapi()["paths"])
    assert "inventory/Inventory.vue" not in (root / "web/src/generated/routes.ts").read_text()
    assert revision.is_file()
    write_context(check=True)
    with pytest.raises(ValueError, match="not enabled"):
        order_modules(
            {
                "auth": ModuleManifest(id="auth", version="1.0.0"),
                "inventory": ModuleManifest(
                    id="inventory", version="1.0.0", requires={"auth": "^1.0.0"}
                ),
            },
            ["inventory"],
        )


def test_recovery_rejects_tamper_before_creating_destination(tmp_path):
    live = tmp_path / "live.db"
    with closing(sqlite3.connect(live)) as connection:
        connection.execute("create table sample(value text)")
        connection.execute("insert into sample values ('durable')")
        connection.commit()
    url = "sqlite:///" + live.as_posix()
    archive = tmp_path / "backup.db"
    backup_database(url, archive)
    verify_receipt(url, archive)
    restored = tmp_path / "restored.db"
    restore_database(url, archive, str(restored))
    with closing(sqlite3.connect(restored)) as connection:
        assert connection.execute("select value from sample").fetchone() == ("durable",)
    archive.write_bytes(archive.read_bytes() + b"tamper")
    rejected = tmp_path / "must-not-exist.db"
    with pytest.raises(ValueError, match="hash"):
        restore_database(url, archive, str(rejected))
    assert not rejected.exists()


def test_contract_removal_security_and_drift(tmp_path):
    old = {
        "paths": {"/stock": {"get": {"operationId": "stock_list", "security": [{"session": []}]}}}
    }
    assert breaking_changes(old, {"paths": {}})
    changed = json.loads(json.dumps(old))
    changed["paths"]["/stock"]["get"]["security"] = []
    assert any("security" in item for item in breaking_changes(old, changed))
    from fastapi import FastAPI

    app = FastAPI()

    @app.get("/stock", operation_id="stock_list")
    def stock():
        return []

    target = tmp_path / "openapi.json"
    export_contract(lambda: app, {"openapi": str(target)})
    target.write_text("{}")
    with pytest.raises(ValueError, match="drift"):
        export_contract(lambda: app, {"openapi": str(target)}, check=True)


def test_protected_operation_cannot_omit_its_permission_dependency(monkeypatch):
    import cmstack.modules as modules
    from cmstack.config import Settings
    from cmstack.modules import assemble_modules
    from fastapi import APIRouter, FastAPI

    router = APIRouter()

    @router.get("/secret", operation_id="secret_read")
    def secret():
        return {"secret": "hidden"}

    monkeypatch.setattr(modules, "import_entry", lambda entry: router)
    app = FastAPI()
    app.state.settings = Settings()
    declaration = ModuleManifest(
        id="secret",
        version="1.0.0",
        router="owned.router",
        permissions={"secret.read": ["admin"]},
        operations={"secret_read": "secret.read"},
    )
    with pytest.raises(ValueError, match="Permission dependency missing"):
        assemble_modules(app, {"secret": declaration}, ["secret"])
    assert "/secret" not in app.openapi()["paths"]


def test_register_owned_manifest_and_reject_incompatible_before_config_write(tmp_path, monkeypatch):
    root = scaffold(tmp_path, monkeypatch)
    path = root / "modules/custom.json"
    path.write_text(ModuleManifest(id="custom", version="1.0.0", core=">=9.0.0").model_dump_json())
    before = (root / "cmstack.toml").read_bytes()
    args = SimpleNamespace(name="custom", manifest=path, enable=False, disable=False)
    with pytest.raises(ValueError, match="Core version incompatible"):
        add_module(args)
    assert (root / "cmstack.toml").read_bytes() == before
    path.write_text(ModuleManifest(id="custom", version="1.0.0").model_dump_json())
    add_module(args)
    assert '"custom"' in (root / "cmstack.toml").read_text()
    write_context(check=True)


def test_reference_factory_respects_project_enabled_list(tmp_path, monkeypatch):
    scaffold(tmp_path, monkeypatch)
    from reference.main import create_app

    app = create_app()
    assert "/api/v1/auth/login" in app.openapi()["paths"]
    assert "/api/v1/items" not in app.openapi()["paths"]


def test_postgres_only_declaration_uses_selected_database_for_context(tmp_path, monkeypatch):
    root = scaffold(tmp_path, monkeypatch)
    monkeypatch.setenv("CM_DATABASE_URL", "postgresql+psycopg://unused@localhost/unused")
    path = root / "modules/pg_only.json"
    path.write_text(
        ModuleManifest(id="pg_only", version="1.0.0", databases=["postgresql"]).model_dump_json()
    )
    add_module(SimpleNamespace(name="pg_only", manifest=path, enable=False, disable=False))
    write_context(check=True)
    add_module(SimpleNamespace(name="pg_only", manifest=None, enable=False, disable=True))
    write_context(check=True)
