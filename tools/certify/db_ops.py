"""One-shot database setup/proofs; run via the profile runtime, not a resident service."""

import hashlib
import json
import sys
import time
from pathlib import Path

from cmstack.config import Settings
from cmstack.database import make_engine
from sqlalchemy import text
from sqlalchemy.exc import OperationalError


def main():
    action, config_path = sys.argv[1:3]
    config = json.loads(Path(config_path).read_text())
    if action == "provision":
        import psycopg
        from psycopg import sql

        for attempt in range(150):
            try:
                connection = psycopg.connect(**config["admin"], autocommit=True, connect_timeout=2)
                break
            except psycopg.OperationalError:
                if attempt == 149:
                    raise RuntimeError("PostgreSQL readiness timeout") from None
                time.sleep(0.2)
        with connection as db:
            if db.info.server_version // 10000 != 18:
                raise RuntimeError("Certification baseline requires PostgreSQL 18")
            for item in config["applications"]:
                db.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(item["role"]), sql.Literal(item["password"])
                    )
                )
                db.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(item["database"]), sql.Identifier(item["role"])
                    )
                )
                db.execute(
                    sql.SQL("REVOKE CONNECT,TEMP ON DATABASE {} FROM PUBLIC").format(
                        sql.Identifier(item["database"])
                    )
                )
                db.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(item["database"]), sql.Identifier(item["role"])
                    )
                )
            durability = {
                name: db.execute("SHOW " + name).fetchone()[0]
                for name in ("fsync", "synchronous_commit", "full_page_writes")
            }
            if any(value != "on" for value in durability.values()):
                raise RuntimeError("PostgreSQL durability not enabled")
            print(
                json.dumps({"postgres_version": db.info.server_version, "durability": durability})
            )
        return
    results = []
    for app in config["applications"]:
        engine = make_engine(Settings(database_url=app["url"], sqlite_journal="WAL", pool_size=1))
        for attempt in range(150):
            try:
                connection = engine.connect()
                break
            except OperationalError:
                if attempt == 149:
                    raise RuntimeError("Database proof connection timeout") from None
                time.sleep(0.2)
        with connection as db:
            counts = {
                name: db.scalar(text("select count(*) from " + table))
                for name, table in (("users", "auth_users"), ("items", "items"))
            }
            if counts != {"users": 100, "items": 10000}:
                raise RuntimeError(f"Fixture changed: {counts}")
            if engine.dialect.name == "sqlite":
                durability = {
                    name: db.scalar(text("PRAGMA " + name))
                    for name in ("journal_mode", "synchronous", "foreign_keys")
                }
                if durability != {"journal_mode": "wal", "synchronous": 2, "foreign_keys": 1}:
                    raise RuntimeError("SQLite durability mismatch")
                if db.scalar(text("PRAGMA integrity_check")) != "ok":
                    raise RuntimeError("SQLite integrity check failed")
            else:
                durability = {
                    name: db.scalar(text("SHOW " + name))
                    for name in ("fsync", "synchronous_commit", "full_page_writes")
                }
                if any(value != "on" for value in durability.values()):
                    raise RuntimeError("PostgreSQL durability mismatch")
                identity = db.execute(
                    text(
                        "select rolsuper,rolcreatedb,rolcreaterole from pg_roles where rolname=current_user"
                    )
                ).one()
                if any(identity):
                    raise RuntimeError("Application role has excessive privileges")
            # Verify physical data remains readable, including after sustained writes.
            bad = db.scalar(
                text("select count(*) from items where version < 1 or length(description) <> 1024")
            )
            if bad:
                raise RuntimeError("Data invariants failed")
            content_hash = hashlib.sha256()
            for record in db.execute(
                text("select id,owner_id,title,description,status,version from items order by id")
            ):
                content_hash.update(json.dumps(list(record), separators=(",", ":")).encode())
            results.append(
                {
                    "app": app["id"],
                    "counts": counts,
                    "durability": durability,
                    "schema": db.scalar(text("select version_num from alembic_version")),
                    "items_sha256": content_hash.hexdigest(),
                }
            )
        engine.dispose()
    print(json.dumps({"status": "PASS", "applications": results}))


if __name__ == "__main__":
    main()
