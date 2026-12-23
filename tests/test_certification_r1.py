"""Synthetic evidence tests are tool validation only, never Linux certification."""

import copy
import gzip
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools.certify.collector import kv
from tools.certify.hardware import comparison_environment, memory_devices
from tools.certify.nginx import config
from tools.certify.package import runtime_sources, wheel_closure
from tools.certify.policy import PHASES, aggregate, evaluate, matrix, minimum_hardware
from tools.certify.raw_metrics import inspect_workload
from tools.certify.report import report, validate_output
from tools.certify.runtime_options import (
    api_environment,
    environment_lines,
    observed_allocator_environment,
)
from tools.certify.server import Deployment, export_files, public_export
from tools.certify.summarize import summarize_samples
from tools.certify.timing import ClockIntegrity
from tools.certify.verify import verify

ROOT = Path(__file__).resolve().parents[1]


def evidence():
    spec = {"profile": "lite", "apps": 1, "shared": False, "minimum": False}
    phases = {
        name: {
            "duration_seconds": seconds,
            "sample_count": seconds * 4,
            "max_sample_gap_seconds": 0.25,
            "max_memory_bytes": 150_000_000,
            "max_swap_bytes": 0,
            "oom_events": 0,
            "cpu_percent_one_core": 0.1,
            "host_swap_delta_bytes": 0,
            "host_oom_delta": 0,
        }
        for name, seconds in PHASES.items()
    }
    runs = {
        name: [
            {
                "status": "PASS",
                "exit_code": 0,
                "raw_sha256": "a" * 64,
                "effective_duration_seconds": seconds,
            }
        ]
        for name, seconds in PHASES.items()
        if not name.startswith("idle")
    }
    integrity = dict.fromkeys(
        [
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
        ],
        True,
    )
    return spec, phases, runs, integrity


def test_exact_decimal_limit_and_every_idle_stage():
    values = evidence()
    assert evaluate(*values)["status"] == "PASS"
    for name in ("idle_before", "idle_after", "idle_final"):
        bad = copy.deepcopy(values)
        bad[1][name]["max_memory_bytes"] += 1
        assert evaluate(*bad)["status"] == "FAIL"


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_memory_bytes", float("nan")),
        ("max_memory_bytes", -1),
        ("cpu_percent_one_core", float("inf")),
        ("duration_seconds", float("nan")),
        ("sample_count", float("nan")),
        ("max_sample_gap_seconds", 3),
    ],
)
def test_invalid_resource_evidence_cannot_pass(field, value):
    values = evidence()
    values[1]["idle_before"][field] = value
    assert evaluate(*values)["status"] != "PASS"


@pytest.mark.parametrize(
    "field", ["max_swap_bytes", "host_swap_delta_bytes", "oom_events", "host_oom_delta"]
)
def test_swap_and_oom_fail(field):
    values = evidence()
    values[1]["sustained_load"][field] = 1
    assert evaluate(*values)["status"] == "FAIL"


def test_shortened_sustained_load_and_missing_app_not_certified():
    values = evidence()
    values[1]["sustained_load"]["duration_seconds"] = 1799
    assert evaluate(*values)["status"] == "UNVERIFIED"
    values = evidence()
    values[0]["apps"] = 3
    assert evaluate(*values)["status"] == "UNVERIFIED"


def test_matrix_and_real_minimum_hardware():
    assert len(matrix("main")) == 12
    assert {s["apps"] for s in matrix("main")} == {1, 3, 5}
    assert minimum_hardware("lite", 1, 1024**3)
    assert minimum_hardware("standard", 1, 2 * 1024**3)
    assert not minimum_hardware("lite", 2, 1024**3)
    assert not minimum_hardware("lite", 1, 2 * 1024**3)
    assert aggregate([{"status": "PASS"}] * 4) == "UNVERIFIED"
    assert aggregate([{"status": "PASS"}] * 5) == "PASS"


def test_installed_memory_inventory_and_unavailable_sizes():
    assert memory_devices("\tSize: 1 GB\n\tSize: No Module Installed\n") == [1024**3]
    assert memory_devices("Size: 512 MB\nSize: 512 MB\n") == [512 * 1024**2] * 2
    for text in ("", "Size: Unknown", "Size: 0 MB", "Size: No Module Installed"):
        with pytest.raises(ValueError):
            memory_devices(text)


def hardware_environment():
    return {
        "cpu_count": 1,
        "memory_total_bytes": 1_007_648_768,
        "python": "3.13.18",
        "sqlite": "3.54.1",
        "hardware": {
            "installed_memory_bytes": 1024**3,
            "cpu_identity": {"model name": ["Synthetic CPU"]},
            "kernel_command_line_sha256": "b" * 64,
            "libc": "glibc 2.39",
        },
    }


def test_hardware_comparison_keeps_observed_memory_and_rejects_missing_evidence():
    first = hardware_environment()
    second = copy.deepcopy(first)
    second["memory_total_bytes"] += 4096
    assert comparison_environment(first) == comparison_environment(second)
    assert second["memory_total_bytes"] == 1_007_652_864
    second["hardware"]["installed_memory_bytes"] = 2 * 1024**3
    assert comparison_environment(second) is None
    second = copy.deepcopy(first)
    second.pop("hardware")
    assert comparison_environment(second) is None


def test_allocator_experiment_has_no_default_effect_and_rejects_unknown_values(
    tmp_path, monkeypatch
):
    assert api_environment("baseline") == {}
    assert environment_lines("baseline") == ""
    assert api_environment("mmap128k") == {"MALLOC_MMAP_THRESHOLD_": "131072"}
    assert environment_lines("mmap128k") == "MALLOC_MMAP_THRESHOLD_=131072\n"
    with pytest.raises(ValueError):
        api_environment("disable-security")
    path = tmp_path / "4321"
    path.mkdir()
    (path / "environ").write_bytes(
        b"DATABASE_PASSWORD=secret\0MALLOC_MMAP_THRESHOLD_=131072\0PATH=/usr/bin\0"
    )
    monkeypatch.setattr("tools.certify.runtime_options.Path", lambda _: tmp_path)
    assert observed_allocator_environment(4321) == {"MALLOC_MMAP_THRESHOLD_": "131072"}


@pytest.mark.parametrize("actual", [{}, {"MALLOC_MMAP_THRESHOLD_": "131072"}])
def test_api_inventory_checks_actual_allocator_environment(tmp_path, monkeypatch, actual):
    import tools.certify.server as server

    monkeypatch.setattr(server, "ROOT", tmp_path)
    process = {
        "pid": 100,
        "start_ticks": 42,
        "executable": "/opt/python",
        "cgroup": "0::/cert/api.service",
    }
    state = {
        "id": "a" * 16,
        "profile": "lite",
        "runtime_variant": "mmap128k",
        "preflight": {"host": {"uid": 1001}},
        "cgroup": "/sys/fs/cgroup/cert",
        "units": [{"name": "api", "role": "api", "executable": "/opt/python"}],
    }
    monkeypatch.setattr(server, "snapshot", lambda *a, **k: {"pids": [100], "processes": [process]})
    monkeypatch.setattr(server, "process", lambda _: process)
    monkeypatch.setattr(
        server,
        "output",
        lambda _: "ActiveState=active\nMainPID=100\nControlGroup=/cert/api.service",
    )
    monkeypatch.setattr(server, "observed_allocator_environment", lambda _: actual)
    original_iterdir = Path.iterdir
    monkeypatch.setattr(
        Path, "iterdir", lambda p: iter([]) if p == Path("/proc") else original_iterdir(p)
    )
    deployment = Deployment(state)
    if not actual:
        with pytest.raises(RuntimeError, match="allocator settings"):
            deployment.inventory()
    else:
        deployment.inventory()
        assert state["inventory"][0]["allocator_environment"] == actual


@pytest.mark.parametrize("different_hardware", [False, True])
def test_matrix_repetitions_compare_installed_configuration(
    tmp_path, monkeypatch, different_hardware
):
    spec = {"profile": "lite", "apps": 1, "shared": False, "minimum": True}
    for index in range(1, 6):
        directory = tmp_path / str(index)
        directory.mkdir()
        (directory / "client-evidence.json").write_text(json.dumps({"smoke": False}))

    def reassess(directory, *, write_result=True):
        environment = hardware_environment()
        environment["memory_total_bytes"] += int(directory.name) * 4096
        if different_hardware and directory.name == "5":
            environment["hardware"]["cpu_identity"]["model name"] = ["Different CPU"]
        return {
            "spec": spec,
            "iteration": int(directory.name),
            "status": "PASS",
            "environment": environment,
            "bundle_manifest_sha256": "a" * 64,
        }

    monkeypatch.setattr("tools.certify.report.summarize", reassess)
    result = report([tmp_path])
    row = next(row for row in result["topologies"] if row["spec"] == spec)
    assert row["status"] == ("UNVERIFIED" if different_hardware else "PASS")
    assert result["status"] == "UNVERIFIED"  # The other 13 topologies still have no evidence.


@pytest.mark.parametrize("difference", [None, "hardware", "variant"])
def test_complete_matrix_cannot_mix_hardware_or_runtime_variants(tmp_path, monkeypatch, difference):
    specifications = matrix("main") + matrix("minimum-lite") + matrix("minimum-standard")
    for cell in range(len(specifications)):
        for iteration in range(1, 6):
            directory = tmp_path / f"{cell}-{iteration}"
            directory.mkdir()
            (directory / "client-evidence.json").write_text(json.dumps({"smoke": False}))

    def reassess(directory, *, write_result=True):
        cell, iteration = map(int, directory.name.split("-"))
        spec = specifications[cell]
        env = hardware_environment()
        env["cpu_count"] = 1 if spec["minimum"] else 10
        installed = (
            (1 if spec["profile"] == "lite" else 2) * 1024**3 if spec["minimum"] else 12 * 1024**3
        )
        env["hardware"]["installed_memory_bytes"] = installed
        env["memory_total_bytes"] = installed - 64 * 1024**2
        env["runtime_variant"] = "baseline"
        if cell == 0 and difference == "hardware":
            env["cpu_count"] = 12
        if cell == 0 and difference == "variant":
            env["runtime_variant"] = "mmap128k"
        return {
            "spec": spec,
            "iteration": iteration,
            "status": "PASS",
            "environment": env,
            "bundle_manifest_sha256": "a" * 64,
        }

    monkeypatch.setattr("tools.certify.report.summarize", reassess)
    result = report([tmp_path])
    assert all(row["status"] == "PASS" for row in result["topologies"])
    assert result["status"] == ("PASS" if difference is None else "UNVERIFIED")


def test_proc_kv_uses_kib_and_ignores_maps_header(tmp_path):
    p = tmp_path / "meminfo"
    p.write_text("001-003 r--p 00000 00:00 0\nMemTotal: 1024 kB\nPss: 17 kB\nusage_usec 42\n")
    assert kv(p) == {"MemTotal": 1024, "Pss": 17, "usage_usec": 42}


def sample(i, extra=None):
    return {
        "sequence": i,
        "phase": "idle_before",
        "monotonic_ns": i * 250_000_000 + 1,
        "wall_time": 1700000000 + i * 0.25,
        "memory_bytes": 120_000_000 + i,
        "memory_peak_bytes": 140_000_000,
        "swap_bytes": 0,
        "cpu": {"usage_usec": i * 10},
        "events": {"oom": 0},
        "memory_stat": {"file": 50_000_000},
        "pids": [100],
        "host": {"memory_available_bytes": 900_000_000, "pswpin": 0, "pswpout": 0, "oom_kill": 0},
        "processes": [
            {
                "pid": 100,
                "start_ticks": 42,
                "executable": "/opt/python",
                "cgroup": "0::/cert/api.service",
            }
        ],
        **(extra or {}),
    }


def test_raw_samples_cache_complete_and_restarts(tmp_path):
    path = tmp_path / "samples.jsonl"
    units = [
        {
            "pid": 100,
            "start_ticks": 42,
            "executable": "/opt/python",
            "cgroup": "/sys/fs/cgroup/cert/api.service",
        }
    ]
    rows = [sample(i) for i in range(10)]
    path.write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    phases, complete = summarize_samples(path, units)
    assert complete is False
    assert phases["idle_before"]["max_memory_bytes"] == 120_000_009
    assert phases["idle_before"]["memory_stat_at_end"]["file"] == 50_000_000
    assert phases["idle_before"]["clock"]["stable"]
    rows[5]["processes"][0]["start_ticks"] = 99
    rows.append({"collector_finished": True, "samples": 10})
    path.write_text("\n".join(json.dumps(x) for x in rows))
    phases, complete = summarize_samples(path, units)
    assert complete
    assert phases["idle_before"]["missing_services"] == [100]


@pytest.mark.parametrize("wall_seconds,stable", [(600, True), (600.3, True), (617.5, False)])
def test_elapsed_clock_drift_is_not_rescaled(wall_seconds, stable):
    clock = ClockIntegrity()
    for index in range(2401):
        clock.observe(1700000000 + wall_seconds * index / 2400, 1 + index * 250_000_000)
    result = clock.result()
    assert result["stable"] is stable
    assert result["monotonic_elapsed_seconds"] == 600
    assert result["wall_elapsed_seconds"] == pytest.approx(wall_seconds)


def test_clock_step_missing_value_and_resource_gate():
    clock = ClockIntegrity()
    clock.observe(1700000000, 1)
    clock.observe(1700000001.25, 250_000_001)
    assert not clock.result()["stable"]
    assert clock.result()["max_step_discrepancy_seconds"] == 1
    clock = ClockIntegrity()
    clock.observe(None, 1)
    clock.observe(1700000000, 250_000_001)
    assert not clock.result()["stable"]
    spec, phases, workloads, integrity = evidence()
    integrity["stable_clock"] = False
    result = evaluate(spec, phases, workloads, integrity)
    assert result["status"] == "UNVERIFIED"
    assert "stable_clock" in result["missing_evidence"]


def test_phase_boundary_clock_step_remains_visible(tmp_path):
    path = tmp_path / "samples.jsonl"
    rows = [sample(i) for i in range(4)]
    for row in rows[2:]:
        row.update(phase="fixed_load", wall_time=row["wall_time"] + 1)
    path.write_text("\n".join(json.dumps(row) for row in rows))
    phases, _ = summarize_samples(
        path,
        [
            {
                "pid": 100,
                "start_ticks": 42,
                "executable": "/opt/python",
                "cgroup": "/sys/fs/cgroup/cert/api.service",
            }
        ],
    )
    assert phases["idle_before"]["clock"]["stable"]
    assert not phases["fixed_load"]["clock"]["stable"]


def test_external_client_clock_evidence_required(tmp_path):
    from tools.certify.client_health import evaluate_health

    path = tmp_path / "load-host.jsonl"
    rows = [
        {
            "time": 1700000000 + i,
            "monotonic_ns": 1 + i * 1_000_000_000,
            "memory_available_bytes": 1024**3,
            "swap_used_bytes": 0,
            "cpu_ticks": [i * 10, 0, 0, i * 90, 0, 0, 0, 0],
        }
        for i in range(3)
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows))
    assert evaluate_health(path)
    rows[-1]["time"] += 1
    path.write_text("\n".join(json.dumps(row) for row in rows))
    assert not evaluate_health(path)
    rows[-1]["time"] -= 1
    for row in rows:
        row.pop("monotonic_ns")
    path.write_text("\n".join(json.dumps(row) for row in rows))
    assert not evaluate_health(path)


def test_outside_unit_and_unknown_process_rejected(tmp_path):
    path = tmp_path / "samples.jsonl"
    rows = [sample(0), sample(1)]
    rows[1]["processes"][0]["executable"] = "/usr/bin/node"
    path.write_text("\n".join(json.dumps(x) for x in rows))
    phases, _ = summarize_samples(
        path,
        [
            {
                "pid": 100,
                "start_ticks": 42,
                "executable": "/opt/python",
                "cgroup": "/sys/fs/cgroup/cert/api.service",
            }
        ],
    )
    assert "/usr/bin/node" in phases["idle_before"]["unexpected_processes"]


def raw_workload(tmp_path, slow=False):
    raw, summary = tmp_path / "load.json.gz", tmp_path / "summary.json"
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with gzip.open(raw, "wt") as out:
        for i in range(100):
            metric_values = {
                "iterations": 1,
                "checks": 1,
                "cm_business_requests": 1,
                "cm_status": 1,
                "http_req_failed": 0,
                "cm_write_ms" if i % 5 == 0 else "cm_read_ms": 800 if slow else 10,
            }
            for metric, value in metric_values.items():
                out.write(
                    json.dumps(
                        {
                            "type": "Point",
                            "metric": metric,
                            "data": {
                                "value": value,
                                "time": (start + timedelta(seconds=i / 10)).isoformat(),
                                "tags": {},
                            },
                        }
                    )
                    + "\n"
                )
    summary.write_text(json.dumps({"state": {"testRunDurationMs": 10010}, "metrics": {}}))
    return raw, summary


def test_k6_raw_recomputed_not_summary_pass(tmp_path):
    raw, summary = raw_workload(tmp_path)
    result = inspect_workload(raw, summary, "fixed_load", 10, 10, 0)
    assert result["status"] == "PASS"
    assert result["requests_per_second"] == 10
    assert result["latency_ms"]["cm_write_ms"]["p99"] == 10
    raw, summary = raw_workload(tmp_path, slow=True)
    assert inspect_workload(raw, summary, "fixed_load", 10, 10, 0)["status"] == "FAIL"


def test_missing_and_short_raw_metrics_never_pass(tmp_path):
    raw, summary = raw_workload(tmp_path)
    assert inspect_workload(raw, summary, "fixed_load", 1800, 10, 0)["status"] == "FAIL"
    raw.unlink()
    assert inspect_workload(raw, summary, "fixed_load", 10, 10, 0)["status"] == "UNVERIFIED"


def test_manifest_tamper_and_escape(tmp_path):
    (tmp_path / "runtime").mkdir()
    payload = tmp_path / "runtime/app"
    payload.write_bytes(b"accepted")
    manifest = {
        "files": [{"path": "runtime/app", "sha256": hashlib.sha256(b"accepted").hexdigest()}]
    }
    (tmp_path / "bundle-manifest.json").write_text(json.dumps(manifest))
    verify(tmp_path)
    payload.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        verify(tmp_path)
    manifest["files"][0]["path"] = "../escape"
    (tmp_path / "bundle-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="unsafe"):
        verify(tmp_path)


def test_offline_closure_and_actual_application_wheels():
    assert len(wheel_closure(ROOT / "dist/certification-wheelhouse")) == 25
    from cmstack import __version__

    wheels = [
        ROOT / f"dist/p2a/{distribution}-{__version__}-py3-none-any.whl"
        for distribution in ("cmstack", "cmstack_reference")
    ]
    assert set(runtime_sources(wheels)) == {"cmstack", "reference"}


def test_proxy_routing_rate_limit_and_no_app_process_exclusion(tmp_path):
    servers = [
        {
            "index": i,
            "bind": "192.0.2.10",
            "web_port": 18200 + i,
            "api_port": 18000 + i,
            "hostname": "192.0.2.10",
            "static": "/opt/static",
        }
        for i in range(5)
    ]
    rendered = config(servers, tmp_path, "/opt/cert", "/opt/key")
    assert rendered.count("location ^~ /api/") == 5
    assert rendered.count("limit_req_status 429") == 5
    assert "zone=login4:1m" in rendered
    assert "ssl_protocols TLSv1.2 TLSv1.3" in rendered
    assert 'access.log.gz" combined gzip=1 buffer=16k flush=5s;' in rendered


def test_empty_matrix_has_all_unverified_cells(tmp_path):
    result = report([tmp_path])
    assert result["status"] == "UNVERIFIED"
    assert len(result["topologies"]) == 14
    assert all(row["runs"] == [] for row in result["topologies"])


def test_matrix_reassessment_preserves_original_run_result(tmp_path, monkeypatch):
    folder = tmp_path / "original-run"
    folder.mkdir()
    spec = {"profile": "lite", "apps": 1, "shared": False, "minimum": True}
    (folder / "client-evidence.json").write_text(
        json.dumps({"spec": spec, "iteration": 1, "smoke": False})
    )
    original = b'{"status": "PASS", "evaluator": "older rules"}\n'
    (folder / "result.json").write_bytes(original)

    def reassess(directory, *, write_result=True):
        value = {"spec": spec, "iteration": 1, "status": "FAIL", "run_id": "a" * 16}
        if write_result:
            (directory / "result.json").write_text(json.dumps(value))
        return value

    monkeypatch.setattr("tools.certify.report.summarize", reassess)
    result = report([tmp_path])
    assert result["status"] == "FAIL"
    assert (folder / "result.json").read_bytes() == original
    row = next(row for row in result["topologies"] if row["spec"] == spec)
    assert row["runs"][0]["status"] == "FAIL"


def test_aggregate_output_cannot_overwrite_or_enter_original_evidence(tmp_path):
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "client-evidence.json").write_text("{}")
    receipt = folder / "result.json"
    receipt.write_text("original")
    with pytest.raises(ValueError, match="output exists"):
        validate_output([tmp_path], receipt)
    with pytest.raises(ValueError, match="outside"):
        validate_output([tmp_path], folder / "new-result.json")
    validate_output([tmp_path], tmp_path / "new-aggregate.json")
    assert receipt.read_text() == "original"


def test_systemd_services_stay_in_accounted_parent_with_unprivileged_user(tmp_path, monkeypatch):
    import tools.certify.server as server

    monkeypatch.setattr(server, "ROOT", tmp_path)
    commands = []
    monkeypatch.setattr(server, "run", lambda argv, **_: commands.append(argv))
    deployment = Deployment(
        {
            "id": "a" * 16,
            "profile": "lite",
            "slice": "cmstackcert" + "a" * 16 + ".slice",
            "preflight": {"host": {"run_user": "cmbench", "uid": 1001, "gid": 1001}},
            "units": [],
        }
    )
    deployment.folder.mkdir(parents=True)
    deployment.service(
        "api0", [tmp_path / "venvs/lite/bin/python", "-m", "cmstack.cli", "serve"], role="api"
    )
    cmd = commands[0]
    assert cmd[cmd.index("--slice") + 1] == deployment.state["slice"]
    assert "User=cmbench" in cmd and "NoNewPrivileges=yes" in cmd
    assert "--service-type=exec" in cmd
    assert len(deployment.state["units"]) == 1
    deployment.service("migration", ["/usr/bin/python3.13", "migrate"], wait=True)
    assert "--wait" in commands[1]
    assert len(deployment.state["units"]) == 1


def test_public_export_does_not_expose_database_or_account_secret():
    state = {
        "id": "a" * 16,
        "db_urls": {"0": "postgres://secret"},
        "certificate": "cert",
        "applications": [
            {"index": 0, "url": "https://example.test", "password": "hidden-password"}
        ],
    }
    text = json.dumps(public_export(state))
    assert "secret" not in text and "hidden-password" not in text


def test_export_preserves_compressed_access_logs_and_plain_service_logs(tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    proxy_log = private / "access.log.gz"
    with proxy_log.open("wb") as stream:
        for line in (
            b"GET /api/v1/items HTTP/1.1 200\n",
            b"POST /api/v1/auth/login HTTP/1.1 429 hidden-password\n",
        ):
            stream.write(gzip.compress(line))
    (tmp_path / "api0.log").write_text("application warning\n", encoding="utf-8")
    deployment = SimpleNamespace(
        folder=tmp_path, state={"applications": [{"password": "hidden-password"}]}
    )
    export_files(deployment)
    export_files(deployment)
    with gzip.open(tmp_path / "service-logs.jsonl.gz", "rt", encoding="utf-8") as stream:
        records = [json.loads(line) for line in stream]
    assert records == [
        {"file": "api0.log", "line": "application warning\n"},
        {
            "file": str(proxy_log.relative_to(tmp_path)),
            "line": "GET /api/v1/items HTTP/1.1 200\n",
        },
        {
            "file": str(proxy_log.relative_to(tmp_path)),
            "line": "POST /api/v1/auth/login HTTP/1.1 429 [REDACTED]\n",
        },
    ]


@pytest.mark.parametrize("child_group", ["/cert/pg.service", "/cert-other/pg.service"])
def test_backend_fork_after_snapshot_requires_actual_cgroup(tmp_path, monkeypatch, child_group):
    import tools.certify.server as server

    monkeypatch.setattr(server, "ROOT", tmp_path)
    unit = {"name": "postgres", "role": "postgres", "executable": "/opt/postgres"}
    state = {
        "id": "a" * 16,
        "profile": "standard",
        "preflight": {"host": {"uid": 1001}},
        "cgroup": "/sys/fs/cgroup/cert",
        "units": [unit],
    }
    parent = {
        "pid": 100,
        "start_ticks": 42,
        "executable": "/opt/postgres",
        "cgroup": "0::/cert/pg.service",
    }
    child = {**parent, "pid": 101, "cgroup": "0::" + child_group}
    monkeypatch.setattr(server, "snapshot", lambda *a, **k: {"pids": [100], "processes": [parent]})
    monkeypatch.setattr(server, "process", lambda pid: parent if pid == 100 else child)
    monkeypatch.setattr(
        server,
        "output",
        lambda argv: "ActiveState=active\nMainPID=100\nControlGroup=/cert/pg.service",
    )
    from types import SimpleNamespace

    original_iterdir = Path.iterdir

    def iterdir(path):
        if path == Path("/proc"):
            return iter([SimpleNamespace(name="101", stat=lambda: SimpleNamespace(st_uid=1001))])
        return original_iterdir(path)

    monkeypatch.setattr(Path, "iterdir", iterdir)
    deployment = Deployment(state)
    if child_group == "/cert/pg.service":
        deployment.inventory()
        assert state["inventory"][0]["pid"] == 100
    else:
        with pytest.raises(RuntimeError, match="outside measured cgroup"):
            deployment.inventory()
