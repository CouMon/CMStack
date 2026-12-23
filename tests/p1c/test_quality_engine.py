import os
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from cmstack.quality_engine import CHECKS, report_json, run_quality_checks, select_checks
from cmstack.scaffold import create_project

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("web/src/pages/Home.vue", {"typecheck", "frontend-build", "playwright"}),
        (
            "web/src/generated/schema.d.ts",
            {"contracts", "typecheck", "frontend-build", "playwright"},
        ),
        ("src/app/main.py", {"pytest", "ruff", "contracts"}),
        ("tests/test_home.py", {"pytest", "ruff"}),
        ("tests/browser/home.spec.ts", {"playwright"}),
        ("migrations/versions/0001_create.py", {"pytest", "ruff", "database"}),
        (
            "src/app/modules/orders/migrations/0002_orders.py",
            {"pytest", "ruff", "contracts", "database"},
        ),
        ("src/app/modules/orders/models.py", {"pytest", "ruff", "contracts", "database"}),
        ("apps/reference/migrations/env.py", {"pytest", "ruff", "database"}),
        (
            "packages/cmstack/src/cmstack/studio_engine.py",
            {"pytest", "ruff", "contracts"},
        ),
        ("tests/p2c/test_studio_engine_ui_api.py", {"pytest", "ruff"}),
        ("alembic.ini.old", set()),
        ("../src/app/main.py", set()),
    ],
)
def test_scaffold_and_reference_scopes(path, expected, tmp_path):
    assert {item.id for item in select_checks([path], tmp_path)} == expected


def test_mixed_changes_never_silently_drop_backend_suites(tmp_path):
    toolkit = "packages/cmstack/src/cmstack/quality_engine.py"
    assert select_checks([toolkit, "web/src/Home.vue"], tmp_path)[0].command[-1] == "tests/p1c"
    mixed = select_checks([toolkit, "tests/p1a/test_users.py"], tmp_path)
    assert mixed[0].command[-2:] == ("tests/p1a", "tests/p1c")
    for path in ["src/app/main.py", "tests/test_other.py", "tests/--collect-only"]:
        assert select_checks([toolkit, path], tmp_path)[0].command == CHECKS[0].command


def test_cmstudio_engine_uses_p2c_regression_scope(tmp_path):
    selected = select_checks(["packages/cmstack/src/cmstack/studio_engine.py"], tmp_path)
    pytest_check = next(check for check in selected if check.id == "pytest")
    assert pytest_check.command[-1] == "tests/p2c"


@pytest.mark.parametrize(
    "path",
    [
        "tools/p3a_release.py",
        "tools/p3a_release_hygiene.py",
        "tools/p3a_start.py",
        "tests/p3a/test_release_packaging.py",
    ],
)
def test_p3a_release_paths_use_p3a_regression_scope(path, tmp_path):
    selected = select_checks([path], tmp_path)
    pytest_check = next(check for check in selected if check.id == "pytest")
    assert pytest_check.command[-1] == "tests/p3a"


def test_full_run_includes_every_command_and_keeps_diagnostics_private(tmp_path):
    def runner(command, **options):
        assert options["cwd"] == tmp_path.resolve()
        assert options["shell"] is False
        if "pytest" in command:
            assert "tests/p1c" not in command
            return subprocess.CompletedProcess(command, 0, "3 passed in 0.42s", "")
        if "playwright" in command:
            raise OSError("private-diagnostic")
        if "contracts" in command:
            assert command == [sys.executable, "-m", "cmstack.cli", "contracts", "--check", "--sdk"]
            return subprocess.CompletedProcess(
                command, 1, "private-diagnostic", "private-diagnostic"
            )
        return subprocess.CompletedProcess(command, 0, "private-diagnostic", "")

    report = run_quality_checks([], tmp_path, full=True, runner=runner)
    assert report["full"] and report["skipped"] == []
    assert report["status"] == "FAIL"
    assert {item["id"]: item["status"] for item in report["checks"]} == {
        "pytest": "PASS",
        "ruff": "PASS",
        "database": "PASS",
        "contracts": "FAIL",
        "typecheck": "PASS",
        "frontend-build": "PASS",
        "playwright": "UNVERIFIED",
    }
    assert "private-diagnostic" not in report_json(report)


@pytest.mark.parametrize(
    ("check", "code", "output"),
    [
        ("pytest", 0, "1 passed, 2 skipped in 0.1s"),
        ("pytest", 0, "1 xfailed in 0.1s"),
        ("pytest", 5, "no tests ran in 0.01s"),
        ("pytest", 1, "python: No module named pytest"),
        ("pytest", 4, "ERROR: file or directory not found: tests/p1c"),
        ("playwright", 0, "\x1b[33m2 skipped\x1b[39m"),
        ("playwright", 1, "Error: No tests found"),
        ("playwright", 0, ""),
        ("playwright", 1, "browserType.launch: Executable doesn't exist at private-diagnostic"),
    ],
)
def test_incomplete_test_evidence_never_becomes_a_pass(tmp_path, check, code, output):
    def runner(command, **options):
        if check in command:
            return subprocess.CompletedProcess(command, code, output, "private-diagnostic")
        return subprocess.CompletedProcess(command, 0, "", "")

    path = "tests/test_home.py" if check == "pytest" else "tests/browser/home.spec.ts"
    report = run_quality_checks([path], tmp_path, runner=runner)
    assert report["status"] == report["checks"][0]["status"] == "UNVERIFIED"
    assert "private-diagnostic" not in report_json(report)


def test_real_pytest_discovers_nested_scaffold_tests_and_reports_skips(tmp_path, monkeypatch):
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    test = tmp_path / "src/app/modules/orders/tests/test_orders.py"
    test.parent.mkdir(parents=True)
    test.write_text("def test_orders():\n    assert True\n", encoding="utf-8")
    checks = run_quality_checks([test], tmp_path)["checks"]
    assert [check["id"] for check in checks] == ["pytest", "ruff"]
    assert checks[0]["status"] == "PASS"
    assert "1 passed" in checks[0]["evidence"]

    test.write_text(
        "import pytest\n\ndef test_orders():\n    pytest.skip('private-diagnostic')\n",
        encoding="utf-8",
    )
    report = run_quality_checks([test], tmp_path)
    assert report["checks"][0]["status"] == "UNVERIFIED"
    assert "1 skipped" in report["checks"][0]["evidence"]
    assert "private-diagnostic" not in report_json(report)


def test_real_scaffold_migration_check_detects_drift_without_applying_it(tmp_path, monkeypatch):
    # Use the shipped Alembic environment and auth migration on an isolated SQLite file.
    wheel = tmp_path / "core.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("cmstack-0.2.2.dist-info/RECORD", "")
    project = tmp_path / "sample"
    create_project(
        SimpleNamespace(
            directory=project,
            name="sample",
            framework_wheel=wheel,
            cmvue_package=None,
            sdk_package=None,
        )
    )
    database = tmp_path / "app.db"
    monkeypatch.setenv("CM_DATABASE_URL", f"sqlite:///{database.as_posix()}")
    monkeypatch.setenv("CM_ENV", "test")
    source_path = str(ROOT / "packages/cmstack/src")
    existing_pythonpath = os.environ.get("PYTHONPATH")
    pythonpath = os.pathsep.join(
        path for path in (source_path, existing_pythonpath) if path
    )
    monkeypatch.setenv("PYTHONPATH", pythonpath)
    subprocess.run(
        [sys.executable, "-m", "cmstack.cli", "migrate"],
        cwd=project,
        check=True,
    )
    assert run_quality_checks(["alembic.ini"], project)["status"] == "PASS"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE unexpected (id INTEGER PRIMARY KEY)")
    report = run_quality_checks(["alembic.ini"], project)
    assert report["status"] == "FAIL"
    assert report["checks"][0]["command"] == [
        sys.executable,
        "-m",
        "cmstack.cli",
        "migrate",
        "--check",
    ]
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT * FROM unexpected").fetchall() == []
