"""Final matrix verdict, recomputed from each run's original evidence."""

import argparse
import json
from pathlib import Path

from tools.certify.hardware import comparison_environment
from tools.certify.policy import aggregate, matrix
from tools.certify.summarize import summarize


def validate_output(paths, output):
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("Report output exists; use a new file to preserve earlier evidence")
    for base in paths:
        for folder in Path(base).iterdir():
            if (folder / "client-evidence.json").is_file() and output.is_relative_to(
                folder.resolve()
            ):
                raise ValueError(
                    "Report output must be outside an original run's evidence directory"
                )


def report(paths):
    runs = []
    for base in paths:
        for folder in sorted(Path(base).iterdir()):
            if not (folder / "client-evidence.json").is_file():
                continue
            client = json.loads((folder / "client-evidence.json").read_text())
            if client.get("smoke"):
                continue
            try:
                # Reassessment belongs to the aggregate report. Keep the original
                # run receipt intact even when newer rules change its verdict.
                run = summarize(folder, write_result=False)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                run = {
                    "spec": client["spec"],
                    "iteration": client["iteration"],
                    "status": "UNVERIFIED",
                    "error_type": type(exc).__name__,
                }
            run["evidence_directory"] = str(folder.resolve())
            runs.append(run)
    rows = []
    for suite in ("main", "minimum-lite", "minimum-standard"):
        for spec in matrix(suite):
            records = [r for r in runs if r["spec"] == spec]
            status = aggregate(records)
            if {r["iteration"] for r in records} != set(range(1, 6)):
                status = "UNVERIFIED" if status == "PASS" else status
            manifests = {r.get("bundle_manifest_sha256") for r in records}
            if status == "PASS" and (None in manifests or len(manifests) != 1):
                status = "UNVERIFIED"
            comparable = [comparison_environment(r.get("environment", {})) for r in records]
            environments = {json.dumps(value, sort_keys=True) for value in comparable}
            if status == "PASS" and (None in comparable or len(environments) != 1):
                status = "UNVERIFIED"
            rows.append({"suite": suite, "spec": spec, "status": status, "runs": records})
    status = aggregate(rows, expected=14)
    if status == "PASS" and len({r.get("bundle_manifest_sha256") for r in runs}) != 1:
        status = "UNVERIFIED"
    variants = {r.get("environment", {}).get("runtime_variant") for r in runs}
    if status == "PASS" and (None in variants or len(variants) != 1):
        status = "UNVERIFIED"
    main_hardware = {
        json.dumps(
            {key: r.get("environment", {}).get(key) for key in ("cpu_count", "hardware")},
            sort_keys=True,
        )
        for r in runs
        if not r["spec"].get("minimum")
    }
    if status == "PASS" and len(main_hardware) != 1:
        status = "UNVERIFIED"
    return {
        "FINAL_VERDICT": "CERTIFIED" if status == "PASS" else "LINUX_GATES_" + status,
        "status": status,
        "topologies": rows,
        "optimization": "No change claimed without matched before/after Linux evidence",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    validate_output(args.evidence, args.output)
    result = report(args.evidence)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2))
    print(result["FINAL_VERDICT"])
    raise SystemExit(0 if result["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
