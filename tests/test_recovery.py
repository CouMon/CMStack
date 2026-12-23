"""Exercise backup/restore against real engines; temporary targets only."""

import os
import shutil
import sqlite3
import subprocess
import uuid
from pathlib import Path

import pytest
from conftest import sign_in
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def test_backup_restore_roundtrip(client, settings, tmp_path):
    sign_in(client)
    record = client.post(
        "/api/v1/items", json={"title": "restore proof", "description": "kept"}
    ).json()
    url = make_url(settings.database_url)
    if url.get_backend_name() == "sqlite":
        destination = tmp_path / "restored.db"
        with sqlite3.connect(url.database) as source, sqlite3.connect(destination) as backup:
            source.backup(backup)
            assert backup.execute("pragma integrity_check").fetchone()[0] == "ok"
        recovered = create_engine(f"sqlite:///{destination.as_posix()}")
        try:
            with recovered.connect() as connection:
                assert (
                    connection.scalar(
                        text("select description from items where id=:id"), {"id": record["id"]}
                    )
                    == "kept"
                )
                assert (
                    connection.scalar(text("select version_num from alembic_version"))
                    == "0001_baseline"
                )
        finally:
            recovered.dispose()
    else:
        import psycopg
        from psycopg import sql

        bindir = Path(".tools/pgsql/bin")
        dump = bindir / "pg_dump.exe" if os.name == "nt" else Path(shutil.which("pg_dump") or "")
        restore = (
            bindir / "pg_restore.exe" if os.name == "nt" else Path(shutil.which("pg_restore") or "")
        )
        if not dump.is_file() or not restore.is_file():
            pytest.skip("Native PG recovery tools unavailable; recovery NOT_RUN")
        target = "cmstack_restore_test_" + uuid.uuid4().hex[:8]
        env = os.environ.copy()
        env["PGPASSWORD"] = url.password
        connection = psycopg.connect(
            host=url.host,
            port=url.port,
            user=url.username,
            password=url.password,
            dbname="postgres",
            autocommit=True,
        )
        archive = tmp_path / "backup.dump"
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target)))
        try:
            common = ["-h", url.host, "-p", str(url.port), "-U", url.username]
            subprocess.run(
                [str(dump), *common, "-d", url.database, "-Fc", "-f", str(archive)],
                env=env,
                check=True,
                timeout=30,
                capture_output=True,
            )
            subprocess.run(
                [
                    str(restore),
                    *common,
                    "-d",
                    target,
                    "--no-owner",
                    "--no-privileges",
                    "--exit-on-error",
                    "--single-transaction",
                    str(archive),
                ],
                env=env,
                check=True,
                timeout=30,
                capture_output=True,
            )
            with psycopg.connect(
                host=url.host,
                port=url.port,
                user=url.username,
                password=url.password,
                dbname=target,
            ) as restored:
                assert (
                    restored.execute(
                        "select description from items where id=%s", (record["id"],)
                    ).fetchone()[0]
                    == "kept"
                )
                assert (
                    restored.execute("select version_num from alembic_version").fetchone()[0]
                    == "0001_baseline"
                )
        finally:
            connection.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(target)))
            connection.close()
