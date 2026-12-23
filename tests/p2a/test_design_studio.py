import json
import subprocess
import sys
from pathlib import Path

import pytest
from cmstack.ai_tools import run_tool
from cmstack.change_guard import LockedChangeError
from cmstack.design_bridge import build_design_bridge


def test_page_index_preserves_map_keys_and_legacy_page_arrays(tmp_path):
    source = tmp_path / "review.json"
    pages = {"z": {}, "a/b~c": {"layout": {"parts": ["body"]}}}
    source.write_text(json.dumps({"status": "approved", "pages": pages}))
    bridge = build_design_bridge(tmp_path, spec_path=source)
    assert bridge["pages"] == pages and bridge["layout"] is None
    assert bridge["studio"]["page_layouts"] == [
        {"page": "/pages/a~1b~0c", "layout": "/pages/a~1b~0c/layout"},
        {"page": "/pages/z", "layout": None},
    ]
    source.write_text(json.dumps({"status": "draft", "pages": ["Home.vue", {"layout": {}}]}))
    draft = build_design_bridge(tmp_path, spec_path=source)
    assert not draft["spec_approved"]
    assert draft["studio"]["page_layouts"] == [
        {"page": "/pages/0", "layout": None},
        {"page": "/pages/1", "layout": "/pages/1/layout"},
    ]
    assert not (tmp_path / "design").exists()


def test_spec_approval_does_not_transfer_to_fallback_or_override_tokens(tmp_path):
    assert build_design_bridge(tmp_path)["studio"]["tokens_origin"] is None
    style = tmp_path / "web/src/styles.css"
    style.parent.mkdir(parents=True)
    style.write_text(":root { --cm-example: temporary; }")
    assert build_design_bridge(tmp_path)["studio"]["tokens_origin"] == "css"
    design = tmp_path / "design"
    design.mkdir()
    baseline = design / "baseline-tokens.json"
    baseline.write_text('{"example":"baseline"}')
    spec = design / "design-spec.json"
    spec.write_text('{"status":"approved","layout":{"id":"shell"}}')
    bridge = build_design_bridge(tmp_path)
    assert bridge["spec_approved"] and bridge["studio"]["tokens_origin"] == "baseline"
    spec.write_text('{"status":"approved","tokens":{"example":"reviewed"}}')
    assert build_design_bridge(tmp_path)["studio"]["tokens_origin"] == "approved_spec"
    explicit = build_design_bridge(tmp_path, tokens_path=baseline)
    assert explicit["tokens"] == {"example": "baseline"}
    assert explicit["studio"]["tokens_origin"] == "explicit"


def test_region_override_is_inspection_only_and_cannot_replace_guard_locks(tmp_path):
    (tmp_path / "cmstack.toml").write_text('[boundaries]\ndesign = ["brand"]\n')
    page = tmp_path / "Page.vue"
    page.write_text("original")
    (tmp_path / "preview.json").write_text("[]")
    run_tool("design.accept", {"path": page.name}, tmp_path)
    bridge = run_tool("design.inspect", {"regions_path": "preview.json"}, tmp_path)
    assert bridge["accepted_regions"] == []
    assert bridge["studio"]["uses_guard_regions"] is False
    assert bridge["studio"]["guard_regions_path"] == "brand/accepted-regions.json"
    scope = {"allowed_paths": [page.name]}
    snapshot = run_tool("guard.snapshot", {**scope, "paths": [page.name]}, tmp_path)
    with pytest.raises(LockedChangeError):
        run_tool(
            "guard.preview",
            {
                **scope,
                "snapshot": snapshot,
                "path": page.name,
                "new_text": "changed",
                "write": True,
            },
            tmp_path,
        )
    assert page.read_text() == "original"


def test_studio_replay_exercises_real_cli_and_stdio_in_temporary_app(tmp_path):
    script = Path(__file__).resolve().parents[2] / "tools/p2a_studio.py"
    run = subprocess.run(
        [sys.executable, str(script)],
        cwd=tmp_path,
        check=True,
        timeout=90,
        capture_output=True,
        encoding="utf-8",
    )
    report = json.loads(run.stdout)
    assert report["status"] == "PASS" and report["cli_mcp_inspect_equal"]
    assert report["locked_write_rejected"] and report["stale_write_rejected"]
    assert report["written_sha256"] == report["guard_preview"]["new_sha256"]
    assert not list(tmp_path.iterdir())
