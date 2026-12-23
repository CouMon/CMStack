"""CLI adapter to existing Linux harness or a portable HTTP latency diagnostic."""

import argparse
import concurrent.futures
import json
import time
import urllib.request
from pathlib import Path


def main(arguments):
    if "--linux" in arguments:
        # The project supplies its workload. Reuse the full existing collector/harness.
        import sys

        from .cli import resolve
        from .project import configuration

        entry = configuration().get("benchmark", {}).get("linux")
        if not entry:
            raise ValueError("No full-cgroup Linux workload configured in [benchmark].linux")
        sys.argv = ["cmstack benchmark", *[value for value in arguments if value != "--linux"]]
        resolve(entry)()
        return
    parser = argparse.ArgumentParser(prog="cmstack benchmark")
    parser.add_argument("--url", required=True)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--output", type=Path, default=Path("reports/http-benchmark.json"))
    args = parser.parse_args(arguments)
    if not 1 <= args.requests <= 100000 or not 1 <= args.concurrency <= 32:
        parser.error("requests=1..100000 and concurrency=1..32 required")

    def measure(_):
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(args.url, timeout=10) as response:
                response.read()
                status = response.status
        except OSError:
            status = 0
        return {"milliseconds": (time.perf_counter() - start) * 1000, "status": status}

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(measure, range(args.requests)))
    ordered = sorted(item["milliseconds"] for item in results)
    report = {
        "status": "MEASURED_HTTP_ONLY",
        "complete_runtime_resources": "UNVERIFIED",
        "url": args.url,
        "requests": len(results),
        "error_rate": sum(item["status"] != 200 for item in results) / len(results),
        "p95_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
        "p99_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
