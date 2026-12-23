"""Dependency-free, local stdio adapter for MCP-style JSON-RPC tools.

The adapter deliberately owns transport and protocol mechanics only. Tool
implementations are injected by the caller so they can also be used by the CLI.
It never starts processes, opens network listeners, or writes diagnostics to
stdout.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "cmstack"
SERVER_VERSION = __version__
DEFAULT_MAX_MESSAGE_BYTES = 1_048_576


class WorkspaceBoundaryError(ValueError):
    """Raised when a requested path resolves outside its workspace."""


@dataclass(frozen=True)
class ToolSpec:
    """A tool handler and its public MCP description."""

    handler: Callable[[dict[str, Any]], Any]
    description: str = ""
    input_schema: Mapping[str, Any] | None = None


def resolve_workspace_path(
    workspace_root: str | os.PathLike[str], candidate: str | os.PathLike[str]
) -> Path:
    """Resolve a candidate path and ensure it remains under ``workspace_root``.

    Resolution follows existing symlinks, including a symlink in the candidate
    path, so a path that escapes through a symlink is rejected as well.
    """
    root = Path(workspace_root).expanduser().resolve(strict=False)
    requested = Path(candidate).expanduser()
    resolved = (requested if requested.is_absolute() else root / requested).resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError:
        raise WorkspaceBoundaryError("path_outside_workspace") from None
    return resolved


def command_is_allowed(
    command: str | Sequence[str],
    allowlist: Sequence[str],
    workspace_root: str | os.PathLike[str] | None = None,
) -> bool:
    """Check an executable token against an explicit allowlist.

    This is an authorization predicate only. It does not execute the command,
    resolve it through PATH, or permit shell interpretation. When supplied,
    ``workspace_root`` bounds every path argument after resolution.
    """
    if isinstance(command, str):
        if re.search(r"[;&|<>`$()]", command):
            return False
        try:
            tokens = shlex.split(command, posix=(os.name != "nt"))
        except ValueError:
            return False
    elif isinstance(command, Sequence) and not isinstance(command, (bytes, bytearray)):
        tokens = list(command)
    else:
        return False
    if not tokens or len(tokens) > 64 or not isinstance(tokens[0], str) or not tokens[0]:
        return False
    if tokens[0] not in allowlist or "/" in tokens[0] or "\\" in tokens[0]:
        return False
    for token in tokens:
        if not isinstance(token, str) or not token or len(token.encode("utf-8")) > 4096:
            return False
        if any(ord(character) < 32 or ord(character) == 127 for character in token):
            return False
        if re.search(r"[;&|<>`$()]", token):
            return False
    return _command_arguments_are_safe(tokens[1:], workspace_root)


_PATH_OPTION_NAMES = {
    "--basetemp",
    "--cache-dir",
    "--config",
    "--config-file",
    "--cov-report",
    "--cwd",
    "--destination",
    "--dest",
    "--directory",
    "--dump",
    "--export",
    "--git-dir",
    "--html",
    "--junitxml",
    "--log-file",
    "--output",
    "--output-dir",
    "--out",
    "--out-dir",
    "--path",
    "--prefix",
    "--report",
    "--root",
    "--save",
    "--target",
    "--temp-dir",
    "--work-tree",
    "-C",
    "-o",
}


def _command_arguments_are_safe(
    arguments: Sequence[str], workspace_root: str | os.PathLike[str] | None = None
) -> bool:
    """Reject shell-like arguments and options that redirect files.

    The helper intentionally does not infer a workspace. Commands receiving
    path arguments must use paths relative to the caller's already bounded
    workspace. Absolute paths, parent traversal and output options are rejected
    so an injected command cannot redirect output to an arbitrary location.
    """
    expecting_path = False
    for argument in arguments:
        option, separator, value = argument.partition("=")
        if expecting_path:
            if "=" in argument:
                return False
            if not _safe_relative_path(value=argument, workspace_root=workspace_root):
                return False
            expecting_path = False
            continue
        if option in _PATH_OPTION_NAMES:
            if separator:
                if not _safe_relative_path(value=value, workspace_root=workspace_root):
                    return False
            else:
                expecting_path = True
            continue
        if argument.startswith("-"):
            # Unknown option values can still hide redirects such as
            # --write=/tmp/out. Keep options explicit and conservative.
            lowered = option.lower()
            if any(
                word in lowered
                for word in ("output", "out", "write", "save", "export", "dump", "report")
            ):
                return False
            if separator and not _safe_relative_path(value=value, workspace_root=workspace_root):
                return False
            if not separator and ("/" in argument or "\\" in argument):
                return False
            continue
        if not _safe_relative_path(value=argument, workspace_root=workspace_root):
            return False
    return not expecting_path


def _safe_relative_path(
    *, value: str, workspace_root: str | os.PathLike[str] | None = None
) -> bool:
    if value in {"", "-"} or value.startswith("-"):
        return False
    if re.search(r"[;&|<>`$()]", value) or "\x00" in value:
        return False
    if "=" in value:
        return False
    if ":" in value and not (workspace_root is not None and re.match(r"^[A-Za-z]:[\\/]", value)):
        # Some tools encode an output target as ``format:path``. Treating that
        # as an ordinary relative filename could hide an absolute path.
        return False
    if workspace_root is not None:
        try:
            resolve_workspace_path(workspace_root, value)
        except (OSError, ValueError, WorkspaceBoundaryError):
            return False
        return True
    if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:[\\/]", value):
        return False
    parts = value.replace("\\", "/").split("/")
    return ".." not in parts


def _validate_json_schema(value: Any, schema: Mapping[str, Any], path: str = "$") -> bool:
    """Validate the small JSON Schema subset needed by injected MCP tools."""
    if not isinstance(schema, Mapping):
        return False
    expected = schema.get("type")
    if expected is not None:
        expected_types = expected if isinstance(expected, list) else [expected]
        if not any(_matches_json_type(value, candidate) for candidate in expected_types):
            return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if not isinstance(properties, Mapping):
            return False
        required = schema.get("required", [])
        if not isinstance(required, list) or any(not isinstance(name, str) for name in required):
            return False
        if any(name not in value for name in required):
            return False
        additional = schema.get("additionalProperties", True)
        if not isinstance(additional, (bool, Mapping)):
            return False
        for name, child in value.items():
            if name in properties:
                if not _validate_json_schema(child, properties[name], f"{path}.{name}"):
                    return False
            elif additional is False:
                return False
            elif isinstance(additional, Mapping) and not _validate_json_schema(
                child, additional, f"{path}.{name}"
            ):
                return False
    elif isinstance(value, list) and "items" in schema:
        items = schema["items"]
        if not isinstance(items, Mapping):
            return False
        if any(not _validate_json_schema(item, items, f"{path}[]") for item in value):
            return False
    return True


def _matches_json_type(value: Any, expected: Any) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return False


class StdioMCPServer:
    """Serve MCP JSON-RPC requests over bounded newline-delimited stdio."""

    def __init__(
        self,
        tool_handlers: Mapping[str, ToolSpec | Callable[[dict[str, Any]], Any]],
        *,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    ):
        if (
            not isinstance(max_message_bytes, int)
            or isinstance(max_message_bytes, bool)
            or max_message_bytes < 1
        ):
            raise ValueError("max_message_bytes must be a positive integer")
        self.max_message_bytes = max_message_bytes
        self._tools: dict[str, ToolSpec] = {}
        for name, definition in tool_handlers.items():
            if (
                not isinstance(name, str)
                or not name
                or not callable(
                    definition.handler if isinstance(definition, ToolSpec) else definition
                )
            ):
                raise ValueError("invalid_tool_definition")
            self._tools[name] = (
                definition if isinstance(definition, ToolSpec) else ToolSpec(definition)
            )
        self._initialized = False
        self._shutdown = False

    def dispatch(self, request: Any) -> dict[str, Any] | None:
        """Dispatch one decoded JSON value. Notifications return ``None``."""
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return self._error(None, -32600, "Invalid Request")
        method = request.get("method")
        if not isinstance(method, str):
            return self._error(request.get("id"), -32600, "Invalid Request")
        has_id = "id" in request
        request_id = request.get("id")
        if has_id and not (
            request_id is None
            or isinstance(request_id, str)
            or (isinstance(request_id, int) and not isinstance(request_id, bool))
        ):
            return self._error(None, -32600, "Invalid Request")
        params = request.get("params", {})
        if not isinstance(params, dict):
            return self._error(request_id if has_id else None, -32602, "Invalid params")

        if method == "initialize":
            if self._shutdown:
                return self._error(request_id if has_id else None, -32600, "Server is shut down")
            protocol = params.get("protocolVersion", PROTOCOL_VERSION)
            if not isinstance(protocol, str):
                return self._error(request_id if has_id else None, -32602, "Invalid params")
            self._initialized = True
            return (
                self._result(
                    request_id,
                    {
                        "protocolVersion": protocol,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    },
                )
                if has_id
                else None
            )

        if method == "notifications/initialized":
            return None
        if method == "exit":
            self._shutdown = True
            return None
        if method == "shutdown":
            self._shutdown = True
            return self._result(request_id, None) if has_id else None
        if method in {"tools/list", "tools/call"} and not self._initialized:
            return self._error(request_id if has_id else None, -32002, "Server not initialized")
        if method == "tools/list":
            tools = []
            for name, spec in self._tools.items():
                tools.append(
                    {
                        "name": name,
                        "description": spec.description,
                        "inputSchema": dict(
                            spec.input_schema or {"type": "object", "properties": {}}
                        ),
                    }
                )
            return self._result(request_id, {"tools": tools}) if has_id else None
        if method == "tools/call":
            return self._call_tool(request_id, params, respond=has_id)
        if method.startswith("notifications/") and not has_id:
            return None
        return self._error(request_id if has_id else None, -32601, "Method not found")

    def serve(self, input_stream: Any = None, output_stream: Any = None) -> None:
        """Read one JSON-RPC message per line until EOF or an ``exit`` notice."""
        source = input_stream if input_stream is not None else sys.stdin.buffer
        destination = output_stream if output_stream is not None else sys.stdout.buffer
        while True:
            raw, too_large = self._read_line(source)
            if raw is None:
                return
            if too_large:
                response = self._error(None, -32700, "Parse error")
            else:
                try:
                    request = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    response = self._error(None, -32700, "Parse error")
                else:
                    response = self.dispatch(request)
            if response is not None:
                encoded = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
                payload = (encoded + "\n").encode("utf-8")
                if len(payload) > self.max_message_bytes:
                    payload = (
                        json.dumps(
                            self._error(response.get("id"), -32603, "Response too large"),
                            separators=(",", ":"),
                        )
                        + "\n"
                    ).encode("utf-8")
                destination.write(payload)
                if hasattr(destination, "flush"):
                    destination.flush()
            if self._shutdown:
                return

    def _read_line(self, stream: Any) -> tuple[bytes | None, bool]:
        limit = self.max_message_bytes
        raw = stream.readline(limit + 1)
        if raw == b"" or raw == "":
            return None, False
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if len(raw) <= limit and raw.endswith(b"\n"):
            return raw.rstrip(b"\r\n"), False
        if len(raw) <= limit:
            return raw, False
        # Drain the rest of an oversized frame to keep the next frame aligned.
        while raw and not raw.endswith(b"\n"):
            raw = stream.readline(limit + 1)
            if isinstance(raw, str):
                raw = raw.encode("utf-8")
        return b"", True

    def _call_tool(
        self, request_id: Any, params: dict[str, Any], *, respond: bool = True
    ) -> dict[str, Any] | None:
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return self._error(request_id, -32602, "Invalid params") if respond else None
        spec = self._tools.get(name)
        if spec is None:
            return self._error(request_id, -32602, "Unknown tool") if respond else None
        schema = spec.input_schema or {"type": "object", "properties": {}}
        try:
            valid_arguments = _validate_json_schema(arguments, schema)
        except (TypeError, ValueError):
            valid_arguments = False
        if not valid_arguments:
            return self._error(request_id, -32602, "Invalid params") if respond else None
        try:
            value = spec.handler(arguments)
            text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except Exception:
            # Handler exceptions can contain user data or secrets. Keep them out
            # of protocol output and do not emit diagnostics on stdout.
            return (
                self._result(
                    request_id,
                    {
                        "content": [{"type": "text", "text": "Tool execution failed"}],
                        "isError": True,
                    },
                )
                if respond
                else None
            )
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if isinstance(value, dict):
            result["structuredContent"] = value
        return self._result(request_id, result) if respond else None

    @staticmethod
    def _result(request_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
