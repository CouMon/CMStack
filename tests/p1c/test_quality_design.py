import json
from types import SimpleNamespace

import pytest
from cmstack.design_bridge import build_design_bridge, design_bridge_json
from cmstack.quality_engine import CHECKS, report_json, run_quality_checks, select_checks


def test_quality_selects_path_scoped_checks_and_lists_skips(tmp_path):
    selected = select_checks(["apps\\reference\\web\\src\\pages\\items.ts"])
    assert {check.id for check in selected} == {"typecheck", "frontend-build", "playwright"}

    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="1 passed (1.2s)", stderr="")

    report = run_quality_checks(["apps/reference/web/src/pages/items.ts"], tmp_path, runner=runner)
    assert report["status"] == "PASS"
    assert [check["id"] for check in report["checks"]] == ["typecheck", "frontend-build", "playwright"]
    assert {skip["id"] for skip in report["skipped"]} == {check.id for check in CHECKS} - {
        "typecheck", "frontend-build", "playwright"
    }
    assert all(options["shell"] is False for _, options in calls)
    assert json.loads(report_json(report))["status"] == "PASS"


def test_quality_normalizes_absolute_and_parent_relative_changed_paths(tmp_path):
    root = tmp_path / "repository"
    target = root / "packages/cmstack/src/cmstack/config.py"
    target.parent.mkdir(parents=True)
    target.touch()
    absolute_selection = select_checks([target], root)
    parent_selection = select_checks(["../repository/packages/cmstack/src/cmstack/config.py"], root)
    assert [check.id for check in absolute_selection] == ["pytest", "ruff", "contracts"]
    assert [check.id for check in parent_selection] == ["pytest", "ruff", "contracts"]

    report = run_quality_checks([target], root, runner=lambda *_args, **_kwargs: SimpleNamespace(
        returncode=0, stdout="1 passed in 0.1s", stderr=""
    ))
    assert report["changed_paths"] == ["packages/cmstack/src/cmstack/config.py"]
    assert report["status"] == "PASS"


def test_quality_has_no_fake_pass_for_missing_commands_and_empty_changes(tmp_path):
    def unavailable(*_args, **_kwargs):
        raise FileNotFoundError("command unavailable")

    report = run_quality_checks(["packages/cmstack/src/cmstack/config.py"], tmp_path, runner=unavailable)
    assert report["status"] == "UNVERIFIED"
    assert all(check["status"] == "UNVERIFIED" for check in report["checks"])

    empty = run_quality_checks([], tmp_path)
    assert empty["status"] == "UNVERIFIED"
    assert empty["checks"] == []
    assert len(empty["skipped"]) == len(CHECKS)


def test_quality_marks_nonzero_command_as_fail(tmp_path):
    result = run_quality_checks(
        ["packages/cmstack/src/cmstack/config.py"],
        tmp_path,
        runner=lambda *_args, **_kwargs: SimpleNamespace(returncode=2, stdout="", stderr="bad"),
    )
    assert result["status"] == "FAIL"
    assert all(check["status"] == "FAIL" for check in result["checks"])


def test_design_bridge_reads_exports_and_filters_only_accepted_regions(tmp_path):
    package = tmp_path / "packages/cmvue"
    source = package / "src/CmButton.vue"
    source.parent.mkdir(parents=True)
    source.write_text(
        '<script setup lang="ts">defineProps<{ variant?: string; disabled: boolean }>()</script>'
        '<template><button data-cm-component="CmButton" /></template>',
        encoding="utf-8",
    )
    (package / "package.json").write_text(
        json.dumps({"name": "@cmvue/ui", "exports": {"./button": "./src/CmButton.vue"}}),
        encoding="utf-8",
    )
    design = tmp_path / "apps/reference/design"
    design.mkdir(parents=True)
    (design / "tokens.json").write_text('{"color":{"primary":"#123456"}}', encoding="utf-8")
    (design / "spec.json").write_text('{"density":"compact"}', encoding="utf-8")
    (design / "regions.json").write_text(
        json.dumps(
            {
                "regions": [
                    {"id": "b", "status": "accepted", "name": "Header"},
                    {"id": "a", "status": "draft", "name": "Sidebar"},
                    {"id": "c", "state": "accepted", "name": "Content"},
                ]
            }
        ),
        encoding="utf-8",
    )

    bridge = build_design_bridge(
        tmp_path,
        tokens_path="apps/reference/design/tokens.json",
        spec_path="apps/reference/design/spec.json",
        regions_path="apps/reference/design/regions.json",
    )
    component = bridge["components"][0]
    assert component["import_path"] == "@cmvue/ui/button"
    assert component["source"] == "packages/cmvue/src/CmButton.vue"
    assert component["component_attributes"] == ["CmButton"]
    assert component["props"] == ["disabled", "variant"]
    assert [region["id"] for region in bridge["accepted_regions"]] == ["b", "c"]
    assert bridge["input_status"] == {"tokens": "PASS", "spec": "PASS", "accepted_regions": "PASS"}
    assert design_bridge_json(bridge) == design_bridge_json(build_design_bridge(
        tmp_path,
        tokens_path="apps/reference/design/tokens.json",
        spec_path="apps/reference/design/spec.json",
        regions_path="apps/reference/design/regions.json",
    ))


def test_design_bridge_missing_inputs_are_unverified_and_proposal_is_not_default(tmp_path):
    bridge = build_design_bridge(tmp_path)
    assert bridge["components"] == []
    assert bridge["tokens"] is None
    assert bridge["spec"] is None
    assert bridge["accepted_regions"] == []
    assert set(bridge["input_status"].values()) == {"UNVERIFIED"}
    assert bridge["sources"] == {"tokens": None, "spec": None, "accepted_regions": None}


def test_design_bridge_rejects_symlinked_manifest_and_source_escapes(tmp_path):
    root = tmp_path / "repository"
    outside = tmp_path / "outside"
    (root / "packages/cmvue/src").mkdir(parents=True)
    outside.mkdir()
    external_manifest = outside / "package.json"
    external_manifest.write_text(
        json.dumps({"name": "@outside", "exports": {"./bad": "./src/Bad.vue"}}),
        encoding="utf-8",
    )
    external_source = outside / "Bad.vue"
    external_source.write_text('<template><div data-cm-component="Bad" /></template>', encoding="utf-8")

    manifest_link = root / "packages/cmvue/package.json"
    source_link = root / "packages/cmvue/src/Bad.vue"
    try:
        manifest_link.symlink_to(external_manifest)
        source_link.symlink_to(external_source)
    except OSError as exc:
        pytest.skip(f"symlink creation unavailable: {exc}")

    assert build_design_bridge(root)["components"] == []

    manifest_link.unlink()
    (root / "packages/cmvue/package.json").write_text(
        json.dumps({"name": "@cmvue/ui", "exports": {"./bad": "./src/Bad.vue"}}),
        encoding="utf-8",
    )
    assert build_design_bridge(root)["components"] == []
