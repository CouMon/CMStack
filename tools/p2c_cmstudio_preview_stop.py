"""Stop only the CMStudio Vite preview recorded by its launcher."""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "reports/p2c-cmstudio/runtime/cmstudio-preview.json"


def main() -> int:
    if os.name != "nt":
        raise SystemExit("This preview stop script is intended for Windows.")
    if not STATE.is_file():
        print("No CMStudio preview state file is present.")
        return 0
    state = json.loads(STATE.read_text(encoding="utf-8"))
    pid = state.get("pid")
    if type(pid) is not int or pid <= 0:
        raise SystemExit("CMStudio preview PID is unavailable. No process was stopped.")
    result = subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        check=False,
        capture_output=True,
        text=True,
    )
    url = state.get("url")
    still_ready = False
    if isinstance(url, str):
        try:
            with urllib.request.urlopen(url + "/__cmstudio/", timeout=1) as response:
                still_ready = response.status == 200
        except (OSError, urllib.error.URLError):
            pass
    if still_ready:
        raise SystemExit(
            f"The recorded process did not stop the CMStudio route. Inspect {state.get('log', 'the Vite log')}."
        )
    state["status"] = "STOPPED"
    state["stopped_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    state["stop_return_code"] = result.returncode
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(f"CMStudio preview stopped. Source and version snapshots remain at {state['workspace']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
