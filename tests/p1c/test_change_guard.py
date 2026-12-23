import hashlib

import pytest
from cmstack.change_guard import (
    ChangeGuard,
    LockedChangeError,
    PathScopeError,
    StaleSnapshotError,
)


def test_scope_allows_configured_paths_and_rejects_escape(tmp_path):
    source = tmp_path / "src" / "module.py"
    source.parent.mkdir()
    source.write_text("value = 1\n", encoding="utf-8")
    guard = ChangeGuard(tmp_path, ["src"])

    assert guard.capture(["src/module.py"]).files == {
        "src/module.py": hashlib.sha256(source.read_bytes()).hexdigest()
    }
    for path in ("../outside.py", "other/module.py"):
        with pytest.raises(PathScopeError):
            guard.capture([path])

    outside = tmp_path.parent / "outside.py"
    outside.write_text("secret\n", encoding="utf-8")
    link = tmp_path / "src" / "escape.py"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Symlinks are unavailable")
    with pytest.raises(PathScopeError):
        guard.capture(["src/escape.py"])


def test_preview_apply_and_stale_hash_detection(tmp_path):
    file = tmp_path / "src" / "app.py"
    file.parent.mkdir()
    file.write_text("value = 1\n", encoding="utf-8")
    guard = ChangeGuard(tmp_path, ["src"])
    snapshot = guard.capture(["src/app.py"])
    preview = guard.preview_patch("src/app.py", "value = 2\n", snapshot)

    assert "-value = 1" in preview.diff
    assert "+value = 2" in preview.diff
    guard.apply_patch(preview, "value = 2\n", snapshot)
    assert file.read_text(encoding="utf-8") == "value = 2\n"

    with pytest.raises(StaleSnapshotError, match="changed since snapshot"):
        guard.preview_patch("src/app.py", "value = 3\n", snapshot)


def test_file_and_region_locks_reject_changes(tmp_path):
    file = tmp_path / "src" / "contract.py"
    file.parent.mkdir()
    file.write_text("first\nlocked\nlast\n", encoding="utf-8")
    guard = ChangeGuard(tmp_path, ["src"])
    snapshot = guard.capture(["src/contract.py"])
    guard.lock_region("src/contract.py", 2, 2, "owned by generator")

    with pytest.raises(LockedChangeError, match="owned by generator"):
        guard.preview_patch("src/contract.py", "first\nchanged\nlast\n", snapshot)
    with pytest.raises(LockedChangeError):
        guard.preview_patch("src/contract.py", "first\ninserted\nlocked\nlast\n", snapshot)

    guard.lock_file("src/contract.py")
    with pytest.raises(LockedChangeError, match="File is locked"):
        guard.preview_patch("src/contract.py", "first\nlocked\nlast\nextra\n", snapshot)


def test_snapshot_round_trip_and_contract_drift(tmp_path):
    contract = tmp_path / "contracts" / "openapi.json"
    contract.parent.mkdir()
    contract.write_text('{"version": 1}\n', encoding="utf-8")
    guard = ChangeGuard(tmp_path, ["contracts"])
    snapshot = guard.capture(["contracts/openapi.json"])
    restored = type(snapshot).from_json(snapshot.to_json())

    assert restored == snapshot
    assert guard.contract_drift(restored) == []
    contract.write_text('{"version": 2}\n', encoding="utf-8")
    signals = guard.contract_drift(restored)
    assert [signal.path for signal in signals] == ["contracts/openapi.json"]
    assert signals[0].expected_sha256 != signals[0].actual_sha256


def test_dependency_conflicts_are_grouped_and_deterministic():
    conflicts = ChangeGuard.dependency_conflicts(
        {
            "worker": {"httpx": ">=0.27", "pydantic": ">=2"},
            "api": {"httpx": ">=0.28", "pydantic": ">=2"},
        }
    )

    assert len(conflicts) == 1
    assert conflicts[0].dependency == "httpx"
    assert conflicts[0].declarations == (("api", ">=0.28"), ("worker", ">=0.27"))
