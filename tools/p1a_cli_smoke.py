"""Installed CLI create/install/template/enable/disable and frontend budget smoke."""

import gzip
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

root = Path(__file__).resolve().parents[1]
project = root / (".local/p1a-cli-app-" + uuid.uuid4().hex[:8])
cli_python = root / "examples/system-admin/.venv/Scripts/python.exe"
python = project / ".venv/Scripts/python.exe"
env = dict(os.environ, CM_ENV="development", CM_SQLITE_JOURNAL="DELETE")
env.pop("PYTHONPATH", None)
env.pop("CM_MODULES", None)
report = {"status": "RUNNING", "variants": {}, "commands": []}
report_path = root / "reports/p1a/cli-smoke.json"
log = (root / "reports/p1a/cli-smoke.log").open("w", encoding="utf-8")


def run(args, cwd, success=True):
    report["commands"].append([str(a) for a in args])
    proc = subprocess.run(
        [str(a) for a in args], cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT
    )
    log.flush()
    if (proc.returncode == 0) != success:
        raise RuntimeError("Command failed: " + str(args))


try:
    run(
        [cli_python, "-m", "cmstack.cli", "create", project, "--name", "p1a-cli-app"],
        root / ".local",
    )
    run([cli_python, "-m", "venv", project / ".venv"], root)
    run(
        [python, "-m", "pip", "install", "--require-hashes", "-r", "requirements-lite.lock"],
        project,
    )
    run(
        [python, "-m", "pip", "install", "--no-deps", "vendor/cmstack-0.2.1-py3-none-any.whl"],
        project,
    )
    run([python, "-m", "pip", "install", "--no-deps", "-e", "."], project)
    pnpm = shutil.which("pnpm")
    run([pnpm, "install", "--ignore-scripts"], project)
    names = ["users", "rbac", "menus", "configuration", "dictionaries", "audit"]
    for name in names:
        wheel = root / f"dist/p1a/cmstack_module_{name}-0.1.0-py3-none-any.whl"
        run([python, "-m", "cmstack.cli", "install-module", wheel], project)
    before = (project / "cmstack.toml").read_bytes()
    run(
        [
            python,
            "-m",
            "cmstack.cli",
            "install-module",
            root / "dist/p1a/cmstack_module_users-0.1.0-py3-none-any.whl",
        ],
        project,
        False,
    )
    assert before == (project / "cmstack.toml").read_bytes()
    template = project / ".local/custom-template"
    template.mkdir(parents=True)
    (template / "cmstack-module.json").write_text(
        json.dumps(
            {
                "manifest": {"id": "custom", "version": "1.0.0"},
                "files": {"src/app/modules/custom.py": "custom.py"},
            }
        ),
        encoding="utf-8",
    )
    (template / "custom.py").write_text("VALUE = 42\n", encoding="utf-8")
    run([python, "-m", "cmstack.cli", "add-module", "custom", "--template", template], project)
    assert (project / "src/app/modules/custom.py").read_text() == "VALUE = 42\n"
    run([python, "-m", "cmstack.cli", "add-module", "custom", "--disable"], project)
    for name in names:
        run([python, "-m", "cmstack.cli", "add-module", name, "--disable"], project)
    previous = []
    for enabled in [[], *[[n] for n in names], names]:
        for name in previous:
            run([python, "-m", "cmstack.cli", "add-module", name, "--disable"], project)
        for name in enabled:
            run([python, "-m", "cmstack.cli", "add-module", name, "--enable"], project)
        run([python, "-m", "cmstack.cli", "contracts", "--sdk"], project)
        run([python, "-m", "cmstack.cli", "contracts", "--check", "--sdk"], project)
        run([pnpm, "typecheck"], project)
        run([pnpm, "build"], project)
        routes = (project / "web/src/generated/routes.ts").read_text()
        schema = json.loads((project / "contracts/openapi.json").read_text())
        for name in set(names) - set(enabled):
            assert "../modules/" + name + "/" not in routes
            assert not any(p.startswith("/api/v1/system/" + name) for p in schema["paths"])
        sizes = {
            suffix: sum(
                len(gzip.compress(p.read_bytes(), mtime=0))
                for p in (project / "web/dist").rglob("*" + suffix)
            )
            for suffix in [".js", ".css"]
        }
        assert sizes[".js"] <= 120 * 1024 and sizes[".css"] <= 25 * 1024
        key = ",".join(enabled) or "none"
        report["variants"][key] = {"frontend_gzip_bytes": sizes, "enabled": ["auth", *enabled]}
        previous = enabled
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["status"] = "PASS"
except Exception as exc:
    report.update(status="FAIL", error=str(exc))
    raise
finally:
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    log.close()
