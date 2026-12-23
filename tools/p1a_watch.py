"""Read-only progress snapshots for the active P1-A harness."""

import json
import time
from pathlib import Path

root = Path.cwd()
folder = root / "reports/p1a"
for _ in range(240):
    state = {"time": time.time(), "l1": {}, "l2": {}}
    for p in folder.glob("l1-*.json"):
        d = json.loads(p.read_text())
        state["l1"][p.stem] = d["status"]
    for profile, port in [("lite", 51000), ("standard", 52000)]:
        completed = folder / f"l2-all-{profile}.json"
        if completed.exists():
            d = json.loads(completed.read_text())
            state["l2"][profile] = {
                "status": d["status"],
                "phases": d.get("phases", {}),
                "failures": d.get("failures", []),
            }
            continue
        item = {"status": "RUNNING"}
        for process in Path("/proc").iterdir():
            if not process.name.isdigit():
                continue
            try:
                args = (process / "cmdline").read_bytes().split(b"\0")
                if b"cmstack.cli" not in args or str(port).encode() not in args:
                    continue
                group = Path(
                    "/sys/fs/cgroup" + (process / "cgroup").read_text().strip().split("::")[-1]
                ).parent
                item["memory_bytes"] = int((group / "memory.current").read_text())
                item["kernel_peak_bytes"] = int((group / "memory.peak").read_text())
                directory = root / ".local/bench" / group.name.removesuffix(".slice")
                for name in ["idle_before", "load", "idle_after"]:
                    p = directory / (name + ".jsonl")
                    if not p.exists():
                        continue
                    with p.open("rb") as stream:
                        first = json.loads(stream.readline())
                        stream.seek(max(0, p.stat().st_size - 50000))
                        lines = stream.read().splitlines()
                    last = json.loads(lines[-1])
                    item["phase"] = name
                    item["phase_elapsed_seconds"] = round(last["time"] - first["time"], 1)
            except (OSError, ValueError, json.JSONDecodeError):
                continue
        state["l2"][profile] = item
    target = folder / "live-status.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(state))
    temporary.replace(target)
    if len(state["l1"]) == 16 and all(v["status"] != "RUNNING" for v in state["l2"].values()):
        break
    time.sleep(15)
