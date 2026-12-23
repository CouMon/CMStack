"""Stop only CMStack P2-C preview API processes recorded by the runtime launcher."""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "reports/p2c-cmstudio/runtime"
STATE = RUNTIME / "previews.json"
PYTHON = ROOT / ".venv/Scripts/python.exe"


def main() -> int:
    if os.name != "nt":
        raise SystemExit("This stop script is intended for the requested Windows local previews.")
    if not STATE.is_file():
        print("No P2-C preview state file exists.")
        return 0
    if not PYTHON.is_file():
        raise SystemExit(f"Core 0.2.3 workspace Python environment is missing: {PYTHON}")
    try:
        import psutil
    except ImportError as error:
        raise SystemExit("psutil is required from the CMStack workspace Python environment.") from error

    state: dict[str, Any] = json.loads(STATE.read_text(encoding="utf-8"))
    outcomes: list[dict[str, Any]] = []
    failures = False
    for preview in state.get("previews", []):
        pid = int(preview["pid"])
        try:
            process = psutil.Process(pid)
            command_line = process.cmdline()
            executable = Path(process.exe()).resolve()
            expected_port = str(preview["port"])
            expected_args = [
                "-m",
                "cmstack.cli",
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                expected_port,
            ]
            if (
                executable != PYTHON.resolve()
                or command_line[1 : 1 + len(expected_args)] != expected_args
                or str(ROOT.resolve()).casefold() not in str(process.cwd()).casefold()
            ):
                outcomes.append(
                    {
                        "name": preview["name"],
                        "pid": pid,
                        "status": "SKIPPED",
                        "reason": "PID no longer matches the recorded CMStack preview process.",
                    }
                )
                continue
            creation_delta = abs(process.create_time() - float(preview["process_started_epoch"]))
            if creation_delta > 5:
                outcomes.append(
                    {
                        "name": preview["name"],
                        "pid": pid,
                        "status": "SKIPPED",
                        "reason": "PID creation time does not match the recorded process.",
                    }
                )
                continue
            completed = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and psutil.pid_exists(pid):
                time.sleep(0.2)
            stopped = not psutil.pid_exists(pid)
            outcomes.append(
                {
                    "name": preview["name"],
                    "pid": pid,
                    "status": "STOPPED" if stopped else "FAIL",
                    "taskkill_exit_code": completed.returncode,
                }
            )
            failures = failures or not stopped
        except psutil.NoSuchProcess:
            outcomes.append({"name": preview["name"], "pid": pid, "status": "ALREADY_STOPPED"})
        except (psutil.AccessDenied, OSError, subprocess.TimeoutExpired) as error:
            failures = True
            outcomes.append(
                {
                    "name": preview["name"],
                    "pid": pid,
                    "status": "FAIL",
                    "error": f"{type(error).__name__}: {error}",
                }
            )
    state["status"] = "STOP_FAILED" if failures else "STOPPED"
    state["stopped_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state["stop_receipt"] = {
        "status": "FAIL" if failures else "PASS",
        "processes": outcomes,
        "observed_at": state["stopped_at"],
    }
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(state["stop_receipt"], indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
