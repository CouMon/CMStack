"""Reproducible source/functional checks with explicit per-command evidence."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--browser", action="store_true")
    args = p.parse_args()
    os.chdir(root)
    pnpm = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    checks = [
        (
            "python_lint",
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "packages/cmstack",
                "apps/reference/api",
                "tools",
                "tests",
            ],
        ),
        (
            "python_format",
            [
                sys.executable,
                "-m",
                "ruff",
                "format",
                "--check",
                "packages/cmstack",
                "apps/reference/api",
                "tools",
                "tests",
            ],
        ),
        (
            "database_suite",
            [sys.executable, "-m", "pytest", "-q", "--junitxml=reports/database-tests.xml"],
        ),
        ("contract_drift", [sys.executable, "-m", "cmstack.cli", "contracts", "--check"]),
        ("typescript", [pnpm, "typecheck"]),
        ("production_build", [pnpm, "build"]),
        ("python_dependencies", [sys.executable, "-m", "pip", "check"]),
        ("bundle_boundary", [sys.executable, "tools/check_runtime_bundle.py"]),
    ]
    if args.browser:
        checks.append(("browser_lite", [pnpm, "test:e2e"]))
    evidence = []
    logs = root / "reports/check-logs"
    logs.mkdir(parents=True, exist_ok=True)
    for name, cmd in checks:
        with (logs / (name + ".log")).open("wb") as output:
            run = subprocess.run(cmd, stdout=output, stderr=subprocess.STDOUT, check=False)
        evidence.append(
            {
                "check": name,
                "exit_code": run.returncode,
                "status": "PASS" if run.returncode == 0 else "FAIL",
                "log": f"reports/check-logs/{name}.log",
            }
        )
        if name == "database_suite" and run.returncode == 0:
            cases = ET.parse(root / "reports/database-tests.xml").findall(".//testcase")
            skipped = sum(case.find("skipped") is not None for case in cases)
            postgres = [case for case in cases if "postgresql" in case.get("name", "")]
            if skipped or not postgres:
                evidence[-1].update(
                    status="UNVERIFIED",
                    exit_code=2,
                    reason="Skipped tests or absent PostgreSQL evidence",
                )
        print(name + ": " + evidence[-1]["status"], flush=True)
    report = {
        "time_utc": datetime.now(timezone.utc).isoformat(),
        "checks": evidence,
        "source_locks_sha256": {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in ["uv.lock", "pnpm-lock.yaml"]
        },
    }
    (root / "reports/checks.json").write_text(json.dumps(report, indent=2))
    if any(row["exit_code"] for row in evidence):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
