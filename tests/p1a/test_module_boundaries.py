import json
import os
import subprocess
import sys
from pathlib import Path

from cmstack.manifest import ModuleManifest
from cmstack.module_install import install_wheel, materialize
from cmstack.project import migration_metadata


def test_each_module_is_optional_in_fresh_process():
    root = Path(__file__).resolve().parents[2]
    application = Path(os.getenv("CM_SYSTEM_APP", root / "examples/system-admin"))
    names = ["users", "rbac", "menus", "configuration", "dictionaries", "audit"]
    code = """
import json,sys
from cmstack.project import assemble_project
app=assemble_project()
print(json.dumps({'loaded':sorted(n for n in sys.modules if n.startswith('cmstack_official.')),'paths':list(app.openapi()['paths'])}))
"""
    for enabled in [[], *[[n] for n in names], names]:
        env = {
            **os.environ,
            "CM_MODULES": ",".join(["auth", *enabled]),
            "CM_ENV": "test",
            "CM_SQLITE_JOURNAL": "DELETE",
        }
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=application,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(result.stdout)
        for name in set(names) - set(enabled):
            assert not any(
                m == f"cmstack_official.{name}" or m.startswith(f"cmstack_official.{name}.")
                for m in data["loaded"]
            ), data
        if not enabled:
            assert not any("/system/" in p for p in data["paths"])


def test_template_rejects_path_escape_without_writing(tmp_path):
    bundle = {
        "manifest": ModuleManifest(id="test", version="1.0.0").model_dump(),
        "files": {"../escape": "x"},
    }
    import pytest

    with pytest.raises(ValueError):
        materialize(bundle, lambda p: b"bad", tmp_path)
    assert not list(tmp_path.iterdir())


def test_install_preserves_owned_assets_before_running_pip(tmp_path, monkeypatch):
    import zipfile

    import pytest

    project = tmp_path / "app"
    project.mkdir()
    owned = project / "owned.txt"
    owned.write_text("User-owned content", encoding="utf-8")
    wheel = tmp_path / "example-1.0.0-py3-none-any.whl"
    called = []
    monkeypatch.setattr("cmstack.module_install.subprocess.run", lambda *a, **kw: called.append(a))
    for destination in ["owned.txt", "../escape.txt"]:
        bundle = {
            "manifest": {"id": "example", "version": "1.0.0"},
            "files": {destination: "asset.txt"},
        }
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("example/cmstack-module.json", json.dumps(bundle))
            archive.writestr("example/asset.txt", "Untrusted replacement")
        with pytest.raises(ValueError):
            install_wheel(wheel, project)
        assert not called
        assert owned.read_text(encoding="utf-8") == "User-owned content"
        assert not (tmp_path / "escape.txt").exists()


def test_migration_metadata_excludes_other_app(system_app):
    from cmstack.database import Base
    from sqlalchemy import Column, Integer, Table

    table = Table(
        "unrelated_business",
        Base.metadata,
        Column("id", Integer, primary_key=True),
        extend_existing=True,
    )
    try:
        assert "unrelated_business" not in migration_metadata().tables
    finally:
        Base.metadata.remove(table)
