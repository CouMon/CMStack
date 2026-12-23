import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = ROOT / "examples" / "invoice-desk" / "web"


def test_vite_841_moves_build_manifest_out_of_temporary_dist():
    script = r"""
import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { loadConfigFromFile, version } from 'vite'
import { pathToFileURL } from 'node:url'

assert.equal(version, '8.4.1')
const repositoryRoot = process.env.CMSTACK_REPOSITORY_ROOT
const configPaths = [
  join(repositoryRoot, 'examples/system-admin/web/vite.config.ts'),
  join(repositoryRoot, 'examples/invoice-desk/web/vite.config.ts'),
]
const temporaryRoot = mkdtempSync(join(process.env.CMSTACK_TEST_OUTPUT_ROOT, 'cmstack-vite-manifest-test-'))

function writeFixture(webRoot) {
  mkdirSync(join(webRoot, 'src'), { recursive: true })
  writeFileSync(join(webRoot, 'index.html'), '<!doctype html><html><body><script type="module" src="/src/main.js"></script></body></html>')
  writeFileSync(join(webRoot, 'src/main.js'), 'document.querySelector("body").dataset.ready = "true"')
}

function assertNoManifest(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    assert.notEqual(entry.name, 'manifest.json', `manifest unexpectedly published at ${join(directory, entry.name)}`)
    if (entry.isDirectory() && !entry.isSymbolicLink()) assertNoManifest(join(directory, entry.name))
  }
}

for (let index = 0; index < configPaths.length; index += 1) {
  const configPath = configPaths[index]
  const fixtureAppRoot = join(temporaryRoot, `app-${index}`)
  const webRoot = join(fixtureAppRoot, 'web')
  const dist = join(webRoot, 'dist')
  writeFixture(webRoot)

  const loaded = await loadConfigFromFile({ command: 'build', mode: 'production' }, configPath)
  assert.ok(loaded, `failed to load ${configPath}`)
  assert.equal(loaded.config.build.manifest, true)
  const relocationPlugin = loaded.config.plugins.find((plugin) => plugin.name === 'cmstack-vite-manifest-relocation')
  assert.ok(relocationPlugin)
  assert.equal(relocationPlugin.apply, 'build', 'manifest relocation must be disabled during development')

  await import('vite').then(({ build }) => build({
    ...loaded.config,
    configFile: false,
    root: webRoot,
    build: { ...loaded.config.build, outDir: dist, emptyOutDir: true },
  }))

  const relocated = join(fixtureAppRoot, '.cmstack/build/vite-manifest.json')
  const manifest = JSON.parse(readFileSync(relocated, 'utf8'))
  assert.ok(Object.keys(manifest).length > 0)
  assertNoManifest(dist)
  assert.equal(await import('node:fs/promises').then(({ access }) => access(join(dist, '.vite')).then(() => true, () => false)), false)
}

const helperUrl = pathToFileURL(join(repositoryRoot, 'tools/cmstack_vite_manifest.mjs'))
const { cmstackViteManifestRelocation } = await import(helperUrl.href)
const plugin = cmstackViteManifestRelocation()
const missingWebRoot = join(temporaryRoot, 'missing/web')
mkdirSync(join(missingWebRoot, 'dist'), { recursive: true })
plugin.configResolved({ root: missingWebRoot, build: { outDir: resolve(missingWebRoot, 'dist') } })
assert.throws(() => plugin.writeBundle(), /did not emit/)

const unsafeAppRoot = join(temporaryRoot, 'unsafe-app')
const unsafeWebRoot = join(unsafeAppRoot, 'web')
const unsafeDist = join(unsafeWebRoot, 'dist')
const unsafeSource = join(unsafeDist, '.vite/manifest.json')
mkdirSync(join(unsafeDist, '.vite'), { recursive: true })
writeFileSync(unsafeSource, '{}')
mkdirSync(join(unsafeAppRoot, '.cmstack/build/vite-manifest.json'), { recursive: true })
const unsafePlugin = cmstackViteManifestRelocation()
unsafePlugin.configResolved({ root: unsafeWebRoot, build: { outDir: unsafeDist } })
assert.throws(() => unsafePlugin.writeBundle(), /Unsafe Vite manifest destination/)
assert.equal(readFileSync(unsafeSource, 'utf8'), '{}', 'unsafe destination must leave the dist manifest intact')
"""
    with tempfile.TemporaryDirectory(prefix="cmstack-vite-manifest-env-") as temporary_directory:
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=WEB_ROOT,
            env={
                **os.environ,
                "CMSTACK_REPOSITORY_ROOT": str(ROOT),
                "CMSTACK_TEST_OUTPUT_ROOT": temporary_directory,
            },
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
    assert result.returncode == 0, (
        f"Vite manifest integration failed\n{result.stdout}\n{result.stderr}"
    )
