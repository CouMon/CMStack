"""Regenerate the official catalog from wheel bundle manifests."""

import argparse
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
entries = []
for bundle in sorted(
    (root / "packages/modules").glob("*/src/cmstack_official/*/cmstack-module.json")
):
    value = json.loads(bundle.read_text(encoding="utf-8"))
    manifest = value["manifest"]
    entries.append(
        {
            "distribution": "cmstack-module-" + manifest["id"],
            "license": "MIT",
            "manifest": manifest,
            "bundle": bundle.relative_to(root).as_posix(),
        }
    )
content = json.dumps({"schema_version": 1, "modules": entries}, indent=2) + "\n"
target = root / "packages/modules/catalog.json"
parser = argparse.ArgumentParser()
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
if args.check:
    if target.read_text(encoding="utf-8") != content:
        raise SystemExit("Official catalog drift")
else:
    target.write_text(content, encoding="utf-8")
print(f"Official catalog: {len(entries)} modules")
