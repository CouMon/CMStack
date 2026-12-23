import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cmstack.change_guard import LockedChangeError
from cmstack.studio_engine import StudioEngine, StudioEngineError

REPO = Path(__file__).resolve().parents[2]
SFC_TOOL = REPO / "packages/cmvue/studio/sfc.mjs"
VUE_MODULE_ROOT = REPO / "apps/reference/web"


def make_workspace(tmp_path: Path) -> Path:
    (tmp_path / "cmstack.toml").write_text(
        '[frontend]\nsource = "web/src"\n[boundaries]\ndesign = ["design"]\n',
        encoding="utf-8",
    )
    (tmp_path / "web/src/pages").mkdir(parents=True)
    (tmp_path / "design").mkdir()
    (tmp_path / "design/design-spec.json").write_text(
        json.dumps({"status": "approved", "tokens": {"brand-primary": "#123456"}}),
        encoding="utf-8",
    )
    source = tmp_path / "web/src/pages/Page.vue"
    source.write_text(
        "<template>\n  <button class=\"old\">Save</button>\n</template>\n",
        encoding="utf-8",
    )
    return source


def engine(root: Path) -> StudioEngine:
    return StudioEngine(
        root,
        ["web/src/pages"],
        sfc_tool=SFC_TOOL,
        vue_module_root=VUE_MODULE_ROOT,
    )


def reviewed_text_change(studio: StudioEngine) -> dict:
    path = "web/src/pages/Page.vue"
    button = next(
        item for item in studio.dispatch("locate", {"path": path})["elements"] if item["tag"] == "button"
    )
    return studio.dispatch(
        "preview",
        {
            "path": path,
            "node_id": button["id"],
            "operation": {"kind": "set_text", "value": "Recovered"},
        },
    )


def test_interrupted_source_replace_is_recovered_without_rewriting_source(tmp_path, monkeypatch):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    preview = reviewed_text_change(studio)

    def interrupt(_mutate):
        raise KeyboardInterrupt

    monkeypatch.setattr(studio, "_write_state", interrupt)
    with pytest.raises(KeyboardInterrupt):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )

    assert "Recovered" in source.read_text(encoding="utf-8")
    assert (tmp_path / ".cmstack/studio/recovery.json").is_file()

    recovered = engine(tmp_path)
    versions = recovered.dispatch("versions")["versions"]
    assert len(versions) == 1
    assert versions[0]["after_sha256"] == preview["new_sha256"]
    assert recovered.dispatch("recovery_status")["status"] == "clean"
    assert not (tmp_path / ".cmstack/studio/recovery.json").exists()


def test_recovery_does_not_overwrite_source_changed_after_interruption(tmp_path, monkeypatch):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    preview = reviewed_text_change(studio)

    def interrupt(_mutate):
        raise KeyboardInterrupt

    monkeypatch.setattr(studio, "_write_state", interrupt)
    with pytest.raises(KeyboardInterrupt):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )

    source.write_text(
        "<template>\n  <button class=\"user-edit\">User edit</button>\n</template>\n",
        encoding="utf-8",
    )
    recovered = engine(tmp_path)
    assert "User edit" in source.read_text(encoding="utf-8")
    assert recovered.dispatch("versions")["versions"] == []
    status = recovered.dispatch("recovery_status")
    assert status["status"] == "clean"
    assert status["conflicts"][0]["status"] == "source_changed_after_write"


def test_recovered_version_can_rollback_and_guard_still_blocks_locked_source(tmp_path, monkeypatch):
    source = make_workspace(tmp_path)
    studio = engine(tmp_path)
    preview = reviewed_text_change(studio)

    def interrupt(_mutate):
        raise KeyboardInterrupt

    monkeypatch.setattr(studio, "_write_state", interrupt)
    with pytest.raises(KeyboardInterrupt):
        studio.dispatch(
            "apply",
            {"review_id": preview["review_id"], "reviewed_sha256": preview["new_sha256"]},
        )

    recovered = engine(tmp_path)
    version_id = recovered.dispatch("versions")["versions"][0]["id"]
    rollback = recovered.dispatch("rollback", {"version_id": version_id})
    recovered.dispatch(
        "apply",
        {"review_id": rollback["review_id"], "reviewed_sha256": rollback["new_sha256"]},
    )
    assert "Save</button>" in source.read_text(encoding="utf-8")

    (tmp_path / "design/accepted-regions.json").write_text(
        json.dumps(
            {
                "regions": [
                    {
                        "path": "web/src/pages/Page.vue",
                        "status": "accepted",
                        "start_line": 2,
                        "end_line": 2,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    locked = engine(tmp_path)
    with pytest.raises(LockedChangeError):
        reviewed_text_change(locked)


@pytest.mark.skipif(os.name != "nt", reason="Windows process liveness regression")
def test_windows_lock_liveness_uses_bounded_child_process(tmp_path, monkeypatch):
    """A live owner is protected and an exited owner can be reclaimed."""
    make_workspace(tmp_path)
    studio = engine(tmp_path)
    lock = studio._state_lock_path("web/src/pages/Page.vue")
    lock.parent.mkdir(parents=True, exist_ok=True)
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    try:
        lock.write_text(
            json.dumps({"pid": child.pid, "created_at": "2026-01-01T00:00:00+00:00"}),
            encoding="utf-8",
        )
        monkeypatch.setattr(
            "cmstack.studio_engine.os.kill",
            lambda *_args: (_ for _ in ()).throw(
                AssertionError("Windows lock probing must not call os.kill")
            ),
        )
        with pytest.raises(StudioEngineError, match="Another Studio write is in progress"):
            studio._acquire_lock("web/src/pages/Page.vue")
    finally:
        child.terminate()
        child.wait(timeout=5)

    reclaimed = studio._acquire_lock("web/src/pages/Page.vue")
    try:
        assert reclaimed == lock
        assert json.loads(lock.read_text(encoding="utf-8"))["pid"] == os.getpid()
    finally:
        reclaimed.unlink(missing_ok=True)
