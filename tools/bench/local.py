"""Real HTTP smoke performance + Windows process measurements. Never a Linux gate PASS."""

import argparse
import json
import platform
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psutil


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--profile", choices=["lite", "standard"], default="lite")
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--benchmark", action="store_true")
    args = p.parse_args()
    stem = f"bench-{args.profile}" if args.benchmark else args.profile
    state = json.loads(Path(f".local/{stem}-server.json").read_text())
    credential_file = (
        f"{stem}-credentials.json"
        if args.benchmark
        else ("credentials.json" if args.profile == "lite" else "standard-credentials.json")
    )
    credentials = json.loads((Path(".local") / credential_file).read_text())
    from cmstack.config import Settings
    from cmstack.database import make_engine
    from sqlalchemy import text

    if args.profile == "lite":
        db_url = (
            "sqlite:///.local/benchmark.db" if args.benchmark else "sqlite:///.local/reference.db"
        )
    else:
        pg = json.loads(Path(".local/postgres.json").read_text())
        name = "cmstack_benchmark" if args.benchmark else "cmstack_reference"
        db_url = (
            f"postgresql+psycopg://cmstack_app:{pg['app_password']}@127.0.0.1:{pg['port']}/{name}"
        )
    engine = make_engine(Settings(database_url=db_url))
    with engine.connect() as connection:
        fixture = {
            "users": connection.scalar(text("select count(*) from auth_users")),
            "items": connection.scalar(text("select count(*) from items")),
        }
    engine.dispose()
    if args.benchmark and fixture != {"users": 100, "items": 10000}:
        raise SystemExit("Benchmark fixture drift; use a fresh dedicated benchmark database")
    url = state["url"]
    api = psutil.Process(state["pid"])
    if abs(api.create_time() - state["created"]) >= 1:
        raise SystemExit("Stale PID file; refusing to measure a different process")
    roots = [api]
    if args.profile == "standard":
        data = Path(".tools/pgdata/postmaster.pid").read_text().splitlines()
        roots.append(psutil.Process(int(data[0])))
    samples = []
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            processes = {p.pid: p for root in roots for p in [root, *root.children(recursive=True)]}
            values = []
            for process in processes.values():
                try:
                    mem = process.memory_info()
                    values.append(
                        {
                            "pid": process.pid,
                            "name": process.name(),
                            "rss_bytes": mem.rss,
                            "private_bytes": getattr(mem, "private", None),
                            "cpu_seconds": sum(process.cpu_times()[:2]),
                        }
                    )
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass
            samples.append({"time": time.time(), "processes": values})
            stop.wait(0.25)

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    client = httpx.Client(base_url=url, headers={"Origin": url}, timeout=10, trust_env=False)
    login = client.post(
        "/api/v1/auth/login",
        json={"username": credentials["username"], "password": credentials["password"]},
    )
    login.raise_for_status()
    headers = {"Origin": url, "X-CSRF-Token": login.json()["csrf_token"]}
    client.headers.update(headers)
    own = client.post("/api/v1/items", json={"title": "resource probe", "description": "x" * 1024})
    own.raise_for_status()
    item = own.json()
    changed = client.patch(
        "/api/v1/items/" + item["id"],
        json={
            "title": "resource probe",
            "description": "x" * 1024,
            "status": "done",
            "version": item["version"],
        },
    )
    changed.raise_for_status()
    client.delete(
        "/api/v1/items/" + item["id"], params={"version": changed.json()["version"]}
    ).raise_for_status()
    # Idle before and after actual HTTP traffic, retaining all allocated memory.
    time.sleep(5)
    load_start = time.time()
    deadline = load_start + args.seconds
    latencies = []
    errors = []
    lock = threading.Lock()

    def worker(index):
        with httpx.Client(
            base_url=url, cookies=client.cookies, headers=headers, timeout=10, trust_env=False
        ) as connection:
            created = connection.post(
                "/api/v1/items", json={"title": f"load {index}", "description": "x" * 1024}
            )
            created.raise_for_status()
            record = created.json()
            iteration = 0
            while time.time() < deadline:
                start = time.perf_counter()
                try:
                    if iteration % 10 < 5:
                        response = connection.get("/api/v1/items/" + record["id"])
                    elif iteration % 10 < 8:
                        response = connection.get("/api/v1/items?limit=20")
                    else:
                        response = connection.patch(
                            "/api/v1/items/" + record["id"],
                            json={
                                "title": record["title"],
                                "description": record["description"],
                                "status": "done" if record["status"] == "open" else "open",
                                "version": record["version"],
                            },
                        )
                        if response.is_success:
                            record = response.json()
                    elapsed = (time.perf_counter() - start) * 1000
                    with lock:
                        latencies.append(elapsed)
                        if not response.is_success:
                            errors.append(response.status_code)
                except httpx.HTTPError as exc:
                    with lock:
                        errors.append(type(exc).__name__)
                iteration += 1
            connection.delete(
                "/api/v1/items/" + record["id"], params={"version": record["version"]}
            ).raise_for_status()

    try:
        with ThreadPoolExecutor(args.concurrency) as pool:
            list(pool.map(worker, range(args.concurrency)))
        load_end = time.time()
        time.sleep(5)
    finally:
        stop.set()
        thread.join()
        client.post("/api/v1/auth/logout").raise_for_status()
        client.close()

    def summarize(rows):
        totals = [sum(p["rss_bytes"] for p in row["processes"]) for row in rows]
        private = [sum(p["private_bytes"] or 0 for p in row["processes"]) for row in rows]
        cpu_delta = 0.0
        for before, after in zip(rows, rows[1:], strict=False):
            previous = {p["pid"]: p["cpu_seconds"] for p in before["processes"]}
            cpu_delta += sum(
                max(0, p["cpu_seconds"] - previous.get(p["pid"], p["cpu_seconds"]))
                for p in after["processes"]
            )
        elapsed = rows[-1]["time"] - rows[0]["time"] if len(rows) > 1 else 0
        return {
            "max_rss_sum_bytes": max(totals, default=0),
            "max_private_sum_bytes": max(private, default=0),
            "samples": len(rows),
            "cpu_percent_one_core": 100 * cpu_delta / elapsed if elapsed else None,
        }

    ordered = sorted(latencies)

    def percentile(p):
        return ordered[min(int(len(ordered) * p), len(ordered) - 1)] if ordered else None

    report = {
        "status": "MEASURED_LOCAL_ONLY",
        "linux_full_runtime_gate": "UNVERIFIED",
        "reason": "No Nginx, cgroup page cache or Linux accounting; summed Windows working sets can double count shared pages",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "profile": args.profile,
        "fixture": fixture,
        "load_model": "closed-loop HTTP smoke; not the release open-arrival workload",
        "duration_seconds": load_end - load_start,
        "concurrency": args.concurrency,
        "requests": len(latencies),
        "requests_per_second": len(latencies) / (load_end - load_start),
        "errors": errors,
        "latency_ms": {"p50": percentile(0.5), "p95": percentile(0.95), "p99": percentile(0.99)},
        "idle_before": summarize([s for s in samples if s["time"] < load_start]),
        "load": summarize([s for s in samples if load_start <= s["time"] <= load_end]),
        "idle_after": summarize([s for s in samples if s["time"] > load_end]),
        "process_samples": samples,
    }
    Path("reports").mkdir(exist_ok=True)
    path = Path(f"reports/local-{args.profile}-performance.json")
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "process_samples"}, indent=2))


if __name__ == "__main__":
    main()
