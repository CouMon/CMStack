"""Exercise Invoice Desk through the application's migrations and HTTP routes."""

import secrets
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from app.main import create_app
from app.modules.invoices import service
from cmstack.auth.models import User
from cmstack.auth.router import hasher
from cmstack.config import Settings
from cmstack.database import make_engine
from cmstack.project import migration_config
from fastapi.testclient import TestClient
from sqlalchemy import text

URL = "/api/v1/invoices"
INVOICE = {"number": "INV-01", "customer": "Example", "amount_cents": 2500, "paid": False}


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.chdir(Path(__file__).resolve().parents[5])
    monkeypatch.setenv("CM_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("CM_ENV", "test")
    monkeypatch.setenv("CM_ORIGIN", "http://testserver")
    monkeypatch.setenv("CM_SQLITE_JOURNAL", "DELETE")
    monkeypatch.delenv("CM_MODULES", raising=False)
    monkeypatch.delenv("CM_STATIC_DIR", raising=False)
    return migration_config()


def test_upgrade_preserves_existing_invoices(database):
    command.upgrade(database, "0002_invoices")
    engine = make_engine(Settings.from_env())
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO invoices_records "
                "(id, owner_id, version, created_at, updated_at, number, customer, amount_cents, paid) "
                "VALUES ('old', 'owner', 3, 1, 2, 'INV-OLD', 'Example', 2500, false)"
            ))
        command.upgrade(database, "head")
        with engine.connect() as conn:
            row = conn.execute(text(
                "SELECT number, owner_id, version, amount_cents, due_date FROM invoices_records"
            )).one()
            assert tuple(row) == ("INV-OLD", "owner", 3, 2500, None)
    finally:
        engine.dispose()


@pytest.fixture
def client(database):
    command.upgrade(database, "head")
    settings = Settings.from_env()
    app = create_app(settings)
    with TestClient(app, base_url=settings.origin, headers={"Origin": settings.origin}) as http:
        yield http


def sign_in(client, username="owner", role="admin"):
    password = secrets.token_urlsafe(24)
    with client.app.state.sessions() as db:
        db.add(User(id=username, username=username, role=role, password_hash=hasher.hash(password)))
        db.commit()
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200
    client.headers["X-CSRF-Token"] = response.json()["csrf_token"]


def create_invoice(client, **fields):
    result = client.post(URL, json={**INVOICE, **fields})
    assert result.status_code == 201
    assert result.json()["due_date"] == fields.get("due_date")
    return result.json()


def test_partial_update_preserves_or_clears_date_and_checks_version(client):
    sign_in(client)
    row = create_invoice(client)
    path = f"{URL}/{row['id']}"
    change = {"version": 1, "due_date": "2028-02-29"}
    for headers, code in (
        ({"Origin": "https://other.invalid"}, "origin_rejected"),
        ({"X-CSRF-Token": ""}, "csrf_rejected"),
    ):
        rejected = client.patch(path, json=change, headers=headers)
        assert rejected.status_code == 403
        assert rejected.json()["code"] == code
    updated = client.patch(path, json=change)
    assert updated.status_code == 200
    assert updated.json()["due_date"] == "2028-02-29"
    assert updated.json()["version"] == 2
    assert client.patch(path, json=change).status_code == 409
    result = client.patch(path, json={"version": 2, "memo": "updated"})
    assert result.json()["due_date"] == "2028-02-29"
    result = client.patch(path, json={"version": 3, "due_date": None})
    assert result.status_code == 200
    assert result.json()["version"] == 4
    assert client.get(path).json()["due_date"] is None


def test_invalid_dates_rejected_on_create_and_patch(client):
    sign_in(client)
    row = create_invoice(client, due_date="2024-02-29")
    path = f"{URL}/{row['id']}"
    for value in ("", "2023-02-29", "2024-2-3", "20240229", "2024-02-29T00:00:00Z", 0, True):
        for response in (
            client.post(URL, json={**INVOICE, "due_date": value}),
            client.patch(path, json={"version": 1, "due_date": value}),
        ):
            assert response.status_code == 422
            assert response.json()["errors"][0]["path"] == ["body", "due_date"]
    assert client.get(URL).json()["items"] == [row]
    assert client.get(URL, params={"overdue": "maybe"}).status_code == 422


def test_overdue_is_owner_scoped_and_filtered_before_pagination(client, monkeypatch):
    class Clock:
        @staticmethod
        def now(tz):
            assert tz == UTC
            return datetime(2030, 1, 1, 0, 0, tzinfo=UTC)

    monkeypatch.setattr(service, "datetime", Clock)
    assert client.get(URL, params={"overdue": True}).status_code == 401
    sign_in(client, "other")
    foreign = create_invoice(client, due_date="2029-12-31")
    sign_in(client)
    assert client.patch(f"{URL}/{foreign['id']}", json={"version": 1, "due_date": None}).status_code == 404
    create_invoice(client, number="paid", due_date="2029-12-31", paid=True)
    create_invoice(client, number="today", due_date="2030-01-01")
    create_invoice(client, number="later", due_date="2030-01-02")
    create_invoice(client, number="undated", due_date=None)
    first = create_invoice(client, number="late-1", due_date="2029-12-31")
    second = create_invoice(client, number="late-2", due_date="2029-12-30")
    expected = sorted([first, second], key=lambda item: item["id"])
    unfiltered = client.get(URL).json()
    assert len(unfiltered["items"]) == 6
    assert client.get(URL, params={"overdue": False}).json() == unfiltered
    params = {"overdue": True, "limit": 1}
    assert client.get(URL, params=params).json() == {"items": expected[:1], "next_offset": 1}
    assert client.get(URL, params={**params, "offset": 1}).json() == {
        "items": expected[1:], "next_offset": None,
    }
    sign_in(client, "reader", "user")
    assert client.get(URL, params=params).json() == {"items": [], "next_offset": None}
    assert client.post(URL, json={**INVOICE, "due_date": "2029-12-31"}).status_code == 403
