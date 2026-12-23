"""Shared local AI development tools used by the CLI and stdio MCP adapter.

The functions in this module are deliberately small wrappers around the existing
local engines. They accept JSON compatible mappings, resolve every user supplied
path under an explicit workspace root, and return JSON compatible dictionaries.
No server, model client, or production process is started here.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Mapping

from . import efficiency_lab as lab
from .change_guard import ChangeGuard, GuardSnapshot
from .context_engine import _EXCLUDED_DIRS, _SECRET_NAME, ContextEngine, _redact_secrets
from .design_bridge import (
    _accepted_regions,
    build_design_bridge,
    design_directory,
    import_design_spec,
    record_accepted_region,
)
from .mcp_stdio import ToolSpec, resolve_workspace_path
from .module_generator import generate_module
from .quality_engine import run_quality_checks
from .task_review import task_review, task_start


class AIToolError(ValueError):
    """A user input or workspace policy error raised by an AI tool."""


_BLOCKED = (_EXCLUDED_DIRS - {"reports"}) | {"p0-b-cmvue-design", "context-index.json"}
_PRIVATE_KEY = re.compile(
    r"(?:password|passwd|secret|token|api[_-]?key|authorization|cookie|database_url)$", re.I
)


def workspace_root(root: str | Path = ".") -> Path:
    path = Path(root).expanduser().resolve(strict=False)
    if not path.is_dir():
        raise AIToolError(f"Workspace directory does not exist: {path}")
    return path


def workspace_path(root: str | Path, candidate: str | Path, *, must_exist: bool = False) -> Path:
    repo = workspace_root(root)
    if not isinstance(candidate, (str, Path)) or not str(candidate).strip():
        raise AIToolError("Expected a workspace path")
    try:
        path = resolve_workspace_path(repo, candidate)
    except (OSError, ValueError) as exc:
        raise AIToolError(str(exc)) from exc
    logical = repo / candidate
    if path != logical or ".." in logical.parts:
        raise AIToolError("Linked or indirect paths are outside the tool scope")
    for component in path.relative_to(repo).parts:
        name = component.casefold()
        if (
            name in _BLOCKED
            or name.startswith(".")
            and name != ".cmstack"
            or ":" in name
            or _SECRET_NAME.search(name)
            or ".env." in name
        ):
            raise AIToolError("Private or excluded workspace path")
    if must_exist and not path.exists():
        raise AIToolError(f"Path does not exist: {candidate}")
    return path


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def read_json_source(source: Any, root: str | Path = ".") -> Any:
    """Read a JSON object from a contained file or a value. Only the CLI handles stdin."""
    if isinstance(source, (dict, list, int, float, bool)) or source is None:
        return source
    if not isinstance(source, (str, Path)):
        raise AIToolError("JSON input must be an object, array, file path, or '-' for stdin")
    if str(source) == "-":
        raise AIToolError("stdin is available only to the CLI")
    path = workspace_path(root, source, must_exist=True)
    if not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise AIToolError("JSON input must be a regular file up to 8 MiB")
    text = path.read_text(encoding="utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AIToolError(f"Invalid JSON input: {exc.msg}") from exc


def _paths(value: Any, root: str | Path) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, Path)):
        values = [value]
    elif isinstance(value, list) or isinstance(value, tuple):
        values = value
    else:
        raise AIToolError("paths must be a string or list of strings")
    result: list[str] = []
    for item in values:
        if not isinstance(item, (str, Path)):
            raise AIToolError("paths must contain only strings")
        path = workspace_path(root, item)
        result.append(path.relative_to(workspace_root(root)).as_posix())
    return result


def _context_result(engine: ContextEngine, value: Any) -> dict:
    result = _jsonable(value)
    if engine.metrics is not None:
        result["metrics"] = engine.metrics
    return result


def context_index(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    engine = ContextEngine(workspace_root(root), diagnostics=args.get("diagnostics") is True)
    return _context_result(engine, engine.index())


def context_status(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    engine = ContextEngine(workspace_root(root), diagnostics=args.get("diagnostics") is True)
    return _context_result(engine, engine.status())


def context_search(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        raise AIToolError("query must be a non-empty string")
    categories = args.get("categories")
    if categories is not None and not isinstance(categories, list):
        raise AIToolError("categories must be a list")
    engine = ContextEngine(workspace_root(root), diagnostics=args.get("diagnostics") is True)
    result = engine.search(
        query,
        categories=categories,
        max_files=int(args.get("max_files", 8)),
        max_chars=int(args.get("max_chars", 12_000)),
        excerpt_chars=int(args.get("excerpt_chars", 900)),
    )
    return _context_result(engine, result)


def review_baseline(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    """Check a trusted task baseline for scope, contract and accepted region changes."""
    return task_review({"baseline": read_json_source(args.get("baseline"), root)}, root)


def module_generate(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    """Preview a module from a declaration or starter name. Only write=true creates files."""
    source = args.get("declaration")
    if source is None:
        source = args.get("input")
    elif args.get("input") is not None:
        raise AIToolError("Choose a single module declaration")
    if args.get("name") is not None:
        if source is not None:
            raise AIToolError("Choose a declaration or a starter name")
        name = args["name"]
        if not isinstance(name, str):
            raise AIToolError("Expected a starter module name")
        source = {
            "id": name,
            "title": name.replace("_", " ").title(),
            "fields": [{"name": "name"}],
        }
    if source is None:
        raise AIToolError("module declaration is required")
    declaration = read_json_source(source, root)
    if not isinstance(declaration, dict):
        raise AIToolError("module declaration must be a JSON object")
    if args.get("dry_run") and args.get("write"):
        raise AIToolError("Choose either dry_run or write")
    dry_run = args.get("write") is not True
    plan = generate_module(declaration, workspace_root(root), dry_run=dry_run)
    return _jsonable(plan)


def _options(args: Mapping[str, Any], root: str | Path) -> dict:
    data = read_json_source(args["input"], root) if args.get("input") is not None else {}
    if not isinstance(data, dict):
        raise AIToolError("Expected a JSON object")
    return {**data, **{k: v for k, v in args.items() if v is not None and v != []}}


def _guard(root: str | Path, args: Mapping[str, Any], target: str | None = None) -> ChangeGuard:
    allowed = args.get("allowed_paths", args.get("scope", ["."]))
    if isinstance(allowed, (str, Path)):
        allowed = [allowed]
    if not isinstance(allowed, (list, tuple)) or not allowed:
        raise AIToolError("allowed_paths must be a non-empty list")
    guard = ChangeGuard(workspace_root(root), _paths(allowed, root))
    if target is None:
        return guard
    regions = workspace_path(root, design_directory(root) / "accepted-regions.json")
    if workspace_path(root, target) == regions:
        raise AIToolError("Use design.accept to record protected regions")
    if regions.exists():
        for item in _accepted_regions(read_json_source(regions, root)):
            if Path(item["path"]) != Path(target):
                continue
            if "start_line" in item or "end_line" in item:
                guard.lock_region(target, item["start_line"], item["end_line"])
            else:
                guard.lock_file(target)
    return guard


def guard_snapshot(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    merged = _options(args, root)
    paths = merged.get("paths") or merged.get("path")
    if not paths:
        raise AIToolError("at least one path is required")
    guard = _guard(root, merged)
    snapshot = guard.capture(_paths(paths, root))
    return {"schema_version": 1, "snapshot": _jsonable(snapshot)}


def _snapshot_value(value: Any, root: str | Path) -> GuardSnapshot:
    raw = read_json_source(value, root)
    if isinstance(raw, dict) and "snapshot" in raw:
        raw = raw["snapshot"]
    if isinstance(raw, dict) and "files" in raw:
        raw = raw["files"]
    if not isinstance(raw, dict):
        raise AIToolError("snapshot must be a JSON object")
    try:
        return GuardSnapshot.from_json(json.dumps(raw))
    except (TypeError, ValueError) as exc:
        raise AIToolError(str(exc)) from exc


def guard_preview(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    merged = _options(args, root)
    path = merged.get("path")
    if not isinstance(path, (str, Path)):
        raise AIToolError("path is required")
    snapshot_source = merged.get("snapshot", merged.get("snapshot_file"))
    if snapshot_source is None:
        raise AIToolError("snapshot is required")
    new_text = merged.get("new_text")
    if new_text is None and merged.get("new_file") is not None:
        source_path = workspace_path(root, merged["new_file"], must_exist=True)
        if not source_path.is_file():
            raise AIToolError("new_file must be a regular file")
        new_text = source_path.read_text(encoding="utf-8")
    if not isinstance(new_text, str):
        raise AIToolError("new_text or new_file is required")
    target = _paths(path, root)[0]
    guard = _guard(root, merged, target)
    snapshot = _snapshot_value(snapshot_source, root)
    preview = guard.preview_patch(target, new_text, snapshot)
    result = _jsonable(preview)
    result["diff"] = _redact_secrets(preview.diff)
    if args.get("write") is True:
        guard.apply_patch(preview, new_text, snapshot)
        result["written"] = True
    else:
        result["written"] = False
    return result


def guard_check(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    options = _options(args, root)
    guard = _guard(root, options)
    snapshot = _snapshot_value(options.get("snapshot", {}), root)
    paths = _paths(options.get("paths") or list(snapshot.files), root)
    proposals = read_json_source(options.get("proposals", {}), root)
    if not isinstance(proposals, dict) or any(
        not isinstance(deps, dict) or any(not isinstance(v, str) for v in deps.values())
        for deps in proposals.values()
    ):
        raise AIToolError("Expected dependency declarations grouped by proposal")
    if not paths and not proposals:
        raise AIToolError("Provide a snapshot or dependency proposals")
    drift = guard.contract_drift(snapshot, paths)
    conflicts = guard.dependency_conflicts(proposals)
    return {
        "status": "CONFLICT" if drift or conflicts else "PASS",
        "contract_drift": _jsonable(drift),
        "dependency_conflicts": _jsonable(conflicts),
    }


def quality_check(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    options = _options(args, root)
    changed = options.get("changed_paths") or options.get("paths", [])
    return run_quality_checks(
        _paths(changed, root), workspace_root(root), full=options.get("full") is True
    )


def design_inspect(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    merged = _options(args, root)
    workspace_path(root, design_directory(root))
    options = {}
    for key in ("tokens_path", "spec_path", "regions_path"):
        if merged.get(key) is not None:
            path = workspace_path(root, merged[key])
            options[key] = path.relative_to(workspace_root(root)).as_posix()
    return build_design_bridge(workspace_root(root), **options)


def design_import(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    source = workspace_path(root, args["source"], must_exist=True)
    workspace_path(root, design_directory(root))
    return import_design_spec(root, source, overwrite=args.get("overwrite") is True)


def design_accept(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    path = workspace_path(root, args["path"], must_exist=True)
    workspace_path(root, design_directory(root))
    return record_accepted_region(
        root,
        path,
        start_line=args.get("start_line"),
        end_line=args.get("end_line"),
        reason=args.get("reason", ""),
    )


def lab_list(args: Mapping[str, Any], root: str | Path = ".") -> list:
    tasks = [lab.load_task(path.stem) for path in sorted(lab.TASKS_DIR.glob("*.json"))]
    return [{"id": task["id"], "title": task["title"]} for task in tasks]


def lab_start(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    target = args.get("target_workspace", args.get("workspace"))
    if target is None:
        raise AIToolError("target_workspace is required")
    target_path = workspace_path(root, target, must_exist=True)
    if not target_path.is_dir():
        raise AIToolError("target_workspace must be a directory")
    run_id = args.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        raise AIToolError("run_id must be non-empty")
    output = args.get("output")
    if output is None:
        raise AIToolError("output is required")
    output_path = workspace_path(root, output)
    if output_path.suffix.lower() != ".json":
        raise AIToolError("Lab output must be a new JSON file")
    context_files = []
    for item in args.get("context_files", args.get("context_file", [])) or []:
        path = workspace_path(root, item, must_exist=True)
        context_files.append(str(path))
    record = lab.start_record(
        str(args.get("task", "")),
        run_id,
        target_path,
        context_files,
        args.get("interventions", lab._UNSET),
    )
    lab.write_record(output_path, record)
    return {"status": "STARTED", "run_id": run_id, "output": str(output_path)}


def lab_finish(args: Mapping[str, Any], root: str | Path = ".") -> dict:
    run_file = args.get("run_file") or args.get("input")
    if run_file is None:
        raise AIToolError("run_file is required")
    run_path = workspace_path(root, run_file, must_exist=True)
    record = read_json_source(run_path, root)
    if (
        run_path.suffix.lower() != ".json"
        or not isinstance(record, dict)
        or record.get("schema_version") != 1
    ):
        raise AIToolError("Expected a Lab run JSON record")
    workspace_path(root, record.get("workspace"), must_exist=True)
    if args.get("interventions_unknown") and args.get("interventions") is not None:
        raise AIToolError("Conflicting intervention counts")
    result = lab.finish_record(
        record,
        list(args.get("tests", args.get("test", [])) or []),
        list(args.get("checks", args.get("check", [])) or []),
        str(args.get("acceptance", "UNVERIFIED")),
        None
        if args.get("interventions_unknown")
        else (lab._UNSET if args.get("interventions") is None else args["interventions"]),
        model_tokens=args.get("model_tokens"),
        run_file=run_path,
    )
    lab.write_record(run_path, result)
    return result


_HANDLERS = {
    "context.index": context_index,
    "context.status": context_status,
    "context.search": context_search,
    "task.start": task_start,
    "task.review": review_baseline,
    "module.generate": module_generate,
    "generate-module": module_generate,
    "guard.snapshot": guard_snapshot,
    "guard.preview": guard_preview,
    "guard.check": guard_check,
    "quality.check": quality_check,
    "design.inspect": design_inspect,
    "design.import": design_import,
    "design.accept": design_accept,
    "lab.list": lab_list,
    "lab.start": lab_start,
    "lab.finish": lab_finish,
}


def run_tool(name: str, arguments: Mapping[str, Any] | None = None, root: str | Path = ".") -> Any:
    try:
        handler = _HANDLERS[name]
    except KeyError as exc:
        raise AIToolError(f"Unknown AI tool: {name}") from exc
    result = _jsonable(handler(arguments or {}, workspace_root(root)))
    if name in {
        "design.inspect",
        "design.accept",
        "guard.check",
        "lab.finish",
        "module.generate",
        "generate-module",
    }:
        return _safe_output(result)
    return result


def _safe_output(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _PRIVATE_KEY.search(key) else _safe_output(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_safe_output(item) for item in value]
    return _redact_secrets(value) if isinstance(value, str) else value


def tool_specs(root: str | Path = ".") -> dict[str, ToolSpec]:
    """Return MCP tool registrations backed by the same handlers as the CLI."""
    workspace = workspace_root(root)
    text = {"type": "string"}
    texts = {"type": "array", "items": text}
    integer = {"type": "integer"}
    boolean = {"type": "boolean"}
    source = {"type": ["string", "object"], "description": "Workspace JSON file or object"}

    def schema(properties, *required):
        return {
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        }

    generate = schema({"declaration": source, "name": text, "dry_run": boolean, "write": boolean})
    generate["oneOf"] = [{"required": ["declaration"]}, {"required": ["name"]}]
    scope = {"allowed_paths": texts}
    schemas = {
        "task.start": schema({**scope, "contracts": texts}, "allowed_paths"),
        "task.review": schema({"baseline": source}, "baseline"),
        "context.index": schema({"diagnostics": boolean}),
        "context.status": schema({"diagnostics": boolean}),
        "context.search": schema(
            {
                "query": text,
                "diagnostics": boolean,
                "categories": texts,
                "max_files": integer,
                "max_chars": integer,
                "excerpt_chars": integer,
            },
            "query",
        ),
        "module.generate": generate,
        "generate-module": generate,
        "guard.snapshot": schema({**scope, "paths": texts}, "paths"),
        "guard.preview": schema(
            {
                **scope,
                "path": text,
                "snapshot": source,
                "new_file": text,
                "new_text": text,
                "write": boolean,
            },
            "path",
            "snapshot",
        ),
        "guard.check": schema({**scope, "snapshot": source, "paths": texts, "proposals": source}),
        "quality.check": schema({"changed_paths": texts, "full": boolean}),
        "design.inspect": schema({"tokens_path": text, "spec_path": text, "regions_path": text}),
        "design.import": schema({"source": text, "overwrite": boolean}, "source"),
        "design.accept": schema(
            {"path": text, "start_line": integer, "end_line": integer, "reason": text}, "path"
        ),
        "lab.list": schema({}),
        "lab.start": schema(
            {
                "task": text,
                "target_workspace": text,
                "run_id": text,
                "output": text,
                "context_files": texts,
                "interventions": integer,
            },
            "task",
            "target_workspace",
            "run_id",
            "output",
        ),
        "lab.finish": schema(
            {
                "run_file": text,
                "tests": texts,
                "checks": texts,
                "acceptance": {**text, "enum": ["PASS", "FAIL", "UNVERIFIED"]},
                "model_tokens": integer,
                "interventions": integer,
                "interventions_unknown": boolean,
            },
            "run_file",
        ),
    }
    return {
        name: ToolSpec(
            handler=lambda arguments, tool_name=name: run_tool(tool_name, arguments, workspace),
            description=(handler.__doc__ or f"Local CMStack development tool {name}"),
            input_schema=schemas[name],
        )
        for name, handler in _HANDLERS.items()
    }


__all__ = [
    "AIToolError",
    "context_index",
    "context_status",
    "context_search",
    "module_generate",
    "guard_snapshot",
    "guard_preview",
    "quality_check",
    "design_inspect",
    "lab_list",
    "lab_start",
    "lab_finish",
    "run_tool",
    "tool_specs",
]
