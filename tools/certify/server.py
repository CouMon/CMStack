"""Remote Linux controller. Requires an explicitly dedicated disposable host.
Control over SSH; root-owned state/config, unprivileged services, no model/Node runtime.
"""

import argparse
import hashlib
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

from tools.certify.collector import host_snapshot, process, snapshot
from tools.certify.hardware import inventory as hardware_inventory
from tools.certify.nginx import config as nginx_config
from tools.certify.policy import minimum_hardware
from tools.certify.runtime_options import (
    api_environment,
    environment_lines,
    observed_allocator_environment,
)

ROOT = Path(__file__).resolve().parents[2]


def run(argv, **kwargs):
    return subprocess.run([str(value) for value in argv], check=True, **kwargs)


def output(argv):
    return subprocess.check_output(
        [str(value) for value in argv], text=True, stderr=subprocess.STDOUT
    ).strip()


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data, uid=None, gid=None, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2) if not isinstance(data, str) else data)
    temp.chmod(mode)
    if uid is not None:
        os.chown(temp, uid, gid)
    temp.replace(path)


def state_path(run_id):
    if not isinstance(run_id, str) or not re.fullmatch(r"[a-f0-9]{16}", run_id):
        raise ValueError("Invalid run ID")
    return ROOT / "runs" / run_id / "state.json"


def state_load(run_id):
    return json.loads(state_path(run_id).read_text())


def required_host():
    if platform.system() != "Linux" or os.geteuid() != 0:
        raise RuntimeError("Run server control through sudo on a dedicated Linux host")
    declaration = json.loads((ROOT / "host.json").read_text())
    if (
        declaration.get("dedicated_to_cmstack_benchmark") is not True
        or declaration.get("contains_production_services") is not False
    ):
        raise RuntimeError(
            "Owner must explicitly identify a dedicated, non-production benchmark host"
        )
    for key in ("run_user", "bind_address", "public_host"):
        if not declaration.get(key):
            raise RuntimeError("Missing host setting: " + key)
    if ipaddress.ip_address(declaration["bind_address"]).version != 4:
        raise RuntimeError("This bundle targets an IPv4 benchmark network")
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", declaration["public_host"]):
        raise RuntimeError("public_host must be an IPv4 address or DNS hostname")
    import pwd

    user = pwd.getpwnam(declaration["run_user"])
    if user.pw_uid == 0:
        raise RuntimeError("Application user must not be root")
    declaration["uid"], declaration["gid"] = user.pw_uid, user.pw_gid
    declaration.setdefault("runtime_variant", "baseline")
    api_environment(declaration["runtime_variant"])
    return declaration


def preflight(profile, apps, minimum):
    host = required_host()
    manifest = json.loads((ROOT / "bundle-manifest.json").read_text())
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    marker = Path("/run/cmstack-certification-used-boot")
    if marker.exists():
        raise RuntimeError(
            "This boot already ran certification. Reboot the dedicated VM between runs; never drop caches"
        )
    if (
        not Path("/sys/fs/cgroup/cgroup.controllers").exists()
        or Path("/proc/1/comm").read_text().strip() != "systemd"
    ):
        raise RuntimeError("cgroup v2 and systemd PID 1 required")
    if len(Path("/proc/swaps").read_text().splitlines()) > 1:
        raise RuntimeError(
            "Swap is enabled. Provision a VM without swap; this tool will not disable it"
        )
    ksm = Path("/sys/kernel/mm/ksm/run")
    if ksm.exists() and ksm.read_text().strip() != "0":
        raise RuntimeError("KSM is enabled; use a dedicated VM without memory deduplication")
    if apps not in (1, 3, 5):
        raise RuntimeError("Supported application counts: 1,3,5")
    for binary in ("systemctl", "systemd-run", "nginx", "openssl", "dmidecode"):
        if not shutil.which(binary):
            raise RuntimeError("Missing host prerequisite: " + binary)
    inventory = [
        entry
        for p in Path("/proc").iterdir()
        if p.name.isdigit() and (entry := process(int(p.name)))
    ]
    forbidden = {"nginx", "postgres", "node", "redis-server", "celery", "dockerd", "containerd"}
    existing = [
        p for p in inventory if p["name"] in forbidden or "cmstack.cli serve" in p["command"]
    ]
    if existing:
        raise RuntimeError(
            "Host has existing application/services; use a clean dedicated VM: "
            + str([p["name"] for p in existing])
        )
    runtime_python = ROOT / "venvs" / profile / "bin/python"
    if not runtime_python.is_file():
        raise RuntimeError("Install the locked production environment first")
    stats = host_snapshot()
    hardware = hardware_inventory()
    boot_time = time.time() - float(Path("/proc/uptime").read_text().split()[0])
    if (ROOT / "venvs" / profile / "runtime-audit.json").stat().st_mtime >= boot_time:
        raise RuntimeError(
            "Reboot after runtime installation before measuring; do not clear caches"
        )
    if Path(sys.executable).resolve() == runtime_python.resolve():
        raise RuntimeError(
            "Use a separate system Python 3.11/3.12 for control; reserve Python 3.13 for measured runtime"
        )
    cpus = os.cpu_count()
    if minimum and not minimum_hardware(profile, cpus, stats["memory_total_bytes"]):
        raise RuntimeError(
            "Actual VM is not 1 vCPU / required 1 or 2 GiB; cgroup limits cannot substitute"
        )
    if minimum and hardware["installed_memory_bytes"] != (1 if profile == "lite" else 2) * 1024**3:
        raise RuntimeError(
            "Installed VM RAM must exactly match the requested minimum configuration"
        )
    if not minimum and (cpus < 2 * apps or stats["memory_total_bytes"] < 1.7e9 * apps):
        raise RuntimeError("Use >=2 vCPU/2GiB per app for non-minimum certification")
    runtime_pg = None
    if profile == "standard":
        bindir = Path(host.get("postgres_bindir") or output(["pg_config", "--bindir"]))
        if not all(
            (bindir / name).is_file() for name in ("postgres", "initdb", "pg_dump", "pg_restore")
        ):
            raise RuntimeError("Incomplete PostgreSQL tools")
        runtime_pg = output([bindir / "pg_config", "--version"])
        if not re.search(r"\b18\.", runtime_pg):
            raise RuntimeError("PostgreSQL 18.x required")
        host["postgres_bindir"] = str(bindir)
    return {
        "host": host,
        "boot_id": boot_id,
        "fresh_boot": True,
        "host_stats": stats,
        "hardware": hardware,
        "machine_id_sha256": hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest(),
        "cpu_count": cpus,
        "platform": platform.platform(),
        "cpuinfo": Path("/proc/cpuinfo").read_text(),
        "mounts": Path("/proc/mounts").read_text(),
        "services": output(
            ["systemctl", "list-units", "--type=service", "--state=running", "--no-pager"]
        ),
        "nginx": "Recorded in measured slice at startup",
        "postgres": runtime_pg,
        "manifest_sha256": hashlib.sha256((ROOT / "bundle-manifest.json").read_bytes()).hexdigest(),
        "actual_topology": "NOT_STARTED",
        "bundle_members": len(manifest["files"]),
    }


class Deployment:
    def __init__(self, state):
        self.state = state
        self.folder = state_path(state["id"]).parent
        self.host = state["preflight"]["host"]
        self.python = ROOT / "venvs" / state["profile"] / "bin/python"

    def save(self):
        write(self.folder / "state.json", self.state)

    def owned(self, path, content):
        write(path, content, self.host["uid"], self.host["gid"])

    def mkdir(self, path):
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)
        os.chown(path, self.host["uid"], self.host["gid"])

    def service(self, suffix, argv, env=None, wait=False, role=None):
        unit = "cmstackcert" + self.state["id"] + "-" + suffix
        log_path = self.folder / (suffix + ".log")
        log_path.touch(mode=0o600, exist_ok=True)
        log_path.chmod(0o600)
        command = [
            "systemd-run",
            "--quiet",
            "--collect",
            "--unit",
            unit,
            "--slice",
            self.state["slice"],
            "-p",
            "User=" + self.host["run_user"],
            "-p",
            "Group=" + str(self.host["gid"]),
            "-p",
            "WorkingDirectory=" + str(ROOT / "runtime"),
            "-p",
            "UMask=0077",
            "-p",
            "NoNewPrivileges=yes",
            "-p",
            "KillMode=control-group",
            "-p",
            "TimeoutStopSec=30",
            "-p",
            "Environment=PATH=/usr/bin:/bin",
            "-p",
            "StandardOutput=append:" + str(log_path),
            "-p",
            "StandardError=append:" + str(log_path),
        ]
        if env:
            command += ["-p", "EnvironmentFile=" + str(env)]
        command += ["--wait"] if wait else ["--service-type=exec"]
        if not wait:
            # Register before start so even a failed start has an owned cleanup record.
            self.state["units"].append(
                {
                    "name": unit,
                    "role": role,
                    "executable": str(Path(argv[0]).resolve()),
                    "argv": [str(a) for a in argv],
                }
            )
            self.save()
        run([*command, "--", *argv], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return unit

    def start_slice(self):
        unit = self.state["slice"]
        unit_path = Path("/run/systemd/system") / unit
        memory = (
            (1024**3 if self.state["profile"] == "lite" else 2 * 1024**3)
            if self.state["minimum"]
            else 2 * 1024**3 * self.state["apps"]
        )
        # Exact minimum hardware is checked separately. No low threshold is imposed to reclaim memory.
        cpus = 1 if self.state["minimum"] else 2 * self.state["apps"]
        write(
            unit_path,
            f"[Slice]\nMemoryAccounting=yes\nCPUAccounting=yes\nMemorySwapMax=0\nCPUQuota={100 * cpus}%\n",
        )
        run(["systemctl", "daemon-reload"], stdout=subprocess.DEVNULL)
        run(["systemctl", "start", unit], stdout=subprocess.DEVNULL)
        group = output(["systemctl", "show", unit, "-p", "ControlGroup", "--value"])
        self.state["cgroup"] = "/sys/fs/cgroup" + group
        self.state["nominal_memory_bytes"] = memory
        self.state["cpu_cores_budget"] = cpus
        self.save()

    def create_postgres(self, index, applications):
        folder = self.folder / "private" / f"pg{index}"
        self.mkdir(folder)
        password = secrets.token_urlsafe(24)
        pw = folder / "password"
        self.owned(pw, password)
        bindir = Path(self.host["postgres_bindir"])
        self.service(
            f"initdb{index}",
            [
                bindir / "initdb",
                "-D",
                folder / "data",
                "-U",
                "cmstack_admin",
                "--locale=C",
                "--encoding=UTF8",
                "--auth=scram-sha-256",
                "--pwfile",
                pw,
            ],
            wait=True,
        )
        pw.unlink()
        port = self.state["base_port"] + 100 + index
        # Unix socket directory stays short regardless of the bundle checkout path.
        sock = Path("/tmp") / ("cmcert" + self.state["id"] + str(index))
        self.mkdir(sock)
        self.state.setdefault("socket_dirs", []).append(str(sock))
        self.service(
            f"pg{index}",
            [
                bindir / "postgres",
                "-D",
                folder / "data",
                "-h",
                "127.0.0.1",
                "-p",
                str(port),
                "-k",
                sock,
                "-c",
                "shared_buffers=32MB",
                "-c",
                "work_mem=2MB",
                "-c",
                "maintenance_work_mem=32MB",
                "-c",
                "autovacuum_work_mem=16MB",
                "-c",
                "max_connections=40",
                "-c",
                "fsync=on",
                "-c",
                "synchronous_commit=on",
                "-c",
                "full_page_writes=on",
            ],
            role="postgres",
        )
        for _ in range(150):
            with socket.socket() as connection:
                if connection.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.2)
        else:
            raise RuntimeError("PostgreSQL startup timeout")
        configuration = {
            "admin": {
                "host": "127.0.0.1",
                "port": port,
                "user": "cmstack_admin",
                "password": password,
                "dbname": "postgres",
            },
            "applications": [],
        }
        for app in applications:
            pw = secrets.token_urlsafe(24)
            name = f"app{app}"
            configuration["applications"].append({"role": name, "database": name, "password": pw})
            self.state["db_urls"][str(app)] = (
                f"postgresql+psycopg://{name}:{pw}@127.0.0.1:{port}/{name}"
            )
        provision = folder / "provision.json"
        self.owned(provision, configuration)
        self.service(
            f"provision{index}",
            [self.python, ROOT / "tools/certify/db_ops.py", "provision", provision],
            wait=True,
        )
        self.save()

    def prepare(self):
        self.start_slice()
        # Verification reads are charged to this same parent, including retained file cache.
        self.service(
            "bundle-verify",
            [self.python, ROOT / "tools/certify/verify.py", ROOT, "--runtime-only"],
            wait=True,
        )
        self.service("nginx-version", [shutil.which("nginx"), "-V"], wait=True)
        self.state["nginx_version"] = (self.folder / "nginx-version.log").read_text()
        self.service(
            "runtime-audit",
            [
                self.python,
                ROOT / "tools/certify/runtime_audit.py",
                self.state["profile"],
                ROOT / "runtime",
            ],
            wait=True,
        )
        audit = json.loads((self.folder / "runtime-audit.log").read_text())
        if audit["status"] != "PASS" or not audit["python_313"] or not audit["sqlite_wal_fixed"]:
            raise RuntimeError("Production runtime audit failed")
        self.state["runtime_audit"] = audit
        private = self.folder / "private"
        self.mkdir(private)
        cert, key = private / "server.crt", private / "server.key"
        hostname = self.host["public_host"]
        try:
            ipaddress.ip_address(hostname)
            san = "IP:" + hostname
        except ValueError:
            san = "DNS:" + hostname
        self.service(
            "tls-certificate",
            [
                shutil.which("openssl"),
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "7",
                "-subj",
                "/CN=" + hostname,
                "-addext",
                "subjectAltName=" + san,
                "-keyout",
                key,
                "-out",
                cert,
            ],
            wait=True,
        )
        for path in (cert, key):
            os.chown(path, self.host["uid"], self.host["gid"])
            path.chmod(0o600)
        # Reuse mature runtime's seed, but keep seed processes transient and in the measured subtree.
        if self.state["profile"] == "standard":
            if self.state["shared"]:
                self.create_postgres(0, range(self.state["apps"]))
            else:
                for index in range(self.state["apps"]):
                    self.create_postgres(index, [index])
        servers = []
        for index in range(self.state["apps"]):
            folder = private / f"app{index}"
            self.mkdir(folder)
            url = self.state["db_urls"].get(str(index), f"sqlite:///{folder}/app.db")
            self.state["db_urls"][str(index)] = url
            origin = f"https://{hostname}:{self.state['base_port'] + 200 + index}"
            common = f"CM_DATABASE_URL={url}\nCM_ORIGIN={origin}\nCM_APP_ID=bench{index}\nCM_SQLITE_JOURNAL=WAL\nCM_POOL_SIZE={2 if self.state['profile'] == 'lite' else 4}\n"
            seed_env, prod_env = folder / "seed.env", folder / "production.env"
            self.owned(seed_env, common + "CM_ENV=development\n")
            self.owned(
                prod_env,
                common + "CM_ENV=production\n" + environment_lines(self.state["runtime_variant"]),
            )
            self.service(
                f"migrate{index}",
                [self.python, "-m", "cmstack.cli", "migrate"],
                seed_env,
                wait=True,
            )
            creds = folder / "credentials.json"
            self.service(
                f"seed{index}",
                [self.python, "-m", "cmstack.cli", "seed", "--benchmark", "--credentials", creds],
                seed_env,
                wait=True,
            )
            api_port = self.state["base_port"] + index
            self.service(
                f"api{index}",
                [
                    self.python,
                    "-m",
                    "cmstack.cli",
                    "serve",
                    "--port",
                    str(api_port),
                    "--static",
                    ROOT / "runtime/apps/reference/web/dist",
                    "--no-access-log",
                ],
                prod_env,
                role="api",
            )
            data = json.loads(creds.read_text())
            self.state["applications"].append(
                {
                    "index": index,
                    "url": origin,
                    "username": data["username"],
                    "password": data["password"],
                    "api_port": api_port,
                    "web_port": self.state["base_port"] + 200 + index,
                }
            )
            servers.append(
                {
                    "index": index,
                    "bind": self.host["bind_address"],
                    "hostname": hostname,
                    "api_port": api_port,
                    "web_port": self.state["base_port"] + 200 + index,
                    "static": ROOT / "runtime/apps/reference/web/dist",
                }
            )
            if not self.state["shared"]:
                self.start_nginx([servers[-1]], folder, cert, key, index)
        if self.state["shared"]:
            self.start_nginx(servers, private, cert, key, 0)
        self.proof("before")
        self.inventory()
        self.state["certificate"] = cert.read_text()
        self.state["status"] = "READY"
        self.save()
        write(self.folder / "phase.json", {"name": "warmup", "monotonic_ns": time.monotonic_ns()})
        # Collector is independent test equipment. It cannot provide application service functionality.
        with (self.folder / "collector.log").open("wb") as log:
            collector = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "tools.certify.collector",
                    "--state",
                    self.folder / "state.json",
                ],
                cwd=ROOT,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        self.state["collector_pid"] = collector.pid
        self.state["collector_start_ticks"] = process(collector.pid)["start_ticks"]
        self.save()
        for _ in range(100):
            if (self.folder / "process-trace-ready.json").is_file():
                break
            if collector.poll() is not None:
                raise RuntimeError("Lifecycle recorder exited before readiness")
            time.sleep(0.1)
        else:
            raise RuntimeError("Lifecycle recorder readiness timed out")

    def start_nginx(self, servers, folder, cert, key, index):
        for name in ("body", "proxy"):
            self.mkdir(folder / name)
        conf = folder / "nginx.conf"
        self.owned(conf, nginx_config(servers, folder, cert, key))
        self.service(f"nginxcheck{index}", [shutil.which("nginx"), "-t", "-c", conf], wait=True)
        self.service(
            f"nginx{index}", [shutil.which("nginx"), "-c", conf, "-g", "daemon off;"], role="nginx"
        )

    def proof(self, stage):
        path = self.folder / "private" / "database-proof.json"
        self.owned(
            path,
            {"applications": [{"id": i, "url": url} for i, url in self.state["db_urls"].items()]},
        )
        self.service(
            "proof" + stage,
            [self.python, ROOT / "tools/certify/db_ops.py", "proof", path],
            wait=True,
        )
        self.state["proof_" + stage] = json.loads(
            (self.folder / ("proof" + stage + ".log")).read_text().strip().splitlines()[-1]
        )
        self.save()

    def inventory(self):
        entries = []
        expected_exes = {item["executable"] for item in self.state["units"]}
        snap = snapshot(self.state["cgroup"], inventory=True)
        for unit in self.state["units"]:
            values = output(
                [
                    "systemctl",
                    "show",
                    unit["name"],
                    "-p",
                    "ActiveState",
                    "-p",
                    "MainPID",
                    "-p",
                    "ControlGroup",
                ]
            )
            fields = dict(line.split("=", 1) for line in values.splitlines())
            if fields["ActiveState"] != "active" or int(fields["MainPID"]) <= 0:
                raise RuntimeError("Required unit inactive: " + unit["name"])
            cg = Path("/sys/fs/cgroup" + fields["ControlGroup"])
            if not cg.is_relative_to(Path(self.state["cgroup"])):
                raise RuntimeError("Runtime escaped accounting")
            info = process(int(fields["MainPID"]))
            if not info:
                raise RuntimeError("Required process disappeared")
            allocator = {}
            if unit["role"] == "api" and "runtime_variant" in self.state:
                allocator = observed_allocator_environment(int(fields["MainPID"]))
                if allocator != api_environment(self.state["runtime_variant"]):
                    raise RuntimeError("Actual API allocator settings differ from declared variant")
            entries.append(
                {
                    **unit,
                    "pid": int(fields["MainPID"]),
                    "start_ticks": info["start_ticks"],
                    "cgroup": str(cg),
                    "allocator_environment": allocator,
                }
            )
        unknown = [p for p in snap["processes"] if p["executable"] not in expected_exes]
        escaped = []
        for pid_dir in Path("/proc").iterdir():
            if pid_dir.name.isdigit():
                try:
                    if pid_dir.stat().st_uid == self.host["uid"]:
                        info = process(int(pid_dir.name))
                        # PostgreSQL may fork a backend after the earlier PID snapshot.
                        # Judge its actual cgroup, not membership in an older PID list.
                        if info and not Path(
                            "/sys/fs/cgroup" + info["cgroup"].split("::")[-1]
                        ).is_relative_to(Path(self.state["cgroup"])):
                            escaped.append(info["pid"])
                except FileNotFoundError:
                    pass
        if escaped:
            raise RuntimeError(
                "Runtime account has processes outside measured cgroup: " + str(escaped)
            )
        if unknown:
            raise RuntimeError("Unnecessary process inside production cgroup")
        self.state["inventory"] = entries
        if "initial_inventory" not in self.state:
            self.state["initial_inventory"] = entries
        elif entries != self.state["initial_inventory"]:
            raise RuntimeError("Runtime service restarted during measurement")
        self.state["processes"] = snap["processes"]
        write(self.folder / "inventory.json", {"units": entries, "processes": snap["processes"]})
        self.save()

    def phase(self, name):
        if not re.fullmatch(r"[a-z_]+", name):
            raise ValueError("Invalid phase")
        self.inventory()
        write(self.folder / "phase.json", {"name": name, "monotonic_ns": time.monotonic_ns()})
        with (self.folder / "events.jsonl").open("a") as stream:
            stream.write(
                json.dumps(
                    {"phase": name, "wall_time": time.time(), "monotonic_ns": time.monotonic_ns()}
                )
                + "\n"
            )

    def stop_collector(self):
        pid = self.state.get("collector_pid")
        info = process(pid) if pid else None
        if info and info["start_ticks"] == self.state.get("collector_start_ticks"):
            os.kill(pid, signal.SIGTERM)
            for _ in range(50):
                if not process(pid):
                    break
                time.sleep(0.1)

    def finish(self):
        self.phase("finished")
        self.stop_collector()
        self.proof("after")
        self.inventory()
        self.state["final_snapshot"] = snapshot(self.state["cgroup"], True)
        # Persistence proof follows measurement and never resets a measured phase.
        for unit in self.state["units"]:
            run(["systemctl", "restart", unit["name"]], stdout=subprocess.DEVNULL)
        self.proof("restart")
        if self.state["proof_after"]["applications"] != self.state["proof_restart"]["applications"]:
            raise RuntimeError("Committed data changed across service restart")
        self.state["restart_persistence"] = True
        self.state["status"] = "FINISHED"
        self.save()

    def cleanup(self):
        self.stop_collector()
        for unit in reversed(self.state["units"]):
            subprocess.run(
                ["systemctl", "stop", unit["name"]],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                ["systemctl", "reset-failed", unit["name"]],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        subprocess.run(
            ["systemctl", "stop", self.state["slice"]],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        (Path("/run/systemd/system") / self.state["slice"]).unlink(missing_ok=True)
        run(["systemctl", "daemon-reload"], stdout=subprocess.DEVNULL)
        for directory in self.state.get("socket_dirs", []):
            path = Path(directory)
            if path.parent == Path("/tmp") and path.name.startswith("cmcert" + self.state["id"]):
                try:
                    path.rmdir()
                except OSError:
                    pass
        self.state["cleaned"] = True
        group = Path(self.state.get("cgroup", "/nonexistent-cmstack-cgroup"))
        if group.exists():
            remaining = {
                int(pid)
                for p in [group / "cgroup.procs", *group.rglob("*/cgroup.procs")]
                if p.exists()
                for pid in p.read_text().split()
            }
            if remaining:
                self.state["cleaned"] = False
                self.save()
                raise RuntimeError("Owned runtime processes remain after cleanup")
        self.save()


def public_export(state):
    result = {k: v for k, v in state.items() if k not in {"db_urls", "certificate", "applications"}}
    result["applications"] = [
        {k: v for k, v in app.items() if k != "password"} for app in state["applications"]
    ]
    return result


def export_files(deployment):
    import gzip

    folder, state = deployment.folder, deployment.state
    write(folder / "public-state.json", public_export(state))
    secrets_to_redact = list(state.get("db_urls", {}).values())
    secrets_to_redact.extend(app["password"] for app in state["applications"])
    for path in (folder / "private").rglob("provision.json"):
        data = json.loads(path.read_text())
        secrets_to_redact.append(data["admin"]["password"])
        secrets_to_redact.extend(app["password"] for app in data["applications"])
    with gzip.open(folder / "service-logs.jsonl.gz", "wt", encoding="utf-8") as out:
        log_paths = sorted([*folder.rglob("*.log"), *folder.rglob("*.log.gz")])
        for path in log_paths:
            log = (
                gzip.open(path, "rt", encoding="utf-8", errors="replace")
                if path.suffix == ".gz"
                else path.open(encoding="utf-8", errors="replace")
            )
            with log:
                for line in log:
                    for secret in secrets_to_redact:
                        line = line.replace(secret, "[REDACTED]")
                    out.write(
                        json.dumps({"file": str(path.relative_to(folder)), "line": line}) + "\n"
                    )
    configs = {
        str(p.relative_to(folder)): p.read_text() for p in (folder / "private").rglob("nginx.conf")
    }
    write(folder / "proxy-configs.json", configs)
    files = [
        name
        for name in (
            "public-state.json",
            "inventory.json",
            "samples.jsonl",
            "events.jsonl",
            "service-logs.jsonl.gz",
            "proxy-configs.json",
            "process-events.trace",
            "process-trace.json",
        )
        if (folder / name).is_file()
    ]
    write(
        folder / "evidence-manifest.json",
        {"files": [{"path": name, "sha256": file_hash(folder / name)} for name in files]},
    )
    return [*files, "evidence-manifest.json"]


def main_locked():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["preflight", "prepare", "phase", "finish", "cleanup", "export"]
    )
    parser.add_argument("--profile", choices=["lite", "standard"], default="lite")
    parser.add_argument("--apps", type=int, choices=[1, 3, 5], default=1)
    parser.add_argument("--shared", action="store_true")
    parser.add_argument("--minimum", action="store_true")
    parser.add_argument("--base-port", type=int, default=18000)
    parser.add_argument("--run-id")
    parser.add_argument("--phase")
    args = parser.parse_args()
    if args.action in {"preflight", "prepare"}:
        check = preflight(args.profile, args.apps, args.minimum)
        if args.action == "preflight":
            print(json.dumps(check))
            return
        for port in [
            args.base_port + i + offset for i in range(args.apps) for offset in (0, 100, 200)
        ]:
            with socket.socket() as probe:
                probe.bind(
                    (
                        check["host"]["bind_address"]
                        if port >= args.base_port + 200
                        else "127.0.0.1",
                        port,
                    )
                )
        rid = uuid.uuid4().hex[:16]
        write(
            Path("/run/cmstack-certification-used-boot"),
            {"run_id": rid, "boot_id": check["boot_id"], "bundle": str(ROOT)},
        )
        folder = state_path(rid).parent
        folder.mkdir(parents=True)
        folder.chmod(0o711)  # runtime user can traverse only known private paths
        state = {
            "id": rid,
            "profile": args.profile,
            "apps": args.apps,
            "shared": args.shared,
            "minimum": args.minimum,
            "runtime_variant": check["host"]["runtime_variant"],
            "process_trace_protocol": 1,
            "base_port": args.base_port,
            "slice": "cmstackcert" + rid + ".slice",
            "preflight": check,
            "units": [],
            "applications": [],
            "db_urls": {},
            "status": "PREPARING",
        }
        deployment = Deployment(state)
        deployment.save()
        try:
            deployment.prepare()
        except Exception as exc:
            import traceback

            write(folder / "prepare-error.log", traceback.format_exc())
            state["status"] = "ERROR"
            state["error_type"] = type(exc).__name__
            deployment.save()
            deployment.cleanup()
            print(
                json.dumps(
                    {"status": "ERROR", "run_id": rid, "detail": "Inspect root-owned run logs"}
                )
            )
            raise SystemExit(1) from None
        # Control response travels only through SSH. Controller persists secrets mode 0600.
        print(
            json.dumps(
                {
                    "status": "READY",
                    "id": rid,
                    "applications": state["applications"],
                    "certificate": state["certificate"],
                    "machine_id_sha256": check["machine_id_sha256"],
                }
            )
        )
    else:
        required_host()
        deployment = Deployment(state_load(args.run_id))
        if args.action == "phase":
            deployment.phase(args.phase)
        elif args.action == "finish":
            deployment.finish()
        elif args.action == "cleanup":
            deployment.cleanup()
        else:
            folder = deployment.folder
            print(
                json.dumps(
                    {
                        "directory": str(folder),
                        "files": export_files(deployment),
                    }
                )
            )
            return
        print(json.dumps({"status": deployment.state["status"], "id": deployment.state["id"]}))


def main():
    if platform.system() != "Linux" or os.geteuid() != 0:
        raise SystemExit("Controller requires root on a dedicated Linux host")
    import fcntl

    with Path("/run/cmstack-certification-controller.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another certification control command is active") from None
        main_locked()


if __name__ == "__main__":
    main()
