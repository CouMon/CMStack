"""Run installed wheels in an environment without frontend build tools or test dependencies."""

import argparse
import http.cookiejar
import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--python", required=True, type=Path)
    args = p.parse_args()
    interpreter = args.python.resolve()
    directory = ROOT / ".local" / ("runtime-smoke-" + uuid.uuid4().hex[:8])
    directory.mkdir(parents=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        CM_ENV="development",
        CM_ORIGIN=origin,
        CM_DATABASE_URL=f"sqlite:///{(directory / 'app.db').as_posix()}",
        CM_SQLITE_JOURNAL="DELETE",
        CM_APP_ID="runtime_smoke",
    )
    env.pop("PYTHONPATH", None)
    # Prove that runtime launch does not invoke node/npm/pnpm.
    env["PATH"] = str(interpreter.parent) + (
        os.pathsep + os.environ.get("SystemRoot", r"C:\Windows") + r"\System32"
        if os.name == "nt"
        else ":/usr/bin:/bin"
    )
    probe = subprocess.run(
        [
            str(interpreter),
            "-c",
            "import importlib.metadata,json,cmstack,reference; "
            "names=['pytest','psutil','psycopg','build']; "
            "installed={d.metadata['Name'].lower() for d in importlib.metadata.distributions()}; "
            "found={name:name in installed for name in names}; "
            "assert not any(found.values()),found; "
            "print(json.dumps({'framework':cmstack.__file__,'application':reference.__file__,'developer_or_pg_dependencies':found}))",
        ],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    installed = json.loads(probe.stdout)
    for cmd in (["migrate"], ["seed", "--credentials", str(directory / "credentials.json")]):
        subprocess.run(
            [str(interpreter), "-m", "cmstack.cli", *cmd],
            cwd=ROOT,
            env=env,
            check=True,
            stdout=subprocess.DEVNULL,
        )
    credentials = json.loads((directory / "credentials.json").read_text())
    with (directory / "api.log").open("wb") as log:
        child = subprocess.Popen(
            [str(interpreter), "-m", "cmstack.cli", "serve", "--port", str(port)],
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )
    headers = {"Origin": origin, "Content-Type": "application/json"}

    def call(path, method="GET", body=None):
        request = urllib.request.Request(
            origin + path,
            method=method,
            headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
        )
        with opener.open(request, timeout=10) as response:
            return response.status, response.read()

    try:
        for _ in range(100):
            try:
                if call("/health/ready")[0] == 200:
                    break
            except (OSError, urllib.error.URLError):
                if child.poll() is not None:
                    raise RuntimeError("Runtime startup failed") from None
                time.sleep(0.1)
        else:
            raise RuntimeError("Runtime readiness timeout")
        status, body = call("/")
        assert status == 200 and b'id="app"' in body
        _, body = call(
            "/api/v1/auth/login",
            "POST",
            {"username": credentials["username"], "password": credentials["password"]},
        )
        headers["X-CSRF-Token"] = json.loads(body)["csrf_token"]
        status, body = call("/api/v1/items", "POST", {"title": "installed wheel item"})
        assert status == 201
        item = json.loads(body)
        path = "/api/v1/items/" + item["id"]
        assert call(path)[0] == 200
        assert call("/api/v1/items")[0] == 200
        _, body = call(
            path,
            "PATCH",
            {
                "title": "updated",
                "description": "verified",
                "status": "done",
                "version": item["version"],
            },
        )
        assert call(path + "?version=" + str(json.loads(body)["version"]), "DELETE")[0] == 204
        assert call("/api/v1/auth/logout", "POST")[0] == 204
        try:
            call("/api/v1/auth/session")
        except urllib.error.HTTPError as exc:
            assert exc.code == 401
        else:
            raise AssertionError("Logout did not revoke session")
        report = {
            "status": "PASS",
            "runtime": "installed Lite wheels + locked runtime dependencies + static files",
            "node_used": False,
            "installed": installed,
            "flows": [
                "ready",
                "static frontend",
                "login",
                "create",
                "list",
                "read",
                "update",
                "delete",
                "logout",
                "revocation",
            ],
            "production_linux_gate": "UNVERIFIED",
            "notes": "Loopback smoke on Windows; not a Linux TLS/Nginx benchmark",
        }
        (ROOT / "reports/runtime-smoke.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2))
    finally:
        child.terminate()
        child.wait(10)


if __name__ == "__main__":
    main()
