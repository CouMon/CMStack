import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from cmstack import __version__
from cmstack.ai_tools import tool_specs
from cmstack.build import _is_runtime_file
from cmstack.manifest import matches_version
from cmstack.mcp_stdio import SERVER_VERSION

ROOT = Path(__file__).resolve().parents[2]


def cli(root, *args, expected=0, data=None):
    result = subprocess.run(
        [sys.executable, "-m", "cmstack.cli", *args],
        cwd=root,
        input=json.dumps(data, ensure_ascii=False).encode(),
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == expected, (result.stdout, result.stderr)
    return result.stdout.decode("utf-8").strip()


def test_release_identity_and_optional_module_compatibility(tmp_path):
    core = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf8"))["project"]
    assert core["version"] == __version__ == SERVER_VERSION == "0.2.3"
    assert cli(tmp_path, "--version") == f"cmstack {__version__}"
    modules = json.loads((ROOT / "packages/modules/catalog.json").read_bytes())["modules"]
    assert len(modules) == 10
    for module in modules:
        assert matches_version(__version__, module["manifest"]["core"])
    assert _is_runtime_file("vendor/cmstack-0.2.3-py3-none-any.whl")
    assert not _is_runtime_file("vendor/cmstack-0.2.2-py3-none-any.whl")
    assert _is_runtime_file("vendor/cmstack_module_tasks-0.1.0-py3-none-any.whl")


def test_cli_mcp_start_review_and_utf8_diagnostics(tmp_path):
    page = tmp_path / "README.md"
    page.write_text("发票 invoice", encoding="utf8")
    tools = tool_specs(tmp_path)
    before = json.loads(cli(tmp_path, "ai", "task", "start", "--scope", "src"))
    assert tools["task.start"].handler({"allowed_paths": ["src"]}) == before
    result = json.loads(cli(tmp_path, "ai", "context", "search", "发票", "--diagnostics"))
    assert result["metrics"]["read_files"] == 1
    assert result["hits"][0]["excerpt"] == "发票 invoice"
    for name in ("index", "status", "search"):
        args = {"query": "发票"} if name == "search" else {}
        call = tools[f"context.{name}"].handler
        assert "metrics" not in call(args)
        assert call({**args, "diagnostics": True})["metrics"]["cache_hit"]
    page.write_text("external change", encoding="utf8")
    report = json.loads(cli(tmp_path, "ai", "task", "review", "-", expected=1, data=before))
    assert report["out_of_scope"] == ["README.md"]
    assert tools["task.review"].handler({"baseline": before}) == report


def test_starter_generation_preview_explicit_write_and_collision(tmp_path):
    config = tmp_path / "cmstack.toml"
    config.write_text("[application]\n", encoding="utf8")
    command = ("ai", "module", "generate", "--name", "orders")
    preview = json.loads(cli(tmp_path, *command))
    generate = tool_specs(tmp_path)["module.generate"].handler
    assert preview == generate({"name": "orders"})
    assert preview["dry_run"] and not (tmp_path / "modules").exists()
    with pytest.raises(ValueError):
        generate({"name": "orders", "declaration": {}, "write": True})
    result = json.loads(cli(tmp_path, *command, "--write"))
    assert not result["dry_run"] and all((tmp_path / path).is_file() for path in preview["files"])
    original = config.read_bytes()
    assert json.loads(cli(tmp_path, *command, "--write", expected=2))["error"]
    assert config.read_bytes() == original
