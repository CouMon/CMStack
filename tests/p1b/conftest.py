import json
import os
import shutil
from pathlib import Path

import pytest
from alembic import command
from cmstack.auth.models import User
from cmstack.auth.router import hasher
from cmstack.config import Settings
from cmstack.database import make_engine, session_factory
from cmstack.project import assemble_project, migration_config
from fastapi.testclient import TestClient
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(params=["sqlite", "postgresql"])
def automation(request, tmp_path, monkeypatch):
    root = tmp_path / "automation"
    root.mkdir()
    shutil.copytree(ROOT / "examples/automation-studio/migrations", root / "migrations")
    shutil.copyfile(ROOT / "examples/automation-studio/alembic.ini", root / "alembic.ini")
    (root / "modules").mkdir()
    shutil.copyfile(ROOT / "examples/automation-studio/modules/auth.json", root / "modules/auth.json")
    names = ["auth", "tasks", "files", "notify", "ai", "audit"]
    for name in names[1:]:
        package = ROOT / "packages/modules" / name / "src/cmstack_official" / name
        bundle = json.loads((package / "cmstack-module.json").read_text(encoding="utf-8"))
        (root / f"modules/{name}.json").write_text(json.dumps(bundle["manifest"]))
        for target, source in bundle["files"].items():
            if not target.startswith("migrations/"):
                continue
            path = root / target
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package / source, path)
    (root / "cmstack.toml").write_text(
        '[modules]\nenabled=' + json.dumps(names) + '\nmanifests='
        + json.dumps([f"modules/{name}.json" for name in names]) + '\n'
    )
    monkeypatch.chdir(root)
    monkeypatch.setenv("CM_ENV", "test")
    monkeypatch.setenv("CM_ORIGIN", "http://testserver")
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.setenv("CM_FILES_ROOT", str(tmp_path / "files"))
    monkeypatch.delenv("CM_MODULES", raising=False)
    monkeypatch.delenv("CM_AI_EXTERNAL_ENABLED", raising=False)
    monkeypatch.delenv("CM_NOTIFY_EXTERNAL_ENABLED", raising=False)
    monkeypatch.delenv("CM_PROTOCOL_TEST_LOCAL", raising=False)
    url = "sqlite:///" + (tmp_path / "automation.db").as_posix()
    if request.param == "postgresql":
        url = os.getenv("CM_P1B_POSTGRES_URL")
        if not url:
            pytest.skip("Dedicated P1-B PostgreSQL unavailable; not certified")
        if not url.split("?")[0].endswith("/cmstack_p1b_test"):
            pytest.fail("Only dedicated P1-B database is allowed")
        engine = make_engine(Settings(database_url=url))
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    monkeypatch.setenv("CM_DATABASE_URL", url)
    command.upgrade(migration_config(), "heads")
    engine = make_engine(Settings.from_env())
    with session_factory(engine)() as db:
        for name in ["owner", "other", "reader"]:
            db.add(User(id=name, username=name, password_hash=hasher.hash("Automation-test-42!"),
                        role="user" if name == "reader" else "admin"))
        db.commit()
    with TestClient(assemble_project()) as client:
        client.headers["origin"] = "http://testserver"
        sign_in(client)
        yield client, engine, root
    engine.dispose()


def sign_in(client, name="owner"):
    response = client.post("/api/v1/auth/login", json={
        "username": name, "password": "Automation-test-42!"
    })
    assert response.status_code == 200, response.text
    client.headers["x-csrf-token"] = response.json()["csrf_token"]
