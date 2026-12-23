"""Assemble a Node-free runtime bundle from previously built wheels and static files."""

import hashlib
import json
import tarfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
files = []
for relative in (
    "cmstack.toml",
    "alembic.ini",
    "requirements-lite.lock",
    "requirements-standard.lock",
    "LICENSE",
):
    files.append((root / relative, relative))
for folder in ("apps/reference/migrations", "apps/reference/web/dist"):
    for path in (root / folder).rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            files.append((path, path.relative_to(root).as_posix()))
wheels = list((root / "dist/python").glob("*.whl"))
if len(wheels) != 2 or not (root / "apps/reference/web/dist/index.html").exists():
    raise SystemExit("Build both Python wheels and static frontend first")
for path in wheels:
    files.append((path, "wheels/" + path.name))
manifest = {
    "format": 1,
    "node_required_at_runtime": False,
    "files": [
        {"path": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path, name in files
    ],
}
(root / "dist").mkdir(exist_ok=True)
manifest_path = root / "dist/release-manifest.json"
manifest_path.write_text(json.dumps(manifest, indent=2))
target = root / "dist/cmstack-reference-0.1.0.tar.gz"
with tarfile.open(target, "w:gz") as archive:
    for path, name in files:
        archive.add(path, arcname=name)
    archive.add(manifest_path, arcname="release-manifest.json")
print(f"Runtime bundle: {target}; {target.stat().st_size} bytes")
