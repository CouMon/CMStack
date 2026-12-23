from __future__ import annotations

import json
import sys
from pathlib import Path

from tools import p3a_start


def test_state_round_trip_and_stop_is_owned(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "app"
    (app / ".cmstack").mkdir(parents=True)
    state = {
        "schema": "cmstack.p3a-start",
        "app": str(app),
        "processes": [{"name": "api", "pid": 1201}, {"name": "frontend", "pid": 1202}],
    }
    (app / p3a_start.STATE_NAME).write_text(json.dumps(state), encoding="utf-8")
    seen: list[int] = []
    monkeypatch.setattr(p3a_start, "_windows_only", lambda: None)
    monkeypatch.setattr(p3a_start, "_process_alive", lambda pid: pid in {1201, 1202})
    monkeypatch.setattr(p3a_start, "_terminate_pid", lambda pid: seen.append(pid) or True)
    result = p3a_start.stop(app)
    assert result["status"] == "STOPPED"
    assert seen == [1201, 1202]
    assert not (app / p3a_start.STATE_NAME).exists()


def test_start_rejects_existing_owned_process_before_touching_ports(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "app"
    (app / "web").mkdir(parents=True)
    (app / "cmstack.toml").write_text("[application]\n", encoding="utf-8")
    (app / "web/package.json").write_text("{}", encoding="utf-8")
    (app / p3a_start.STATE_NAME).parent.mkdir(parents=True)
    (app / p3a_start.STATE_NAME).write_text(
        json.dumps({"schema": "cmstack.p3a-start", "processes": [{"pid": 44}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(p3a_start, "_windows_only", lambda: None)
    monkeypatch.setattr(p3a_start, "_process_alive", lambda pid: pid == 44)
    try:
        p3a_start.start(app, Path(sys.executable), 8000, 5173)
    except SystemExit as exc:
        assert "already owns" in str(exc)
    else:
        raise AssertionError("expected owned-process refusal")


def test_api_environment_prepends_generated_source_and_preserves_existing(
    tmp_path: Path, monkeypatch
) -> None:
    app = tmp_path / "generated-app"
    generated_main = app / "src/app/main.py"
    generated_main.parent.mkdir(parents=True)
    generated_main.write_text("app = None\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "shared-tools"))
    base_env = {"CM_DATABASE_URL": "sqlite:///isolated.db"}

    api_env = p3a_start._api_environment(app, base_env)

    assert api_env["PYTHONPATH"].split(";") == [
        str(app / "src"),
        str(tmp_path / "shared-tools"),
    ]
    assert "PYTHONPATH" not in base_env
    assert api_env["CM_DATABASE_URL"] == "sqlite:///isolated.db"


def test_api_environment_leaves_non_generated_app_path_unchanged(tmp_path: Path, monkeypatch) -> None:
    app = tmp_path / "other-app"
    (app / "src").mkdir(parents=True)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "shared-tools"))

    api_env = p3a_start._api_environment(app, {"CM_ENV": "development"})

    assert "PYTHONPATH" not in api_env
