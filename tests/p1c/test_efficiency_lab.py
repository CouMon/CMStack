import json
import subprocess
import sys
from pathlib import Path

import pytest
from cmstack import efficiency_lab
from cmstack.efficiency_lab import TASKS_DIR, finish_record, stable_json, start_record, write_record

from tools import p1c_lab

ROOT = Path(__file__).resolve().parents[2]


def git_workspace(path: Path) -> Path:
    path.mkdir()
    (path / "README.md").write_text("fresh app\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / ".git/info/exclude").write_text("README.md\n", encoding="utf-8")
    return path


def test_task_manifests_are_complete_and_json_serializable():
    assert p1c_lab.start_record is start_record
    tasks = sorted(TASKS_DIR.glob("*.json"))
    assert {path.stem for path in tasks} == {"crud", "module_extension", "ui_adjustment", "bug_fix"}
    for path in tasks:
        task = json.loads(path.read_text(encoding="utf-8"))
        assert task == json.loads((ROOT / "docs/p1c/tasks" / path.name).read_text(encoding="utf-8"))
        assert task["id"] == path.stem
        assert task["prompt"].strip()
        assert len(task["acceptance_criteria"]) >= 4
        assert task["required_evidence"]
    assert (
        "unscorable"
        in json.loads((TASKS_DIR / "bug_fix.json").read_text(encoding="utf-8"))["prompt"]
    )


def test_start_records_exact_context_bytes_and_unknown_values(tmp_path):
    workspace = git_workspace(tmp_path / "app")
    context = tmp_path / "task-context.md"
    context.write_bytes("café\n".encode("utf-8"))
    record = start_record(
        "crud", "trial-01", workspace, [str(context)], None, now="2026-12-14T10:00:00Z"
    )

    assert record["context"]["total_bytes"] == len(context.read_bytes())
    assert record["context"]["files"][0]["sha256"]
    assert record["human_interventions"] is None
    assert record["model_tokens"] is None
    assert record["model_tokens_status"] == "UNAVAILABLE"
    assert stable_json(record) == stable_json(json.loads(stable_json(record)))


def test_finish_records_sorted_git_paths_and_real_check_outcomes(tmp_path):
    workspace = git_workspace(tmp_path / "app")
    record = start_record("ui_adjustment", "trial-02", workspace, [], 1, now="2026-12-14T10:00:00Z")
    (workspace / "test_demo.py").write_text(
        "import os\n\ndef test_demo():\n    assert True\n", encoding="utf-8"
    )
    record = finish_record(
        record,
        ['unit=["python", "-m", "pytest", "-q"]'],
        ['lint=["ruff", "check", "."]'],
        "PASS",
        now="2026-12-14T10:00:12.345Z",
    )

    assert record["wall_time_seconds"] == 12.345
    assert "test_demo.py" in record["git_changed_paths"]
    assert "test_demo.py" in record["newly_dirty_paths"]
    assert record["changed_paths"] == ["test_demo.py"]
    assert record["git_path_attribution_status"] == "PASS"
    assert record["tests"][0]["status"] == "PASS"
    assert record["checks"][0]["status"] == "FAIL"
    assert record["acceptance_status"] == "FAIL"
    assert record["human_interventions"] == 1
    assert record["model_tokens"] is None


def test_dirty_start_does_not_claim_path_attribution(tmp_path):
    workspace = git_workspace(tmp_path / "app")
    (workspace / "already-dirty.txt").write_text("before\n", encoding="utf-8")
    record = start_record("crud", "trial-03", workspace, [], 0, now="2026-12-14T10:00:00Z")
    (workspace / "already-dirty.txt").write_text("after!\n", encoding="utf-8")
    record = finish_record(record, [], [], "UNVERIFIED", None, now="2026-12-14T10:00:01Z")

    assert record["git_changed_paths"] == ["already-dirty.txt"]
    assert record["newly_dirty_paths"] == []
    assert record["git_path_attribution_status"] == "UNVERIFIED"
    assert record["file_changes"]["modified"] == ["already-dirty.txt"]


def test_cli_start_finish_emits_machine_readable_record(tmp_path):
    workspace = tmp_path / "app"
    workspace.mkdir()
    report = workspace / "run.json"
    (workspace / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    start = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/p1c_lab.py"),
            "start",
            "bug_fix",
            "--run-id",
            "cli-01",
            "--workspace",
            str(workspace),
            "--output",
            str(report),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(start.stdout)["status"] == "STARTED"
    finish = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/p1c_lab.py"),
            "finish",
            str(report),
            "--acceptance",
            "FAIL",
            "--test",
            'unit=["pytest", "-q"]',
            "--model-tokens",
            "127",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    output = json.loads(finish.stdout)
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert output == saved
    assert output["acceptance_status"] == "FAIL"
    assert output["tests"][0]["status"] == "PASS"
    assert output["human_interventions"] is None
    assert output["model_tokens"] == 127
    assert output["model_tokens_status"] == "REPORTED"
    assert output["changed_file_count"] == 0


def test_invalid_intervention_counts_and_time_are_rejected(tmp_path):
    workspace = git_workspace(tmp_path / "app")
    with pytest.raises(ValueError, match="non-negative"):
        start_record("crud", "bad", workspace, [], -1, now="2026-12-14T10:00:00Z")
    record = start_record("crud", "trial-04", workspace, [], 0, now="2026-12-14T10:00:02Z")
    with pytest.raises(ValueError, match="precedes"):
        finish_record(record, [], [], "PASS", 0, now="2026-12-14T10:00:01Z")


def test_plain_workspace_tracks_content_changes_and_ignores_own_report(tmp_path):
    (tmp_path / "gone").touch()
    (tmp_path / "keep").touch()
    (tmp_path / "edit").write_bytes(b"one")
    record = start_record("crud", "plain", tmp_path, [])
    report = tmp_path / "run.json"
    write_record(report, record)
    with pytest.raises(FileExistsError):
        write_record(report, record)
    (tmp_path / "edit").write_bytes(b"two")
    (tmp_path / "gone").unlink()
    (tmp_path / "new").touch()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules/cache").touch()
    result = finish_record(record, [], [], "PASS", model_tokens=0, run_file=report)
    assert result["changed_paths"] == ["edit", "gone", "new"]
    assert result["changed_file_count"] == 3
    assert result["file_changes"] == {"modified": ["edit"], "deleted": ["gone"], "added": ["new"]}
    assert result["git_changed_paths"] is None
    assert result["git_path_attribution_status"] == "UNVERIFIED"
    assert result["acceptance_status"] == "UNVERIFIED"
    assert result["model_tokens"] == 0
    assert result["human_interventions"] is None
    with pytest.raises(ValueError, match="already"):
        finish_record(record, [], [], "PASS")


@pytest.mark.parametrize("tokens", [-1, True, 2.5, "0"])
def test_bad_token_count_is_rejected(tmp_path, tokens):
    record = start_record("crud", "test", tmp_path, [])
    with pytest.raises(ValueError, match="non-negative"):
        finish_record(record, [], [], "FAIL", model_tokens=tokens)


@pytest.mark.parametrize(
    "argv",
    [
        ["python", "-c", "print(1)"],
        ["pnpm", "exec", "other"],
        ["pytest", "../other"],
        ["cmstack", "migrate"],
        ["ruff", "check", ".", "--fix"],
        ["cmd", "/c", "dir"],
    ],
)
def test_disallowed_command_rejects_batch_before_running(tmp_path, monkeypatch, argv):
    record = start_record("module_extension", "trial", tmp_path, [])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("unexpected process"))
    with pytest.raises(ValueError, match="not allowed"):
        finish_record(record, ['unit=["pytest"]'], [f"other={json.dumps(argv)}"], "PASS")
    assert record["finished_at"] is None


def test_check_output_and_errors_are_not_persisted(tmp_path, monkeypatch):
    record = start_record("crud", "trial", tmp_path, [])

    def fake_run(argv, **kwargs):
        assert kwargs["cwd"] == tmp_path.resolve()
        assert kwargs["shell"] is False
        assert kwargs["capture_output"] is True
        if "pytest" in argv:
            return subprocess.CompletedProcess(argv, 0, "sensitive output", "sensitive warning")
        raise OSError("sensitive diagnostic")

    monkeypatch.setattr(efficiency_lab.subprocess, "run", fake_run)
    finished = finish_record(
        record, ['unit=["pytest"]'], ['check=["cmstack", "contracts", "--check", "--sdk"]'], "PASS"
    )
    assert "sensitive" not in stable_json(finished)
    assert finished["checks"][0]["status"] == finished["acceptance_status"] == "UNVERIFIED"


def test_skipped_pytest_is_not_successful_lab_evidence(tmp_path):
    (tmp_path / "test_skip.py").write_text("import pytest\ndef test_skip(): pytest.skip()\n")
    record = start_record("crud", "skipped", tmp_path, [])
    result = finish_record(record, ['unit=["pytest", "-q"]'], [], "PASS")
    assert result["tests"][0]["exit_code"] == 0
    assert result["tests"][0]["status"] == result["acceptance_status"] == "UNVERIFIED"


def test_invalid_task_and_malformed_record_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="Unknown task"):
        start_record("../crud", "trial", tmp_path, [])
    with pytest.raises(ValueError, match="Invalid"):
        finish_record({}, [], [], "PASS")
