"""Summarize complete P1-B cgroup evidence and preserve failed attempts."""

import hashlib
import json
import math
import sys
from itertools import pairwise
from pathlib import Path, PurePosixPath

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.bench.automation import MODULES, WORKER_BUDGETS
from tools.bench.metrics import phase_summary

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/p1b"
TOPOLOGIES = ("disabled", "enabled", "worker_idle", "worker_active")
REQUIRED = [
    f"l1-{profile}-{topology}" for profile in ("lite", "standard") for topology in TOPOLOGIES
]
REQUIRED += [f"l2-{profile}-worker_active" for profile in ("lite", "standard")]
DISTRIBUTIONS = {"cmstack", "automation_studio", *(f"cmstack_module_{m}" for m in MODULES)}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def service_pids(value, profile, topology):
    expected = {"api0", "nginx0"}
    if profile == "standard":
        expected.add("pg0")
    if topology.startswith("worker_"):
        expected.add("worker0")
    # The evidence always contains Linux paths, including when reviewed on Windows.
    group = PurePosixPath(value["cgroup"])
    if (
        not group.is_relative_to("/sys/fs/cgroup")
        or ".." in group.parts
        or group.suffix != ".slice"
    ):
        raise ValueError("Invalid application cgroup")
    units = {f"{group.stem}-{role}" for role in expected}
    pids = set()
    for service in value["services"]:
        unit = service["unit"]
        if unit not in units or PurePosixPath(service["cgroup"]) != group / (unit + ".service"):
            raise ValueError("Unexpected service or service outside the application cgroup")
        units.remove(unit)
        pid = service["pid"]
        if type(pid) is not int or pid <= 0 or pid in pids:
            raise ValueError("Invalid service PID")
        pids.add(pid)
    if units:
        raise ValueError("Incomplete service topology")
    return pids


def check_workload(value, raw_directory, profile, topology, seconds, failures):
    if value["k6_exit_codes"] != [0] or len(value["per_app_load"]) != 1:
        failures.append("Workload thresholds failed or missing")
    summary = value["per_app_load"][0]
    raw = (raw_directory / "k6-0.json").read_bytes()
    if "setup_data" in summary or json.loads(raw) != summary:
        failures.append("Sanitized k6 evidence missing or inconsistent")
    metrics = summary["metrics"]
    checks = summary["root_group"]["checks"]
    # In the k6 --summary-export format a true flag means that a threshold failed.
    if any(flag is True for m in metrics.values() for flag in m.get("thresholds", {}).values()):
        failures.append("k6 reported a failed threshold")
    api_count = checks["API succeeds"]["passes"] + checks["API succeeds"]["fails"]
    target = (100 if profile == "lite" else 200) * seconds
    # k6 may start one extra iteration exactly on the closing boundary.
    if api_count not in (target, target + 1):
        failures.append("API iteration count disagrees with the configured arrival rate")
    if not 0.999 < metrics["checks"]["value"] <= 1:
        failures.append("k6 checks threshold failed")
    if (
        not 0 <= metrics["http_req_failed"]["value"] < 0.001
        or metrics["dropped_iterations"]["count"] != 0
    ):
        failures.append("HTTP errors or dropped iterations")
    for name, p95 in (("read_latency", 100), ("write_latency", 200)):
        if not 0 <= metrics[name]["p(95)"] < p95 or not 0 <= metrics[name]["p(99)"] < 500:
            failures.append("API latency exceeded: " + name)
    completed = metrics.get("completed_durable_tasks", {}).get("count", 0)
    if topology == "worker_active":
        if (
            not 5 < completed <= checks["task accepted"]["passes"]
            or not 0 <= metrics["task_completion_latency"]["p(95)"] < 10000
        ):
            failures.append("Durable task execution threshold failed")
    elif completed or "task accepted" in checks:
        failures.append("Unexpected task activity for topology")
    return {
        "k6_sha256": hashlib.sha256(raw).hexdigest(),
        "api_iterations": api_count,
        "completed_tasks": completed,
        "read_p95_ms": metrics["read_latency"]["p(95)"],
        "write_p95_ms": metrics["write_latency"]["p(95)"],
    }


def summarize(path, wheels):
    try:
        return _summarize(path, read(path), wheels)
    except (
        OSError,
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        AttributeError,
        ArithmeticError,
    ) as exc:
        return {
            "status": "FAIL",
            "failures": [f"Incomplete or invalid evidence: {exc}"],
            "source_report": path.as_posix(),
        }


def _summarize(path, value, wheels):
    if path.stem not in REQUIRED:
        raise ValueError("Unknown benchmark case")
    level, profile, topology = path.stem.split("-")
    phases = value["phases"]
    worker = topology.startswith("worker_")
    idle_limit, load_limit = (
        WORKER_BUDGETS[profile]
        if worker
        else ((150_000_000, 250_000_000) if profile == "lite" else (350_000_000, 500_000_000))
    )
    failures = list(value.get("failures", []))
    if value["status"] != "PASS" or value["complete_runtime"] is not True:
        failures.append("Harness has not passed a complete runtime")
    if (value["benchmark_level"], value["profile"], value["topology"]) != (
        level.upper(),
        profile,
        topology,
    ):
        failures.append("Report identity disagrees with filename")
    modules = ["auth", *(MODULES[:6] if topology == "disabled" else MODULES)]
    if sorted(value["enabled_modules"]) != sorted(modules):
        failures.append("Enabled modules disagree with topology")
    if (
        value["apps"] != 1
        or value["shared"] is not False
        or value["minimum_resource_envelope"] is not False
        or value["resource_envelope"] != {"cpu_cores": 2, "memory_bytes": 2_000_000_000}
        or value["workload"]
        != {"kind": "open-arrival", "minimum_rates": False, "noisy_neighbor": False}
    ):
        failures.append("Unexpected benchmark envelope or workload")
    pids = service_pids(value, profile, topology)
    provenance = value.get("runtime_provenance", {})
    if (
        provenance.get("status") != "MATCHED_INDEPENDENT_WHEELS"
        or provenance.get("repository_runtime_required") is not False
    ):
        failures.append("Independent wheel verification missing")
    if (
        len(wheels) != len(DISTRIBUTIONS)
        or {name.split("-")[0] for name in wheels} != DISTRIBUTIONS
    ):
        failures.append("Incomplete delivery wheel inventory")
    observed = provenance.get("wheels", {})
    for name in sorted(wheels.keys() | observed.keys()):
        if observed.get(name) != wheels.get(name):
            failures.append("Wheel differs from delivery: " + name)
    raw_directory = path.parent / "raw" / path.stem
    raw_receipts = {}
    process_names = set()
    minimums = (
        {"idle_before": 600, "load": 1800, "idle_after": 600}
        if level == "l2"
        else {
            "idle_before": 30,
            "load": 60,
            "idle_after": 30,
        }
    )
    previous_sample = None
    for phase, minimum in minimums.items():
        raw_path = raw_directory / (phase + ".jsonl")
        if not raw_path.exists():
            failures.append("Raw samples missing: " + phase)
            continue
        raw = raw_path.read_bytes()
        samples = [json.loads(line) for line in raw.splitlines()]
        measured = phase_summary(samples)
        if any(not pids.issubset(s["pids"]) for s in samples):
            failures.append("Required service missing from cgroup samples: " + phase)
        if any(
            not math.isfinite(s["time"])
            or s["memory_bytes"] <= 0
            or s["events"]["oom_kill"]
            or s["events"]["oom"]
            for s in samples
        ):
            failures.append("Invalid cgroup sample or OOM: " + phase)
        gap = max(b["time"] - a["time"] for a, b in pairwise(samples))
        # Existing Linux certification coverage rules apply to each raw window.
        if gap > 2 or len(samples) < 2 * measured["duration_seconds"]:
            failures.append("Incomplete cgroup sampling coverage: " + phase)
        if any(
            b["time"] <= a["time"] or b["cpu"]["usage_usec"] < a["cpu"]["usage_usec"]
            for a, b in pairwise(samples)
        ):
            failures.append("Non-monotonic cgroup samples: " + phase)
        if previous_sample is not None:
            settle = (120 if level == "l2" else 5) if phase == "idle_after" else 0
            interval = samples[0]["time"] - previous_sample["time"]
            if not settle <= interval <= settle + 2:
                failures.append("Unexpected gap between phases: " + phase)
            if samples[0]["cpu"]["usage_usec"] < previous_sample["cpu"]["usage_usec"]:
                failures.append("CPU counter reset between phases: " + phase)
        previous_sample = samples[-1]
        if measured != phases[phase]:
            failures.append("Raw samples disagree with summary: " + phase)
        if measured["duration_seconds"] < minimum:
            failures.append("Phase too short: " + phase)
        limit = idle_limit if phase.startswith("idle") else load_limit
        cpu_limit = (
            ((2 if profile == "lite" else 3) if worker else (1 if profile == "lite" else 2))
            if phase.startswith("idle")
            else 140
        )
        if measured["max_memory_bytes"] > limit or measured["cpu_percent_one_core"] > cpu_limit:
            failures.append("Resource budget exceeded: " + phase)
        if measured["max_swap_bytes"] or measured["oom_kill_delta"]:
            failures.append("Swap or OOM: " + phase)
        process_names.update(name for sample in samples for name in sample["names"].values())
        raw_receipts[phase] = {
            "samples": len(samples),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "duration_seconds": measured["duration_seconds"],
            "max_sample_gap_seconds": gap,
        }
    if not value["kernel_memory_peak"] >= max(phases[p]["max_memory_bytes"] for p in minimums):
        failures.append("Kernel lifetime peak below sampled memory")
    if value["kernel_memory_peak"] > load_limit:
        failures.append("Kernel lifetime peak exceeds budget")
    workload = check_workload(value, raw_directory, profile, topology, minimums["load"], failures)
    host = {key: value["host"][key] for key in ("platform", "python", "cpu_count", "cpu_model")}
    host["api_cpu_affinity"] = value["api_cpu_affinity"]
    if not host["platform"].startswith("Linux") or "api0" not in host["api_cpu_affinity"]:
        failures.append("Linux host or API CPU affinity evidence missing")
    return {
        "status": "FAIL" if failures else "PASS",
        "failures": failures,
        "idle_before_bytes": phases["idle_before"]["max_memory_bytes"],
        "idle_bytes": max(
            phases[name]["max_memory_bytes"] for name in ("idle_before", "idle_after")
        ),
        "load_sampled_bytes": phases["load"]["max_memory_bytes"],
        "kernel_lifetime_peak_bytes": value["kernel_memory_peak"],
        "load_cpu_one_core_percent": phases["load"]["cpu_percent_one_core"],
        **workload,
        "host": host,
        "idle_limit_bytes": idle_limit,
        "load_limit_bytes": load_limit,
        "raw": raw_receipts,
        "observed_process_names": sorted(process_names),
        "source_report": path.relative_to(ROOT).as_posix()
        if path.is_relative_to(ROOT)
        else path.as_posix(),
    }


def build_receipt():
    wheels = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [
            *sorted((ROOT / "examples/automation-studio/vendor").glob("*.whl")),
            *sorted((ROOT / "examples/automation-studio/dist/python").glob("*.whl")),
        ]
    }
    missing, results = [], {}
    for name in REQUIRED:
        path = REPORT / (name + ".json")
        if path.exists():
            results[name] = summarize(path, wheels)
        else:
            missing.append(name)
    hosts = [v["host"] for v in results.values() if v["status"] == "PASS"]
    if hosts and any(host != hosts[0] for host in hosts):
        for value in results.values():
            value["failures"].append("Inconsistent benchmark hosts or API CPU affinity")
            value["status"] = "FAIL"
    for profile in ("lite", "standard"):
        baseline = results.get(f"l1-{profile}-disabled")
        if baseline is None or baseline["status"] != "PASS":
            continue
        for topology in TOPOLOGIES:
            value = results.get(f"l1-{profile}-{topology}")
            if value is not None and value["status"] == "PASS":
                value["delta_from_disabled"] = {
                    name: value[name] - baseline[name]
                    for name in (
                        "idle_before_bytes",
                        "idle_bytes",
                        "load_sampled_bytes",
                        "load_cpu_one_core_percent",
                    )
                }
    attempts = {}
    for folder in sorted((ROOT / "reports").glob("p1b-attempt-*")):
        for path in sorted(folder.glob("l[12]-*.json")):
            if path.stem not in REQUIRED:
                continue
            try:
                value = read(path)
                original = value["status"]
                historical_wheels = value.get("runtime_provenance", {}).get("wheels", {})
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                original, historical_wheels = "UNVERIFIED", {}
            # Historical checks use their own evidence and never contribute to candidate deltas.
            checked = summarize(path, historical_wheels)
            attempts[path.relative_to(ROOT).as_posix()] = {
                "status": checked["status"],
                "harness_status": original,
                "failures": checked["failures"],
                "wheels": historical_wheels,
            }
    failed = any(v["status"] != "PASS" for v in results.values())
    status = "FAIL" if failed else "UNVERIFIED" if missing else "PASS"
    return {
        "status": status,
        "missing": missing,
        "results": results,
        "attempts": attempts,
        "wheels": wheels,
        "measurement_note": "Full application cgroup includes all descendants, page cache and kernel memory. Negative deltas can reflect first-touch cache ownership and run variation; they are not component allocation measurements.",
    }


def main():
    receipt = build_receipt()
    (REPORT / "resource-increments.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "reports": len(receipt["results"]),
                "missing": receipt["missing"],
            }
        )
    )
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
