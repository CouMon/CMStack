"""Offline paired database/blob recovery for LocalStorage only.

The CLI uses local paths and does not consult the HTTP application's storage override.
Never overwrite an existing restore target.
"""

import hashlib
import json
import shutil
from contextlib import closing
from pathlib import Path

from cmstack.database import session_factory
from cmstack.recovery import backup_database, restore_database
from sqlalchemy import select

from .models import FileEntry
from .storage import LocalStorage, sync_directory


def verify_blob(path, digest, size):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError("Missing or invalid backup blob")
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != digest:
            raise ValueError("Backup blob hash mismatch")


def backup(engine, storage: LocalStorage, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    with storage.lock(), session_factory(engine)() as db:
        blobs = dict(db.execute(select(FileEntry.sha256, FileEntry.size).distinct()).all())
        # The storage lock excludes every file mutation until DB and blobs are captured.
        backup_database(engine.url.render_as_string(hide_password=False), destination / "database.backup")
        (destination / "blobs").mkdir(mode=0o700)
        for digest, size in blobs.items():
            with storage.open(digest) as source, (destination / "blobs" / digest).open("xb") as target:
                shutil.copyfileobj(source, target, length=65536)
                target.flush()
                __import__("os").fsync(target.fileno())
            verify_blob(destination / "blobs" / digest, digest, size)
        manifest = {"format": 1, "blobs": blobs, "metadata_count": db.query(FileEntry).count()}
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        sync_directory(destination / "blobs")
        sync_directory(destination)
    return manifest


def restore(url, archive, database_destination, storage_destination):
    archive = Path(archive)
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") != 1 or not isinstance(manifest.get("blobs"), dict):
        raise ValueError("Invalid paired backup manifest")
    target = Path(storage_destination)
    if target.exists():
        raise ValueError("Restore requires a new storage directory")
    for digest, size in manifest["blobs"].items():
        import re

        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not isinstance(size, int) or size < 0:
            raise ValueError("Invalid backup blob record")
        verify_blob(archive / "blobs" / digest, digest, size)
    storage = LocalStorage(target)
    for digest, _size in manifest["blobs"].items():
        with closing(storage.stage()) as staged, (archive / "blobs" / digest).open("rb") as source:
            shutil.copyfileobj(source, staged, length=65536)
            staged.finish()
            staged.publish(digest)
    receipt = restore_database(url, archive / "database.backup", database_destination)
    from cmstack.config import Settings
    from cmstack.database import make_engine
    from sqlalchemy.engine import make_url

    parsed = make_url(url)
    restored_url = (
        "sqlite:///" + Path(database_destination).resolve().as_posix()
        if parsed.get_backend_name() == "sqlite"
        else parsed.set(database=database_destination).render_as_string(hide_password=False)
    )
    engine = make_engine(Settings(database_url=restored_url, sqlite_journal="DELETE"))
    try:
        with session_factory(engine)() as db:
            rows = list(db.scalars(select(FileEntry)))
            if len(rows) != manifest["metadata_count"]:
                raise ValueError("Recovered file metadata count mismatch")
            for row in rows:
                if manifest["blobs"].get(row.sha256) != row.size:
                    raise ValueError("Recovered metadata has no matching backup blob")
                verify_blob(storage.path(row.sha256), row.sha256, row.size)
    finally:
        engine.dispose()
    return {"restore_verified": receipt["restore_verified"], "files_verified": len(rows)}


def reconcile(engine, storage: LocalStorage, delete_orphans=False):
    with storage.lock(), session_factory(engine)() as db:
        referenced = dict(db.execute(select(FileEntry.sha256, FileEntry.size).distinct()).all())
        invalid = []
        for digest, size in referenced.items():
            try:
                verify_blob(storage.path(digest), digest, size)
            except ValueError:
                invalid.append(digest)
        orphans = []
        for path in storage.blobs.iterdir():
            if path.name not in referenced:
                storage.path(path.name)  # Reject unexpected paths before unlinking anything.
                orphans.append(path.name)
        if delete_orphans and not invalid:
            for digest in orphans:
                storage.delete(digest)
        return {"invalid": invalid, "orphans": orphans,
                "removed": len(orphans) if delete_orphans and not invalid else 0}
