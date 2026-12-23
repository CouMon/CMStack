import json
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from cmstack.design_bridge import (
    build_design_bridge,
    design_directory,
    import_design_spec,
    record_accepted_region,
)
from cmstack.scaffold import create_project


def test_fresh_project_uses_shipped_vue_sources_and_css_before_install(tmp_path):
    # Only the unrelated core wheel is a fixture. create_project copies the real frontend archives.
    wheel = tmp_path / "core.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("cmstack-0.2.2.dist-info/RECORD", "")
    workspace = tmp_path / "fresh"
    create_project(
        SimpleNamespace(
            directory=workspace,
            name="fresh",
            framework_wheel=wheel,
            cmvue_package=None,
            sdk_package=None,
        )
    )
    bridge = build_design_bridge(workspace)
    reference = build_design_bridge(Path(__file__).resolve().parents[2])
    assert {c["id"] for c in reference["components"]} >= {"CmButton", "CmField"}
    assert reference["sources"]["tokens"] == "apps/reference/design/baseline-tokens.json"
    assert bridge["sources"]["tokens"] == "web/src/styles.css"
    assert bridge["tokens"]["focus"] in (workspace / "web/src/styles.css").read_text()
    assert bridge["spec_approved"] is False
    assert bridge["input_status"]["spec"] == "UNVERIFIED"
    assert bridge["layout"] is bridge["pages"] is None
    assert not design_directory(workspace).exists()
    assert any("default" in item["slots"] for item in bridge["components"])
    for item in bridge["components"]:
        assert item["source"].startswith("vendor/")
        assert item["slots"] == sorted(set(item["slots"]))
        assert item["purpose"] and item["id"] in item["examples"][0]
        match = next(c for c in reference["components"] if c["id"] == item["id"])
        assert item["props"] == match["props"]
    button = next(item for item in bridge["components"] if item["id"] == "CmButton")
    field = next(item for item in bridge["components"] if item["id"] == "CmField")
    assert set(button["props"]) == {"loading", "disabled", "type", "variant"}
    assert {"loading", "disabled"} <= set(button["states"])
    assert "error" in field["states"]
    assert (
        record_accepted_region(workspace, "web/src/App.vue")["path"]
        == "design/accepted-regions.json"
    )
    assert build_design_bridge(workspace)["accepted_regions"][0]["path"] == "web/src/App.vue"


def test_configured_manifest_and_named_slots(tmp_path):
    (tmp_path / "cmstack.toml").write_text('[components]\npackages = ["ui/package.json"]\n')
    ui = tmp_path / "ui"
    source = ui / "src"
    source.mkdir(parents=True)
    (ui / "package.json").write_text(
        '{"name":"ui","exports":{"./panel":"./src/Panel.vue"}}'
    )
    (source / "Panel.vue").write_text(
        '<script setup lang="ts">\ndefineProps<{\n  disabled?: boolean\n}>()\n'
        '</script>\n<template>\n  <section class="cm-panel" '
        'data-cm-component="CmPanel" data-cm-state="empty">'
        '<slot name="heading" /><slot/></section>\n</template>'
    )
    (source / "styles.css").write_text(
        ".cm-panel { color: var(--cm-text); border-color: var(--cm-border); }\n"
    )
    (item,) = build_design_bridge(tmp_path)["components"]
    assert item["import_path"] == "ui/panel"
    assert item["props"] == ["disabled"]
    assert item["slots"] == ["default", "heading"]
    assert item["component_attributes"] == ["CmPanel"]
    assert item["states"] == ["default", "disabled", "empty"]
    assert item["design_tokens"] == ["--cm-border", "--cm-text"]
    assert item["source_location"] == {
        "path": "ui/src/Panel.vue",
        "line": 7,
        "marker": "data-cm-component",
    }


def test_real_cmvue_model_dynamic_slot_state_and_token_metadata():
    root = Path(__file__).resolve().parents[2]
    components = {
        item["id"]: item for item in build_design_bridge(root)["components"]
    }

    descriptions = components["CmDescriptions"]
    descriptions_source = (
        root / "packages/cmvue/src/CmDescriptions.vue"
    ).read_text(encoding="utf-8")
    marker = 'data-cm-component="CmDescriptions"'
    marker_lines = [
        line_number
        for line_number, line in enumerate(descriptions_source.splitlines(), start=1)
        if marker in line
    ]
    assert len(marker_lines) == 1
    assert {"items", "columns", "loading", "error", "emptyText"} <= set(
        descriptions["props"]
    )
    assert descriptions["slots"] == ["empty", "loading"]
    assert descriptions["dynamic_slots"] == ["`label-${item.key}`", "item.key"]
    assert {"empty", "loading", "error"} <= set(descriptions["states"])
    assert not any(
        token.startswith("--cm-descriptions-")
        for token in descriptions["design_tokens"]
    )
    assert descriptions["source_location"] == {
        "path": "packages/cmvue/src/CmDescriptions.vue",
        "line": marker_lines[0],
        "marker": "data-cm-component",
    }

    modal = components["CmModal"]
    assert "modelValue" in modal["props"]
    assert modal["models"] == [
        {
            "name": "modelValue",
            "prop": "modelValue",
            "event": "update:modelValue",
            "source": "modelValue",
        }
    ]
    assert {"open", "closed"} <= set(modal["states"])
    assert modal["source_location"]["path"] == "packages/cmvue/src/CmModal.vue"

    checkbox = components["CmCheckbox"]
    assert checkbox["models"] == [
        {
            "name": "modelValue",
            "prop": "modelValue",
            "event": "update:modelValue",
            "source": "defineModel",
        }
    ]
    assert "modelValue" in checkbox["props"]

def test_real_cmvue_empty_and_upload_public_states_and_source_locations():
    root = Path(__file__).resolve().parents[2]
    components = {
        item["id"]: item for item in build_design_bridge(root)["components"]
    }
    table_source = (root / "packages/cmvue/src/CmDataTable.vue").read_text(encoding="utf-8")
    upload_source = (root / "packages/cmvue/src/CmFileUpload.vue").read_text(encoding="utf-8")

    assert 'v-else-if="!renderedRows.length"' in table_source
    assert 'name="empty"' in table_source
    assert {"empty", "loading", "error"} <= set(components["CmDataTable"]["states"])
    assert components["CmDataTable"]["source_location"]["path"] == (
        "packages/cmvue/src/CmDataTable.vue"
    )

    assert "const dragActive = ref(false)" in upload_source
    assert "const validationError = ref('')" in upload_source
    assert 'data-cm-component="CmFileUpload"' in upload_source
    assert {"dragActive", "validationError", "disabled"} <= set(
        components["CmFileUpload"]["states"]
    )
    assert components["CmFileUpload"]["source_location"]["path"] == (
        "packages/cmvue/src/CmFileUpload.vue"
    )

def test_approved_import_preserves_input_and_precedence(tmp_path):
    (tmp_path / "cmstack.toml").write_text('[boundaries]\ndesign = ["app/design"]\n')
    app = tmp_path / "app/design"
    app.mkdir(parents=True)
    baseline = app / "baseline-tokens.json"
    baseline.write_text('{"example":"baseline"}')
    source = tmp_path / "review.json"
    approved = {
        "status": "approved",
        "tokens": {"example": "provided"},
        "layout": {"shell": "project-value"},
        "pages": [{"id": "home"}],
    }
    source.write_text(json.dumps(approved))
    result = import_design_spec(tmp_path, "review.json")
    assert result == {"changed": True, "path": "app/design/design-spec.json"}
    assert not import_design_spec(tmp_path, "review.json")["changed"]
    bridge = build_design_bridge(tmp_path)
    assert bridge["spec_approved"] and bridge["spec"] == approved
    assert bridge["sources"]["tokens"] == result["path"]
    for key in ("layout", "pages", "tokens"):
        assert bridge[key] == approved[key]
    assert build_design_bridge(tmp_path, tokens_path=baseline)["tokens"] == {"example": "baseline"}
    source.write_text(json.dumps({"status": "approved", "layout": {"shell": "revision"}}))
    with pytest.raises(ValueError, match="overwrite"):
        import_design_spec(tmp_path, source)
    assert build_design_bridge(tmp_path)["spec"] == approved
    assert import_design_spec(tmp_path, source, overwrite=True)["changed"]
    assert build_design_bridge(tmp_path)["layout"] == {"shell": "revision"}
    assert baseline.read_text() == '{"example":"baseline"}'


@pytest.mark.parametrize(
    "data",
    [
        {"status": "draft", "tokens": {"x": 1}},
        {"status": "approved"},
        {"status": "approved", "pages": True},
        {"status": "approved", "layout": "raw"},
    ],
)
def test_invalid_approval_does_not_create_outputs(tmp_path, data):
    (tmp_path / "spec.json").write_text(json.dumps(data))
    with pytest.raises(ValueError):
        import_design_spec(tmp_path, "spec.json")
    assert not (tmp_path / "design").exists()


def test_region_round_trip_preserves_existing_reviews_and_source(tmp_path):
    target = tmp_path / "panel.vue"
    target.write_text("one\ntwo\nthree\n")
    directory = tmp_path / "design"
    directory.mkdir()
    records = directory / "accepted-regions.json"
    draft = {"id": "old", "status": "draft"}
    records.write_text(json.dumps({"records": [draft], "owner": "app"}))
    args = {"start_line": 2, "end_line": 3, "reason": "reviewed"}
    receipt = record_accepted_region(tmp_path, "panel.vue", **args)
    assert receipt["changed"] and receipt["region"] == {
        "path": "panel.vue",
        "status": "accepted",
        **args,
    }
    assert not record_accepted_region(tmp_path, "panel.vue", **args)["changed"]
    assert build_design_bridge(tmp_path)["accepted_regions"] == [receipt["region"]]
    assert json.loads(records.read_text()) == {
        "records": [draft, receipt["region"]],
        "owner": "app",
    }
    assert target.read_text() == "one\ntwo\nthree\n"
    for first, last in [(0, 1), (2, 1), (1, None), (None, 2), (True, 2), (1, 4)]:
        with pytest.raises(ValueError, match="inclusive"):
            record_accepted_region(tmp_path, target, start_line=first, end_line=last)
    records.write_text('{"regions":null}')
    with pytest.raises(ValueError, match="list"):
        record_accepted_region(tmp_path, target)
    assert records.read_text() == '{"regions":null}'


def test_paths_are_contained_and_design_writes_respect_boundaries(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    approved = '{"status":"approved", "pages":[{"id":"home"}]}'
    (tmp_path / "external.json").write_text(approved)
    (root / "approved.json").write_text(approved)
    for path in (
        "../external.json",
        tmp_path / "external.json",
        "credentials.json",
        "docs/p0-b-cmvue-design/input.json",
    ):
        with pytest.raises(ValueError, match="contained"):
            import_design_spec(root, path)
        with pytest.raises(ValueError, match="contained"):
            record_accepted_region(root, path)
    for folder in ("../external", "vendor/design", "generated", "docs/p0-b-cmvue-design"):
        (root / "cmstack.toml").write_text(
            f'[boundaries]\ndesign = ["{folder}"]\nframework = ["vendor"]\ngenerated = ["generated"]\n'
        )
        with pytest.raises(ValueError):
            import_design_spec(root, "approved.json")
    assert not list(tmp_path.rglob("design-spec.json"))


def test_design_directory_link_cannot_redirect_writes(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = workspace / "design"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    (workspace / "approved.json").write_text('{"status":"approved","tokens":{"a":1}}')
    with pytest.raises(ValueError, match="contained"):
        import_design_spec(workspace, "approved.json")
    with pytest.raises(ValueError, match="contained"):
        record_accepted_region(workspace, "approved.json")
    assert not list(outside.iterdir())
