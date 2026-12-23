"""Build and start persistent, isolated local P2-C application previews."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "reports/p2c-cmstudio/runtime"
PYTHON = ROOT / ".venv/Scripts/python.exe"
APPS = {
    "system-admin": {
        "directory": ROOT / "examples/system-admin",
        "port": 8311,
        "username": "owner-admin",
        "modules": "auth,users,rbac,menus,configuration,dictionaries,audit",
        "needs_official_modules": True,
    },
    "invoice-desk": {
        "directory": ROOT / "examples/invoice-desk",
        "port": 8312,
        "username": "owner-admin",
        "modules": "auth,invoices",
        "needs_official_modules": False,
    },
}


def run(command: list[str], *, cwd: Path, env: dict[str, str], timeout: int = 600) -> None:
    print("+", subprocess.list2cmdline(command), flush=True)
    completed = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        check=False,
        timeout=timeout,
    )
    if completed.returncode:
        raise RuntimeError(f"Command exited {completed.returncode}: {command!r}")


def port_is_available(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def wait_ready(url: str, process: subprocess.Popen[bytes], timeout: float = 45) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = "No response yet"
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"API process exited early with code {process.returncode}")
        try:
            with urllib.request.urlopen(url + "/health/ready", timeout=2) as response:
                body = response.read().decode("utf-8", errors="replace")
                if response.status == 200:
                    return {
                        "status": response.status,
                        "body": body[:1000],
                        "observed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    }
                last_error = f"HTTP {response.status}"
        except (OSError, urllib.error.URLError) as error:
            last_error = str(error)
        time.sleep(0.25)
    raise RuntimeError(f"Readiness timed out for {url}: {last_error}")


def prepare_python_path(name: str, app: dict[str, Any]) -> Path | None:
    if not app["needs_official_modules"]:
        return None
    target = RUNTIME / "python-packages" / name
    marker = target / ".wheel-set.json"
    wheels = sorted((app["directory"] / "vendor").glob("cmstack_module_*.whl"))
    if not wheels:
        raise RuntimeError(f"No official module wheels found under {app['directory'] / 'vendor'}")
    expected = {wheel.name: hashlib.sha256(wheel.read_bytes()).hexdigest() for wheel in wheels}
    expected_packages = {
        wheel.name.split("cmstack_module_", 1)[1].split("-", 1)[0]
        for wheel in wheels
    }
    installed_packages = {
        path.name for path in (target / "cmstack_official").glob("*") if path.is_dir()
    } if (target / "cmstack_official").is_dir() else set()
    if (
        marker.is_file()
        and json.loads(marker.read_text(encoding="utf-8")) == expected
        and expected_packages <= installed_packages
    ):
        return target
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            for member in archive.infolist():
                member_path = Path(member.filename)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise RuntimeError(f"Unsafe path in application module wheel: {member.filename}")
                destination = target / member_path
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
    marker.write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
    return target


def build_frontend(name: str, app: dict[str, Any]) -> Path:
    app_dir: Path = app["directory"]
    output = RUNTIME / "web" / name
    web_dir = app_dir / "web"
    app_dist = web_dir / "dist"
    app_manifest = app_dir / ".cmstack/build/vite-manifest.json"
    pnpm = shutil.which("pnpm.cmd") or shutil.which("pnpm")
    if pnpm is None:
        raise RuntimeError("pnpm is unavailable. Install the workspace-pinned pnpm version first.")
    cmvue_manifest = web_dir / "node_modules/@cmvue/ui/package.json"
    if not cmvue_manifest.is_file():
        raise RuntimeError(f"CMVue package is missing from this app's installed frontend: {cmvue_manifest}")
    cmvue_version = json.loads(cmvue_manifest.read_text(encoding="utf-8")).get("version")
    if cmvue_version != "0.2.10":
        raise RuntimeError(f"{name} uses CMVue {cmvue_version}, expected the requested 0.2.10 baseline")
    with tempfile.TemporaryDirectory(prefix="cmstack-p2c-build-") as temporary:
        temporary_dir = Path(temporary)
        backup_dist = temporary_dir / "dist-backup"
        had_dist = app_dist.exists()
        if had_dist:
            shutil.copytree(app_dist, backup_dist)
        had_manifest = app_manifest.is_file()
        manifest_backup = app_manifest.read_bytes() if had_manifest else None
        try:
            run([pnpm, "--dir", str(web_dir), "exec", "vue-tsc", "--noEmit"], cwd=ROOT, env=os.environ.copy())
            run([pnpm, "--dir", str(web_dir), "exec", "vite", "build"], cwd=ROOT, env=os.environ.copy())
            if not (app_dist / "index.html").is_file():
                raise RuntimeError(f"Frontend build did not produce {app_dist / 'index.html'}")
            if output.exists():
                shutil.rmtree(output)
            shutil.copytree(app_dist, output)
            runtime_manifest = RUNTIME / "build-manifests" / f"{name}-vite-manifest.json"
            if app_manifest.is_file():
                runtime_manifest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(app_manifest, runtime_manifest)
        finally:
            if app_dist.exists():
                shutil.rmtree(app_dist)
            if had_dist:
                shutil.copytree(backup_dist, app_dist)
            if had_manifest:
                app_manifest.parent.mkdir(parents=True, exist_ok=True)
                app_manifest.write_bytes(manifest_backup or b"")
            elif app_manifest.exists():
                app_manifest.unlink()
    return output


def provision_app(name: str, app: dict[str, Any], static_dir: Path, log_file: Any) -> dict[str, Any]:
    app_dir: Path = app["directory"]
    port = int(app["port"])
    base_url = f"http://127.0.0.1:{port}"
    if not port_is_available(port):
        raise RuntimeError(f"Preview port {port} is already in use: {base_url}")

    database = RUNTIME / "databases" / f"{name}.sqlite"
    database.parent.mkdir(parents=True, exist_ok=True)
    credentials_file = RUNTIME / "credentials" / f"{name}.json"
    credentials_file.parent.mkdir(parents=True, exist_ok=True)
    database_preexisted = database.exists()
    credentials_preexisted = credentials_file.exists()
    if database_preexisted and not credentials_preexisted:
        raise RuntimeError(
            f"Database exists without its credential file, refusing account changes: {database}"
        )
    if credentials_file.exists():
        credentials = json.loads(credentials_file.read_text(encoding="utf-8"))
    else:
        credentials = {"username": str(app["username"]), "password": secrets.token_urlsafe(24)}
        credentials_file.write_text(json.dumps(credentials, indent=2) + "\n", encoding="utf-8")

    python_path_parts = [str(app_dir / "src"), str(ROOT / "packages/cmstack/src")]
    module_path = prepare_python_path(name, app)
    if module_path is not None:
        python_path_parts.insert(0, str(module_path))
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("CM_") and key not in {"PYTHONPATH", "PYTHONHOME"}
    }
    env.update(
        {
            "CM_ENV": "test",
            "CM_DATABASE_URL": f"sqlite:///{database.as_posix()}",
            "CM_SQLITE_JOURNAL": "DELETE",
            "CM_ORIGIN": base_url,
            "CM_WEB_URL": base_url,
            "CM_APP_ID": name.replace("-", "_"),
            "CM_MODULES": str(app["modules"]),
            "CM_ACCOUNT_PASSWORD": str(credentials["password"]),
            "PYTHONPATH": os.pathsep.join(python_path_parts),
        }
    )

    if not database_preexisted:
        run([str(PYTHON), "-m", "cmstack.cli", "migrate"], cwd=app_dir, env=env, timeout=180)
        run(
            [
                str(PYTHON),
                "-m",
                "cmstack.cli",
                "account",
                "--username",
                str(credentials["username"]),
                "--role",
                "admin",
            ],
            cwd=app_dir,
            env=env,
            timeout=180,
        )
    server_command = [
        str(PYTHON),
        "-m",
        "cmstack.cli",
        "serve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--static",
        str(static_dir.resolve()),
        "--no-access-log",
    ]
    process = subprocess.Popen(
        server_command,
        cwd=app_dir,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        close_fds=True,
    )
    process_started_epoch = time.time()
    try:
        readiness = wait_ready(base_url, process)
        with urllib.request.urlopen(base_url + "/", timeout=3) as response:
            index_status = response.status
    except Exception:
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        raise
    return {
        "name": name,
        "url": base_url,
        "health_url": base_url + "/health/ready",
        "health_receipt": readiness,
        "index_status": index_status,
        "pid": process.pid,
        "port": port,
        "database": str(database),
        "credentials_file": str(credentials_file),
        "static_dir": str(static_dir.resolve()),
        "python": str(PYTHON.resolve()),
        "core_version": "0.2.3",
        "cmvue_version": json.loads(
            (app_dir / "web/node_modules/@cmvue/ui/package.json").read_text(encoding="utf-8")
        )["version"],
        "process_started_epoch": process_started_epoch,
        "command": server_command,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="Reuse the current runtime frontend bundles instead of running the two frontend builds.",
    )
    arguments = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("This launcher is intended for the requested Windows local previews.")
    if not PYTHON.is_file():
        raise SystemExit(f"Core 0.2.3 workspace Python environment is missing: {PYTHON}")

    RUNTIME.mkdir(parents=True, exist_ok=True)
    state_path = RUNTIME / "previews.json"
    if state_path.exists():
        prior = json.loads(state_path.read_text(encoding="utf-8"))
        if prior.get("status") == "RUNNING":
            live = []
            for preview in prior.get("previews", []):
                try:
                    with urllib.request.urlopen(preview["health_url"], timeout=1) as response:
                        if response.status == 200:
                            live.append(preview["name"])
                except (OSError, urllib.error.URLError):
                    pass
            if live:
                raise SystemExit(
                    "Preview(s) already running: "
                    + ", ".join(live)
                    + ". Use `python tools/p2c_preview_runtime_stop.py` before restarting."
                )

    state: dict[str, Any] = {
        "status": "STARTING",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "runtime_dir": str(RUNTIME.resolve()),
        "framework_core": "0.2.3",
        "cmvue": "0.2.10",
        "previews": [],
        "logs": [],
    }
    (RUNTIME / "logs").mkdir(exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    open_logs: list[Any] = []
    try:
        for name, app in APPS.items():
            if arguments.no_build:
                static_dir = RUNTIME / "web" / name
                if not (static_dir / "index.html").is_file():
                    raise RuntimeError(f"--no-build requested but no frontend bundle exists at {static_dir}")
            else:
                static_dir = build_frontend(name, app)
            log_path = RUNTIME / "logs" / f"{name}.log"
            log_file = log_path.open("a", encoding="utf-8")
            open_logs.append(log_file)
            preview = provision_app(name, app, static_dir, log_file)
            state["previews"].append(preview)
            state["logs"].append(str(log_path))
            state["status"] = "PARTIAL"
            state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        state["status"] = "RUNNING"
        state["ready_receipt"] = {
            "status": "PASS",
            "apps": {
                preview["name"]: {
                    "url": preview["url"],
                    "readiness_status": preview["health_receipt"]["status"],
                    "index_status": preview["index_status"],
                }
                for preview in state["previews"]
            },
            "observed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(state["ready_receipt"], indent=2))
        print(f"Preview state: {state_path}")
        print(f"Login credentials are in: {RUNTIME / 'credentials'}")
        return 0
    except Exception as error:
        state["status"] = "FAIL"
        state["failure"] = f"{type(error).__name__}: {error}"
        state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        for preview in state.get("previews", []):
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(preview["pid"]), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass
        raise
    finally:
        for log_file in open_logs:
            log_file.close()


if __name__ == "__main__":
    raise SystemExit(main())
