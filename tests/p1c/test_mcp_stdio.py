import io
import json

import pytest
from cmstack.mcp_stdio import (
    StdioMCPServer,
    ToolSpec,
    WorkspaceBoundaryError,
    command_is_allowed,
    resolve_workspace_path,
)


def _request(method, params=None, request_id=1):
    value = {"jsonrpc": "2.0", "method": method}
    if request_id is not ...:
        value["id"] = request_id
    if params is not None:
        value["params"] = params
    return value


def _decode_lines(raw):
    return [json.loads(line) for line in raw.getvalue().decode().splitlines()]


def test_initialize_tools_list_and_tool_call():
    server = StdioMCPServer(
        {
            "echo": ToolSpec(
                lambda arguments: {"message": arguments["message"]},
                description="Echo a message",
                input_schema={"type": "object", "properties": {"message": {"type": "string"}}},
            ),
        }
    )
    requests = [
        _request("initialize", {"protocolVersion": "2024-11-05"}),
        _request("notifications/initialized", request_id=...),
        _request("tools/list", {}, request_id=2),
        _request("tools/call", {"name": "echo", "arguments": {"message": "hello"}}, 3),
    ]
    source = io.BytesIO(b"".join(json.dumps(item).encode() + b"\n" for item in requests))
    destination = io.BytesIO()

    server.serve(source, destination)

    responses = _decode_lines(destination)
    assert responses[0]["result"]["protocolVersion"] == "2024-11-05"
    assert responses[0]["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert responses[1]["id"] == 2
    assert responses[1]["result"]["tools"][0]["name"] == "echo"
    assert responses[1]["result"]["tools"][0]["inputSchema"]["properties"]["message"]
    assert responses[2]["id"] == 3
    assert responses[2]["result"]["structuredContent"] == {"message": "hello"}
    assert json.loads(responses[2]["result"]["content"][0]["text"]) == {"message": "hello"}


def test_tool_call_requires_initialization_and_hides_handler_exception():
    server = StdioMCPServer(
        {"secret": lambda _: (_ for _ in ()).throw(RuntimeError("token=hidden"))}
    )

    early = server.dispatch(_request("tools/list"))
    assert early["error"]["code"] == -32002

    server.dispatch(_request("initialize"))
    failed = server.dispatch(_request("tools/call", {"name": "secret", "arguments": {}}))
    assert failed["result"]["isError"] is True
    assert "hidden" not in json.dumps(failed)


def test_tool_call_validates_minimal_input_schema_before_handler():
    calls = []
    server = StdioMCPServer(
        {
            "create": ToolSpec(
                lambda arguments: calls.append(arguments) or {"ok": True},
                input_schema={
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "count": {"type": "integer"}},
                    "required": ["name"],
                    "additionalProperties": False,
                },
            )
        }
    )
    server.dispatch(_request("initialize"))

    assert (
        server.dispatch(_request("tools/call", {"name": "create", "arguments": {}}))["error"][
            "code"
        ]
        == -32602
    )
    assert (
        server.dispatch(_request("tools/call", {"name": "create", "arguments": {"name": 7}}))[
            "error"
        ]["code"]
        == -32602
    )
    assert (
        server.dispatch(
            _request("tools/call", {"name": "create", "arguments": {"name": "ok", "extra": 1}})
        )["error"]["code"]
        == -32602
    )
    assert server.dispatch(
        _request("tools/call", {"name": "create", "arguments": {"name": "ok", "count": 2}})
    )["result"]["structuredContent"] == {"ok": True}
    assert calls == [{"name": "ok", "count": 2}]


def test_tools_call_notification_executes_once_and_is_silent():
    calls = []
    server = StdioMCPServer(
        {
            "record": ToolSpec(
                lambda arguments: calls.append(arguments) or {"recorded": True},
                input_schema={"type": "object", "required": ["value"]},
            )
        }
    )
    source = io.BytesIO(
        json.dumps(_request("initialize")).encode()
        + b"\n"
        + json.dumps(
            _request("tools/call", {"name": "record", "arguments": {"value": "event"}}, ...)
        ).encode()
        + b"\n"
    )
    destination = io.BytesIO()

    server.serve(source, destination)

    responses = _decode_lines(destination)
    assert len(responses) == 1
    assert responses[0]["result"]["serverInfo"]["name"] == "cmstack"
    assert calls == [{"value": "event"}]


def test_stdio_handles_malformed_and_oversized_frames_without_losing_alignment():
    server = StdioMCPServer({}, max_message_bytes=256)
    source = io.BytesIO(
        b"{bad json}\n" + b"x" * 300 + b"\n" + json.dumps(_request("initialize")).encode() + b"\n"
    )
    destination = io.BytesIO()

    server.serve(source, destination)

    responses = _decode_lines(destination)
    assert len(responses) == 3
    assert responses[0]["error"]["code"] == -32700
    assert responses[1]["error"]["code"] == -32700
    assert responses[2]["result"]["serverInfo"]["name"] == "cmstack"


def test_stdio_bounds_handler_response_size():
    server = StdioMCPServer({"large": lambda _: "x" * 2048}, max_message_bytes=512)
    source = io.BytesIO(
        json.dumps(_request("initialize")).encode()
        + b"\n"
        + json.dumps(_request("tools/call", {"name": "large", "arguments": {}})).encode()
        + b"\n"
    )
    destination = io.BytesIO()

    server.serve(source, destination)

    responses = _decode_lines(destination)
    assert responses[0]["result"]["serverInfo"]["name"] == "cmstack"
    assert responses[1]["error"]["message"] == "Response too large"
    assert all(len(line) <= 512 for line in destination.getvalue().splitlines())


def test_notifications_have_no_response_and_shutdown_stops_reading():
    server = StdioMCPServer({})
    source = io.BytesIO(
        json.dumps(_request("initialize")).encode()
        + b"\n"
        + json.dumps(_request("shutdown")).encode()
        + b"\n"
        + json.dumps(_request("initialize", request_id=3)).encode()
        + b"\n"
    )
    destination = io.BytesIO()

    server.serve(source, destination)

    responses = _decode_lines(destination)
    assert len(responses) == 2
    assert responses[1]["result"] is None


def test_protocol_output_does_not_use_process_stdout(capsys):
    server = StdioMCPServer({"echo": lambda args: args})
    source = io.BytesIO(
        json.dumps(_request("initialize")).encode()
        + b"\n"
        + json.dumps(_request("tools/call", {"name": "echo", "arguments": {"x": 1}})).encode()
        + b"\n"
    )
    server.serve(source, io.BytesIO())
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_workspace_path_policy_rejects_traversal(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace / "inside.txt").write_text("ok", encoding="utf-8")

    assert resolve_workspace_path(workspace, "inside.txt") == workspace / "inside.txt"
    with pytest.raises(WorkspaceBoundaryError):
        resolve_workspace_path(workspace, "../outside/secret.txt")


def test_workspace_path_policy_rejects_symlink_escape(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = workspace / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(WorkspaceBoundaryError):
        resolve_workspace_path(workspace, "escape/secret.txt")


def test_command_policy_is_exact_and_never_interprets_shell_text():
    allowed = ("pytest", "ruff")
    assert command_is_allowed(["pytest", "-q"], allowed)
    assert command_is_allowed("ruff check packages", allowed)
    assert not command_is_allowed("python -c 'print(1)'", allowed)
    assert not command_is_allowed("pytest; rm -rf .", allowed)
    assert not command_is_allowed("C:/tools/pytest.exe", allowed)
    assert not command_is_allowed("'unterminated", allowed)


def test_command_policy_rejects_output_escape_options_and_paths(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    allowed = ("pytest",)

    assert command_is_allowed(["pytest", "--junitxml", "reports/results.xml"], allowed, workspace)
    assert command_is_allowed(["pytest", str(workspace / "results.xml")], allowed, workspace)
    assert not command_is_allowed(["pytest", "--junitxml", "../outside.xml"], allowed, workspace)
    assert not command_is_allowed(["pytest", "--output=/tmp/out.txt"], allowed, workspace)
    assert not command_is_allowed(["pytest", "--output"], allowed, workspace)
    assert not command_is_allowed(["pytest", "--write=outside.txt"], allowed, workspace)
    assert not command_is_allowed(["pytest", "-o", "cache_dir=/tmp/out"], allowed, workspace)
    assert not command_is_allowed(["pytest", "-o/tmp/out"], allowed, workspace)
    assert not command_is_allowed(["pytest", "-I/tmp/out"], allowed, workspace)
