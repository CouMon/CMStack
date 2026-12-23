"""Install only locked runtime wheels locally; no OS packages or services changed."""

import argparse
import json
import platform
import subprocess
import sys
import venv
from pathlib import Path

from tools.certify.verify import verify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--profile", choices=["lite", "standard", "both"], default="both")
    args = parser.parse_args()
    root = args.root.resolve()
    verify(root)
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("This offline bundle targets Linux x86_64/glibc")
    if sys.version_info[:2] != (3, 13):
        parser.error("Run with Python 3.13, not the host's default Python")
    import sqlite3

    version = sqlite3.sqlite_version_info
    fixed = (
        version >= (3, 51, 3)
        or (3, 50, 7) <= version < (3, 51, 0)
        or (3, 44, 6) <= version < (3, 45, 0)
    )
    if not fixed:
        parser.error(
            "Python's linked SQLite lacks the WAL fix; provide a patched Python 3.13 build"
        )
    profiles = ["lite", "standard"] if args.profile == "both" else [args.profile]
    for profile in profiles:
        target = root / "venvs" / profile
        if target.exists():
            parser.error(f"Runtime already exists: {target}; do not overwrite a measured runtime")
        venv.EnvBuilder(with_pip=True).create(target)
        executable = target / "bin/python"
        cmd = [
            str(executable),
            "-m",
            "pip",
            "install",
            "--no-index",
            "--find-links",
            str(root / "wheelhouse"),
            "--only-binary=:all:",
            "--require-hashes",
            "-r",
            str(root / "runtime" / f"requirements-{profile}.lock"),
        ]
        subprocess.run(cmd, check=True)
        subprocess.run(
            [
                str(executable),
                "-m",
                "pip",
                "install",
                "--no-index",
                "--no-deps",
                *map(str, sorted((root / "runtime/wheels").glob("*.whl"))),
            ],
            check=True,
        )
        audit = json.loads(
            subprocess.check_output(
                [
                    str(executable),
                    str(root / "tools/certify/runtime_audit.py"),
                    profile,
                    str(root / "runtime"),
                ],
                text=True,
            )
        )
        if audit["status"] != "PASS" or not audit["python_313"] or not audit["sqlite_wal_fixed"]:
            raise SystemExit(json.dumps(audit))
        (target / "runtime-audit.json").write_text(json.dumps(audit, indent=2))
    print("Runtime environments installed. No application services have been started.")


if __name__ == "__main__":
    main()
