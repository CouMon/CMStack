"""Evidence gaps, short-lived processes and PID reuse must remain distinguishable."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


def load(name):
    staged = Path(__file__).with_name(name + ".py")
    if staged.exists():
        spec = importlib.util.spec_from_file_location("staged_" + name, staged)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    return __import__("tools.certify." + name, fromlist=[name])


collector = load("collector")
summarizer = load("summarize")


def stat(start):
    return "11 (postgres) " + " ".join(["S", "10", *(["0"] * 17), str(start)])


@pytest.fixture
def proc(tmp_path, monkeypatch):
    directory = tmp_path / "11"
    directory.mkdir()
    for name, text in {
        "stat": stat(42), "cgroup": "0::/cert/pg.service", "comm": "postgres",
        "smaps_rollup": "Pss: 3 kB\nRss: 4 kB\n", "cmdline": "postgres\0worker\0",
    }.items():
        (directory / name).write_text(text)
    monkeypatch.setattr(collector, "Path", lambda value: tmp_path if value == "/proc" else Path(value))
    monkeypatch.setattr(collector.os, "readlink", lambda path: "/usr/bin/postgres")
    return directory


def test_partial_identity_is_retained_when_process_disappears(proc):
    (proc / "cgroup").unlink()
    info, error = collector.process_identity(11)
    assert info is None
    assert error["status"] == "UNRESOLVED_IDENTITY"
    assert error["stage"] == "cgroup"
    assert error["partial_identity"]["start_ticks"] == 42
    assert error["partial_identity"]["executable"] == "/usr/bin/postgres"


def test_exit_after_identity_does_not_erase_it_or_report_zero_pss(proc):
    info, error = collector.process_identity(11)
    assert error is None
    (proc / "smaps_rollup").unlink()
    observation = collector.process_memory(info)
    assert observation["start_ticks"] == 42
    assert observation["executable"] == "/usr/bin/postgres"
    assert observation["rss_bytes"] is None and observation["pss_bytes"] is None
    assert observation["memory_observation"]["status"] == "UNAVAILABLE"


def test_pid_reuse_during_identity_is_unresolved(proc, monkeypatch):
    def changed(path):
        (proc / "stat").write_text(stat(99))
        return "/usr/bin/postgres"

    monkeypatch.setattr(collector.os, "readlink", changed)
    info, error = collector.process_identity(11)
    assert info is None
    assert error["stage"] == "identity_recheck"
    assert error["error_type"] == "ValueError"


def test_new_pid_memory_cannot_be_attached_to_an_old_identity(proc):
    info, _ = collector.process_identity(11)
    (proc / "stat").write_text(stat(99))
    result = collector.process_memory(info)
    assert result["pss_bytes"] is None
    assert result["memory_observation"]["status"] == "UNAVAILABLE"


def test_identity_for_every_pid_precedes_host_and_smaps_reads(tmp_path, monkeypatch):
    for name, value in {"cgroup.procs": "11\n12\n", "memory.current": "123456",
                        "memory.peak": "234567", "memory.swap.current": "0",
                        "cpu.stat": "usage_usec 1", "memory.events": "oom 0",
                        "memory.stat": "file 9000"}.items():
        (tmp_path / name).write_text(value)
    events = []

    def identity(pid):
        events.append("identity" + str(pid))
        return {"pid": pid}, None

    def memory(info):
        events.append("memory" + str(info["pid"]))
        return info

    monkeypatch.setattr(collector, "process_identity", identity)
    monkeypatch.setattr(collector, "process_memory", memory)
    monkeypatch.setattr(collector, "host_snapshot", lambda: events.append("host") or {})
    row = collector.snapshot(tmp_path, previous_pids={11})
    assert events[:2] == ["identity11", "identity12"]
    assert row["pids"] == [11, 12] and len(row["processes"]) == 2
    assert row["memory_bytes"] == 123456 and row["memory_stat"]["file"] == 9000


def rows():
    return [{"sequence": i, "phase": "idle_before", "monotonic_ns": 1 + i * 250_000_000,
        "wall_time": 1700000000 + i * 0.25, "memory_bytes": 123000000 + i,
        "memory_peak_bytes": 124000000, "swap_bytes": 0, "cpu": {"usage_usec": i * 100},
        "events": {}, "memory_stat": {"file": 50000000}, "pids": [11],
        "host": {"memory_available_bytes": 500000000, "pswpin": 0, "pswpout": 0, "oom_kill": 0},
        "processes": [{"pid": 11, "start_ticks": 42, "executable": "/usr/bin/postgres",
                       "cgroup": "0::/cert/pg.service"}]} for i in range(3)]


def summarize(tmp_path, samples):
    path = tmp_path / "samples.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in samples))
    units = [{"pid": 11, "start_ticks": 42, "executable": "/usr/bin/postgres",
              "cgroup": "/sys/fs/cgroup/cert/pg.service"}]
    return summarizer.summarize_samples(path, units)[0]["idle_before"]


@pytest.mark.parametrize("condition", ["unidentified_child", "unknown_exe", "duplicate", "outside", "moved"])
def test_identity_gaps_and_membership_violations_still_block(tmp_path, condition):
    samples = rows()
    row = samples[1]
    if condition == "unidentified_child":
        row["pids"].append(12)
    elif condition == "unknown_exe":
        row["processes"][0]["executable"] = "/usr/bin/node"
    elif condition == "duplicate":
        row["processes"].append(dict(row["processes"][0]))
    elif condition == "outside":
        row["processes"][0]["cgroup"] = "0::/outside"
    else:
        row["processes"][0]["enumerated_cgroups"] = ["/sys/fs/cgroup/other"]
    phase = summarize(tmp_path, samples)
    assert phase["missing_services"] or phase["unexpected_processes"]
    if condition == "unidentified_child":
        assert phase["unresolved_process_identities"] == [12]


def test_missing_pss_never_changes_full_cgroup_memory_or_identity(tmp_path):
    samples = rows()
    samples[1]["processes"][0].update(pss_bytes=None, rss_bytes=None,
                                    memory_observation={"status": "UNAVAILABLE"})
    phase = summarize(tmp_path, samples)
    assert phase["max_memory_bytes"] == 123000002
    assert phase["memory_stat_at_end"]["file"] == 50000000
    assert phase["unavailable_process_memory_diagnostics"] == 1
    assert not phase["unexpected_processes"] and not phase["missing_services"]


def test_exporter_keeps_legacy_unidentified_pids_and_failed_verdict(tmp_path):
    staged = Path(__file__).with_name("export_process_inventory.py")
    script = staged if staged.exists() else Path.cwd() / ".local/r1-vm/export_process_inventory.py"
    formal = tmp_path / "reports/r1/linux-formal"
    connection = tmp_path / "reports/r1/connection"
    server = tmp_path / "evidence/server"
    for path in (formal, connection, server):
        path.mkdir(parents=True)
    archive = formal / "legacy-public.tar.gz"
    archive.write_bytes(b"sealed test fixture")
    unit = {"pid": 11, "start_ticks": 42, "executable": "/usr/bin/postgres",
            "cgroup": "/sys/fs/cgroup/cert/pg.service", "role": "postgres", "name": "pg.service"}
    samples = rows()
    samples[1]["pids"].append(12)
    for row in samples:
        row["processes"][0].update(ppid=1, name="postgres", command="postgres", rss_bytes=4000, pss_bytes=3000)
    samples.append({"collector_finished": True, "samples": 3})
    source = server / "samples.jsonl"
    source.write_text("\n".join(json.dumps(row) for row in samples))
    (server / "public-state.json").write_text(json.dumps({"initial_inventory": [unit]}))
    (server / "evidence-manifest.json").write_text(json.dumps({"files": [{"path": "samples.jsonl",
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]}))
    (connection / "legacy-control.json").write_text(json.dumps({"state": "DETACHED_CLIENT_EXITED",
        "smoke": False, "public_archive": str(archive.relative_to(tmp_path)),
        "public_archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}))
    (formal / "legacy-recomputed.json").write_text(json.dumps({"results": [{"run_id": "test", "spec": {},
        "status": "FAIL", "evidence_directory": "evidence", "integrity": {"raw_evidence": True,
        "complete_process_tree": False}}]}))
    subprocess.run([sys.executable, str(script), "legacy"], cwd=tmp_path, check=True, capture_output=True)
    result = json.loads((formal / "legacy-processes.json").read_text())
    assert result["inventory_status"] == "INCOMPLETE" and result["original_run_status"] == "FAIL"
    assert result["unresolved_process_observations"][0]["pid"] == 12
    assert "UNRESOLVED:1:12" in (formal / "legacy-processes.csv").read_text(encoding="utf-8-sig")
