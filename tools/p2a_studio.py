"""Replay the CMStudio v1 client contract against a temporary, synthetic application."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from cmstack import __version__

PAGE = "web/src/Page.vue"
SCOPE = ["web/src"]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def replay(app):
    (archive,) = files("cmstack").joinpath("templates", "vendor").glob("cmvue-ui-*.tgz")
    (app / "vendor").mkdir()
    (app / "vendor" / archive.name).write_bytes(archive.read_bytes())
    page = app / PAGE
    page.parent.mkdir(parents=True)
    original = "<template>\n  <h1>Reviewed</h1>\n  <p>Draft</p>\n</template>\n"
    page.write_bytes(original.encode())
    (app / "cmstack.toml").write_text('[boundaries]\ndesign = ["ui/design"]\n')
    (app / "web/package.json").write_text(
        json.dumps({"dependencies": {"@cmvue/ui": f"file:../vendor/{archive.name}"}})
    )
    spec = {
        "status": "approved",
        "tokens": {"example": "synthetic"},
        "layout": {"id": "shell"},
        "pages": [{"id": "example", "layout": {"regions": ["heading", "body"]}}],
    }
    (app / "reviewed.json").write_text(json.dumps(spec))

    def cli(*args, data="", code=0):
        proc = subprocess.run(
            [sys.executable, "-m", "cmstack.cli", "ai", *args],
            cwd=app,
            env={**os.environ, "PYTHONUTF8": "1"},
            input=data,
            encoding="utf-8",
            capture_output=True,
            timeout=30,
        )
        require(proc.returncode == code, f"Unexpected exit {proc.returncode} for {args[:2]}")
        return proc.stdout

    def mcp(*calls):
        frames = [
            {"id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"method": "notifications/initialized"},
            {"id": 2, "method": "tools/list"},
        ]
        for index, (name, args) in enumerate(calls, 3):
            frames.append(
                {"id": index, "method": "tools/call", "params": {"name": name, "arguments": args}}
            )
        wire = "".join(json.dumps({"jsonrpc": "2.0", **frame}) + "\n" for frame in frames)
        replies = [json.loads(line) for line in cli("mcp", data=wire).splitlines()]
        require([r["id"] for r in replies] == list(range(1, len(calls) + 3)), "MCP frame IDs")
        tools = {item["name"] for item in replies[1]["result"]["tools"]}
        require(all(name in tools for name, _ in calls), "Missing MCP tool")
        return [reply["result"] for reply in replies[2:]]

    receipt = json.loads(cli("design", "import", "reviewed.json"))
    require(receipt["changed"] and receipt["path"] == "ui/design/design-spec.json", "Import")
    snapshot = json.loads(cli("guard", "snapshot", PAGE, "--scope", *SCOPE))
    patch = {
        "path": PAGE,
        "allowed_paths": SCOPE,
        "snapshot": snapshot,
        "new_text": original.replace("Draft", "Revised"),
    }
    rejected = {**patch, "write": True, "new_text": original.replace("Reviewed", "Changed")}
    accepted, inspected, denied, proposed = mcp(
        ("design.accept", {"path": PAGE, "start_line": 2, "end_line": 2}),
        ("design.inspect", {}),
        ("guard.preview", rejected),
        ("guard.preview", patch),
    )
    bridge = inspected["structuredContent"]
    require(bridge == json.loads(cli("design", "inspect")), "CLI and MCP differ")
    require(
        bridge["spec_approved"]
        and bridge["spec"] == spec
        and all(bridge[k] == spec[k] for k in ("tokens", "pages", "layout")),
        "Design data",
    )
    require(bridge["accepted_regions"] == [accepted["structuredContent"]["region"]], "Region")
    require(
        bridge["studio"]["schema_version"] == bridge["schema_version"] == 1
        and bridge["studio"]["page_layouts"][0]["layout"] == "/pages/0/layout"
        and bridge["studio"]["tokens_origin"] == "approved_spec"
        and bridge["studio"]["guard_regions_path"] == accepted["structuredContent"]["path"],
        "Studio contract",
    )
    versions = {c["import_path"]: c["package_version"] for c in bridge["components"]}
    require(versions.get("@cmvue/ui/button") and versions.get("@cmvue/ui/field"), "CMVue")
    preview = proposed["structuredContent"]
    require(
        denied.get("isError")
        and not preview["written"]
        and page.read_bytes() == original.encode()
        and "+  <p>Revised</p>" in preview["diff"],
        "Lock or preview failed",
    )
    apply = ["guard", "preview", "--input", "-", "--write"]
    written = json.loads(cli(*apply, data=json.dumps(patch)))
    stale = json.loads(cli(*apply, data=json.dumps(patch), code=2))
    require(
        written == {**preview, "written": True}
        and written["new_sha256"] == hashlib.sha256(page.read_bytes()).hexdigest()
        and page.read_bytes() == patch["new_text"].encode()
        and stale["error"]["type"] == "StaleSnapshotError",
        "Write or stale baseline",
    )
    return {
        "status": "PASS",
        "core": __version__,
        "studio": bridge["studio"],
        "component_versions": versions,
        "cli_mcp_inspect_equal": True,
        "accepted_regions": bridge["accepted_regions"],
        "guard_preview": preview,
        "locked_write_rejected": True,
        "stale_write_rejected": True,
        "written_sha256": written["new_sha256"],
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cmstudio-") as directory:
        print(json.dumps(replay(Path(directory)), indent=2))
