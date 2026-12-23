"""Probe a local Windows Antigravity CLI without using a signed-in profile or a model."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path


def isolated_environment(home: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")}
    for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP"):
        env[key] = str(home)
    env.update(
        PATH=str(Path(env["SYSTEMROOT"]) / "System32"),
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        NO_PROXY="127.0.0.1,localhost",
        PYTHONUTF8="1",
    )
    return env


def probe(agy: Path, cmstack: Path, root: Path) -> dict:
    home = root / "home"
    app = root / "synthetic app"
    home.mkdir()
    app.mkdir()
    env = isolated_environment(home)

    def run(*command, messages=()):
        payload = b"".join((json.dumps(msg) + "\n").encode() for msg in messages)
        return subprocess.run(
            command, cwd=app, env=env, input=payload, capture_output=True, check=True, timeout=20
        ).stdout

    def rpc(i, method, **params):
        return {"jsonrpc": "2.0", "id": i, "method": method, "params": params}

    def results(data):
        return {msg["id"]: msg for line in data.splitlines() if "id" in (msg := json.loads(line))}

    args = ["ai", "mcp", "--workspace", str(app)]
    server = {"command": str(cmstack), "args": args}
    config = {**server, "enabledTools": ["context.status"]}
    for path, label in [(home / ".gemini/config", "profile"), (app / ".agents", "workspace")]:
        path.mkdir(parents=True)
        (path / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {f"cmstack-{label}": config}}), encoding="utf-8"
        )
    version = run(agy, "--version").decode().strip()
    listing = run(agy, "mcp", "list")
    listed = all(key in listing for key in (b"cmstack-profile", b"stdio", b"ai mcp --workspace"))
    acp = results(
        run(
            agy,
            "acp",
            "--stdio",
            "--disable-telemetry",
            "--include-default-customizations=false",
            "--cloud_code_endpoint",
            "http://127.0.0.1:1",
            messages=[
                rpc(
                    1,
                    "initialize",
                    protocolVersion=1,
                    clientCapabilities={},
                    clientInfo={"name": "cmstack-check", "version": "1"},
                ),
                rpc(
                    2,
                    "session/new",
                    cwd=str(app),
                    mcpServers=[{**server, "name": "cmstack-acp", "env": []}],
                ),
            ],
        )
    )
    error = acp[2].get("error", {})
    direct = results(
        run(
            cmstack,
            *args,
            messages=[
                rpc(
                    1,
                    "initialize",
                    protocolVersion="2024-11-05",
                    capabilities={},
                    clientInfo={"name": "cmstack-control", "version": "1"},
                ),
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                rpc(2, "tools/list"),
                rpc(3, "tools/call", name="context.status", arguments={}),
            ],
        )
    )
    tools = [tool["name"] for tool in direct[2]["result"]["tools"]]
    call = direct[3]["result"]
    ok = "context.status" in tools and not call.get("isError") and bool(call.get("content"))
    return {
        "status": "UNVERIFIED",
        "antigravity_cli": version,
        "isolated_profile_stdio_listed": listed,
        "workspace_entry_in_shell_list": b"cmstack-workspace" in listing,
        "acp_initialized": acp[1].get("result", {}).get("protocolVersion") == 1,
        "acp_session_error_code": error.get("code"),
        "acp_authentication_required": "auth" in error.get("message", "").lower(),
        "antigravity_mcp_connection": "UNVERIFIED",
        "antigravity_tool_call": "UNVERIFIED",
        "direct_stdio_control": {
            "server": direct[1]["result"]["serverInfo"],
            "tool_count": len(tools),
            "context.status": "PASS" if ok else "FAIL",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agy", type=Path, required=True)
    parser.add_argument("--cmstack", type=Path, required=True)
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[1] / ".local/p2a-antigravity"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as work:
        report = probe(args.agy.resolve(strict=True), args.cmstack.resolve(strict=True), Path(work))
    print(json.dumps(report, indent=2))
    if not report["isolated_profile_stdio_listed"] or not report["acp_initialized"]:
        return 1
    return 0 if report["direct_stdio_control"]["context.status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
