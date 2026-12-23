"""Collect P1-A public evidence, excluding credentials, databases and certificates."""

import hashlib
import json
import tarfile
from pathlib import Path

root = Path.cwd()
folder = root / "reports/p1a"
files = {}
for p in folder.rglob("*"):
    if p.is_file() and p.suffix in {".json", ".xml", ".log", ".txt"} and "private" not in p.name:
        files[p.relative_to(root).as_posix()] = p
for report in list(folder.rglob("l[12]-*.json")):
    value = json.loads(report.read_text())
    if not value.get("artifacts"):
        continue
    directory = Path(value["artifacts"])
    if not directory.resolve().is_relative_to((root / ".local/bench").resolve()):
        raise ValueError("Unexpected benchmark directory")
    for p in directory.rglob("*"):
        if p.is_file() and (
            p.name
            in {
                "idle_before.jsonl",
                "idle_after.jsonl",
                "load.jsonl",
                "k6-0.log",
                "nginx-error.log",
            }
            or p.name == "k6-0.json"
        ):
            if p.name == "k6-0.json":
                content = json.loads(p.read_text())
                if "setup_data" in content:
                    raise ValueError("Unsanitized k6 setup data")
            report_path = report.relative_to(folder).with_suffix("").as_posix()
            files["reports/p1a/raw/" + report_path + "/" + p.relative_to(directory).as_posix()] = p
with tarfile.open(root / "p1a-public-evidence.tar.gz", "w:gz") as archive:
    for name, p in sorted(files.items()):
        archive.add(p, arcname=name, recursive=False)
print(
    json.dumps(
        {
            "files": len(files),
            "sha256": hashlib.sha256(
                (root / "p1a-public-evidence.tar.gz").read_bytes()
            ).hexdigest(),
        }
    )
)
