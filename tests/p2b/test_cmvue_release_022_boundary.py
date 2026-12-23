import hashlib
import json
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ARCHIVE = REPO / "reports/p2b-r1/cmvue-release/cmvue-ui-0.2.2.tgz"
EXPECTED_SHA256 = "9072cf560ff1223deb56c09b4304ed21bb4ff061f67c23e382db93f23e12dad6"
EXPECTED_COMPONENT_COUNT = 30


def test_cmvue_022_archive_matches_the_public_component_boundary():
    assert ARCHIVE.is_file(), f"CMVue 0.2.2 archive is missing: {ARCHIVE}"
    assert hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() == EXPECTED_SHA256

    with tarfile.open(ARCHIVE, "r:gz") as archive:
        members = {name.removeprefix("package/") for name in archive.getnames()}
        manifest_file = archive.extractfile("package/package.json")
        assert manifest_file is not None
        manifest = json.load(manifest_file)

    exports = manifest["exports"]
    component_exports = {
        name: target
        for name, target in exports.items()
        if target.startswith("./src/Cm") and target.endswith(".vue")
    }
    component_sources = {
        name for name in members if name.startswith("src/Cm") and name.endswith(".vue")
    }

    assert manifest["version"] == "0.2.2"
    assert len(component_exports) == EXPECTED_COMPONENT_COUNT
    assert len(component_sources) == EXPECTED_COMPONENT_COUNT
    assert {target.removeprefix("./") for target in component_exports.values()} == component_sources
    assert len(set(component_exports.values())) == EXPECTED_COMPONENT_COUNT
    assert manifest.get("dependencies", {}) == {"reka-ui": "2.12.0"}
    assert "vite" not in manifest.get("dependencies", {})
    assert "vue" not in manifest.get("dependencies", {})
    assert exports["./studio/vite"] == "./studio/vite.mjs"
    assert "studio/vite.mjs" in members
    assert manifest.get("peerDependenciesMeta", {}).get("vite", {}).get("optional") is True