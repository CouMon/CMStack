"""Start and stop an isolated CMStack developer application on Windows.

The helper owns only the processes recorded in ``.cmstack/p3a-start.json``.
It does not migrate databases, create accounts, or start anything in production.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

STATE_NAME = ".cmstack/p3a-start.json"
LOG_DIR = ".cmstack/p3a-start"
WAIT_SECONDS = 30


def _windows_only() -> None:
    if os.name != "nt":
        raise SystemExit("p3a_start.py is intended for Windows local development.")


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _request_ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _load_state(app: Path) -> dict[str, object] | None:
    path = app / STATE_NAME
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Invalid process state {path}: {exc}") from exc
    if not isinstance(value, dict) or value.get("schema") != "cmstack.p3a-start":
        raise SystemExit(f"Unsupported process state {path}")
    return value


def _process_alive(pid: int) -> bool:
    # tasklist is available on supported Windows installations and avoids
    # interpreting access-denied as a stale process.
    result = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        return False
    return f'"{pid}"' in result.stdout


def _terminate_pid(pid: int) -> bool:
    if not _process_alive(pid):
        return False
    result = subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.returncode == 0


def _validate_app(app: Path, python: Path) -> None:
    if not app.is_dir():
        raise SystemExit(f"Application directory does not exist: {app}")
    if not (app / "cmstack.toml").is_file():
        raise SystemExit(f"Missing cmstack.toml in {app}")
    if not (app / "web/package.json").is_file():
        raise SystemExit(f"Missing web/package.json in {app}")
    if not python.is_file():
        raise SystemExit(f"Python executable does not exist: {python}")


def _runtime_environment(app: Path, api_port: int) -> dict[str, str]:
    """Build the shared API/Vite environment for one application."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("CM_", "P3A_")) and key not in {"PYTHONHOME", "PYTHONPATH"}
    }
    env.update(
        {
            "CM_ENV": "development",
            "CM_ORIGIN": f"http://127.0.0.1:{api_port}",
            "CM_DATABASE_URL": os.environ.get(
                "CM_DATABASE_URL", f"sqlite:///{(app / '.local/reference.db').as_posix()}"
            ),
            "PYTHONUTF8": "1",
        }
    )
    return env


def _api_environment(app: Path, env: dict[str, str]) -> dict[str, str]:
    """Add generated application imports to the API process only."""
    child_env = dict(env)
    generated_main = app / "src/app/main.py"
    if generated_main.is_file():
        existing_pythonpath = os.environ.get("PYTHONPATH", "")
        child_env["PYTHONPATH"] = os.pathsep.join(
            value for value in (str(app / "src"), existing_pythonpath) if value
        )
    return child_env


def start(app: Path, python: Path, api_port: int, frontend_port: int) -> dict[str, object]:
    _windows_only()
    app = app.resolve()
    python = python.resolve()
    _validate_app(app, python)
    current = _load_state(app)
    if current and any(
        _process_alive(int(item["pid"])) for item in current.get("processes", []) if isinstance(item, dict)
    ):
        raise SystemExit(f"CMStack preview already owns processes in {app / STATE_NAME}")
    if not _port_free(api_port):
        raise SystemExit(f"API port {api_port} is already in use")
    if not _port_free(frontend_port):
        raise SystemExit(f"Frontend port {frontend_port} is already in use")
    pnpm = shutil.which("pnpm.cmd") or shutil.which("pnpm")
    if not pnpm:
        raise SystemExit("pnpm is required to start the Vite development server")

    logs = app / LOG_DIR
    logs.mkdir(parents=True, exist_ok=True)
    env = _runtime_environment(app, api_port)
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    api_log = (logs / "api.log").open("ab")
    web_log = (logs / "web.log").open("ab")
    processes: list[dict[str, object]] = []
    try:
        api_env = _api_environment(app, env)
        api = subprocess.Popen(
            [str(python), "-m", "cmstack.cli", "dev", "--host", "127.0.0.1", "--port", str(api_port)],
            cwd=app,
            env=api_env,
            stdin=subprocess.DEVNULL,
            stdout=api_log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        processes.append({"name": "api", "pid": api.pid})
        web = subprocess.Popen(
            [pnpm, "--dir", str(app / "web"), "dev", "--host", "127.0.0.1", "--port", str(frontend_port)],
            cwd=app,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=web_log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        processes.append({"name": "frontend", "pid": web.pid})
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            if api.poll() is not None or web.poll() is not None:
                raise SystemExit("Preview process exited during startup. Inspect .cmstack/p3a-start/*.log")
            if _request_ready(f"http://127.0.0.1:{api_port}/health/ready") and _request_ready(
                f"http://127.0.0.1:{frontend_port}/"
            ):
                state = {
                    "schema": "cmstack.p3a-start",
                    "app": str(app),
                    "python": str(python),
                    "api_url": f"http://127.0.0.1:{api_port}",
                    "frontend_url": f"http://127.0.0.1:{frontend_port}",
                    "processes": processes,
                    "database_url": env["CM_DATABASE_URL"],
                }
                (app / STATE_NAME).parent.mkdir(parents=True, exist_ok=True)
                (app / STATE_NAME).write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                return state
            time.sleep(0.2)
        raise SystemExit("Preview startup timed out. Inspect .cmstack/p3a-start/*.log")
    except BaseException:
        for item in processes:
            _terminate_pid(int(item["pid"]))
        raise
    finally:
        api_log.close()
        web_log.close()


def stop(app: Path) -> dict[str, object]:
    _windows_only()
    app = app.resolve()
    state = _load_state(app)
    if state is None:
        return {"status": "NOT_RUNNING", "app": str(app)}
    stopped = [_terminate_pid(int(item["pid"])) for item in state.get("processes", []) if isinstance(item, dict)]
    (app / STATE_NAME).unlink(missing_ok=True)
    return {"status": "STOPPED", "app": str(app), "stopped": sum(stopped)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop"))
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--python", type=Path, help="Python executable in the application venv")
    parser.add_argument("--api-port", type=int, default=8000)
    parser.add_argument("--frontend-port", type=int, default=5173)
    args = parser.parse_args()
    if args.action == "stop":
        print(json.dumps(stop(args.app), indent=2))
        return 0
    if args.python is None:
        parser.error("--python is required for start")
    print(json.dumps(start(args.app, args.python, args.api_port, args.frontend_port), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
