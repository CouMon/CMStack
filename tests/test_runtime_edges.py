import subprocess
import sys
from dataclasses import replace

from cmstack.config import Settings
from conftest import PASSWORD, sign_in
from fastapi.testclient import TestClient
from reference.main import create_app


def test_static_routes_do_not_hide_missing_api(client, settings, tmp_path):
    (tmp_path / "index.html").write_text('<div id="app"></div>')
    static = replace(settings, static_dir=tmp_path)
    with TestClient(create_app(static)) as app:
        assert app.get("/workspace/items").status_code == 200
        assert app.get("/api/v1/missing").status_code == 404
        assert app.get("/assets/missing.js").status_code == 404
        assert (
            app.get("/api/v1/missing")
            .headers["content-type"]
            .startswith("application/problem+json")
        )


def test_cross_app_session_isolation(client, settings, tmp_path, monkeypatch):
    import uuid

    from alembic import command
    from alembic.config import Config
    from cmstack.database import make_engine, session_factory
    from reference.auth import hasher
    from reference.models import User

    sign_in(client)
    token = client.cookies.get("cmstack_session")
    other = Settings(
        database_url=f"sqlite:///{(tmp_path / 'other.db').as_posix()}",
        origin="http://testserver",
        app_id="other",
    )
    monkeypatch.setenv("CM_DATABASE_URL", other.database_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine(other)
    with session_factory(engine)() as db:
        db.add(
            User(
                id=str(uuid.uuid4()),
                username="alice",
                password_hash=hasher.hash(PASSWORD),
                role="user",
            )
        )
        db.commit()
    engine.dispose()
    with TestClient(create_app(other)) as app:
        app.cookies.set("cmstack_other", token)
        assert app.get("/api/v1/auth/session").status_code == 401


def test_disabled_module_not_imported_in_fresh_interpreter():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from reference.main import create_app; from cmstack.config import Settings; "
            "create_app(Settings(enabled_modules=('auth',))); assert 'reference.items' not in sys.modules",
        ],
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_unmigrated_database_refuses_start(tmp_path):
    import pytest
    from sqlalchemy.exc import OperationalError

    with pytest.raises(OperationalError):
        with TestClient(
            create_app(Settings(database_url=f"sqlite:///{(tmp_path / 'empty.db').as_posix()}"))
        ):
            pass
