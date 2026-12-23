"""P1-A fixture adapter using the accepted complete-cgroup collector and gates."""

import argparse
import hashlib
import json
import os
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.bench.warehouse import ROOT, WarehouseRun

MODULES = ["users", "rbac", "menus", "configuration", "dictionaries", "audit"]


class SystemRun(WarehouseRun):
    def __init__(self, args):
        super().__init__(args)
        self.workload_path = ROOT / "tools/bench/system-workload.js"

    def write(self, path, content):
        if path.name in {"seed.env", "production.env"}:
            content += "CM_MODULES=" + ",".join(["auth", *self.args.modules]) + "\n"
        super().write(path, content)

    def service(self, suffix, cmd, *args, **kwargs):
        if suffix == "fixture0":
            cmd = [self.python, ROOT / "tools/bench/system_admin.py", "--seed"]
        return super().service(suffix, cmd, *args, **kwargs)

    def verify_runtime(self):
        wheels = [
            *self.application.glob("vendor/*.whl"),
            *self.application.glob("dist/python/*.whl"),
        ]
        site = Path(
            subprocess.check_output(
                [self.python, "-c", 'import sysconfig; print(sysconfig.get_paths()["purelib"])'],
                cwd=self.application,
                text=True,
            ).strip()
        )
        if not site.is_relative_to(self.application / ".venv"):
            raise RuntimeError("Independent virtual environment required")
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as archive:
                for name in archive.namelist():
                    if name.endswith(".py") and ".dist-info/" not in name:
                        if (site / name).read_bytes() != archive.read(name):
                            raise RuntimeError("Installed wheel drift: " + name)
        code = "import importlib.util,json;print(json.dumps({'reference':importlib.util.find_spec('reference') is not None}))"
        if json.loads(
            subprocess.check_output([self.python, "-c", code], cwd=self.application, text=True)
        )["reference"]:
            raise RuntimeError("Reference distribution must not be installed")
        self.report["runtime_provenance"] = {
            "status": "MATCHED_INDEPENDENT_WHEELS",
            "wheels": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in wheels},
            "site_packages": str(site),
            "repository_runtime_required": False,
        }

    def prepare(self):
        super().prepare()
        for instance in self.instances:
            file = Path(instance["credentials"])
            value = json.loads(file.read_text())
            if not self.args.preview:
                value["username"] = "operator"
            value["modules"] = self.args.modules
            self.write(file, json.dumps(value))
        self.report["enabled_modules"] = ["auth", *self.args.modules]

    def execute(self):
        super().execute()
        self.report["fixture"] = {
            "users_per_app": 100,
            "dictionary_entries": 10000 if "dictionaries" in self.args.modules else 0,
            "actor": "non-bootstrap operator with assigned role when RBAC enabled",
            "shared_schema": "all installed migrations retained; enabled-code resource comparison",
        }


def seed():
    import uuid

    from cmstack.auth.models import User
    from cmstack.config import Settings
    from cmstack.database import make_engine, session_factory
    from cmstack.project import assemble_project
    from sqlalchemy import select

    app = assemble_project()
    enabled = set(os.environ["CM_MODULES"].split(","))
    engine = make_engine(Settings.from_env())
    with session_factory(engine)() as db:
        owner = db.scalar(select(User).where(User.username == "owner"))
        operator = User(
            id=str(uuid.uuid4()),
            username="operator",
            password_hash=owner.password_hash,
            role="user" if "rbac" in enabled else "admin",
            disabled=0,
        )
        db.add(operator)
        users = [
            User(
                id=str(uuid.uuid4()),
                username=f"fixture{i}",
                password_hash=owner.password_hash,
                role="user",
                disabled=0,
            )
            for i in range(98)
        ]
        db.add_all(users)
        db.flush()
        if "rbac" in enabled:
            from cmstack_official.rbac.models import Assignment, Grant, Role

            role = Role(id=str(uuid.uuid4()), name="Benchmark operator", enabled=True)
            db.add(role)
            db.flush()
            db.add_all(Grant(role_id=role.id, permission=p) for p in app.state.permissions)
            db.add(Assignment(user_id=operator.id, role_id=role.id))
        if "users" in enabled:
            from cmstack_official.users.models import Profile

            db.add_all(Profile(user_id=u.id, display_name="Fixture") for u in users)
        if "configuration" in enabled:
            from cmstack_official.configuration.models import Setting

            db.add(
                Setting(
                    key="benchmark.count",
                    category="benchmark",
                    kind="integer",
                    sensitive=False,
                    default_value=0,
                    value=None,
                    overridden=False,
                )
            )
        if "dictionaries" in enabled:
            from cmstack_official.dictionaries.models import Category, Entry

            db.add(Category(code="benchmark", label="Benchmark", enabled=True))
            db.flush()
            db.execute(
                Entry.__table__.insert(),
                [
                    {
                        "id": str(uuid.uuid4()),
                        "category": "benchmark",
                        "value": f"entry{i}",
                        "label": "Fixture",
                        "order": i,
                        "enabled": True,
                    }
                    for i in range(10000)
                ],
            )
        db.commit()
    engine.dispose()


def main():
    if "--seed" in sys.argv:
        seed()
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("--application", type=Path, required=True)
    parser.add_argument("--profile", choices=["lite", "standard"], required=True)
    parser.add_argument("--modules", default="all")
    parser.add_argument("--level", choices=["l1", "l2"], default="l1")
    parser.add_argument("--base-port", type=int, required=True)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.modules = MODULES if args.modules == "all" else list(filter(None, args.modules.split(",")))
    if set(args.modules) - set(MODULES):
        parser.error("Unknown module")
    for offset in [0, 100, 200]:
        with socket.socket() as probe:
            # A completed run may leave TCP TIME_WAIT, but no listening service.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", args.base_port + offset))
    settings = SimpleNamespace(
        **vars(args),
        run_user="coomeng",
        apps=1,
        shared=False,
        minimum=False,
        pin_api=True,
        noisy_neighbor=False,
        settle=120 if args.level == "l2" else 5,
        idle=600 if args.level == "l2" else 30,
        load=1800 if args.level == "l2" else 60,
    )
    run = SystemRun(settings)
    try:
        if args.preview:
            run.prepare()
            run.report.update(
                status="PREVIEW_RUNNING",
                instances=run.instances,
                stop_command="sudo systemctl stop " + " ".join(run.units + [run.slice]),
            )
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
