"""Package P1-B sources for the authorized isolated Ubuntu test workspace."""

import os
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = {".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache",
           ".local", ".tools", ".git", "dist", "build", "coverage", ".mypy_cache"}


def files(source):
    if source.is_file():
        yield source
        return
    for directory, directories, names in os.walk(source):
        directories[:] = sorted(d for d in directories if d not in EXCLUDE and not d.endswith(".egg-info"))
        for name in sorted(names):
            yield Path(directory) / name


def main():
    target = ROOT / "dist/p1b/cmstack-p1b-source.tar.gz"
    target.parent.mkdir(parents=True, exist_ok=True)
    sources = ["pyproject.toml", "cmstack.toml", "PROJECT_MAP.md", "AGENTS.md",
               "LICENSE", "README.md", "requirements-lite.lock", "requirements-standard.lock",
               "docs/P1-B-AUTOMATION.md", "docs/DEPENDENCIES.md",
               "pnpm-lock.yaml", "pnpm-workspace.yaml", "package.json", "tsconfig.base.json",
               "packages", "tools", "tests", "contracts", "apps/reference", "examples/automation-studio"]
    with tarfile.open(target, "w:gz") as archive:
        for name in sources:
            source = ROOT / name
            if not source.exists():
                continue
            for path in files(source):
                relative = path.relative_to(ROOT)
                if (not path.is_file() or set(relative.parts) & EXCLUDE
                        or any(part.endswith(".egg-info") for part in relative.parts)
                        or path.suffix in {".pyc", ".db", ".sqlite", ".log"}
                        or path.name.startswith(".env")):
                    continue
                archive.add(path, arcname=relative.as_posix(), recursive=False)
    print(target, target.stat().st_size)


if __name__ == "__main__":
    main()
