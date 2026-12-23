"""External load-generator diagnostics; never included as application services."""

import json
import os
import platform
import subprocess
import threading
import time
from pathlib import Path

from tools.certify.collector import host_snapshot
from tools.certify.timing import ClockIntegrity


class ClientHealth:
    def __init__(self, folder):
        self.path = Path(folder) / "load-host.jsonl"
        self.stop_event = threading.Event()
        self.failure = None
        self.thread = threading.Thread(target=self.collect, daemon=True)
        self.thread.start()

    def collect(self):
        try:
            with self.path.open("x") as out:
                while not self.stop_event.is_set():
                    out.write(
                        json.dumps(
                            {
                                "time": time.time(),
                                "monotonic_ns": time.monotonic_ns(),
                                **host_snapshot(),
                            }
                        )
                        + "\n"
                    )
                    out.flush()
                    self.stop_event.wait(1)
        except Exception as exc:
            self.failure = type(exc).__name__

    def finish(self):
        self.stop_event.set()
        self.thread.join(timeout=5)
        return {
            "healthy": evaluate_health(self.path) and self.failure is None,
            "platform": platform.platform(),
            "cpus": os.cpu_count(),
            "k6": subprocess.check_output(["k6", "version"], text=True).strip(),
            "collection_error": self.failure,
        }


def evaluate_health(path):
    previous, count, okay = None, 0, True
    clock = ClockIntegrity()
    with Path(path).open() as stream:
        for line in stream:
            row = json.loads(line)
            clock.observe(row.get("time"), row.get("monotonic_ns"))
            count += 1
            if row["memory_available_bytes"] < 256 * 1024**2 or row["swap_used_bytes"]:
                okay = False
            if previous:
                # Linux CPU ticks: user/nice/system/idle/iowait/irq/softirq/steal.
                delta = [
                    b - a
                    for a, b in zip(previous["cpu_ticks"][:8], row["cpu_ticks"][:8], strict=True)
                ]
                total = sum(delta)
                busy = total - delta[3] - delta[4]
                if total <= 0 or busy / total > 0.85 or row["time"] - previous["time"] > 5:
                    okay = False
            previous = row
    return okay and count >= 2 and clock.result()["stable"]
