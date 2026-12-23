"""Replay generation and guarded editing using the installed cmstack command in a fresh app."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "examples/invoice-desk/invoices.request.json"
VIEW = "web/src/modules/invoices/InvoicesView.vue"


def demo(app: Path):
    bin_dir = Path(sys.executable).parent
    cli = shutil.which("cmstack", path=str(bin_dir))
    if not cli:
        raise SystemExit("Run with the Python environment containing the installed cmstack wheel")
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1"}
    env.pop("PYTHONPATH", None)
    env["PATH"] = str(bin_dir) + os.pathsep + env["PATH"]
    timings = []

    def command(*args, data=None, code=0, parse=True):
        start = time.perf_counter()
        proc = subprocess.run(
            [cli, *args],
            cwd=app,
            env=env,
            capture_output=True,
            encoding="utf-8",
            input=data if isinstance(data, str) else json.dumps(data),
            timeout=90,
        )
        timings.append(
            {
                "command": list(args),
                "exit_code": proc.returncode,
                "ms": round((time.perf_counter() - start) * 1000, 2),
            }
        )
        if proc.returncode != code:
            raise RuntimeError(
                f"Unexpected exit {proc.returncode} for {args}: {proc.stderr[-600:]} {proc.stdout[:250]}"
            )
        return json.loads(proc.stdout) if parse else proc.stdout

    app.mkdir(parents=True, exist_ok=True)
    if not any(app.iterdir()):
        command("create", ".", "--name", "invoice-desk", parse=False)
    if not (app / "cmstack.toml").is_file() or (app / VIEW).exists():
        raise ValueError("Choose an empty directory or a fresh cmstack create application")
    request = app / SPEC.name
    if not request.exists():
        shutil.copyfile(SPEC, request)
    assert request.read_bytes() == SPEC.read_bytes()
    assert "license =" not in (app / "pyproject.toml").read_text(encoding="utf-8")
    assert (app / "THIRD_PARTY_NOTICES.txt").is_file()
    plan = command("ai", "module", "generate", SPEC.name)
    assert plan["dry_run"] and not (app / VIEW).exists()
    frames = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {
            "id": 3,
            "method": "tools/call",
            "params": {"name": "module.generate", "arguments": {"declaration": SPEC.name}},
        },
        {"id": 4, "method": "tools/call", "params": {"name": "design.inspect", "arguments": {}}},
        {"id": 5, "method": "tools/call", "params": {"name": "lab.list", "arguments": {}}},
        {
            "id": 6,
            "method": "tools/call",
            "params": {"name": "context.search", "arguments": {"query": "application"}},
        },
    ]
    wire = "".join(json.dumps({"jsonrpc": "2.0", **f}) + "\n" for f in frames)
    messages = [
        json.loads(line) for line in command("ai", "mcp", data=wire, parse=False).splitlines()
    ]
    assert [m["id"] for m in messages] == list(range(1, 7))
    results = [m["result"] for m in messages]
    names = [t["name"] for t in results[1]["tools"]]
    assert results[2]["structuredContent"] == plan and not (app / VIEW).exists()
    components = results[3]["structuredContent"]["components"]
    assert len(components) >= 2 and all(c["purpose"] and c["examples"] for c in components)
    assert len(json.loads(results[4]["content"][0]["text"])) == 4
    assert results[5]["structuredContent"]["hits"]
    written = command("ai", "module", "generate", SPEC.name, "--write")
    assert not written["dry_run"] and all((app / p).is_file() for p in plan["files"])
    view = app / VIEW
    before = view.read_bytes().decode()
    title = '<h2 id="invoices-title">Invoices</h2>'
    assert before.count(title) == 1
    after = before.replace(title, title.replace(">Invoices<", ">Invoice register<"))
    scope = ["--scope", "web/src/modules/invoices"]
    snapshot = command("ai", "guard", "snapshot", VIEW, *scope)
    patch = {"path": VIEW, "snapshot": snapshot, "new_text": after}
    preview = ["ai", "guard", "preview", "--input", "-", *scope]
    proposed = command(*preview, data=patch)
    assert not proposed["written"] and view.read_bytes().decode() == before
    applied = command(*preview, "--write", data=patch)
    assert applied["written"] and applied["diff"] == proposed["diff"]
    assert applied["new_sha256"] == hashlib.sha256(view.read_bytes()).hexdigest()
    stale = command(*preview, "--write", data=patch, code=2)
    assert stale["error"]["type"] == "StaleSnapshotError"
    drift = command(
        "ai",
        "guard",
        "check",
        "--input",
        "-",
        data={
            "snapshot": snapshot,
            "proposals": {"first": {"vue": "3.5.47"}, "second": {"vue": "3.5.46"}},
        },
        code=1,
    )
    assert drift["contract_drift"] and drift["dependency_conflicts"]
    line = next(i for i, text in enumerate(after.splitlines(), 1) if "Invoice register" in text)
    command(
        "ai",
        "design",
        "accept",
        VIEW,
        "--start-line",
        str(line),
        "--end-line",
        str(line),
        "--reason",
        "Demonstration of a protected application heading",
    )
    patch.update(snapshot=command("ai", "guard", "snapshot", VIEW, *scope), new_text=before)
    locked = command(*preview, "--write", data=patch, code=2)
    assert locked["error"]["type"] == "LockedChangeError"
    duplicate = command("ai", "module", "generate", SPEC.name, "--write", code=2)
    assert (
        "already registered" in duplicate["error"]["message"]
        and view.read_bytes().decode() == after
    )
    context = command("ai", "context", "search", "invoices amount_cents", "--max-files", "5")
    assert context["hits"] and not context["stale"]
    return {
        "status": "PASS",
        "module": written,
        "cli_mcp_preview_equal": True,
        "mcp_tools": names,
        "mcp_server": results[0]["serverInfo"],
        "component_exports": [c["import_path"] for c in components],
        "applied": applied,
        "rejected": [stale, locked, duplicate],
        "drift_example": drift,
        "context_paths": [hit["path"] for hit in context["hits"]],
        "timings_including_process_start": timings,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("application", type=Path)
    args = parser.parse_args()
    print(json.dumps(demo(args.application.resolve()), indent=2))
