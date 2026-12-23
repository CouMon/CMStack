"""Build and audit just CMStack Core 0.2.3 offline using the local uv cache."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

if __package__:
    from . import p1c_wheels as audit
else:
    import p1c_wheels as audit

ROOT = Path(__file__).resolve().parents[1]
OLD = "cmstack-0.2.2"
NEW = "cmstack-0.2.3"
TAG = "-py3-none-any.whl"
INIT = "cmstack/__init__.py"
REVIEW = "cmstack/task_review.py"
CLI = "cmstack/cli.py"


def historical_core():
    name = OLD + TAG
    p1b = json.loads((ROOT / "reports/p1b/wheel-content-check.json").read_bytes())[name]
    p1c = json.loads((ROOT / "reports/p1c/wheels.json").read_bytes())["wheels"][name]
    b_hash = audit.sha256(ROOT / "dist/p1b" / name)
    previous = ROOT / "dist/p1c" / name
    c_hash = audit.sha256(previous)
    if b_hash != p1b["sha256"] or b_hash != p1c["p1b_sha256"]:
        raise ValueError("P1-B Core hash differs from historical evidence")
    if c_hash != p1c["sha256"] or b_hash == c_hash:
        raise ValueError("Expected the distinct P1-C Core hash from historical evidence")
    # The P1-B wheel contains historical bytecode. Only P1-C is the payload baseline.
    return audit.verified_files(previous), {"p1b_sha256": b_hash, "p1c_sha256": c_hash}


def split_files(files, dist):
    info = dist + ".dist-info/"
    metadata = {k.removeprefix(info): v for k, v in files.items() if k.startswith(info)}
    package = {k: v for k, v in files.items() if not k.startswith(info)}
    return package, metadata


def compare(before, after):
    old, previous = split_files(before, OLD)
    new, current = split_files(after, NEW)
    if audit.requirements(previous["METADATA"]) != audit.requirements(current["METADATA"]):
        raise ValueError("Core requirements changed")
    # RECORD hashes and filenames change with the distribution version.
    for info in (previous, current):
        del info["RECORD"]
    previous["METADATA"] = previous["METADATA"].replace(b"\nVersion: 0.2.2", b"\nVersion: 0.2.3", 1)
    if current != previous:
        raise ValueError("Core dist-info changed beyond the version and RECORD")
    notices = old[audit.NOTICE].replace(b"CMStack 0.2.2 scaffold", b"CMStack 0.2.3 scaffold", 1)
    notices = notices.replace(
        b"Python cmstack 0.2.2: cmstack-0.2.2.dist-info/",
        b"Python cmstack 0.2.3: cmstack-0.2.3.dist-info/",
        1,
    )
    if not notices.strip() or new.get(audit.NOTICE) != notices:
        raise ValueError("Core third-party notices changed or empty")
    expected = old[INIT].replace(b'__version__ = "0.2.2"', b'__version__ = "0.2.3"', 1)
    if expected == old[INIT] or new.get(INIT) != expected:
        raise ValueError("Expected only the version constant to change in __init__.py")
    if audit.serve_branch(new[CLI]) != audit.serve_branch(old[CLI]):
        raise ValueError("Core CLI serve body changed")
    if REVIEW in old or not new.get(REVIEW, b"").strip():
        raise ValueError("Expected a new task_review.py development module")
    comparison = {}
    for name in sorted(old.keys() | new.keys()):
        category = "development_python" if name == REVIEW else audit.classify(name)
        group = comparison.setdefault(category, {"identical": 0, "changes": {}})
        if old.get(name) == new.get(name):
            group["identical"] += 1
        elif name == INIT:
            group["changes"][name] = "version_only"
        elif category in {"development_python", "templates", "shared_cli"}:
            group["changes"][name] = (
                "added" if name not in old else "removed" if name not in new else "modified"
            )
        else:
            raise ValueError(f"Unexpected Core runtime change in {name}")
    return comparison


def build_core(stage, delivery):
    uv = shutil.which("uv", path=str(Path(sys.executable).parent)) or shutil.which("uv")
    if not uv:
        raise RuntimeError("Install the project's uv development dependency")
    source = Path("packages/cmstack/src")
    stage.mkdir()
    for name in ("pyproject.toml", "LICENSE"):
        shutil.copyfile(ROOT / name, stage / name)
    project = tomllib.loads((stage / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if (project["name"], project["version"]) != ("cmstack", "0.2.3"):
        raise ValueError("Expected CMStack Core 0.2.3 in pyproject.toml")
    shutil.copytree(
        ROOT / source / "cmstack",
        stage / source / "cmstack",
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.pyo", "*.egg-info", "build", "dist"
        ),
    )
    payload = {
        path.relative_to(stage / source).as_posix(): path.read_bytes()
        for path in (stage / source / "cmstack").rglob("*")
        if path.is_file()
    }
    subprocess.run(
        [
            uv,
            "build",
            "--offline",
            "--no-config",
            "--wheel",
            "--no-build-logs",
            "--python",
            sys.executable,
            "--out-dir",
            str(delivery),
        ],
        cwd=stage,
        check=True,
        env={**os.environ, "SOURCE_DATE_EPOCH": "1704067200"},
        stdout=sys.stderr,
    )
    wheel = delivery / (NEW + TAG)
    files = audit.verified_files(wheel)
    package, info = split_files(files, NEW)
    if package != payload:
        raise ValueError("Core wheel package differs from staged source")
    license_text = info["licenses/LICENSE"]
    if not license_text.strip() or license_text != (stage / "LICENSE").read_bytes():
        raise ValueError("Incorrect or empty Core license")
    (delivery / "LICENSE").write_bytes(license_text)
    (delivery / "THIRD_PARTY_NOTICES.txt").write_bytes(package[audit.NOTICE])
    return wheel, files


def build(output):
    output = output.resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(f"Expected new or empty output directory: {output}")
    previous, hashes = historical_core()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="p2a-") as tmp:
        delivery = Path(tmp) / "delivery"
        delivery.mkdir()
        wheel, files = build_core(Path(tmp) / "core", delivery)
        comparison = compare(previous, files)
        details = {
            "sha256": audit.sha256(wheel),
            **hashes,
            "record_verified": len(files),
            "bytecode": 0,
            "requirements_equal": True,
            "metadata_equal_except_version": True,
            "license_equal": True,
        }
        notices = {
            name: audit.sha256(delivery / name) for name in ("LICENSE", "THIRD_PARTY_NOTICES.txt")
        }
        output.mkdir(exist_ok=True)
        if any(output.iterdir()):
            raise ValueError(f"Output directory is no longer empty: {output}")
        for name in (wheel.name, *notices):
            (delivery / name).rename(output / name)
    return {
        "wheels": {wheel.name: details},
        "notices": notices,
        "vs_p1c": comparison,
        "serve_body_ast_equal": True,
        "runtime_equal_except_version": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New or empty wheel directory")
    print(json.dumps(build(parser.parse_args().output), indent=2))
