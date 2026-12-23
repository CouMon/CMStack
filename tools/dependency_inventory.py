"""Inventory installed dependencies and local license texts. Not a legal/security clearance."""

import argparse
import importlib.metadata as metadata
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output-dir", type=Path, default=root / "reports")
parser.add_argument("--npm-root", type=Path, default=root)
parser.add_argument("--scope", default="This development installation; Linux/production wheels require their own inventory")
args = parser.parse_args()
python = []
notices = []
for distribution in metadata.distributions():
    name = distribution.metadata.get("Name", "unknown")
    expression = distribution.metadata.get("License-Expression") or distribution.metadata.get(
        "License"
    )
    classifiers = [
        x for x in distribution.metadata.get_all("Classifier", []) if x.startswith("License ::")
    ]
    texts = []
    for f in distribution.files or []:
        if re.search(r"(?:^|/)(?:licen[cs]e|copying|notice)", str(f), re.I):
            path = Path(distribution.locate_file(f))
            if path.is_file() and path.stat().st_size < 200000:
                texts.append((str(f), path.read_text(encoding="utf-8", errors="replace")))
    python.append(
        {
            "name": name,
            "version": distribution.version,
            "license": expression,
            "classifiers": classifiers,
            "license_files": [p for p, _ in texts],
        }
    )
    for file, body in texts:
        notices.append(f"\n----- Python {name} {distribution.version}: {file} -----\n{body}\n")
javascript = []
seen = set()
store = args.npm_root / "node_modules/.pnpm"
for package in store.glob("*/node_modules/*"):
    candidates = (
        list(package.iterdir()) if package.name.startswith("@") and package.is_dir() else [package]
    )
    for candidate in candidates:
        manifest = candidate / "package.json"
        if not manifest.exists():
            continue
        data = json.loads(manifest.read_text(encoding="utf-8"))
        identity = (data.get("name"), data.get("version"))
        if identity in seen:
            continue
        seen.add(identity)
        license_files = []
        for file in candidate.iterdir():
            if file.is_file() and re.match(r"^(license|licence|copying|notice)", file.name, re.I):
                license_files.append(file.name)
                notices.append(
                    f"\n----- npm {identity[0]} {identity[1]}: {file.name} -----\n{file.read_text(encoding='utf-8', errors='replace')}\n"
                )
        javascript.append(
            {
                "name": identity[0],
                "version": identity[1],
                "license": data.get("license"),
                "license_files": license_files,
            }
        )
target = args.output_dir
target.mkdir(parents=True, exist_ok=True)
(target / "dependency-inventory.json").write_text(
    json.dumps(
        {
            "status": "INVENTORY_ONLY",
            "python": python,
            "npm": javascript,
            "scope": args.scope,
        },
        indent=2,
    ),
    encoding="utf-8",
)
(target / "THIRD_PARTY_NOTICES.txt").write_text(
    "Installed dependency license texts. Each dependency retains its license.\n" + "".join(notices),
    encoding="utf-8",
)
print(f"Inventoried {len(python)} Python distributions and {len(javascript)} npm packages")
