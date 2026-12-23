"""Produce a source-only P1-A delivery with independent app sources and wheel packages."""

import hashlib
import json
import subprocess
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
paths = subprocess.check_output(
    [
        "rg",
        "--files",
        "--hidden",
        "-g",
        "!.git",
        "-g",
        "!reports/**",
        "-g",
        "!docs/p0-b-cmvue-design/**",
        "-g",
        "!examples/warehouse/**",
    ],
    cwd=root,
    text=True,
    encoding="utf-8",
).splitlines()
files = {}
for name in paths:
    p = root / name
    if p.is_file() and not any(
        x
        in {
            ".local",
            ".venv",
            ".tools",
            "node_modules",
            "__pycache__",
            "dist",
            "build",
            ".pytest_cache",
            ".ruff_cache",
            "test-results",
        }
        or x.endswith(".egg-info")
        for x in p.relative_to(root).parts
    ):
        files[p.relative_to(root).as_posix()] = p
out = root / "dist/p1a"
out.mkdir(exist_ok=True)
for p in out.glob("*.whl"):
    files[p.relative_to(root).as_posix()] = p
for p in (root / "examples/system-admin/vendor").glob("*"):
    if p.suffix in {".whl", ".tgz"}:
        files[p.relative_to(root).as_posix()] = p
for p in (root / "packages/cmstack/src/cmstack/templates/vendor").glob("*.tgz"):
    files[p.relative_to(root).as_posix()] = p
files["examples/system-admin/dist/application.tar.gz"] = (
    root / "examples/system-admin/dist/application.tar.gz"
)
archive = out / "cmstack-core-p1a-source.tar.gz"
app_archive = out / "system-admin-source.tar.gz"
app_prefix = "examples/system-admin/"
with tarfile.open(app_archive, "w:gz") as tar:
    for name, p in sorted(files.items()):
        if name.startswith(app_prefix) and "/dist/" not in name:
            tar.add(p, arcname=name.removeprefix(app_prefix), recursive=False)
with tarfile.open(archive, "w:gz") as tar:
    for name, p in sorted(files.items()):
        tar.add(p, arcname=name, recursive=False)
manifest = {
    "archive": archive.relative_to(root).as_posix(),
    "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    "system_admin_source_sha256": hashlib.sha256(app_archive.read_bytes()).hexdigest(),
    "files": {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in sorted(files.items())},
    "excluded": [
        "credentials and local state",
        "Antigravity read-only delivery",
        "historical warehouse application",
        "test databases",
        "node_modules and virtual environments",
    ],
}
(root / "reports/p1a/source-delivery.json").write_text(
    json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
)
print(
    json.dumps(
        {
            "archive": manifest["archive"],
            "files": len(files),
            "bytes": archive.stat().st_size,
            "sha256": manifest["sha256"],
        }
    )
)
