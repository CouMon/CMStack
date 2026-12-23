import hashlib
import json

import pytest

from tools import p1b_resources as resources
from tools.bench.metrics import phase_summary


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    report = tmp_path / "reports/p1b"
    monkeypatch.setattr(resources, "ROOT", tmp_path)
    monkeypatch.setattr(resources, "REPORT", report)
    wheels = {}
    for name in resources.DISTRIBUTIONS:
        folder = "dist/python" if name == "automation_studio" else "vendor"
        wheel = tmp_path / "examples/automation-studio" / folder / f"{name}-0.1-py3-none-any.whl"
        wheel.parent.mkdir(parents=True, exist_ok=True)
        wheel.write_bytes(name.encode())
        wheels[wheel.name] = hashlib.sha256(wheel.read_bytes()).hexdigest()
    return report, wheels


def write_run(candidate, name="l1-standard-worker_active", *, change_sample=None):
    report, wheels = candidate
    level, profile, topology = name.split("-")
    idle, load, settle = (600, 1800, 120) if level == "l2" else (30, 60, 5)
    path = report / f"{name}.json"
    raw = report / "raw" / name
    raw.mkdir(parents=True)
    roles = ["api0", "nginx0"]
    if profile == "standard":
        roles.append("pg0")
    if topology.startswith("worker_"):
        roles.append("worker0")
    group = "/sys/fs/cgroup/cmstack-bench-abc.slice"
    services = []
    for pid, role in enumerate(roles, 10):
        unit = f"cmstack-bench-abc-{role}"
        services.append({"unit": unit, "pid": pid, "cgroup": f"{group}/{unit}.service"})
    phases = {}
    start = 1_700_000_000
    initial_cpu = 0
    for phase, duration in (("idle_before", idle), ("load", load + 5), ("idle_after", idle)):
        samples = []
        for i in range(duration * 2 + 1):
            sample = {
                "time": start + i / 2,
                "memory_bytes": 100_000_000,
                "swap_bytes": 0,
                "events": {"oom": 0, "oom_kill": 0},
                "cpu": {"usage_usec": initial_cpu + 1000 * i},
                "pids": [s["pid"] for s in services],
                "names": {"10": "python", "11": "nginx"},
            }
            samples.append(sample)
        initial_cpu = samples[-1]["cpu"]["usage_usec"]
        if change_sample:
            change_sample(phase, samples)
        phases[phase] = phase_summary(samples)
        (raw / f"{phase}.jsonl").write_bytes(
            b"".join(json.dumps(s).encode() + b"\n" for s in samples)
        )
        start += duration + (settle if phase == "load" else 0)
    api = (200 if profile == "standard" else 100) * load + 1
    checks = {"API succeeds": {"passes": api, "fails": 0}}
    metrics = {
        "checks": {"value": 1, "thresholds": {"rate>0.999": False}},
        "http_req_failed": {"value": 0, "passes": 0, "fails": api},
        "dropped_iterations": {"count": 0},
        "read_latency": {"p(95)": 50, "p(99)": 120},
        "write_latency": {"p(95)": 100, "p(99)": 200},
    }
    if topology == "worker_active":
        checks["task accepted"] = {"passes": 10, "fails": 0}
        metrics.update(
            completed_durable_tasks={"count": 10}, task_completion_latency={"p(95)": 850}
        )
    summary = {"root_group": {"checks": checks}, "metrics": metrics}
    (raw / "k6-0.json").write_text(json.dumps(summary))
    modules = resources.MODULES[:6] if topology == "disabled" else resources.MODULES
    value = {
        "benchmark_level": level.upper(),
        "profile": profile,
        "topology": topology,
        "apps": 1,
        "shared": False,
        "minimum_resource_envelope": False,
        "resource_envelope": {"cpu_cores": 2, "memory_bytes": 2_000_000_000},
        "workload": {"kind": "open-arrival", "minimum_rates": False, "noisy_neighbor": False},
        "host": {"platform": "Linux", "python": "3.13", "cpu_count": 16, "cpu_model": "test"},
        "api_cpu_affinity": {"api0": 0},
        "services": services,
        "cgroup": group,
        "enabled_modules": ["auth", *modules],
        "status": "PASS",
        "complete_runtime": True,
        "runtime_provenance": {
            "wheels": wheels.copy(),
            "repository_runtime_required": False,
            "status": "MATCHED_INDEPENDENT_WHEELS",
        },
        "kernel_memory_peak": 120_000_000,
        "phases": phases,
        "k6_exit_codes": [0],
        "per_app_load": [summary],
    }
    path.write_text(json.dumps(value), encoding="utf-8-sig")
    return path, raw, value


def test_complete_matrix_uses_current_wheels_and_retains_failed_attempt(candidate):
    report, wheels = candidate
    for name in resources.REQUIRED:
        write_run(candidate, name)
    history = report.parent / "p1b-attempt-old"

    def short_idle(phase, samples):
        if phase == "idle_before":
            samples[-1]["time"] -= 0.01

    write_run((history, wheels), "l1-lite-worker_idle", change_sample=short_idle)
    receipt = resources.build_receipt()
    assert receipt["status"] == "PASS"
    assert receipt["results"]["l1-lite-enabled"]["delta_from_disabled"]["idle_bytes"] == 0
    (attempt,) = receipt["attempts"].values()
    assert attempt["harness_status"] == "PASS" and attempt["status"] == "FAIL"
    assert "Phase too short: idle_before" in attempt["failures"]
    assert not (report / "resource-increments.json").exists()


def test_stale_baseline_cannot_supply_deltas(candidate):
    path, _, value = write_run(candidate, "l1-lite-disabled")
    write_run(candidate, "l1-lite-enabled")
    assert resources.build_receipt()["status"] == "UNVERIFIED"
    value["runtime_provenance"]["wheels"][next(iter(candidate[1]))] = "old-hash"
    path.write_text(json.dumps(value))
    receipt = resources.build_receipt()
    assert receipt["status"] == "FAIL"
    assert "delta_from_disabled" not in receipt["results"]["l1-lite-enabled"]


@pytest.mark.parametrize(
    "change",
    [
        lambda v: v.update(benchmark_level="L2"),
        lambda v: v.update(profile="lite"),
        lambda v: v.update(topology="worker_idle"),
        lambda v: v["enabled_modules"].remove("tasks"),
        lambda v: v["services"].pop(2),
        lambda v: v["services"][1].update(cgroup="/sys/fs/cgroup/other.slice/nginx.service"),
        lambda v: v["workload"].update(minimum_rates=True),
        lambda v: v.update(k6_exit_codes=[]),
        lambda v: v.update(kernel_memory_peak=650_000_001),
        lambda v: v["runtime_provenance"]["wheels"].update(extra="extra"),
    ],
)
def test_pass_label_does_not_override_mismatched_runtime(candidate, change):
    path, _, value = write_run(candidate)
    change(value)
    path.write_text(json.dumps(value))
    assert resources.summarize(path, candidate[1])["status"] == "FAIL"


@pytest.mark.parametrize(
    "problem", ["missing", "disagrees", "checks", "drops", "rate", "tasks", "p99", "flag"]
)
def test_raw_k6_and_independent_thresholds(candidate, problem):
    path, raw, value = write_run(candidate)
    summary = value["per_app_load"][0]
    metrics = summary["metrics"]
    if problem == "missing":
        (raw / "k6-0.json").unlink()
    elif problem == "disagrees":
        metrics["read_latency"]["p(95)"] = 51
    else:
        if problem == "checks":
            metrics["checks"]["value"] = 0.999
        if problem == "flag":
            metrics["checks"]["thresholds"]["rate>0.999"] = True
        if problem == "drops":
            del metrics["dropped_iterations"]
        if problem == "rate":
            summary["root_group"]["checks"]["API succeeds"]["passes"] = 6000
        if problem == "tasks":
            metrics["completed_durable_tasks"]["count"] = 5
        if problem == "p99":
            metrics["write_latency"]["p(99)"] = 500
        (raw / "k6-0.json").write_text(json.dumps(summary))
    path.write_text(json.dumps(value))
    assert resources.summarize(path, candidate[1])["status"] == "FAIL"


@pytest.mark.parametrize("problem", ["pid", "cpu", "gap", "oom", "backwards", "settle", "pause", "reset"])
def test_invalid_raw_cgroup_despite_matching_phase_summary(candidate, problem):
    def mutate(phase, samples):
        if phase != "load":
            return
        if problem == "pid":
            samples[3]["pids"].pop()
        if problem == "cpu":
            samples[-1]["cpu"]["usage_usec"] = samples[0]["cpu"]["usage_usec"] + 65 * 1_400_000 + 1
        if problem == "gap":
            del samples[10:16]
        if problem == "oom":
            samples[30]["events"]["oom"] = 1
        if problem == "backwards":
            samples[10], samples[11] = samples[11], samples[10]
        if problem == "settle":
            samples[-1]["time"] += 0.05
        if problem == "pause":
            for sample in samples:
                sample["time"] += 3
        if problem == "reset":
            for sample in samples:
                sample["cpu"]["usage_usec"] -= 1000

    path, _, _ = write_run(candidate, change_sample=mutate)
    assert resources.summarize(path, candidate[1])["status"] == "FAIL"
