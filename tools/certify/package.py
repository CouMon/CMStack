"""Build an independent Linux certification archive from accepted artifacts."""

import argparse
import gzip
import hashlib
import io
import json
import re
import tarfile
import zipfile
from pathlib import Path

from tools.certify.source_review import verify_source_review

ROOT = Path(__file__).resolve().parents[2]
NAME = "cmstack-linux-certification-r1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def runtime_sources(wheels):
    modules = {}
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            for member in archive.namelist():
                package, _, name = member.partition("/")
                if package in {"cmstack", "reference"} and name.endswith(".py"):
                    content = archive.read(member)
                    source = (
                        ROOT
                        / (
                            "packages/cmstack/src/cmstack"
                            if package == "cmstack"
                            else "apps/reference/api/src/reference"
                        )
                        / name
                    )
                    if content != source.read_bytes():
                        raise ValueError("Wheel/source mismatch: " + member)
                    modules.setdefault(package, {})[name] = digest(content)
    if set(modules) != {"cmstack", "reference"}:
        raise ValueError("Both actual application wheels required")
    return modules


def wheel_closure(wheelhouse):
    versions, current = {}, None
    for line in (ROOT / "requirements-standard.lock").read_text().splitlines():
        match = re.match(r"([a-zA-Z0-9_.-]+)==([^\s;\\]+)", line)
        if match:
            current = match[1].lower().replace("_", "-")
            versions[current] = {"version": match[2], "hashes": set()}
        if current:
            versions[current]["hashes"].update(re.findall(r"sha256:([0-9a-f]{64})", line))
    found, result = set(), []
    for wheel in sorted(Path(wheelhouse).glob("*.whl")):
        name, version, *_ = wheel.name.split("-")
        name = name.lower().replace("_", "-")
        if name in found or name not in versions or version != versions[name]["version"]:
            raise ValueError("Unexpected/duplicate wheel: " + wheel.name)
        checksum = digest(wheel.read_bytes())
        if checksum not in versions[name]["hashes"]:
            raise ValueError("Wheel not in hash lock: " + wheel.name)
        if not wheel.name.endswith("none-any.whl") and not (
            "x86_64" in wheel.name
            and "manylinux" in wheel.name
            and ("cp313-cp313" in wheel.name or "-abi3-" in wheel.name)
        ):
            raise ValueError("Unsupported Linux CPython 3.13 wheel: " + wheel.name)
        found.add(name)
        result.append({"path": wheel.name, "sha256": checksum, "bytes": wheel.stat().st_size})
    if set(versions) != found:
        raise ValueError("Missing locked wheels: " + str(sorted(set(versions) - found)))
    return result


def build(source_review=None):
    entries = {}

    def add(source, name):
        path = ROOT / source
        if not path.is_file():
            raise ValueError("Missing build input: " + str(path))
        entries[name] = path.read_bytes()

    verification = verify_source_review(
        ROOT, ROOT / "reports/r1/p0b-source-baseline.json", source_review
    )
    review_evidence = []
    if source_review is not None:
        add(source_review, "provenance/runtime-change-review.json")
        review = json.loads((ROOT / source_review).read_text(encoding="utf-8"))
        for index, item in enumerate(review["evidence"]):
            name = f"provenance/review-evidence/{index:02}-{Path(item['path']).name}"
            add(item["path"], name)
            review_evidence.append({"source_path": item["path"], "archive_path": name,
                                    "sha256": item["sha256"]})
    for name in (
        "cmstack.toml",
        "alembic.ini",
        "requirements-lite.lock",
        "requirements-standard.lock",
        "LICENSE",
    ):
        add(name, "runtime/" + name)
    for directory in ("apps/reference/migrations", "apps/reference/web/dist"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                add(path, "runtime/" + path.relative_to(ROOT).as_posix())
    if not (ROOT / "apps/reference/web/dist/index.html").is_file():
        raise ValueError("Actual static build missing")
    wheels = sorted((ROOT / "dist/python").glob("*.whl"))
    if len(wheels) != 2:
        raise ValueError("Expected exactly two built Python distributions")
    entries["runtime/audit-sources.json"] = json.dumps(
        runtime_sources(wheels), sort_keys=True, indent=2
    ).encode()
    for wheel in wheels:
        add(wheel, "runtime/wheels/" + wheel.name)
    closure = wheel_closure(ROOT / "dist/certification-wheelhouse")
    for item in closure:
        add("dist/certification-wheelhouse/" + item["path"], "wheelhouse/" + item["path"])
    for path in sorted((ROOT / "tools/certify").glob("*")):
        if path.is_file() and path.suffix in {".py", ".js"}:
            add(path, "tools/certify/" + path.name)
    for path in sorted((ROOT / "tools/certify/examples").glob("*")):
        if path.is_file():
            add(path, "examples/" + path.name)
    for path in sorted((ROOT / "tools/certify/scripts").glob("*.sh")):
        add(path, "scripts/" + path.name)
    add("docs/LINUX-CERTIFICATION-R1.md", "README.md")
    for name in ("uv.lock", "pnpm-lock.yaml"):
        add(name, "provenance/" + name)
    add("reports/r1/p0b-source-baseline.json", "provenance/p0b-source-baseline.json")
    add("reports/r1/p0b-verdict-baseline.json", "provenance/p0b-verdict-baseline.json")
    checksums = (ROOT / "dist/certification-tools/k6-v1.0.0-checksums.txt").read_text()
    k6 = ROOT / "dist/certification-tools/k6-v1.0.0-linux-amd64.tar.gz"
    if not any(
        line.split()[0] == digest(k6.read_bytes()) and line.split()[-1].lstrip("*") == k6.name
        for line in checksums.splitlines()
    ):
        raise ValueError("Official k6 checksum mismatch")
    add(k6, "load-tools/" + k6.name)
    add("dist/certification-tools/k6-v1.0.0-checksums.txt", "load-tools/k6-v1.0.0-checksums.txt")
    add("dist/certification-tools/k6-LICENSE.md", "load-tools/k6-LICENSE.md")
    entries["load-tools/provenance.json"] = json.dumps(
        {
            "version": "1.0.0",
            "license": "AGPL-3.0",
            "source": "https://github.com/grafana/k6/tree/v1.0.0",
            "release": "https://github.com/grafana/k6/releases/tag/v1.0.0",
            "placement": "External generator ONLY, never a production service",
        },
        indent=2,
    ).encode()
    manifest = {
        "format": 1,
        "target": "Linux x86_64, glibc >=2.28, CPython 3.13",
        "certification_status": "NOT_RUN",
        "requires_system": [
            "systemd",
            "cgroup v2",
            "tracefs instances and process/cgroup lifecycle events (test equipment only)",
            "Python 3.13 with fixed SQLite",
            "Nginx",
            "PostgreSQL 18 (Standard)",
        ],
        "node_required_at_runtime": False,
        "source_baseline": verification,
        "review_evidence": review_evidence,
        "wheel_closure": closure,
        "files": [
            {"path": name, "bytes": len(data), "sha256": digest(data)}
            for name, data in sorted(entries.items())
        ],
    }
    entries["bundle-manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode()
    target = ROOT / "dist" / (NAME + ".tar.gz")
    with (
        target.open("wb") as out,
        gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as compressed,
    ):
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for name, data in sorted(entries.items()):
                info = tarfile.TarInfo(NAME + "/" + name)
                info.size, info.mtime, info.uid, info.gid = len(data), 0, 0, 0
                info.mode = 0o755 if name.endswith(".sh") else 0o644
                archive.addfile(info, io.BytesIO(data))
    result = {
        "path": str(target),
        "bytes": target.stat().st_size,
        "sha256": digest(target.read_bytes()),
        "members": len(entries),
        "baseline_files_verified": verification["unchanged_files"],
        "reviewed_source_changes": verification["reviewed_changes"],
        "source_review_path": verification["review_path"],
        "manifest_sha256": digest(entries["bundle-manifest.json"]),
    }
    (ROOT / "dist" / (NAME + ".sha256")).write_text(result["sha256"] + "  " + target.name + "\n")
    (ROOT / "reports/r1/bundle.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-review", type=Path)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.source_review), indent=2))
