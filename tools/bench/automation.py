"""P1-B topology adapter; all sampling and base gates reuse the accepted collector."""

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.bench.system_admin import SystemRun
from tools.deploy.render import streaming_routes

MODULES = ["users", "rbac", "menus", "configuration", "dictionaries", "audit",
           "tasks", "files", "notify", "ai"]
# Worker plus execution child and Python spawn resource tracker are all included.
# These are declared acceptance budgets, not measured achievements.
WORKER_BUDGETS = {"lite": (250_000_000, 400_000_000), "standard": (450_000_000, 650_000_000)}


class AutomationRun(SystemRun):
    def __init__(self, args):
        super().__init__(args)
        self.workload_path = Path(__file__).with_name("automation-workload.js")

    def write(self, path, content):
        if path.name in {"seed.env", "production.env"}:
            content += f"CM_FILES_ROOT={path.parent}/files\nCM_NOTIFY_EXTERNAL_ENABLED=0\nCM_AI_EXTERNAL_ENABLED=0\n"
        super().write(path, content)

    def start_nginx(self, servers, folder, cert, key, index):
        routes = streaming_routes(json.loads((self.application / "contracts/openapi.json").read_text()))
        for server in servers:
            server["streaming_routes"] = routes if "files" in self.args.modules else {}
        return super().start_nginx(servers, folder, cert, key, index)

    def prepare(self):
        super().prepare()
        self.report["topology"] = self.args.topology
        self.report["paid_provider_calls"] = 0
        if self.args.topology in {"worker_idle", "worker_active"}:
            self.service("worker0", [self.python, "-m", "cmstack_official.tasks.cli", "start",
                                      "--worker-id", "benchmark-worker", "--poll-seconds", "1"],
                         self.directory / "app0/production.env")
        for instance in self.instances:
            credentials = Path(instance["credentials"])
            value = json.loads(credentials.read_text())
            value["topology"] = self.args.topology
            self.write(credentials, json.dumps(value))
        self.inventory()

    def execute(self):
        super().execute()
        self.report["base_budget_verdict"] = {
            "status": self.report["status"],
            "failures": self.report.get("failures", []),
        }
        if self.args.topology in {"worker_idle", "worker_active"}:
            idle, peak = WORKER_BUDGETS[self.args.profile]
            failures = []
            if not self.report["complete_runtime"] or self.report["base_budget_verdict"]["status"] == "UNVERIFIED":
                failures.append("Incomplete topology or duration")
            for name, phase in self.report["phases"].items():
                limit = idle if name.startswith("idle") else peak
                if phase["max_memory_bytes"] > limit:
                    failures.append(name + ": worker topology memory budget")
                if phase["max_swap_bytes"] or phase["oom_kill_delta"]:
                    failures.append(name + ": swap or OOM")
                cpu = (2 if self.args.profile == "lite" else 3) if name.startswith("idle") else 140
                if phase["cpu_percent_one_core"] > cpu:
                    failures.append(name + ": CPU budget")
            if not self.report["k6_exit_codes"] or any(code != 0 for code in self.report["k6_exit_codes"]):
                failures.append("k6 thresholds")
            if self.report.get("kernel_memory_peak", 0) > peak:
                failures.append("kernel lifetime peak: worker topology memory budget")
            status = "FAIL" if failures else "PASS"
            if self.report["base_budget_verdict"]["status"] == "UNVERIFIED":
                status = "UNVERIFIED"
            self.report.update(status=status, failures=failures,
                               idle_limit_bytes=idle, load_limit_bytes=peak,
                               budget_scope="extended worker topology, complete cgroup")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--application", type=Path, required=True)
    parser.add_argument("--profile", choices=["lite", "standard"], required=True)
    parser.add_argument("--topology", choices=["disabled", "enabled", "worker_idle", "worker_active"], required=True)
    parser.add_argument("--level", choices=["l1", "l2"], default="l1")
    parser.add_argument("--base-port", type=int, required=True)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    settings = SimpleNamespace(**vars(args), modules=MODULES[:6] if args.topology == "disabled" else MODULES,
                               run_user="coomeng", apps=1, shared=False, minimum=False,
                               pin_api=True, noisy_neighbor=False,
                               settle=120 if args.level == "l2" else 5,
                               idle=600 if args.level == "l2" else 30,
                               load=1800 if args.level == "l2" else 60)
    run = AutomationRun(settings)
    try:
        if args.preview:
            run.prepare()
            run.report.update(status="PREVIEW_RUNNING", instances=run.instances,
                              stop_command="sudo systemctl stop " + " ".join(run.units + [run.slice]))
        else:
            run.execute()
    except Exception as exc:
        run.report.update(status="ERROR", error=f"{type(exc).__name__}: {exc}")
        run.cleanup()
        raise
    finally:
        if not args.preview:
            run.cleanup()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(run.report, indent=2) + "\n")
    print(json.dumps({"status": run.report["status"], "report": str(args.output)}))
    if run.report["status"] not in {"PASS", "PREVIEW_RUNNING"}:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
