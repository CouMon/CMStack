import json
import time

from alembic import command
from cmstack.config import Settings
from cmstack.database import make_engine, session_factory
from cmstack.project import assemble_project, migration_config
from cmstack.recovery import backup_database, restore_database
from fastapi.testclient import TestClient
from sqlalchemy import select

from .conftest import PASSWORD, sign_in


def role(client, name, permissions, user_id):
    response = client.post("/api/v1/system/rbac/roles", json={"name": name})
    assert response.status_code == 201, response.text
    key = response.json()["id"]
    assert (
        client.put(
            f"/api/v1/system/rbac/roles/{key}/permissions", json={"permissions": permissions}
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/system/rbac/users/{user_id}/roles", json={"role_ids": [key]}
        ).status_code
        == 200
    )
    return key


def test_rbac_isolation_multiple_roles_and_immediate_revocation(system_app):
    client, app, ids, _ = system_app
    sign_in(client)
    key = role(client, "User reader", ["users.read"], ids["alice"])
    second = client.post("/api/v1/system/rbac/roles", json={"name": "Dictionary reader"}).json()[
        "id"
    ]
    assert (
        client.put(
            f"/api/v1/system/rbac/roles/{second}/permissions",
            json={"permissions": ["dictionaries.read"]},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/api/v1/system/rbac/users/{ids['alice']}/roles", json={"role_ids": [key, second]}
        ).status_code
        == 200
    )
    with TestClient(app) as reader:
        reader.headers["origin"] = "http://testserver"
        sign_in(reader, "alice")
        assert reader.get("/api/v1/system/users").status_code == 200
        assert reader.get("/api/v1/system/dictionaries/categories").status_code == 200
        assert (
            reader.post(
                "/api/v1/system/users", json={"username": "escape", "password": PASSWORD}
            ).status_code
            == 403
        )
        assert (
            reader.put(
                f"/api/v1/system/rbac/roles/{key}/permissions",
                json={"permissions": ["rbac.manage"]},
            ).status_code
            == 403
        )
        menus = reader.get("/api/v1/system/menus").json()
        assert {m["module"] for m in menus} == {"users", "dictionaries"}
        assert (
            client.put(
                f"/api/v1/system/rbac/roles/{key}/permissions", json={"permissions": []}
            ).status_code
            == 200
        )
        assert reader.get("/api/v1/system/users").status_code == 403
        assert (
            client.patch(
                f"/api/v1/system/rbac/roles/{second}",
                json={"name": "Dictionary reader", "enabled": False},
            ).status_code
            == 200
        )
        assert reader.get("/api/v1/system/dictionaries/categories").status_code == 403
        assert reader.get("/api/v1/system/menus").json() == []
    sign_in(client, "bob")
    assert client.get("/api/v1/system/users").status_code == 403
    assert client.get("/api/v1/system/rbac/effective").json() == {"permissions": []}


def test_users_disable_reset_revoke_and_protected_accounts(system_app):
    client, app, ids, _ = system_app
    sign_in(client)
    response = client.post(
        "/api/v1/system/users",
        json={"username": "new.user", "display_name": "New user", "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    user = response.json()
    assert "password" not in json.dumps(user)
    role(client, "read", ["users.read"], user["id"])
    with TestClient(app) as target:
        target.headers["origin"] = "http://testserver"
        sign_in(target, "new.user")
        assert client.post(f"/api/v1/system/users/{user['id']}/revoke-sessions").status_code == 204
        assert target.get("/api/v1/auth/session").status_code == 401
        sign_in(target, "new.user")
        reset = client.post(
            f"/api/v1/system/users/{user['id']}/reset-password",
            json={"password": "Replacement-password-42!"},
        )
        assert reset.status_code == 204, reset.text
        assert target.get("/api/v1/auth/session").status_code == 401
        assert (
            target.post(
                "/api/v1/auth/login", json={"username": "new.user", "password": PASSWORD}
            ).status_code
            == 401
        )
        sign_in(target, "new.user", "Replacement-password-42!")
        assert (
            client.patch(
                f"/api/v1/system/users/{user['id']}",
                json={"username": "new.user", "display_name": "Changed", "disabled": True},
            ).status_code
            == 200
        )
        assert target.get("/api/v1/auth/session").status_code == 401
        assert (
            target.post(
                "/api/v1/auth/login",
                json={"username": "new.user", "password": "Replacement-password-42!"},
            ).status_code
            == 401
        )
    assert (
        client.patch(
            f"/api/v1/system/users/{ids['owner']}",
            json={"username": "owner", "display_name": "", "disabled": True},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/system/users", json={"username": "new.user", "password": PASSWORD}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/system/users",
            json={"username": "rogue", "password": PASSWORD, "role": "admin"},
        ).status_code
        == 422
    )


def test_csrf_origin_unknown_permissions_and_pagination(system_app):
    client, _, ids, _ = system_app
    sign_in(client)
    assert (
        client.post(
            "/api/v1/system/rbac/roles",
            json={"name": "blocked"},
            headers={"origin": "https://evil.invalid"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/system/rbac/roles", json={"name": "blocked"}, headers={"x-csrf-token": "wrong"}
        ).status_code
        == 403
    )
    key = role(client, "valid", [], ids["alice"])
    assert (
        client.put(
            f"/api/v1/system/rbac/roles/{key}/permissions", json={"permissions": ["unknown.grant"]}
        ).status_code
        == 422
    )
    first = client.get("/api/v1/system/users?limit=1").json()
    second = client.get("/api/v1/system/users?limit=1&offset=1").json()
    assert first["next_offset"] == 1 and first["items"][0]["id"] != second["items"][0]["id"]
    assert client.get("/api/v1/system/users?limit=101").status_code == 422


def test_user_rename_conflict_does_not_disable_or_revoke(system_app):
    client, app, ids, _ = system_app
    sign_in(client)
    with TestClient(app) as target:
        target.headers["origin"] = "http://testserver"
        sign_in(target, "alice")
        response = client.patch(
            f"/api/v1/system/users/{ids['alice']}",
            json={"username": "bob", "display_name": "Conflict", "disabled": True},
        )
        assert response.status_code == 409
        assert target.get("/api/v1/auth/session").status_code == 200
        row = next(
            x for x in client.get("/api/v1/system/users").json()["items"] if x["id"] == ids["alice"]
        )
        assert row["username"] == "alice" and not row["disabled"]


def test_all_modules_deny_ungranted_reads_and_mutations(system_app):
    client, _, ids, _ = system_app
    sign_in(client, "bob")
    for endpoint in [
        "users",
        "rbac/roles",
        "rbac/permissions",
        "menus/manage",
        "configuration",
        "dictionaries/categories",
        "dictionaries/entries",
        "audit",
    ]:
        response = client.get("/api/v1/system/" + endpoint)
        assert response.status_code == 403, (endpoint, response.text)
    for method, endpoint, body in [
        ("POST", "users", {"username": "forbidden", "password": PASSWORD}),
        (
            "PATCH",
            "users/" + ids["alice"],
            {"username": "alice", "display_name": "X", "disabled": True},
        ),
        ("POST", "users/" + ids["alice"] + "/reset-password", {"password": PASSWORD}),
        ("POST", "users/" + ids["alice"] + "/revoke-sessions", None),
        ("POST", "rbac/roles", {"name": "forbidden"}),
        ("PUT", "rbac/users/" + ids["bob"] + "/roles", {"role_ids": []}),
        ("PUT", "menus/users", {"label": "forbidden"}),
        (
            "POST",
            "configuration",
            {"key": "forbidden", "category": "x", "kind": "integer", "default_value": 1},
        ),
        ("POST", "dictionaries/categories", {"code": "forbidden", "label": "X"}),
        ("POST", "dictionaries/entries", {"category": "x", "value": "x", "label": "X"}),
        ("POST", "audit/retention", {"days": 7}),
    ]:
        response = client.request(method, "/api/v1/system/" + endpoint, json=body)
        assert response.status_code == 403, (endpoint, response.text)
        assert response.headers["content-type"].startswith("application/problem+json")
    assert client.get("/api/v1/system/menus").json() == []


def test_configuration_types_defaults_and_secret_protection(system_app, monkeypatch):
    client, _, _, engine = system_app
    sign_in(client)
    for kind, value in [
        ("integer", 12),
        ("boolean", False),
        ("json", {"x": [1]}),
        ("string", "default"),
    ]:
        r = client.post(
            "/api/v1/system/configuration",
            json={"key": kind, "category": "general", "kind": kind, "default_value": value},
        )
        assert r.status_code == 201, r.text
        assert r.json()["value"] == value
    assert (
        client.put("/api/v1/system/configuration/integer", json={"value": True}).status_code == 422
    )
    assert (
        client.put("/api/v1/system/configuration/integer", json={"value": 15}).json()["value"] == 15
    )
    assert client.post("/api/v1/system/configuration/integer/reset").json()["value"] == 12
    assert (
        client.post(
            "/api/v1/system/configuration",
            json={
                "key": "invalid",
                "category": "secret",
                "kind": "string",
                "sensitive": True,
                "default_value": "plain-secret",
            },
        ).status_code
        == 422
    )
    r = client.post(
        "/api/v1/system/configuration",
        json={
            "key": "secret",
            "category": "secret",
            "kind": "string",
            "sensitive": True,
            "default_value": {"env": "APP_SECRET_EXAMPLE"},
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["value"] is None and r.json()["default_value"] is None
    monkeypatch.setenv("APP_SECRET_EXAMPLE", "unexposed-secret")
    from cmstack_official.configuration.values import resolve

    with session_factory(engine)() as db:
        assert resolve(db, "secret") == "unexposed-secret"
    assert "unexposed-secret" not in client.get("/api/v1/system/configuration").text
    assert "APP_SECRET_EXAMPLE" not in client.get("/api/v1/system/configuration").text
    assert "unexposed-secret" not in client.get("/api/v1/system/audit").text


def test_dictionary_order_state_and_menus(system_app):
    client, _, _, _ = system_app
    sign_in(client)
    assert (
        client.post(
            "/api/v1/system/dictionaries/categories", json={"code": "status", "label": "Status"}
        ).status_code
        == 201
    )
    for value, order in [("later", 10), ("first", 1)]:
        assert (
            client.post(
                "/api/v1/system/dictionaries/entries",
                json={"category": "status", "value": value, "label": value, "order": order},
            ).status_code
            == 201
        )
    data = client.get("/api/v1/system/dictionaries/entries?category=status").json()
    assert [x["value"] for x in data["items"]] == ["first", "later"]
    item = data["items"][0]
    key = item.pop("id")
    item["enabled"] = False
    assert client.put(f"/api/v1/system/dictionaries/entries/{key}", json=item).status_code == 200
    assert len(client.get("/api/v1/system/dictionaries/entries").json()["items"]) == 1
    assert (
        client.put(
            "/api/v1/system/dictionaries/categories/status",
            json={"code": "status", "label": "Status", "enabled": False},
        ).status_code
        == 200
    )
    assert client.get("/api/v1/system/dictionaries/entries").json()["items"] == []
    assert (
        len(client.get("/api/v1/system/dictionaries/entries?active_only=false").json()["items"])
        == 2
    )
    assert (
        client.put(
            "/api/v1/system/menus/users", json={"label": "Accounts", "order": -10, "enabled": True}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/system/menus").json()[0]["label"] == "Accounts"
    assert (
        client.put(
            "/api/v1/system/menus/users", json={"label": "Accounts", "enabled": False}
        ).status_code
        == 200
    )
    assert "users" not in {x["name"] for x in client.get("/api/v1/system/menus").json()}
    assert client.put("/api/v1/system/menus/arbitrary", json={"label": "escape"}).status_code == 404


def test_audit_redaction_transaction_and_retention(system_app):
    client, _, ids, engine = system_app
    sign_in(client)
    from cmstack_official.audit.events import redact
    from cmstack_official.audit.models import Event

    assert redact({"password": "no", "nested": {"token": "no"}, "value": "no"}) == {
        "password": "[REDACTED]",
        "nested": {"token": "[REDACTED]"},
        "value": "[REDACTED]",
    }
    client.post("/api/v1/system/users", json={"username": "audited", "password": PASSWORD})
    events = client.get("/api/v1/system/audit?action=users.create").json()["items"]
    assert len(events) == 1 and events[0]["actor_id"] == ids["owner"] and events[0]["request_id"]
    assert PASSWORD not in json.dumps(events)
    assert (
        client.post(
            "/api/v1/system/users", json={"username": "audited", "password": PASSWORD}
        ).status_code
        == 409
    )
    assert len(client.get("/api/v1/system/audit?action=users.create").json()["items"]) == 1
    with session_factory(engine)() as db:
        for i in range(3):
            db.add(
                Event(
                    id=f"expired-{i}",
                    created_at=int(time.time()) - 100 * 86400,
                    actor_id=ids["owner"],
                    action="old",
                    target="test",
                    request_id="test",
                    changes={},
                )
            )
        db.commit()
    result = client.post("/api/v1/system/audit/retention", json={"days": 90, "batch_size": 2})
    assert result.status_code == 200 and result.json()["deleted"] == 2 and result.json()["more"]
    assert client.post("/api/v1/system/audit/retention", json={"days": 90}).json()["deleted"] == 1
    assert client.post("/api/v1/system/audit/retention", json={"days": 0}).status_code == 422


def test_migration_check_and_disabled_data_preservation(system_app, monkeypatch):
    client, _, _, engine = system_app
    sign_in(client)
    assert (
        client.post(
            "/api/v1/system/dictionaries/categories", json={"code": "kept", "label": "Keep"}
        ).status_code
        == 201
    )
    command.check(migration_config())
    monkeypatch.setenv("CM_MODULES", "auth")
    app = assemble_project()
    assert not any("/system/" in p for p in app.openapi()["paths"])
    assert app.state.permission_resolver is None and app.state.audit_sink is None
    from cmstack_official.dictionaries.models import Category

    with session_factory(engine)() as db:
        assert db.scalar(select(Category.code).where(Category.code == "kept")) == "kept"
    command.check(migration_config())


def test_backup_and_verified_restore(system_app, tmp_path):
    client, _, _, engine = system_app
    sign_in(client)
    assert (
        client.post(
            "/api/v1/system/dictionaries/categories", json={"code": "durable", "label": "Durable"}
        ).status_code
        == 201
    )
    url = engine.url.render_as_string(hide_password=False)
    archive = tmp_path / "system.backup"
    backup_database(url, archive)
    if engine.dialect.name == "sqlite":
        destination = str(tmp_path / "restored.db")
    else:
        import uuid

        destination = "p1a_recovery_" + uuid.uuid4().hex[:12]
    receipt = restore_database(url, archive, destination)
    assert receipt["restore_verified"]
    from cmstack.recovery import verify_receipt
    from cmstack_official.dictionaries.models import Category
    from sqlalchemy import text

    verify_receipt(url, archive)
    recovery_url = (
        "sqlite:///" + destination.replace("\\", "/")
        if engine.dialect.name == "sqlite"
        else engine.url.set(database=destination).render_as_string(hide_password=False)
    )
    restored = make_engine(Settings(database_url=recovery_url, sqlite_journal="DELETE"))
    try:
        with session_factory(restored)() as recovered:
            assert recovered.get(Category, "durable").label == "Durable"
            assert (
                len(recovered.execute(text("select version_num from alembic_version")).all()) == 6
            )
    finally:
        restored.dispose()


def test_dictionary_index_upgrade_preserves_existing_records(system_app, tmp_path):
    from cmstack.recovery import verify_receipt
    from sqlalchemy import inspect

    client, _, _, engine = system_app
    sign_in(client)
    assert (
        client.post(
            "/api/v1/system/dictionaries/categories", json={"code": "upgrade", "label": "Keep"}
        ).status_code
        == 201
    )
    entry = client.post(
        "/api/v1/system/dictionaries/entries",
        json={"category": "upgrade", "value": "keep", "label": "Preserve", "order": 1},
    ).json()
    command.downgrade(migration_config(), "p1a_dictionaries_001")
    assert "ix_sys_dictionary_entries_order_id" not in {
        index["name"] for index in inspect(engine).get_indexes("sys_dictionary_entries")
    }
    archive = tmp_path / "pre-index.backup"
    url = engine.url.render_as_string(hide_password=False)
    backup_database(url, archive)
    destination = (
        str(tmp_path / "pre-index-restored.db")
        if engine.dialect.name == "sqlite"
        else "p1a_index_restore_" + __import__("uuid").uuid4().hex[:10]
    )
    restore_database(url, archive, destination)
    verify_receipt(url, archive)
    command.upgrade(migration_config(), "heads")
    command.check(migration_config())
    response = client.get("/api/v1/system/dictionaries/entries?category=upgrade")
    assert response.status_code == 200 and response.json()["items"] == [entry]
    assert "ix_sys_dictionary_entries_order_id" in {
        index["name"] for index in inspect(engine).get_indexes("sys_dictionary_entries")
    }
