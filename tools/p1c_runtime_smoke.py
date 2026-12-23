"""Run in an unpacked invoice release using its runtime-only Python and -I."""

import hashlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from http.client import HTTPConnection
from pathlib import Path


def verify():
    root = Path.cwd()
    manifest = json.loads((root / "runtime-manifest.json").read_bytes())
    if not __debug__ or not sys.flags.isolated or manifest["node_required_at_runtime"]:
        raise SystemExit("Use python -I with the extracted static release")
    for entry in manifest["files"]:
        path = (root / entry["path"]).resolve()
        assert path.is_relative_to(root)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"]
    versions = {name: importlib.metadata.version(name) for name in ("cmstack", "invoice-desk")}
    for name in ("cmstack", "app"):
        assert Path(importlib.util.find_spec(name).origin).is_relative_to(Path(sys.prefix))
    assert all(importlib.util.find_spec(name) is None for name in ("pytest", "httpx", "build"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with tempfile.TemporaryDirectory(dir=root) as temp:
        db = Path(temp) / "smoke.db"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CM_", "PYTHON"))}
        env.update(
            CM_ENV="test",
            CM_DATABASE_URL=f"sqlite:///{db.as_posix()}",
            CM_ORIGIN=f"http://127.0.0.1:{port}",
            PATH=str(Path(sys.executable).parent),
        )
        assert not shutil.which("node", path=env["PATH"])
        python = [sys.executable, "-I"]
        cli = [*python, "-m", "cmstack.cli"]
        subprocess.run([*cli, "migrate"], env=env, check=True, stdout=sys.stderr)
        assert db.is_file()
        probe = """
import sys, json
from app.main import create_app
from cmstack import cli
create_app()
toolkit = {'ai_tools', 'change_guard', 'context_engine', 'design_bridge', 'efficiency_lab',
           'mcp_stdio', 'module_generator', 'quality_engine'}
print(json.dumps(sorted(name for name in toolkit if 'cmstack.' + name in sys.modules)))
"""
        imported = json.loads(subprocess.check_output([*python, "-c", probe], env=env))
        assert imported == []
        statuses = {}
        with subprocess.Popen(
            [*cli, "serve", "--port", str(port), "--no-access-log"], env=env, stdout=sys.stderr
        ) as server:
            try:
                for path, expected in [
                    ("/health/ready", 200),
                    ("/", 200),
                    ("/invoices", 200),
                    ("/api/v1/invoices", 401),
                ]:
                    deadline = time.monotonic() + 25
                    while True:
                        conn = HTTPConnection("127.0.0.1", port, timeout=3)
                        try:
                            conn.request("GET", path)
                            response = conn.getresponse()
                            content = response.read()
                            assert response.status == expected, (path, response.status)
                            if path in ("/", "/invoices"):
                                assert content == (root / "web/dist/index.html").read_bytes()
                            statuses[path] = response.status
                            break
                        except OSError:
                            if time.monotonic() > deadline or server.poll() is not None:
                                raise
                            time.sleep(0.2)
                        finally:
                            conn.close()
            finally:
                if server.poll() is None:
                    server.terminate()
                server.wait(timeout=10)
                # The Windows venv launcher can exit before SQLite releases the last handle.
                deadline = time.monotonic() + 8
                while True:
                    try:
                        db.unlink(missing_ok=True)
                        break
                    except PermissionError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.1)
    return {
        "status": "PASS",
        "installed_wheels": versions,
        "manifest_files": len(manifest["files"]),
        "development_packages_absent": ["pytest", "httpx", "build"],
        "node_on_path": False,
        "toolkit_modules_loaded_during_assembly": imported,
        "http": statuses,
        "environment": "Windows, isolated Python, temporary SQLite, loopback",
    }


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
