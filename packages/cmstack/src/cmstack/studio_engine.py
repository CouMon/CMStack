"""Development-only, reviewed Vue single-file component editing engine.

The engine reuses P1-C Change Guard and the existing design bridge. It is never
imported by the application runtime. A local Vite plugin can call this module.
"""

from __future__ import annotations

import ctypes
import difflib
import hashlib
import json
import os
import secrets
import stat
import subprocess
import tempfile
import tomllib
from ctypes import wintypes
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .change_guard import ChangeGuard, GuardSnapshot, PatchPreview
from .context_engine import _redact_secrets
from .design_bridge import (
    _accepted_regions,
    _read_json,
    _safe_repo_path,
    build_design_bridge,
    design_directory,
)

_MAX_SOURCE_BYTES = 1_048_576
_MAX_VERSIONS = 50
_MAX_SOURCE_LIST = 200
_MAX_STATE_BYTES = 8 * 1024 * 1024
_STUDIO_ROOT = Path(__file__).resolve().parents[1] / "cmvue" / "studio"
_RECOVERY_SCHEMA_VERSION = 1
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
# The compiler helper loads Vue's compiler on every request. On Windows this can
# exceed a short timeout when the development host is under build/test load, so
# keep the operation bounded while allowing normal cold-start contention.
_SFC_TIMEOUT_SECONDS = 30


class StudioEngineError(ValueError):
    """A request cannot safely be completed by the development editor."""


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _windows_process_is_alive(pid: int) -> bool | None:
    """Return Windows process liveness, or None when it cannot be determined.

    Access-denied and API failures are deliberately treated as unknown so a
    lock owned by a process that cannot be inspected is never reclaimed.
    """
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
        ]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION,
            False,
            pid,
        )
        if not handle:
            return None
        try:
            exit_code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return None
            return exit_code.value == _STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except (AttributeError, OSError, TypeError):
        return None


def _json_digest(value: Any) -> str:
    return _digest(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8"))


def _redact_context_value(value: Any) -> Any:
    """Apply the project credential redactor recursively to exported AI context."""
    if isinstance(value, str):
        return _redact_secrets(value)
    if isinstance(value, list):
        return [_redact_context_value(item) for item in value]
    if isinstance(value, dict):
        return {
            _redact_secrets(key) if isinstance(key, str) else key: _redact_context_value(item)
            for key, item in value.items()
        }
    return value


class StudioEngine:
    """Locate Vue template elements and apply small, reviewed guarded edits."""

    def __init__(
        self,
        root: str | Path,
        allowed_paths: list[str] | tuple[str, ...],
        *,
        sfc_tool: str | Path | None = None,
        vue_module_root: str | Path | None = None,
        node: str = "node",
    ):
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise StudioEngineError("Workspace directory does not exist")
        if not allowed_paths:
            raise StudioEngineError("At least one allowed application path is required")
        self.allowed_paths = tuple(allowed_paths)
        self.guard = ChangeGuard(self.root, allowed_paths)
        self.node = node
        self.vue_module_root = Path(vue_module_root).resolve() if vue_module_root else None
        self.sfc_tool = Path(sfc_tool).resolve() if sfc_tool else _STUDIO_ROOT / "sfc.mjs"
        if not self.sfc_tool.is_file():
            raise StudioEngineError("Vue SFC helper is unavailable")
        config_path = self.root / "cmstack.toml"
        config = (
            tomllib.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
        )
        self.frontend = config.get("frontend", {}).get("source")
        if not isinstance(self.frontend, str) or not self.frontend:
            raise StudioEngineError("Workspace must declare frontend.source")
        frontend = _safe_repo_path(self.root, self.root / self.frontend)
        if frontend is None or not frontend.is_dir():
            raise StudioEngineError("Declared frontend source is unavailable")
        self.frontend = frontend
        self._state_path = self.root / ".cmstack" / "studio" / "state.json"
        self._locks_path = self.root / ".cmstack" / "studio" / "locks.json"
        self._recovery_path = self.root / ".cmstack" / "studio" / "recovery.json"
        self._recover_pending_write()

    def dispatch(self, action: str, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Handle one JSON-compatible local editor action."""
        options = dict(args or {})
        handlers = {
            "list_sources": self.list_sources,
            "read_source": self.read_source,
            "locate": self.locate,
            "design_context": self.design_context,
            "ai_context": self.ai_context,
            "lock": self.lock,
            "unlock": self.unlock,
            "preview": self.preview,
            "apply": self.apply,
            "versions": self.versions,
            "compare_versions": self.compare_versions,
            "rollback": self.rollback,
            "recovery_status": self.recovery_status,
        }
        handler = handlers.get(action)
        if handler is None:
            raise StudioEngineError("Unknown Studio action")
        return handler(options)

    def list_sources(self, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """List bounded regular Vue files in the frontend and configured edit scopes."""
        del args
        files: set[str] = set()
        for scope in self.allowed_paths:
            scope_path = Path(scope)
            scope_root = (
                scope_path.resolve()
                if scope_path.is_absolute()
                else (self.root / scope_path).resolve()
            )
            if not scope_root.is_relative_to(self.frontend) or not scope_root.is_dir():
                continue
            for candidate in scope_root.rglob("*.vue"):
                if len(files) >= _MAX_SOURCE_LIST:
                    break
                if candidate.is_symlink() or _safe_repo_path(self.root, candidate) is None:
                    continue
                try:
                    relative, _ = self._source_path(candidate.relative_to(self.root).as_posix())
                except StudioEngineError:
                    continue
                files.add(relative)
        return {"sources": sorted(files)[:_MAX_SOURCE_LIST], "truncated": len(files) >= _MAX_SOURCE_LIST}

    def read_source(self, args: Mapping[str, Any]) -> dict[str, Any]:
        """Read one bounded Vue source after applying edit-scope checks."""
        relative, source = self._source_path(args.get("path"))
        content = source.read_bytes()
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StudioEngineError("Vue source must be UTF-8") from exc
        return {"path": relative, "text": text, "sha256": _digest(content)}

    def _source_path(self, value: Any) -> tuple[str, Path]:
        if not isinstance(value, str) or not value:
            raise StudioEngineError("path is required")
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".vue":
            raise StudioEngineError("Expected a workspace-relative Vue source path")
        resolved = _safe_repo_path(self.root, self.root / path)
        if resolved is None or not resolved.is_relative_to(self.frontend):
            raise StudioEngineError("Vue source must be inside the declared frontend")
        if not any(
            resolved.is_relative_to(
                Path(scope).resolve() if Path(scope).is_absolute() else (self.root / scope).resolve()
            )
            for scope in self.allowed_paths
        ):
            raise StudioEngineError("Vue source is outside allowed_paths")
        if not resolved.is_file() or resolved.stat().st_size > _MAX_SOURCE_BYTES:
            raise StudioEngineError("Expected a regular Vue source no larger than 1 MiB")
        return resolved.relative_to(self.root).as_posix(), resolved

    def _run_sfc(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        try:
            completed = subprocess.run(
                [self.node, str(self.sfc_tool), str(self.frontend)],
                input=json.dumps(payload, ensure_ascii=False),
                text=True,
                encoding="utf-8",
                capture_output=True,
                check=False,
                timeout=_SFC_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise StudioEngineError("Vue compiler helper could not complete") from exc
        if completed.returncode:
            raise StudioEngineError("Vue source could not be parsed or edited")
        try:
            result = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise StudioEngineError("Vue compiler helper returned invalid data") from exc
        if not isinstance(result, dict):
            raise StudioEngineError("Vue compiler helper returned invalid data")
        return result

    def locate(self, args: Mapping[str, Any]) -> dict[str, Any]:
        relative, source = self._source_path(args.get("path"))
        result = self._run_sfc(
            {
                "action": "locate",
                "path": relative,
                "text": source.read_text("utf-8"),
                "frontend": str(self.frontend),
                "vue_module_root": str(self.vue_module_root or self.frontend.parent),
            }
        )
        return {"path": relative, "elements": result.get("elements", [])}

    def design_context(self, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Return registered CMVue context and approved tokens for a local editor."""
        options = dict(args or {})
        query = options.get("query")
        if query is not None and (
            not isinstance(query, str) or not query.strip() or len(query) > 256
        ):
            raise StudioEngineError("query must be a nonempty string of at most 256 characters")

        design = build_design_bridge(self.root)
        components = [
            component
            for component in design.get("components", [])
            if isinstance(component, dict) and component.get("package") == "@cmvue/ui"
        ]
        terms = query.casefold().split() if isinstance(query, str) else []
        if terms:
            components = [
                component
                for component in components
                if all(
                    term in json.dumps(component, ensure_ascii=False).casefold() for term in terms
                )
            ]

        approved = design.get("spec_approved") is True
        origin = design.get("studio", {}).get("tokens_origin")
        source_tokens = design.get("tokens")
        tokens = (
            source_tokens
            if approved and origin == "approved_spec" and isinstance(source_tokens, dict)
            else {}
        )
        if terms and tokens:
            related = {
                token.removeprefix("--cm-")
                for component in components
                for token in component.get("design_tokens", [])
                if isinstance(token, str)
            }
            tokens = {key: value for key, value in tokens.items() if key in related}

        spec = design.get("spec")
        spec_status = spec.get("status") if isinstance(spec, dict) else None
        return {
            "schema_version": design.get("schema_version"),
            "components": components,
            "tokens": tokens,
            "spec_status": spec_status,
            "spec_approved": approved,
            "visual_approval": "UNVERIFIED",
            "studio": design.get("studio", {}),
            "sources": design.get("sources", {}),
            "input_status": {
                key: value
                for key, value in design.get("input_status", {}).items()
                if key in {"spec", "tokens"}
            },
        }

    def ai_context(self, args: Mapping[str, Any]) -> dict[str, Any]:
        """Export selected component, source location and design context for AI tools."""
        relative, source = self._source_path(args.get("path"))
        node_id = args.get("node_id")
        intent = args.get("intent", "")
        if not isinstance(node_id, str) or not node_id or len(node_id) > 128:
            raise StudioEngineError("A valid node_id is required")
        if not isinstance(intent, str) or len(intent) > 2000:
            raise StudioEngineError("intent must be text of at most 2000 characters")
        elements = self.locate({"path": relative})["elements"]
        selected = next((item for item in elements if item.get("id") == node_id), None)
        if selected is None:
            raise StudioEngineError("Selected component locator is stale")
        lines = source.read_text(encoding="utf-8").splitlines()
        start = max(1, selected["line"] - 3)
        end = min(len(lines), selected["end_line"] + 3)
        design = self.design_context()
        component = next(
            (item for item in design["components"] if item.get("id") == selected["tag"]),
            None,
        )
        return _redact_context_value({
            "schema": "cmstack.cmstudio.ai-context",
            "schema_version": 1,
            "selection": {
                "path": relative,
                "node_id": node_id,
                "tag": selected["tag"],
                "line": selected["line"],
                "end_line": selected["end_line"],
                "column": selected["column"],
                "element": selected,
                "source_excerpt": "\n".join(lines[start - 1 : end])[:12000],
                "source_sha256": _digest(source.read_bytes()),
            },
            "component": component,
            "design": {
                "schema_version": design["schema_version"],
                "tokens": design["tokens"],
                "spec_status": design["spec_status"],
                "spec_approved": design["spec_approved"],
                "visual_approval": "UNVERIFIED",
            },
            "intent": intent,
        })

    def _read_locks(self) -> list[dict[str, Any]]:
        if not self._locks_path.exists():
            return []
        try:
            value = json.loads(self._locks_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StudioEngineError("Studio locks are unreadable") from exc
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != 1
            or not isinstance(value.get("locks"), list)
        ):
            raise StudioEngineError("Studio locks have an unsupported format")
        for item in value["locks"]:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("path"), str)
                or not isinstance(item.get("reason", ""), str)
            ):
                raise StudioEngineError("Studio lock record is invalid")
            if "start_line" in item or "end_line" in item:
                if (
                    type(item.get("start_line")) is not int
                    or type(item.get("end_line")) is not int
                    or item["start_line"] < 1
                    or item["end_line"] < item["start_line"]
                ):
                    raise StudioEngineError("Studio lock range is invalid")
        return value["locks"]

    def _write_locks(self, locks: list[dict[str, Any]]) -> None:
        self._locks_path.parent.mkdir(parents=True, exist_ok=True)
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=self._locks_path.parent,
                prefix=".locks.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temp = Path(stream.name)
                json.dump(
                    {"schema_version": 1, "locks": locks},
                    stream,
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                )
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self._locks_path)
            temp = None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def lock(self, args: Mapping[str, Any]) -> dict[str, Any]:
        relative, source = self._source_path(args.get("path"))
        start, end = args.get("start_line"), args.get("end_line")
        reason = args.get("reason", "")
        if not isinstance(reason, str) or len(reason) > 300:
            raise StudioEngineError("reason must be text of at most 300 characters")
        if start is None and end is None:
            record: dict[str, Any] = {"path": relative, "reason": reason}
        elif (
            type(start) is int
            and type(end) is int
            and 1 <= start <= end <= len(source.read_text(encoding="utf-8").splitlines())
        ):
            record = {"path": relative, "start_line": start, "end_line": end, "reason": reason}
        else:
            raise StudioEngineError("Lock range must use valid inclusive 1-based line numbers")
        lock_path = self._acquire_lock(relative)
        try:
            locks = self._read_locks()
            if record not in locks:
                locks.append(record)
                self._write_locks(locks)
        finally:
            lock_path.unlink(missing_ok=True)
        return {"locked": True, "lock": record}

    def unlock(self, args: Mapping[str, Any]) -> dict[str, Any]:
        relative, _ = self._source_path(args.get("path"))
        start, end = args.get("start_line"), args.get("end_line")
        if (start is None) != (end is None):
            raise StudioEngineError("Both start_line and end_line are required")
        if start is not None and (
            type(start) is not int or type(end) is not int or start < 1 or end < start
        ):
            raise StudioEngineError("Lock range must use valid inclusive 1-based line numbers")
        lock_path = self._acquire_lock(relative)
        try:
            locks = self._read_locks()
            remaining = [
                item
                for item in locks
                if not (
                    item["path"] == relative
                    and (
                        start is None
                        or (item.get("start_line") == start and item.get("end_line") == end)
                    )
                )
            ]
            if len(remaining) != len(locks):
                self._write_locks(remaining)
        finally:
            lock_path.unlink(missing_ok=True)
        return {"unlocked": len(locks) - len(remaining), "path": relative}

    def _approved_tokens(self) -> tuple[dict[str, Any], str, str]:
        design = build_design_bridge(self.root)
        spec = design.get("spec")
        if not design.get("spec_approved") or not isinstance(spec, dict):
            raise StudioEngineError("Source edits require a locally approved design specification")
        if design.get("studio", {}).get("tokens_origin") != "approved_spec":
            raise StudioEngineError(
                "Source edits require tokens from the approved design specification"
            )
        if not isinstance(spec.get("tokens"), dict):
            raise StudioEngineError("Approved design specification must declare tokens")
        return spec["tokens"], _json_digest(spec), _json_digest(design.get("accepted_regions", []))

    def _proposal(
        self, relative: str, source: Path, node_id: str, operation: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any], str, str]:
        tokens, spec_hash, regions_hash = self._approved_tokens()
        safe_operation = dict(operation)
        if safe_operation.get("kind") in {"insert_component", "set_component_prop"}:
            component_name = safe_operation.get("component")
            if safe_operation.get("kind") == "set_component_prop" and not component_name:
                located = self._run_sfc(
                    {
                        "action": "locate",
                        "path": relative,
                        "text": source.read_text(encoding="utf-8"),
                        "frontend": str(self.frontend),
                        "vue_module_root": str(self.vue_module_root or self.frontend.parent),
                    }
                )
                element = next(
                    (item for item in located.get("elements", []) if item.get("id") == node_id),
                    None,
                )
                component_name = element.get("tag") if isinstance(element, dict) else None
            registry = build_design_bridge(self.root).get("components", [])
            registered = next(
                (
                    component
                    for component in registry
                    if isinstance(component, dict)
                    and component.get("package") == "@cmvue/ui"
                    and component.get("id") == component_name
                ),
                None,
            )
            if registered is None:
                raise StudioEngineError("Component is not in the registered CMVue component catalog")
            safe_operation["component_descriptor"] = {
                "name": component_name,
                "import_path": registered.get("import_path"),
                "props": registered.get("props"),
            }
            if safe_operation.get("kind") == "set_component_prop":
                safe_operation["name"] = safe_operation.get(
                    "name", safe_operation.get("prop")
                )
        text = source.read_text(encoding="utf-8")
        if len(text.encode("utf-8")) > _MAX_SOURCE_BYTES:
            raise StudioEngineError("Vue source exceeds the editing limit")
        result = self._run_sfc(
            {
                "action": "edit",
                "path": relative,
                "text": text,
                "frontend": str(self.frontend),
                "vue_module_root": str(self.vue_module_root or self.frontend.parent),
                "node_id": node_id,
                "operation": safe_operation,
                "approved_tokens": tokens,
            }
        )
        proposed = result.get("text")
        if not isinstance(proposed, str) or len(proposed.encode("utf-8")) > _MAX_SOURCE_BYTES:
            raise StudioEngineError("Vue source helper returned invalid proposed text")
        return proposed, result, spec_hash, regions_hash

    def _guard_for(self, relative: str) -> ChangeGuard:
        guard = ChangeGuard(self.root, self.allowed_paths)
        regions_path = design_directory(self.root) / "accepted-regions.json"
        regions, _ = _read_json(self.root, regions_path)
        if regions is not None:
            for item in _accepted_regions(regions):
                if item.get("path") != relative:
                    continue
                if "start_line" in item or "end_line" in item:
                    guard.lock_region(
                        relative, item["start_line"], item["end_line"], item.get("reason", "")
                    )
                else:
                    guard.lock_file(relative)
        for item in self._read_locks():
            if item["path"] != relative:
                continue
            if "start_line" in item:
                guard.lock_region(
                    relative, item["start_line"], item["end_line"], item.get("reason", "")
                )
            else:
                guard.lock_file(relative)
        return guard

    def preview(self, args: Mapping[str, Any]) -> dict[str, Any]:
        relative, source = self._source_path(args.get("path"))
        node_id = args.get("node_id")
        operation = args.get("operation")
        if not isinstance(node_id, str) or not node_id or not isinstance(operation, dict):
            raise StudioEngineError("node_id and operation are required")
        proposed, result, spec_hash, regions_hash = self._proposal(
            relative, source, node_id, operation
        )
        guard = self._guard_for(relative)
        snapshot = guard.capture([relative])
        preview = guard.preview_patch(relative, proposed, snapshot)
        review_id = secrets.token_urlsafe(18)
        self._write_state(
            lambda state: state["reviews"].update(
                {
                    review_id: {
                        "path": relative,
                        "node_id": node_id,
                        "operation": dict(operation),
                        "new_text": proposed,
                        "snapshot": dict(snapshot.files),
                        "preview": asdict(preview),
                        "spec_hash": spec_hash,
                        "regions_hash": regions_hash,
                        "created_at": _now(),
                    }
                }
            )
        )
        return {
            "review_id": review_id,
            "path": relative,
            "node": result.get("element"),
            "diff": preview.diff,
            "old_sha256": preview.old_sha256,
            "new_sha256": preview.new_sha256,
            "written": False,
        }

    def apply(self, args: Mapping[str, Any]) -> dict[str, Any]:
        review_id = args.get("review_id")
        reviewed_hash = args.get("reviewed_sha256")
        if not isinstance(review_id, str) or not isinstance(reviewed_hash, str):
            raise StudioEngineError("review_id and reviewed_sha256 are required")
        state = self._read_state()
        review = state["reviews"].get(review_id)
        if review is None or review["preview"]["new_sha256"] != reviewed_hash:
            raise StudioEngineError("Review does not exist or its digest does not match")
        # Serialize the complete reviewed write with Studio lock/unlock
        # operations. The guard must be rebuilt only after this lock is held,
        # otherwise a lock created between guard construction and the write
        # could be bypassed.
        relative, source = self._source_path(review["path"])
        lock_path = self._acquire_lock(relative)
        try:
            return self._apply_locked(relative, source, review_id, review)
        finally:
            lock_path.unlink(missing_ok=True)

    def _apply_locked(
        self,
        relative: str,
        source: Path,
        review_id: str,
        review: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Apply a previously reviewed proposal while the source lock is held."""
        # Recompute the semantic proposal and design approval to reject stale UI state.
        if review.get("rollback"):
            _, spec_hash, regions_hash = self._approved_tokens()
            proposed = self._run_sfc(
                {
                    "action": "restore",
                    "text": source.read_text("utf-8"),
                    "frontend": str(self.frontend),
                    "vue_module_root": str(self.vue_module_root or self.frontend.parent),
                    "new_text": review["new_text"],
                }
            )["text"]
        else:
            proposed, _, spec_hash, regions_hash = self._proposal(
                relative, source, review["node_id"], review["operation"]
            )
        if (
            proposed != review["new_text"]
            or spec_hash != review["spec_hash"]
            or regions_hash != review["regions_hash"]
        ):
            raise StudioEngineError(
                "Source, approved design or accepted regions changed since review"
            )
        snapshot = GuardSnapshot(review["snapshot"])
        preview = PatchPreview(**review["preview"])
        guard = self._guard_for(relative)
        current = guard.preview_patch(relative, proposed, snapshot)
        if current != preview:
            raise StudioEngineError("Source changed since preview")
        source_mode = stat.S_IMODE(source.stat().st_mode)
        original = source.read_bytes()
        if not source.parent.is_dir():
            raise StudioEngineError("Source parent directory is unavailable")
        temp_name: str | None = None
        version_id = secrets.token_urlsafe(12)
        version_record = {
            "id": version_id,
            "path": relative,
            "created_at": _now(),
            "before": original.decode("utf-8"),
            "after": proposed,
            "after_sha256": preview.new_sha256,
            "review_id": review_id,
        }
        self._write_recovery(
            {
                "schema_version": _RECOVERY_SCHEMA_VERSION,
                "status": "prepared",
                "operation_id": secrets.token_urlsafe(18),
                "path": relative,
                "before_sha256": _digest(original),
                "after_sha256": preview.new_sha256,
                "before": version_record["before"],
                "after": proposed,
                "version": version_record,
                "review_id": review_id,
                "created_at": _now(),
            }
        )
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                dir=source.parent,
                prefix=f".{source.name}.",
                suffix=".cmstudio.tmp",
                delete=False,
            ) as stream:
                temp_name = stream.name
                stream.write(proposed)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp_name, source_mode)
            if guard.capture([relative]) != snapshot:
                raise StudioEngineError("Source changed during reviewed write")
            os.replace(temp_name, source)
            temp_name = None
            self._update_recovery_status("source_replaced")
        finally:
            if temp_name is not None:
                Path(temp_name).unlink(missing_ok=True)
        written = source.read_bytes()
        if _digest(written) != preview.new_sha256:
            self._restore_if_current(source, written, original)
            self._clear_recovery()
            raise StudioEngineError("Written source failed digest verification")
        try:
            self._write_state(
                lambda state: (
                    state["versions"].append(version_record),
                    state["versions"].__setitem__(
                        slice(None), state["versions"][-_MAX_VERSIONS:]
                    ),
                    state["reviews"].pop(review_id, None),
                )
            )
        except Exception:
            self._restore_if_current(source, written, original)
            raise
        self._clear_recovery()
        return {
            "written": True,
            "path": relative,
            "sha256": preview.new_sha256,
            "version_id": version_id,
        }

    def versions(self, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        path_filter = None
        if args and args.get("path") is not None:
            path_filter = self._source_path(args["path"])[0]
        versions = self._read_state()["versions"]
        return {
            "versions": [
                {key: value for key, value in item.items() if key not in {"before", "after"}}
                for item in versions
                if path_filter is None or item["path"] == path_filter
            ]
        }

    def compare_versions(self, args: Mapping[str, Any]) -> dict[str, Any]:
        """Compare retained source snapshots without exposing them in version listings."""
        from_id, to_id = args.get("from_version_id"), args.get("to_version_id")
        if not isinstance(from_id, str) or not isinstance(to_id, str):
            raise StudioEngineError("from_version_id and to_version_id are required")
        entries = {item["id"]: item for item in self._read_state()["versions"]}
        older, newer = entries.get(from_id), entries.get(to_id)
        if older is None or newer is None or older.get("path") != newer.get("path"):
            raise StudioEngineError("Versions must exist and refer to the same source path")
        old_text = older.get("after")
        new_text = newer.get("after")
        if not isinstance(old_text, str) or not isinstance(new_text, str):
            raise StudioEngineError("Version source snapshots are unavailable")
        diff = "".join(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"{from_id}/{older['path']}",
                tofile=f"{to_id}/{newer['path']}",
                lineterm="\n",
            )
        )
        return {
            "path": older["path"],
            "from_version_id": from_id,
            "to_version_id": to_id,
            "from_sha256": older["after_sha256"],
            "to_sha256": newer["after_sha256"],
            "diff": diff,
        }

    def rollback(self, args: Mapping[str, Any]) -> dict[str, Any]:
        version_id = args.get("version_id")
        if not isinstance(version_id, str):
            raise StudioEngineError("version_id is required")
        entry = next(
            (item for item in self._read_state()["versions"] if item["id"] == version_id),
            None,
        )
        if entry is None:
            raise StudioEngineError("Version does not exist")
        relative, source = self._source_path(entry["path"])
        if _digest(source.read_bytes()) != entry["after_sha256"]:
            raise StudioEngineError(
                "Current source changed after this version; reconcile before rollback"
            )
        proposal = entry["before"]
        guard = self._guard_for(relative)
        snapshot = guard.capture([relative])
        preview = guard.preview_patch(relative, proposal, snapshot)
        review_id = secrets.token_urlsafe(18)
        self._write_state(
            lambda state: state["reviews"].update(
                {
                    review_id: {
                        "path": relative,
                        "node_id": "",
                        "operation": {"kind": "restore", "version_id": version_id},
                        "new_text": proposal,
                        "snapshot": dict(snapshot.files),
                        "preview": asdict(preview),
                        "spec_hash": self._approved_tokens()[1],
                        "regions_hash": self._approved_tokens()[2],
                        "created_at": _now(),
                        "rollback": True,
                    }
                }
            )
        )
        return {
            "review_id": review_id,
            "path": relative,
            "diff": preview.diff,
            "old_sha256": preview.old_sha256,
            "new_sha256": preview.new_sha256,
            "written": False,
        }

    def recovery_status(self, args: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Report a pending or conflicting write without exposing source snapshots."""
        del args
        record = self._read_recovery()
        if record is None:
            return {"status": "clean", "conflicts": self._read_state().get("recovery_conflicts", [])}
        return {
            "status": record["status"],
            "operation_id": record["operation_id"],
            "path": record["path"],
            "version_id": record["version"]["id"],
            "before_sha256": record["before_sha256"],
            "after_sha256": record["after_sha256"],
            "created_at": record["created_at"],
            "conflicts": self._read_state().get("recovery_conflicts", []),
        }

    def _state_lock_path(self, key: str | None = None) -> Path:
        if key is None:
            return self._state_path.with_suffix(".lock")
        lock_id = _digest(key.encode("utf-8"))[:24]
        return self._state_path.parent / "locks" / f"{lock_id}.lock"

    def _acquire_lock(self, key: str | None = None) -> Path:
        lock = self._state_lock_path(key)
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(
                    {"pid": os.getpid(), "created_at": _now()},
                    stream,
                    ensure_ascii=False,
                    sort_keys=True,
                )
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as exc:
            stale = False
            try:
                owner = json.loads(lock.read_text(encoding="utf-8"))
                pid = owner.get("pid") if isinstance(owner, dict) else None
                if type(pid) is int and pid > 0 and pid != os.getpid():
                    if os.name == "nt":
                        stale = _windows_process_is_alive(pid) is False
                    else:
                        try:
                            os.kill(pid, 0)
                        except OSError:
                            stale = True
            except (OSError, json.JSONDecodeError):
                try:
                    stale = (datetime.now(timezone.utc).timestamp() - lock.stat().st_mtime) > 300
                except OSError:
                    stale = False
            if stale:
                lock.unlink(missing_ok=True)
                return self._acquire_lock(key)
            raise StudioEngineError("Another Studio write is in progress") from exc
        return lock

    def _read_state(self) -> dict[str, Any]:
        if not self._state_path.exists():
            return {
                "schema_version": 1,
                "reviews": {},
                "versions": [],
                "recovery_conflicts": [],
            }
        try:
            value = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StudioEngineError("Studio version history is unreadable") from exc
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != 1
            or not isinstance(value.get("reviews"), dict)
            or not isinstance(value.get("versions"), list)
        ):
            raise StudioEngineError("Studio version history has an unsupported format")
        value.setdefault("recovery_conflicts", [])
        if not isinstance(value["recovery_conflicts"], list):
            raise StudioEngineError("Studio recovery conflicts have an unsupported format")
        return value

    def _read_recovery(self) -> dict[str, Any] | None:
        if not self._recovery_path.exists():
            return None
        try:
            value = json.loads(self._recovery_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise StudioEngineError("Studio recovery journal is unreadable") from exc
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != _RECOVERY_SCHEMA_VERSION
            or value.get("status") not in {"prepared", "source_replaced"}
            or not isinstance(value.get("operation_id"), str)
            or not isinstance(value.get("path"), str)
            or not isinstance(value.get("before_sha256"), str)
            or not isinstance(value.get("after_sha256"), str)
            or not isinstance(value.get("before"), str)
            or not isinstance(value.get("after"), str)
            or not isinstance(value.get("version"), dict)
            or not isinstance(value.get("review_id"), str)
            or not isinstance(value.get("created_at"), str)
            or not isinstance(value["version"].get("id"), str)
            or value["version"].get("path") != value.get("path")
            or value["version"].get("after_sha256") != value.get("after_sha256")
        ):
            raise StudioEngineError("Studio recovery journal has an unsupported format")
        return value

    def _write_recovery(self, record: Mapping[str, Any]) -> None:
        self._recovery_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = (
            json.dumps(
                dict(record),
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
        if len(serialized) > _MAX_STATE_BYTES:
            raise StudioEngineError("Studio recovery journal exceeds the storage budget")
        temp: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=self._recovery_path.parent,
                prefix=f".{self._recovery_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temp = Path(stream.name)
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self._recovery_path)
            temp = None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)

    def _update_recovery_status(self, status: str) -> None:
        record = self._read_recovery()
        if record is None:
            return
        if status not in {"prepared", "source_replaced"}:
            raise StudioEngineError("Unsupported Studio recovery status")
        record["status"] = status
        self._write_recovery(record)

    def _clear_recovery(self) -> None:
        self._recovery_path.unlink(missing_ok=True)

    def _recover_pending_write(self) -> None:
        """Complete a durable write only when the source is still untouched."""
        record = self._read_recovery()
        if record is None:
            return
        lock_path = self._acquire_lock(record["path"])
        try:
            try:
                relative, source = self._source_path(record["path"])
                current_sha = _digest(source.read_bytes())
            except StudioEngineError:
                relative, current_sha = record["path"], None
            state = self._read_state()
            version_id = record["version"]["id"]
            if any(item.get("id") == version_id for item in state["versions"]):
                self._clear_recovery()
                return
            if current_sha == record["before_sha256"]:
                # The process stopped before os.replace. Nothing needs replaying.
                self._clear_recovery()
                return
            if current_sha != record["after_sha256"]:
                conflict = {
                    "operation_id": record["operation_id"],
                    "version_id": version_id,
                    "path": relative,
                    "expected_sha256": record["after_sha256"],
                    "observed_sha256": current_sha,
                    "created_at": record["created_at"],
                    "status": "source_changed_after_write",
                }
                if conflict not in state["recovery_conflicts"]:
                    self._write_state(
                        lambda next_state: next_state["recovery_conflicts"].append(conflict)
                    )
                self._clear_recovery()
                return

            # The source still contains exactly the reviewed write. Commit its
            # durable version metadata, then remove the journal.
            version = dict(record["version"])
            self._write_state(
                lambda next_state: (
                    next_state["versions"].append(version),
                    next_state["reviews"].pop(record["review_id"], None),
                )
            )
            self._clear_recovery()
        finally:
            lock_path.unlink(missing_ok=True)

    def _write_state(self, mutate) -> dict[str, Any]:
        lock = self._acquire_lock()
        try:
            state = self._read_state()
            mutate(state)
            state["versions"] = state["versions"][-_MAX_VERSIONS:]

            def serialized_state() -> bytes:
                return (
                    json.dumps(
                        state,
                        ensure_ascii=False,
                        sort_keys=True,
                        indent=2,
                        allow_nan=False,
                    )
                    + "\n"
                ).encode("utf-8")

            serialized = serialized_state()
            while len(serialized) > _MAX_STATE_BYTES and len(state["versions"]) > 1:
                state["versions"].pop(0)
                serialized = serialized_state()
            while len(serialized) > _MAX_STATE_BYTES and state["reviews"]:
                oldest_review = min(
                    state["reviews"],
                    key=lambda key: state["reviews"][key].get("created_at", ""),
                )
                del state["reviews"][oldest_review]
                serialized = serialized_state()
            if len(serialized) > _MAX_STATE_BYTES:
                raise StudioEngineError(
                    f"Studio version state exceeds the {_MAX_STATE_BYTES}-byte storage budget"
                )
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            temp: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=self._state_path.parent,
                    prefix=f".{self._state_path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as stream:
                    temp = Path(stream.name)
                    stream.write(serialized)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, self._state_path)
                temp = None
            finally:
                if temp is not None:
                    temp.unlink(missing_ok=True)
            return state
        finally:
            lock.unlink(missing_ok=True)

    @staticmethod
    def _restore_if_current(source: Path, expected: bytes, original: bytes) -> None:
        if source.is_file() and source.read_bytes() == expected:
            source.write_bytes(original)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def main() -> int:
    """Serve one JSON request from stdin, without opening a listener."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Local CMStudio development engine")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--scope", action="append", required=True)
    parser.add_argument("--sfc-tool", required=True)
    parser.add_argument("--vue-module-root")
    arguments = parser.parse_args()
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            raise StudioEngineError("Expected one Studio action object")
        engine = StudioEngine(
            arguments.workspace,
            arguments.scope,
            sfc_tool=arguments.sfc_tool,
            vue_module_root=arguments.vue_module_root,
        )
        result = engine.dispatch(request["action"], request.get("args", {}))
        print(json.dumps({"result": result}, ensure_ascii=False, allow_nan=False))
        return 0
    except (StudioEngineError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
