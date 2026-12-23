"""Compatibility entry point for the installed ``cmstack ai lab`` commands."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages/cmstack/src"))

from cmstack.cli import main as cli_main
from cmstack.efficiency_lab import (
    _UNSET,
    TASKS_DIR,
    context_inventory,
    finish_record,
    git_snapshot,
    load_task,
    stable_json,
    start_record,
    utc_now,
    write_record,
)

__all__ = [
    "TASKS_DIR", "_UNSET", "context_inventory", "finish_record", "git_snapshot", "load_task",
    "main", "stable_json", "start_record", "utc_now", "write_record",
]


def main(argv: list[str] | None = None) -> int:
    original = sys.argv
    try:
        sys.argv = [original[0], "ai", "lab", *(original[1:] if argv is None else argv)]
        return cli_main()
    finally:
        sys.argv = original


if __name__ == "__main__":
    raise SystemExit(main())
