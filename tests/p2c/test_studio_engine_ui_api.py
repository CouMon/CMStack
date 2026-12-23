import json
from pathlib import Path

import cmstack.studio_engine as studio_engine_module
import pytest
from cmstack.change_guard import LockedChangeError
from cmstack.studio_engine import StudioEngine, StudioEngineError

REPO = Path(__file__).resolve().parents[2]
SFC_TOOL = REPO / "packages/cmvue/studio/sfc.mjs"
VUE_MODULE_ROOT = REPO / "apps/reference/web"


def make_workspace(tmp_path: Path) -> tuple[Path, StudioEngine]:
    (tmp_path / "cmstack.toml").write_text(
        '[frontend]\nsource = "web/src"\n[boundaries]\ndesign = ["design"]\n',
        encoding="utf-8",
    )
    (tmp_path / "web/src/pages").mkdir(parents=True)
    (tmp_path / "design").mkdir()
    (tmp_path / "design/design-spec.json").write_text(
        json.dumps({"status": "approved", "tokens": {"brand-primary": "#123456"}}),
        encoding="utf-8",
    )
    source = tmp_path / "web/src/pages/Page.vue"
    source.write_text(
        "<template>\n  <button class=\"old\">Save</button>\n</template>\n",
        encoding="utf-8",
    )
    return source, StudioEngine(
        tmp_path,
        ["web/src/pages"],
        sfc_tool=SFC_TOOL,
        vue_module_root=VUE_MODULE_ROOT,
    )


def test_sources_are_listed_and_read_only_inside_frontend_allowlist(tmp_path):
    source, studio = make_workspace(tmp_path)
    (tmp_path / "web/src/pages/Other.vue").write_text("<template><p>Other</p></template>")
    (tmp_path / "web/src/Outside.vue").write_text("<template><p>Outside</p></template>")

    assert studio.dispatch("list_sources")["sources"] == [
        "web/src/pages/Other.vue",
        "web/src/pages/Page.vue",
    ]
    read = studio.dispatch("read_source", {"path": "web/src/pages/Page.vue"})
    assert read["text"] == source.read_bytes().decode("utf-8")
    assert len(read["sha256"]) == 64
    with pytest.raises(StudioEngineError, match="outside allowed_paths"):
        studio.dispatch("read_source", {"path": "web/src/Outside.vue"})
    with pytest.raises(StudioEngineError, match="workspace-relative"):
        studio.dispatch("read_source", {"path": "../secret.vue"})


def test_studio_locks_persist_and_guard_preview_without_changing_acceptance(tmp_path):
    source, studio = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    node = studio.dispatch("locate", {"path": path})["elements"][0]
    studio.dispatch("lock", {"path": path, "start_line": 2, "end_line": 2, "reason": "Owner review"})
    assert not (tmp_path / "design/accepted-regions.json").exists()

    with pytest.raises(LockedChangeError, match="locked lines 2-2"):
        studio.dispatch(
            "preview",
            {"path": path, "node_id": node["id"], "operation": {"kind": "set_text", "value": "Blocked"}},
        )

    restarted = StudioEngine(tmp_path, ["web/src/pages"], sfc_tool=SFC_TOOL, vue_module_root=VUE_MODULE_ROOT)
    with pytest.raises(LockedChangeError):
        restarted.dispatch(
            "preview",
            {"path": path, "node_id": node["id"], "operation": {"kind": "set_text", "value": "Blocked"}},
        )
    assert restarted.dispatch("unlock", {"path": path, "start_line": 2, "end_line": 2})["unlocked"] == 1
    preview = restarted.dispatch(
        "preview",
        {"path": path, "node_id": node["id"], "operation": {"kind": "set_text", "value": "Allowed"}},
    )
    assert preview["written"] is False
    assert "Save</button>" in source.read_text(encoding="utf-8")


def test_lock_input_validation_and_whole_file_unlock(tmp_path):
    _, studio = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    for args in (
        {"path": path, "start_line": True, "end_line": 2},
        {"path": path, "start_line": 4, "end_line": 2},
        {"path": path, "start_line": 1},
    ):
        with pytest.raises(StudioEngineError):
            studio.dispatch("lock", args)
    studio.dispatch("lock", {"path": path, "reason": "accepted"})
    assert studio.dispatch("unlock", {"path": path})["unlocked"] == 1
    assert studio.dispatch("unlock", {"path": path})["unlocked"] == 0


def test_ai_context_contains_selection_intent_and_unverified_design_state(tmp_path):
    _, studio = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    selected = studio.dispatch("locate", {"path": path})["elements"][0]
    context = studio.dispatch(
        "ai_context",
        {"path": path, "node_id": selected["id"], "intent": "Make the button clearer"},
    )
    assert context["schema"] == "cmstack.cmstudio.ai-context"
    assert context["selection"]["line"] == 2
    assert context["selection"]["element"]["id"] == selected["id"]
    assert "class=\"old\"" in context["selection"]["source_excerpt"]
    assert context["intent"] == "Make the button clearer"
    assert context["design"]["visual_approval"] == "UNVERIFIED"
    with pytest.raises(StudioEngineError, match="stale"):
        studio.dispatch("ai_context", {"path": path, "node_id": "missing"})


def test_insert_component_uses_server_registry_descriptor(tmp_path, monkeypatch):
    _, studio = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    selected = studio.dispatch("locate", {"path": path})["elements"][0]
    actual = studio_engine_module.build_design_bridge
    monkeypatch.setattr(
        studio_engine_module,
        "build_design_bridge",
        lambda root: {
            **actual(root),
            "components": [
                {
                    "id": "CmButton",
                    "package": "@cmvue/ui",
                    "import_path": "@cmvue/ui/button",
                    "props": ["type", "loading"],
                }
            ],
        },
    )
    preview = studio.dispatch(
        "preview",
        {
            "path": path,
            "node_id": selected["id"],
            "operation": {
                "kind": "insert_component",
                "component": "CmButton",
                "index": 1,
                "component_descriptor": {
                    "name": "Evil",
                    "import_path": "evil",
                    "props": ["onclick"],
                },
            },
        },
    )
    assert "@cmvue/ui/button" in preview["diff"]
    assert "Evil" not in preview["diff"]
    with pytest.raises(StudioEngineError, match="registered CMVue"):
        studio.dispatch(
            "preview",
            {
                "path": path,
                "node_id": selected["id"],
                "operation": {
                    "kind": "insert_component",
                    "component": "Unknown",
                    "index": 1,
                },
            },
        )


def test_versions_do_not_expose_persisted_source_snapshots(tmp_path):
    _, studio = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    selected = studio.dispatch("locate", {"path": path})["elements"][0]
    preview = studio.dispatch(
        "preview",
        {"path": path, "node_id": selected["id"], "operation": {"kind": "set_text", "value": "Changed"}},
    )
    applied = studio.dispatch(
        "apply", {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]}
    )
    versions = studio.dispatch("versions")["versions"]
    assert versions[0]["id"] == applied["version_id"]
    assert "before" not in versions[0] and "after" not in versions[0]


def test_versions_can_be_compared_and_rollback_remains_reviewed(tmp_path):
    source, studio = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    first_node = studio.dispatch("locate", {"path": path})["elements"][0]
    first_preview = studio.dispatch(
        "preview",
        {"path": path, "node_id": first_node["id"], "operation": {"kind": "set_text", "value": "First"}},
    )
    first = studio.dispatch(
        "apply", {"review_id": first_preview["review_id"], "reviewed_sha256": first_preview["new_sha256"]}
    )
    second_node = studio.dispatch("locate", {"path": path})["elements"][0]
    second_preview = studio.dispatch(
        "preview",
        {"path": path, "node_id": second_node["id"], "operation": {"kind": "set_text", "value": "Second"}},
    )
    second = studio.dispatch(
        "apply", {"review_id": second_preview["review_id"], "reviewed_sha256": second_preview["new_sha256"]}
    )
    comparison = studio.dispatch(
        "compare_versions",
        {"from_version_id": first["version_id"], "to_version_id": second["version_id"]},
    )
    assert "-  <button class=\"old\">First</button>" in comparison["diff"]
    assert "+  <button class=\"old\">Second</button>" in comparison["diff"]
    rollback = studio.dispatch("rollback", {"version_id": second["version_id"]})
    assert rollback["written"] is False
    assert second_preview["new_sha256"] in rollback["diff"] or "Second" in rollback["diff"]
    assert "Second" in source.read_text(encoding="utf-8")
