"""Recompute k6 verdicts from compressed raw points; never trust a stored PASS."""

import gzip
import hashlib
import json
import math
from array import array
from datetime import datetime
from pathlib import Path

from tools.certify.policy import finite_nonnegative


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def percentile(values, q):
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * q
    low = int(position)
    return values[low] + (values[min(low + 1, len(values) - 1)] - values[low]) * (position - low)


def inspect_workload(raw, summary, phase, seconds, rate, exit_code):
    raw, summary = Path(raw), Path(summary)
    base = {
        "status": "UNVERIFIED",
        "exit_code": exit_code,
        "raw_file": raw.name,
        "summary_file": summary.name,
        "raw_sha256": None,
        "summary_sha256": None,
        "effective_duration_seconds": 0,
    }
    if not raw.is_file() or not summary.is_file():
        return {**base, "missing_evidence": ["raw metrics or summary missing"]}
    base.update(raw_sha256=sha256(raw), summary_sha256=sha256(summary))
    document = json.loads(summary.read_text())
    seconds_measured = document.get("state", {}).get("testRunDurationMs", 0) / 1000
    totals, samples = {}, {}
    latency = {name: array("d") for name in ("cm_read_ms", "cm_write_ms", "cm_login_ms")}
    first, last, points = None, None, 0
    active_metric = "cm_login_ms" if phase.startswith("login") else "cm_business_requests"
    with gzip.open(raw, "rt", encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if row.get("type") != "Point":
                continue
            name, data = row["metric"], row["data"]
            value = data["value"]
            if not finite_nonnegative(value):
                raise ValueError("Invalid metric point")
            points += 1
            totals[name] = totals.get(name, 0) + value
            samples[name] = samples.get(name, 0) + 1
            if name in latency:
                latency[name].append(value)
            if name == active_metric:
                instant = datetime.fromisoformat(data["time"].replace("Z", "+00:00")).timestamp()
                first = instant if first is None else min(first, instant)
                last = instant if last is None else max(last, instant)
    arrival_rate = 20 if phase == "login_burst" else 0.2 if phase == "login_recovery" else rate
    expected = seconds * arrival_rate
    span = last - first if first is not None and last is not None else 0
    duration_ok = (
        finite_nonnegative(seconds_measured)
        and seconds_measured >= seconds
        and span >= seconds - 1 / arrival_rate - 1
    )
    errors = []
    if exit_code != 0:
        errors.append("k6_exit")
    if not duration_ok:
        errors.append("duration")
    if totals.get("iterations", 0) < math.floor(expected * 0.99):
        errors.append("incomplete_arrivals")
    if totals.get("dropped_iterations", 0):
        errors.append("dropped_iterations")
    checks = totals.get("checks", 0) / max(samples.get("checks", 0), 1)
    if checks < (1 if phase.startswith("login") else 0.999):
        errors.append("checks")
    quantiles = {
        name: {
            "count": len(values),
            "p95": percentile(values, 0.95),
            "p99": percentile(values, 0.99),
            "max": max(values) if values else None,
        }
        for name, values in latency.items()
        if values
    }
    if phase.startswith("login"):
        if totals.get("cm_login_success", 0) <= 0 or totals.get("cm_login_unexpected", 0):
            errors.append("login_outcomes")
        limited = totals.get("cm_login_limited", 0)
        if (phase == "login_burst" and limited <= 0) or (phase == "login_recovery" and limited > 0):
            errors.append("login_rate_limit")
        if quantiles.get("cm_login_ms", {}).get("p99", math.inf) >= 5000:
            errors.append("login_latency")
    else:
        if totals.get("cm_business_requests", 0) < expected * 0.99:
            errors.append("business_throughput")
        if totals.get("http_req_failed", 0) / max(samples.get("http_req_failed", 0), 1) >= 0.001:
            errors.append("http_failures")
        for name, budget in (("cm_read_ms", 100), ("cm_write_ms", 200)):
            values = quantiles.get(name, {})
            if values.get("p95", math.inf) >= budget or values.get("p99", math.inf) >= 500:
                errors.append(name + "_latency")
        status_total = totals.get("cm_status", 0)
        if status_total != totals.get("cm_business_requests", 0):
            errors.append("business_status_evidence")
    return {
        **base,
        "status": "FAIL" if errors else "PASS",
        "failures": errors,
        "effective_duration_seconds": seconds_measured if duration_ok else 0,
        "raw_active_span_seconds": span,
        "raw_points": points,
        "iterations": totals.get("iterations", 0),
        "expected_iterations": expected,
        "requests_per_second": totals.get("cm_business_requests", 0) / seconds,
        "arrival_rate_per_second": arrival_rate,
        "checks_rate": checks,
        "raw_counters": {
            k: v for k, v in totals.items() if k.startswith("cm_") and k not in latency
        },
        "latency_ms": quantiles,
    }
