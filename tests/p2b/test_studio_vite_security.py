import json
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
VUE_MODULE_ROOT = REPO / "apps/reference/web"
VITE_PLUGIN = REPO / "packages/cmvue/studio/vite.mjs"


def make_workspace(root: Path) -> Path:
    source = root / "web/src/pages/Page.vue"
    source.parent.mkdir(parents=True)
    source.write_text(
        "<template>\n  <button>Save</button>\n</template>\n",
        encoding="utf-8",
    )
    return source


def run_vite_probe(root: Path, script: str) -> dict[str, object]:
    env = dict(os.environ)
    env["NODE_PATH"] = str(VUE_MODULE_ROOT / "node_modules")
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            str(root),
            str(VUE_MODULE_ROOT),
            VITE_PLUGIN.as_uri(),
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
    return json.loads(result.stdout.splitlines()[-1])


def test_public_vite_bind_disables_studio_endpoint_and_vue_source_annotations(tmp_path):
    make_workspace(tmp_path)
    script = r"""
      import path from 'node:path'
      const root = process.argv[1]
      const app = process.argv[2]
      const require = (await import('node:module')).createRequire(path.join(app, 'package.json'))
      const { createServer } = require('vite')
      const vue = require('@vitejs/plugin-vue').default
      const { cmStudio } = await import(process.argv[3])
      const start = async (host) => {
        const server = await createServer({
          root: path.join(root, 'web/src'),
          configFile: false,
          plugins: [
            cmStudio({ workspace: root, frontendSource: 'web/src', allowedPaths: ['web/src/pages'] }),
            vue(),
          ],
          resolve: { alias: { vue: require.resolve('vue') } },
          server: { ...(host === undefined ? {} : { host }), port: 0 },
        })
        await server.listen()
        return server
      }
      const local = await start(undefined)
      try {
        const address = local.httpServer.address()
        const base = `http://localhost:${address.port}`
        const response = await fetch(`${base}/pages/Page.vue`)
        const code = await response.text()
        if (response.status !== 200) throw new Error(`Loopback SFC returned ${response.status}`)
        if (!code.includes('data-cm-studio-source') || !code.includes('web/src/pages/Page.vue:2')) {
          throw new Error('Loopback dev SFC did not retain source location metadata')
        }
      } finally { await local.close() }

      const publicServer = await start('0.0.0.0')
      try {
        const address = publicServer.httpServer.address()
        const base = `http://127.0.0.1:${address.port}`
        const endpoint = await fetch(`${base}/__cmstudio/client.mjs`)
        if (endpoint.status !== 404) throw new Error(`Public bind exposed Studio endpoint: ${endpoint.status}`)
        const response = await fetch(`${base}/pages/Page.vue`)
        const code = await response.text()
        if (response.status !== 200) throw new Error(`Public-bind SFC returned ${response.status}`)
        if (code.includes('data-cm-studio-source') || code.includes('web/src/pages/Page.vue:2')) {
          throw new Error('Public-bind SFC leaked Studio source path or line metadata')
        }
      } finally { await publicServer.close() }
      process.stdout.write(JSON.stringify({ status: 'PASS', loopbackAnnotations: true, publicBindHidden: true }))
    """
    assert run_vite_probe(tmp_path, script) == {
        "status": "PASS",
        "loopbackAnnotations": True,
        "publicBindHidden": True,
    }


def test_studio_api_returns_http_413_for_payloads_over_one_mib(tmp_path):
    make_workspace(tmp_path)
    script = r"""
      import path from 'node:path'
      const root = process.argv[1]
      const app = process.argv[2]
      const require = (await import('node:module')).createRequire(path.join(app, 'package.json'))
      const { createServer } = require('vite')
      const { cmStudio } = await import(process.argv[3])
      const server = await createServer({
        root: path.join(root, 'web/src'),
        configFile: false,
        plugins: [cmStudio({ workspace: root, frontendSource: 'web/src', allowedPaths: ['web/src/pages'] })],
        server: { host: '127.0.0.1', port: 0 },
      })
      await server.listen()
      try {
        const address = server.httpServer.address()
        const base = `http://127.0.0.1:${address.port}`
        const client = await (await fetch(`${base}/__cmstudio/client.mjs`)).text()
        const token = client.match(/export const token = "([^"]+)";/)?.[1]
        if (!token) throw new Error('Loopback Studio token was not provided')
        const headers = {
          'content-type': 'application/json',
          origin: base,
          'x-cmstudio-token': token,
        }
        const invalidJson = await fetch(`${base}/__cmstudio/api`, {
          method: 'POST',
          headers,
          body: '{',
        })
        if (invalidJson.status !== 400) throw new Error(`Invalid JSON returned ${invalidJson.status}, expected 400`)
        const invalidPath = await fetch(`${base}/__cmstudio/api`, {
          method: 'POST',
          headers,
          body: JSON.stringify({ action: 'locate', path: '../outside.vue' }),
        })
        if (invalidPath.status !== 400) throw new Error(`Invalid path returned ${invalidPath.status}, expected 400`)
        const response = await fetch(`${base}/__cmstudio/api`, {
          method: 'POST',
          headers,
          body: JSON.stringify({ padding: 'x'.repeat(1_048_577) }),
        })
        if (response.status !== 413) throw new Error(`Oversized request returned ${response.status}, expected 413`)
      } finally { await server.close() }
      process.stdout.write(JSON.stringify({ status: 'PASS', oversizedRequestStatus: 413 }))
    """
    assert run_vite_probe(tmp_path, script) == {
        "status": "PASS",
        "oversizedRequestStatus": 413,
    }
