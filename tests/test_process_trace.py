"""Kernel evidence supplements races only with a complete, unambiguous lineage."""

import hashlib
import json
from pathlib import Path

import pytest

from tools.certify.process_trace import EVENTS, audit, parse_trace
from tools.certify.summarize import summarize_samples


def line(at, kind, detail, actor=11):
    return f"        postgres-{actor} [000] ..... {at}: {kind}: {detail}\n"


@pytest.fixture
def evidence(tmp_path):
    parent = {
        "pid": 11,
        "start_ticks": 42,
        "executable": "/usr/bin/postgres",
        "cgroup": "0::/cert/pg.service",
        "identity_observed_monotonic_ns": 10_100_000_000,
    }
    units = [
        {
            "pid": 11,
            "start_ticks": 42,
            "executable": "/usr/bin/postgres",
            "cgroup": "/sys/fs/cgroup/cert/pg.service",
        }
    ]
    events = [
        line("9.000000", "tracing_mark_write", "CMSTACK_TRACE_START"),
        line(
            "10.900000", "task_newtask", "pid=12 comm=postgres clone_flags=1200000 oom_score_adj=0"
        ),
        line(
            "10.900010",
            "sched_process_fork",
            "comm=postgres pid=11 child_comm=postgres child_pid=12",
        ),
        line("11.000100", "sched_process_exit", "comm=postgres pid=12 prio=120", 12),
        line("12.000000", "tracing_mark_write", "CMSTACK_TRACE_END"),
    ]
    rows = []
    for seq, begin, end in [
        (0, 10_000_000_000, 10_200_000_000),
        (1, 11_000_000_000, 11_010_000_000),
        (2, 11_500_000_000, 11_600_000_000),
    ]:
        row = {
            "sequence": seq,
            "snapshot_begin_ns": begin,
            "snapshot_end_ns": end,
            "monotonic_ns": end - 1000,
            "wall_time": 1_700_000_000 + end / 1e9,
            "phase": "idle_before",
            "memory_bytes": 123000000 + seq,
            "memory_peak_bytes": 124000000,
            "swap_bytes": 0,
            "memory_stat": {"file": 50000000},
            "cpu": {"usage_usec": seq * 100},
            "events": {},
            "host": {"memory_available_bytes": 500000000, "pswpin": 0, "pswpout": 0, "oom_kill": 0},
            "pids": [11],
            "processes": [parent | {"identity_observed_monotonic_ns": begin + 1000}],
        }
        rows.append(row)
    rows[1]["pids"].append(12)
    rows[1]["process_failures"] = [
        {
            "pid": 12,
            "error_type": "FileNotFoundError",
            "errno": 2,
            "stage": "stat",
            "partial_identity": {"pid": 12},
            "enumerated_cgroups": ["/sys/fs/cgroup/cert/pg.service"],
        }
    ]
    rows.append({"collector_finished": True, "samples": 3})
    return tmp_path, units, events, rows


def save(evidence, **receipt_changes):
    folder, units, events, rows = evidence
    raw = "".join(events).encode()
    (folder / "process-events.trace").write_bytes(raw)
    receipt = {
        "protocol": 1,
        "errors": [],
        "clock": "local [mono]",
        "events": EVENTS,
        "stats": {
            "cpu0": {
                "entries": "0",
                "overrun": "0",
                "commit overrun": "0",
                "dropped events": "0",
                "read events": str(len(events)),
            }
        },
        "trace_sha256": hashlib.sha256(raw).hexdigest(),
    }
    receipt.update(receipt_changes)
    (folder / "process-trace.json").write_text(json.dumps(receipt))
    (folder / "samples.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    return audit(folder, units)


def test_actual_fork_exit_evidence_supplements_proc_race_without_changing_memory(evidence):
    result = save(evidence)
    assert result["valid"] and list(result["resolutions"]) == ["1:12"]
    resolved = result["resolutions"]["1:12"]
    assert resolved["executable"] == "/usr/bin/postgres"
    assert resolved["start_ticks"] is None and resolved["pss_bytes"] is None
    assert resolved["ancestry"]["direct_parent_identity"]["pid"] == 11
    folder, units, _, rows = evidence
    phases, complete = summarize_samples(folder / "samples.jsonl", units, result)
    assert complete
    assert phases["idle_before"]["max_memory_bytes"] == 123000002
    assert phases["idle_before"]["lifecycle_resolved_processes"] == [12]
    assert not phases["idle_before"]["missing_services"]
    assert rows[1]["process_failures"][0]["error_type"] == "FileNotFoundError"
    legacy = summarize_samples(folder / "samples.jsonl", units)[0]["idle_before"]
    assert legacy["unresolved_process_identities"] == [12]


@pytest.mark.parametrize(
    "cause",
    ["overflow", "unread", "count", "clock", "hash", "reader", "marker", "truncated", "malformed"],
)
def test_incomplete_or_corrupt_trace_never_resolves_identity(evidence, cause):
    folder, units, events, rows = evidence
    if cause == "marker":
        events.pop()
    elif cause == "truncated":
        rows.pop()
    elif cause == "malformed":
        events.insert(1, "CPU: 0 [LOST 1 EVENTS]\n")
    save(evidence)
    receipt = json.loads((folder / "process-trace.json").read_text())
    if cause == "overflow":
        receipt["stats"]["cpu0"]["overrun"] = "1"
    elif cause == "unread":
        receipt["stats"]["cpu0"]["entries"] = "1"
    elif cause == "count":
        receipt["stats"]["cpu0"]["read events"] = "99"
    elif cause == "clock":
        receipt["clock"] = "[local] mono"
    elif cause == "hash":
        receipt["trace_sha256"] = "0" * 64
    elif cause == "reader":
        receipt["errors"] = ["OSError"]
    (folder / "process-trace.json").write_text(json.dumps(receipt))
    result = audit(folder, units)
    assert not result["valid"] and not result["resolutions"]


@pytest.mark.parametrize(
    "event,detail",
    [
        ("sched_process_exec", "filename=/usr/bin/node pid=12 old_pid=12"),
        ("sched_process_exec", "filename=/usr/bin/postgres pid=12 old_pid=12"),
        (
            "cgroup_attach_task",
            "dst_root=0 dst_id=55 dst_level=2 dst_path=/outside pid=12 comm=postgres",
        ),
    ],
)
def test_exec_or_cgroup_movement_between_samples_is_a_failure(evidence, event, detail):
    evidence[2].insert(3, line("10.950000", event, detail, 12))
    result = save(evidence)
    assert not result["valid"] and not result["resolutions"]


@pytest.mark.parametrize(
    "cause",
    [
        "unknown_parent",
        "pid_reuse",
        "thread",
        "permission",
        "wrong_group",
        "partial_conflict",
        "no_exit",
        "main_pid",
    ],
)
def test_ambiguous_or_unproven_exit_keeps_original_gap(evidence, cause):
    _, units, events, rows = evidence
    if cause == "unknown_parent":
        events[1] = events[1].replace("postgres-11", "postgres-99")
        events[2] = events[2].replace("postgres-11", "postgres-99").replace("pid=11", "pid=99")
    elif cause == "pid_reuse":
        events[4:4] = [
            line(
                "11.001000",
                "task_newtask",
                "pid=12 comm=postgres clone_flags=1200000 oom_score_adj=0",
            ),
            line(
                "11.001010",
                "sched_process_fork",
                "comm=postgres pid=11 child_comm=postgres child_pid=12",
            ),
            line("11.002000", "sched_process_exit", "comm=postgres pid=12 prio=120", 12),
        ]
    elif cause == "thread":
        events[1] = events[1].replace("1200000", "3d0f00")
    elif cause == "permission":
        rows[1]["process_failures"][0].update(error_type="PermissionError", errno=13)
    elif cause == "wrong_group":
        rows[1]["process_failures"][0]["enumerated_cgroups"] = ["/sys/fs/cgroup/other"]
    elif cause == "partial_conflict":
        rows[1]["process_failures"][0]["partial_identity"]["executable"] = "/usr/bin/node"
    elif cause == "no_exit":
        events.pop(3)
    else:
        units.append(units[0] | {"pid": 12})
    result = save(evidence)
    assert not result["resolutions"]
    phase = summarize_samples(evidence[0] / "samples.jsonl", units, result)[0]["idle_before"]
    assert 12 in phase["unresolved_process_identities"]


def test_parser_does_not_accept_partial_or_unrecognized_lines(tmp_path):
    path = Path(tmp_path) / "events.trace"
    path.write_text("partial event")
    with pytest.raises(ValueError):
        parse_trace(path)


def test_exit_before_snapshot_requires_new_child_since_previous_absence(evidence):
    _, units, events, rows = evidence
    events[3] = line("10.999806", "sched_process_exit", "comm=postgres pid=12 prio=120", 12)
    result = save(evidence)
    resolved = result["resolutions"]["1:12"]
    assert resolved["exit_before_snapshot"]
    assert resolved["previous_absent_snapshot_end_ns"] == rows[0]["snapshot_end_ns"]
    phase = summarize_samples(evidence[0] / "samples.jsonl", units, result)[0]["idle_before"]
    assert phase["max_memory_bytes"] == 123000002
    assert not phase["unresolved_process_identities"]


@pytest.mark.parametrize("cause", ["previous_present", "old_birth", "unknown_parent_reuse"])
def test_earlier_exit_does_not_resolve_ambiguous_prior_lifetime(evidence, cause):
    _, _, events, rows = evidence
    events[3] = line("10.999806", "sched_process_exit", "comm=postgres pid=12 prio=120", 12)
    if cause == "previous_present":
        rows[0]["pids"].append(12)
    elif cause == "old_birth":
        events[1] = events[1].replace("10.900000", "10.150000")
        events[2] = events[2].replace("10.900010", "10.150010")
    else:
        events[4:4] = [
            line(
                "11.001000",
                "task_newtask",
                "pid=12 comm=other clone_flags=1200000 oom_score_adj=0",
                99,
            ),
            line(
                "11.001010",
                "sched_process_fork",
                "comm=other pid=99 child_comm=other child_pid=12",
                99,
            ),
        ]
    result = save(evidence)
    assert not result["resolutions"]
