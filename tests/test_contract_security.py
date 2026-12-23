from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import PASSWORD, sign_in
from fastapi.testclient import TestClient
from reference.accounts import create_account
from reference.auth import hash_slots
from reference.main import create_app


def test_contract_errors_are_problem_json(client):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["x-request-id"] == response.json()["request_id"]
    schema = client.get("/openapi.json").json()
    assert list(schema["paths"]["/api/v1/items"]["post"]["responses"]["422"]["content"]) == [
        "application/problem+json"
    ]


def test_secure_production_cookie(client, settings):
    secure = replace(settings, production=True, origin="https://testserver")
    with TestClient(create_app(secure), base_url="https://testserver") as app:
        app.headers["origin"] = "https://testserver"
        response = app.post("/api/v1/auth/login", json={"username": "alice", "password": PASSWORD})
        assert response.status_code == 200
        cookie = response.headers["set-cookie"].lower()
        assert "__host-" in cookie and "secure" in cookie and "httponly" in cookie
        assert "domain=" not in cookie
        assert app.get("/api/v1/auth/session").status_code == 200
        assert app.get("/docs").status_code == 404


def test_password_hash_concurrency_has_backpressure(client):
    assert hash_slots.acquire(blocking=False)
    assert hash_slots.acquire(blocking=False)
    try:
        response = client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": PASSWORD}
        )
        assert response.status_code == 429
    finally:
        hash_slots.release()
        hash_slots.release()


def test_offline_provisioning_preserves_existing_credentials(client, monkeypatch):
    monkeypatch.setenv("CM_ACCOUNT_PASSWORD", PASSWORD)
    create_account(SimpleNamespace(username="new_account", role="user"))
    with pytest.raises(SystemExit, match="already exists"):
        create_account(SimpleNamespace(username="new_account", role="admin"))
    response = sign_in(client, "new_account")
    assert response.json()["user"]["role"] == "user"
