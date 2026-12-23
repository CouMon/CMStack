"""Start the isolated CMStudio Owner preview on Windows loopback."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "reports/p2c-cmstudio/runtime"
STATE = RUNTIME / "cmstudio-preview.json"
NODE_SCRIPT = ROOT / "tools/p2c_cmstudio_preview.mjs"
NODE = shutil.which("node.exe") or shutil.which("node")
PORT = 8313
URL = f"http://127.0.0.1:{PORT}"


def http_ready() -> bool:
    try:
        with urllib.request.urlopen(URL + "/__cmstudio/", timeout=2) as response:
            return response.status == 200 and "CMStudio" in response.read(2000).decode(
                "utf-8", errors="replace"
            )
    except (OSError, urllib.error.URLError):
        return False


def port_available() -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", PORT))
        except OSError:
            return False
    return True


def safe_environment() -> dict[str, str]:
    # Preserve the normal Windows runtime environment. Node's crypto provider
    # needs system variables beyond PATH and SystemRoot. Strip inherited
    # CMStack application overrides and Python virtual-environment overrides
    # so the child remains a local development server with no production
    # credentials or database settings.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("CM_") and key not in {"PYTHONPATH", "PYTHONHOME"}
    }
    env["PYTHONPATH"] = str(ROOT / "packages/cmstack/src")
    env["PYTHONUTF8"] = "1"
    return env


def write_state(value: dict[str, Any]) -> None:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, STATE)


def main() -> int:
    if os.name != "nt":
        raise SystemExit("This preview launcher is intended for the requested Windows host.")
    if NODE is None:
        raise SystemExit("Node.js is required to start the Vite development preview.")
    if not NODE_SCRIPT.is_file():
        raise SystemExit(f"CMStudio Vite launcher is unavailable: {NODE_SCRIPT}")
    if http_ready():
        print(f"CMStudio preview is already running at {URL}/__cmstudio/")
        return 0
    if not port_available():
        raise SystemExit(f"Preview port {PORT} is occupied by another local process.")

    log_dir = RUNTIME / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "cmstudio-preview.log"
    log = log_path.open("a", encoding="utf-8")
    flags = (
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    try:
        process = subprocess.Popen(
            [NODE, str(NODE_SCRIPT)],
            cwd=ROOT,
            env=safe_environment(),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            close_fds=True,
        )
    except Exception:
        log.close()
        raise

    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log.close()
            raise SystemExit(
                f"CMStudio preview exited with code {process.returncode}. See {log_path}"
            )
        if http_ready():
            state = {
                "status": "RUNNING",
                "url": URL,
                "workbench_url": URL + "/__cmstudio/",
                "pid": process.pid,
                "workspace": str((ROOT / "examples/cmstudio-preview").resolve()),
                "log": str(log_path.resolve()),
                "framework_core": "0.2.3",
                "cmvue": "0.2.10",
                "ready_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "readiness": {"status": 200, "route": "/__cmstudio/"},
                "network": "127.0.0.1",
                "persistence": "examples/cmstudio-preview/.cmstack/studio",
            }
            write_state(state)
            log.close()
            print(json.dumps(state, indent=2))
            return 0
        time.sleep(0.25)

    subprocess.run(
        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    log.close()
    raise SystemExit(f"CMStudio preview readiness timed out. See {log_path}")


if __name__ == "__main__":
    raise SystemExit(main())
