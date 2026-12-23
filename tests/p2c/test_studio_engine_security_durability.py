import json
import threading
from pathlib import Path

import cmstack.studio_engine as studio_engine_module
import pytest
from cmstack.studio_engine import StudioEngine, StudioEngineError

REPO = Path(__file__).resolve().parents[2]
SFC_TOOL = REPO / "packages/cmvue/studio/sfc.mjs"
VUE_MODULE_ROOT = REPO / "apps/reference/web"


def make_studio(tmp_path: Path, *, source_text: str | None = None) -> tuple[Path, StudioEngine]:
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
        source_text
        or "<template>\n  <button class=\"old\">Save</button>\n</template>\n",
        encoding="utf-8",
    )
    return source, StudioEngine(
        tmp_path,
        ["web/src/pages"],
        sfc_tool=SFC_TOOL,
        vue_module_root=VUE_MODULE_ROOT,
    )


def test_ai_context_redacts_credentials_from_excerpt_and_intent(tmp_path):
    source, studio = make_studio(
        tmp_path,
        source_text=(
            "<script setup>\n"
            "const apiKey = 'sk-cmstudio-test-secret-value'\n"
            "const password = 'owner-password-123'\n"
            "</script>\n"
            "<template>\n"
            "  <button>Save</button>\n"
            "</template>\n"
        ),
    )
    selected = studio.dispatch("locate", {"path": "web/src/pages/Page.vue"})["elements"][0]

    result = studio.dispatch(
        "ai_context",
        {
            "path": "web/src/pages/Page.vue",
            "node_id": selected["id"],
            "intent": "Use token=owner-intent-token to call API",
        },
    )

    exported = json.dumps(result, ensure_ascii=False)
    assert "sk-cmstudio-test-secret-value" not in exported
    assert "owner-password-123" not in exported
    assert "owner-intent-token" not in exported
    assert "[REDACTED]" in result["selection"]["source_excerpt"]
    assert source.is_file()


def test_version_state_is_bounded_and_rejects_a_single_oversized_entry(
    tmp_path, monkeypatch
):
    _, studio = make_studio(tmp_path)
    monkeypatch.setattr(studio_engine_module, "_MAX_STATE_BYTES", 2200)
    entries = [
        {
            "id": f"version-{index}",
            "path": "web/src/pages/Page.vue",
            "created_at": str(index),
            "before": "b" * 450,
            "after": "a" * 450,
            "after_sha256": "0" * 64,
            "review_id": "review",
        }
        for index in range(3)
    ]
    studio._write_state(lambda state: state["versions"].extend(entries))
    saved = json.loads(studio._state_path.read_text(encoding="utf-8"))
    assert len(studio._state_path.read_bytes()) <= 2200
    assert saved["versions"][-1]["id"] == "version-2"
    assert len(saved["versions"]) < 3

    before = studio._state_path.read_bytes()
    monkeypatch.setattr(studio_engine_module, "_MAX_STATE_BYTES", 300)
    with pytest.raises(StudioEngineError, match="storage budget"):
        studio._write_state(
            lambda state: state.update(
                reviews={"oversized": {"created_at": "now", "new_text": "x" * 2000}}
            )
        )
    assert studio._state_path.read_bytes() == before


def test_apply_and_lock_are_serialized_for_the_same_source(tmp_path, monkeypatch):
    source, studio = make_studio(tmp_path)
    path = "web/src/pages/Page.vue"
    selected = studio.dispatch("locate", {"path": path})["elements"][0]
    preview = studio.dispatch(
        "preview",
        {
            "path": path,
            "node_id": selected["id"],
            "operation": {"kind": "set_text", "value": "Applied"},
        },
    )
    entered_apply = threading.Event()
    continue_apply = threading.Event()
    apply_result: list[dict] = []
    apply_errors: list[BaseException] = []
    original_apply_locked = studio._apply_locked

    def pause_inside_write_lock(relative, source_path, review_id, review):
        entered_apply.set()
        if not continue_apply.wait(timeout=5):
            raise TimeoutError("Test did not release the apply lock")
        return original_apply_locked(relative, source_path, review_id, review)

    monkeypatch.setattr(studio, "_apply_locked", pause_inside_write_lock)

    def run_apply():
        try:
            apply_result.append(
                studio.dispatch(
                    "apply",
                    {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
                )
            )
        except BaseException as exc:  # captured for assertion in the test thread
            apply_errors.append(exc)

    worker = threading.Thread(target=run_apply)
    worker.start()
    try:
        assert entered_apply.wait(timeout=5)
        with pytest.raises(StudioEngineError, match="Another Studio write"):
            studio.dispatch("lock", {"path": path, "reason": "concurrent owner lock"})
    finally:
        continue_apply.set()
        worker.join(timeout=10)

    assert not worker.is_alive()
    assert not apply_errors
    assert apply_result and apply_result[0]["written"] is True
    assert "Applied" in source.read_text(encoding="utf-8")


def test_apply_restores_source_when_state_commit_raises(tmp_path, monkeypatch):
    source, studio = make_studio(tmp_path)
    original_text = source.read_text(encoding="utf-8")
    path = "web/src/pages/Page.vue"
    selected = studio.dispatch("locate", {"path": path})["elements"][0]
    preview = studio.dispatch(
        "preview",
        {
            "path": path,
            "node_id": selected["id"],
            "operation": {"kind": "set_text", "value": "Not committed"},
        },
    )

    def fail_state_write(_mutate):
        raise StudioEngineError("simulated durable state write failure")

    monkeypatch.setattr(studio, "_write_state", fail_state_write)
    with pytest.raises(StudioEngineError, match="simulated durable state"):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )
    assert source.read_text(encoding="utf-8") == original_text


def test_registered_component_insert_rejects_client_descriptor_spoofing(
    tmp_path, monkeypatch
):
    _, studio = make_studio(tmp_path)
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
                    "name": "EvilButton",
                    "import_path": "evil-package/path",
                    "props": ["onclick"],
                },
            },
        },
    )
    assert "@cmvue/ui/button" in preview["diff"]
    assert "evil-package" not in preview["diff"]
    with pytest.raises(StudioEngineError, match="registered CMVue"):
        studio.dispatch(
            "preview",
            {
                "path": path,
                "node_id": selected["id"],
                "operation": {
                    "kind": "insert_component",
                    "component": "EvilButton",
                    "index": 1,
                    "component_descriptor": {
                        "name": "EvilButton",
                        "import_path": "evil-package/path",
                        "props": ["onclick"],
                    },
                },
            },
        )


def test_registered_component_prop_edit_adds_and_replaces_safe_props(tmp_path, monkeypatch):
    _, studio = make_studio(
        tmp_path,
        source_text=(
            "<script setup>\n"
            "import CmButton from '@cmvue/ui/button'\n"
            "</script>\n"
            "<template>\n"
            "  <CmButton type=\"button\" loading />\n"
            "</template>\n"
        ),
    )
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
                    "props": ["type", "loading", "label"],
                }
            ],
        },
    )
    path = "web/src/pages/Page.vue"
    selected = next(
        item
        for item in studio.dispatch("locate", {"path": path})["elements"]
        if item["tag"] == "CmButton"
    )

    add_preview = studio.dispatch(
        "preview",
        {
            "path": path,
            "node_id": selected["id"],
            "operation": {"kind": "set_component_prop", "name": "loading", "value": True},
        },
    )
    assert ':loading="true"' in add_preview["diff"]

    replace_preview = studio.dispatch(
        "preview",
        {
            "path": path,
            "node_id": selected["id"],
            "operation": {"kind": "set_component_prop", "name": "type", "value": "submit"},
        },
    )
    assert 'type="button"' in replace_preview["diff"]
    assert 'type="submit"' in replace_preview["diff"]

    with pytest.raises(StudioEngineError, match="Vue source could not be parsed"):
        studio.dispatch(
            "preview",
            {
                "path": path,
                "node_id": selected["id"],
                "operation": {
                    "kind": "set_component_prop",
                    "name": "onclick",
                    "value": "alert(1)",
                },
            },
        )


def test_registered_component_prop_edit_rejects_dynamic_binding_and_spoofed_descriptor(
    tmp_path, monkeypatch
):
    _, studio = make_studio(
        tmp_path,
        source_text=(
            "<script setup>\n"
            "import CmButton from '@cmvue/ui/button'\n"
            "const busy = true\n"
            "</script>\n"
            "<template>\n"
            "  <CmButton :loading=\"busy\" />\n"
            "</template>\n"
        ),
    )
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
                    "props": ["loading"],
                }
            ],
        },
    )
    path = "web/src/pages/Page.vue"
    selected = next(
        item
        for item in studio.dispatch("locate", {"path": path})["elements"]
        if item["tag"] == "CmButton"
    )
    with pytest.raises(StudioEngineError, match="Vue source could not be parsed"):
        studio.dispatch(
            "preview",
            {
                "path": path,
                "node_id": selected["id"],
                "operation": {"kind": "set_component_prop", "name": "loading", "value": False},
            },
        )
