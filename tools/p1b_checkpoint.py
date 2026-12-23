"""Record a resumable, explicitly incomplete P1-B delivery from local evidence."""

import hashlib
import json
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/p1b"


def counts(name):
    path = REPORT / name
    if not path.exists():
        return {"status": "UNVERIFIED", "evidence": name}
    suites = ET.parse(path).getroot().iter("testsuite")
    result = dict.fromkeys(("tests", "failures", "errors", "skipped"), 0)
    for suite in suites:
        for key in result:
            result[key] += int(suite.get(key, 0))
    result["status"] = (
        "FAIL" if result["failures"] or result["errors"]
        else "UNVERIFIED" if result["skipped"] or not result["tests"] else "PASS"
    )
    result["evidence"] = name
    return result


def main():
    output = ROOT / "dist/p1b"
    application = ROOT / "examples/automation-studio/dist/application.tar.gz"
    shutil.copyfile(application, output / "automation-studio-0.1.0.tar.gz")
    paths = [*sorted(output.glob("*.whl")), output / "automation-studio-0.1.0.tar.gz",
             output / "cmstack-p1b-source.tar.gz"]
    artifacts = []
    for path in paths:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        artifacts.append({"path": path.relative_to(ROOT).as_posix(),
                          "bytes": path.stat().st_size, "sha256": digest})
    (REPORT / "delivery-artifacts.json").write_text(json.dumps(artifacts, indent=2) + "\n")
    browser = json.loads((REPORT / "browser-current.json").read_text(encoding="utf-8"))
    stats = browser["stats"]
    install = json.loads((REPORT / "independent-install-final.json").read_text())
    manifest = json.loads((ROOT / "examples/automation-studio/dist/runtime-manifest.json").read_text())
    verdict = {
        "task_id": "CMSTACK-CORE-P1-B-OFFICIAL-AUTOMATION-AND-AI-MODULES",
        "FINAL_VERDICT": "UNVERIFIED",
        "complete": False,
        "reason": "Authorized Ubuntu disconnected; final Linux functional, L1/L2 and live deployment checks pending",
        "core": "0.2.2", "modules": "0.1.0",
        "local_core": counts("core-final.xml"),
        "local_p1a_regression": counts("p1a-regression.xml"),
        "local_p1b": counts("local-dual-final.xml"),
        "browser": {"status": "PASS" if stats["expected"] > 0 and not any(
            stats[key] for key in ("unexpected", "flaky", "skipped")) else "FAIL",
            "stats": stats, "evidence": "browser-current.json", "platform": "Windows HTTP"},
        "independent_cli": install,
        "frontend_gzip_bytes": manifest["frontend_gzip_bytes"],
        "final_linux_functional": "UNVERIFIED",
        "final_linux_l1": "UNVERIFIED",
        "targeted_linux_l2": "UNVERIFIED",
        "linux_live_url": None,
        "linux_host": "coomeng@192.168.1.30",
        "linux_l3": "HISTORICAL_STATUS_PRESERVED_NOT_RERUN",
        "paid_provider_calls": 0,
        "artifacts": "delivery-artifacts.json",
        "pending": ["Upload and verify current source and wheel hashes on Ubuntu",
                    "Run full Linux SQLite/PostgreSQL suite including SIGKILL and symlink tests",
                    "Repeat all eight L1 topologies with final wheels and unchanged workload",
                    "Run targeted Lite/Standard L2 worker-active regressions",
                    "Export full-cgroup raw evidence and resource increments",
                    "Inventory final Linux runtime dependencies and license texts",
                    "Verify Ubuntu Lite/Standard browser flows and live access URLs"],
    }
    (REPORT / "FINAL_VERDICT.json").write_text(json.dumps(verdict, indent=2) + "\n")
    print(json.dumps({"verdict": verdict["FINAL_VERDICT"], "artifacts": len(artifacts)}))


if __name__ == "__main__":
    main()
