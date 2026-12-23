from tools.bench.linux import redact_k6_summary
from tools.bench.metrics import aggregate_status, verdict


def phase(memory=100_000_000, cpu=0.1):
    return {
        "max_memory_bytes": memory,
        "max_swap_bytes": 0,
        "cpu_percent_one_core": cpu,
        "oom_kill_delta": 0,
    }


def test_no_false_pass_without_complete_evidence():
    assert verdict("lite", {}, [0], False)["status"] == "UNVERIFIED"
    assert verdict("lite", {"idle_before": phase()}, [0], True)["status"] == "UNVERIFIED"


def test_full_runtime_idle_and_swap_are_hard_gates():
    phases = {"idle_before": phase(), "load": phase(), "idle_after": phase(150_000_001)}
    assert verdict("lite", phases, [0], True)["status"] == "FAIL"
    phases["idle_after"] = phase()
    phases["load"]["max_swap_bytes"] = 1
    assert verdict("lite", phases, [0], True)["status"] == "FAIL"


def test_workload_failure_is_not_a_pass():
    phases = {k: phase() for k in ("idle_before", "load", "idle_after")}
    assert verdict("standard", phases, [99], True)["status"] == "FAIL"
    assert verdict("standard", phases, [], True)["status"] == "FAIL"
    assert verdict("standard", phases, [0], True)["status"] == "PASS"


def test_coexistence_cpu_budget_scales_with_application_count():
    phases = {"idle_before": phase(), "load": phase(cpu=300), "idle_after": phase()}
    assert verdict("standard", phases, [0], True, apps=3)["status"] == "PASS"
    phases["load"]["cpu_percent_one_core"] = 421
    assert verdict("standard", phases, [0], True, apps=3)["status"] == "FAIL"


def test_repetition_status_does_not_hide_failures_or_skips():
    assert aggregate_status(["PASS"] * 4) == "UNVERIFIED"
    assert aggregate_status(["UNVERIFIED"] * 5) == "UNVERIFIED"
    assert aggregate_status(["PASS"] * 4 + ["FAIL"]) == "FAIL"
    assert aggregate_status(["PASS"] * 5) == "PASS"


def test_k6_report_keeps_metrics_and_drops_setup_credentials():
    summary = {
        "metrics": {"http_reqs": {"count": 12000}},
        "setup_data": {"headers": {"Cookie": "session", "X-CSRF-Token": "token"}},
    }
    assert redact_k6_summary(summary) == {"metrics": {"http_reqs": {"count": 12000}}}


def test_worker_budget_requires_workload_and_checks_kernel_peak(monkeypatch):
    from types import SimpleNamespace

    from tools.bench.automation import AutomationRun, SystemRun

    monkeypatch.setattr(SystemRun, "execute", lambda self: None)
    run = object.__new__(AutomationRun)
    run.args = SimpleNamespace(topology="worker_active", profile="lite")
    baseline = {
        "status": "PASS", "complete_runtime": True,
        "phases": {k: phase() for k in ("idle_before", "load", "idle_after")},
        "k6_exit_codes": [0], "kernel_memory_peak": 200_000_000,
    }
    run.report = dict(baseline)
    run.execute()
    assert run.report["status"] == "PASS"
    run.report = {**baseline, "k6_exit_codes": []}
    run.execute()
    assert run.report["status"] == "FAIL"
    run.report = {**baseline, "kernel_memory_peak": 400_000_001}
    run.execute()
    assert run.report["status"] == "FAIL"
    run.report = {**baseline, "status": "UNVERIFIED"}
    run.execute()
    assert run.report["status"] == "UNVERIFIED"


def test_sampling_covers_requested_time_between_recorded_samples(monkeypatch, tmp_path):
    from tools.bench import linux

    clock = [0.0]
    monkeypatch.setattr(linux.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(linux.time, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay))

    def snapshot(_group):
        recorded = clock[0]
        # Collection work may cross the deadline after recording the timestamp.
        clock[0] += 0.01
        return {"time": recorded, "memory_bytes": 100, "swap_bytes": 0,
                "cpu": {"usage_usec": 0}, "events": {}}

    monkeypatch.setattr(linux, "snapshot", snapshot)
    run = object.__new__(linux.Run)
    run.directory, run.cg, run.report = tmp_path, tmp_path, {"phases": {}}
    samples = run.sample("idle_before", 0.265)
    assert samples[-1]["time"] - samples[0]["time"] >= 0.265
