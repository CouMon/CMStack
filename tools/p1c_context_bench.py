"""Measure local ContextEngine calls on this checkout with disposable indexes."""

import hashlib
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

import pydantic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages/cmstack/src"))
from cmstack.context_engine import ContextEngine  # noqa: E402

OUTPUT = ROOT / "reports/p1c/context-benchmark.json"
SCRATCH = ROOT / ".local/p1c-context-bench"
REPEATS = 3
LIMITS = {"max_files": 5, "max_chars": 4500, "excerpt_chars": 800}
TASKS = [
    ("permission checks", "allowed_permissions require_permission", ["permissions"]),
    ("worker lease recovery", "lease_seconds recover dispatch_schedules", ["modules"]),
    ("form controls", "CmField CmButton busy", ["pages", "component"]),
]


def timed(call, *args):
    start = perf_counter_ns()
    result = call(*args)
    return result, round((perf_counter_ns() - start) / 1e6, 3)


def search(cache, query, categories):
    engine = ContextEngine(ROOT, index_path=cache)
    return engine.search(query, categories=categories, **LIMITS)


def timings(samples):
    return {"median_ms": median(samples), "samples_ms": samples}


def fixture(root):
    src = root / "src"
    src.mkdir(parents=True)
    for i in range(64):
        (src / f"part{i}.py").write_text(f"value = {i}\n", encoding="utf-8")
    engine = ContextEngine(root)
    initial = engine.index()
    target = src / "part0.py"
    target.write_text("changed_marker = 999\n", encoding="utf-8")
    changed, elapsed = timed(engine.index)
    if (
        initial.indexed_files != 64
        or changed.changed_files != ["src/part0.py"]
        or (changed.deleted_files or changed.indexed_files != 64)
    ):
        raise RuntimeError("Unexpected incremental refresh in isolated fixture")
    return {"synthetic_files": 64, "changed_files": 1, "index_ms": elapsed}


def benchmark(directory):
    cache = directory / "index.json"
    corpus = None
    clean = []
    tasks = []
    for task, query, categories in TASKS:
        cold, warm = [], []
        for _ in range(REPEATS):
            cache.unlink(missing_ok=True)
            first, elapsed = timed(search, cache, query, categories)
            cold.append(elapsed)
            repeat, elapsed = timed(search, cache, query, categories)
            warm.append(elapsed)
            status, elapsed = timed(ContextEngine(ROOT, index_path=cache).index)
            clean.append(elapsed)
            if (
                not first.hits
                or first.stale
                or first != repeat
                or status.changed_files
                or (status.deleted_files or status.stale)
            ):
                raise RuntimeError("Search mismatch, empty result or checkout changed during run")
            records = json.loads(cache.read_bytes())["files"]
            hashes = {k: v["sha256"] for k, v in records.items() if v["sha256"]}
            fingerprint = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
            if corpus and fingerprint != corpus["paths_and_content_sha256"]:
                raise RuntimeError("Indexed checkout changed between samples. Rerun when stable.")
            corpus = {
                "indexed_files": status.indexed_files,
                "indexed_source_bytes": sum(records[k]["size_bytes"] for k in hashes),
                "paths_and_content_sha256": fingerprint,
                "index_bytes": cache.stat().st_size,
            }
        tasks.append(
            {
                "task": task,
                "query": query,
                "categories": categories,
                "cold_search": timings(cold),
                "warm_search": timings(warm),
                "identical_cold_warm_results": True,
                "delivered_utf8_bytes": len(first.model_dump_json().encode()),
                "files": len(first.hits),
                "paths": [hit.path for hit in first.hits],
            }
        )
    return {
        "corpus": corpus,
        "tasks": tasks,
        "unchanged_index": timings(clean),
        "single_file_increment": fixture(directory / "fixture"),
    }


def main():
    if SCRATCH.resolve() != SCRATCH or OUTPUT.resolve() != OUTPUT:
        raise ValueError("Benchmark directories must be inside the checkout without links")
    SCRATCH.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=SCRATCH) as tmp:
        report = benchmark(Path(tmp))
    report.update(
        {
            "measured_at_utc": datetime.now(UTC).isoformat(),
            "invocation": ".venv/Scripts/python.exe -B tools/p1c_context_bench.py",
            "environment": {
                "os": platform.platform(),
                "python": platform.python_version(),
                "machine": platform.machine(),
                "pydantic": pydantic.__version__,
            },
            "search_limits": LIMITS,
            "tokens": None,
            "model_calls": 0,
            "method": [
                "Each pair uses a new disk index, then reuses it. Each search creates a new engine.",
                "Elapsed wall time includes search and refresh, excluding imports and serialization.",
                "Unchanged indexing times index() only after each warm search.",
                "Bytes count the identical compact UTF-8 result JSON, excluding transport framing.",
            ],
            "limitations": [
                "Serial in-process samples. OS caches and other machine activity are uncontrolled.",
                "Only the synthetic fixture is edited. Its latency cannot represent this checkout.",
                "No model savings, task-completion or Linux release conclusions.",
            ],
        }
    )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    destination = OUTPUT
    if destination.exists():
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        destination = OUTPUT.with_stem(f"{OUTPUT.stem}-{stamp}")
    with destination.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, indent=2) + "\n")
    print(destination.relative_to(ROOT))


if __name__ == "__main__":
    main()
