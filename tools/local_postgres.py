"""Workspace-only PostgreSQL for Windows tests; no services, Docker, or WSL."""

import argparse
import ctypes
import hashlib
import json
import os
import secrets
import subprocess
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
BIN = TOOLS / "pgsql/bin"
DATA = TOOLS / "pgdata"
CREDS = ROOT / ".local/postgres.json"
URL = "https://get.enterprisedb.com/postgresql/postgresql-18.7-1-windows-x64-binaries.zip"


def run(args, **kwargs):
    # Avoid inherited anonymous pipe handles keeping pg_ctl capture alive.
    log_path = TOOLS / "provision.log"
    with log_path.open("ab") as log:
        result = subprocess.run(
            [str(a) for a in args],
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdout=log,
            stderr=subprocess.STDOUT,
            **kwargs,
        )
    if result.returncode:
        raise RuntimeError(f"PostgreSQL command failed ({result.returncode}); inspect {log_path}")
    return result


def ascii_workspace():
    """Map an unused drive to THIS workspace; avoid EDB initdb's non-ASCII path bug."""
    alias_file = ROOT / ".local/postgres-drive.json"
    if alias_file.exists():
        drive = json.loads(alias_file.read_text())["drive"]
        if (Path(drive + "/") / "cmstack.toml").exists() and os.path.samefile(
            Path(drive + "/"), ROOT
        ):
            return Path(drive + "/")
    used = ctypes.windll.kernel32.GetLogicalDrives()
    for letter in "ZYXWVUTSRQ":
        if used & (1 << (ord(letter) - ord("A"))):
            continue
        drive = letter + ":"
        run(["subst.exe", drive, ROOT])
        alias_file.write_text(json.dumps({"drive": drive, "target": str(ROOT)}))
        print(f"Workspace-only path alias: {drive}", flush=True)
        return Path(drive + "/")
    raise RuntimeError("No unused drive letter for PostgreSQL's ASCII workspace alias")


def main():
    global BIN, DATA
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop"])
    args = parser.parse_args()
    if os.name != "nt":
        raise SystemExit("Use native PostgreSQL on Linux/macOS")
    TOOLS.mkdir(exist_ok=True)
    CREDS.parent.mkdir(exist_ok=True)
    alias_root = ascii_workspace()
    BIN = alias_root / ".tools/pgsql/bin"
    DATA = alias_root / ".tools/pgdata"
    if args.action == "stop":
        run([BIN / "pg_ctl.exe", "-D", DATA, "stop", "-m", "fast"])
        alias_file = ROOT / ".local/postgres-drive.json"
        if alias_file.exists():
            drive = json.loads(alias_file.read_text())["drive"]
            run(["subst.exe", drive, "/D"])
            alias_file.unlink()
        return
    if not (BIN / "postgres.exe").exists():
        archive = TOOLS / "postgres-windows.zip"
        if not archive.exists():
            print("Downloading official EDB PostgreSQL binaries...", flush=True)
            with (
                urllib.request.urlopen(URL, timeout=120) as response,
                archive.with_suffix(".part").open("wb") as out,
            ):
                while block := response.read(1024 * 1024):
                    out.write(block)
            archive.with_suffix(".part").replace(archive)
        with archive.open("rb") as source:
            checksum = hashlib.file_digest(source, "sha256").hexdigest()
        (TOOLS / "postgres-source.json").write_text(
            json.dumps({"url": URL, "sha256": checksum}), encoding="utf-8"
        )
        with zipfile.ZipFile(archive) as zipped:
            for name in zipped.namelist():
                if name.startswith(("pgsql/bin/", "pgsql/lib/", "pgsql/share/")):
                    if not (TOOLS / name).resolve().is_relative_to(TOOLS.resolve()):
                        raise ValueError("Unsafe archive entry")
                    zipped.extract(name, TOOLS)
    if not CREDS.exists():
        CREDS.write_text(
            json.dumps({"password": secrets.token_urlsafe(24), "port": 55432}), encoding="utf-8"
        )
    creds = json.loads(CREDS.read_text(encoding="utf-8"))
    if "app_password" not in creds:
        creds["app_password"] = secrets.token_urlsafe(24)
        CREDS.write_text(json.dumps(creds), encoding="utf-8")
    pwfile = alias_root / ".tools/pg-password.tmp"
    if not (DATA / "PG_VERSION").exists():
        pwfile.write_text(creds["password"], encoding="utf-8")
        try:
            run(
                [
                    BIN / "initdb.exe",
                    "-D",
                    DATA,
                    "-U",
                    "cmstack",
                    "--encoding=UTF8",
                    "--locale=C",
                    "--auth=scram-sha-256",
                    "--pwfile",
                    pwfile,
                ]
            )
        finally:
            pwfile.unlink(missing_ok=True)
    status = subprocess.run(
        [str(BIN / "pg_ctl.exe"), "-D", str(DATA), "status"],
        stdout=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    )
    if status.returncode:
        run(
            [
                BIN / "pg_ctl.exe",
                "-D",
                DATA,
                "-l",
                alias_root / ".tools/postgres.log",
                "-o",
                f"-h 127.0.0.1 -p {creds['port']} -c shared_buffers=32MB -c max_connections=20 -c work_mem=2MB",
                "start",
                "-w",
            ]
        )
    import psycopg
    from psycopg import sql

    with psycopg.connect(
        host="127.0.0.1",
        port=creds["port"],
        user="cmstack",
        password=creds["password"],
        dbname="postgres",
        autocommit=True,
    ) as conn:
        if not conn.execute("select 1 from pg_roles where rolname='cmstack_app'").fetchone():
            conn.execute(
                sql.SQL("CREATE ROLE cmstack_app LOGIN PASSWORD {}").format(
                    sql.Literal(creds["app_password"])
                )
            )
        for name in ("cmstack_reference", "cmstack_test", "cmstack_benchmark"):
            if not conn.execute("select 1 from pg_database where datname=%s", (name,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        conn.execute("ALTER DATABASE cmstack_reference OWNER TO cmstack_app")
        conn.execute("REVOKE CONNECT,TEMP ON DATABASE cmstack_reference FROM PUBLIC")
        conn.execute("GRANT CONNECT ON DATABASE cmstack_reference TO cmstack_app")
        conn.execute("ALTER DATABASE cmstack_benchmark OWNER TO cmstack_app")
        conn.execute("REVOKE CONNECT,TEMP ON DATABASE cmstack_benchmark FROM PUBLIC")
        conn.execute("GRANT CONNECT ON DATABASE cmstack_benchmark TO cmstack_app")
    print("Local PostgreSQL ready on 127.0.0.1:55432; credentials: .local/postgres.json")


if __name__ == "__main__":
    main()
