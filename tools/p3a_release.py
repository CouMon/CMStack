"""Build and verify a clean CMStack Developer Preview source release.

This tool only reads the repository and writes to an explicit staging directory. It
never copies reports, credentials, local databases, logs, caches or virtualenvs.
It emits a machine-readable release manifest and SHA-256 checksum file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import tarfile
from pathlib import Path
from typing import Iterable

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.11 is required by project
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "cmstack.p3a.release-manifest"
VERSION = "0.2.3"

# Keep this policy explicit. It is intentionally narrower than a generic gitignore.
EXCLUDED_DIRS = {
    ".git", ".venv", "node_modules", ".pnpm-store", "dist", "reports", ".local",
    ".cmstack", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
    ".tox", ".idea", ".vscode", "coverage", "htmlcov", "playwright-report",
    "build", ".vite", ".cache", "artifacts", "tmp", "temp",
}
EXCLUDED_DIR_PREFIXES = ("dist-", "build-", "tmp-", "guard-tmp-")
EXCLUDED_DIR_SUFFIXES = (".egg-info",)
EXCLUDED_NAMES = {
    ".DS_Store", "Thumbs.db", "npm-debug.log", "yarn-debug.log", "yarn-error.log",
}
EXCLUDED_SUFFIXES = {
    ".pyc", ".pyo", ".sqlite", ".sqlite3", ".db", ".log", ".tmp",
    ".proposed", ".snapshot", ".snap", ".bak",
}
# Design token files are release inputs, so the filename scanner must not treat
# the ordinary word ``token`` as a credential indicator. Literal secret values
# are still checked by the hygiene scanner.
SECRET_NAME_RE = re.compile(r"(?:credential|credentials|secret|password|\.env(?:\.|$))", re.I)
PRIVATE_PATH_RE = re.compile(
    r"(?i)(?:" + r"[A-Z]" + r":[\\/][^\s\"\']+" + r"|/(?:home|Users)/[^\s\"\']+)"
)

SOURCE_ROOTS = (
    "packages", "apps", "examples", "tools", "tests", "docs",
    ".gitattributes", "CHANGELOG.md",
    "contracts", "cmstack.toml", "project-map.json", "package.json", "pnpm-lock.yaml",
    "pnpm-workspace.yaml", "pyproject.toml", "uv.lock", "requirements-lite.lock",
    "requirements-standard.lock", "alembic.ini", "README.md", "LICENSE", "AGENTS.md",
    "README.zh-CN.md", "RELEASE_NOTES.md", "playwright.config.ts", "GEMINI.md", ".gitignore",
    ".npmrc", ".prettierignore", ".prettierrc.json",
)

ALLOWED_VENDOR_ROOT = ROOT / "packages/cmstack/src/cmstack/templates/vendor"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iter_files(path: Path) -> Iterable[Path]:
    if path.is_file():
        yield path
        return
    for current, dirs, files in os.walk(path):
        dirs[:] = sorted(
            d for d in dirs
            if d not in EXCLUDED_DIRS
            and not d.startswith(".")
            and not d.startswith(EXCLUDED_DIR_PREFIXES)
            and not d.endswith(EXCLUDED_DIR_SUFFIXES)
            and not (
                d == "vendor"
                and (Path(current) / d).resolve() != ALLOWED_VENDOR_ROOT.resolve()
            )
        )
        for name in sorted(files):
            if name in EXCLUDED_NAMES:
                continue
            if name.startswith((".cmstudio-browser-", ".tmp-", "tmp-")):
                continue
            file = Path(current) / name
            if file.suffix.lower() in EXCLUDED_SUFFIXES:
                continue
            if SECRET_NAME_RE.search(file.name):
                continue
            # Release source must remain reviewable. Skip generated/binary blobs
            # rather than spending unbounded time reading them.
            try:
                if file.stat().st_size > 2 * 1024 * 1024:
                    continue
            except OSError:
                continue
            yield file


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_toml(path: Path):
    if tomllib is None:
        raise RuntimeError("Python 3.11+ is required")
    return tomllib.loads(path.read_text(encoding="utf-8"))


def component_record(name: str, source: str, manifest: Path, kind: str) -> dict:
    record = {"name": name, "kind": kind, "source": source, "license": None, "version": None, "dependencies": []}
    if manifest.suffix == ".toml":
        data = load_toml(manifest)
        project = data.get("project", {})
        record.update({"version": project.get("version"), "license": project.get("license")})
        record["dependencies"] = sorted(project.get("dependencies", []))
    elif manifest.suffix == ".json":
        data = load_json(manifest)
        record.update({"version": data.get("version"), "license": data.get("license")})
        deps = data.get("dependencies", {})
        peer = data.get("peerDependencies", {})
        record["dependencies"] = [f"{k}{v}" for k, v in sorted({**deps, **peer}.items())]
    return record


def inventory() -> dict:
    components = [
        component_record("cmstack-core", "packages/cmstack", ROOT / "pyproject.toml", "python"),
        component_record("cmvue", "packages/cmvue", ROOT / "packages/cmvue/package.json", "npm"),
        component_record("cmstack-sdk", "packages/sdk", ROOT / "packages/sdk/package.json", "npm"),
    ]
    catalog = load_json(ROOT / "packages/modules/catalog.json")
    for entry in catalog.get("modules", []):
        module_id = entry["manifest"]["id"]
        manifest = ROOT / "packages/modules" / module_id / "pyproject.toml"
        components.append(component_record(entry["distribution"], f"packages/modules/{module_id}", manifest, "python-module"))
        components[-1]["module_id"] = module_id
        components[-1]["core_range"] = entry["manifest"].get("core")
        components[-1]["requires_modules"] = entry["manifest"].get("requires", {})
    components.extend([
        {"name": "agent-toolkit", "kind": "framework-capability", "source": "packages/cmstack/src/cmstack/ai_tools.py", "version": "P1-C"},
        {"name": "cmstudio", "kind": "development-tool", "source": "packages/cmvue/studio and packages/cmstack/src/cmstack/studio_engine.py", "version": "P2-C"},
        {"name": "cli", "kind": "framework-capability", "source": "packages/cmstack/src/cmstack/cli.py", "version": VERSION},
        {"name": "examples", "kind": "applications", "source": "examples", "version": None},
    ])
    licenses = []
    for candidate in (ROOT / "LICENSE", ROOT / "packages/cmvue/LICENSE", ROOT / "packages/sdk/LICENSE", ROOT / "packages/cmstack/src/cmstack/templates/THIRD_PARTY_NOTICES.txt"):
        if candidate.exists():
            licenses.append({"path": rel(candidate), "sha256": sha256(candidate), "bytes": candidate.stat().st_size})
    module_license_paths = []
    for module in sorted((ROOT / "packages/modules").iterdir()):
        candidate = module / "LICENSE"
        if candidate.exists():
            module_license_paths.append({"path": rel(candidate), "sha256": sha256(candidate), "bytes": candidate.stat().st_size})
    licenses.extend(module_license_paths)
    return {
        "schema": SCHEMA,
        "schema_version": 1,
        "release": "developer-preview",
        "version": VERSION,
        "baseline": {"core": VERSION, "cmvue": "0.2.10", "cmstudio": "P2-C", "agent_toolkit": "P1-C"},
        "components": components,
        "licenses": licenses,
        "source_policy": {"included_roots": list(SOURCE_ROOTS), "excluded_dirs": sorted(EXCLUDED_DIRS), "excluded_dir_suffixes": list(EXCLUDED_DIR_SUFFIXES), "excluded_suffixes": sorted(EXCLUDED_SUFFIXES)},
    }


def collect_source_files() -> list[Path]:
    files: list[Path] = []
    for entry in SOURCE_ROOTS:
        candidate = ROOT / entry
        if not candidate.exists():
            continue
        files.extend(iter_files(candidate))
    unique = {path.resolve() for path in files}
    return sorted(unique, key=rel)


def validate_source(files: Iterable[Path]) -> list[dict]:
    findings = []
    for path in files:
        name = path.name
        relative = rel(path)
        if SECRET_NAME_RE.search(name):
            findings.append({"path": relative, "reason": "secret-like filename"})
            continue
        if path.suffix.lower() in {".json", ".toml", ".yaml", ".yml", ".md", ".py", ".ts", ".vue", ".mjs", ".js", ".css"} and path.stat().st_size <= 1024 * 1024:
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if PRIVATE_PATH_RE.search(text):
                findings.append({"path": relative, "reason": "absolute local path in text"})
    return findings


def stage(output: Path, install_input: Path | None = None) -> dict:
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"staging directory must be empty: {output}")
    output.mkdir(parents=True, exist_ok=True)
    source_dir = output / "source"
    source_dir.mkdir()
    files = collect_source_files()
    findings = validate_source(files)
    secret_findings = [item for item in findings if item["reason"] == "secret-like filename"]
    if secret_findings:
        raise ValueError("release source contains secret-like files: " + json.dumps(secret_findings[:10]))
    for path in files:
        target = source_dir / rel(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    manifest = inventory()
    staged_files = sorted(source_dir.rglob("*"))
    staged_files = [path for path in staged_files if path.is_file()]
    manifest["source_files"] = [
        {
            "path": path.relative_to(source_dir).as_posix(),
            "sha256": sha256(path),
            "bytes": path.stat().st_size,
        }
        for path in staged_files
    ]
    manifest["source_file_count"] = len(staged_files)
    manifest["source_hygiene"] = {
        "status": "PASS",
        "private_path_references": [item["path"] for item in findings if item["reason"] == "absolute local path in text"],
        "secret_filename_findings": [],
    }
    manifest["status"] = "STAGED"
    manifest_path = output / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    archive = output / f"cmstack-{VERSION}-developer-preview-source.tar.gz"
    # Keep the manifest outside the source archive. The final manifest records
    # the archive digest, so including the manifest inside the archive would
    # create an impossible self-referential hash.
    with tarfile.open(archive, "w:gz", format=tarfile.PAX_FORMAT) as handle:
        for path in sorted(source_dir.rglob("*")):
            if path.is_file():
                handle.add(path, arcname=path.relative_to(source_dir).as_posix())
    # The manifest cannot contain its own digest without a recursive hash.
    # SHA256SUMS still covers it, while `artifacts` lists distributable archives.
    artifacts = [archive]
    if install_input is not None:
        install_root = output / "install"
        install_root.mkdir()
        allowed_suffixes = {".whl", ".tar.gz", ".tgz", ".zip", ".json", ".txt"}
        install_files = [
            path for path in iter_files(install_input)
            if (
                path.suffix.lower() in allowed_suffixes
                or path.name.endswith(".tar.gz")
                or path.name == "SHA256SUMS"
            )
        ]
        if not install_files:
            raise ValueError(f"install input has no release artifacts: {install_input}")
        for path in install_files:
            target = install_root / path.name
            shutil.copy2(path, target)
        install_archive = output / f"cmstack-{VERSION}-developer-preview-install.tar.gz"
        with tarfile.open(install_archive, "w:gz", format=tarfile.PAX_FORMAT) as handle:
            for path in sorted(install_root.iterdir()):
                if path.is_file():
                    handle.add(path, arcname=f"install/{path.name}")
        artifacts.append(install_archive)
        manifest["install_artifacts"] = [
            {"path": path.relative_to(output).as_posix(), "sha256": sha256(path), "bytes": path.stat().st_size}
            for path in sorted(install_root.iterdir()) if path.is_file()
        ]
    manifest["artifacts"] = [{"path": path.name, "sha256": sha256(path), "bytes": path.stat().st_size} for path in artifacts]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    checksum_path = output / "SHA256SUMS"
    checksum_files = [manifest_path, *artifacts]
    checksum_path.write_text(
        "".join(f"{sha256(path)}  {path.name}\n" for path in checksum_files),
        encoding="utf-8",
    )
    return {"status": "PASS", "output": str(output), "manifest": str(manifest_path), "archive": str(archive), "source_file_count": len(files), "checksums": str(checksum_path)}


def check(manifest_path: Path) -> dict:
    manifest = load_json(manifest_path)
    errors = []
    if manifest.get("schema") != SCHEMA:
        errors.append("schema mismatch")
    if manifest.get("status") != "STAGED":
        errors.append("manifest is not staged")
    root = manifest_path.parent
    source_dir = root / "source"
    for item in manifest.get("source_files", []):
        path = source_dir / item["path"]
        if not path.exists():
            errors.append(f"missing source file {item['path']}")
        elif sha256(path) != item["sha256"]:
            errors.append(f"hash mismatch {item['path']}")
    for item in manifest.get("artifacts", []):
        path = root / item["path"]
        if not path.exists() or sha256(path) != item["sha256"]:
            errors.append(f"artifact mismatch {item['path']}")
    for item in manifest.get("install_artifacts", []):
        path = root / item["path"]
        if not path.exists() or sha256(path) != item["sha256"]:
            errors.append(f"install artifact mismatch {item['path']}")
    checksum_path = root / "SHA256SUMS"
    if not checksum_path.is_file():
        errors.append("missing SHA256SUMS")
    else:
        try:
            lines = [line for line in checksum_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            observed = {}
            for line in lines:
                digest, separator, name = line.partition("  ")
                if not separator or not re.fullmatch(r"[0-9a-f]{64}", digest) or not name:
                    errors.append(f"invalid checksum line: {line}")
                    continue
                if name in observed:
                    errors.append(f"duplicate checksum entry {name}")
                observed[name] = digest
                path = root / name
                if not path.is_file() or sha256(path) != digest:
                    errors.append(f"checksum mismatch {name}")
            expected = {manifest_path.name, *(item["path"] for item in manifest.get("artifacts", []))}
            if set(observed) != expected:
                errors.append("SHA256SUMS entries do not match manifest and artifacts")
        except OSError as exc:
            errors.append(f"cannot read SHA256SUMS: {exc}")
    forbidden = []
    for path in root.rglob("*"):
        if not path.is_file() or path.name in {"release-manifest.json", "SHA256SUMS"}:
            continue
        if any(part in EXCLUDED_DIRS or part.endswith(EXCLUDED_DIR_SUFFIXES) for part in path.relative_to(root).parts) or SECRET_NAME_RE.search(path.name) or path.suffix.lower() in EXCLUDED_SUFFIXES:
            forbidden.append(path.relative_to(root).as_posix())
    if forbidden:
        errors.append("forbidden files staged: " + ", ".join(forbidden[:10]))
    return {"status": "PASS" if not errors else "FAIL", "errors": errors, "manifest": str(manifest_path)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("inventory", help="print release inventory JSON")
    stage_parser = sub.add_parser("stage", help="stage a clean source release")
    stage_parser.add_argument("--output", type=Path, required=True)
    stage_parser.add_argument("--install-input", type=Path, help="optional directory of prebuilt install artifacts")
    check_parser = sub.add_parser("check", help="verify a staged release manifest")
    check_parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    if args.command == "inventory":
        print(json.dumps(inventory(), indent=2))
        return 0
    if args.command == "stage":
        print(json.dumps(stage(args.output, args.install_input), indent=2))
        return 0
    result = check(args.manifest)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
