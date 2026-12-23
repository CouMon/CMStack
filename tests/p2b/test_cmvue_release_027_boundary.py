import base64
import hashlib
import json
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ARCHIVE = REPO / "reports/p2b-r1/cmvue-release-027-20261217/cmvue-ui-0.2.7.tgz"
EXPECTED_SHA256 = "c518b5da62b856975a50ac3e55d89548d3e2e4789322f06871f89e5d242381c2"
EXPECTED_SRI = "sha512-u+0NidURHWhRPKxIVDgPVIPrcN1ZOpJFWo7zR+7c/mkV7kzAFTOqspTnUbHkMvpTXNDXKLm3OeqMYwMwTEdKJQ=="
EXPECTED_COMPONENT_COUNT = 30
EXPECTED_026_SHA256 = "2f988e19109a243f42a4284505a554326318914e7bfbf772a0c60d2ed216f043"


def _source_files():
    root = REPO / "packages/cmvue"
    files = {name: root / name for name in ("LICENSE", "package.json", "README.md")}
    for folder in ("src", "studio"):
        files.update(
            {
                path.relative_to(root).as_posix(): path
                for path in (root / folder).rglob("*")
                if path.is_file()
            }
        )
    return files


def _component_exports(manifest):
    return {
        name: target
        for name, target in manifest["exports"].items()
        if target.startswith("./src/Cm") and target.endswith(".vue")
    }


def _assert_installed_tree_matches_sources(root, expected_sources):
    assert root.is_dir(), f"Installed CMVue package is missing: {root}"
    installed = {
        path.relative_to(root).as_posix(): path
        for path in root.rglob("*")
        if path.is_file() and "node_modules" not in path.relative_to(root).parts
    }
    assert set(installed) == set(expected_sources)
    for relative, source in expected_sources.items():
        actual = installed[relative].read_bytes()
        if relative == "package.json":
            assert json.loads(actual) == json.loads(source.read_text(encoding="utf-8"))
        else:
            assert actual == source.read_bytes(), relative


def test_cmvue_027_archive_matches_source_exports_and_package_boundary():
    assert ARCHIVE.is_file(), f"CMVue 0.2.7 archive is missing: {ARCHIVE}"
    archive_bytes = ARCHIVE.read_bytes()
    assert hashlib.sha256(archive_bytes).hexdigest() == EXPECTED_SHA256
    assert "sha512-" + base64.b64encode(hashlib.sha512(archive_bytes).digest()).decode() == EXPECTED_SRI

    with tarfile.open(ARCHIVE, "r:gz") as archive:
        members = {
            member.name.removeprefix("package/"): member
            for member in archive.getmembers()
            if member.isfile() and member.name.startswith("package/")
        }
        manifest_file = archive.extractfile(members["package.json"])
        assert manifest_file is not None
        manifest = json.load(manifest_file)
        exports = _component_exports(manifest)
        component_sources = {
            name for name in members if name.startswith("src/Cm") and name.endswith(".vue")
        }

        assert manifest["name"] == "@cmvue/ui"
        assert manifest["version"] == "0.2.7"
        assert manifest["license"] == "MIT"
        assert "LICENSE" in members
        assert len(exports) == EXPECTED_COMPONENT_COUNT
        assert {target.removeprefix("./") for target in exports.values()} == component_sources
        assert len(component_sources) == EXPECTED_COMPONENT_COUNT
        assert manifest["dependencies"] == {"reka-ui": "2.12.0"}
        assert manifest["peerDependencies"]["vue"] == "^3.5.22"
        assert manifest["peerDependencies"]["vite"] == "^8.0.0"
        assert manifest["peerDependenciesMeta"]["vite"]["optional"] is True

        expected_sources = _source_files()
        assert set(members) == set(expected_sources)
        for relative, source in expected_sources.items():
            packaged = archive.extractfile(members[relative])
            assert packaged is not None
            if relative == "package.json":
                assert json.load(packaged) == json.loads(source.read_text(encoding="utf-8"))
            else:
                assert packaged.read() == source.read_bytes(), relative


def test_cmvue_027_consumers_match_vendor_lockfiles_and_installed_trees():
    archive_bytes = ARCHIVE.read_bytes()
    expected_sources = _source_files()
    expected_integrity = "sha512-" + base64.b64encode(hashlib.sha512(archive_bytes).digest()).decode()

    for application in ("system-admin", "invoice-desk"):
        app_root = REPO / "examples" / application
        vendor = app_root / "vendor/cmvue-ui-0.2.7.tgz"
        assert vendor.is_file()
        assert vendor.read_bytes() == archive_bytes

        web = app_root / "web"
        package = json.loads((web / "package.json").read_text(encoding="utf-8"))
        assert package["dependencies"]["@cmvue/ui"] == "file:../vendor/cmvue-ui-0.2.7.tgz"

        lockfile = (app_root / "pnpm-lock.yaml").read_text(encoding="utf-8")
        lock_entry = "  '@cmvue/ui@file:vendor/cmvue-ui-0.2.7.tgz':"
        assert lockfile.count(lock_entry) == 1
        start = lockfile.index(lock_entry)
        end = lockfile.find("\n  '@", start + len(lock_entry))
        package_entry = lockfile[start:] if end < 0 else lockfile[start:end]
        assert f"integrity: {expected_integrity}" in package_entry
        assert "tarball: file:vendor/cmvue-ui-0.2.7.tgz" in package_entry
        assert "version: 0.2.7" in package_entry
        assert "vue: ^3.5.22" in package_entry
        assert "vite: ^8.0.0" in package_entry
        assert "optional: true" in package_entry

        installed = (web / "node_modules/@cmvue/ui").resolve(strict=True)
        _assert_installed_tree_matches_sources(installed, expected_sources)


def test_cmvue_026_frozen_archive_and_consumer_vendors_remain_unchanged():
    archive_026 = REPO / "reports/p2b-r1/cmvue-release-026-20261217/cmvue-ui-0.2.6.tgz"
    assert hashlib.sha256(archive_026.read_bytes()).hexdigest() == EXPECTED_026_SHA256
    for application in ("system-admin", "invoice-desk"):
        vendor = REPO / "examples" / application / "vendor/cmvue-ui-0.2.6.tgz"
        assert hashlib.sha256(vendor.read_bytes()).hexdigest() == EXPECTED_026_SHA256