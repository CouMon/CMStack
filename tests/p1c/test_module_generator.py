import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from cmstack.manifest import ModuleManifest
from cmstack.module_generator import generate_module
from pydantic import ValidationError


def project(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cmstack.toml").write_text(
        '[application]\nfactory = "app.main:create_app"\n\n'
        '[modules]\nenabled = ["auth"]\nmanifests = ["modules/auth.json"]\n',
        encoding="utf-8",
    )
    return root


def declaration():
    return {
        "id": "invoices",
        "title": "Invoices",
        "fields": [
            {"name": "number", "type": "string", "max_length": 32},
            {"name": "total", "type": "integer", "required": False},
            {"name": "paid", "type": "boolean"},
        ],
    }


def test_dry_run_returns_complete_plan_without_writing(tmp_path):
    root = project(tmp_path)
    plan = generate_module(declaration(), root, dry_run=True)

    assert plan.dry_run
    assert "modules/invoices.json" in plan.files
    assert "cmstack.toml" in plan.files
    assert not (root / "modules").exists()
    assert "invoices" not in (root / "cmstack.toml").read_text(encoding="utf-8")


def test_generate_registers_manifest_and_materializes_sources(tmp_path):
    root = project(tmp_path)
    plan = generate_module(declaration(), root)

    manifest = ModuleManifest.model_validate_json(
        (root / "modules/invoices.json").read_text(encoding="utf-8")
    )
    assert manifest.id == "invoices"
    assert manifest.router == "app.modules.invoices.router"
    assert manifest.operations["invoices_list"] == "invoices.read"
    assert manifest.operations["invoices_get"] == "invoices.read"
    config = (root / "cmstack.toml").read_text(encoding="utf-8")
    assert '"invoices"' in config
    assert '"modules/invoices.json"' in config
    assert (root / "src/app/modules/invoices/service.py").is_file()
    assert (root / "web/src/modules/invoices/InvoicesView.vue").is_file()
    assert not plan.dry_run
    assert json.loads((root / "permissions/invoices.json").read_text())["invoices.read"] == [
        "user",
        "admin",
    ]


def test_generated_python_sources_compile_and_import(tmp_path, monkeypatch):
    root = project(tmp_path)
    generate_module(declaration(), root)
    source_root = root / "src"
    monkeypatch.syspath_prepend(str(source_root))

    for source in (source_root / "app/modules/invoices").rglob("*.py"):
        compile(source.read_text(encoding="utf-8"), str(source), "exec")

    from app.modules.invoices.router import router
    from app.modules.invoices.schemas import RecordUpdate

    update = RecordUpdate(total=42, version=3)
    assert update.model_dump(exclude_unset=True) == {"total": 42, "version": 3}
    assert RecordUpdate(total=None, version=3).model_dump(exclude_unset=True) == {
        "total": None,
        "version": 3,
    }
    for fields in ({"number": None}, {"paid": None}, {"number": ""}, {"total": 2**31}):
        with pytest.raises(ValidationError):
            RecordUpdate(version=3, **fields)
    assert RecordUpdate.model_json_schema()["properties"]["number"]["type"] == "string"
    assert {route.path for route in router.routes} >= {
        "/api/v1/invoices",
        "/api/v1/invoices/{record_id}",
    }
    assert {route.operation_id for route in router.routes} >= {
        "invoices_list",
        "invoices_get",
        "invoices_create",
        "invoices_update",
        "invoices_delete",
    }


def test_generated_test_checks_actual_manifest_and_router(tmp_path):
    root = project(tmp_path)
    generate_module(declaration(), root)
    (root / "modules/auth.json").write_text('{"id":"auth","version":"1.0.0"}', encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(root / "src"), *sys.path]))
    command = [sys.executable, "-m", "pytest", "-q", "src/app/modules/invoices/tests"]
    subprocess.run(command, cwd=root, env=env, check=True)
    manifest = root / "modules/invoices.json"
    data = json.loads(manifest.read_bytes())
    data["operations"]["invoices_update"] = "invoices.read"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    result = subprocess.run(command, cwd=root, env=env, capture_output=True)
    assert result.returncode == 1
    assert b"invoices.read" in result.stdout


def test_registration_keeps_custom_keys_comments_multiline_arrays_and_crlf(tmp_path):
    root = project(tmp_path)
    config = root / "cmstack.toml"
    original = (
        "[other]\r\nenabled = ['other']\r\n"
        "[modules] # preserve header\r\n"
        "enabled = [\r\n  'auth', # keep this ] comment\r\n]\r\n"
        "custom = { nested = true } # custom value\r\n"
        "manifests = ['modules/auth.json'] # registry\r\n"
        "[modules.options]\r\nvalue = 23\r\n"
    )
    config.write_bytes(original.encode())
    generate_module(declaration(), root)
    actual = config.read_bytes().decode()
    assert actual.replace('"invoices"', "").replace(', "modules/invoices.json"', "") == original
    modules = tomllib.loads(actual)["modules"]
    assert modules["enabled"] == ["auth", "invoices"]
    assert modules["manifests"] == ["modules/auth.json", "modules/invoices.json"]


def test_registration_failure_rolls_back_sources_and_temporary_file(tmp_path, monkeypatch):
    root = project(tmp_path)
    config = root / "cmstack.toml"
    original = config.read_bytes()
    plan = generate_module(declaration(), root, dry_run=True)

    def interrupted_replace(self, target):
        assert target == config
        raise OSError("replace failed")

    monkeypatch.setattr(Path, "replace", interrupted_replace)
    with pytest.raises(OSError, match="replace failed"):
        generate_module(declaration(), root)
    assert config.read_bytes() == original
    assert not (root / "cmstack.toml.module-generator.tmp").exists()
    assert not any((root / path).exists() for path in plan.files if path != "cmstack.toml")


def test_concurrent_config_edit_is_preserved(tmp_path, monkeypatch):
    root = project(tmp_path)
    config = root / "cmstack.toml"
    edited = config.read_bytes() + b"# edited during generation\n"
    original_open = Path.open

    def open_with_edit(self, mode="r", *args, **kwargs):
        if self.name == "cmstack.toml.module-generator.tmp" and mode == "xb":
            config.write_bytes(edited)
        return original_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_with_edit)
    with pytest.raises(ValueError, match="changed during"):
        generate_module(declaration(), root)
    assert config.read_bytes() == edited
    assert not (root / "modules/invoices.json").exists()
    assert not (root / "cmstack.toml.module-generator.tmp").exists()


@pytest.mark.parametrize("name", ["from", "class", "metadata", "model_dump", "model_config"])
def test_reserved_python_names_fail_before_generation(tmp_path, name):
    root = project(tmp_path)
    invalid = declaration()
    invalid["fields"][0]["name"] = name
    with pytest.raises(ValueError, match="Reserved field name"):
        generate_module(invalid, root)
    with pytest.raises(ValueError, match="Reserved module ID"):
        generate_module({**declaration(), "id": "class"}, root)
    assert not (root / "src").exists()


def test_collision_is_detected_before_any_write(tmp_path):
    root = project(tmp_path)
    occupied = root / "src/app/modules/invoices/models.py"
    occupied.parent.mkdir(parents=True)
    occupied.write_text("user-owned", encoding="utf-8")
    original_config = (root / "cmstack.toml").read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="already exists"):
        generate_module(declaration(), root)

    assert occupied.read_text(encoding="utf-8") == "user-owned"
    assert (root / "cmstack.toml").read_text(encoding="utf-8") == original_config
    assert not (root / "modules/invoices.json").exists()


def test_rejects_symlinked_destination_outside_project(tmp_path):
    root = project(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / "src").symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"symlink creation is unavailable: {error}")

    with pytest.raises(ValueError, match="escapes project"):
        generate_module(declaration(), root, dry_run=True)


def test_declaration_rejects_duplicate_and_reserved_fields(tmp_path):
    root = project(tmp_path)
    invalid = declaration()
    invalid["fields"].append({"name": "number"})

    with pytest.raises(ValueError):
        generate_module(invalid, root, dry_run=True)

    invalid = declaration()
    invalid["fields"].append({"name": "owner_id"})
    with pytest.raises(ValueError):
        generate_module(invalid, root, dry_run=True)
