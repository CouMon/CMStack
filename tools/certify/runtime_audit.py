"""Runs inside a production-only venv; JSON output contains no secrets."""

import hashlib
import importlib.metadata as metadata
import json
import re
import sqlite3
import sys
from pathlib import Path


def lock_versions(path):
    versions = {}
    for line in Path(path).read_text().splitlines():
        match = re.match(r"([a-zA-Z0-9_.-]+)==([^\s;\\]+)", line)
        if match and not ("sys_platform == 'win32'" in line and sys.platform != "win32"):
            versions[match[1].lower().replace("_", "-")] = match[2]
    return versions


def audit(profile, runtime):
    from cmstack.database import sqlite_wal_fixed

    runtime = Path(runtime)
    expected = lock_versions(runtime / f"requirements-{profile}.lock")
    expected.update({"cmstack": "0.1.0", "cmstack-reference": "0.1.0"})
    found = {
        d.metadata["Name"].lower().replace("_", "-"): d.version for d in metadata.distributions()
    }
    # pip is packaging support, never a resident service; no other developer packages allowed.
    extra = sorted(set(found) - set(expected) - {"pip"})
    missing = sorted(set(expected) - set(found))
    mismatch = {
        name: [expected[name], found[name]]
        for name in expected.keys() & found.keys()
        if expected[name] != found[name]
    }
    modules = {}
    for name in ("cmstack", "reference"):
        module = __import__(name)
        package_root = Path(module.__file__).parent
        modules[name] = {
            p.relative_to(package_root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in package_root.rglob("*.py")
        }
    sources_match = modules == json.loads((runtime / "audit-sources.json").read_text())
    return {
        "status": "PASS" if not (extra or missing or mismatch) and sources_match else "FAIL",
        "wheel_sources_match": sources_match,
        "python": sys.version,
        "python_313": sys.version_info[:2] == (3, 13),
        "sqlite": sqlite3.sqlite_version,
        "sqlite_wal_fixed": sqlite_wal_fixed(),
        "extra_packages": extra,
        "missing_packages": missing,
        "version_mismatch": mismatch,
        "installed": found,
        "module_sha256": modules,
        "executable": sys.executable,
        "prefix": sys.prefix,
    }


if __name__ == "__main__":
    print(json.dumps(audit(sys.argv[1], sys.argv[2]), indent=2))
