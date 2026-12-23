"""Read-only, local before/after checks. Keep the original baseline with the reviewer."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path, PureWindowsPath
from typing import Annotated, Any, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .context_engine import _allowed_directory, _allowed_file, _linked
from .design_bridge import _accepted_regions, _config, _read_text, design_directory

_Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Lock(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    path: str
    start_line: int | None
    end_line: int | None
    sha256: _Digest


class _Baseline(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: int = Field(ge=1, le=1)
    allowed_paths: list[str] = Field(min_length=1)
    files: dict[str, _Digest]
    contracts: dict[str, _Digest | None]
    locks: list[_Lock]
    regions_path: str
    regions_sha256: _Digest | None


def _relative(value: Any, *, scope: bool = False) -> str:
    if not isinstance(value, str) or not value.strip() or PureWindowsPath(value).anchor:
        raise ValueError("Expected a relative task path")
    path = Path(value.replace("\\", "/"))
    if not path.parts and not scope:
        raise ValueError("Expected a file path")
    # Review source in custom top-level directories and root files as well as
    # the context index's named roots. Preserve its private and cache exclusions.
    parent = "src"
    for index, part in enumerate(path.parts):
        name = part.casefold()
        if ":" in part or part.endswith((".", " ")) or any(ord(c) < 32 for c in part):
            raise ValueError("Invalid task path")
        directory = _allowed_directory(name, parent)
        file = _allowed_file(name, parent)
        if index < len(path.parts) - 1:
            valid = directory
        else:
            valid = file or (scope and directory and not Path(name).suffix)
        if not valid:
            raise ValueError("Private, excluded or unsupported task path")
        parent = name
    return path.as_posix()


def _checked(root: Path, path: str) -> Path:
    current = root
    for part in Path(path).parts:
        current /= part
        try:
            if _linked(current.lstat()):
                raise ValueError("Task paths cannot use links")
        except FileNotFoundError:
            break
    return root / path


def _paths(root: Path, values: Any, *, scope: bool = False) -> list[str]:
    if not isinstance(values, list) or (scope and not values):
        raise ValueError("Expected a list of paths and at least one allowed path")
    paths = sorted({_relative(item, scope=scope) for item in values})
    for path in paths:
        if _checked(root, path).is_dir() and not scope:
            raise ValueError("Expected a contract file")
    return paths


def _sources(root: Path) -> dict[str, str]:
    # Never write an index or infer unchanged content from timestamps or size.
    files = {}
    pending = [root]
    while pending:
        directory = pending.pop()
        parent = directory.name.casefold() if directory != root else "src"
        with os.scandir(directory) as entries:
            for entry in entries:
                name = entry.name.casefold()
                if entry.is_dir(follow_symlinks=False):
                    if _allowed_directory(name, parent) and not _linked(
                        entry.stat(follow_symlinks=False)
                    ):
                        pending.append(Path(entry.path))
                    continue
                if not _allowed_file(name, parent):
                    continue
                info = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or _linked(info):
                    continue
                path = Path(entry.path)
                key = path.relative_to(root).as_posix()
                if _relative(key) != key:
                    raise ValueError("Invalid source path")
                with path.open("rb") as stream:
                    files[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(sorted(files.items()))


def _regions_path(root: Path) -> str:
    target = design_directory(root) / "accepted-regions.json"
    path = _relative(target.relative_to(root).as_posix())
    _checked(root, path)
    return path


def _lock_digest(root: Path, files: dict, path: str, start: int | None, end: int | None):
    if start is None and end is None:
        return files.get(path)
    if type(start) is not int or type(end) is not int or not 1 <= start <= end:
        raise ValueError("Invalid accepted line range")
    if path not in files:
        return None
    try:
        lines = _read_text(_checked(root, path)).splitlines(keepends=True)
    except ValueError:
        return None  # No longer readable as an accepted design source.
    if len(lines) < end:
        return None
    return hashlib.sha256("".join(lines[start - 1 : end]).encode()).hexdigest()


def task_start(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    """Capture source, contract and accepted region hashes without writing to disk."""
    repo = Path(root).resolve(strict=True)
    allowed = _paths(repo, args.get("allowed_paths"), scope=True)
    contracts = args.get("contracts")
    if contracts is None:
        config = _config(repo).get("contracts", {})
        if not isinstance(config, dict):
            raise ValueError("Invalid contract configuration")
        contracts = [
            config.get("openapi", "contracts/openapi.json"),
            config.get("typescript", "web/src/generated/schema.d.ts"),
        ]
    contracts = _paths(repo, contracts)
    regions_path = _regions_path(repo)
    files = _sources(repo)
    locks = []
    if regions_path in files:
        records = _accepted_regions(json.loads(_read_text(repo / regions_path)))
        for record in records:
            path = _relative(record.get("path"))
            start, end = record.get("start_line"), record.get("end_line")
            digest = _lock_digest(repo, files, path, start, end)
            if digest is None:
                raise ValueError("Missing or invalid accepted source")
            locks.append(_Lock(path=path, start_line=start, end_line=end, sha256=digest))
    return _Baseline(
        schema_version=1,
        allowed_paths=allowed,
        files=files,
        contracts={path: files.get(path) for path in contracts},
        locks=locks,
        regions_path=regions_path,
        regions_sha256=files.get(regions_path),
    ).model_dump(mode="json")


def task_review(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    """Compare a trusted task baseline with current local files, including external edits."""
    try:
        before = _Baseline.model_validate(args.get("baseline"))
    except ValidationError:
        raise ValueError("Invalid task baseline") from None
    repo = Path(root).resolve(strict=True)
    allowed = _paths(repo, before.allowed_paths, scope=True)
    for path in before.files:
        if _relative(path) != path:
            raise ValueError("Invalid task baseline path")
    for path, digest in before.contracts.items():
        if _relative(path) != path or before.files.get(path) != digest:
            raise ValueError("Invalid task contract baseline")
    if (
        _relative(before.regions_path) != before.regions_path
        or before.files.get(before.regions_path) != before.regions_sha256
    ):
        raise ValueError("Invalid accepted regions baseline")
    files = _sources(repo)
    old = before.files
    added = sorted(files.keys() - old.keys())
    removed = sorted(old.keys() - files.keys())
    modified = sorted(path for path in old.keys() & files.keys() if old[path] != files[path])
    changed = sorted(added + removed + modified)
    outside = [path for path in changed if not any(Path(path).is_relative_to(p) for p in allowed)]
    definitions = (
        _regions_path(repo) != before.regions_path
        or files.get(before.regions_path) != before.regions_sha256
    )
    changed_locks = set()
    # Always use the original ranges, even if someone removed the lock registry.
    for lock in before.locks:
        path = _relative(lock.path)
        if path != lock.path or path not in old:
            raise ValueError("Invalid accepted source baseline")
        if _lock_digest(repo, files, path, lock.start_line, lock.end_line) != lock.sha256:
            changed_locks.add(path)
    return {
        "schema_version": 1,
        "status": "FAIL" if outside or definitions or changed_locks else "PASS",
        "added": added,
        "removed": removed,
        "modified": modified,
        "changed_paths": changed,
        "out_of_scope": outside,
        "changed_contracts": sorted(
            p for p in before.contracts if files.get(p) != before.contracts[p]
        ),
        "changed_locks": sorted(changed_locks),
        "lock_definitions_changed": definitions,
    }
