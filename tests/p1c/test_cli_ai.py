import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cmstack.ai_tools import guard_preview, guard_snapshot, module_generate, run_tool, tool_specs
from cmstack.change_guard import ChangeGuard, GuardSnapshot, LockedChangeError, PathScopeError
from cmstack.mcp_stdio import StdioMCPServer

ROOT = Path(__file__).resolve().parents[2]


def test_shared_tools_enforce_workspace_and_guard_write(tmp_path):
    (tmp_path / "cmstack.toml").write_text("[application]\n", encoding="utf-8")
    source = tmp_path / "packages" / "demo.py"
    source.parent.mkdir()
    source.write_text("value = 1\n", encoding="utf-8")

    snapshot = guard_snapshot({"paths": ["packages/demo.py"]}, tmp_path)
    preview = guard_preview(
        {
            "path": "packages/demo.py",
            "snapshot": snapshot,
            "new_text": "value = 2\n",
            "write": True,
        },
        tmp_path,
    )
    assert preview["written"] is True
    assert source.read_text(encoding="utf-8") == "value = 2\n"

    try:
        run_tool("guard.snapshot", {"paths": ["../outside.py"]}, tmp_path)
    except ValueError as exc:
        assert "outside" in str(exc)
    else:
        raise AssertionError("workspace traversal was accepted")


def test_module_generate_dry_run_reads_json_file(tmp_path):
    (tmp_path / "cmstack.toml").write_text("[application]\n", encoding="utf-8")
    declaration = {
        "id": "invoices",
        "title": "Invoices",
        "fields": [{"name": "number", "type": "string"}],
    }
    request = tmp_path / "request.json"
    request.write_text(json.dumps(declaration), encoding="utf-8")
    result = module_generate({"declaration": "request.json", "dry_run": True}, tmp_path)
    assert result["dry_run"] is True
    assert "cmstack.toml" in result["files"]
    assert not (tmp_path / "modules" / "invoices.json").exists()


def test_cli_context_and_mcp_share_tool_registration(tmp_path):
    (tmp_path / "cmstack.toml").write_text("[application]\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("owner scoped item permissions\n", encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT / "packages/cmstack/src"))
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "cmstack.cli",
            "ai",
            "context",
            "search",
            "owner",
            "--workspace",
            str(tmp_path),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    output = json.loads(completed.stdout)
    assert output["hits"][0]["path"] == "README.md"
    assert {"context.search", "guard.preview", "lab.finish"} <= set(tool_specs(tmp_path))


def test_cli_preview_by_default_and_no_implicit_json_writes(tmp_path):
    (tmp_path / "cmstack.toml").write_text("[application]\n")
    spec = {"id": "stock", "title": "Stock", "fields": [{"name": "sku"}]}
    source_path = str(ROOT / "packages/cmstack/src")
    existing_pythonpath = os.environ.get("PYTHONPATH")
    pythonpath = os.pathsep.join(
        path for path in (source_path, existing_pythonpath) if path
    )
    result = subprocess.run(
        [sys.executable, "-m", "cmstack.cli", "ai", "module", "generate", "-"],
        input=json.dumps(spec),
        text=True,
        cwd=tmp_path,
        env=dict(os.environ, PYTHONPATH=pythonpath),
        capture_output=True,
        check=True,
    )
    assert json.loads(result.stdout)["dry_run"] is True
    assert not (tmp_path / "modules").exists()
    with pytest.raises(ValueError):
        module_generate({"declaration": spec, "write": True, "dry_run": True}, tmp_path)
    snapshot = guard_snapshot({"paths": ["page.vue"]}, tmp_path)
    args = {"input": {"path": "page.vue", "new_text": "draft", "snapshot": snapshot, "write": True}}
    assert not guard_preview(args, tmp_path)["written"]
    assert not (tmp_path / "page.vue").exists()


def test_accepted_design_is_enforced_in_cli_and_mcp_guard(tmp_path):
    (tmp_path / "page.vue").write_text("one\ntwo\nthree\nfour\n")
    (tmp_path / "other.vue").touch()
    spec = {"status": "approved", "pages": ["page.vue"], "password": "hidden-value"}
    (tmp_path / "spec.json").write_text(json.dumps(spec))
    run_tool("design.import", {"source": "spec.json"}, tmp_path)
    assert "hidden-value" not in json.dumps(run_tool("design.inspect", {}, tmp_path))
    run_tool("design.accept", {"path": "other.vue"}, tmp_path)
    run_tool("design.accept", {"path": "page.vue", "start_line": 3, "end_line": 3}, tmp_path)
    snapshot = guard_snapshot({"paths": ["page.vue"]}, tmp_path)
    args = {"snapshot": snapshot, "path": "page.vue", "allowed_paths": ["page.vue"]}
    guard_preview({**args, "new_text": "new\ntwo\nthree\nfour\n"}, tmp_path)
    for text in ["one\ntwo\nchanged\nfour\n", "prefix\none\ntwo\nthree\nfour\n"]:
        with pytest.raises(LockedChangeError):
            tool_specs(tmp_path)["guard.preview"].handler({**args, "new_text": text, "write": True})
    assert (tmp_path / "page.vue").read_text() == "one\ntwo\nthree\nfour\n"


def test_guard_check_revalidates_scope_and_reports_conflicts(tmp_path):
    file = tmp_path / "api.json"
    file.write_text("{}")
    snapshot = guard_snapshot({"paths": ["api.json"]}, tmp_path)
    file.write_text('{"changed":true}')
    report = run_tool(
        "guard.check",
        {"snapshot": snapshot, "proposals": {"alpha": {"vue": "3.5"}, "beta": {"vue": "3.6"}}},
        tmp_path,
    )
    assert report["status"] == "CONFLICT"
    assert report["contract_drift"][0]["path"] == "api.json"
    assert report["dependency_conflicts"][0]["dependency"] == "vue"
    with pytest.raises(PathScopeError):
        ChangeGuard(tmp_path, ["src"]).contract_drift(GuardSnapshot({"api.json": None}))


def test_stdio_invalid_args_and_private_files(tmp_path):
    server = StdioMCPServer(tool_specs(tmp_path))
    server.dispatch({"jsonrpc": "2.0", "id": 1, "method": "initialize"})

    def call(name, arguments):
        return server.dispatch(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )

    assert call("context.search", {"query": 23})["error"]["code"] == -32602
    assert call("quality.check", {"command": "echo"})["error"]["code"] == -32602
    assert call("module.generate", {"declaration": "-"})["result"]["isError"]
    for path in (
        ".env",
        ".local/db.json",
        "logs/export.json",
        "docs/p0-b-cmvue-design/a.md",
        "credentials.json",
        "production/orders.json",
        "backup.sql",
        "data/users.csv",
    ):
        assert call("guard.snapshot", {"paths": [path]})["result"]["isError"]
    source = tmp_path / "sample.py"
    source.write_text("password = 'sensitive-example'\n")
    snapshot = guard_snapshot({"paths": ["sample.py"]}, tmp_path)
    diff = guard_preview({"snapshot": snapshot, "path": "sample.py", "new_text": ""}, tmp_path)
    assert "sensitive-example" not in diff["diff"]


def test_forged_lab_workspace_rejected_before_running(tmp_path):
    run_tool(
        "lab.start",
        {"task": "crud", "run_id": "sample", "target_workspace": ".", "output": "run.json"},
        tmp_path,
    )
    run_path = tmp_path / "run.json"
    record = json.loads(run_path.read_text())
    record["workspace"] = str(tmp_path.parent)
    run_path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="outside"):
        run_tool("lab.finish", {"run_file": "run.json", "tests": ['test=["pytest"]']}, tmp_path)
    assert json.loads(run_path.read_text())["finished_at"] is None
