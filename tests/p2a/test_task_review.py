import json
import os

import pytest
from cmstack.design_bridge import record_accepted_region
from cmstack.task_review import task_review, task_start


def _write(root, path, text):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def test_external_edits_scope_boundary_and_read_only_roundtrip(tmp_path):
    source = _write(tmp_path, "src/one.py", "one = 1\n")
    removed = _write(tmp_path, "other/page.vue", "removed")
    before = task_start({"allowed_paths": ["src"]}, tmp_path)
    assert before == task_start({"allowed_paths": ["src"]}, tmp_path)
    args = {"baseline": json.loads(json.dumps(before))}
    assert task_review(args, tmp_path)["status"] == "PASS"
    assert not (tmp_path / ".cmstack").exists()
    original = source.stat()
    source.write_text("one = 2\n", encoding="utf-8")
    os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
    removed.unlink()
    _write(tmp_path, "src/new.py", "new")
    _write(tmp_path, "src2/other.py", "outside")
    report = task_review(args, tmp_path)
    assert report == task_review(args, tmp_path)
    assert report["status"] == "FAIL"
    assert report["added"] == ["src/new.py", "src2/other.py"]
    assert report["removed"] == ["other/page.vue"]
    assert report["modified"] == ["src/one.py"]
    assert report["out_of_scope"] == ["other/page.vue", "src2/other.py"]
    assert report["changed_paths"] == sorted(
        [*report["added"], *report["removed"], *report["modified"]]
    )
    assert not (tmp_path / ".cmstack").exists()


def test_contract_creation_deletion_and_custom_override(tmp_path):
    _write(
        tmp_path,
        "cmstack.toml",
        '[contracts]\nopenapi="spec/api.json"\ntypescript="spec/client.ts"\n',
    )
    contract = _write(tmp_path, "spec/api.json", "{}")
    baseline = task_start({"allowed_paths": ["spec"]}, tmp_path)
    assert baseline["contracts"]["spec/client.ts"] is None
    contract.unlink()
    _write(tmp_path, "spec/client.ts", "export {}")
    report = task_review({"baseline": baseline}, tmp_path)
    assert report["status"] == "PASS"
    assert report["changed_contracts"] == ["spec/api.json", "spec/client.ts"]
    baseline = task_start({"allowed_paths": ["src"], "contracts": ["large.json"]}, tmp_path)
    _write(tmp_path, "large.json", " " * 300_000 + "{}")
    report = task_review({"baseline": baseline}, tmp_path)
    assert report["status"] == "FAIL"
    assert report["out_of_scope"] == report["changed_contracts"] == ["large.json"]


def test_original_locks_survive_external_registry_removal(tmp_path):
    _write(tmp_path, "cmstack.toml", '[boundaries]\ndesign=["ui/approved"]\n')
    source = _write(tmp_path, "web/page.vue", "top\naccepted text\nbottom\n")
    whole = _write(tmp_path, "web/styles.css", "original")
    record_accepted_region(
        tmp_path, "web/page.vue", start_line=2, end_line=2, reason="review notes"
    )
    record_accepted_region(tmp_path, "web/styles.css")
    baseline = task_start({"allowed_paths": ["."]}, tmp_path)
    assert "accepted text" not in json.dumps(baseline)
    assert "review notes" not in json.dumps(baseline)
    source.write_text("TOP\naccepted text\nbottom\n", encoding="utf-8")
    args = {"baseline": baseline}
    assert task_review(args, tmp_path)["status"] == "PASS"
    (tmp_path / "ui/approved/accepted-regions.json").unlink()
    report = task_review(args, tmp_path)
    assert report["lock_definitions_changed"] and report["status"] == "FAIL"
    assert not report["changed_locks"]
    whole.unlink()
    source.write_text("top\ninserted\naccepted text\nbottom\n", encoding="utf-8")
    report = task_review(args, tmp_path)
    assert report["changed_locks"] == ["web/page.vue", "web/styles.css"]
    assert report["status"] == "FAIL" and not report["out_of_scope"]


def test_external_changes_to_locked_lines_alone_fail(tmp_path):
    source = _write(tmp_path, "src/page.vue", "first\nsecond\nthird\n")
    record_accepted_region(tmp_path, "src/page.vue", start_line=2, end_line=3)
    baseline = task_start({"allowed_paths": ["src/page.vue"]}, tmp_path)
    source.write_text("first\nsecond\n", encoding="utf-8")
    report = task_review({"baseline": baseline}, tmp_path)
    assert report["changed_locks"] == ["src/page.vue"]
    assert not report["lock_definitions_changed"] and report["status"] == "FAIL"


def test_private_files_reports_and_caches_are_never_in_baseline(tmp_path):
    for path in [
        ".env",
        "src/secret.json",
        "src/credentials.py",
        "reports/before.json",
        "node_modules/a.js",
        "docs/p0-b-cmvue-design/design.md",
        ".cmstack/context-index.json",
        "src/__pycache__/copy.py",
        "uploads/file.py",
        "src/db.sqlite",
    ]:
        _write(tmp_path, path, "ignored")
    _write(tmp_path, "src/app.py", "source marker")
    baseline = task_start({"allowed_paths": ["src"]}, tmp_path)
    assert list(baseline["files"]) == ["src/app.py"]
    assert "source marker" not in json.dumps(baseline)
    _write(tmp_path, "reports/before.json", json.dumps(baseline))
    assert task_review({"baseline": baseline}, tmp_path)["changed_paths"] == []


@pytest.mark.parametrize(
    "bad",
    [
        "../other.py",
        r"src\..\outside.py",
        "C:/work/app.py",
        "/app.py",
        "reports/data.json",
        "src/secret.json",
        ".env",
        "",
        None,
        12,
    ],
)
def test_reject_untrusted_scope_contract_and_baseline(tmp_path, bad):
    with pytest.raises(ValueError):
        task_start({"allowed_paths": [bad]}, tmp_path)
    with pytest.raises(ValueError):
        task_start({"allowed_paths": ["src"], "contracts": [bad]}, tmp_path)
    baseline = task_start({"allowed_paths": ["src"]}, tmp_path)
    baseline["files"][bad] = "0" * 64
    with pytest.raises(ValueError):
        task_review({"baseline": baseline}, tmp_path)


def test_reject_missing_scope_and_malformed_baseline(tmp_path):
    for value in (None, [], "src"):
        with pytest.raises(ValueError):
            task_start({"allowed_paths": value}, tmp_path)
    with pytest.raises(ValueError, match="baseline"):
        task_review({"baseline": {"files": {}}}, tmp_path)
    _write(
        tmp_path, "design/accepted-regions.json", '[{"status":"accepted","path":"../outside.py"}]'
    )
    with pytest.raises(ValueError):
        task_start({"allowed_paths": ["src"]}, tmp_path)


def test_linked_paths_are_never_read(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    external = _write(tmp_path, "external/sample.py", "outside")
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(external.parent), str(root / "src"))
    else:
        (root / "src").symlink_to(external.parent, target_is_directory=True)
    baseline = task_start({"allowed_paths": ["web"]}, root)
    assert not baseline["files"]
    with pytest.raises(ValueError):
        task_start({"allowed_paths": ["src/sample.py"]}, root)
    with pytest.raises(ValueError):
        task_start({"allowed_paths": ["web"], "contracts": ["src/sample.py"]}, root)
