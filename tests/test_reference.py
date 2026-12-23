import time

import pytest
from alembic import command
from alembic.config import Config
from cmstack.config import Settings
from cmstack.database import sqlite_wal_fixed
from cmstack.modules import Module, load_modules
from conftest import PASSWORD, sign_in
from reference.main import create_app
from reference.models import LoginSession, User
from sqlalchemy import select, text, update


def test_auth_lifecycle_and_cookie(client):
    assert client.get("/api/v1/items").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.headers["content-type"].startswith("application/problem+json")
    r = sign_in(client)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    raw_cookie = client.cookies.get("cmstack_session")
    assert client.get("/api/v1/auth/session").json()["user"]["username"] == "alice"
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/session").status_code == 401
    client.cookies.set("cmstack_session", raw_cookie)
    assert client.get("/api/v1/auth/session").status_code == 401


def test_crud_ownership_and_conflicts(client):
    sign_in(client)
    created = client.post("/api/v1/items", json={"title": "one", "description": "persistent"})
    assert created.status_code == 201
    item = created.json()
    path = f"/api/v1/items/{item['id']}"
    assert client.get(path).json()["description"] == "persistent"
    assert client.get("/api/v1/items").json()["items"][0]["id"] == item["id"]
    changed = {"title": "two", "description": "changed", "status": "done", "version": 1}
    updated = client.patch(path, json=changed)
    assert updated.status_code == 200 and updated.json()["version"] == 2
    assert client.patch(path, json=changed).status_code == 409
    assert client.delete(path + "?version=1").status_code == 409
    sign_in(client, "bob")
    assert client.get(path).status_code == 404
    assert client.patch(path, json={**changed, "version": 2}).status_code == 404
    assert client.delete(path + "?version=2").status_code == 404
    assert client.get("/api/v1/items").json()["items"] == []
    sign_in(client, "admin")
    assert client.get(path).status_code == 200
    assert client.delete(path + "?version=2").status_code == 204
    assert client.get(path).status_code == 404


def test_csrf_origin_and_input_bounds(client):
    sign_in(client)
    token = client.headers.pop("x-csrf-token")
    assert client.post("/api/v1/items", json={"title": "blocked"}).status_code == 403
    client.headers["x-csrf-token"] = token
    assert (
        client.post(
            "/api/v1/items", json={"title": "blocked"}, headers={"origin": "https://evil.invalid"}
        ).status_code
        == 403
    )
    for body in (
        {"title": " "},
        {"title": "x", "owner_id": "forged"},
        {"title": "x", "status": "bad"},
    ):
        assert client.post("/api/v1/items", json=body).status_code == 422
    assert client.get("/api/v1/items?limit=101").status_code == 422
    assert client.get("/api/v1/items/not-a-uuid").status_code == 422
    assert client.post("/api/v1/items", content=b"x" * 65537).status_code == 413
    secret = "do-not-echo-password" * 20
    r = client.post("/api/v1/auth/login", json={"username": "alice", "password": secret})
    assert r.status_code == 422 and secret not in r.text


def test_sessions_hashed_rotated_expired_and_disabled(client):
    sign_in(client)
    old = client.cookies.get("cmstack_session")
    with client.app.state.sessions() as db:
        assert all(row.token_hash != old for row in db.scalars(select(LoginSession)))
    sign_in(client)
    current = client.cookies.get("cmstack_session")
    client.cookies.clear()
    client.cookies.set("cmstack_session", old)
    assert client.get("/api/v1/auth/session").status_code == 401
    client.cookies.clear()
    client.cookies.set("cmstack_session", current)
    with client.app.state.sessions() as db:
        db.execute(update(LoginSession).values(expires_at=int(time.time()) - 1))
        db.commit()
    assert client.get("/api/v1/auth/session").status_code == 401
    sign_in(client)
    with client.app.state.sessions() as db:
        db.execute(update(User).where(User.username == "alice").values(disabled=1))
        db.commit()
    assert client.get("/api/v1/items").status_code == 401


def test_login_lockout_and_ip_limit(client):
    for _ in range(5):
        assert (
            client.post(
                "/api/v1/auth/login", json={"username": "alice", "password": "bad"}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PASSWORD}
        ).status_code
        == 401
    )
    for _ in range(15):
        last = client.post("/api/v1/auth/login", json={"username": "unknown", "password": "bad"})
    assert last.status_code == 429


def test_migrations_durability_and_restart(client, settings):
    sign_in(client)
    item = client.post("/api/v1/items", json={"title": "survives restart"}).json()
    cookie = client.cookies.get("cmstack_session")
    from fastapi.testclient import TestClient

    with TestClient(create_app(settings)) as second:
        second.cookies.set("cmstack_session", cookie)
        assert second.get(f"/api/v1/items/{item['id']}").status_code == 200
    command.upgrade(Config("alembic.ini"), "head")
    command.check(Config("alembic.ini"))
    if settings.database_url.startswith("sqlite"):
        with client.app.state.engine.connect() as conn:
            assert conn.scalar(text("pragma synchronous")) == 2
            assert conn.scalar(text("pragma foreign_keys")) == 1


def test_module_disable_preserves_data(client, settings):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    with TestClient(create_app(replace(settings, enabled_modules=("auth",)))) as app:
        assert app.get("/api/v1/items").status_code == 404
        assert app.get("/health/ready").status_code == 200
    command.check(Config("alembic.ini"))


def test_pagination_and_rollback(client):
    sign_in(client)
    for n in range(3):
        assert client.post("/api/v1/items", json={"title": f"row {n}"}).status_code == 201
    page = client.get("/api/v1/items?limit=2").json()
    assert len(page["items"]) == 2 and page["next_offset"] == 2
    last = client.get("/api/v1/items?limit=2&offset=2").json()
    assert len(last["items"]) == 1 and last["next_offset"] is None
    with client.app.state.sessions() as db:
        db.execute(update(User).where(User.username == "alice").values(disabled=1))
        db.rollback()
    assert client.get("/api/v1/items").status_code == 200


def test_module_validation_and_wal_guard():
    from fastapi import FastAPI

    with pytest.raises(ValueError, match="not enabled"):
        create_app(Settings(enabled_modules=("items",)))
    with pytest.raises(ValueError, match="cycle"):
        load_modules(
            FastAPI(),
            {"a": Module("a", "missing", ("b",)), "b": Module("b", "missing", ("a",))},
            ("a", "b"),
        )
    assert sqlite_wal_fixed((3, 51, 3)) and sqlite_wal_fixed((3, 50, 7))
    assert not sqlite_wal_fixed((3, 51, 2)) and not sqlite_wal_fixed((3, 45, 1))


def test_production_https_required(monkeypatch):
    monkeypatch.setenv("CM_ENV", "production")
    monkeypatch.setenv("CM_ORIGIN", "http://example.com")
    with pytest.raises(ValueError, match="HTTPS"):
        Settings.from_env()
