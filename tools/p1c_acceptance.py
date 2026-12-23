"""Verify the installed invoice example with a disposable SQLite database and loopback API."""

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
from contextlib import ExitStack, contextmanager
from pathlib import Path

import httpx
from p1c_wheels import bytecode, sha256, verified_files

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "examples/invoice-desk"
BIN = Path(sys.executable).parent
CLI = shutil.which("cmstack", path=str(BIN))


def audit_bundle():
    bundle = APP / "dist/application.tar.gz"
    with tarfile.open(bundle) as archive:
        manifest = json.load(archive.extractfile("runtime-manifest.json"))
        paths = [entry["path"] for entry in manifest["files"]]
        assert sorted(archive.getnames()) == sorted([*paths, "runtime-manifest.json"])
        assert len(set(paths)) == len(paths) and not any(map(bytecode, paths))
        assert "THIRD_PARTY_NOTICES.txt" in paths and not manifest["node_required_at_runtime"]
        wheels = {}
        sizes = {".js": 0, ".css": 0}
        for entry in manifest["files"]:
            path = entry["path"]
            data = archive.extractfile(path).read()
            assert hashlib.sha256(data).hexdigest() == entry["sha256"] == sha256(APP / path)
            if path.endswith(".whl"):
                wheels[path] = {
                    "sha256": entry["sha256"],
                    "record_entries": len(verified_files(APP / path)),
                }
            suffix = Path(path).suffix
            if suffix in sizes:
                sizes[suffix] += len(gzip.compress(data, mtime=0))
    assert len(wheels) == 2 and any("invoice_desk-" in w for w in wheels)
    assert any("cmstack-0.2.2-" in w for w in wheels)
    assert sizes == manifest["frontend_gzip_bytes"]
    assert 0 < sizes[".js"] <= 120 * 1024 and 0 < sizes[".css"] <= 25 * 1024
    return {
        "sha256": sha256(bundle),
        "verified_files": len(paths),
        "wheels": wheels,
        "notice": True,
        "bytecode_files": 0,
        "all_assets_gzip_bytes": sizes,
    }


@contextmanager
def live_api(env, port):
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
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
        ],
        cwd=APP,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=sys.stderr,
    ) as proc:
        try:
            with httpx.Client(base_url=env["CM_ORIGIN"], trust_env=False, timeout=2) as client:
                deadline = time.monotonic() + 30
                while proc.poll() is None and time.monotonic() < deadline:
                    try:
                        if client.get("/health/ready").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.15)
                else:
                    raise RuntimeError("Loopback service failed readiness")
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()


def http_checks(origin, passwords):
    outcomes = {}
    endpoint = "/api/v1/invoices"
    body = {
        "number": "INV-101",
        "customer": "Sample customer",
        "amount_cents": 875,
        "paid": False,
        "memo": "Keep this value",
    }

    def expect(case, response, code):
        outcomes[case] = response.status_code
        assert response.status_code == code, (case, response.status_code, code)
        return response

    with ExitStack() as stack:

        def login(name):
            client = stack.enter_context(
                httpx.Client(base_url=origin, headers={"origin": origin}, trust_env=False)
            )
            if name == "owner":
                expect("guest", client.get(endpoint), 401)
            auth = expect(
                "login_" + name,
                client.post(
                    "/api/v1/auth/login", json={"username": name, "password": passwords[name]}
                ),
                200,
            )
            if name == "owner":
                expect("missing_csrf", client.post(endpoint, json=body), 403)
            client.headers["x-csrf-token"] = auth.json()["csrf_token"]
            return client

        owner, other, reader = (login(name) for name in ("owner", "other", "reader"))
        expect("read_only_list", reader.get(endpoint), 200)
        expect("read_only_write", reader.post(endpoint, json=body), 403)
        expect("invalid_field", owner.post(endpoint, json={**body, "amount_cents": "875"}), 422)
        created = expect("create", owner.post(endpoint, json=body), 201).json()
        record = endpoint + "/" + created["id"]
        assert expect("list", owner.get(endpoint), 200).json()["items"] == [created]
        assert expect("detail", owner.get(record), 200).json() == created
        assert expect("other_list", other.get(endpoint), 200).json()["items"] == []
        expect("other_detail", other.get(record), 404)
        patch = {"version": created["version"], "paid": True}
        expect("other_write", other.patch(record, json=patch), 404)
        updated = expect("partial_update", owner.patch(record, json=patch), 200).json()
        assert updated["version"] == created["version"] + 1
        assert all(updated[k] == v for k, v in {**body, "paid": True}.items())
        expect("old_version", owner.patch(record, json=patch), 409)
        expect("delete", owner.delete(record, params={"version": updated["version"]}), 204)
        expect("after_delete", owner.get(record), 404)
        expect("logout", owner.post("/api/v1/auth/logout"), 204)
        expect("after_logout", owner.get(endpoint), 401)
    return outcomes


def acceptance(database, trial, links, interventions):
    if not CLI or not __debug__:
        raise SystemExit("Use a non-optimized Python with cmstack installed")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("CM_", "P1C_TEST_", "PYTHONPATH"))
    }
    env.update(
        CM_ENV="test",
        CM_DATABASE_URL=f"sqlite:///{database.as_posix()}",
        CM_ORIGIN=origin,
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        PATH=str(BIN) + os.pathsep + env["PATH"],
    )
    if links:
        env.update(PIP_FIND_LINKS=links.resolve().as_uri(), PIP_NO_INDEX="1")
    times = []

    def run(*args, extra=None, executable=CLI):
        started = time.perf_counter()
        result = subprocess.run(
            [executable, *args],
            cwd=APP,
            env={**env, **(extra or {})},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
        times.append(
            {
                "args": list(args),
                "exit": result.returncode,
                "ms": round(1000 * (time.perf_counter() - started), 2),
            }
        )
        if result.returncode:
            if not extra:
                print(result.stdout[-1700:], result.stderr[-1700:], file=sys.stderr)
            raise RuntimeError(f"Failed command {args}")
        return result.stdout

    run("migrate")
    assert database.is_file()
    run("doctor")
    quality = json.loads(run("ai", "quality", "check", "src/app/modules/invoices/models.py"))
    assert quality["status"] == "PASS"
    assert {r["id"] for r in quality["checks"]} == {"pytest", "ruff", "contracts", "database"}
    run("build")
    bundle = audit_bundle()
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
    with live_api(env, port):
        http = http_checks(origin, passwords)
        browser = {"P1C_TEST_PASSWORD": passwords["owner"]}
        pw = APP / ".local/playwright.json"
        previous = pw.stat().st_mtime_ns if pw.exists() else None
        if trial:
            result = json.loads(
                run(
                    "ai",
                    "lab",
                    "finish",
                    trial,
                    "--acceptance",
                    "PASS",
                    *(
                        ["--interventions", str(interventions)]
                        if interventions is not None
                        else ["--interventions-unknown"]
                    ),
                    "--check",
                    'types=["pnpm","typecheck"]',
                    "--check",
                    'build=["pnpm","build"]',
                    "--test",
                    'browser=["pnpm","exec","playwright","test"]',
                    extra=browser,
                )
            )
            assert result["acceptance_status"] == "PASS", (result["tests"], result["checks"])
        else:
            run("exec", "playwright", "test", extra=browser, executable=shutil.which("pnpm"))
        assert pw.stat().st_mtime_ns != previous
        report = json.loads(pw.read_bytes())
        cases = {spec["title"]: spec["ok"] for s in report["suites"] for spec in s["specs"]}
        assert len(cases) == 3 and all(cases.values()) and report["stats"]["expected"] == 3
        assert not any(report["stats"][key] for key in ("unexpected", "flaky", "skipped"))
    return {
        "status": "PASS",
        "environment": "loopback, temporary SQLite, installed CLI",
        "quality": quality,
        "bundle": bundle,
        "http_status": http,
        "chromium": {"cases": cases, "stats": report["stats"]},
        "timings": times,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--finish-ui-trial", help="Open Lab record relative to invoice-desk")
    parser.add_argument("--interventions", type=int, help="Counted human interventions in this trial")
    parser.add_argument(
        "--build-links", type=Path, help="Offline pip wheel directory for isolated builds"
    )
    args = parser.parse_args()
    local = APP / ".local"
    local.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=local) as temp:
        data = acceptance(
            Path(temp) / "acceptance.db", args.finish_ui_trial, args.build_links, args.interventions
        )
        print(json.dumps(data, indent=2))
