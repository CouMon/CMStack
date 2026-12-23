"""Windows production stripping and bundle budget evidence for CMStudio preview."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools/p2c_cmstudio_production_check.mjs"


def test_cmstudio_production_strip_and_initial_bundle_budgets():
    env = dict(os.environ)
    result = subprocess.run(
        ["node", str(SCRIPT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    payload = json.loads(result.stdout.splitlines()[-1])
    if payload["status"] == "SKIP":
        pytest.skip(payload["reason"])
    assert payload["status"] == "PASS", payload
    assert payload["checks"] == {
        "emitted_assets": True,
        "studio_markers_absent": True,
        "js_gzip_under_120_kib": True,
        "css_gzip_under_25_kib": True,
    }
    assert payload["marker_hits"] == []
    assert payload["totals"]["js_gzip_bytes"] <= 120 * 1024
    assert payload["totals"]["css_gzip_bytes"] <= 25 * 1024
