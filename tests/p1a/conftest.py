"""P1-A runs only against its own independent app and dedicated databases."""

import os
import uuid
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

PASSWORD = "P1A-test-password-42!"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(params=["sqlite", "postgresql"])
def system_app(request, tmp_path, monkeypatch):
    application = Path(os.getenv("CM_SYSTEM_APP", ROOT / "examples/system-admin")).resolve()
    monkeypatch.chdir(application)
    if request.param == "sqlite":
        url = "sqlite:///" + (tmp_path / "system.db").as_posix()
    else:
        url = os.getenv("CM_P1A_POSTGRES_URL")
        if not url:
            pytest.skip("Dedicated P1-A PostgreSQL unavailable; NOT PASS")
        if not url.split("?")[0].endswith("/cmstack_p1a_test"):
            pytest.fail("Only cmstack_p1a_test is allowed")
        engine = make_engine(Settings(database_url=url))
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    monkeypatch.setenv("CM_DATABASE_URL", url)
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.setenv("CM_ORIGIN", "http://testserver")
    monkeypatch.setenv("CM_ENV", "test")
    monkeypatch.delenv("CM_MODULES", raising=False)
    command.upgrade(migration_config(), "heads")
    engine = make_engine(Settings.from_env())
    encoded = hasher.hash(PASSWORD)
    ids = {}
    with session_factory(engine)() as db:
        for name, role in [("owner", "admin"), ("alice", "user"), ("bob", "user")]:
            ids[name] = str(uuid.uuid4())
            db.add(User(id=ids[name], username=name, password_hash=encoded, role=role, disabled=0))
        db.commit()
    app = assemble_project()
    with TestClient(app) as client:
        client.headers["origin"] = "http://testserver"
        yield client, app, ids, engine
    engine.dispose()


def sign_in(client, name="owner", password=PASSWORD):
    response = client.post("/api/v1/auth/login", json={"username": name, "password": password})
    assert response.status_code == 200, response.text
    client.headers["x-csrf-token"] = response.json()["csrf_token"]
    return response
