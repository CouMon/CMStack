"""Offline CLI backup/restore helpers, using database-native tooling."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from pathlib import Path

from sqlalchemy.engine import make_url


def postgres_environment(url):
    parsed = make_url(url)
    return {
        **os.environ,
        "PGHOST": parsed.host or "127.0.0.1",
        "PGPORT": str(parsed.port or 5432),
        "PGUSER": parsed.username or "",
        "PGPASSWORD": parsed.password or "",
        "PGDATABASE": parsed.database or "",
    }


def backup_database(url, target):
    target = Path(target)
    if target.exists():
        raise ValueError("Backup destination already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    parsed = make_url(url)
    try:
        if parsed.get_backend_name() == "sqlite":
            source_path = Path(parsed.database).resolve()
            if not source_path.is_file():
                raise ValueError("Source database does not exist")
            with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(target)) as destination:
                    source.backup(destination)
                    if destination.execute("pragma integrity_check").fetchone()[0] != "ok":
                        raise ValueError("SQLite backup integrity check failed")
            # Verify restoration into an independent file, not the live database.
            with tempfile.TemporaryDirectory() as directory:
                restored = Path(directory) / "restore.db"
                shutil.copyfile(target, restored)
                with closing(sqlite3.connect(restored)) as verify:
                    if verify.execute("pragma integrity_check").fetchone()[0] != "ok":
                        raise ValueError("SQLite recovery verification failed")
            verified = True
        else:
            subprocess.run(
                ["pg_dump", "--format=custom", "--file", str(target)],
                env=postgres_environment(url),
                check=True,
            )
            # Archive readability is distinct from an actual restore drill.
            subprocess.run(
                ["pg_restore", "--list", str(target)], check=True, stdout=subprocess.DEVNULL
            )
            verified = False
        target.chmod(0o600)
        receipt = {
            "database": parsed.get_backend_name(),
            "source_identity": hashlib.sha256(url.encode()).hexdigest(),
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "restore_verified": verified,
        }
        target.with_suffix(target.suffix + ".json").write_text(json.dumps(receipt, indent=2))
        return receipt
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def verify_receipt(url, path):
    path = Path(path)
    receipt = json.loads(path.with_suffix(path.suffix + ".json").read_text())
    if (
        receipt["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest()
        or receipt["source_identity"] != hashlib.sha256(url.encode()).hexdigest()
        or not receipt["restore_verified"]
    ):
        raise ValueError("A matching backup with verified restoration is required")


def restore_database(url, archive, destination=None):
    """Restore to a new target only. Live data is never overwritten."""
    archive = Path(archive)
    parsed = make_url(url)
    receipt_path = archive.with_suffix(archive.suffix + ".json")
    receipt = json.loads(receipt_path.read_text())
    if (
        receipt["sha256"] != hashlib.sha256(archive.read_bytes()).hexdigest()
        or receipt["source_identity"] != hashlib.sha256(url.encode()).hexdigest()
    ):
        raise ValueError("Backup hash or source identity mismatch")
    if parsed.get_backend_name() == "sqlite":
        target = Path(destination or "")
        if not destination or target.exists():
            raise ValueError("Restore requires a new destination file")
        with closing(sqlite3.connect(archive.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(target)) as restored:
                source.backup(restored)
                if restored.execute("pragma integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Restored SQLite integrity check failed")
        target.chmod(0o600)
    else:
        import psycopg
        from psycopg import sql

        if not destination or destination == parsed.database:
            raise ValueError("Restore requires a new database name")
        environment = postgres_environment(url)
        with psycopg.connect(
            host=environment["PGHOST"],
            port=environment["PGPORT"],
            user=environment["PGUSER"],
            password=environment["PGPASSWORD"],
            dbname="postgres",
            autocommit=True,
        ) as connection:
            if connection.execute(
                "SELECT 1 FROM pg_database WHERE datname=%s", (destination,)
            ).fetchone():
                raise ValueError("Recovery database already exists")
            connection.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(destination))
            )
        subprocess.run(
            [
                "pg_restore",
                "--exit-on-error",
                "--no-owner",
                "--no-privileges",
                "--single-transaction",
                "--dbname",
                destination,
                str(archive),
            ],
            env=environment,
            check=True,
        )
        with psycopg.connect(
            host=environment["PGHOST"],
            port=environment["PGPORT"],
            user=environment["PGUSER"],
            password=environment["PGPASSWORD"],
            dbname=destination,
        ) as connection:
            connection.execute("SELECT 1").fetchone()
    receipt.update(restore_verified=True, recovery_destination=str(destination))
    receipt_path.write_text(json.dumps(receipt, indent=2))
    return receipt
