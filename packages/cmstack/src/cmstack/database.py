import sqlite3
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import Settings


class Base(DeclarativeBase):
    pass


def sqlite_wal_fixed(version=sqlite3.sqlite_version_info):
    return (
        version >= (3, 51, 3)
        or (3, 50, 7) <= version < (3, 51, 0)
        or (3, 44, 6) <= version < (3, 45, 0)
    )


def make_engine(settings: Settings):
    url = make_url(settings.database_url)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.get_backend_name() not in {"sqlite", "postgresql"}:
        raise ValueError("Only SQLite and PostgreSQL are supported")
    kwargs = dict(pool_size=settings.pool_size, max_overflow=0, pool_timeout=3)
    if url.get_backend_name() == "sqlite":
        if not url.database or url.database == ":memory:":
            raise ValueError("Use a file database, including in concurrency tests")
        Path(url.database).resolve().parent.mkdir(parents=True, exist_ok=True)
        mode = settings.sqlite_journal.upper()
        if mode not in {"WAL", "DELETE"}:
            raise ValueError("Only durable WAL or DELETE journal modes are allowed")
        if mode == "WAL" and not sqlite_wal_fixed():
            raise RuntimeError(
                "SQLite WAL requires 3.51.3+ or a documented fixed branch; use DELETE locally"
            )
        # Rollback-journal readers and writers contend for file locks. A single
        # pooled connection serializes these short transactions without reducing
        # durability. WAL keeps the requested bounded pool.
        if mode == "DELETE":
            kwargs["pool_size"] = 1
        engine = create_engine(url, connect_args={"check_same_thread": False}, **kwargs)

        @event.listens_for(engine, "connect")
        def configure(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=1000")
            cursor.execute(f"PRAGMA journal_mode={mode}")
            cursor.execute("PRAGMA synchronous=FULL")
            cursor.close()
    else:
        engine = create_engine(url, pool_pre_ping=True, **kwargs)
    return engine


def session_factory(engine):
    return sessionmaker(engine, expire_on_commit=False)
