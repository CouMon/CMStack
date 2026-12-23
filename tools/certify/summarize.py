"""Stream raw server evidence and independently reconstruct certification gates."""

import json
from pathlib import Path

from tools.certify.client_health import evaluate_health
from tools.certify.policy import PHASES, evaluate, minimum_hardware, rates
from tools.certify.process_trace import audit as audit_process_trace
from tools.certify.raw_metrics import inspect_workload, sha256
from tools.certify.timing import ClockIntegrity


def summarize_samples(path, units, process_trace=None):
    allowed = {u["executable"] for u in units}
    parents = {u["pid"] for u in units}
    starts = {u["pid"]: u.get("start_ticks") for u in units}
    groups, previous, complete, sequence = {}, None, False, 0
    resolutions = (
        (process_trace or {}).get("resolutions", {}) if (process_trace or {}).get("valid") else {}
    )
    with Path(path).open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row.get("collector_finished"):
                complete = row.get("samples") == sequence
                continue
            if complete or row["sequence"] != sequence:
                raise ValueError("Resource sequence discontinuity")
            sequence += 1
            if previous and row["monotonic_ns"] <= previous["monotonic_ns"]:
                raise ValueError("Non-monotonic resource samples")
            group = groups.setdefault(
                row["phase"],
                {
                    "first": row,
                    "last": row,
                    "count": 0,
                    "gap": 0,
                    "memory": 0,
                    "peak": 0,
                    "swap": 0,
                    "available": float("inf"),
                    "unknown": set(),
                    "missing": set(),
                    "unresolved": set(),
                    "memory_diagnostic_gaps": 0,
                    "inventory_count": 0,
                    "lifecycle_resolved": set(),
                    "host_used": 0,
                    "clock": ClockIntegrity(),
                },
            )
            if not group["count"] and previous:
                group["clock"].observe(previous.get("wall_time"), previous.get("monotonic_ns"))
            group["clock"].observe(row.get("wall_time"), row.get("monotonic_ns"))
            if group["count"]:
                group["gap"] = max(
                    group["gap"], (row["monotonic_ns"] - group["last"]["monotonic_ns"]) / 1e9
                )
            group["count"] += 1
            group["last"] = row
            for field, key in (
                ("memory", "memory_bytes"),
                ("peak", "memory_peak_bytes"),
                ("swap", "swap_bytes"),
            ):
                if row[key] < 0:
                    raise ValueError("Negative resource value")
                group[field] = max(group[field], row[key])
            group["available"] = min(group["available"], row["host"]["memory_available_bytes"])
            group["host_used"] = max(
                group["host_used"], row["host"].get("memory_used_including_cache_bytes", 0)
            )
            group["missing"].update(parents - set(row["pids"]))
            if "processes" in row:
                group["inventory_count"] += 1
                observed = [p["pid"] for p in row["processes"]]
                unresolved = set(row["pids"]) - set(observed)
                resolved = {pid for pid in unresolved if f"{row['sequence']}:{pid}" in resolutions}
                group["lifecycle_resolved"].update(resolved)
                unresolved -= resolved
                group["unresolved"].update(unresolved)
                group["missing"].update(unresolved)
                group["missing"].update(
                    p["pid"] for p in row.get("process_failures", []) if p["pid"] not in resolved
                )
                if len(observed) != len(set(observed)) or set(observed) - set(row["pids"]):
                    group["unknown"].add("Duplicate or unenumerated process metadata")
                for proc in row["processes"]:
                    if proc.get("memory_observation", {}).get("status") == "UNAVAILABLE":
                        group["memory_diagnostic_gaps"] += 1
                    if proc["executable"] not in allowed:
                        group["unknown"].add(proc["executable"])
                    matches = [
                        u
                        for u in units
                        if proc.get("cgroup", "").split("::")[-1]
                        == u["cgroup"].removeprefix("/sys/fs/cgroup")
                    ]
                    if len(matches) != 1 or matches[0]["executable"] != proc["executable"]:
                        group["unknown"].add("Unexpected process cgroup: " + str(proc["pid"]))
                    if "enumerated_cgroups" in proc and proc["enumerated_cgroups"] != [
                        "/sys/fs/cgroup" + proc.get("cgroup", "").split("::")[-1]
                    ]:
                        group["unknown"].add("Process moved cgroups: " + str(proc["pid"]))
                    if proc["pid"] in starts and proc["start_ticks"] != starts[proc["pid"]]:
                        group["missing"].add(proc["pid"])
            previous = row
    result = {}
    for name, group in groups.items():
        first, last = group["first"], group["last"]
        seconds = (last["monotonic_ns"] - first["monotonic_ns"]) / 1e9
        if seconds <= 0:
            continue
        usage = last["cpu"]["usage_usec"] - first["cpu"]["usage_usec"]
        if usage < 0:
            raise ValueError("CPU counter reset")
        result[name] = {
            "duration_seconds": seconds,
            "sample_count": group["count"],
            "max_sample_gap_seconds": group["gap"],
            "max_memory_bytes": group["memory"],
            "memory_at_end_bytes": last["memory_bytes"],
            "memory_stat_at_end": last["memory_stat"],
            "kernel_lifetime_peak_bytes": group["peak"],
            "max_swap_bytes": group["swap"],
            "oom_events": max(last["events"].get("oom", 0), last["events"].get("oom_kill", 0)),
            "cpu_percent_one_core": usage / 1e6 / seconds * 100,
            "throttled_usec": last["cpu"].get("throttled_usec", 0)
            - first["cpu"].get("throttled_usec", 0),
            "host_swap_delta_bytes": (
                last["host"]["pswpin"]
                + last["host"]["pswpout"]
                - first["host"]["pswpin"]
                - first["host"]["pswpout"]
            )
            * last["host"].get("page_size", 4096),
            "host_oom_delta": last["host"]["oom_kill"] - first["host"]["oom_kill"],
            "host_min_available_bytes": group["available"],
            "host_max_used_including_cache_bytes": group["host_used"],
            "unexpected_processes": sorted(group["unknown"]),
            "missing_services": sorted(group["missing"]),
            "unresolved_process_identities": sorted(group["unresolved"]),
            "unavailable_process_memory_diagnostics": group["memory_diagnostic_gaps"],
            "process_inventory_samples": group["inventory_count"],
            "lifecycle_resolved_processes": sorted(group["lifecycle_resolved"]),
            "clock": group["clock"].result(),
        }
    return result, complete


def summarize(directory, *, write_result=True):
    directory = Path(directory)
    state = json.loads((directory / "server/public-state.json").read_text())
    client = json.loads((directory / "client-evidence.json").read_text())
    process_trace = (
        audit_process_trace(directory / "server", state["initial_inventory"])
        if state.get("process_trace_protocol")
        else None
    )
    phases, complete = summarize_samples(
        directory / "server/samples.jsonl", state["initial_inventory"], process_trace
    )
    audit, host = state.get("runtime_audit", {}), state["preflight"]
    server_manifest = json.loads((directory / "server/evidence-manifest.json").read_text())
    server_evidence_ok = all(
        (directory / "server" / f["path"]).resolve().parent == (directory / "server").resolve()
        and sha256(directory / "server" / f["path"]) == f["sha256"]
        for f in server_manifest["files"]
    )
    server_evidence_ok = server_evidence_ok and {
        "public-state.json",
        "inventory.json",
        "samples.jsonl",
        "events.jsonl",
        "proxy-configs.json",
        "service-logs.jsonl.gz",
    }.issubset({f["path"] for f in server_manifest["files"]})
    if state.get("process_trace_protocol"):
        server_evidence_ok = server_evidence_ok and {
            "process-events.trace",
            "process-trace.json",
        }.issubset({f["path"] for f in server_manifest["files"]})
    expected_roles = {
        "api": state["apps"],
        "nginx": 1 if state["shared"] else state["apps"],
        "postgres": (1 if state["shared"] else state["apps"])
        if state["profile"] == "standard"
        else 0,
    }
    actual_roles = {
        role: sum(u.get("role") == role for u in state["inventory"]) for role in expected_roles
    }
    integrity = {
        "production_runtime": audit.get("status") == "PASS",
        "python_sqlite_versions": audit.get("python_313") is True
        and audit.get("sqlite_wal_fixed") is True,
        "complete_process_tree": state.get("status") == "FINISHED"
        and (process_trace is None or process_trace["valid"])
        and bool(state.get("inventory"))
        and actual_roles == expected_roles
        and len(state["inventory"]) == sum(expected_roles.values())
        and state.get("cleaned") is True
        and all(
            p["process_inventory_samples"] > 0
            and not p["unexpected_processes"]
            and not p["missing_services"]
            for p in phases.values()
        ),
        "isolation": client.get("isolation") == "PASS",
        "durability": state.get("proof_before", {}).get("status") == "PASS"
        and state.get("proof_after", {}).get("status") == "PASS"
        and state.get("restart_persistence") is True,
        "fixture": state.get("proof_before", {}).get("status") == "PASS",
        "external_client": client.get("external_machine") is True
        and bool(client.get("load_machine_id_sha256"))
        and client["load_machine_id_sha256"] != host["machine_id_sha256"],
        "minimum_whole_vm": minimum_hardware(
            state["profile"], host["cpu_count"], host["host_stats"]["memory_total_bytes"]
        )
        if state.get("minimum")
        else True,
        "raw_evidence": server_evidence_ok,
        "collector_complete": complete,
        "fresh_boot": host.get("fresh_boot") is True,
        "client_healthy": client.get("client_healthy") is True
        and evaluate_health(directory / "load-host.jsonl"),
        "stable_clock": bool(phases) and all(p["clock"]["stable"] for p in phases.values()),
    }
    workloads = {}
    for phase in ("fixed_load", "login_burst", "login_recovery", "sustained_load"):
        workloads[phase] = []
        for index, entry in enumerate(client.get("workloads", {}).get(phase, [])):
            if (
                entry["raw_file"] != f"{phase}-app{index}.json.gz"
                or entry["summary_file"] != f"{phase}-app{index}-summary.json"
            ):
                integrity["raw_evidence"] = False
            paths = [directory / entry[key] for key in ("raw_file", "summary_file")]
            if any(p.resolve().parent != directory.resolve() for p in paths):
                raise ValueError("Unsafe workload evidence path")
            for p, key in zip(paths, ("raw_sha256", "summary_sha256"), strict=True):
                if not p.is_file() or sha256(p) != entry.get(key):
                    integrity["raw_evidence"] = False
            workloads[phase].append(
                inspect_workload(
                    *paths,
                    phase,
                    PHASES[phase],
                    rates(state["profile"], state["minimum"]),
                    entry.get("exit_code"),
                )
            )
    result = evaluate(state, phases, workloads, integrity)
    result.update(
        {
            "spec": {k: state[k] for k in ("profile", "apps", "shared", "minimum")},
            "run_id": state["id"],
            "iteration": client["iteration"],
            "phases": phases,
            "workloads": workloads,
            "integrity": integrity,
            "process_trace": process_trace,
            "server_inventory": state["inventory"],
            "bundle_manifest_sha256": host["manifest_sha256"],
            "environment": {
                "cpu_count": host["cpu_count"],
                "memory_total_bytes": host["host_stats"]["memory_total_bytes"],
                "hardware": host.get("hardware"),
                "runtime_variant": state.get("runtime_variant"),
                "platform": host["platform"],
                "python": audit["python"],
                "sqlite": audit["sqlite"],
                "postgres": host["postgres"],
                "nginx": state["nginx_version"],
            },
            "memory_measurement": "Raw hierarchical memory.current including file cache; PSS diagnostic only. Host total-minus-free also recorded, never subtracted.",
            "comparison": "No optimizations claimed without matched Linux evidence",
        }
    )
    if write_result:
        (directory / "result.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    import sys

    print(json.dumps(summarize(sys.argv[1]), indent=2))
