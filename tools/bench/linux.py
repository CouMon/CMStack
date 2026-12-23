"""Linux release harness: dedicated complete application cgroup, production TLS, real databases.
Run as root via sudo on a disposable benchmark host, with --run-user set to a non-root user.
Does not install packages or edit existing services; creates/removes only uniquely named transient units.
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from tools.bench.metrics import aggregate_status, phase_summary, snapshot, verdict
from tools.deploy.render import nginx_config

ROOT = Path(__file__).resolve().parents[2]


def command(args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def fetch(url, data=None, headers=None, method=None):
    request = urllib.request.Request(
        url,
        data=json.dumps(data).encode() if data is not None else None,
        headers=headers or {},
        method=method,
    )
    # Only locally generated benchmark certificates use this context.
    return urllib.request.urlopen(request, context=ssl._create_unverified_context(), timeout=10)


def redact_k6_summary(summary):
    """Keep workload metrics without persisting setup cookies or CSRF tokens."""
    return {key: value for key, value in summary.items() if key != "setup_data"}


def postgres_bindir(pg_config):
    pg_config = Path(pg_config).resolve()
    reported_text = subprocess.check_output([str(pg_config), "--bindir"], text=True).strip()
    return postgres_path(pg_config, reported_text, ("initdb", "postgres"))


def postgres_libdir(pg_config):
    pg_config = Path(pg_config).resolve()
    reported_text = subprocess.check_output([str(pg_config), "--libdir"], text=True).strip()
    return postgres_path(pg_config, reported_text, ("libpq.so.5",))


def postgres_path(pg_config, reported_text, required_files):
    reported = Path(reported_text)
    if all((reported / name).is_file() for name in required_files):
        return reported
    # Relocatable benchmark sysroots may report their original absolute package
    # path. Resolve that path beneath the selected pg_config without touching
    # the host PostgreSQL tree.
    posix_reported = PurePosixPath(reported_text)
    relative_parts = (
        posix_reported.parts[1:] if posix_reported.is_absolute() else posix_reported.parts
    )
    for parent in [pg_config.parent, *pg_config.parents]:
        candidate = parent.joinpath(*relative_parts)
        if all((candidate / name).is_file() for name in required_files):
            return candidate
    label = "bindir" if "initdb" in required_files else "libdir"
    raise RuntimeError(f"PostgreSQL {label} is unavailable: {reported_text}")


class Run:
    def __init__(self, args, iteration):
        import pwd

        self.args = args
        self.identity = pwd.getpwnam(args.run_user)
        if self.identity.pw_uid == 0:
            raise ValueError("Database/API run user must not be root")
        self.name = "cmstack-bench-" + uuid.uuid4().hex[:10]
        self.slice = self.name + ".slice"
        self.unitfile = Path("/run/systemd/system") / self.slice
        self.directory = ROOT / ".local" / "bench" / self.name
        self.directory.mkdir(parents=True, mode=0o700)
        os.chown(self.directory, self.identity.pw_uid, self.identity.pw_gid)
        self.units = []
        self.instances = []
        self.iteration = iteration
        self.report = {
            "status": "UNVERIFIED",
            "benchmark_level": args.level.upper(),
            "profile": args.profile,
            "apps": args.apps,
            "shared": args.shared,
            "minimum_resource_envelope": args.minimum,
            "iteration": iteration,
            "complete_runtime": False,
            "phases": {},
        }
        self.cg = None

    def write(self, path, content):
        path.write_text(content, encoding="utf-8")
        path.chmod(0o600)
        os.chown(path, self.identity.pw_uid, self.identity.pw_gid)

    def mkdir(self, path):
        path.mkdir(parents=True)
        os.chown(path, self.identity.pw_uid, self.identity.pw_gid)
        path.chmod(0o700)

    def service(self, suffix, argv, envfile=None, wait=False, limit_nofile=None):
        unit = self.name + "-" + suffix
        args = [
            "systemd-run",
            "--quiet",
            "--collect",
            "--unit",
            unit,
            "--slice",
            self.slice,
            "--property",
            f"User={self.args.run_user}",
            "--property",
            f"Group={self.identity.pw_gid}",
            "--property",
            f"WorkingDirectory={ROOT}",
            "--property",
            "UMask=0077",
            "--property",
            "NoNewPrivileges=yes",
            "--property",
            "KillSignal=SIGINT",
            "--property",
            "TimeoutStopSec=30",
        ]
        if envfile:
            args += ["--property", f"EnvironmentFile={envfile}"]
        if limit_nofile is not None:
            args += ["--property", f"LimitNOFILE={limit_nofile}"]
        if suffix.startswith("api") and getattr(self.args, "pin_api", False):
            index = int(suffix.removeprefix("api"))
            cpus = sorted(os.sched_getaffinity(0))
            cpu = cpus[index % len(cpus)]
            args += ["--property", f"CPUAffinity={cpu}"]
            self.report.setdefault("api_cpu_affinity", {})[suffix] = cpu
        for key, value in getattr(self, "service_environment", {}).items():
            args += ["--setenv", f"{key}={value}"]
        args += ["--wait", "--pipe"] if wait else ["--service-type=exec"]
        command([*args, "--", *argv], stdout=subprocess.DEVNULL if wait else None)
        if not wait:
            self.units.append(unit)
        return unit

    def start_slice(self):
        memory = (
            (1_000_000_000 if self.args.profile == "lite" else 2_000_000_000)
            if self.args.minimum
            else 2_000_000_000 * self.args.apps
        )
        cpus = 1 if self.args.minimum else 2 * self.args.apps
        self.write(
            self.unitfile,
            f"[Unit]\nDescription=Temporary CMStack benchmark\n[Slice]\nMemoryAccounting=yes\nCPUAccounting=yes\nMemoryMax={memory}\nMemorySwapMax=0\nCPUQuota={cpus * 100}%\n",
        )
        # systemd reads this file as root; benchmark user cannot change runtime unit definitions.
        os.chown(self.unitfile, 0, 0)
        command(["systemctl", "daemon-reload"])
        command(["systemctl", "start", self.slice])
        relative = subprocess.check_output(
            ["systemctl", "show", self.slice, "-p", "ControlGroup", "--value"], text=True
        ).strip()
        self.cg = Path("/sys/fs/cgroup") / relative.lstrip("/")
        self.report["cgroup"] = str(self.cg)
        self.report["resource_envelope"] = {"cpu_cores": cpus, "memory_bytes": memory}
        self.report["host"] = {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "meminfo": Path("/proc/meminfo").read_text(),
            "cpu_model": next(
                (
                    line.split(":", 1)[1].strip()
                    for line in Path("/proc/cpuinfo").read_text().splitlines()
                    if line.startswith("model name")
                ),
                "unknown",
            ),
        }
        self.report["minimum_vm_hardware"] = "NOT_CERTIFIED_BY_CGROUP_LIMITS"

    def database(self, index):
        import secrets

        pg = self.directory / f"pg-{index}"
        self.mkdir(pg)
        password = secrets.token_urlsafe(24)
        passwordfile = pg / "password"
        self.write(passwordfile, password)
        bindir = postgres_bindir(shutil.which("pg_config") or "pg_config")
        libdir = postgres_libdir(shutil.which("pg_config") or "pg_config")
        self.service_environment = {
            **getattr(self, "service_environment", {}),
            "LD_LIBRARY_PATH": str(libdir),
        }
        self.service(
            f"initdb{index}",
            [
                bindir / "initdb",
                "-D",
                pg / "data",
                "-U",
                "cmstack_admin",
                "--encoding=UTF8",
                "--locale=C",
                "--auth=scram-sha-256",
                f"--pwfile={passwordfile}",
            ],
            wait=True,
        )
        passwordfile.unlink()
        port = self.args.base_port + 100 + index
        unit = self.service(
            f"pg{index}",
            [
                bindir / "postgres",
                "-D",
                pg / "data",
                "-h",
                "127.0.0.1",
                "-p",
                str(port),
                "-k",
                str(pg),
                "-c",
                "shared_buffers=32MB",
                "-c",
                "work_mem=2MB",
                "-c",
                "max_connections=20",
                "-c",
                "maintenance_work_mem=32MB",
                "-c",
                "autovacuum_work_mem=16MB",
                "-c",
                "fsync=on",
                "-c",
                "synchronous_commit=on",
                "-c",
                "full_page_writes=on",
            ],
        )
        import psycopg

        connection = None
        for _ in range(100):
            try:
                connection = psycopg.connect(
                    host="127.0.0.1",
                    port=port,
                    dbname="postgres",
                    user="cmstack_admin",
                    password=password,
                    autocommit=True,
                )
                break
            except psycopg.OperationalError:
                time.sleep(0.2)
        if connection is None:
            raise RuntimeError("PostgreSQL startup timeout")
        for setting in ("fsync", "synchronous_commit", "full_page_writes"):
            if connection.execute("SHOW " + setting).fetchone()[0] != "on":
                raise RuntimeError("Durability settings were changed")
        self.report.setdefault("postgres", []).append(
            {"unit": unit, "port": port, "version": connection.info.server_version}
        )
        return connection, port

    def prepare(self):
        import secrets

        self.verify_runtime()
        self.start_slice()
        cert = self.directory / "cert.pem"
        key = self.directory / "key.pem"
        command(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "2",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for f in (cert, key):
            os.chown(f, self.identity.pw_uid, self.identity.pw_gid)
            f.chmod(0o600)
        shared_database = (
            self.database(0) if self.args.profile == "standard" and self.args.shared else None
        )
        servers = []
        for i in range(self.args.apps):
            folder = self.directory / f"app{i}"
            self.mkdir(folder)
            api_port = self.args.base_port + i
            web_port = self.args.base_port + 200 + i
            origin = f"https://127.0.0.1:{web_port}"
            app_id = f"bench{i}"
            if self.args.profile == "standard":
                from psycopg import sql

                db, port = shared_database or self.database(i)
                role = f"app{i}"
                dbname = f"app{i}"
                db_password = secrets.token_urlsafe(24)
                db.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(db_password)
                    )
                )
                db.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(dbname), sql.Identifier(role)
                    )
                )
                db.execute(
                    sql.SQL("REVOKE CONNECT, TEMP ON DATABASE {} FROM PUBLIC").format(
                        sql.Identifier(dbname)
                    )
                )
                db.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(dbname), sql.Identifier(role)
                    )
                )
                db_url = f"postgresql+psycopg://{role}:{db_password}@127.0.0.1:{port}/{dbname}"
                if not shared_database:
                    db.close()
            else:
                db_url = f"sqlite:///{folder}/app.db"
            common = f"CM_DATABASE_URL={db_url}\nCM_ORIGIN={origin}\nCM_APP_ID={app_id}\nCM_SQLITE_JOURNAL=WAL\nCM_POOL_SIZE={4 if self.args.profile == 'standard' else 2}\n"
            seed_env = folder / "seed.env"
            prod_env = folder / "production.env"
            self.write(seed_env, common + "CM_ENV=development\n")
            self.write(prod_env, common + "CM_ENV=production\n")
            self.service(
                f"migrate{i}", [sys.executable, "-m", "cmstack.cli", "migrate"], seed_env, True
            )
            credentials = folder / "credentials.json"
            self.service(
                f"seed{i}",
                [
                    sys.executable,
                    "-m",
                    "cmstack.cli",
                    "seed",
                    "--benchmark",
                    "--credentials",
                    str(credentials),
                ],
                seed_env,
                True,
            )
            api_unit = self.service(
                f"api{i}",
                [
                    sys.executable,
                    "-m",
                    "cmstack.cli",
                    "serve",
                    "--port",
                    str(api_port),
                    "--static",
                    str(ROOT / "apps/reference/web/dist"),
                    "--no-access-log",
                ],
                prod_env,
                limit_nofile=4096,
            )
            server = {
                "listen": f"127.0.0.1:{web_port}",
                "host": "localhost",
                "api_port": api_port,
                "root": ROOT / "apps/reference/web/dist",
            }
            servers.append(server)
            self.instances.append(
                {
                    "url": origin,
                    "credentials": str(credentials),
                    "api_unit": api_unit,
                    "app_id": app_id,
                }
            )
            if not self.args.shared:
                self.start_nginx([server], folder, cert, key, i)
        if shared_database:
            shared_database[0].close()
        if self.args.shared:
            self.start_nginx(servers, self.directory, cert, key, 0)
        for app in self.instances:
            for _ in range(100):
                try:
                    with fetch(app["url"] + "/health/ready") as response:
                        if response.status == 200:
                            break
                except (OSError, urllib.error.URLError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("API/Nginx readiness failed")
        self.inventory()
        self.smoke_and_isolation()
        self.report["migration"] = "PASS"

    def verify_runtime(self):
        """Bind measured imports to this package, not a previously installed candidate."""
        import importlib.util

        wheels = sorted((ROOT / "dist/python").glob("*.whl"))
        if len(wheels) != 2:
            raise RuntimeError("Two packaged application wheels required for runtime provenance")
        checked = {}
        for wheel in wheels:
            with zipfile.ZipFile(wheel) as archive:
                for name in archive.namelist():
                    parts = PurePosixPath(name).parts
                    if parts[0] not in {"cmstack", "reference"} or not name.endswith(".py"):
                        continue
                    spec = importlib.util.find_spec(parts[0])
                    actual = Path(spec.origin).parent.joinpath(*parts[1:])
                    if actual.read_bytes() != archive.read(name):
                        raise RuntimeError("Installed runtime differs from packaged wheel: " + name)
            checked[wheel.name] = hashlib.sha256(wheel.read_bytes()).hexdigest()
        sources = (
            "tools/bench/linux.py",
            "tools/bench/metrics.py",
            "tools/bench/workload.js",
            "tools/deploy/render.py",
            "requirements-lite.lock",
            "requirements-standard.lock",
            "uv.lock",
            "pnpm-lock.yaml",
        )
        self.report["runtime_provenance"] = {
            "status": "MATCHED_PACKAGED_WHEELS",
            "wheels": checked,
            "sources": {
                name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sources
            },
        }

    def start_nginx(self, servers, folder, cert, key, index):
        for path in (
            folder / "body",
            folder / "fastcgi",
            folder / "proxy",
            folder / "scgi",
            folder / "uwsgi",
        ):
            self.mkdir(path)
        config = folder / "nginx.conf"
        self.write(config, nginx_config(servers, folder, cert, key))
        self.service(
            f"nginx{index}",
            [shutil.which("nginx"), "-c", str(config), "-g", "daemon off;"],
            limit_nofile=8192,
        )

    def inventory(self):
        records = []
        for unit in self.units:
            values = subprocess.check_output(
                [
                    "systemctl",
                    "show",
                    unit,
                    "-p",
                    "MainPID",
                    "-p",
                    "ControlGroup",
                    "-p",
                    "ActiveState",
                ],
                text=True,
            )
            fields = dict(line.split("=", 1) for line in values.splitlines() if "=" in line)
            pid = int(fields["MainPID"])
            if fields["ActiveState"] != "active" or pid <= 0:
                raise RuntimeError("A required process is not active: " + unit)
            group = Path("/sys/fs/cgroup") / fields["ControlGroup"].lstrip("/")
            if not group.is_relative_to(self.cg):
                raise RuntimeError("A required service escaped complete-runtime accounting")
            records.append({"unit": unit, "pid": pid, "cgroup": str(group)})
        self.report["services"] = records
        self.report["complete_runtime"] = True

    def smoke_and_isolation(self):
        sessions = []
        for app in self.instances:
            try:
                fetch(app["url"] + "/api/v1/items?limit=1")
            except urllib.error.HTTPError as exc:
                if exc.code != 401:
                    raise
            else:
                raise RuntimeError("Unauthenticated API request was accepted")
            credential = json.loads(Path(app["credentials"]).read_text())
            headers = {"Origin": app["url"], "Content-Type": "application/json"}
            with fetch(
                app["url"] + "/api/v1/auth/login",
                {"username": credential["username"], "password": credential["password"]},
                headers,
            ) as response:
                token = response.headers.get("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
                payload = json.load(response)
            headers["Cookie"] = f"__Host-cmstack_{app['app_id']}={token}"
            headers["X-CSRF-Token"] = payload["csrf_token"]
            self.expect_status(
                app["url"] + "/api/v1/items",
                403,
                {key: value for key, value in headers.items() if key != "X-CSRF-Token"},
                {"title": "csrf rejection", "description": "security check"},
                "POST",
            )
            self.expect_status(
                app["url"] + "/api/v1/items",
                403,
                {**headers, "Origin": "https://evil.invalid"},
                {"title": "origin rejection", "description": "security check"},
                "POST",
            )
            with fetch(app["url"] + "/", headers=headers) as response:
                if b'id="app"' not in response.read():
                    raise RuntimeError("Static frontend missing")
            for asset in (ROOT / "apps/reference/web/dist/assets").iterdir():
                if asset.is_file():
                    with fetch(app["url"] + "/assets/" + asset.name) as response:
                        response.read()
            with fetch(
                app["url"] + "/api/v1/items",
                {"title": "warmup", "description": "x" * 1024},
                headers,
            ) as response:
                item = json.load(response)
            path = app["url"] + "/api/v1/items/" + item["id"]
            with fetch(path, headers=headers) as response:
                if json.load(response)["title"] != "warmup":
                    raise RuntimeError("CRUD read mismatch")
            with fetch(
                path,
                {
                    "title": "warmup changed",
                    "description": "x" * 1024,
                    "status": "done",
                    "version": item["version"],
                },
                headers,
                "PATCH",
            ) as response:
                changed = json.load(response)
            with fetch(
                path + "?version=" + str(changed["version"]), headers=headers, method="DELETE"
            ) as response:
                if response.status != 204:
                    raise RuntimeError("CRUD delete failed")
            with fetch(
                app["url"] + "/api/v1/items",
                {"title": "restart persistence", "description": "durable"},
                headers,
            ) as response:
                persistent_item = json.load(response)
            sessions.append((app, token, headers, persistent_item["id"]))
        for a, token, _, _ in sessions:
            for b, _, _, _ in sessions:
                if a is b:
                    continue
                try:
                    fetch(
                        b["url"] + "/api/v1/auth/session",
                        headers={"Cookie": f"__Host-cmstack_{b['app_id']}={token}"},
                    )
                except urllib.error.HTTPError as exc:
                    if exc.code != 401:
                        raise
                else:
                    raise RuntimeError("Cross-application session accepted")
        for app, token, headers, item_id in sessions:
            with fetch(app["url"] + "/api/v1/auth/logout", {}, headers):
                pass
            old_session = {"Cookie": f"__Host-cmstack_{app['app_id']}={token}"}
            self.expect_status(app["url"] + "/api/v1/auth/session", 401, old_session)
            subprocess.run(["systemctl", "restart", app["api_unit"]], check=True)
            self.wait_ready(app)
            self.expect_status(app["url"] + "/api/v1/auth/session", 401, old_session)
            _, fresh_headers = self.login(app)
            with fetch(app["url"] + "/api/v1/items/" + item_id, headers=fresh_headers) as response:
                persisted = json.load(response)
            if persisted["title"] != "restart persistence":
                raise RuntimeError("Database data did not persist across API restart")
            with fetch(
                app["url"] + "/api/v1/items/" + item_id + "?version=" + str(persisted["version"]),
                headers=fresh_headers,
                method="DELETE",
            ) as response:
                if response.status != 204:
                    raise RuntimeError("Persistence fixture cleanup failed")
            fresh_token = fresh_headers["Cookie"].split("=", 1)[1]
            with fetch(app["url"] + "/api/v1/auth/logout", {}, fresh_headers):
                pass
            self.expect_status(
                app["url"] + "/api/v1/auth/session",
                401,
                {"Cookie": f"__Host-cmstack_{app['app_id']}={fresh_token}"},
            )
        self.report["cross_app_session_isolation"] = (
            "PASS" if len(sessions) > 1 else "NOT_APPLICABLE"
        )
        self.report["authorization"] = "PASS"
        self.report["csrf_enforcement"] = "PASS"
        self.report["origin_enforcement"] = "PASS"
        self.report["restart_persistence"] = "PASS"
        self.report["session_revocation_across_restart"] = "PASS"

    def expect_status(self, url, expected, headers=None, data=None, method=None):
        try:
            with fetch(url, data=data, headers=headers, method=method) as response:
                actual = response.status
        except urllib.error.HTTPError as exc:
            actual = exc.code
        if actual != expected:
            raise RuntimeError(f"Expected HTTP {expected}, received {actual}: {url}")

    def login(self, app):
        credential = json.loads(Path(app["credentials"]).read_text())
        with fetch(
            app["url"] + "/api/v1/auth/login",
            {"username": credential["username"], "password": credential["password"]},
            {"Origin": app["url"], "Content-Type": "application/json"},
        ) as response:
            token = response.headers.get("Set-Cookie").split(";", 1)[0].split("=", 1)[1]
            payload = json.load(response)
        return token, {
            "Origin": app["url"],
            "Content-Type": "application/json",
            "Cookie": f"__Host-cmstack_{app['app_id']}={token}",
            "X-CSRF-Token": payload["csrf_token"],
        }

    def wait_ready(self, app):
        for _ in range(100):
            try:
                with fetch(app["url"] + "/health/ready") as response:
                    if response.status == 200:
                        return
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(0.2)
        raise RuntimeError("API readiness failed after restart")

    def nginx_log_sizes(self):
        return {
            str(path.relative_to(self.directory)): path.stat().st_size
            for path in self.directory.rglob("*")
            if path.is_file()
            and (path.name.endswith("access.log.gz") or path.name.endswith("error.log"))
        }

    def sample(self, name, seconds, processes=None):
        samples = []
        until = time.monotonic() + seconds
        with (self.directory / (name + ".jsonl")).open("w") as out:
            while True:
                if time.monotonic() > until + 60:
                    raise TimeoutError("Workload did not finish within its drain allowance")
                record = snapshot(self.cg)
                samples.append(record)
                out.write(json.dumps(record) + "\n")
                out.flush()
                if (
                    time.monotonic() >= until
                    and record["time"] - samples[0]["time"] >= seconds
                ) and not (
                    processes and any(p.poll() is None for p in processes)
                ):
                    break
                time.sleep(0.25)
        self.report["phases"][name] = phase_summary(samples)
        return samples

    def execute(self):
        self.prepare()
        time.sleep(self.args.settle)
        self.sample("idle_before", self.args.idle)
        logs_before = self.nginx_log_sizes()
        processes = []
        logs = []
        for i, app in enumerate(self.instances):
            env = os.environ.copy()
            rate = (
                (25 if self.args.profile == "lite" else 50)
                if self.args.minimum
                else (100 if self.args.profile == "lite" else 200)
            )
            if self.args.noisy_neighbor and i == 0:
                rate *= 3
            env.update(
                CM_BENCH_URL=app["url"],
                CM_BENCH_CREDENTIALS=app["credentials"],
                CM_BENCH_RATE=str(rate),
                CM_BENCH_DURATION=f"{self.args.load}s",
                CM_BENCH_SELF_SIGNED="1",
            )
            log = (self.directory / f"k6-{i}.log").open("w")
            logs.append(log)
            processes.append(
                subprocess.Popen(
                    [
                        "k6",
                        "run",
                        "--summary-export",
                        str(self.directory / f"k6-{i}.json"),
                        str(getattr(self, "workload_path", ROOT / "tools/bench/workload.js")),
                    ],
                    env=env,
                    stdout=log,
                    stderr=log,
                )
            )
        try:
            self.sample("load", self.args.load + 5, processes)
            codes = [process.wait(timeout=60) for process in processes]
        finally:
            for process in processes:
                if process.poll() is None:
                    process.terminate()
                    process.wait(10)
            for log in logs:
                log.close()
        logs_after = self.nginx_log_sizes()
        self.report["nginx_log_growth_bytes"] = {
            name: max(0, logs_after.get(name, 0) - logs_before.get(name, 0))
            for name in logs_before.keys() | logs_after.keys()
        }
        self.report["nginx_log_bytes_before_load"] = logs_before
        self.report["nginx_log_bytes_after_load"] = logs_after
        time.sleep(self.args.settle)
        self.sample("idle_after", self.args.idle)
        self.inventory()
        if self.args.level == "l1":
            duration_complete = self.report["complete_runtime"]
        elif self.args.level == "l2":
            duration_complete = (
                self.args.idle >= 600
                and self.args.load >= 1800
                and self.args.settle >= 120
                and all(
                    self.report["phases"][phase]["duration_seconds"] >= required
                    for phase, required in (
                        ("idle_before", 600),
                        ("load", 1800),
                        ("idle_after", 600),
                    )
                )
            )
        else:
            duration_complete = (
                self.args.idle >= 600 and self.args.load >= 600 and self.args.settle >= 120
            )
        result = verdict(
            self.args.profile,
            self.report["phases"],
            codes,
            duration_complete and self.report["complete_runtime"],
            self.args.apps,
            self.args.minimum,
        )
        self.report.update(result)
        self.report["k6_exit_codes"] = codes
        self.report["per_app_load"] = []
        for i in range(len(self.instances)):
            path = self.directory / f"k6-{i}.json"
            summary = redact_k6_summary(json.loads(path.read_text()))
            path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            self.report["per_app_load"].append(summary)
        self.report["fixture"] = {
            "users_per_app": 100,
            "items_per_app": 10000,
            "description_bytes": 1024,
        }
        self.report["load_generator_location"] = (
            "Same host, outside application cgroup; whole-VM minimum qualification requires an external generator"
        )
        self.report["workload"] = {
            "kind": "open-arrival",
            "noisy_neighbor": self.args.noisy_neighbor,
            "minimum_rates": self.args.minimum,
        }
        self.report["artifacts"] = str(self.directory)
        self.report["memory_method"] = (
            "cgroup memory.current incl. descendants, shared memory, file cache, kernel; 250ms samples"
        )
        self.report["peak_note"] = (
            "Phase maxima are sampled at 250ms; kernel lifetime memory.peak also recorded"
        )
        self.report["kernel_memory_peak"] = int((self.cg / "memory.peak").read_text())
        self.report["schema_sha256"] = hashlib.sha256(
            (ROOT / "contracts/openapi.json").read_bytes()
        ).hexdigest()

    def cleanup(self):
        for unit in reversed(self.units):
            subprocess.run(
                ["systemctl", "stop", unit],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        subprocess.run(
            ["systemctl", "stop", self.slice],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.unitfile.unlink(missing_ok=True)
        subprocess.run(["systemctl", "daemon-reload"], check=False, stdout=subprocess.DEVNULL)
        for path in self.directory.rglob("k6-*.json"):
            try:
                summary = redact_k6_summary(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError, AttributeError):
                path.unlink(missing_ok=True)
            else:
                path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        for name in ("credentials.json", "seed.env", "production.env", "cert.pem", "key.pem"):
            for path in self.directory.rglob(name):
                path.unlink(missing_ok=True)
        Path("reports").mkdir(exist_ok=True)
        (Path("reports") / (self.name + ".json")).write_text(
            json.dumps(self.report, indent=2), encoding="utf-8"
        )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--profile", choices=["lite", "standard"], required=True)
    p.add_argument("--level", choices=["l1", "l2", "l3"], default="l3")
    p.add_argument("--run-user", default=os.getenv("SUDO_USER"))
    p.add_argument("--apps", type=int, default=1)
    p.add_argument("--shared", action="store_true")
    p.add_argument("--minimum", action="store_true")
    p.add_argument(
        "--pin-api", action="store_true", help="Pin each single-process API to one available CPU"
    )
    p.add_argument("--noisy-neighbor", action="store_true")
    p.add_argument("--repeat", type=int, default=5)
    p.add_argument("--idle", type=int, default=600)
    p.add_argument("--load", type=int, default=600)
    p.add_argument("--settle", type=int, default=120)
    p.add_argument("--base-port", type=int, default=18000)
    p.add_argument("--output", help="Write the aggregate JSON report to this path")
    args = p.parse_args()
    if platform.system() != "Linux" or not Path("/sys/fs/cgroup/cgroup.controllers").exists():
        p.error("Linux cgroup v2 is required; this host cannot certify complete-runtime budgets")
    if os.geteuid() != 0 or not args.run_user:
        p.error("Run via sudo with --run-user NON_ROOT_USER on a Linux cgroup v2 host")
    if (
        args.apps < 1
        or args.apps > 5
        or args.repeat < 1
        or min(args.idle, args.load) < 2
        or args.settle < 0
    ):
        p.error("apps=1..5, repeat>=1, idle/load>=2, settle>=0 required")
    if args.level in {"l1", "l2"} and args.repeat != 1:
        p.error("L1 and L2 are single-run evidence levels; use --repeat 1")
    if args.level == "l2" and (args.idle < 600 or args.load < 1800 or args.settle < 120):
        p.error("L2 requires idle>=600, load>=1800 and settle>=120 seconds")
    if args.minimum and args.apps != 1:
        p.error("Minimum hardware envelope is a single-application scenario")
    for exe in ["systemd-run", "systemctl", "nginx", "k6", "openssl"] + (
        ["pg_config"] if args.profile == "standard" else []
    ):
        if not shutil.which(exe):
            p.error("Missing prerequisite: " + exe)
    if not (ROOT / "apps/reference/web/dist/index.html").exists():
        p.error("Build the frontend first, then copy the artifact to this host")
    os.chdir(ROOT)
    # Fail before touching services if a port belongs to another application.
    for port in [args.base_port + i + j for i in range(args.apps) for j in (0, 100, 200)]:
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
    reports = []
    for iteration in range(args.repeat):
        run = Run(args, iteration + 1)
        run_error = None
        try:
            run.execute()
        except Exception as exc:
            run.report.update(status="ERROR", error=f"{type(exc).__name__}: {exc}")
            run_error = exc
        finally:
            run.cleanup()
            reports.append(run.report)
            print(
                json.dumps(
                    {
                        "iteration": iteration + 1,
                        "status": run.report["status"],
                        "artifacts": str(run.directory),
                    }
                ),
                flush=True,
            )
        if run_error:
            break
    overall = aggregate_status(
        [r["status"] for r in reports],
        required_repetitions=5 if args.level == "l3" else 1,
    )
    report = {
        "status": overall,
        "benchmark_level": args.level.upper(),
        "l3_release_certification": overall if args.level == "l3" else "NOT_RUN",
        "runs": reports,
        "minimum_vm_hardware": "NOT_CERTIFIED_BY_CGROUP_LIMITS",
        "note": "All shared infrastructure is counted exactly once in total; no per-app allocation is claimed",
    }
    default_name = f"linux-{args.profile}-{args.apps}apps-{'shared' if args.shared else 'dedicated'}-{'minimum' if args.minimum else 'baseline'}.json"
    if args.level != "l3":
        default_name = f"linux-{args.level}-{default_name}"
    target = Path(args.output) if args.output else Path("reports") / default_name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"status": overall, "benchmark_level": args.level.upper(), "report": str(target)}
        )
    )
    if overall != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
