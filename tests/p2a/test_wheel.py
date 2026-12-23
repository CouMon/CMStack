import json

import pytest

from tools import p2a_wheel as core


@pytest.fixture
def payloads():
    old = {
        core.INIT: b'"""Core"""\n__version__ = "0.2.2"\n',
        core.CLI: b'if command == "serve": run()\n',
        core.audit.NOTICE: (
            b"CMStack 0.2.2 scaffold.\nPython cmstack 0.2.2: cmstack-0.2.2.dist-info/licenses/LICENSE"
        ),
        "cmstack/application.py": b"def start(): pass\n",
        "cmstack-0.2.2.dist-info/METADATA": b"Name: cmstack\nVersion: 0.2.2\nRequires-Python: >=3.11\n",
        "cmstack-0.2.2.dist-info/RECORD": b"old",
        "cmstack-0.2.2.dist-info/licenses/LICENSE": b"MIT",
    }
    new = {k.replace("0.2.2", "0.2.3"): v.replace(b"0.2.2", b"0.2.3") for k, v in old.items()}
    new[core.REVIEW] = b"def review(): pass\n"
    new[core.CLI] += b'if command == "review": review()\n'
    new["cmstack-0.2.3.dist-info/RECORD"] = b"new"
    return old, new


def test_only_version_changes_in_runtime(payloads):
    diff = core.compare(*payloads)
    assert diff["runtime_python"] == {"identical": 1, "changes": {core.INIT: "version_only"}}
    assert diff["development_python"]["changes"] == {core.REVIEW: "added"}
    assert diff["shared_cli"]["changes"] == {core.CLI: "modified"}


@pytest.mark.parametrize(
    ("path", "change", "error"),
    [
        (core.INIT, b'__version__ = "0.2.3"\n', "version constant"),
        (core.CLI, b'if command == "serve": review()\n', "serve body"),
        (core.REVIEW, None, "task_review"),
        (core.audit.NOTICE, b"", "notices"),
        ("cmstack/application.py", None, "runtime"),
        ("cmstack/new.py", b"import os", "runtime"),
        ("cmstack-0.2.3.dist-info/licenses/LICENSE", b"changed", "dist-info"),
        ("cmstack-0.2.3.dist-info/entry_points.txt", b"changed", "dist-info"),
        ("cmstack-0.2.3.dist-info/METADATA", b"Requires-Dist: new\n", "requirements"),
    ],
)
def test_rejects_unexpected_drift(payloads, path, change, error):
    old, new = payloads
    if change is None:
        del new[path]
    else:
        new[path] = change
    with pytest.raises(ValueError, match=error):
        core.compare(old, new)


@pytest.mark.parametrize("fault", ["p1b", "p1c", "identical"])
def test_historical_wheels_are_distinct_and_match_reports(tmp_path, monkeypatch, fault):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    name = core.OLD + core.TAG
    hashes = {}
    for phase in ("p1b", "p1c"):
        path = tmp_path / "dist" / phase / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"same" if fault == "identical" else phase.encode())
        hashes[phase] = core.audit.sha256(path)
        if phase == fault:
            path.write_bytes(b"drift")
    reports = {
        "p1b/wheel-content-check.json": {name: {"sha256": hashes["p1b"]}},
        "p1c/wheels.json": {
            "wheels": {name: {"sha256": hashes["p1c"], "p1b_sha256": hashes["p1b"]}}
        },
    }
    for filename, data in reports.items():
        report = tmp_path / "reports" / filename
        report.parent.mkdir(parents=True)
        report.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Core hash"):
        core.build(tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_existing_delivery_is_preserved(tmp_path):
    existing = tmp_path / "LICENSE"
    existing.write_bytes(b"previous")
    with pytest.raises(ValueError, match="empty output"):
        core.build(tmp_path)
    assert existing.read_bytes() == b"previous"
