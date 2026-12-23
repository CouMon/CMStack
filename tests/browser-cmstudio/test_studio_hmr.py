import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tests/browser-cmstudio/studio-hmr.mjs"


def test_browser_observes_hmr_persisted_version_reload_and_guarded_rollback():
    env = dict(os.environ)
    env["PYTHON"] = sys.executable
    env["PYTHONPATH"] = os.pathsep.join(
        filter(
            None,
            [
                str(REPO / "packages/cmstack/src"),
                env.get("PYTHONPATH"),
            ],
        )
    )
    result = subprocess.run(
        ["node", str(SCRIPT)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "status": "PASS",
        "browserObservedHmr": True,
        "durableVersionAfterReload": True,
        "guardedRollback": True,
    }
