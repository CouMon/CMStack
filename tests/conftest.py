import json
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cmstack.config import Settings
from cmstack.database import make_engine, session_factory
from fastapi.testclient import TestClient
from reference.auth import hasher
from reference.main import create_app
from reference.models import User
from sqlalchemy import text

PASSWORD = "Local-test-password-42!"


def postgres_url():
    if os.getenv("CM_TEST_POSTGRES_URL"):
        return os.environ["CM_TEST_POSTGRES_URL"]
    local = Path(".local/postgres.json")
    if local.exists():
        d = json.loads(local.read_text(encoding="utf-8"))
        return f"postgresql+psycopg://cmstack:{d['password']}@127.0.0.1:{d['port']}/cmstack_test"
    return None


@pytest.fixture(params=["sqlite", "postgresql"])
def settings(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    else:
        url = postgres_url()
        if not url:
            pytest.skip("PostgreSQL not configured; NOT a database PASS")
        if not url.split("?")[0].endswith("/cmstack_test"):
            pytest.fail("Test URL must target dedicated cmstack_test database")
        engine = make_engine(Settings(database_url=url))
        with engine.begin() as conn:
            conn.execute(text("DROP SCHEMA public CASCADE"))
            conn.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    monkeypatch.setenv("CM_DATABASE_URL", url)
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.setenv("CM_ORIGIN", "http://testserver")
    monkeypatch.setenv("CM_ENV", "development")
    command.upgrade(Config("alembic.ini"), "head")
    return Settings(database_url=url, origin="http://testserver", sqlite_journal="DELETE")


@pytest.fixture
def client(settings):
    engine = make_engine(settings)
    with session_factory(engine)() as db:
        encoded = hasher.hash(PASSWORD)
        for name, role in (("alice", "user"), ("bob", "user"), ("admin", "admin")):
            db.add(User(id=str(uuid.uuid4()), username=name, password_hash=encoded, role=role))
        db.commit()
    engine.dispose()
    with TestClient(create_app(settings)) as client:
        client.headers["origin"] = settings.origin
        yield client


def sign_in(client, username="alice"):
    r = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.headers["x-csrf-token"] = r.json()["csrf_token"]
    return r
