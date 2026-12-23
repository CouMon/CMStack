"""Explicit certification gates, independent from process orchestration."""

from __future__ import annotations

import math

IDLE_MB = {"lite": 150, "standard": 350}
LOAD_MB = {"lite": 250, "standard": 500}
PHASES = {
    "idle_before": 600,
    "fixed_load": 600,
    "idle_after": 600,
    "login_burst": 120,
    "login_recovery": 120,
    "sustained_load": 1800,
    "idle_final": 600,
}
REPEATS = 5


def finite_nonnegative(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def matrix(suite: str):
    if suite in {"minimum-lite", "minimum-standard"}:
        return [{"profile": suite.split("-")[1], "apps": 1, "shared": False, "minimum": True}]
    if suite != "main":
        raise ValueError("Unknown suite")
    return [
        {"profile": profile, "apps": apps, "shared": shared, "minimum": False}
        for profile in ("lite", "standard")
        for apps in (1, 3, 5)
        for shared in (False, True)
    ]


def rates(profile, minimum):
    return (25 if profile == "lite" else 50) if minimum else (100 if profile == "lite" else 200)


def minimum_hardware(profile, cpu_count, memory_bytes):
    nominal = (1 if profile == "lite" else 2) * 1024**3
    return cpu_count == 1 and 0.8 * nominal <= memory_bytes <= 1.05 * nominal


def evaluate(spec, phases, workloads, integrity):
    """PASS needs positive evidence, not merely absence of known errors."""
    failures, missing = [], []
    if spec["apps"] not in (1, 3, 5) or spec["profile"] not in IDLE_MB:
        raise ValueError("Unsupported topology")
    for key in (
        "production_runtime",
        "python_sqlite_versions",
        "complete_process_tree",
        "isolation",
        "durability",
        "fixture",
        "external_client",
        "raw_evidence",
        "collector_complete",
        "fresh_boot",
        "client_healthy",
        "stable_clock",
    ):
        if integrity.get(key) is not True:
            missing.append(key)
    if spec.get("minimum") and integrity.get("minimum_whole_vm") is not True:
        missing.append("minimum_whole_vm")
    idle_limit = IDLE_MB[spec["profile"]] * 1_000_000 * spec["apps"]
    load_limit = LOAD_MB[spec["profile"]] * 1_000_000 * spec["apps"]
    for name, seconds in PHASES.items():
        phase = phases.get(name)
        if (
            not phase
            or not finite_nonnegative(phase.get("duration_seconds"))
            or phase["duration_seconds"] < seconds
        ):
            missing.append(f"{name}: full duration")
            continue
        if (
            not finite_nonnegative(phase.get("sample_count"))
            or not finite_nonnegative(phase.get("max_sample_gap_seconds"))
            or phase.get("sample_count", 0) < seconds * 2
            or phase.get("max_sample_gap_seconds", 999) > 2
        ):
            missing.append(f"{name}: sampling continuity")
        invalid = False
        for key in (
            "max_memory_bytes",
            "max_swap_bytes",
            "oom_events",
            "cpu_percent_one_core",
            "host_swap_delta_bytes",
            "host_oom_delta",
        ):
            if not finite_nonnegative(phase.get(key)):
                missing.append(f"{name}: {key}")
                invalid = True
        if invalid:
            continue
        if phase.get("max_memory_bytes", 0) > (
            idle_limit if name.startswith("idle") else load_limit
        ):
            failures.append(f"{name}: memory budget")
        if phase.get("max_swap_bytes", 0) or phase.get("host_swap_delta_bytes", 0):
            failures.append(f"{name}: swap")
        if phase.get("oom_events", 0) or phase.get("host_oom_delta", 0):
            failures.append(f"{name}: OOM")
        if phase.get("unexpected_processes") or phase.get("missing_services"):
            failures.append(f"{name}: runtime process membership")
        cpu_limit = (
            (1 if spec["profile"] == "lite" else 2) * spec["apps"]
            if name.startswith("idle")
            else (70 if spec.get("minimum") else 140 * spec["apps"])
        )
        if (
            name in {"idle_before", "idle_after", "idle_final", "fixed_load", "sustained_load"}
            and finite_nonnegative(phase.get("cpu_percent_one_core"))
            and phase["cpu_percent_one_core"] > cpu_limit
        ):
            failures.append(f"{name}: CPU budget")
    for name in ("fixed_load", "login_burst", "login_recovery", "sustained_load"):
        runs = workloads.get(name, [])
        if len(runs) != spec["apps"]:
            missing.append(f"{name}: per-app workload evidence")
            continue
        for index, run in enumerate(runs):
            if run.get("status") in {"FAIL", "ERROR"}:
                failures.append(f"{name}/app{index}: workload")
            elif run.get("status") != "PASS":
                missing.append(f"{name}/app{index}: workload")
            if run.get("exit_code") != 0 or run.get("raw_sha256") is None:
                missing.append(f"{name}/app{index}: raw metrics / exit code")
            if (
                not finite_nonnegative(run.get("effective_duration_seconds"))
                or run["effective_duration_seconds"] < PHASES[name]
            ):
                missing.append(f"{name}/app{index}: duration")
    status = "FAIL" if failures else "UNVERIFIED" if missing else "PASS"
    return {
        "status": status,
        "failures": failures,
        "missing_evidence": missing,
        "idle_limit_bytes": idle_limit,
        "load_limit_bytes": load_limit,
        "allocation": "aggregate; shared infrastructure counted once; no per-app division",
    }


def aggregate(reports, expected=REPEATS):
    if any(report.get("status") in {"FAIL", "ERROR"} for report in reports):
        return "FAIL"
    if len(reports) != expected or any(report.get("status") != "PASS" for report in reports):
        return "UNVERIFIED"
    return "PASS"
