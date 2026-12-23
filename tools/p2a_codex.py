"""Verify a local CMStack wheel using the installed Codex app-server and stdio MCP."""

import argparse
import hashlib
import json
import os
import platform
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / ".local/p2a-codex"
TOOLS = {"context.search", "module.generate", "guard.snapshot", "guard.preview", "quality.check"}
TEST = "tests/test_codex_sample.py"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(run, wheel, evidence):
    app, home, temp, site = (run / name for name in ("app", "home", "tmp", "site"))
    for directory in (app, home, temp):
        directory.mkdir()
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "COMSPEC", "PATH", "PATHEXT", "WINDIR")
        if key in os.environ
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        CODEX_HOME=str(home),
        TEMP=str(temp),
        TMP=str(temp),
        TMPDIR=str(temp),
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
    )

    def execute(*command):
        result = subprocess.run(
            command,
            cwd=app,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        require(not result.returncode, f"{command[1]} failed with exit code {result.returncode}")
        return result.stdout.strip()

    codex = shutil.which("codex")
    require(codex, "Codex executable unavailable")
    evidence["client"] = execute(codex, "--version")
    evidence["wheel"] = {"name": wheel.name, "sha256": sha(wheel.read_bytes())}
    execute(
        sys.executable,
        "-m",
        "pip",
        "--isolated",
        "install",
        "--no-index",
        "--no-deps",
        "--disable-pip-version-check",
        "--target",
        str(site),
        str(wheel),
    )
    env["PYTHONPATH"] = str(site)
    version, location = execute(
        sys.executable, "-c", "import cmstack; print(cmstack.__version__); print(cmstack.__file__)"
    ).splitlines()
    require(Path(location).resolve().is_relative_to(site), "Wrong framework import location")
    evidence["wheel"]["version"] = version
    execute(sys.executable, "-m", "cmstack.cli", "create", ".", "--name", "codex-desk")
    (app / "tests").mkdir(exist_ok=True)
    (app / TEST).write_bytes(
        (
            "from pathlib import Path\n\nimport cmstack\n\n\n"
            "def test_codexwheelprobe():\n"
            f'    assert cmstack.__version__ == "{version}"\n'
            '    assert Path(cmstack.__file__).resolve().is_relative_to(Path.cwd().parent / "site")\n'
        ).encode()
    )
    (home / "config.toml").write_text(
        f"""model_provider = "fixture"
check_for_update_on_startup = false
[model_providers.fixture]
name = "fixture"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
[mcp_servers.cmstack]
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = ["-m", "cmstack.cli", "ai", "mcp"]
cwd = {json.dumps(str(app), ensure_ascii=False)}
[mcp_servers.cmstack.env]
PYTHONPATH = {json.dumps(str(site), ensure_ascii=False)}
PYTHONNOUSERSITE = "1"
PYTHONUTF8 = "1"
""",
        encoding="utf-8",
    )
    return codex, app, env


@contextmanager
def rpc(codex, app, env):
    with subprocess.Popen(
        [codex, "app-server", "--stdio"],
        cwd=app,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
    ) as process:
        inbox = queue.Queue()

        def read():
            for line in process.stdout:
                inbox.put(line)
            inbox.put(None)

        threading.Thread(target=read, daemon=True).start()
        sequence = 0

        def request(method, **params):
            nonlocal sequence
            msg = {"method": method, "params": params}
            if method != "initialized":
                sequence += 1
                msg["id"] = sequence
            print(json.dumps(msg), file=process.stdin, flush=True)
            if "id" not in msg:
                return
            deadline = time.monotonic() + 60
            while True:
                try:
                    line = inbox.get(timeout=max(0, deadline - time.monotonic()))
                except queue.Empty as exc:
                    raise RuntimeError(f"{method} timed out") from exc
                require(line, f"{method} ended without a reply")
                response = json.loads(line)
                if response.get("id") != sequence or "method" in response:
                    continue
                if "error" in response:
                    raise RuntimeError(f"{method} RPC error {response['error']['code']}")
                return response["result"]

        try:
            yield request
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                process.kill()
                raise RuntimeError("Codex shutdown timed out") from None
        require(process.returncode == 0, "Codex exited unsuccessfully")


def probe(request, app, env, evidence):
    hello = request(
        "initialize",
        clientInfo={"name": "cmstack_probe", "version": "1.0"},
        capabilities={"experimentalApi": True},
    )
    require(Path(hello["codexHome"]).resolve() == Path(env["CODEX_HOME"]), "Codex home mismatch")
    request("initialized")
    thread = request("thread/start", ephemeral=True, cwd=str(app))
    require(thread["modelProvider"] == "fixture", "Unexpected provider")
    thread_id = thread["thread"]["id"]
    status = request("mcpServerStatus/list", threadId=thread_id, serverName="cmstack")
    (server,) = status["data"]
    info = server["serverInfo"]
    require(
        server["runtimeStatus"] == "connected" and not server.get("httpUrl"),
        "No connected stdio server",
    )
    require(
        info["name"] == "cmstack" and info["version"] == evidence["wheel"]["version"],
        "MCP version mismatch",
    )
    evidence["server"] = {
        "name": info["name"],
        "version": info["version"],
        "runtimeStatus": server["runtimeStatus"],
        "tools": sorted(server["tools"]),
    }
    require(TOOLS.issubset(server["tools"]), "Required MCP tool unavailable")

    def call(tool, **arguments):
        result = request(
            "mcpServer/tool/call",
            threadId=thread_id,
            server="cmstack",
            tool=tool,
            arguments=arguments,
        )
        require(not result.get("isError"), f"{tool} returned isError")
        data = result["structuredContent"]
        require(data == json.loads(result["content"][0]["text"]), f"{tool} payload mismatch")
        return data

    calls = evidence["calls"] = {}
    found = call("context.search", query="test_codexwheelprobe", max_files=5)
    hits = [hit["path"] for hit in found["hits"]]
    require(TEST in hits and not found["stale"], "Search missed synthetic test")
    calls["context.search"] = {"paths": hits, "stale": found["stale"]}
    declaration = {
        "id": "orders",
        "title": "Orders",
        "fields": [{"name": "quantity", "label": "Quantity", "type": "integer"}],
    }
    before = (app / "cmstack.toml").read_bytes()
    plan = call("module.generate", declaration=declaration, dry_run=True)
    require(
        plan["module_id"] == "orders"
        and plan["dry_run"] is True
        and "modules/orders.json" in plan["files"],
        "Unexpected module plan",
    )
    require(
        (app / "cmstack.toml").read_bytes() == before
        and not (app / "modules/orders.json").exists(),
        "Preview changed registration",
    )
    calls["module.generate"] = {
        "dry_run": True,
        "files": plan["files"],
        "registration_unchanged": True,
    }
    target = app / TEST
    old = target.read_bytes()
    snapshot = call("guard.snapshot", paths=[TEST], allowed_paths=["tests"])
    require(snapshot["snapshot"]["files"] == {TEST: sha(old)}, "Snapshot hash mismatch")
    calls["guard.snapshot"] = snapshot["snapshot"]
    new = old.decode() + '    assert cmstack.__name__ == "cmstack"\n'
    preview = call(
        "guard.preview", path=TEST, allowed_paths=["tests"], snapshot=snapshot, new_text=new
    )
    require(
        preview["written"] is False
        and target.read_bytes() == old
        and preview["old_sha256"] == sha(old)
        and preview["new_sha256"] == sha(new.encode())
        and "+    assert cmstack.__name__" in preview["diff"],
        "Guard preview mismatch",
    )
    calls["guard.preview"] = preview
    quality = call("quality.check", changed_paths=[TEST])
    calls["quality.check"] = {
        **quality,
        "checks": [
            {key: item[key] for key in ("id", "status", "evidence")} for item in quality["checks"]
        ],
    }
    require(
        quality["changed_paths"] == [TEST]
        and quality["status"] == "PASS"
        and {item["id"] for item in quality["checks"] if item["status"] == "PASS"}
        == {"pytest", "ruff"},
        "Fixture pytest or Ruff unconfirmed",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--record", action="store_true", help="Save a new report under reports/p2a")
    args = parser.parse_args()
    SCRATCH.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=SCRATCH))
    evidence = {
        "status": "UNVERIFIED",
        "run_id": run.name,
        "utc": datetime.now(UTC).isoformat(),
        "platform": platform.system(),
        "python": platform.python_version(),
        "transport": "codex app-server --stdio / mcpServer/tool/call",
        "model_turns": 0,
    }
    try:
        codex, app, env = fixture(run, args.wheel.resolve(), evidence)
        with rpc(codex, app, env) as request:
            probe(request, app, env, evidence)
        evidence["status"] = "PASS"
    except RuntimeError as exc:
        evidence["reason"] = str(exc)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        evidence["reason"] = type(exc).__name__
    text = json.dumps(evidence, indent=2) + "\n"
    if args.record:
        path = ROOT / f"reports/p2a/codex-{run.name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as out:
            out.write(text)
        print(path.relative_to(ROOT).as_posix())
    print(text, end="")
    return int(evidence["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
