"""Immutable content-addressed blobs; a crash may leave an orphan, never a partial blob."""

import hashlib
import os
import re
import stat
import tempfile
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Protocol


class BlobReader(Protocol):
    def read(self, size: int, /) -> bytes: ...
    def close(self) -> None: ...


class StagedUpload(Protocol):
    """Write complete chunks or raise. Finish durably before acquiring the storage lock.

    Publish atomically under the lock, returning True only for a newly created blob.
    Close always releases staging resources, including after failure or publication.
    """

    def write(self, chunk: bytes) -> None: ...
    def finish(self) -> None: ...
    def publish(self, digest: str) -> bool: ...
    def close(self) -> None: ...


class Storage(Protocol):
    """Synchronous HTTP backend, injectable as app.state.files_storage.

    The lock must serialize mutations across all workers sharing this store.
    Missing blobs raise FileNotFoundError on open and are safe to delete.
    """

    def lock(self) -> AbstractContextManager[None]: ...
    def stage(self) -> StagedUpload: ...
    def open(self, digest: str) -> BlobReader: ...
    def delete(self, digest: str) -> None: ...


def sync_directory(path):
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def safe_name(name):
    if (not name or len(name) > 180 or name in {".", ".."}
            or any(c in name for c in '/\\:\x00') or any(ord(c) < 32 for c in name)):
        raise ValueError("Invalid filename")
    return name


class _LocalUpload:
    def __init__(self, storage):
        self.storage = storage
        descriptor, name = tempfile.mkstemp(prefix="upload-", dir=storage.temporary)
        self.path = Path(name)
        self.output = os.fdopen(descriptor, "wb")

    def write(self, chunk: bytes) -> None:
        self.output.write(chunk)

    def finish(self) -> None:
        self.output.flush()
        os.fsync(self.output.fileno())
        self.output.close()

    def publish(self, digest: str) -> bool:
        if not self.output.closed or self.path.is_symlink():
            raise ValueError("Invalid staged upload")
        # Atomic hard-link publication never overwrites an existing digest blob.
        try:
            os.link(self.path, self.storage.path(digest))
            sync_directory(self.storage.blobs)
            return True
        except FileExistsError:
            with self.storage.open(digest) as content:
                if hashlib.file_digest(content, "sha256").hexdigest() != digest:
                    raise ValueError("Existing blob integrity mismatch") from None
            return False

    def close(self) -> None:
        try:
            self.output.close()
        finally:
            self.path.unlink(missing_ok=True)


class LocalStorage:
    def __init__(self, root):
        self.root = Path(root).absolute()
        for ancestor in [self.root, *self.root.parents]:
            if ancestor.is_symlink():
                raise ValueError("Storage cannot traverse symbolic links")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.blobs = self.root / "blobs"
        self.temporary = self.root / "temporary"
        for folder in [self.blobs, self.temporary]:
            if folder.is_symlink():
                raise ValueError("Storage directory cannot be a symbolic link")
            folder.mkdir(exist_ok=True, mode=0o700)

    def path(self, digest):
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Invalid content hash")
        path = self.blobs / digest
        if path.is_symlink():
            raise ValueError("Blob cannot be a symbolic link")
        return path

    def stage(self) -> StagedUpload:
        return _LocalUpload(self)

    def open(self, digest):
        descriptor = os.open(self.path(digest), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            os.close(descriptor)
            raise ValueError("Blob must be a regular file")
        return os.fdopen(descriptor, "rb")

    def delete(self, digest):
        self.path(digest).unlink(missing_ok=True)
        sync_directory(self.blobs)

    @contextmanager
    def lock(self):
        """Cross-process local lock serializes publish/delete/backup metadata transitions."""
        path = self.root / "storage.lock"
        descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(descriptor, "r+b") as file:
            if os.name == "nt":
                import msvcrt

                if os.fstat(file.fileno()).st_size == 0:
                    file.write(b"0")
                    file.flush()
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(file, fcntl.LOCK_UN)


def configured_storage() -> LocalStorage:
    return LocalStorage(os.environ.get("CM_FILES_ROOT", ".local/files"))
