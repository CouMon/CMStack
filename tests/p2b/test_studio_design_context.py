"""CMStudio reads its design context through the configured Design Bridge."""

import json
from pathlib import Path

import pytest
from cmstack.studio_engine import StudioEngine, StudioEngineError

REPO = Path(__file__).resolve().parents[2]
SFC_TOOL = REPO / "packages/cmvue/studio/sfc.mjs"
VUE_MODULE_ROOT = REPO / "apps/reference/web"


def make_workspace(root: Path) -> tuple[Path, Path]:
    (root / "cmstack.toml").write_text(
        '[frontend]\nsource = "web/src"\n'
        '[boundaries]\ndesign = ["ui/design"]\n'
        '[components]\npackages = ["vendor/cmvue/package.json", "vendor/other/package.json"]\n',
        encoding="utf-8",
    )
    page = root / "web/src/Page.vue"
    page.parent.mkdir(parents=True)
    page.write_text("<template><button>Save</button></template>\n", encoding="utf-8")
    cmvue = root / "vendor/cmvue"
    cmvue.mkdir(parents=True)
    (cmvue / "package.json").write_text(
        json.dumps(
            {
                "name": "@cmvue/ui",
                "version": "9.8.7",
                "exports": {"./button": "./src/Button.vue", "./field": "./src/Field.vue"},
            }
        ),
        encoding="utf-8",
    )
    (cmvue / "src").mkdir()
    (cmvue / "src/Button.vue").write_text(
        "<script setup>defineProps<{ tone: string }>()</script>\n"
        '<template><button data-cm-component="CmButton" class="button">'
        "<slot /></button></template>\n",
        encoding="utf-8",
    )
    (cmvue / "src/Field.vue").write_text(
        '<template><label data-cm-component="CmField" class="field"><slot /></label></template>\n',
        encoding="utf-8",
    )
    (cmvue / "Unregistered.vue").write_text(
        '<template><div data-cm-component="Unregistered" /></template>\n',
        encoding="utf-8",
    )
    (cmvue / "src/styles.css").write_text(
        ".button { color: var(--cm-accent); } .field { border-radius: var(--cm-radius); }",
        encoding="utf-8",
    )
    other = root / "vendor/other"
    other.mkdir()
    (other / "package.json").write_text(
        json.dumps(
            {"name": "@other/ui", "version": "1.0.0", "exports": {"./button": "./Other.vue"}}
        ),
        encoding="utf-8",
    )
    (other / "Other.vue").write_text(
        '<template><button data-cm-component="OtherButton" /></template>\n',
        encoding="utf-8",
    )
    design = root / "ui/design"
    design.mkdir(parents=True)
    spec = design / "design-spec.json"
    spec.write_text(
        json.dumps({"status": "approved", "tokens": {"accent": "#123456", "radius": "4px"}}),
        encoding="utf-8",
    )
    return page, spec


def test_design_context_uses_configured_exports_and_approved_tokens_without_writes(tmp_path):
    page, spec = make_workspace(tmp_path)
    page_before = page.read_bytes()
    spec_before = spec.read_bytes()
    engine = StudioEngine(tmp_path, ["web/src"], sfc_tool=SFC_TOOL, vue_module_root=VUE_MODULE_ROOT)

    result = engine.dispatch("design_context")
    assert [item["export"] for item in result["components"]] == ["./button", "./field"]
    assert {item["package_version"] for item in result["components"]} == {"9.8.7"}
    assert all(item["package"] == "@cmvue/ui" for item in result["components"])
    assert result["tokens"] == {"accent": "#123456", "radius": "4px"}
    assert result["spec_approved"] is True
    assert result["spec_status"] == "approved"
    assert result["visual_approval"] == "UNVERIFIED"
    assert result["sources"]["spec"] == "ui/design/design-spec.json"
    assert result["sources"]["tokens"] == "ui/design/design-spec.json"
    assert result["input_status"] == {"spec": "PASS", "tokens": "PASS"}

    matching = engine.dispatch("design_context", {"query": "button"})
    assert [item["export"] for item in matching["components"]] == ["./button"]
    assert matching["tokens"] == {"accent": "#123456"}

    field = engine.dispatch("design_context", {"query": "field"})
    assert [item["export"] for item in field["components"]] == ["./field"]
    assert field["tokens"] == {"radius": "4px"}
    assert page.read_bytes() == page_before
    assert spec.read_bytes() == spec_before
    assert not (tmp_path / ".cmstack/studio/state.json").exists()


def test_design_context_does_not_expose_unapproved_fallback_tokens(tmp_path):
    _, spec = make_workspace(tmp_path)
    spec.write_text(
        json.dumps({"status": "draft", "tokens": {"accent": "#123456"}}), encoding="utf-8"
    )
    (tmp_path / "ui/design/baseline-tokens.json").write_text(
        json.dumps({"accent": "#abcdef"}), encoding="utf-8"
    )
    engine = StudioEngine(tmp_path, ["web/src"], sfc_tool=SFC_TOOL, vue_module_root=VUE_MODULE_ROOT)

    result = engine.dispatch("design_context")

    assert result["tokens"] == {}
    assert result["spec_approved"] is False
    assert result["spec_status"] == "draft"
    assert result["input_status"] == {"spec": "PASS", "tokens": "PASS"}
    assert result["studio"]["tokens_origin"] == "baseline"
    with pytest.raises(StudioEngineError, match="nonempty string"):
        engine.dispatch("design_context", {"query": " "})
