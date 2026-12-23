"""External-load-host runner. Remote operations limited to the explicit benchmark bundle."""

import argparse
import hashlib
import http.cookiejar
import json
import os
import platform
import re
import shlex
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from tools.certify.client_health import ClientHealth
from tools.certify.policy import PHASES, matrix, rates
from tools.certify.raw_metrics import inspect_workload
from tools.certify.summarize import summarize

ROOT = Path(__file__).resolve().parents[2]


def remote(config, action, arguments=(), binary=False):
    executable = config.get("remote_python", "/usr/bin/python3")
    argv = ["sudo", "-n", executable, "-m", "tools.certify.server", action, *map(str, arguments)]
    shell = "cd " + shlex.quote(config["remote_root"]) + " && " + shlex.join(argv)
    return subprocess.check_output(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", config["ssh_host"], shell],
        text=not binary,
        timeout=900,
    )


def remote_json(config, action, arguments=()):
    return json.loads(remote(config, action, arguments))


def get_file(config, run_id, filename):
    # Server export returns a known run directory; names never include secret files.
    if not re.fullmatch(r"[a-z0-9._-]+", filename) or not re.fullmatch(r"[a-f0-9]{16}", run_id):
        raise ValueError("Unsafe evidence filename")
    file = config["remote_root"] + "/runs/" + run_id + "/" + filename
    return subprocess.check_output(
        ["ssh", "-o", "BatchMode=yes", config["ssh_host"], "sudo -n cat -- " + shlex.quote(file)],
        timeout=120,
    )


def sleep_progress(seconds, phase):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        remaining = end - time.monotonic()
        print(f"{phase}: {remaining:.0f}s remaining", flush=True)
        time.sleep(min(30, remaining))


def secure_opener(certificate):
    context = ssl.create_default_context(cafile=str(certificate))
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=context),
        urllib.request.HTTPCookieProcessor(jar),
    )


def warmup(apps, certificate):
    tokens = []
    for app in apps:
        opener = secure_opener(certificate)
        headers = {"Origin": app["url"], "Content-Type": "application/json"}

        def call(path, body=None, method=None, app=app, headers=headers, opener=opener):
            request = urllib.request.Request(
                app["url"] + path,
                headers=headers,
                method=method,
                data=json.dumps(body).encode() if body is not None else None,
            )
            with opener.open(request, timeout=15) as response:
                return response.status, response.read()

        for _ in range(100):
            try:
                status, _ = call("/health/ready")
                if status == 200:
                    break
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        else:
            raise RuntimeError("Readiness timeout")
        _, payload = call(
            "/api/v1/auth/login", {"username": app["username"], "password": app["password"]}, "POST"
        )
        headers["X-CSRF-Token"] = json.loads(payload)["csrf_token"]
        cookie = next(
            cookie
            for handler in opener.handlers
            if isinstance(handler, urllib.request.HTTPCookieProcessor)
            for cookie in handler.cookiejar
        )
        tokens.append((cookie.value, app))
        status, html = call("/")
        if status != 200 or b'id="app"' not in html:
            raise RuntimeError("Static application missing")
        # Fetch all actual build assets, so they contribute to measured server file cache.
        for asset in (ROOT / "runtime/apps/reference/web/dist/assets").iterdir():
            call("/assets/" + asset.name)
        _, record = call(
            "/api/v1/items", {"title": "certification smoke", "description": "x" * 1024}, "POST"
        )
        item = json.loads(record)
        path = "/api/v1/items/" + item["id"]
        call(path)
        _, record = call(
            path,
            {"title": "smoke updated", "description": "x" * 1024, "status": "done", "version": 1},
            "PATCH",
        )
        call(path + "?version=" + str(json.loads(record)["version"]), method="DELETE")
        call("/api/v1/auth/logout", {}, "POST")
    # Use token while revoked: cross-app rejection still matters, but also assert against live tokens below.
    for source in apps:
        opener = secure_opener(certificate)
        headers = {"Origin": source["url"], "Content-Type": "application/json"}
        request = urllib.request.Request(
            source["url"] + "/api/v1/auth/login",
            headers=headers,
            data=json.dumps(
                {"username": source["username"], "password": source["password"]}
            ).encode(),
        )
        with opener.open(request) as response:
            data = json.load(response)
        jar = next(
            h.cookiejar
            for h in opener.handlers
            if isinstance(h, urllib.request.HTTPCookieProcessor)
        )
        token = next(iter(jar)).value
        for target in apps:
            if target["index"] == source["index"]:
                continue
            request = urllib.request.Request(
                target["url"] + "/api/v1/auth/session",
                headers={"Cookie": f"__Host-cmstack_bench{target['index']}={token}"},
            )
            try:
                secure_opener(certificate).open(request, timeout=10)
            except urllib.error.HTTPError as error:
                if error.code != 401:
                    raise
            else:
                raise RuntimeError("Live session accepted by another application")
        headers["X-CSRF-Token"] = data["csrf_token"]
        with opener.open(
            urllib.request.Request(
                source["url"] + "/api/v1/auth/logout", headers=headers, data=b"{}"
            )
        ) as response:
            if response.status != 204:
                raise RuntimeError("Logout failed")


def workload(app, settings, phase, seconds, rate, folder):
    name = f"{phase}-app{app['index']}"
    raw = folder / (name + ".json.gz")
    summary = folder / (name + "-summary.json")
    log = (folder / (name + ".log")).open("wb")
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("K6_") and k.lower() not in {"http_proxy", "https_proxy", "all_proxy"}
    }
    env.update(
        CM_CERT_SETTINGS=str(settings),
        CM_CERT_PHASE=phase,
        CM_CERT_SECONDS=str(seconds),
        CM_CERT_RATE=str(rate),
        CM_CERT_SUMMARY=str(summary),
        SSL_CERT_FILE=str(folder / "server.crt"),
        SSL_CERT_DIR=str(folder / "private"),
        K6_NO_USAGE_REPORT="true",
    )
    argv = [
        "k6",
        "run",
        "--out",
        "json=" + str(raw),
        str(ROOT / "tools/certify/workload.js"),
    ]
    process = subprocess.Popen(argv, env=env, stdout=log, stderr=log)
    return {
        "process": process,
        "log": log,
        "raw": raw,
        "summary": summary,
        "started": time.monotonic(),
        "name": name,
    }


def finish_workload(job, phase, seconds, rate):
    code = job["process"].wait(timeout=30)
    job["log"].close()
    return inspect_workload(job["raw"], job["summary"], phase, seconds, rate, code)


def one(config, spec, iteration, base, smoke=False):
    args = ["--profile", spec["profile"], "--apps", str(spec["apps"])]
    if spec["shared"]:
        args += ["--shared"]
    if spec["minimum"]:
        args += ["--minimum"]
    prepared = remote_json(config, "prepare", args)
    if prepared.get("status") != "READY":
        raise RuntimeError("Server preparation failed")
    rid = prepared["id"]
    folder = base / (
        f"{spec['profile']}-{spec['apps']}-{'shared' if spec['shared'] else 'dedicated'}-{iteration}-{rid}"
    )
    folder.mkdir(parents=True, mode=0o700)
    evidence = {
        "spec": spec,
        "iteration": iteration,
        "workloads": {},
        "external_machine": False,
        "isolation": "NOT_RUN",
        "smoke": smoke,
    }
    jobs = []
    monitor = ClientHealth(folder)
    error = None
    try:
        local_machine = hashlib.sha256(Path("/etc/machine-id").read_bytes()).hexdigest()
        if local_machine == prepared["machine_id_sha256"]:
            raise RuntimeError("Load generator must be a separate machine")
        evidence["external_machine"] = True
        evidence["load_machine_id_sha256"] = local_machine
        certificate = folder / "server.crt"
        certificate.write_text(prepared["certificate"])
        for app in prepared["applications"]:
            url = urllib.parse.urlsplit(app["url"])
            if url.scheme != "https" or url.hostname != config["expected_host"]:
                raise RuntimeError("Server URL does not match explicitly configured benchmark host")
        warmup(prepared["applications"], certificate)
        evidence["isolation"] = "PASS"
        remote_json(config, "phase", ["--run-id", rid, "--phase", "settle"])
        sleep_progress(2 if smoke else 120, "warmup settle")
        settings = {}
        private = folder / "private"
        private.mkdir(mode=0o700)
        for app in prepared["applications"]:
            path = private / f"app{app['index']}.json"
            path.write_text(json.dumps(app))
            path.chmod(0o600)
            settings[app["index"]] = path
        for phase, full_seconds in PHASES.items():
            seconds = 5 if smoke else full_seconds
            if phase == "login_recovery":
                remote_json(config, "phase", ["--run-id", rid, "--phase", "rate_limit_cooldown"])
                sleep_progress(65, "rate-limit cooldown")
            if phase in {"idle_after", "idle_final"}:
                remote_json(config, "phase", ["--run-id", rid, "--phase", "settle"])
                sleep_progress(2 if smoke else 120, "post-load settle")
            remote_json(config, "phase", ["--run-id", rid, "--phase", phase])
            jobs = []
            if not phase.startswith("idle"):
                jobs = [
                    workload(
                        app,
                        settings[app["index"]],
                        phase,
                        seconds,
                        rates(spec["profile"], spec["minimum"]),
                        folder,
                    )
                    for app in prepared["applications"]
                ]
            sleep_progress(seconds + 1, phase)
            if jobs:
                for job in jobs:
                    # k6 setup and graceful drain are also observed by the collector.
                    job["process"].wait(timeout=60)
                remote_json(config, "phase", ["--run-id", rid, "--phase", "workload_analysis"])
                evidence["workloads"][phase] = [
                    finish_workload(j, phase, seconds, rates(spec["profile"], spec["minimum"]))
                    for j in jobs
                ]
                jobs = []
        remote_json(config, "finish", ["--run-id", rid])
    except Exception as exc:
        error = type(exc).__name__
        evidence["error_type"] = error
    finally:
        for job in jobs:
            if job["process"].poll() is None:
                job["process"].terminate()
                job["process"].wait(timeout=15)
            job["log"].close()
        evidence["load_host"] = monitor.finish()
        evidence["client_healthy"] = evidence["load_host"]["healthy"]
        (folder / "client-evidence.json").write_text(json.dumps(evidence, indent=2))
        try:
            remote_json(config, "cleanup", ["--run-id", rid])
            exported = remote_json(config, "export", ["--run-id", rid])
            (folder / "server").mkdir(exist_ok=True)
            for name in exported["files"]:
                (folder / "server" / name).write_bytes(get_file(config, rid, name))
        except Exception as exc:
            error = error or type(exc).__name__
    try:
        result = summarize(folder)
    except (OSError, ValueError, KeyError) as exc:
        result = {
            "status": "UNVERIFIED",
            "error_type": type(exc).__name__,
            "spec": spec,
            "iteration": iteration,
            "run_id": rid,
        }
    if error:
        result.update(status="ERROR", error_type=error)
    if smoke:
        result.update(status="TOOL_SMOKE_ONLY", certification=False)
    (folder / "result.json").write_text(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--suite", choices=["main", "minimum-lite", "minimum-standard"], required=True
    )
    parser.add_argument("--output", type=Path, default=Path("evidence"))
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument(
        "--select", help="Optional exact topology: lite:1:dedicated, standard:5:shared"
    )
    args = parser.parse_args()
    if platform.system() != "Linux":
        parser.error("Use a separate Linux load generator")
    if not shutil.which("k6") or not shutil.which("ssh"):
        parser.error("External client requires k6 and OpenSSH")
    if not re.match(r"^k6 v1\.0\.0\b", subprocess.check_output(["k6", "version"], text=True)):
        parser.error("Use the bundled, checksum-verified k6 1.0.0 for comparable evidence")
    config = json.loads(args.config.read_text())
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", config["ssh_host"]):
        parser.error("Use a configured SSH host alias")
    if not config.get("expected_host"):
        parser.error("expected_host is required")
    if not config["remote_root"].startswith("/"):
        parser.error("remote_root must be absolute")
    args.output.mkdir(parents=True, exist_ok=True)
    specifications = matrix(args.suite)
    if args.select:
        profile, count, layout = args.select.split(":")
        if layout not in {"shared", "dedicated"}:
            parser.error("Layout must be shared or dedicated")
        specifications = [
            s
            for s in specifications
            if s["profile"] == profile
            and s["apps"] == int(count)
            and s["shared"] == (layout == "shared")
        ]
        if not specifications:
            parser.error("Selection not in requested suite")
    # One run per fresh boot. Reinvoke after Owner reboots the dedicated target.
    if args.smoke:
        args.output = args.output / "smoke"
        args.output.mkdir(exist_ok=True)
    existing = [json.loads(p.read_text()) for p in args.output.glob("*/result.json")]
    for spec in specifications:
        for iteration in range(1, 2 if args.smoke else 6):
            previous = [
                r for r in existing if r.get("spec") == spec and r.get("iteration") == iteration
            ]
            if previous:
                continue
            print(f"Starting {spec} repetition {iteration}", flush=True)
            result = one(config, spec, iteration, args.output.resolve(), args.smoke)
            print(
                json.dumps(
                    {
                        "status": result["status"],
                        "run_id": result["run_id"],
                        "next": "Reboot dedicated target before invoking the next run. Aggregate with tools.certify.report.",
                    }
                ),
                flush=True,
            )
            raise SystemExit(0 if result["status"] == "PASS" else 1)
    print("All requested runs have records. Recompute final results with tools.certify.report.")


if __name__ == "__main__":
    main()
