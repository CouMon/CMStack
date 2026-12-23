"""Start/stop a local built application. Does not install operating-system services."""

import argparse
import http.client
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop", "status"])
    parser.add_argument("--profile", choices=["lite", "standard"], default="lite")
    parser.add_argument("--benchmark", action="store_true")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    os.chdir(ROOT)
    local = ROOT / ".local"
    local.mkdir(exist_ok=True)
    stem = f"bench-{args.profile}" if args.benchmark else args.profile
    statefile = local / f"{stem}-server.json"
    import psutil

    state = json.loads(statefile.read_text()) if statefile.exists() else None
    process = None
    if state:
        try:
            candidate = psutil.Process(state["pid"])
            if abs(candidate.create_time() - state["created"]) < 1:
                process = candidate
        except psutil.NoSuchProcess:
            pass
    if args.action == "stop":
        if process:
            for child in process.children(recursive=True):
                child.terminate()
            process.terminate()
            process.wait(10)
        statefile.unlink(missing_ok=True)
        print("Stopped local application")
        return
    if process:
        print(f"Running: {state['url']} (PID {state['pid']})")
        return
    if args.action == "status":
        print("Not running")
        return
    if not (ROOT / "apps/reference/web/dist/index.html").exists():
        raise SystemExit("Build first: pnpm install && pnpm sdk && pnpm build")
    env = os.environ.copy()
    port = 8000 if args.profile == "lite" else 8001
    if args.benchmark:
        port += 10000
    port = args.port or port
    with socket.socket() as probe:
        if os.name == "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise SystemExit(
                f"Port {port} is already in use; choose --port without stopping other applications"
            ) from None
    env.update(
        CM_ENV="development",
        CM_ORIGIN=f"http://127.0.0.1:{port}",
        CM_APP_ID=stem.replace("-", "_"),
        CM_SQLITE_JOURNAL="DELETE",
    )
    if args.profile == "lite":
        env["CM_DATABASE_URL"] = "sqlite:///.local/reference.db"
        if args.benchmark:
            env["CM_DATABASE_URL"] = "sqlite:///.local/benchmark.db"
    else:
        pg = json.loads((local / "postgres.json").read_text())
        env["CM_DATABASE_URL"] = (
            f"postgresql+psycopg://cmstack_app:{pg['app_password']}@127.0.0.1:{pg['port']}/cmstack_reference"
        )
        env["CM_POOL_SIZE"] = "4"
        if args.benchmark:
            env["CM_DATABASE_URL"] = env["CM_DATABASE_URL"].replace(
                "/cmstack_reference", "/cmstack_benchmark"
            )
    subprocess.run([sys.executable, "-m", "cmstack.cli", "migrate"], env=env, check=True)
    from cmstack.config import Settings
    from cmstack.database import make_engine
    from sqlalchemy import text

    settings = Settings(database_url=env["CM_DATABASE_URL"])
    engine = make_engine(settings)
    with engine.connect() as conn:
        empty = conn.scalar(text("select count(*) from auth_users")) == 0
    engine.dispose()
    credential_path = local / (
        "credentials.json" if args.profile == "lite" else "standard-credentials.json"
    )
    if args.benchmark:
        credential_path = local / f"{stem}-credentials.json"
    if empty:
        subprocess.run(
            [sys.executable, "-m", "cmstack.cli", "seed", "--credentials", str(credential_path)]
            + (["--benchmark"] if args.benchmark else []),
            env=env,
            check=True,
        )
    with (local / f"{stem}.log").open("ab") as log:
        child = subprocess.Popen(
            [sys.executable, "-m", "cmstack.cli", "serve", "--port", str(port)],
            env=env,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    state = {
        "pid": child.pid,
        "created": psutil.Process(child.pid).create_time(),
        "url": env["CM_ORIGIN"],
        "profile": args.profile,
        "benchmark": args.benchmark,
    }
    statefile.write_text(json.dumps(state))
    for _ in range(100):
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(state["url"] + "/health/ready", timeout=1) as response:
                if response.status == 200:
                    print(f"Running: {state['url']}; credentials: {credential_path}")
                    return
        except (OSError, urllib.error.URLError, http.client.HTTPException):
            if child.poll() is not None:
                raise SystemExit(f"Startup failed; inspect .local/{args.profile}.log") from None
            time.sleep(0.1)
    raise SystemExit("Startup timeout; inspect local log")


if __name__ == "__main__":
    main()
