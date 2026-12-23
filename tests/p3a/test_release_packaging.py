from __future__ import annotations

import hashlib
import json
import tarfile
from pathlib import Path

from tools.p3a_release import SOURCE_ROOTS, check, stage

ROOT = Path(__file__).resolve().parents[2]


def test_stage_manifest_and_checksums_cover_final_artifacts(tmp_path: Path) -> None:
    install_input = tmp_path / "install"
    install_input.mkdir()
    cmvue_archive = install_input / "cmvue-ui-0.2.10.tgz"
    with tarfile.open(cmvue_archive, "w:gz") as archive:
        payload = tmp_path / "cmvue-package.txt"
        payload.write_text("synthetic public-release fixture\n", encoding="utf-8")
        archive.add(payload, arcname="package/README.txt")

    result = stage(tmp_path / "release", install_input)
    manifest_path = Path(result["manifest"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert check(manifest_path)["status"] == "PASS"

    checksum_lines = (manifest_path.parent / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    checksums = {
        name: digest
        for line in checksum_lines
        if line.strip()
        for digest, name in [line.split("  ", 1)]
    }
    assert checksums["release-manifest.json"] == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    assert "README.zh-CN.md" in {item["path"] for item in manifest["source_files"]}
    assert "RELEASE_NOTES.md" in {item["path"] for item in manifest["source_files"]}
    assert any(
        item["path"].endswith("cmvue-ui-0.2.10.tgz")
        for item in manifest["source_files"]
    )

    with tarfile.open(manifest_path.parent / manifest["artifacts"][0]["path"], "r:gz") as archive:
        assert "release-manifest.json" not in archive.getnames()


def test_source_policy_excludes_generated_python_build_metadata(tmp_path: Path) -> None:
    result = stage(tmp_path / "release")
    root = Path(result["manifest"]).parent
    source = root / "source"
    manifest = json.loads((root / "release-manifest.json").read_text(encoding="utf-8"))
    source_files = {item["path"] for item in manifest["source_files"]}

    assert "pyproject.toml" in source_files
    assert ".gitattributes" in source_files
    assert not any(path.startswith("design/proposals/styles/") for path in source_files)
    assert "packages/cmvue/package.json" in source_files
    assert "packages/modules/users/pyproject.toml" in source_files
    assert not any(part.endswith(".egg-info") for path in source.rglob("*") for part in path.relative_to(source).parts)
    with tarfile.open(root / "cmstack-0.2.3-developer-preview-source.tar.gz", "r:gz") as archive:
        assert not any(".egg-info/" in name for name in archive.getnames())


def test_source_policy_keeps_only_approved_template_vendor_artifacts(tmp_path: Path) -> None:
    result = stage(tmp_path / "release")
    source = Path(result["manifest"]).parent / "source"
    assert (source / "packages/cmstack/src/cmstack/templates/vendor/cmvue-ui-0.2.10.tgz").is_file()
    assert not (source / "examples/invoice-desk/vendor/cmvue-ui-0.2.10.tgz").exists()
    assert "design/proposals/styles" not in SOURCE_ROOTS
