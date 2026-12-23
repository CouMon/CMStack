"""Loss-checked kernel lifecycle evidence, independent of application resource accounting.

Uses an owned tracefs instance and the standard library only. Original /proc read
failures are retained. A fork/exit chain can supplement them only when all events
and an earlier direct parent identity are available; it never guesses a program
from a service's name or from cgroup membership alone.
"""

import hashlib
import json
import os
import re
import select
import threading
import time
import uuid
from pathlib import Path

EVENTS = (
    "task/task_newtask",
    "sched/sched_process_fork",
    "sched/sched_process_exec",
    "sched/sched_process_exit",
    "cgroup/cgroup_attach_task",
)
LINE = re.compile(
    r"^\s*.*-(?P<actor>\d+)\s+\[(?P<cpu>\d+)\]\s+\S+\s+"
    r"(?P<seconds>\d+)\.(?P<fraction>\d+):\s+(?P<event>\w+):\s*(?P<detail>.*)$"
)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Recorder:
    """An isolated trace buffer; never changes the global tracer or application cgroup."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.instance = Path("/sys/kernel/tracing/instances") / ("cmcert-" + uuid.uuid4().hex)
        self.stop = threading.Event()
        self.errors = []
        self.fd = None
        self.thread = None
        self.started_ns = None

    def _write(self, name, value):
        (self.instance / name).write_text(value)

    def _drain(self):
        try:
            with (self.folder / "process-events.trace").open("xb") as stream:
                while True:
                    try:
                        block = os.read(self.fd, 65536)
                    except BlockingIOError:
                        if self.stop.is_set():
                            break
                        select.select([self.fd], [], [], 0.05)
                        continue
                    if block:
                        stream.write(block)
                    elif self.stop.is_set():
                        break
                    else:
                        time.sleep(0.01)
        except Exception as exc:
            self.errors.append(type(exc).__name__ + ": " + str(exc))

    def start(self):
        self.instance.mkdir()
        try:
            self._write("tracing_on", "0")
            self._write("current_tracer", "nop")
            self._write("trace_clock", "mono")
            self._write("buffer_size_kb", "1024")
            for event in EVENTS:
                self._write("events/" + event + "/enable", "1")
            self.fd = os.open(self.instance / "trace_pipe", os.O_RDONLY | os.O_NONBLOCK)
            self.thread = threading.Thread(target=self._drain, daemon=True)
            self.thread.start()
            self._write("tracing_on", "1")
            self._write("trace_marker", "CMSTACK_TRACE_START")
            self.started_ns = time.monotonic_ns()
            (self.folder / "process-trace-ready.json").write_text(
                json.dumps({"protocol": 1, "pid": os.getpid(), "started_ns": self.started_ns})
            )
        except Exception:
            self.close()
            raise

    def close(self):
        if not self.instance.exists():
            return
        if self.started_ns is not None:
            self._write("trace_marker", "CMSTACK_TRACE_END")
        self._write("tracing_on", "0")
        stopped_ns = time.monotonic_ns()
        self.stop.set()
        if self.thread:
            self.thread.join(5)
            if self.thread.is_alive():
                self.errors.append("Trace reader did not finish")
        stats = {}
        for path in (self.instance / "per_cpu").glob("cpu*/stats"):
            stats[path.parent.name] = dict(
                line.split(":", 1) for line in path.read_text().splitlines() if ":" in line
            )
        trace = self.folder / "process-events.trace"
        receipt = {
            "protocol": 1,
            "started_ns": self.started_ns,
            "stopped_ns": stopped_ns,
            "errors": self.errors,
            "events": EVENTS,
            "clock": (self.instance / "trace_clock").read_text(),
            "stats": stats,
            "trace_sha256": digest(trace) if trace.exists() else None,
            "scope": "MEASUREMENT_EQUIPMENT_OUTSIDE_APPLICATION_CGROUP",
        }
        (self.folder / "process-trace.json").write_text(json.dumps(receipt, indent=2) + "\n")
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        for event in EVENTS:
            self._write("events/" + event + "/enable", "0")
        self.instance.rmdir()


def parse_trace(path):
    result = []
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        match = LINE.fullmatch(line)
        if not match:
            raise ValueError(f"Unparsed kernel event on line {number}")
        event = match.groupdict()
        event.update(
            line=number,
            actor=int(event["actor"]),
            ns=int(event["seconds"]) * 1_000_000_000 + int(event["fraction"].ljust(9, "0")),
        )
        result.append(event)
    return result


def audit(folder, units):
    """Offline positive proof; unavailable/ambiguous evidence yields no resolutions."""
    try:
        return _audit(Path(folder), units)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        return {
            "valid": False,
            "errors": [type(exc).__name__ + ": " + str(exc)],
            "resolutions": {},
            "lifecycles": [],
        }


def _audit(folder, units):
    receipt = json.loads((folder / "process-trace.json").read_text())
    events = parse_trace(folder / "process-events.trace")
    if (
        receipt["protocol"] != 1
        or receipt["errors"]
        or "[mono]" not in receipt["clock"]
        or set(receipt["events"]) != set(EVENTS)
        or digest(folder / "process-events.trace") != receipt["trace_sha256"]
    ):
        raise ValueError("Invalid lifecycle trace receipt")
    if not receipt["stats"]:
        raise ValueError("Missing per-CPU loss counters")
    for stats in receipt["stats"].values():
        for key in ("entries", "overrun", "commit overrun", "dropped events"):
            if int(stats[key]) != 0:
                raise ValueError("Kernel trace lost or retained unread events: " + key)
    if sum(int(s["read events"]) for s in receipt["stats"].values()) != len(events):
        raise ValueError("Kernel event count differs from raw trace")
    markers = [e for e in events if e["event"] == "tracing_mark_write"]
    if [e["detail"] for e in markers] != ["CMSTACK_TRACE_START", "CMSTACK_TRACE_END"]:
        raise ValueError("Missing or duplicate trace boundary")
    start, end = markers[0]["ns"], markers[-1]["ns"]
    groups = {u["cgroup"].removeprefix("/sys/fs/cgroup"): u for u in units}
    parents = {u["pid"] for u in units}
    timeline, failures = [], []
    previous = None
    final_seen = False
    for line in (folder / "samples.jsonl").open(encoding="utf-8"):
        row = json.loads(line)
        if row.get("collector_finished"):
            final_seen = True
            continue
        begin, finish = row["snapshot_begin_ns"], row["snapshot_end_ns"]
        if final_seen or not start <= begin <= row["monotonic_ns"] <= finish <= end + 999:
            raise ValueError("Trace does not cover a resource snapshot")
        for proc in row.get("processes", []):
            if not begin <= proc["identity_observed_monotonic_ns"] <= finish:
                raise ValueError("Direct identity outside its snapshot")
            timeline.append((proc["identity_observed_monotonic_ns"], 1, "anchor", proc))
        for failure in row.get("process_failures", []):
            # sched_process_exit precedes final task removal. A newly created
            # child can therefore still be enumerated after its exit event.
            # Bound that case by the preceding completed, PID-absent snapshot,
            # rather than an arbitrary grace period around the current sample.
            absent_after = (
                previous["snapshot_end_ns"]
                if previous is not None
                and previous["sequence"] + 1 == row["sequence"]
                and previous["snapshot_end_ns"] <= begin
                and failure["pid"] not in previous["pids"]
                else None
            )
            failures.append((row["sequence"], begin, finish, absent_after, failure))
        previous = row
    if not final_seen:
        raise ValueError("Resource collector did not finish")
    timeline.extend((e["ns"], 0, e["event"], e) for e in events)
    # The textual trace has microsecond resolution. Equal-time kernel events keep
    # their recorded order. Recovery requires a strict earlier parent anchor.
    timeline.sort(key=lambda item: (item[0], item[1]))
    current, history, pending, creations = {}, [], {}, {}
    errors = []

    def issue(text):
        errors.append(text)

    for ns, _, kind, data in timeline:
        if kind == "anchor":
            pid, group = data["pid"], data["cgroup"].split("::")[-1]
            node = current.get(pid)
            if node is None:
                node = {
                    "pid": pid,
                    "birth_ns": None,
                    "fork_line": None,
                    "parent": None,
                    "thread": False,
                    "exit_ns": None,
                    "changes": [],
                    "seed": data,
                    "anchor_ns": ns,
                    "executable": data["executable"],
                    "cgroup": group,
                    "start_ticks": data["start_ticks"],
                    "observations": 0,
                }
                current[pid] = node
                history.append(node)
            if (
                node["executable"] is not None
                and node["executable"] != data["executable"]
                or node["cgroup"] is not None
                and node["cgroup"] != group
                or node.get("start_ticks") is not None
                and node["start_ticks"] != data["start_ticks"]
            ):
                issue("Direct identity changed without a valid lifecycle: " + str(pid))
            node.update(
                executable=data["executable"], cgroup=group, start_ticks=data["start_ticks"]
            )
            if not node.get("seed"):
                node.update(seed=data, anchor_ns=ns)
            node["observations"] += 1
        elif kind == "task_newtask":
            match = re.fullmatch(
                r"pid=(\d+) comm=(.*?) clone_flags=([0-9a-fA-F]+) oom_score_adj=-?\d+",
                data["detail"],
            )
            if not match:
                raise ValueError("Unsupported task_newtask format")
            pid = int(match[1])
            creations.setdefault(pid, []).append(ns)
            pending[pid] = (data, bool(int(match[3], 16) & 0x10000), match[2])
        elif kind == "sched_process_fork":
            match = re.fullmatch(
                r"comm=.*? pid=(\d+) child_comm=.*? child_pid=(\d+)", data["detail"]
            )
            if not match:
                raise ValueError("Unsupported fork format")
            parent_pid, pid = int(match[1]), int(match[2])
            born = pending.pop(pid, None)
            if born is None or born[0]["actor"] != parent_pid or born[0]["ns"] > ns:
                raise ValueError("Fork lacks matching task creation")
            parent = current.get(parent_pid)
            if pid in current:
                issue("PID reused without a recorded exit: " + str(pid))
            if parent is None:
                continue
            node = {
                "pid": pid,
                "birth_ns": born[0]["ns"],
                "fork_ns": ns,
                "fork_line": data["line"],
                "parent": parent,
                "thread": born[1],
                "name": born[2],
                "exit_ns": None,
                "changes": [],
                "seed": None,
                "anchor_ns": None,
                "start_ticks": None,
                "observations": 0,
                "executable": parent["executable"],
                "cgroup": parent["cgroup"],
            }
            current[pid] = node
            history.append(node)
        elif kind == "sched_process_exec":
            match = re.fullmatch(r"filename=(.*?) pid=(\d+) old_pid=(\d+)", data["detail"])
            if not match:
                raise ValueError("Unsupported exec format")
            for pid in set((int(match[2]), int(match[3]))):
                node = current.get(pid)
                if node:
                    node["changes"].append(data)
                    if node["cgroup"] in groups:
                        issue("Observed exec in measured service: " + str(pid) + " " + match[1])
                    node["executable"] = None
        elif kind == "cgroup_attach_task":
            match = re.fullmatch(
                r"dst_root=\d+ dst_id=\d+ dst_level=\d+ dst_path=(.*?) pid=(\d+) comm=.*",
                data["detail"],
            )
            if not match:
                raise ValueError("Unsupported cgroup-attach format")
            group, pid = match[1], int(match[2])
            node = current.get(pid)
            if group in groups or (node and node["cgroup"] in groups):
                issue("Observed cgroup movement into/out of measured service: " + str(pid))
            if node:
                node["changes"].append(data)
                node["cgroup"] = group
        elif kind == "sched_process_exit":
            match = re.fullmatch(r"comm=.*? pid=(\d+) prio=-?\d+", data["detail"])
            if not match:
                raise ValueError("Unsupported exit format")
            node = current.pop(int(match[1]), None)
            if node:
                node.update(exit_ns=ns, exit_line=data["line"])
        elif kind != "tracing_mark_write":
            raise ValueError("Unexpected lifecycle event: " + kind)

    def proof(node, at_ns):
        if node["changes"]:
            return None
        if node["seed"] and node["anchor_ns"] < at_ns - 1000:
            seed = node["seed"]
            return {
                "direct_parent_identity": {
                    k: seed[k]
                    for k in (
                        "pid",
                        "start_ticks",
                        "executable",
                        "cgroup",
                        "identity_observed_monotonic_ns",
                    )
                },
                "fork_lines": [],
            }
        parent = node.get("parent")
        if parent and node["fork_ns"] < at_ns - 1000:
            chain = proof(parent, node["birth_ns"])
            if chain:
                chain["fork_lines"].append(node["fork_line"])
            return chain
        return None

    resolutions = {}
    for sequence, begin, finish, absent_after, failure in failures:
        pid = failure["pid"]
        lower = absent_after if absent_after is not None else begin - 1000
        candidates = [
            n
            for n in history
            if n["pid"] == pid
            and (n["birth_ns"] is None or n["birth_ns"] <= finish)
            and (n["exit_ns"] is None or n["exit_ns"] >= lower)
        ]
        if len(candidates) != 1 or pid in parents:
            continue
        node = candidates[0]
        if (
            node["thread"]
            or not node["parent"]
            or node["changes"]
            or node["exit_ns"] is None
            or not lower <= node["exit_ns"] <= finish
            or failure["error_type"] not in ("FileNotFoundError", "ProcessLookupError")
            or failure.get("errno") not in (2, 3)
            or failure.get("enumerated_cgroups") != ["/sys/fs/cgroup" + str(node["cgroup"])]
        ):
            continue
        prior_exit = node["exit_ns"] < begin - 1000
        if [at for at in creations.get(pid, []) if node["birth_ns"] <= at <= finish] != [
            node["birth_ns"]
        ]:
            continue
        if prior_exit and (
            absent_after is None
            or node["birth_ns"] is None
            or node["birth_ns"] <= absent_after + 1000
            or [at for at in creations.get(pid, []) if lower <= at <= finish] != [node["birth_ns"]]
        ):
            continue
        partial = failure.get("partial_identity", {})
        if any(
            partial.get(key) is not None and partial[key] != value
            for key, value in (
                ("executable", node["executable"]),
                ("start_ticks", node["start_ticks"]),
                ("ppid", node["parent"]["pid"]),
                ("cgroup", "0::" + node["cgroup"]),
            )
        ):
            continue
        chain = proof(node["parent"], node["birth_ns"])
        unit = groups.get(node["cgroup"], {})
        if chain and unit.get("executable") == node["executable"]:
            resolutions[f"{sequence}:{pid}"] = {
                "pid": pid,
                "sequence": sequence,
                "source": "LOSS_CHECKED_KERNEL_FORK_AND_EXIT_WITH_DIRECT_PARENT_ANCHOR",
                "executable": node["executable"],
                "cgroup": node["cgroup"],
                "ppid": node["parent"]["pid"],
                "name": node["name"],
                "birth_ns": node["birth_ns"],
                "exit_ns": node["exit_ns"],
                "fork_line": node["fork_line"],
                "exit_line": node["exit_line"],
                "exit_before_snapshot": prior_exit,
                "previous_absent_snapshot_end_ns": absent_after if prior_exit else None,
                "ancestry": chain,
                "start_ticks": node["start_ticks"],
                "rss_bytes": None,
                "pss_bytes": None,
                "command": None,
            }
    lifecycles = [
        {k: v for k, v in n.items() if k not in ("parent", "seed")}
        | {"parent_pid": n["parent"]["pid"] if n["parent"] else None}
        for n in history
        if n["cgroup"] in groups
    ]
    return {
        "valid": not errors,
        "errors": errors,
        "resolutions": resolutions if not errors else {},
        "lifecycles": lifecycles,
        "trace_sha256": receipt["trace_sha256"],
        "kernel_events": len(events),
        "original_proc_failures": len(failures),
        "clock": "mono",
        "loss_counters": receipt["stats"],
    }
