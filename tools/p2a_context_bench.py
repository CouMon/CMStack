"""Bounded P1-C replay and paired measurements on the current checkout."""

import hashlib
import importlib.util
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from zipimport import zipimporter

import pydantic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages/cmstack/src"))
from cmstack import context_engine  # noqa: E402

REPORTS = ROOT / "reports/p2a"
HISTORY = ROOT / "reports/p1c/context-benchmark-20261215T052728499630Z.json"
WHEEL = ROOT / "dist/p1c/cmstack-0.2.2-py3-none-any.whl"
WHEEL_SHA = "418a0503ec4ac96c7e30a7da192c67463baff9f7b475aabfafcc38a76edd65cb"
TASKS = [
    ("用户权限校验", "permissions", "auth/permissions.py"),
    ("任务租约恢复", "modules", "tasks/queue.py"),
    ("permission checks", "permissions", "auth/permissions.py"),
    ("renew lease", "modules", "tasks/worker.py"),
    ("worker 租约重试", "modules", "tasks/queue.py"),
    ("invoice 表单", "pages", "invoices/InvoicesForm.vue"),
]


def baseline():
    if WHEEL.resolve() != WHEEL or hashlib.sha256(WHEEL.read_bytes()).hexdigest() != WHEEL_SHA:
        raise ValueError("Benchmark requires the frozen 0.2.2 wheel")
    importer = zipimporter(str(WHEEL / "cmstack"))
    spec = importer.find_spec("context_engine")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    importer.exec_module(module)
    return module.ContextEngine


def sample(cls, cache, task, limits):
    cache.unlink(missing_ok=True)
    options = {"diagnostics": True} if cls is context_engine.ContextEngine else {}
    row = {}
    for phase in ("cold", "warm", "unchanged"):
        start = perf_counter_ns()
        cpu = process_time_ns()
        engine = cls(ROOT, index_path=cache, **options)
        if phase == "unchanged":
            result = engine.index()
        else:
            result = engine.search(task["query"], categories=task["categories"], **limits)
        row[phase] = {
            "wall_ms": round((perf_counter_ns() - start) / 1e6, 3),
            "cpu_ms": round((process_time_ns() - cpu) / 1e6, 3),
            "metrics": getattr(engine, "metrics", None),
        }
        if phase == "cold":
            first = result
            records = engine._metadata
            hashes = {k: r["sha256"] for k, r in records.items() if r["sha256"]}
            row.update(
                corpus_sha256=hashlib.sha256(
                    json.dumps(hashes, sort_keys=True).encode()
                ).hexdigest(),
                indexed_files=len(hashes),
                source_bytes=sum(records[k]["size_bytes"] for k in hashes),
                index_bytes=cache.stat().st_size,
                paths=[hit.path for hit in result.hits],
                delivered_utf8_bytes=len(result.model_dump_json().encode()),
            )
            del records
        elif phase == "warm":
            row["identical"] = bool(first.hits) and not first.stale and first == result
        else:
            row["stable"] = not (result.stale or result.changed_files or result.deleted_files)
        del engine
    return row


def retrieval(cls, cache, limits):
    queries = []
    for query, category, target in TASKS:
        result = cls(ROOT, index_path=cache).search(query, categories=[category], **limits)
        paths = [hit.path for hit in result.hits]
        rank = next((i for i, path in enumerate(paths, 1) if path.endswith("/" + target)), None)
        queries.append(dict(query=query, category=category, target=target, rank=rank, paths=paths))
    return queries


def incremental(root):
    src = root / "src"
    src.mkdir(parents=True)
    for i in range(64):
        (src / f"part{i}.py").write_text(f"value = {i}\n", encoding="utf8")
    engine = context_engine.ContextEngine(root, diagnostics=True)
    engine.index()
    rows = {}
    for action in ("change", "add", "delete", "corrupt", "unchanged"):
        if action == "change":
            (src / "part0.py").write_text("changed_marker = 999\n", encoding="utf8")
        elif action == "add":
            (src / "extra.py").write_text("extra_marker = 999\n", encoding="utf8")
        elif action == "delete":
            (src / "extra.py").unlink()
        elif action == "corrupt":
            engine.index_path.write_text("{", encoding="utf8")
        status = engine.index()
        rows[action] = {"status": status.model_dump(), "metrics": engine.metrics}
    return rows


def measure(scratch, history):
    engines = {"before": baseline(), "after": context_engine.ContextEngine}
    limits = history["search_limits"]
    rows = []
    for task in history["tasks"]:
        for n in range(3):
            order = list(engines) if n % 2 == 0 else list(reversed(engines))
            row = dict(
                query=task["query"], categories=task["categories"], sample=n + 1, order=order
            )
            for key in order:
                row[key] = sample(engines[key], scratch / f"{key}.json", task, limits)
            row["comparable"] = row["before"]["corpus_sha256"] == row["after"][
                "corpus_sha256"
            ] and all(row[k]["identical"] and row[k]["stable"] for k in engines)
            rows.append(row)
    paired = [row for row in rows if row["comparable"]]
    summary = {}
    for key in engines:
        summary[key] = {
            f"median_{phase}_ms": median(r[key][phase]["wall_ms"] for r in paired)
            if paired
            else None
            for phase in ("cold", "warm", "unchanged")
        }
        summary[key]["median_index_bytes"] = (
            median(r[key]["index_bytes"] for r in paired) if paired else None
        )
        summary[key]["max_cold_ms_all"] = max(r[key]["cold"]["wall_ms"] for r in rows)
    previous = max(history["tasks"][0]["cold_search"]["samples_ms"])
    return {
        "history": str(HISTORY.relative_to(ROOT).as_posix()),
        "historical_cold_ms": previous,
        "historical_corpus": history["corpus"],
        "historical_duration_reached": any(
            v["max_cold_ms_all"] >= previous for v in summary.values()
        ),
        "matched_pairs": len(paired),
        "summary": summary,
        "samples": rows,
        "search_limits": limits,
        "retrieval": {
            k: retrieval(cls, scratch / f"{k}.json", limits) for k, cls in engines.items()
        },
        "incremental": incremental(scratch / "fixture"),
    }


def main():
    if REPORTS.resolve() != REPORTS or HISTORY.resolve() != HISTORY:
        raise ValueError("Linked report paths are unsupported")
    REPORTS.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="context-scratch-", dir=REPORTS) as scratch:
        report = measure(Path(scratch), json.loads(HISTORY.read_bytes()))
    report.update(
        measured_at_utc=datetime.now(UTC).isoformat(),
        invocation=".venv/Scripts/python.exe -B tools/p2a_context_bench.py",
        environment=dict(
            os=platform.platform(), python=platform.python_version(), pydantic=pydantic.__version__
        ),
        baseline_wheel_sha256=WHEEL_SHA,
        measured_source_sha256=hashlib.sha256(
            Path(context_engine.__file__).read_bytes()
        ).hexdigest(),
        model_calls=0,
        method=[
            "Three historical tasks, three cold/warm pairs per engine per task. Fresh engine each call.",
            "Cold clears only the disposable index. Wall and CPU include construction, exclude imports and output serialization.",
            "Only paired samples with identical source hashes and stable cold/warm results enter medians. Maxima include every run.",
            "Only after has phase diagnostics enabled. Hash includes source SHA and term IDs. Other overhead includes excerpt assembly.",
            "Six additional curated queries use a path suffix target within the first five category-filtered results.",
        ],
        limitations=[
            "Current checkout may differ from the historical corpus. The historical report has no phase breakdown.",
            "Serial in one process. OS caches, host load and antivirus activity were not controlled. No cause inferred for historic stalls.",
            "Synthetic incremental timings do not represent a full checkout. No peak memory or Linux release certification.",
        ],
    )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = REPORTS / f"context-benchmark-{stamp}.json"
    with destination.open("x", encoding="utf8") as stream:
        stream.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(destination.relative_to(ROOT), report["matched_pairs"], report["summary"])


if __name__ == "__main__":
    main()
