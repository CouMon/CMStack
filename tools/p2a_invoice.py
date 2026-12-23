"""Replay the invoice change from the P1-C archive and exercise the installed preview."""

import argparse
import gzip
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

import httpx
from cmstack.ai_tools import run_tool
from cmstack.contracts import breaking_changes
from p1c_acceptance import http_checks
from p1c_wheels import bytecode, sha256, verified_files

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "examples/invoice-desk"
ORIGINAL = ROOT / "dist/p1c/invoice-desk-source.zip"
CORE = ROOT / "dist/p2a/cmstack-0.2.3-py3-none-any.whl"
MODULE = "src/app/modules/invoices/"
PROPOSALS = [
    "README.md",
    "THIRD_PARTY_NOTICES.txt",
    "pyproject.toml",
    "tests/browser/invoices.spec.ts",
    "web/src/modules/invoices/InvoicesForm.vue",
    "web/src/modules/invoices/InvoicesView.vue",
    *(
        MODULE + name
        for name in (
            "models.py",
            "service.py",
            "router.py",
            "schemas.py",
            "migrations/0003_due_date.py",
            "tests/test_due_date.py",
        )
    ),
]
GENERATED = ["contracts/openapi.json", "web/src/generated/schema.d.ts"]
QUERIES = [
    "发票 到期日 逾期筛选 invoices paid due_date list_records",
    "invoices RecordUpdate RecordIn owner_id migration",
    "InvoicesView InvoicesForm invoice browser",
]


def stage(app):
    assert sha256(ORIGINAL) == "6e6c8ba0ba0d4048f6bdcb3d2de72f50b86a99ce583583f48d955da6bbaa5872"
    with zipfile.ZipFile(ORIGINAL) as archive:
        archive.extractall(app.parent)
        paths = {str(Path(n).relative_to(app.name).as_posix()) for n in archive.namelist()}
    # Retain the historical vendor file until build to check selection in a mixed directory.
    vendor = "vendor/" + CORE.name
    assert sha256(CORE) == sha256(APP / vendor)
    shutil.copyfile(CORE, app / vendor)
    paths.remove("vendor/cmstack-0.2.2-py3-none-any.whl")
    return sorted(paths | set(PROPOSALS) | {vendor})


def replay(app, run):
    scope = {"allowed_paths": PROPOSALS + GENERATED}
    original = run_tool("task.start", scope, app)
    before = json.loads((app / GENERATED[0]).read_bytes())
    assert original["locks"]
    searches = []
    for query in QUERIES:
        data = run("ai", "context", "search", query, "--max-files", "5", "--max-chars", "4000")
        hits = json.loads(data)["hits"]
        assert 0 < len(hits) <= 5
        searches.append(
            {
                "query": query,
                "stdout_bytes": len(data),
                "excerpt_bytes": sum(len(h["excerpt"].encode()) for h in hits),
                "paths": [h["path"] for h in hits],
            }
        )
    run("ai", "design", "inspect")
    snapshot = run_tool("guard.snapshot", {**scope, "paths": PROPOSALS}, app)
    for path in PROPOSALS:
        args = {
            **scope,
            "path": path,
            "snapshot": snapshot,
            "new_text": (APP / path).read_bytes().decode("utf-8"),
        }
        preview = run_tool("guard.preview", args, app)
        assert not preview["written"] and preview["diff"]
        result = run_tool("guard.preview", {**args, "write": True}, app)
        assert result["written"] and sha256(app / path) == sha256(APP / path)
    run("contracts", "--sdk")
    review = run_tool("task.review", {"baseline": original}, app)
    assert review["status"] == "PASS" and review["changed_paths"] == sorted(PROPOSALS + GENERATED)
    assert review["changed_contracts"] == GENERATED and not review["changed_locks"]
    after = json.loads((app / GENERATED[0]).read_bytes())
    for path, previous in before["paths"].items():
        assert set(previous) <= set(after["paths"][path])
    return {
        "context": searches,
        "guarded_writes": len(PROPOSALS),
        "review": review,
        "contract_review_flags": breaking_changes(before, after),
        "removed_operations": [],
    }


def audit(app, output, paths):
    bundle = app / "dist/application.tar.gz"
    with tarfile.open(bundle) as archive:
        manifest = json.load(archive.extractfile("runtime-manifest.json"))
        files = {item["path"]: item["sha256"] for item in manifest["files"]}
        assert len(files) == len(manifest["files"])
        assert sorted(archive.getnames()) == sorted([*files, "runtime-manifest.json"])
        assert "THIRD_PARTY_NOTICES.txt" in files and not manifest["node_required_at_runtime"]
        sizes = {".js": 0, ".css": 0}
        wheels = {}
        for name, digest in files.items():
            data = archive.extractfile(name).read()
            assert hashlib.sha256(data).hexdigest() == digest == sha256(app / name)
            assert not bytecode(name) and "node_modules" not in Path(name).parts
            if name.endswith(".whl"):
                wheels[name] = {"sha256": digest, "records": len(verified_files(app / name))}
            suffix = Path(name).suffix
            if suffix in sizes:
                sizes[suffix] += len(gzip.compress(data, mtime=0))
        assert len(wheels) == 2 and any("invoice_desk-0.1.1-" in w for w in wheels)
        assert wheels["vendor/" + CORE.name]["sha256"] == sha256(CORE)
        assert sizes == manifest["frontend_gzip_bytes"]
        assert 0 < sizes[".js"] <= 120 * 1024 and 0 < sizes[".css"] <= 25 * 1024
    source = output / "invoice-desk-source.zip"
    with zipfile.ZipFile(source, "x", zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            assert sha256(app / path) == sha256(APP / path), path
            archive.write(app / path, f"invoice-desk/{path}")
    shutil.copyfile(bundle, output / "invoice-desk-runtime.tar.gz")
    return {
        "source_sha256": sha256(source),
        "source_files": len(paths),
        "runtime_sha256": sha256(bundle),
        "runtime_files": len(files),
        "all_assets_gzip_bytes": sizes,
        "wheels": wheels,
    }


@contextmanager
def server(app, env, port):
    cmd = [
        sys.executable,
        "-m",
        "cmstack.cli",
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--static",
        "web/dist",
        "--no-access-log",
    ]
    with subprocess.Popen(
        cmd, cwd=app, env=env, stdin=subprocess.DEVNULL, stdout=sys.stderr
    ) as proc:
        try:
            deadline = time.monotonic() + 30
            with httpx.Client(base_url=env["CM_ORIGIN"], trust_env=False, timeout=2) as client:
                while proc.poll() is None and time.monotonic() < deadline:
                    try:
                        if client.get("/health/ready").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.15)
                else:
                    raise RuntimeError("Loopback readiness failed")
            yield
        finally:
            if proc.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        check=True,
                        capture_output=True,
                    )
                else:
                    proc.terminate()
                proc.wait(timeout=10)


def due_checks(origin, password):
    endpoint = "/api/v1/invoices"
    with httpx.Client(base_url=origin, trust_env=False, headers={"origin": origin}) as client:
        auth = client.post("/api/v1/auth/login", json={"username": "owner", "password": password})
        client.headers["x-csrf-token"] = auth.raise_for_status().json()["csrf_token"]
        data = {
            "customer": "Sample",
            "number": "D-1",
            "paid": False,
            "amount_cents": 210,
            "due_date": "2000-02-29",
        }
        assert client.post(endpoint, json={**data, "due_date": "2001-02-29"}).status_code == 422
        row = client.post(endpoint, json=data).raise_for_status().json()
        path = endpoint + "/" + row["id"]

        def overdue():
            return client.get(endpoint, params={"overdue": True}).raise_for_status().json()["items"]

        assert overdue() == [row]
        row = (
            client.patch(path, json={"version": row["version"], "paid": True})
            .raise_for_status()
            .json()
        )
        assert row["due_date"] == data["due_date"] and overdue() == []
        row = (
            client.patch(path, json={"version": row["version"], "paid": False, "due_date": None})
            .raise_for_status()
            .json()
        )
        assert row["due_date"] is None and overdue() == []
        assert client.delete(path, params={"version": row["version"]}).status_code == 204
        assert client.post("/api/v1/auth/logout").status_code == 204
    return ["invalid_calendar_date", "overdue", "paid_exclusion", "omitted_date_preserved", "clear"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New directory for this run")
    parser.add_argument("--build-links", type=Path, help="Optional offline Python build wheelhouse")
    parser.add_argument("--store", type=Path, help="Optional pnpm store for offline installation")
    options = parser.parse_args()
    if not __debug__ or metadata.version("cmstack") != "0.2.3":
        raise SystemExit("Run in the 0.2.3 developer environment without -O")
    output = options.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    base = ROOT / ".local/p2a"
    base.mkdir(exist_ok=True, parents=True)
    scratch = Path(tempfile.mkdtemp(dir=base))
    app = scratch / "invoice-desk"
    started = time.perf_counter()
    paths = stage(app)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("CM_", "P1C_TEST_", "PYTHON", "PYTEST_"))
    }
    env.update(
        CM_ENV="test",
        CM_ORIGIN=f"http://127.0.0.1:{port}",
        CM_DATABASE_URL="sqlite:///" + (scratch / "invoice.db").as_posix(),
        PATH=str(Path(sys.executable).parent) + os.pathsep + env["PATH"],
        PYTHONPATH=str(app / "src"),
        PYTHONNOUSERSITE="1",
        PYTHONUTF8="1",
    )
    if options.build_links:
        env.update(PIP_FIND_LINKS=options.build_links.resolve().as_uri(), PIP_NO_INDEX="1")
    times = []

    def run(*args, extra=None, cmd=(sys.executable, "-m", "cmstack.cli")):
        start = time.perf_counter()
        process = subprocess.run(
            [*cmd, *args],
            cwd=app,
            env={**env, **(extra or {})},
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=700,
        )
        times.append(
            {
                "args": list(args),
                "exit": process.returncode,
                "ms": round(1000 * (time.perf_counter() - start), 3),
            }
        )
        if args[:3] == ("ai", "quality", "check"):
            quality = json.loads(process.stdout)
            (output / "quality.json").write_bytes(process.stdout)
            print([(c["id"], c["status"], c["evidence"]) for c in quality["checks"]], flush=True)
        if process.returncode:
            if not extra:
                print(process.stdout[-800:], process.stderr[-800:], file=sys.stderr)
            raise RuntimeError(f"Command failed {args[:3]} in {scratch.name}")
        return process.stdout

    store = ["--offline", "--store-dir", str(options.store.resolve())] if options.store else []
    run("install", "--frozen-lockfile", *store, cmd=[shutil.which("pnpm")])
    report = replay(app, run)
    run("migrate")
    run("doctor")
    run("build")
    report["bundle"] = audit(app, output, paths)
    passwords = {name: secrets.token_urlsafe(24) for name in ("owner", "other", "reader")}
    for name, password in passwords.items():
        run(
            "account",
            "--username",
            name,
            "--role",
            "user" if name == "reader" else "admin",
            extra={"CM_ACCOUNT_PASSWORD": password},
        )
    with server(app, env, port):
        report["http"] = http_checks(env["CM_ORIGIN"], passwords)
        report["due_checks"] = due_checks(env["CM_ORIGIN"], passwords["owner"])
        quality = json.loads(
            run(
                "ai",
                "quality",
                "check",
                *report["review"]["changed_paths"],
                extra={"P1C_TEST_PASSWORD": passwords["owner"]},
            )
        )
        assert quality["status"] == "PASS" and len(quality["checks"]) == 7
        pw = json.loads((app / ".local/playwright.json").read_bytes())
        stats = pw["stats"]
        assert stats["expected"] == 3 and not any(
            stats[k] for k in ("skipped", "flaky", "unexpected")
        )
        report["browser"] = {
            "stats": stats,
            "specs": [s["title"] for suite in pw["suites"] for s in suite["specs"]],
        }
    report.update(
        status="PASS",
        cli=metadata.version("cmstack"),
        baseline_sha256=sha256(ORIGINAL),
        model_tokens=None,
        steps=times,
        quality=quality,
        completed_utc=datetime.now(UTC).isoformat(),
        replay_seconds=round(time.perf_counter() - started, 3),
    )
    (output / "acceptance.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(output.name, report["status"], report["replay_seconds"], report["bundle"])


if __name__ == "__main__":
    main()
