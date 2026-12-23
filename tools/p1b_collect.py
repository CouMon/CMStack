"""Collect P1-B verification evidence without runtime credentials or database files."""

import hashlib
import json
import tarfile
from pathlib import Path


def main():
    root = Path.cwd()
    folders = [root / "reports/p1b", *sorted((root / "reports").glob("p1b-attempt-*"))]
    files = {}
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix in {".json", ".xml", ".log", ".txt"} and "private" not in path.name:
                files[path.relative_to(root).as_posix()] = path
        for report in folder.glob("l[12]-*.json"):
            value = json.loads(report.read_text())
            if not isinstance(value, dict) or not value.get("artifacts"):
                continue
            directory = Path(value["artifacts"])
            if not directory.resolve().is_relative_to((root / ".local/bench").resolve()):
                raise ValueError("Unexpected benchmark artifact directory")
            for path in directory.rglob("*"):
                if not path.is_file() or path.name not in {
                    "idle_before.jsonl", "idle_after.jsonl", "load.jsonl",
                    "k6-0.json", "k6-0.log", "nginx-error.log",
                }:
                    continue
                if path.name == "k6-0.json" and "setup_data" in json.loads(path.read_text()):
                    raise ValueError("Unsanitized k6 setup data")
                destination = folder.relative_to(root) / "raw" / report.stem / path.relative_to(directory)
                files[destination.as_posix()] = path
    target = root / "p1b-public-evidence.tar.gz"
    with tarfile.open(target, "w:gz") as archive:
        for name, path in sorted(files.items()):
            archive.add(path, arcname=name, recursive=False)
    print(json.dumps({"files": len(files), "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}))


if __name__ == "__main__":
    main()
