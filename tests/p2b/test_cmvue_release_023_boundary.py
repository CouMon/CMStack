import base64
import hashlib
import json
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ARCHIVE = REPO / "reports/p2b-r1/cmvue-release/cmvue-ui-0.2.3.tgz"
EXPECTED_SHA256 = "ef0668e41330b3859f8c93a479a9c4a1aaddcf96f12d2babd03c7bf818e4f3fd"
EXPECTED_COMPONENT_COUNT = 30


def test_cmvue_023_archive_matches_the_public_component_boundary():
    assert ARCHIVE.is_file(), f"CMVue 0.2.3 archive is missing: {ARCHIVE}"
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

    assert manifest["version"] == "0.2.3"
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


ARCHIVE_024 = REPO / "reports/p2b-r1/cmvue-release/cmvue-ui-0.2.4.tgz"
EXPECTED_SHA256_024 = "62de185f1a9d6aae171619ebf58b49fa31955d713951bc37a6f60c853ce76e59"
EXPECTED_COMPONENT_COUNT_024 = 30


def test_cmvue_024_archive_matches_boundary_and_historical_vendors():
    assert ARCHIVE_024.is_file(), f"CMVue 0.2.4 archive is missing: {ARCHIVE_024}"
    archive_bytes = ARCHIVE_024.read_bytes()
    assert hashlib.sha256(archive_bytes).hexdigest() == EXPECTED_SHA256_024

    with tarfile.open(ARCHIVE_024, "r:gz") as archive:
        package_members = {
            member.name.removeprefix("package/"): member
            for member in archive.getmembers()
            if member.isfile() and member.name.startswith("package/")
        }
        manifest_file = archive.extractfile(package_members["package.json"])
        assert manifest_file is not None
        manifest = json.load(manifest_file)
        exports = manifest["exports"]
        component_exports = {
            name: target
            for name, target in exports.items()
            if target.startswith("./src/Cm") and target.endswith(".vue")
        }
        component_sources = {
            name for name in package_members if name.startswith("src/Cm") and name.endswith(".vue")
        }
        assert manifest["version"] == "0.2.4"
        assert len(component_exports) == EXPECTED_COMPONENT_COUNT_024
        assert len(component_sources) == EXPECTED_COMPONENT_COUNT_024
        assert {
            target.removeprefix("./") for target in component_exports.values()
        } == component_sources
        assert len(set(component_exports.values())) == EXPECTED_COMPONENT_COUNT_024
        assert manifest.get("dependencies", {}) == {"reka-ui": "2.12.0"}
        assert "vite" not in manifest.get("dependencies", {})
        assert "vue" not in manifest.get("dependencies", {})
        assert exports["./studio/vite"] == "./studio/vite.mjs"

        assert "LICENSE" in package_members

    for application in ("system-admin", "invoice-desk"):
        vendor = REPO / "examples" / application / "vendor/cmvue-ui-0.2.4.tgz"
        assert vendor.is_file()
        assert vendor.read_bytes() == archive_bytes

ARCHIVE_025 = REPO / "reports/p2b-r1/cmvue-release/cmvue-ui-0.2.5.tgz"
EXPECTED_SHA256_025 = "cbd3c6a4949c9cffae2b355a77c4abd1f6a0a1a4cbc297a7c5481e59cee87d62"
EXPECTED_COMPONENT_COUNT_025 = 30


def _cmvue_source_files():
    source_root = REPO / "packages/cmvue"
    expected = {
        "LICENSE": source_root / "LICENSE",
        "package.json": source_root / "package.json",
        "README.md": source_root / "README.md",
    }
    for folder in ("src", "studio"):
        expected.update(
            {
                path.relative_to(source_root).as_posix(): path
                for path in (source_root / folder).rglob("*")
                if path.is_file()
            }
        )
    return expected


def _cmvue_component_exports(manifest):
    return {
        name: target
        for name, target in manifest["exports"].items()
        if target.startswith("./src/Cm") and target.endswith(".vue")
    }


def _assert_cmvue_file_tree_matches(root, expected_sources):
    assert root.is_dir(), f"CMVue package directory is missing: {root}"
    installed_files = {}
    for path in root.rglob("*"):
        relative_path = path.relative_to(root)
        if "node_modules" in relative_path.parts or not path.is_file():
            continue
        installed_files[relative_path.as_posix()] = path
    assert set(installed_files) == set(expected_sources)
    for relative_path, source_path in expected_sources.items():
        actual = installed_files[relative_path].read_bytes()
        expected = source_path.read_bytes()
        if relative_path == "package.json":
            assert json.loads(actual) == json.loads(expected)
        else:
            assert actual == expected, f"Installed CMVue file differs: {relative_path}"


def test_cmvue_025_archive_matches_source_vendors_lockfiles_and_installs():
    assert ARCHIVE_025.is_file(), f"CMVue 0.2.5 archive is missing: {ARCHIVE_025}"
    archive_bytes = ARCHIVE_025.read_bytes()
    assert hashlib.sha256(archive_bytes).hexdigest() == EXPECTED_SHA256_025

    with tarfile.open(ARCHIVE_025, "r:gz") as archive:
        package_members = {
            member.name.removeprefix("package/"): member
            for member in archive.getmembers()
            if member.isfile() and member.name.startswith("package/")
        }
        manifest_file = archive.extractfile(package_members["package.json"])
        assert manifest_file is not None
        manifest = json.load(manifest_file)
        component_exports = _cmvue_component_exports(manifest)
        component_sources = {
            name for name in package_members if name.startswith("src/Cm") and name.endswith(".vue")
        }
        assert manifest["version"] == "0.2.5"
        assert len(component_exports) == EXPECTED_COMPONENT_COUNT_025
        assert len(component_sources) == EXPECTED_COMPONENT_COUNT_025
        assert {
            target.removeprefix("./") for target in component_exports.values()
        } == component_sources
        assert len(set(component_exports.values())) == EXPECTED_COMPONENT_COUNT_025
        assert manifest.get("license") == "MIT"
        assert "LICENSE" in package_members
        assert manifest.get("dependencies", {}) == {"reka-ui": "2.12.0"}
        assert "vite" not in manifest.get("dependencies", {})
        assert "vue" not in manifest.get("dependencies", {})
        assert manifest["exports"]["./studio/vite"] == "./studio/vite.mjs"
        assert "studio/vite.mjs" in package_members

        # The pinned SHA-256 freezes the complete historical 0.2.5 archive.
        # Compare its file tree to the current source layout without comparing
        # historical README/package metadata to the live 0.2.6 source contents.
        expected_sources = _cmvue_source_files()
        assert set(expected_sources) == set(package_members)

    expected_integrity = "sha512-" + base64.b64encode(
        hashlib.sha512(archive_bytes).digest()
    ).decode("ascii")
    frozen_evidence = json.loads(
        (REPO / "reports/p2b-r1/cmvue-release/validation-025.json").read_text(encoding="utf-8")
    )
    assert frozen_evidence["package"]["version"] == "0.2.5"
    assert frozen_evidence["package"]["sha256"] == EXPECTED_SHA256_025
    assert frozen_evidence["package"]["sha512_integrity"] == expected_integrity
    assert frozen_evidence["package"]["consumers"] == [
        "examples/system-admin",
        "examples/invoice-desk",
    ]
    for application in ("system-admin", "invoice-desk"):
        vendor = REPO / "examples" / application / "vendor/cmvue-ui-0.2.5.tgz"
        assert vendor.is_file()
        assert vendor.read_bytes() == archive_bytes


ARCHIVE_026 = REPO / "reports/p2b-r1/cmvue-release-026-20261217/cmvue-ui-0.2.6.tgz"
EXPECTED_SHA256_026 = "2f988e19109a243f42a4284505a554326318914e7bfbf772a0c60d2ed216f043"
EXPECTED_COMPONENT_COUNT_026 = 30
EXPECTED_SRI_026 = "sha512-MeTJbGRnA7wDNT1AQbQ9UhPHqQXS6rx95NuztLxeRgsdepEx1KkEX5y7JAZA6Bufv9fy7TKBk2ioGId1mHE6wQ=="


def test_cmvue_026_archive_enforces_public_exports_and_dependency_boundary():
    assert ARCHIVE_026.is_file(), f"CMVue 0.2.6 archive is missing: {ARCHIVE_026}"
    archive_bytes = ARCHIVE_026.read_bytes()
    assert hashlib.sha256(archive_bytes).hexdigest() == EXPECTED_SHA256_026

    with tarfile.open(ARCHIVE_026, "r:gz") as archive:
        manifest_file = archive.extractfile("package/package.json")
        assert manifest_file is not None
        manifest = json.load(manifest_file)
        members = {
            member.name.removeprefix("package/")
            for member in archive.getmembers()
            if member.isfile() and member.name.startswith("package/")
        }

    assert manifest["name"] == "@cmvue/ui"
    assert manifest["version"] == "0.2.6"
    assert manifest["license"] == "MIT"
    assert "LICENSE" in members
    exports = _cmvue_component_exports(manifest)
    component_sources = {
        name for name in members if name.startswith("src/Cm") and name.endswith(".vue")
    }
    assert len(exports) == EXPECTED_COMPONENT_COUNT_026
    assert len(component_sources) == EXPECTED_COMPONENT_COUNT_026
    exported_targets = {target.removeprefix("./") for target in exports.values()}
    assert exported_targets == component_sources
    assert len(exported_targets) == EXPECTED_COMPONENT_COUNT_026
    assert manifest["dependencies"] == {"reka-ui": "2.12.0"}
    assert "vue" not in manifest["dependencies"]
    assert "vite" not in manifest["dependencies"]
    assert manifest["peerDependencies"]["vue"] == "^3.5.22"
    assert manifest["peerDependencies"]["vite"] == "^8.0.0"
    assert manifest["peerDependenciesMeta"]["vite"]["optional"] is True
    assert manifest["exports"]["./studio/vite"] == "./studio/vite.mjs"
    assert "studio/vite.mjs" in members


def test_cmvue_026_archive_tree_matches_all_package_sources():
    assert ARCHIVE_026.is_file(), f"CMVue 0.2.6 archive is missing: {ARCHIVE_026}"
    with tarfile.open(ARCHIVE_026, "r:gz") as archive:
        package_files = {
            member.name.removeprefix("package/"): member
            for member in archive.getmembers()
            if member.isfile() and member.name.startswith("package/")
        }
        expected_sources = _cmvue_source_files()
        assert set(package_files) == set(expected_sources)
        for relative_path, source_path in expected_sources.items():
            packaged = archive.extractfile(package_files[relative_path])
            assert packaged is not None
            packaged_bytes = packaged.read()
            if relative_path == "package.json":
                assert json.loads(packaged_bytes) == json.loads(source_path.read_text(encoding="utf-8"))
            else:
                assert packaged_bytes == source_path.read_bytes(), relative_path


def test_cmvue_026_consumers_match_archive_lockfiles_and_installed_tree():
    assert ARCHIVE_026.is_file(), f"CMVue 0.2.6 archive is missing: {ARCHIVE_026}"
    archive_bytes = ARCHIVE_026.read_bytes()
    expected_integrity = "sha512-" + base64.b64encode(
        hashlib.sha512(archive_bytes).digest()
    ).decode("ascii")
    assert expected_integrity == EXPECTED_SRI_026
    expected_sources = _cmvue_source_files()

    for application in ("system-admin", "invoice-desk"):
        app_root = REPO / "examples" / application
        vendor = app_root / "vendor/cmvue-ui-0.2.6.tgz"
        assert vendor.is_file()
        assert vendor.read_bytes() == archive_bytes

        web_root = app_root / "web"
        web_package = json.loads((web_root / "package.json").read_text(encoding="utf-8"))
        assert web_package["dependencies"]["@cmvue/ui"] == "file:../vendor/cmvue-ui-0.2.6.tgz"

        lockfile = (app_root / "pnpm-lock.yaml").read_text(encoding="utf-8")
        lock_entry = "  '@cmvue/ui@file:vendor/cmvue-ui-0.2.6.tgz':"
        assert lockfile.count(lock_entry) == 1
        entry_start = lockfile.index(lock_entry)
        entry_end = lockfile.find("\n  '\u0040", entry_start + len(lock_entry))
        package_lock_entry = lockfile[entry_start:] if entry_end < 0 else lockfile[entry_start:entry_end]
        assert f"integrity: {expected_integrity}" in package_lock_entry
        assert "tarball: file:vendor/cmvue-ui-0.2.6.tgz" in package_lock_entry
        assert "version: 0.2.6" in package_lock_entry
        assert "vue: ^3.5.22" in package_lock_entry
        assert "vite: ^8.0.0" in package_lock_entry
        assert "optional: true" in package_lock_entry

        installed = (web_root / "node_modules/@cmvue/ui").resolve(strict=True)
        _assert_cmvue_file_tree_matches(installed, expected_sources)
