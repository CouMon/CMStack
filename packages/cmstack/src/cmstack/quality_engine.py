"""Path-aware quality checks with explicit commands and honest evidence states."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Callable, Literal, Sequence

Status = Literal["PASS", "FAIL", "UNVERIFIED"]


@dataclass(frozen=True)
class Check:
    id: str
    command: tuple[str, ...]
    paths: tuple[str, ...]
    cwd: str = "."


@dataclass(frozen=True)
class CheckResult:
    id: str
    command: list[str]
    status: Status
    evidence: str


_BACKEND = (
    "packages/cmstack",
    "packages/modules",
    "apps/reference/api",
    "apps/reference/modules",
    "src/app",
    "modules",
    "permissions",
    "cmstack.toml",
)
_MIGRATIONS = ("apps/reference/migrations", "migrations")
_PYTHON = (*_BACKEND, *_MIGRATIONS, "tests", "pyproject.toml")
_FRONTEND = (
    "apps/reference/web",
    "web",
    "sdk",
    "design",
    "packages/cmvue",
    "packages/sdk",
    "package.json",
)
_TOOLKIT = {
    f"packages/cmstack/src/cmstack/{name}.py"
    for name in (
        "ai_tools",
        "change_guard",
        "context_engine",
        "design_bridge",
        "efficiency_lab",
        "mcp_stdio",
        "module_generator",
        "quality_engine",
    )
}

CHECKS = (
    Check("pytest", ("python", "-m", "pytest", "--color=no"), _PYTHON),
    Check("ruff", ("python", "-m", "ruff", "check", "."), (*_PYTHON, "tools")),
    Check(
        "contracts",
        ("python", "-m", "cmstack.cli", "contracts", "--check", "--sdk"),
        (*_BACKEND, "contracts", "apps/reference/web/src/generated", "web/src/generated"),
    ),
    Check(
        "database",
        ("python", "-m", "cmstack.cli", "migrate", "--check"),
        (
            *_MIGRATIONS,
            "alembic.ini",
            "cmstack.toml",
            "modules",
            "apps/reference/modules",
            "packages/cmstack/src/cmstack/database.py",
        ),
    ),
    Check("typecheck", ("pnpm", "typecheck"), _FRONTEND),
    Check("frontend-build", ("pnpm", "build"), (*_FRONTEND, "apps/reference/design")),
    Check(
        "playwright",
        ("pnpm", "exec", "playwright", "test"),
        (*_FRONTEND, "tests/browser", "playwright.config.ts"),
    ),
)


def _normalize_path(path: str | os.PathLike[str], root: Path = Path(".")) -> str:
    """Normalize a changed path to a repository-relative POSIX path.

    Absolute paths and paths containing ``..`` are resolved against ``root``.
    Paths outside the repository keep an explicit marker and therefore cannot
    accidentally match a repository scope.
    """
    repo = root.resolve()
    raw = Path(str(path).replace("\\", "/"))
    candidate = (
        raw.resolve(strict=False) if raw.is_absolute() else (repo / raw).resolve(strict=False)
    )
    if candidate.is_relative_to(repo):
        return candidate.relative_to(repo).as_posix()
    return f"__outside_repo__/{candidate.as_posix().lstrip('/')}"


def _matches(check: Check, path: str) -> bool:
    if path.startswith("src/app/") and "tests" in path.split("/"):
        return check.id in {"pytest", "ruff"}
    if check.id == "pytest" and path.startswith("tools/p3a_"):
        return True
    if check.id in {"pytest", "ruff"} and (
        path == "tests/browser" or path.startswith("tests/browser/")
    ):
        return False
    if check.id == "database" and path.startswith(("src/app/", "apps/reference/api/", "packages/")):
        if "migrations" in path.split("/") or path.endswith("/models.py"):
            return True
    return any(
        path == scope or path.startswith(scope + "/") or scope.startswith(path + "/")
        for scope in check.paths
    )


def _pytest_scope(path: str) -> str | None:
    # Never forward user-controlled paths or pytest options into the command.
    if path == "packages/cmstack/src/cmstack/studio_engine.py":
        return "tests/p2c"
    if path in _TOOLKIT or path.startswith("packages/cmstack/src/cmstack/templates/agent_module/"):
        return "tests/p1c"
    if path.startswith("tools/p3a_") or path == "tests/p3a" or path.startswith("tests/p3a/"):
        return "tests/p3a"
    for suite in ("tests/p1a", "tests/p1b", "tests/p1c", "tests/p2c"):
        if path == suite or path.startswith(suite + "/"):
            return suite
    if path == "tests/p2c" or path.startswith("tests/p2c/"):
        return "tests/p2c"
    return None


def select_checks(
    changed_paths: Sequence[str | os.PathLike[str]],
    root: str | os.PathLike[str] = ".",
    *,
    full: bool = False,
) -> tuple[Check, ...]:
    """Narrow pytest only when every affected backend path has a known suite."""
    if full:
        return CHECKS
    normalized = {_normalize_path(path, Path(root)) for path in changed_paths}
    selected = []
    for check in CHECKS:
        matches = [path for path in normalized if _matches(check, path)]
        if not matches:
            continue
        if check.id == "pytest":
            scopes = {_pytest_scope(path) for path in matches}
            if None not in scopes:
                check = replace(check, command=(*check.command, *sorted(scopes)))
        selected.append(check)
    return tuple(selected)


def _resolved_command(check: Check) -> list[str]:
    """Expand the small command vocabulary without invoking a shell."""
    python = sys.executable
    pnpm = "pnpm.cmd" if os.name == "nt" else "pnpm"
    return [
        python if part == "python" else pnpm if part == "pnpm" else part for part in check.command
    ]


def _outcome(check: Check, completed: subprocess.CompletedProcess) -> tuple[Status, str]:
    """Only emit exit codes and fixed summary labels, never subprocess text."""
    code = completed.returncode
    evidence = f"Process exited with status {code}"
    output = "\n".join((completed.stdout or "", completed.stderr or ""))
    if code and re.search(
        r"No module named (?:pytest|ruff|cmstack(?:\.cli)?)\s*$"
        r"|ERR_PNPM_(?:RECURSIVE_EXEC_FIRST_FAIL.*not found|NO_SCRIPT)"
        r"|pnpm and openapi-typescript are required|Executable doesn't exist at"
        r"|ERROR: file or directory not found: tests/p1[abc]\s*$",
        output,
        re.MULTILINE,
    ):
        return "UNVERIFIED", f"{evidence}. Required tooling is unavailable"
    if (check.id == "pytest" and code == 5) or (
        check.id == "playwright" and "Error: No tests found" in output
    ):
        return "UNVERIFIED", f"{evidence}. No tests collected"
    if code:
        return "FAIL", evidence
    if check.id in {"pytest", "playwright"}:
        output = re.sub(r"\x1b\[[0-9;]*m", "", output)
        counts = {
            label: int(count)
            for count, label in re.findall(
                r"\b(\d{1,9}) (passed|skipped|xfailed|deselected|did not run)\b", output
            )
        }
        if counts:
            evidence += ". " + ", ".join(f"{n} {label}" for label, n in counts.items())
        if not counts.get("passed") or any(
            counts.get(label) for label in ("skipped", "xfailed", "did not run")
        ):
            return "UNVERIFIED", f"{evidence}. Test coverage incomplete or unconfirmed"
    return "PASS", evidence


def run_quality_checks(
    changed_paths: Sequence[str | os.PathLike[str]],
    root: str | os.PathLike[str] = ".",
    *,
    full: bool = False,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict:
    """Run matching repository checks, or all registered checks when full is true.

    ``runner`` is injectable for tests. Production execution is argv-based,
    rooted at the repository, and never invokes a shell.
    """
    repo = Path(root).resolve()
    selected = select_checks(changed_paths, repo, full=full)
    results: list[CheckResult] = []
    for check in selected:
        command = _resolved_command(check)
        cwd = (repo / check.cwd).resolve()
        if not cwd.is_relative_to(repo) or not cwd.is_dir():
            results.append(
                CheckResult(
                    check.id, command, "UNVERIFIED", "Repository check directory is unavailable"
                )
            )
            continue
        try:
            completed = runner(
                command,
                cwd=cwd,
                shell=False,
                check=False,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=600,
                text=True,
                errors="replace",
            )
        except (OSError, subprocess.SubprocessError):
            results.append(
                CheckResult(check.id, command, "UNVERIFIED", "Command unavailable or interrupted")
            )
            continue
        status, evidence = _outcome(check, completed)
        results.append(CheckResult(check.id, command, status, evidence))

    selected_ids = {check.id for check in selected}
    skipped = [
        {"id": check.id, "reason": "No changed path matched this check's declared scope"}
        for check in CHECKS
        if check.id not in selected_ids
    ]
    status = (
        "FAIL"
        if any(result.status == "FAIL" for result in results)
        else "UNVERIFIED"
        if not results or any(result.status == "UNVERIFIED" for result in results)
        else "PASS"
    )
    report = {
        "schema_version": 1,
        "full": full,
        "status": status,
        "changed_paths": sorted({_normalize_path(path, repo) for path in changed_paths}),
        "checks": [asdict(result) for result in results],
        "skipped": skipped,
    }
    return report


def report_json(report: dict) -> str:
    return json.dumps(report, indent=2, sort_keys=True) + "\n"
