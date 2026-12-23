"""Lightweight development-time checks for coordinated source changes.

This guard only protects operations that call it. Filesystem access by an external
agent or process can bypass every check in this module.
"""

from __future__ import annotations

import difflib
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping


class ChangeGuardError(ValueError):
    """Base error for rejected changes."""


class PathScopeError(ChangeGuardError):
    """Raised when a path falls outside the configured workspace scope."""


class StaleSnapshotError(ChangeGuardError):
    """Raised when a file changed after its snapshot was captured."""


class LockedChangeError(ChangeGuardError):
    """Raised when a patch would modify a locked file or line range."""


@dataclass(frozen=True)
class GuardSnapshot:
    """A stable mapping of workspace-relative paths to SHA-256 hashes.

    A ``None`` hash records that a path did not exist when captured.
    """

    files: Mapping[str, str | None]

    def to_json(self) -> str:
        return json.dumps(dict(sorted(self.files.items())), sort_keys=True, indent=2) + "\n"

    @classmethod
    def from_json(cls, value: str) -> GuardSnapshot:
        files = json.loads(value)
        if not isinstance(files, dict) or any(
            not isinstance(path, str) or (digest is not None and not isinstance(digest, str))
            for path, digest in files.items()
        ):
            raise ValueError("Invalid change guard snapshot")
        return cls(dict(sorted(files.items())))


@dataclass(frozen=True)
class PatchPreview:
    path: str
    old_sha256: str | None
    new_sha256: str
    diff: str


@dataclass(frozen=True, order=True)
class LockRegion:
    path: str
    start_line: int
    end_line: int
    reason: str = ""

    def __post_init__(self):
        if self.start_line < 1 or self.end_line < self.start_line:
            raise ValueError("Lock regions use inclusive, 1-based line numbers")


@dataclass(frozen=True, order=True)
class DriftSignal:
    path: str
    expected_sha256: str | None
    actual_sha256: str | None


@dataclass(frozen=True, order=True)
class DependencyConflict:
    dependency: str
    declarations: tuple[tuple[str, str], ...]


class ChangeGuard:
    """Guard selected text-file changes under a workspace root."""

    def __init__(self, root: str | Path, allowed_paths: Iterable[str | Path]):
        self.root = Path(root).resolve()
        self.allowed_paths = tuple(self._resolve_scope(path) for path in allowed_paths)
        if not self.allowed_paths:
            raise ValueError("At least one allowed path is required")
        self._locked_files: set[str] = set()
        self._locked_regions: set[LockRegion] = set()

    def _resolve_scope(self, path: str | Path) -> Path:
        candidate = Path(path)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            if ".." in candidate.parts:
                raise PathScopeError(f"Path escapes allowed scope: {path}")
            resolved = (self.root / candidate).resolve()
        if not resolved.is_relative_to(self.root):
            raise PathScopeError(f"Path escapes workspace root: {path}")
        return resolved

    def _relative_path(self, path: str | Path) -> str:
        candidate = Path(path)
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            if ".." in candidate.parts:
                raise PathScopeError(f"Path escapes allowed scope: {path}")
            resolved = (self.root / candidate).resolve()
        if not resolved.is_relative_to(self.root) or not any(
            resolved.is_relative_to(scope) for scope in self.allowed_paths
        ):
            raise PathScopeError(f"Path is outside allowed paths: {path}")
        return resolved.relative_to(self.root).as_posix()

    def _file_path(self, relative_path: str) -> Path:
        return self.root / relative_path

    @staticmethod
    def _digest(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    def _read(self, relative_path: str) -> bytes | None:
        path = self._file_path(relative_path)
        if not path.exists():
            return None
        if not path.is_file():
            raise ChangeGuardError(f"Expected a regular file: {relative_path}")
        return path.read_bytes()

    def capture(self, paths: Iterable[str | Path]) -> GuardSnapshot:
        """Capture hashes for selected allowed files, including missing paths."""
        captured = {}
        for path in paths:
            relative_path = self._relative_path(path)
            content = self._read(relative_path)
            captured[relative_path] = self._digest(content) if content is not None else None
        return GuardSnapshot(dict(sorted(captured.items())))

    def lock_file(self, path: str | Path) -> None:
        """Prevent patches from changing a selected allowed file."""
        self._locked_files.add(self._relative_path(path))

    def lock_region(
        self, path: str | Path, start_line: int, end_line: int, reason: str = ""
    ) -> LockRegion:
        """Prevent patches from changing an inclusive, 1-based line range."""
        region = LockRegion(self._relative_path(path), start_line, end_line, reason)
        self._locked_regions.add(region)
        return region

    def preview_patch(
        self, path: str | Path, new_text: str, snapshot: GuardSnapshot
    ) -> PatchPreview:
        """Create a deterministic unified diff after checking freshness and locks."""
        relative_path = self._relative_path(path)
        if relative_path not in snapshot.files:
            raise StaleSnapshotError(f"No snapshot hash recorded for {relative_path}")
        old_bytes = self._read(relative_path)
        old_hash = self._digest(old_bytes) if old_bytes is not None else None
        expected_hash = snapshot.files[relative_path]
        if old_hash != expected_hash:
            raise StaleSnapshotError(f"File changed since snapshot: {relative_path}")
        try:
            old_text = old_bytes.decode("utf-8") if old_bytes is not None else ""
        except UnicodeDecodeError as error:
            raise ChangeGuardError(f"Text patch requires UTF-8: {relative_path}") from error
        if not isinstance(new_text, str):
            raise TypeError("Patch content must be text")
        new_bytes = new_text.encode("utf-8")
        if old_text != new_text:
            self._check_locks(relative_path, old_text, new_text)
        diff_lines = difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{relative_path}",
            tofile=f"b/{relative_path}",
            lineterm="\n",
        )
        diff = "".join(diff_lines)
        return PatchPreview(relative_path, old_hash, self._digest(new_bytes), diff)

    def apply_patch(self, preview: PatchPreview, new_text: str, snapshot: GuardSnapshot) -> None:
        """Apply a preview only while its captured source hash remains current."""
        current = self.preview_patch(preview.path, new_text, snapshot)
        if current != preview:
            raise StaleSnapshotError(f"Patch preview no longer matches: {preview.path}")
        target = self._file_path(preview.path)
        if not target.parent.is_dir():
            raise ChangeGuardError(f"Parent directory does not exist: {target.parent}")
        target.write_text(new_text, encoding="utf-8", newline="")

    def contract_drift(
        self, snapshot: GuardSnapshot, paths: Iterable[str | Path] | None = None
    ) -> list[DriftSignal]:
        """Report changed or missing files treated as contract baselines."""
        selected = sorted(
            {self._relative_path(path) for path in (snapshot.files if paths is None else paths)}
        )
        signals = []
        for relative_path in selected:
            if relative_path not in snapshot.files:
                raise StaleSnapshotError(f"No snapshot hash recorded for {relative_path}")
            content = self._read(relative_path)
            actual_hash = self._digest(content) if content is not None else None
            expected_hash = snapshot.files[relative_path]
            if actual_hash != expected_hash:
                signals.append(DriftSignal(relative_path, expected_hash, actual_hash))
        return signals

    @staticmethod
    def dependency_conflicts(
        proposals: Mapping[str, Mapping[str, str]],
    ) -> list[DependencyConflict]:
        """Report dependencies with differing declarations across named proposals."""
        declarations: dict[str, list[tuple[str, str]]] = {}
        for proposal, dependencies in sorted(proposals.items()):
            for dependency, requirement in sorted(dependencies.items()):
                declarations.setdefault(dependency, []).append((proposal, requirement))
        return [
            DependencyConflict(dependency, tuple(values))
            for dependency, values in sorted(declarations.items())
            if len({requirement for _, requirement in values}) > 1
        ]

    def _check_locks(self, relative_path: str, old_text: str, new_text: str) -> None:
        if relative_path in self._locked_files:
            raise LockedChangeError(f"File is locked: {relative_path}")
        regions = sorted(region for region in self._locked_regions if region.path == relative_path)
        if not regions:
            return
        old_lines = old_text.splitlines()
        new_lines = new_text.splitlines()
        matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
        for tag, start, end, new_start, new_end in matcher.get_opcodes():
            if tag == "equal":
                continue
            for region in regions:
                # Insertions are located at a boundary between old lines. Treat
                # either edge of a locked range as protected as well.
                if start == end:
                    affected = region.start_line - 1 <= start <= region.end_line
                else:
                    affected = start < region.end_line and end > region.start_line - 1
                # Persisted locks are line-based. Do not let edits above a lock
                # silently move the protected content away from its stored range.
                shifted = end < region.start_line and end - start != new_end - new_start
                if affected or shifted:
                    suffix = f" ({region.reason})" if region.reason else ""
                    raise LockedChangeError(
                        f"Patch changes locked lines {region.start_line}-{region.end_line}"
                        f" in {relative_path}{suffix}"
                    )
