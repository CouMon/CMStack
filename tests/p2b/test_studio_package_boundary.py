import hashlib
import json
import os
import subprocess
import tarfile
from pathlib import Path

from cmstack.design_bridge import _components, _exports

REPO = Path(__file__).resolve().parents[2]
ARCHIVE = REPO / "reports/p2b-cmvue/pack-021/cmvue-ui-0.2.1.tgz"
EXPECTED_SHA256 = "933e65a697e78c2448c8b5bb4828b508965a88a345c04ffeace912ee6d09c979"
CONSUMER_TOOLCHAIN = REPO / "examples/system-admin/web"
DEPENDENCY_TOOLCHAIN = REPO / "packages/cmvue"
EXPECTED_VERSION = "0.2.1"
COMPONENT_EXPORTS = {
    "./button",
    "./field",
    "./input",
    "./select",
    "./checkbox",
    "./radio",
    "./switch",
    "./badge",
    "./tooltip",
    "./modal",
    "./drawer",
    "./toast",
    "./skeleton",
    "./empty",
    "./error-state",
    "./app-shell",
    "./sidebar",
    "./topbar",
    "./navigation",
    "./page-header",
    "./card",
    "./tabs",
    "./stat-card",
    "./data-table",
    "./form",
    "./form-item",
    "./descriptions",
    "./file-upload",
    "./date-picker",
    "./filter-bar",
}


def run(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def test_packed_studio_entry_is_optional_and_stays_out_of_production_bundle(tmp_path: Path):
    assert ARCHIVE.is_file(), f"Frozen release archive is missing: {ARCHIVE}"
    assert hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == EXPECTED_SHA256

    with tarfile.open(ARCHIVE, "r:gz") as archive:
        members = {name.removeprefix("package/") for name in archive.getnames()}
        manifest_file = archive.extractfile("package/package.json")
        assert manifest_file is not None
        manifest = json.load(manifest_file)

        assert manifest["version"] == EXPECTED_VERSION
        exports = manifest["exports"]
        assert exports["./studio/vite"] == "./studio/vite.mjs"
        assert COMPONENT_EXPORTS <= exports.keys()
        assert {"./theme", "./theme.css"} <= exports.keys()
        assert "studio/vite.mjs" in members
        assert "studio/client.mjs" in members
        assert "studio/sfc.mjs" in members
        assert "studio/README.md" in members
        assert "tests" not in {Path(name).parts[0] for name in members if name}
        assert manifest.get("dependencies", {}) == {"reka-ui": "2.12.0"}
        assert "vite" not in manifest.get("dependencies", {})
        assert manifest.get("peerDependencies", {}).get("vite") == "^8.0.0"
        assert manifest.get("peerDependenciesMeta", {}).get("vite", {}).get("optional") is True

        consumer = tmp_path / "consumer"
        package_dir = consumer / "node_modules/@cmvue/ui"
        package_dir.parent.mkdir(parents=True)
        archive.extractall(tmp_path / "extract")
        (tmp_path / "extract/package").rename(package_dir)

    consumer = tmp_path / "consumer"
    assert {export for export, _ in _exports(manifest)} == COMPONENT_EXPORTS
    registered = _components(
        tmp_path,
        {"components": {"packages": ["consumer/node_modules/@cmvue/ui/package.json"]}},
        consumer / "src",
    )
    assert len(registered) == 30
    assert {component["export"] for component in registered} == COMPONENT_EXPORTS
    assert all(component["package"] == "@cmvue/ui" for component in registered)
    assert not any("studio" in component["source"] for component in registered)

    (consumer / "src").mkdir(parents=True)
    (consumer / "index.html").write_text(
        '<div id="app"></div><script type="module" src="/src/main.js"></script>\n',
        encoding="utf-8",
    )
    (consumer / "src/main.js").write_text(
        "import { createApp, h } from 'vue'\n"
        "import CmButton from '@cmvue/ui/button'\n"
        "createApp({ render: () => h(CmButton, null, { default: () => 'Save' }) }).mount('#app')\n",
        encoding="utf-8",
    )

    node_check = run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import { cmStudio } from '@cmvue/ui/studio/vite'; "
            "if (typeof cmStudio !== 'function') throw new Error('missing cmStudio export'); "
            "console.log('PASS')",
        ],
        cwd=consumer,
    )
    assert node_check.returncode == 0, node_check.stderr
    assert "PASS" in node_check.stdout

    script = r"""
      import { createRequire } from 'node:module'
      import path from 'node:path'
      import { pathToFileURL } from 'node:url'
      const consumer = process.argv[1]
      const toolchain = process.argv[2]
      const packageToolchain = process.argv[3]
      const pkg = JSON.parse(await (await import('node:fs/promises')).readFile(path.join(consumer, 'node_modules/@cmvue/ui/package.json'), 'utf8'))
      const require = createRequire(path.join(toolchain, 'package.json'))
      const packageRequire = createRequire(path.join(packageToolchain, 'package.json'))
      const { build } = require('vite')
      const vue = require('@vitejs/plugin-vue').default
      const { cmStudio } = await import(pathToFileURL(path.join(consumer, 'node_modules/@cmvue/ui/studio/vite.mjs')))
      const studio = cmStudio({ workspace: consumer, frontendSource: 'src', allowedPaths: ['src'] })
      if (studio.apply !== 'serve') throw new Error('Studio plugin is not development-only')
      const outputs = await build({
        root: consumer,
        configFile: false,
        plugins: [studio, {
          name: 'resolve-packed-cmvue-exports',
          enforce: 'pre',
          resolveId(source) {
            if (!source.startsWith('@cmvue/ui/')) return null
            const target = pkg.exports['.' + source.slice('@cmvue/ui'.length)]
            if (!target) throw new Error(`unexported package subpath: ${source}`)
            return path.join(consumer, 'node_modules/@cmvue/ui', target)
          },
        }, vue()],
        resolve: { alias: { vue: require.resolve('vue'), 'reka-ui': packageRequire.resolve('reka-ui') } },
        build: {
          write: false,
          minify: false,
          rollupOptions: { input: path.join(consumer, 'index.html') },
        },
      })
      const assets = Array.isArray(outputs) ? outputs.flatMap((item) => item.output) : outputs.output
      const production = assets.map((asset) => asset.type === 'chunk' ? asset.code : String(asset.source ?? '')).join('\n')
      const forbidden = ['data-cm-studio-source', '__cmstudio', 'packages/cmvue/studio', 'studio/vite.mjs']
      const found = forbidden.filter((needle) => production.includes(needle))
      if (found.length) throw new Error(`Studio source leaked into production output: ${found.join(', ')}`)
      process.stdout.write(JSON.stringify({ status: 'PASS', assets: assets.length }))
    """
    env = dict(os.environ)
    env["NODE_PATH"] = str(CONSUMER_TOOLCHAIN / "node_modules")
    production = run(
        [
            "node",
            "--input-type=module",
            "-e",
            script,
            str(consumer),
            str(CONSUMER_TOOLCHAIN),
            str(DEPENDENCY_TOOLCHAIN),
        ],
        cwd=REPO,
        env=env,
    )
    assert production.returncode == 0, production.stderr
    assert json.loads(production.stdout.splitlines()[-1])["status"] == "PASS"
