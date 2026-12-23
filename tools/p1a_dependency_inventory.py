"""P1-A installed production dependency inventory; no network or lock changes."""

import argparse
import importlib.metadata as metadata
import json
import re
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
rows = []
notices = []
for d in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
    files = []
    for f in d.files or []:
        if re.search(r"(?:^|/)(?:licen[cs]e|copying|notice)", f.as_posix(), re.I):
            p = Path(d.locate_file(f))
            if p.is_file() and p.stat().st_size < 200000:
                files.append(f.as_posix())
                notices.append(
                    f"\n--- {d.metadata['Name']} {d.version}: {f.as_posix()} ---\n"
                    + p.read_text(encoding="utf-8", errors="replace")
                )
    rows.append(
        {
            "name": d.metadata["Name"],
            "version": d.version,
            "license": d.metadata.get("License-Expression") or d.metadata.get("License"),
            "license_files": files,
            "requires": d.requires or [],
        }
    )
args.output.mkdir(parents=True, exist_ok=True)
(args.output / "runtime-dependencies.json").write_text(
    json.dumps(
        {
            "status": "INVENTORY_ONLY",
            "scope": "Installed independent System Admin Standard-superset environment; no development extras",
            "python": rows,
        },
        indent=2,
    )
    + "\n",
    encoding="utf-8",
)
(args.output / "RUNTIME_THIRD_PARTY_NOTICES.txt").write_text("\n".join(notices), encoding="utf-8")
print("Inventoried", len(rows), "distributions")
