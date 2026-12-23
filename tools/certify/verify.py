"""Verify every member of an extracted certification bundle against its manifest."""

import hashlib
import json
from pathlib import Path


def verify(root, runtime_only=False):
    root = Path(root).resolve()
    manifest = json.loads((root / "bundle-manifest.json").read_text())
    for item in manifest["files"]:
        if runtime_only and not item["path"].startswith("runtime/"):
            continue
        path = (root / item["path"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"Missing/unsafe bundle member: {item['path']}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != item["sha256"]:
            raise ValueError(f"Bundle member changed: {item['path']}")
    return manifest


if __name__ == "__main__":
    import sys

    manifest = verify(
        sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[2],
        "--runtime-only" in sys.argv,
    )
    print(f"Verified {len(manifest['files'])} bundle members")
