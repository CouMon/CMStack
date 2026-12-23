"""Measurement-only process outside the application cgroup; retains every raw sample."""

import argparse
import json
import os
import signal
import time
from pathlib import Path

from tools.certify.process_trace import Recorder


def kv(path):
    result = {}
    for line in Path(path).read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            result[parts[0].rstrip(":")] = int(parts[1])
    return result


def process_identity(pid):
    """Read cheap identity first; never discard it because later PSS is unavailable."""
    root = Path("/proc") / str(pid)
    partial = {"pid": pid}
    stage = "stat"
    try:
        stat = (root / "stat").read_text()
        tail = stat[stat.rfind(")") + 2 :].split()
        partial.update(start_ticks=int(tail[19]), ppid=int(tail[1]))
        stage = "executable"
        partial["executable"] = os.readlink(root / "exe")
        stage = "cgroup"
        partial["cgroup"] = (root / "cgroup").read_text().strip()
        stage = "name"
        partial["name"] = (root / "comm").read_text().strip()
        stage = "command"
        partial["command"] = (
            (root / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        )
        stage = "identity_recheck"
        stat = (root / "stat").read_text()
        if (
            int(stat[stat.rfind(")") + 2 :].split()[19]) != partial["start_ticks"]
            or os.readlink(root / "exe") != partial["executable"]
            or (root / "cgroup").read_text().strip() != partial["cgroup"]
        ):
            raise ValueError("Process identity changed while observing")
        partial["identity_observed_monotonic_ns"] = time.monotonic_ns()
        return partial, None
    except (OSError, ValueError, IndexError) as exc:
        return None, {
            "pid": pid,
            "status": "UNRESOLVED_IDENTITY",
            "stage": stage,
            "error_type": type(exc).__name__,
            "errno": getattr(exc, "errno", None),
            "partial_identity": partial,
        }


def process_memory(info):
    """RSS/PSS are diagnostic only; a missing read must never become zero."""
    root = Path("/proc") / str(info["pid"])
    result = {**info, "pss_bytes": None, "rss_bytes": None}
    try:
        rollup = kv(root / "smaps_rollup")
        stat = (root / "stat").read_text()
        if int(stat[stat.rfind(")") + 2 :].split()[19]) != info["start_ticks"]:
            raise ValueError("PID reused during diagnostic memory read")
        result.update(
            pss_bytes=rollup["Pss"] * 1024,
            rss_bytes=rollup["Rss"] * 1024,
            memory_observation={"status": "OBSERVED"},
        )
    except (OSError, ValueError, IndexError, KeyError) as exc:
        result["memory_observation"] = {
            "status": "UNAVAILABLE",
            "error_type": type(exc).__name__,
            "errno": getattr(exc, "errno", None),
        }
    return result


def process(pid):
    info, _ = process_identity(pid)
    return process_memory(info) if info is not None else None


def collect_identities(membership):
    identities, failures = [], []
    for pid, groups in membership.items():
        info, error = process_identity(pid)
        if info is not None:
            identities.append({**info, "enumerated_cgroups": groups})
        else:
            failures.append({**error, "enumerated_cgroups": groups})
    return identities, failures


def host_snapshot():
    mem = kv("/proc/meminfo")
    vm = kv("/proc/vmstat")
    cpu = Path("/proc/stat").read_text().splitlines()[0].split()[1:]
    return {
        "memory_total_bytes": mem["MemTotal"] * 1024,
        "memory_available_bytes": mem["MemAvailable"] * 1024,
        "memory_used_including_cache_bytes": (mem["MemTotal"] - mem["MemFree"]) * 1024,
        "page_size": os.sysconf("SC_PAGE_SIZE"),
        "swap_used_bytes": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) * 1024,
        "pswpin": vm.get("pswpin", 0),
        "pswpout": vm.get("pswpout", 0),
        "oom_kill": vm.get("oom_kill", 0),
        "cpu_ticks": [int(x) for x in cpu],
        "loadavg": Path("/proc/loadavg").read_text().strip(),
        "diskstats": Path("/proc/diskstats").read_text(),
        "pressure": {
            name: Path(f"/proc/pressure/{name}").read_text() for name in ("cpu", "memory", "io")
        },
    }


def snapshot(cgroup, inventory=False, previous_pids=None):
    snapshot_begin_ns = time.monotonic_ns()
    group = Path(cgroup)
    paths = [group / "cgroup.procs", *group.rglob("*/cgroup.procs")]
    membership = {}
    for path in paths:
        for pid in path.read_text().split():
            membership.setdefault(int(pid), []).append(str(path.parent))
    pids = sorted(membership)
    if previous_pids is not None and set(pids) != previous_pids:
        inventory = True
    # Capture all cheap identities before smaps, disk statistics, and host memory reads.
    if inventory:
        identities, failures = collect_identities(membership)
    data = {
        "snapshot_begin_ns": snapshot_begin_ns,
        "wall_time": time.time(),
        "monotonic_ns": time.monotonic_ns(),
        "memory_bytes": int((group / "memory.current").read_text()),
        "memory_peak_bytes": int((group / "memory.peak").read_text()),
        "swap_bytes": int((group / "memory.swap.current").read_text()),
        "cpu": kv(group / "cpu.stat"),
        "events": kv(group / "memory.events"),
        "memory_stat": kv(group / "memory.stat"),
        "pids": pids,
        "host": host_snapshot(),
    }
    if inventory:
        data["processes"] = [process_memory(info) for info in identities]
        data["process_failures"] = failures
        data["pid_membership"] = {str(pid): groups for pid, groups in membership.items()}
    data["snapshot_end_ns"] = time.monotonic_ns()
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    state = json.loads(args.state.read_text())
    folder = args.state.parent
    stop = False

    def finish(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, finish)
    signal.signal(signal.SIGINT, finish)
    deadline = time.monotonic() + 10800
    sequence = 0
    previous_pids = set()
    previous_phase = None
    trace = Recorder(folder)
    trace.start()
    with (folder / "samples.jsonl").open("x", buffering=1) as out:
        try:
            while not stop and time.monotonic() < deadline:
                begin = time.monotonic()
                phase = json.loads((folder / "phase.json").read_text())
                row = snapshot(
                    state["cgroup"],
                    inventory=sequence % 20 == 0 or phase != previous_phase,
                    previous_pids=previous_pids,
                )
                previous_phase = phase
                previous_pids = set(row["pids"])
                row["phase"] = phase["name"]
                row["sequence"] = sequence
                out.write(json.dumps(row, separators=(",", ":")) + "\n")
                sequence += 1
                time.sleep(max(0, 0.25 - (time.monotonic() - begin)))
        finally:
            trace.close()
        out.write(
            json.dumps(
                {
                    "collector_finished": True,
                    "samples": sequence,
                    "monotonic_ns": time.monotonic_ns(),
                }
            )
            + "\n"
        )


if __name__ == "__main__":
    main()
