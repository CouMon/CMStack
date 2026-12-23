"""Strict cgroup accounting. No RSS aggregation is used as the Linux memory verdict."""

import time
from pathlib import Path


def kv(path):
    return {line.split()[0]: int(line.split()[1]) for line in Path(path).read_text().splitlines()}


def snapshot(group):
    group = Path(group)
    pids = sorted(
        {int(pid) for file in group.rglob("cgroup.procs") for pid in file.read_text().split()}
    )
    pss = {}
    names = {}
    for pid in pids:
        try:
            rollup = Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()
            pss[str(pid)] = next(
                int(line.split()[1]) * 1024 for line in rollup if line.startswith("Pss:")
            )
            names[str(pid)] = Path(f"/proc/{pid}/comm").read_text().strip()
        except (FileNotFoundError, ProcessLookupError, PermissionError, StopIteration):
            continue
    return {
        "time": time.time(),
        "memory_bytes": int((group / "memory.current").read_text()),
        "swap_bytes": int((group / "memory.swap.current").read_text()),
        "cpu": kv(group / "cpu.stat"),
        "events": kv(group / "memory.events"),
        "memory_stat": kv(group / "memory.stat"),
        "pids": pids,
        "names": names,
        "pss_bytes": pss,
    }


def phase_summary(samples):
    if len(samples) < 2:
        raise ValueError("Insufficient samples; no PASS can be produced")
    start, end = samples[0], samples[-1]
    elapsed = end["time"] - start["time"]
    return {
        "duration_seconds": elapsed,
        "max_memory_bytes": max(s["memory_bytes"] for s in samples),
        "max_swap_bytes": max(s["swap_bytes"] for s in samples),
        "cpu_percent_one_core": (end["cpu"]["usage_usec"] - start["cpu"]["usage_usec"])
        / 1e6
        / elapsed
        * 100,
        "oom_kill_delta": end["events"].get("oom_kill", 0) - start["events"].get("oom_kill", 0),
        "throttled_usec_delta": end["cpu"].get("throttled_usec", 0)
        - start["cpu"].get("throttled_usec", 0),
    }


def verdict(profile, phases, k6_codes, complete, apps=1, minimum=False):
    idle_limit = (150 if profile == "lite" else 350) * 1_000_000 * apps
    load_limit = (250 if profile == "lite" else 500) * 1_000_000 * apps
    idle_cpu = (1 if profile == "lite" else 2) * apps
    required = {"idle_before", "load", "idle_after"}
    if not complete or not required.issubset(phases):
        return {
            "status": "UNVERIFIED",
            "reason": "Full topology, duration, or phase evidence missing",
        }
    problems = []
    for name, phase in phases.items():
        limit = idle_limit if name.startswith("idle") else load_limit
        if phase["max_memory_bytes"] > limit:
            problems.append(name + ": memory budget")
        if phase["max_swap_bytes"] > 0:
            problems.append(name + ": swap used")
        if phase["oom_kill_delta"] > 0:
            problems.append(name + ": OOM")
        cpu_limit = idle_cpu if name.startswith("idle") else (70 if minimum else 140 * apps)
        if phase["cpu_percent_one_core"] > cpu_limit:
            problems.append(name + ": CPU budget")
    if not k6_codes or any(code != 0 for code in k6_codes):
        problems.append("k6 thresholds or workload incomplete")
    return {
        "status": "FAIL" if problems else "PASS",
        "failures": problems,
        "idle_limit_bytes": idle_limit,
        "load_limit_bytes": load_limit,
    }


def aggregate_status(statuses, required_repetitions=5):
    if any(status in {"FAIL", "ERROR"} for status in statuses):
        return "FAIL"
    if len(statuses) < required_repetitions or any(status != "PASS" for status in statuses):
        return "UNVERIFIED"
    return "PASS"
