"""Inventory workload adapter. Reuses the existing Run/cgroup collector and gates."""

import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import zipfile
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
harness = import_module("tools.bench.linux")
Run, command, fetch = harness.Run, harness.command, harness.fetch

ROOT = harness.ROOT


class WarehouseRun(Run):
    def __init__(self, args, iteration=1):
        super().__init__(args, iteration)
        self.application = args.application.resolve()
        self.python = self.application / ".venv/bin/python"
        self.workload_path = ROOT / "tools/bench/inventory-workload.js"

    def service(self, *args, **kwargs):
        original = harness.ROOT
        try:
            harness.ROOT = self.application
            return super().service(*args, **kwargs)
        finally:
            harness.ROOT = original

    def verify_runtime(self):
        wheels = [
            *self.application.glob("vendor/cmstack-*.whl"),
            *self.application.glob("dist/python/*.whl"),
        ]
        if len(wheels) != 2:
            raise RuntimeError("Framework and application wheel required")
        installed = subprocess.check_output(
            [
                self.python,
                "-c",
                "import cmstack, app, json; print(json.dumps({'cmstack':cmstack.__file__, 'app':app.__file__}))",
            ],
            cwd=self.application,
            text=True,
        )
        roots = {name: Path(path).parent for name, path in json.loads(installed).items()}
        if any(not path.is_relative_to(self.application / ".venv") for path in roots.values()):
            raise RuntimeError("Application imports depend on an external checkout")
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as archive:
                for name in archive.namelist():
                    package, _, relative = name.partition("/")
                    if package in roots and name.endswith(".py"):
                        if (roots[package] / relative).read_bytes() != archive.read(name):
                            raise RuntimeError("Installed code differs from wheel: " + name)
        self.report["runtime_provenance"] = {
            "status": "MATCHED_INDEPENDENT_WHEELS",
            "wheels": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in wheels},
            "import_roots": {k: str(v) for k, v in roots.items()},
            "repository_runtime_required": False,
        }

    def prepare(self):
        self.verify_runtime()
        self.start_slice()
        cert, key = self.directory / "cert.pem", self.directory / "key.pem"
        command(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "14",
                "-subj",
                "/CN=cmstack-local",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:192.168.1.30",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for path in [cert, key]:
            os.chown(path, self.identity.pw_uid, self.identity.pw_gid)
            path.chmod(0o600)
        folder = self.directory / "app0"
        self.mkdir(folder)
        port = self.args.base_port
        if self.args.profile == "standard":
            from psycopg import sql

            db, db_port = self.database(0)
            password = secrets.token_urlsafe(24)
            db.execute(
                sql.SQL("CREATE ROLE warehouse LOGIN PASSWORD {}").format(sql.Literal(password))
            )
            db.execute("CREATE DATABASE warehouse OWNER warehouse")
            db.execute("REVOKE CONNECT, TEMP ON DATABASE warehouse FROM PUBLIC")
            db.execute("GRANT CONNECT ON DATABASE warehouse TO warehouse")
            db.close()
            url = f"postgresql+psycopg://warehouse:{password}@127.0.0.1:{db_port}/warehouse"
        else:
            url = f"sqlite:///{folder}/app.db"
        host = "192.168.1.30" if self.args.preview else "127.0.0.1"
        origin = f"https://{host}:{port + 200}"
        password = secrets.token_urlsafe(24)
        common = (
            f"CM_DATABASE_URL={url}\nCM_ORIGIN={origin}\nCM_APP_ID=warehouse_{self.args.profile}\n"
            f"CM_SQLITE_JOURNAL=WAL\nCM_POOL_SIZE={4 if self.args.profile == 'standard' else 2}\n"
        )
        seed, production = folder / "seed.env", folder / "production.env"
        self.write(seed, common + "CM_ENV=development\nCM_ACCOUNT_PASSWORD=" + password + "\n")
        self.write(production, common + "CM_ENV=production\n")
        self.service("migrate0", [self.python, "-m", "cmstack.cli", "migrate"], seed, True)
        self.service(
            "account0",
            [self.python, "-m", "cmstack.cli", "account", "--username", "owner", "--role", "admin"],
            seed,
            True,
        )
        self.service(
            "fixture0", [self.python, ROOT / "tools/bench/warehouse.py", "--seed"], seed, True
        )
        credentials = folder / "credentials.json"
        self.write(credentials, json.dumps({"username": "owner", "password": password}))
        api = self.service(
            "api0",
            [self.python, "-m", "cmstack.cli", "serve", "--port", str(port), "--no-access-log"],
            production,
            limit_nofile=4096,
        )
        self.start_nginx(
            [
                {
                    "listen": f"{host}:{port + 200}",
                    "host": host,
                    "api_port": port,
                    "root": self.application / "web/dist",
                }
            ],
            folder,
            cert,
            key,
            0,
        )
        self.instances = [
            {
                "url": origin,
                "credentials": str(credentials),
                "api_unit": api,
                "app_id": f"warehouse_{self.args.profile}",
            }
        ]
        for _ in range(100):
            try:
                with fetch(origin + "/health/ready") as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Warehouse readiness failed")
        self.inventory()
        self.report["migration"] = "PASS"
        self.report["fixture"] = {
            "users_per_app": 100,
            "items_per_app": 10000,
            "description_bytes": 0,
        }

    def execute(self):
        super().execute()
        self.report["fixture"] = {
            "users_per_app": 100,
            "items_per_app": 10000,
            "description_bytes": 0,
        }
        self.report["schema_sha256"] = hashlib.sha256(
            (self.application / "contracts/openapi.json").read_bytes()
        ).hexdigest()


def seed():
    import uuid

    from app.modules.inventory.models import StockItem
    from cmstack.auth.models import User
    from cmstack.config import Settings
    from cmstack.database import make_engine, session_factory

    engine = make_engine(Settings.from_env())
    with session_factory(engine)() as db:
        from sqlalchemy import select

        owner = db.scalar(select(User).where(User.username == "owner"))
        users = [
            {
                "id": str(uuid.uuid4()),
                "username": f"fixture{i}",
                "password_hash": owner.password_hash,
                "role": "user",
            }
            for i in range(99)
        ]
        db.execute(User.__table__.insert(), users)
        owners = [owner.id, *[row["id"] for row in users]]
        db.execute(
            StockItem.__table__.insert(),
            [
                {
                    "id": str(uuid.uuid4()),
                    "owner_id": owners[i // 100],
                    "sku": f"SEED-{i}",
                    "name": "Fixture stock",
                    "quantity": i,
                    "version": 1,
                    "created_at": int(time.time()),
                    "updated_at": int(time.time()),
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
    parser.add_argument("--base-port", type=int, required=True)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    for offset in [0, 100, 200]:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", args.base_port + offset))
    settings = SimpleNamespace(
        **vars(args),
        level="l1",
        run_user="coomeng",
        apps=1,
        shared=False,
        minimum=False,
        pin_api=True,
        noisy_neighbor=False,
        settle=5,
        idle=30,
        load=60,
    )
    run = WarehouseRun(settings)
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
