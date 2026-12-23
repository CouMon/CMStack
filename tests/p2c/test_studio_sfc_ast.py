import json
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SFC_TOOL = REPO / "packages/cmvue/studio/sfc.mjs"
FRONTEND = REPO / "apps/reference/web"


SOURCE = """<script setup>
import { CmButton } from '@cmvue/ui'
</script>
<template>
  <main>
    <section><button class="one" style="color: red">One</button><button>Two</button></section>
    <aside><p>Other parent</p></aside>
  </main>
</template>
"""


def run_sfc(source, action, **values):
    payload = {
        "action": action,
        "path": "web/src/pages/Page.vue",
        "text": source,
        "vue_module_root": str(FRONTEND),
        **values,
    }
    result = subprocess.run(
        ["node", str(SFC_TOOL), str(FRONTEND)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "NODE_PATH": str(FRONTEND / "node_modules")},
        timeout=10,
        check=False,
    )
    return result


def locate(source=SOURCE):
    result = run_sfc(source, "locate")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["elements"]


def edit(source, node, operation):
    result = run_sfc(
        source,
        "edit",
        node_id=node["id"],
        operation=operation,
        approved_tokens={"brand-primary": "#123456"},
    )
    return result


def test_locate_exposes_ast_parent_child_links():
    nodes = locate()
    main = next(node for node in nodes if node["tag"] == "main")
    section = next(node for node in nodes if node["tag"] == "section")
    button = next(node for node in nodes if node["tag"] == "button")
    assert main["parent_id"] is None
    assert section["parent_id"] == main["id"]
    assert section["child_ids"] == [button["id"], next(
        node["id"] for node in nodes if node["tag"] == "button" and node["id"] != button["id"]
    )]
    assert button["parent_id"] == section["id"]
    assert button["component"] is False
    assert button["end_line"] == button["line"]


def test_annotated_node_markers_match_locate_ids_and_keep_source_location():
    nodes = locate()
    result = run_sfc(SOURCE, "annotate")
    assert result.returncode == 0, result.stderr
    annotated = json.loads(result.stdout)["text"]
    for node in nodes:
        marker = f'data-cm-studio-node-id="{node["id"]}"'
        source_location = f'data-cm-studio-source="web/src/pages/Page.vue:{node["line"]}"'
        assert marker in annotated
        assert source_location in annotated
    assert run_sfc(annotated, "locate").returncode == 0


def test_static_style_updates_are_reparsed_and_reject_dynamic_or_unsafe_values():
    button = next(node for node in locate() if node["tag"] == "button")
    result = edit(SOURCE, button, {"kind": "set_static_style", "property": "padding", "value": "8px 12px"})
    assert result.returncode == 0, result.stderr
    changed = json.loads(result.stdout)["text"]
    assert 'style="color: red; padding: 8px 12px;"' in changed
    assert run_sfc(changed, "locate").returncode == 0

    dynamic_source = SOURCE.replace('style="color: red"', ':style="dynamicStyle"')
    dynamic_button = next(node for node in locate(dynamic_source) if node["tag"] == "button")
    rejected_dynamic = edit(dynamic_source, dynamic_button, {
        "kind": "set_static_style", "property": "color", "value": "blue",
    })
    assert rejected_dynamic.returncode == 2

    rejected_value = edit(SOURCE, button, {
        "kind": "set_static_style", "property": "background-color", "value": 'url("x")',
    })
    assert rejected_value.returncode == 2


def test_component_insert_delete_and_sibling_reorder_use_parsed_nodes():
    nodes = locate()
    section = next(node for node in nodes if node["tag"] == "section")
    buttons = [node for node in nodes if node["tag"] == "button"]
    inserted = edit(SOURCE, section, {
        "kind": "insert_component",
        "component": "CmButton",
        "parent_id": section["id"],
        "index": 1,
        "props": {"variant": "primary"},
        "text": "Added",
    })
    assert inserted.returncode == 0, inserted.stderr
    inserted_source = json.loads(inserted.stdout)["text"]
    assert '<CmButton variant="primary">Added</CmButton>' in inserted_source
    inserted_nodes = locate(inserted_source)
    added = next(node for node in inserted_nodes if node["tag"] == "CmButton")
    assert added["component"] is True and added["parent_id"] == section["id"]
    assert run_sfc(inserted_source, "locate").returncode == 0

    reordered = edit(SOURCE, buttons[0], {
        "kind": "move_node",
        "parent_id": section["id"],
        "index": 1,
    })
    assert reordered.returncode == 0, reordered.stderr
    reordered_source = json.loads(reordered.stdout)["text"]
    assert reordered_source.index(">Two</button>") < reordered_source.index(">One</button>")
    assert run_sfc(reordered_source, "locate").returncode == 0

    deleted = edit(SOURCE, buttons[0], {"kind": "delete_node"})
    assert deleted.returncode == 0, deleted.stderr
    deleted_source = json.loads(deleted.stdout)["text"]
    assert ">One</button>" not in deleted_source
    assert run_sfc(deleted_source, "locate").returncode == 0


def test_component_insert_requires_cmvue_import_and_move_stays_within_parent():
    section = next(node for node in locate() if node["tag"] == "section")
    unregistered = edit(SOURCE, section, {
        "kind": "insert_component",
        "component": "Unregistered",
        "parent_id": section["id"],
        "index": 0,
    })
    assert unregistered.returncode == 2

    nodes = locate()
    button = next(node for node in nodes if node["tag"] == "button")
    aside = next(node for node in nodes if node["tag"] == "aside")
    cross_parent = edit(SOURCE, button, {
        "kind": "move_node",
        "parent_id": aside["id"],
        "index": 0,
    })
    assert cross_parent.returncode == 2

    root_delete = edit(SOURCE, next(node for node in nodes if node["tag"] == "main"), {
        "kind": "delete_node",
    })
    assert root_delete.returncode == 2


def test_registered_component_insert_adds_import_and_only_accepts_registered_props():
    source = """<template>
  <main><section>Existing</section></main>
</template>
"""
    section = next(node for node in locate(source) if node["tag"] == "section")
    descriptor = {
        "name": "CmButton",
        "import_path": "@cmvue/ui/button",
        "props": ["variant", "disabled"],
    }
    inserted = edit(source, section, {
        "kind": "insert_component",
        "component": "CmButton",
        "component_descriptor": descriptor,
        "parent_id": section["id"],
        "index": 0,
        "props": {"variant": "primary", "disabled": True},
        "text": "Create",
    })
    assert inserted.returncode == 0, inserted.stderr
    updated = json.loads(inserted.stdout)["text"]
    assert "import CmButton from '@cmvue/ui/button'" in updated
    assert '<CmButton variant="primary" :disabled="true">Create</CmButton>' in updated
    assert run_sfc(updated, "locate").returncode == 0

    invalid_prop = edit(source, section, {
        "kind": "insert_component",
        "component": "CmButton",
        "component_descriptor": descriptor,
        "parent_id": section["id"],
        "index": 0,
        "props": {"onclick": "alert(1)"},
    })
    assert invalid_prop.returncode == 2


def test_root_level_insertion_preserves_valid_vue_template():
    source = """<script setup>
import { CmButton } from '@cmvue/ui'
</script>
<template><div>Root</div></template>
"""
    root = next(node for node in locate(source) if node["tag"] == "div")
    inserted = edit(source, root, {
        "kind": "insert_component",
        "component": "CmButton",
        "parent_id": None,
        "index": 1,
        "text": "Sibling",
    })
    assert inserted.returncode == 0, inserted.stderr
    updated = json.loads(inserted.stdout)["text"]
    assert "<div>Root</div><CmButton>Sibling</CmButton>" in updated
    assert run_sfc(updated, "locate").returncode == 0
