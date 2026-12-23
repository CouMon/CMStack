"""Verify the CMStudio Vite plugin works from a self-contained package copy."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STUDIO = ROOT / "packages/cmvue/studio"


def test_studio_package_contains_proposal_styles_without_repository_lookup() -> None:
    expected = ("tokens.css", "base.css", "studio.css")
    for name in expected:
        packaged = STUDIO / "styles" / name
        source = ROOT / "design/proposals/styles" / name
        assert packaged.is_file(), name
        assert packaged.read_bytes() == source.read_bytes(), name

    source = (STUDIO / "vite.mjs").read_text(encoding="utf-8")
    assert "design/proposals/styles" not in source
    assert "path.join(studioDirectory, 'styles')" in source


def test_studio_routes_serve_from_installed_style_copy() -> None:
    script = r"""
import { createRequire } from 'node:module'
import { readFile, mkdtemp, cp, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
const source = process.env.CMSTUDIO_SOURCE
const target = await mkdtemp(path.join(tmpdir(), 'cmstudio-package-'))
await cp(source, path.join(target, 'studio'), { recursive: true })
await writeFile(path.join(target, 'package.json'), '{"type":"module"}')
const { cmStudio } = await import(pathToFileURL(path.join(target, 'studio', 'vite.mjs')))
const plugin = cmStudio({ workspace: target, allowedPaths: ['web/src'] })
let middleware
const server = {
  httpServer: { address: () => ({ address: '127.0.0.1' }) },
  config: { server: { host: '127.0.0.1' }, logger: { warn() {} } },
  middlewares: { use(value) { middleware = value } },
}
plugin.configureServer(server)
for (const name of ['tokens.css', 'base.css', 'studio.css']) {
  const response = {
    statusCode: 0,
    headers: {},
    setHeader(key, value) { this.headers[key] = value },
    end(value) { this.body = value },
  }
  await middleware(
    { url: `/__cmstudio/proposal/${name}`, method: 'GET' },
    response,
    () => { throw new Error('unexpected next()') },
  )
  if (response.statusCode !== 200 || !response.body.includes('--cm-')) {
    throw new Error(`proposal route failed: ${name}`)
  }
}
console.log(JSON.stringify({ status: 'PASS', routes: 3 }))
"""
    with tempfile.TemporaryDirectory():
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=ROOT,
            env={**__import__("os").environ, "CMSTUDIO_SOURCE": str(STUDIO)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    assert result.returncode == 0, result.stderr or result.stdout
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {"status": "PASS", "routes": 3}
