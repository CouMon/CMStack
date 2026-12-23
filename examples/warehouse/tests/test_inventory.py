"""Exercise the independently generated app against actual SQLite/PostgreSQL."""
import os
import sqlite3
import subprocess
import sys
import uuid
from contextlib import closing

import pytest
from alembic import command
from cmstack.auth.models import User
from cmstack.auth.router import hasher
from cmstack.config import Settings
from cmstack.database import make_engine
from cmstack.project import assemble_project, migration_config
from cmstack.recovery import backup_database, restore_database, verify_receipt
from fastapi.testclient import TestClient
from sqlalchemy import text

PASSWORD = "Inventory-local-test-42!"


@pytest.fixture(params=["sqlite", "postgresql"])
def application(request, monkeypatch, tmp_path):
    if request.param == "postgresql":
        url = os.getenv("CM_WAREHOUSE_TEST_POSTGRES_URL")
        if not url:
            pytest.skip("PostgreSQL NOT_RUN: CM_WAREHOUSE_TEST_POSTGRES_URL required")
        assert url.endswith("/warehouse_test"), "Only dedicated warehouse_test may be reset"
        engine = make_engine(Settings(database_url=url))
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        engine.dispose()
    else:
        url = "sqlite:///" + (tmp_path / "app.db").as_posix()
    monkeypatch.setenv("CM_DATABASE_URL", url)
    monkeypatch.setenv("CM_ORIGIN", "http://testserver")
    monkeypatch.setenv("CM_ENV", "test")
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.delenv("CM_MODULES", raising=False)
    command.upgrade(migration_config(), "heads")
    command.check(migration_config())
    app = assemble_project()
    with TestClient(app) as client:
        with app.state.sessions() as db:
            encoded = hasher.hash(PASSWORD)
            for name, role in [("admin", "admin"), ("reader", "user"), ("other", "admin")]:
                db.add(User(id=str(uuid.uuid4()), username=name, role=role, password_hash=encoded))
            db.commit()
        client.headers["origin"] = "http://testserver"
        yield client, app, url


def login(client, username="admin"):
    result = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert result.status_code == 200, result.text
    client.headers["x-csrf-token"] = result.json()["csrf_token"]


def test_inventory_security_conflicts_pagination(application, monkeypatch):
    client, app, url = application
    assert client.get("/api/v1/inventory").status_code == 401
    login(client)
    body = {"sku": "SKU-1", "name": "Stock", "quantity": 5}
    token = client.headers.pop("x-csrf-token")
    assert client.post("/api/v1/inventory", json=body).status_code == 403
    client.headers["x-csrf-token"] = token
    assert client.post("/api/v1/inventory", json=body, headers={"origin": "https://evil.invalid"}).status_code == 403
    assert client.post("/api/v1/inventory", json={**body, "quantity": -1}).status_code == 422
    created = client.post("/api/v1/inventory", json=body)
    assert created.status_code == 201, created.text
    first = created.json()
    assert client.post("/api/v1/inventory", json=body).status_code == 409
    second = client.post("/api/v1/inventory", json={**body, "sku": "SKU-2"}).json()
    path = "/api/v1/inventory/" + first["id"]
    assert client.patch(path, json={**body, "sku": "SKU-2", "version": 1}).status_code == 409
    changed = client.patch(path, json={**body, "quantity": 9, "version": 1})
    assert changed.status_code == 200, changed.text
    assert changed.json()["version"] == 2
    assert client.patch(path, json={**body, "version": 1}).status_code == 409
    assert client.get("/api/v1/inventory?limit=1").json()["next_offset"] == 1
    assert client.get("/api/v1/inventory?offset=1").json()["next_offset"] is None
    assert client.get("/api/v1/inventory/" + str(uuid.uuid4())).status_code == 404
    assert client.get("/api/v1/inventory/not-a-uuid").status_code == 422
    assert client.delete(path + "?version=1").status_code == 409
    assert client.delete(path + "?version=2").status_code == 204
    assert client.get(path).status_code == 404
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/inventory").status_code == 401
    login(client, "reader")
    assert client.get("/api/v1/inventory").json()["items"] == []
    assert client.get("/api/v1/inventory/" + second["id"]).status_code == 404
    assert client.post("/api/v1/inventory", json={**body, "sku": "FORBIDDEN"}).status_code == 403
    # A fresh process with the module disabled does not import business code.
    environment = {**os.environ, "CM_MODULES": "auth"}
    code = "from cmstack.project import assemble_project; import sys; a=assemble_project(); assert 'app.modules.inventory.router' not in sys.modules; assert not any('inventory' in p for p in a.openapi()['paths'])"
    subprocess.run([sys.executable, "-c", code], env=environment, check=True)
    with app.state.engine.connect() as connection:
        assert connection.scalar(text("select count(*) from inventory_items")) == 1
    monkeypatch.setenv("CM_MODULES", "auth")
    with TestClient(assemble_project()) as disabled:
        assert disabled.get("/api/v1/inventory").status_code == 404
    monkeypatch.delenv("CM_MODULES")
    with TestClient(assemble_project()) as restored:
        restored.headers["origin"] = "http://testserver"
        login(restored)
        assert restored.get("/api/v1/inventory/" + second["id"]).status_code == 200


def test_backup_recovery_and_production_gate(application, tmp_path):
    client, app, url = application
    login(client)
    assert client.post("/api/v1/inventory", json={"sku": "BACKUP", "name": "Keep", "quantity": 7}).status_code == 201
    archive = tmp_path / "backup"
    receipt = backup_database(url, archive)
    if url.startswith("sqlite"):
        target = str(tmp_path / "recovered.db")
        restore_database(url, archive, target)
        with closing(sqlite3.connect(target)) as connection:
            assert connection.execute("select quantity from inventory_items").fetchone() == (7,)
    else:
        import psycopg
        from psycopg import sql
        from sqlalchemy.engine import make_url
        parsed = make_url(url)
        assert receipt["restore_verified"] is False
        with pytest.raises(ValueError):
            verify_receipt(url, archive)
        target = "warehouse_recovery_" + uuid.uuid4().hex[:8]
        try:
            restore_database(url, archive, target)
            with psycopg.connect(host=parsed.host, port=parsed.port, user=parsed.username,
                                  password=parsed.password, dbname=target) as recovered:
                assert recovered.execute("select quantity from inventory_items").fetchone() == (7,)
        finally:
            with psycopg.connect(host=parsed.host, port=parsed.port, user=parsed.username,
                                  password=parsed.password, dbname="postgres", autocommit=True) as admin:
                admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(target)))
    verify_receipt(url, archive)
    environment = {**os.environ, "CM_ENV": "production", "CM_ORIGIN": "https://localhost"}
    denied = subprocess.run([sys.executable, "-m", "cmstack.cli", "migrate"], env=environment, capture_output=True)
    assert denied.returncode != 0 and b"requires --backup" in denied.stderr
    # Only schema-admission is exercised here; production WAL is certified on Linux.
    accepted = subprocess.run([sys.executable, "-m", "cmstack.cli", "migrate", "--backup", str(archive)], env=environment, capture_output=True)
    assert accepted.returncode == 0, accepted.stderr
