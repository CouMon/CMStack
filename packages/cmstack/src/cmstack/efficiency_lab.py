"""Record local CMStack trials without contacting a model service."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile

from .context_engine import _EXCLUDED_DIRS, _SECRET_NAME
from .quality_engine import Check, _outcome

TASKS_DIR = Path(__file__).parent / "templates/lab"
_UNSET = object()
_SKIP = {
    ".git",
    ".hg",
    ".svn",
    ".tools",
    ".local",
    ".venv",
    "venv",
    "node_modules",
    ".pnpm-store",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".cache",
    "test-results",
    "playwright-report",
    "reports",
    "coverage",
}
# Exact argv, including flags. Projects running these checks must themselves be trusted.
_PYTHON_CHECKS = {
    ("pytest",),
    ("pytest", "-q"),
    ("ruff", "check", "."),
    ("ruff", "check", "src", "tests"),
    ("cmstack", "contracts", "--check"),
    ("cmstack", "contracts", "--check", "--sdk"),
    ("cmstack", "migrate", "--check"),
}
_PNPM_CHECKS = {("pnpm", "typecheck"), ("pnpm", "build"), ("pnpm", "exec", "playwright", "test")}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def stable_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def load_task(task_id: str) -> dict:
    if not isinstance(task_id, str) or task_id not in {
        path.stem for path in TASKS_DIR.glob("*.json")
    }:
        raise ValueError("Unknown task, use 'list' to see task IDs")
    path = TASKS_DIR / f"{task_id}.json"
    task = json.loads(path.read_text(encoding="utf-8"))
    if task.get("id") != task_id:
        raise ValueError(f"Task manifest ID does not match filename: {path.name}")
    return task


def git_snapshot(workspace: Path) -> dict:
    """Only report Git data for a workspace with its own repository root."""
    unavailable = {
        "status": "UNVERIFIED",
        "reason": "Git baseline unavailable",
        "head": None,
        "paths": [],
    }
    if not (workspace / ".git").exists():
        return unavailable

    def git(*args: str) -> bytes:
        return subprocess.run(
            ["git", *args],
            cwd=workspace,
            check=True,
            capture_output=True,
            timeout=30,
        ).stdout

    try:
        # A newly initialized application may have an index but no commit yet.
        revision = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", "HEAD"],
            cwd=workspace,
            capture_output=True,
            timeout=30,
        )
        if revision.returncode not in (0, 1):
            return unavailable
        head = revision.stdout.decode("ascii").strip() or None
        raw = git(
            "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--", "."
        )
    except (OSError, subprocess.SubprocessError):
        return unavailable
    paths = sorted(entry[3:].decode("utf-8", "replace") for entry in raw.split(b"\0") if entry)
    paths = [
        p
        for p in paths
        if not any(part.startswith(".env") or _SECRET_NAME.search(part) for part in Path(p).parts)
    ]
    return {"status": "PASS", "reason": None, "head": head, "paths": paths}


def _file_snapshot(workspace: Path) -> dict[str, str]:
    """Hash regular project files, including untracked and previously dirty ones."""
    files = {}

    def fail(error: OSError) -> None:
        raise error

    for folder, dirs, names in os.walk(workspace, onerror=fail):
        root = Path(folder)
        dirs[:] = [
            d
            for d in dirs
            if d.lower() not in _SKIP | _EXCLUDED_DIRS
            and not d.endswith(".egg-info")
            and not d.startswith(".")
            and not _SECRET_NAME.search(d)
            and (root / d).relative_to(workspace).as_posix().lower() != "docs/p0-b-cmvue-design"
            and (root / d).resolve() == root / d
        ]
        for name in names:
            path = root / name
            if (
                name.startswith(".env")
                or _SECRET_NAME.search(name)
                or name in {".git", ".coverage"}
                or name.endswith((".pyc", ".pyo"))
            ):
                continue
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as source:
                files[path.relative_to(workspace).as_posix()] = hashlib.file_digest(
                    source, "sha256"
                ).hexdigest()
    return files


def context_inventory(files: list[str], workspace: Path) -> dict:
    items = []
    for value in sorted(files):
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            raise ValueError("Context input must be a regular file")
        display_path = (
            path.relative_to(workspace).as_posix() if path.is_relative_to(workspace) else str(path)
        )
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        items.append({"path": display_path, "bytes": path.stat().st_size, "sha256": digest})
    return {"files": items, "total_bytes": sum(item["bytes"] for item in items) if items else None}


def _count(value: object, name: str) -> None:
    if value is not _UNSET and value is not None and (type(value) is not int or value < 0):
        raise ValueError(f"{name} must be a non-negative integer or unknown")


def start_record(
    task_id: str,
    run_id: str,
    workspace: Path,
    context_files: list[str],
    interventions: int | None | object = _UNSET,
    *,
    now: str | None = None,
) -> dict:
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be non-empty")
    _count(interventions, "interventions")
    workspace = workspace.resolve()
    if not workspace.is_dir():
        raise ValueError("Workspace directory does not exist")
    task = load_task(task_id)
    return {
        "schema_version": 1,
        "run_id": run_id,
        "task": {
            "id": task_id,
            "title": task["title"],
            "manifest": f"templates/lab/{task_id}.json",
        },
        "workspace": str(workspace),
        "started_at": now or utc_now(),
        "finished_at": None,
        "wall_time_seconds": None,
        "context": context_inventory(context_files, workspace),
        "git_at_start": git_snapshot(workspace),
        "git_at_finish": None,
        "git_changed_paths": None,
        "newly_dirty_paths": None,
        "files_at_start": _file_snapshot(workspace),
        "changed_paths": None,
        "changed_file_count": None,
        "file_changes": None,
        "acceptance_status": "UNVERIFIED",
        "tests": [],
        "checks": [],
        "human_interventions": None if interventions is _UNSET else interventions,
        "model_tokens": None,
        "model_tokens_status": "UNAVAILABLE",
    }


def _parse_check(spec: str) -> tuple[str, list[str], list[str]]:
    if not isinstance(spec, str) or "=" not in spec:
        raise ValueError("Expected NAME=JSON_ARGUMENT_ARRAY")
    name, text = (part.strip() for part in spec.split("=", 1))
    if not re.fullmatch(r"[\w.-]{1,80}", name):
        raise ValueError("Invalid check name")
    command = json.loads(text)
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(arg, str) for arg in command)
    ):
        raise ValueError("Expected a non-empty JSON string array")
    args = tuple(command)
    if args in _PNPM_CHECKS:
        return name, command, ["pnpm.cmd" if os.name == "nt" else "pnpm", *args[1:]]
    if args[:2] in {("python", "-m"), (sys.executable, "-m")}:
        args = args[2:]
    if args[:1] == ("cmstack.cli",):
        args = ("cmstack", *args[1:])
    if args not in _PYTHON_CHECKS:
        raise ValueError("Command is not allowed for Lab checks")
    module = "cmstack.cli" if args[0] == "cmstack" else args[0]
    return name, command, [sys.executable, "-m", module, *args[1:]]


def _run_check(workspace: Path, name: str, command: list[str], argv: list[str]) -> dict:
    started = time.perf_counter()
    error = None
    code = None
    status = "UNVERIFIED"
    try:
        if argv[0] == sys.executable:
            if find_spec(argv[2]) is None:
                raise FileNotFoundError
        else:
            executable = shutil.which(argv[0])
            if not executable:
                raise FileNotFoundError
            argv[0] = str(Path(executable).absolute())
        kind = "pytest" if "pytest" in argv else "playwright" if "playwright" in argv else name
        completed = subprocess.run(
            argv,
            cwd=workspace,
            shell=False,
            check=False,
            timeout=600,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
        )
        code = completed.returncode
        status, _ = _outcome(Check(kind, tuple(command), ()), completed)
    except subprocess.TimeoutExpired:
        error = "Check timed out"
    except OSError:
        error = "Check executable or directory unavailable"
    return {
        "id": name,
        "command": command,
        "exit_code": code,
        "status": status,
        "duration_seconds": round(time.perf_counter() - started, 6),
        "error": error,
    }


def finish_record(
    record: dict,
    tests: list[str],
    checks: list[str],
    acceptance_status: str,
    interventions: int | None | object = _UNSET,
    *,
    model_tokens: int | None = None,
    run_file: Path | None = None,
    now: str | None = None,
) -> dict:
    if acceptance_status not in {"PASS", "FAIL", "UNVERIFIED"}:
        raise ValueError("acceptance_status must be PASS, FAIL, or UNVERIFIED")
    _count(interventions, "interventions")
    _count(model_tokens, "model_tokens")
    if record.get("finished_at") is not None:
        raise ValueError("This run has already been finished")
    try:
        workspace = Path(record["workspace"])
        start = datetime.fromisoformat(record["started_at"])
        initial_git = record["git_at_start"]
        baseline_paths = set(initial_git["paths"])
        git_available = initial_git["status"] == "PASS"
        before = record["files_at_start"]
        load_task(record["task"]["id"])
    except (TypeError, KeyError, ValueError) as exc:
        raise ValueError("Invalid or incomplete Lab run record") from exc
    if not isinstance(before, dict) or not workspace.is_absolute() or not workspace.is_dir():
        raise ValueError("Invalid Lab baseline or workspace")
    if workspace.resolve() != workspace or start.tzinfo is None:
        raise ValueError("Invalid Lab workspace or start time")
    # Reject the whole batch before any potentially expensive command starts.
    commands = [_parse_check(spec) for spec in [*tests, *checks]]
    results = [_run_check(workspace, *command) for command in commands]
    finished_at = now or utc_now()
    wall_time = (datetime.fromisoformat(finished_at) - start).total_seconds()
    if wall_time < 0:
        raise ValueError("finished_at precedes started_at")
    final_git = git_snapshot(workspace)
    git_available = git_available and final_git["status"] == "PASS"
    after = _file_snapshot(workspace)
    if run_file is not None and run_file.resolve().is_relative_to(workspace):
        report_path = run_file.resolve().relative_to(workspace).as_posix()
        after.pop(report_path, None)
        before = {k: v for k, v in before.items() if k != report_path}
    changes = {
        "added": sorted(after.keys() - before.keys()),
        "deleted": sorted(before.keys() - after.keys()),
        "modified": sorted(p for p in before.keys() & after.keys() if before[p] != after[p]),
    }
    paths = sorted(p for group in changes.values() for p in group)
    if acceptance_status == "PASS":
        statuses = {result["status"] for result in results}
        if "FAIL" in statuses:
            acceptance_status = "FAIL"
        elif statuses != {"PASS"}:
            acceptance_status = "UNVERIFIED"
    record.update(
        finished_at=finished_at,
        wall_time_seconds=round(wall_time, 3),
        git_at_finish=final_git,
        git_changed_paths=final_git["paths"] if final_git["status"] == "PASS" else None,
        newly_dirty_paths=sorted(set(final_git["paths"]) - baseline_paths)
        if git_available
        else None,
        git_path_attribution_status="PASS"
        if git_available and not baseline_paths
        else "UNVERIFIED",
        file_changes=changes,
        changed_paths=paths,
        changed_file_count=len(paths),
        acceptance_status=acceptance_status,
        tests=results[: len(tests)],
        checks=results[len(tests) :],
        model_tokens=model_tokens,
        model_tokens_status="REPORTED" if model_tokens is not None else "UNAVAILABLE",
    )
    if interventions is not _UNSET:
        record["human_interventions"] = interventions
    return record


def write_record(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = stable_json(record)
    if record["finished_at"] is None:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(data)
        return
    # Replace only after a complete write so a failed finish leaves the baseline recoverable.
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        pending = Path(temp.name)
    try:
        pending.write_text(data, encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
