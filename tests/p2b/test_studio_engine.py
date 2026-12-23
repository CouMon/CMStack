import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import cmstack.studio_engine as studio_engine_module
import pytest
from cmstack.change_guard import LockedChangeError
from cmstack.studio_engine import StudioEngine, StudioEngineError

REPO = Path(__file__).resolve().parents[2]
SFC_TOOL = REPO / "packages/cmvue/studio/sfc.mjs"
VUE_MODULE_ROOT = REPO / "apps/reference/web"


def make_workspace(tmp_path: Path) -> Path:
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
    source.write_text("<template>\n  <button class=\"old\">Save</button>\n</template>\n", encoding="utf-8")
    return source


def engine(root: Path) -> StudioEngine:
    return StudioEngine(
        root,
        ["web/src/pages"],
        sfc_tool=SFC_TOOL,
        vue_module_root=VUE_MODULE_ROOT,
    )


def test_locate_reviewed_edit_version_and_rollback_use_real_vue_compiler(tmp_path):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    located = studio.dispatch("locate", {"path": "web/src/pages/Page.vue"})
    button = next(item for item in located["elements"] if item["tag"] == "button")
    assert button["line"] == 2 and button["text"] == "Save"

    preview = studio.dispatch(
        "preview",
        {
            "path": located["path"],
            "node_id": button["id"],
            "operation": {"kind": "set_text", "value": "Save changes"},
        },
    )
    assert "-  <button class=\"old\">Save</button>" in preview["diff"]
    assert "+  <button class=\"old\">Save changes</button>" in preview["diff"]
    assert preview["written"] is False
    assert "Save changes" not in source.read_text(encoding="utf-8")

    applied = studio.dispatch(
        "apply",
        {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
    )
    assert applied["written"] is True
    assert hashlib.sha256(source.read_bytes()).hexdigest() == applied["sha256"]
    assert "Save changes" in source.read_text(encoding="utf-8")
    versions = studio.dispatch("versions")
    assert len(versions["versions"]) == 1

    rollback = studio.dispatch("rollback", {"version_id": applied["version_id"]})
    assert "Save changes" in rollback["diff"] and ">Save</button>" in rollback["diff"]
    assert studio.dispatch(
        "apply",
        {"review_id": rollback["review_id"], "reviewed_sha256": rollback["new_sha256"]},
    )["written"]
    assert "Save changes" not in source.read_text(encoding="utf-8")


def test_apply_preserves_source_permission_mode(tmp_path, monkeypatch):
    source = make_workspace(tmp_path)
    source.chmod(0o640)
    source_mode = stat.S_IMODE(source.stat().st_mode)
    real_chmod = studio_engine_module.os.chmod
    chmod_calls = []

    def record_chmod(path, mode, *args, **kwargs):
        chmod_calls.append((Path(path), stat.S_IMODE(mode)))
        return real_chmod(path, mode, *args, **kwargs)

    monkeypatch.setattr(studio_engine_module.os, "chmod", record_chmod)
    studio = engine(tmp_path)
    path = "web/src/pages/Page.vue"
    button = next(item for item in studio.dispatch("locate", {"path": path})["elements"] if item["tag"] == "button")
    preview = studio.dispatch(
        "preview",
        {"path": path, "node_id": button["id"], "operation": {"kind": "set_text", "value": "Updated"}},
    )

    studio.dispatch("apply", {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]})

    assert len(chmod_calls) == 1
    temporary_path, applied_mode = chmod_calls[0]
    assert temporary_path.name.startswith(".Page.vue.")
    assert temporary_path.name.endswith(".cmstudio.tmp")
    assert applied_mode == source_mode
    assert stat.S_IMODE(source.stat().st_mode) == source_mode


def test_token_style_requires_approved_spec_and_review_fingerprint_stays_current(tmp_path):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    button = next(
        item
        for item in studio.dispatch("locate", {"path": "web/src/pages/Page.vue"})["elements"]
        if item["tag"] == "button"
    )
    preview = studio.dispatch(
        "preview",
        {
            "path": "web/src/pages/Page.vue",
            "node_id": button["id"],
            "operation": {
                "kind": "set_token_style",
                "property": "color",
                "token": "brand-primary",
            },
        },
    )
    spec = tmp_path / "design/design-spec.json"
    spec.write_text(
        json.dumps({"status": "approved", "tokens": {"brand-primary": "#654321"}}),
        encoding="utf-8",
    )
    with pytest.raises(StudioEngineError, match="changed since review"):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )
    assert source.read_text(encoding="utf-8").find("style=") == -1


def test_unapproved_spec_accepted_region_and_stale_source_are_rejected(tmp_path):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    path = "web/src/pages/Page.vue"
    button = next(item for item in studio.dispatch("locate", {"path": path})["elements"] if item["tag"] == "button")
    preview = studio.dispatch(
        "preview",
        {"path": path, "node_id": button["id"], "operation": {"kind": "set_text", "value": "Changed"}},
    )
    accepted = tmp_path / "design/accepted-regions.json"
    accepted.write_text(
        json.dumps({"regions": [{"path": path, "status": "accepted"}]}),
        encoding="utf-8",
    )
    with pytest.raises(StudioEngineError, match="changed since review"):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )

    accepted.write_text(
        json.dumps({"regions": [{"path": path, "status": "accepted"}]}),
        encoding="utf-8",
    )
    with pytest.raises(LockedChangeError, match="locked"):
        studio.dispatch(
            "preview",
            {"path": path, "node_id": button["id"], "operation": {"kind": "set_text", "value": "Blocked"}},
        )

    accepted.unlink()
    preview = studio.dispatch(
        "preview",
        {"path": path, "node_id": button["id"], "operation": {"kind": "set_text", "value": "Changed"}},
    )
    source.write_text(source.read_text(encoding="utf-8") + "<!-- external -->\n", encoding="utf-8")
    with pytest.raises(StudioEngineError, match="changed since review"):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )

    (tmp_path / "design/design-spec.json").write_text(
        json.dumps({"status": "draft", "tokens": {"brand-primary": "#123456"}}),
        encoding="utf-8",
    )
    with pytest.raises(StudioEngineError, match="approved design"):
        studio.dispatch(
            "preview",
            {"path": path, "node_id": button["id"], "operation": {"kind": "set_text", "value": "No"}},
        )


def test_source_paths_cannot_escape_frontend_or_explicit_allowlist(tmp_path):
    source = make_workspace(tmp_path)
    (tmp_path / "web/src/pages/other.vue").write_text(source.read_text(encoding="utf-8"))
    restricted = StudioEngine(
        tmp_path,
        ["web/src/pages/Page.vue"],
        sfc_tool=SFC_TOOL,
        vue_module_root=VUE_MODULE_ROOT,
    )
    with pytest.raises(StudioEngineError, match="outside allowed_paths"):
        restricted.dispatch("locate", {"path": "web/src/pages/other.vue"})
    with pytest.raises(StudioEngineError, match="workspace-relative"):
        restricted.dispatch("locate", {"path": "../outside.vue"})


def test_vite_plugin_is_serve_only_and_real_production_bundle_has_no_studio_source_marker(tmp_path):
    make_workspace(tmp_path)
    entry = tmp_path / "web/src/main.js"
    entry.write_text("import Page from './pages/Page.vue'; export default Page\n", encoding="utf-8")
    script = r"""
      import { createRequire } from 'node:module'
      import path from 'node:path'
      const root = process.argv[1]
      const app = process.argv[2]
      const require = createRequire(path.join(app, 'package.json'))
      const { build } = require('vite')
      const vue = require('@vitejs/plugin-vue').default
      const { cmStudio } = await import(process.argv[3])
      const result = await build({
        root,
        configFile: false,
        plugins: [cmStudio({ workspace: root, frontendSource: 'web/src', allowedPaths: ['web/src/pages'] }), vue()],
        resolve: { alias: { vue: require.resolve('vue') } },
        build: { write: false, minify: false, rollupOptions: { input: path.join(root, 'web/src/main.js') } },
      })
      const outputs = Array.isArray(result) ? result.flatMap((item) => item.output) : result.output
      const code = outputs.filter((item) => item.type === 'chunk').map((item) => item.code).join('\\n')
      if (code.includes('data-cm-studio-source') || code.includes('__cmstudio') || code.includes('web/src/pages/Page.vue')) {
        throw new Error('Production output contains Studio source metadata')
      }
      process.stdout.write(JSON.stringify({ status: 'PASS', outputs: outputs.length }))
    """
    env = dict(os.environ)
    env["NODE_PATH"] = str(VUE_MODULE_ROOT / "node_modules")
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            str(tmp_path),
            str(VUE_MODULE_ROOT),
            (REPO / "packages/cmvue/studio/vite.mjs").as_uri(),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1])["status"] == "PASS"


def test_vite_plugin_allows_default_loopback_host_and_rejects_public_bind(tmp_path):
    make_workspace(tmp_path)
    script = r"""
      import path from 'node:path'
      const root = process.argv[1]
      const app = process.argv[2]
      const require = (await import('node:module')).createRequire(path.join(app, 'package.json'))
      const { createServer } = require('vite')
      const { cmStudio } = await import(process.argv[3])
      const start = async (host) => {
        const server = await createServer({
          root: path.join(root, 'web/src'), configFile: false,
          plugins: [cmStudio({ workspace: root, frontendSource: 'web/src', allowedPaths: ['web/src/pages'] })],
          server: { ...(host === undefined ? {} : { host }), port: 0 },
        })
        await server.listen()
        return server
      }
      const local = await start(undefined)
      try {
        const address = local.httpServer.address()
        const base = `http://localhost:${address.port}`
        const response = await fetch(`${base}/__cmstudio/client.mjs`)
        if (response.status !== 200) throw new Error(`Default Vite host disabled Studio: ${response.status}`)
      } finally { await local.close() }
      const publicServer = await start('0.0.0.0')
      try {
        const address = publicServer.httpServer.address()
        const base = `http://127.0.0.1:${address.port}`
        const response = await fetch(`${base}/__cmstudio/client.mjs`)
        if (response.status !== 404) throw new Error(`Public bind exposed Studio: ${response.status}`)
      } finally { await publicServer.close() }
      process.stdout.write(JSON.stringify({ status: 'PASS', defaultHost: true, publicBindDisabled: true }))
    """
    env = dict(os.environ)
    env["NODE_PATH"] = str(VUE_MODULE_ROOT / "node_modules")
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script, str(tmp_path), str(VUE_MODULE_ROOT), (REPO / "packages/cmvue/studio/vite.mjs").as_uri()],
        cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "status": "PASS", "defaultHost": True, "publicBindDisabled": True,
    }


def test_set_attribute_rejects_quote_injection(tmp_path):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    button = next(
        item for item in studio.dispatch("locate", {"path": "web/src/pages/Page.vue"})["elements"]
        if item["tag"] == "button"
    )
    with pytest.raises(StudioEngineError):
        studio.dispatch(
            "preview",
            {
                "path": "web/src/pages/Page.vue",
                "node_id": button["id"],
                "operation": {"kind": "set_attribute", "name": "title", "value": 'safe" onclick="alert(1)'},
            },
        )
    assert 'onclick="alert(1)' not in source.read_text(encoding="utf-8")


def test_vite_dev_api_uses_origin_token_guarded_engine_and_emits_hmr_change(tmp_path):
    make_workspace(tmp_path)
    script = r"""
      import { createRequire } from 'node:module'
      import path from 'node:path'
      const root = process.argv[1]
      const app = process.argv[2]
      const python = process.argv[3]
      const require = createRequire(path.join(app, 'package.json'))
      const { createServer } = require('vite')
      const vue = require('@vitejs/plugin-vue').default
      const { cmStudio } = await import(process.argv[4])
      const server = await createServer({
        root: path.join(root, 'web/src'),
        configFile: false,
        plugins: [cmStudio({
          workspace: root,
          frontendSource: 'web/src',
          allowedPaths: ['web/src/pages'],
          python,
        }), vue()],
        resolve: { alias: { vue: require.resolve('vue') } },
        server: { host: '127.0.0.1', port: 0 },
      })
      try {
        await server.listen()
        const address = server.httpServer.address()
        const base = `http://127.0.0.1:${address.port}`
        const sourceResponse = await fetch(`${base}/pages/Page.vue`)
        const transformed = await sourceResponse.text()
        if (!transformed.includes('"data-cm-studio-source": "web/src/pages/Page.vue:2"')) {
          throw new Error(`Development transform did not add the source locator: ${transformed.slice(0, 500)}`)
        }
        const clientModule = await (await fetch(`${base}/__cmstudio/client.mjs`)).text()
        const token = clientModule.match(/token = "([a-f0-9]+)"/)?.[1]
        if (!token) throw new Error('Development client token was not served')
        const api = async (action, args, origin = base, suppliedToken = token) => {
          const response = await fetch(`${base}/__cmstudio/api`, {
            method: 'POST',
            headers: { origin, 'x-cmstudio-token': suppliedToken, 'content-type': 'application/json' },
            body: JSON.stringify({ action, args }),
          })
          return { status: response.status, body: await response.json() }
        }
        if ((await api('locate', { path: 'web/src/pages/Page.vue' }, 'http://attacker.invalid')).status !== 403) {
          throw new Error('Cross-origin request was not rejected')
        }
        if ((await api('locate', { path: 'web/src/pages/Page.vue' }, base, 'wrong')).status !== 403) {
          throw new Error('Invalid request token was not rejected')
        }
        const located = await api('locate', { path: 'web/src/pages/Page.vue' })
        const button = located.body.result.elements.find((item) => item.tag === 'button')
        const preview = await api('preview', {
          path: 'web/src/pages/Page.vue',
          node_id: button.id,
          operation: { kind: 'set_text', value: 'Updated' },
        })
        let changed = false
        server.watcher.once('change', (file) => {
          if (file.endsWith('Page.vue')) changed = true
        })
        const applied = await api('apply', {
          review_id: preview.body.result.review_id,
          reviewed_sha256: preview.body.result.new_sha256,
        })
        if (applied.status !== 200 || !applied.body.result.written || !changed) {
          throw new Error('Reviewed write did not reach Vite file watcher')
        }
        process.stdout.write(JSON.stringify({ status: 'PASS', marker: true, hmr: changed }))
      } finally {
        await server.close()
      }
    """
    env = dict(os.environ)
    env["NODE_PATH"] = str(VUE_MODULE_ROOT / "node_modules")
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            str(tmp_path),
            str(VUE_MODULE_ROOT),
            sys.executable,
            (REPO / "packages/cmvue/studio/vite.mjs").as_uri(),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == {
        "status": "PASS",
        "marker": True,
        "hmr": True,
    }


def test_accepted_line_range_blocks_edits_and_insertions_at_both_boundaries(tmp_path):
    source = make_workspace(tmp_path)
    path = "web/src/pages/Page.vue"
    accepted = tmp_path / "design/accepted-regions.json"
    accepted.write_text(
        json.dumps({"regions": [{"path": path, "status": "accepted", "start_line": 2, "end_line": 2}]}),
        encoding="utf-8",
    )
    studio = engine(tmp_path)
    button = next(item for item in studio.dispatch("locate", {"path": path})["elements"] if item["tag"] == "button")

    with pytest.raises(LockedChangeError, match="locked lines 2-2"):
        studio.dispatch(
            "preview",
            {"path": path, "node_id": button["id"], "operation": {"kind": "set_text", "value": "Locked"}},
        )

    # Inserting at either edge or shifting a persisted line range is also denied.
    original = source.read_text(encoding="utf-8")
    for proposed in (
        original.replace("<template>\n", "<template>\n  <!-- before -->\n"),
        original.replace("</button>\n", "</button>\n  <!-- boundary -->\n"),
        original.replace("  <button class=\"old\">Save</button>\n", ""),
    ):
        snapshot = studio._guard_for(path).capture([path])
        with pytest.raises(LockedChangeError, match="locked lines 2-2"):
            studio._guard_for(path).preview_patch(path, proposed, snapshot)

    # An edit strictly below the accepted line remains available to Studio.
    source.write_text("<template>\n  <button class=\"old\">Save</button>\n  <p>Below</p>\n</template>\n", encoding="utf-8")
    studio = engine(tmp_path)
    paragraph = next(item for item in studio.dispatch("locate", {"path": path})["elements"] if item["tag"] == "p")
    allowed = studio.dispatch(
        "preview",
        {"path": path, "node_id": paragraph["id"], "operation": {"kind": "set_text", "value": "Still below"}},
    )
    assert "+  <p>Still below</p>" in allowed["diff"]
