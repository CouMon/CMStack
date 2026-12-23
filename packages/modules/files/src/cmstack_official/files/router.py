import codecs
import hashlib
import os
import time
import uuid
from typing import Annotated
from urllib.parse import quote

import anyio
from cmstack.auth.dependencies import DB, identity
from cmstack.auth.permissions import allowed_permissions, require_permission
from cmstack.errors import reject
from cmstack.events import emit
from cmstack.module_support import Page, Record, owned_listing, owned_page
from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from .models import FileEntry
from .storage import StagedUpload, Storage, configured_storage, safe_name

router = APIRouter(prefix="/api/v1/automation/files", tags=["files"])
Reader = Annotated[tuple, require_permission("files.read")]
Writer = Annotated[tuple, require_permission("files.write")]
ALLOWED = {"text/plain", "text/csv", "application/pdf", "image/png", "image/jpeg"}


class FileOut(Record):
    id: str
    name: str
    media_type: str
    size: int
    sha256: str
    created_at: int


def authenticate_upload(request):
    with request.app.state.sessions() as db:
        who = identity(request, db)
        if "files.write" not in allowed_permissions(request, db, who[0]):
            reject(403, "permission_denied", "File write permission required")
        return who[0].id


async def upload_identity(request: Request):
    # A slow client must not hold a pooled connection throughout its upload.
    async with request.app.state.db_slots:
        return await anyio.to_thread.run_sync(authenticate_upload, request)


upload_identity.cmstack_permission = "files.write"
Uploader = Annotated[str, Depends(upload_identity)]


def owned(db, file_id, owner_id):
    row = db.scalar(select(FileEntry).where(
        FileEntry.id == file_id, FileEntry.owner_id == owner_id
    ))
    if row is None:
        reject(404, "not_found", "File not found")
    return row


def request_storage(request: Request) -> Storage:
    storage = getattr(request.app.state, "files_storage", None)
    return configured_storage() if storage is None else storage


def publish(request, storage: Storage, staged: StagedUpload, owner_id, name, media_type, size, digest):
    with storage.lock(), request.app.state.sessions() as db:
        who = identity(request, db)
        if who[0].id != owner_id or "files.write" not in allowed_permissions(request, db, who[0]):
            reject(403, "permission_denied", "File write permission changed during upload")
        created = staged.publish(digest)
        try:
            row = FileEntry(id=str(uuid.uuid4()), owner_id=owner_id, name=name,
                            media_type=media_type, size=size, sha256=digest,
                            created_at=int(time.time() * 1000))
            db.add(row)
            emit(request, db, who[0], "files.upload", row.id, {"size": size})
            db.commit()
            return FileOut.model_validate(row)
        except BaseException:
            db.rollback()
            # A failed commit leaves no metadata. Keep shared content if already referenced.
            if created and not db.scalar(select(FileEntry.id).where(FileEntry.sha256 == digest).limit(1)):
                storage.delete(digest)
            raise


@router.post("/upload", response_model=FileOut, status_code=201, operation_id="files_upload",
             openapi_extra={"requestBody": {"required": True, "content": {
                 kind: {"schema": {"type": "string", "format": "binary"}} for kind in ALLOWED
             }}})
async def upload(request: Request, owner_id: Uploader,
                 x_filename: str = Header(min_length=1, max_length=180)):
    try:
        name = safe_name(x_filename)
    except ValueError:
        reject(422, "invalid_filename", "Filename contains prohibited characters")
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type not in ALLOWED:
        reject(415, "unsupported_type", "File type is not allowed")
    maximum = min(10485760, int(os.environ.get("CM_FILES_MAX_BYTES", "10485760")))
    if maximum < 1:
        reject(503, "storage_configuration", "File size limit is invalid")
    storage = await anyio.to_thread.run_sync(request_storage, request)
    total, prefix, digest = 0, b"", hashlib.sha256()
    decoder = codecs.getincrementaldecoder("utf-8")() if media_type.startswith("text/") else None
    staged = await anyio.to_thread.run_sync(storage.stage)
    try:
        async for chunk in request.stream():
            total += len(chunk)
            if total > maximum:
                reject(413, "file_too_large", "File exceeds configured size limit")
            prefix = (prefix + chunk[:16])[:16]
            if decoder:
                try:
                    decoder.decode(chunk)
                    if b"\x00" in chunk:
                        raise UnicodeError("NUL in text")
                except UnicodeError:
                    reject(415, "invalid_content", "Text must be UTF-8 without NUL bytes")
            digest.update(chunk)
            if chunk:
                await anyio.to_thread.run_sync(staged.write, chunk)
        if decoder:
            try:
                decoder.decode(b"", final=True)
            except UnicodeError:
                reject(415, "invalid_content", "Incomplete UTF-8 text")
        signatures = {"application/pdf": b"%PDF-", "image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff"}
        if media_type in signatures and not prefix.startswith(signatures[media_type]):
            reject(415, "invalid_content", "Content signature does not match file type")
        await anyio.to_thread.run_sync(staged.finish)
        async with request.app.state.db_slots:
            return await anyio.to_thread.run_sync(
                publish, request, storage, staged, owner_id, name, media_type, total, digest.hexdigest()
            )
    finally:
        with anyio.CancelScope(shield=True):
            await anyio.to_thread.run_sync(staged.close)


FILES_LISTING = owned_listing(FileEntry, FileOut, FileEntry.__table__.c.owner_id)


@router.get("", response_model=Page[FileOut], operation_id="files_list")
def files(db: DB, who: Reader, limit: int = Query(20, ge=1, le=100),
          offset: int = Query(0, ge=0, le=100000)):
    return owned_page(db, FILES_LISTING, FileOut, who[0].id, limit, offset)


@router.get("/{file_id}", response_model=FileOut, operation_id="files_metadata")
def metadata(file_id: str, db: DB, who: Reader):
    return owned(db, file_id, who[0].id)


def open_download(request, file_id):
    with request.app.state.sessions() as db:
        user, _ = identity(request, db)
        if "files.read" not in allowed_permissions(request, db, user):
            reject(403, "permission_denied", "File read permission required")
        row = owned(db, file_id, user.id)
        try:
            content = request_storage(request).open(row.sha256)
        except FileNotFoundError:
            reject(503, "blob_missing", "File content requires recovery")
        return content, row.size, row.name, row.sha256


async def download_identity(request: Request, file_id: str):
    async with request.app.state.db_slots:
        return await anyio.to_thread.run_sync(open_download, request, file_id)


download_identity.cmstack_permission = "files.read"
Download = Annotated[tuple, Depends(download_identity)]


@router.get("/{file_id}/download", operation_id="files_download",
            response_class=StreamingResponse,
            responses={200: {"content": {"application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}
            }}}})
def download(file_id: str, opened: Download):
    # The authentication transaction and pool slot are released before streaming.
    content, size, name, digest = opened

    def chunks():
        try:
            while chunk := content.read(65536):
                yield chunk
        finally:
            content.close()

    return StreamingResponse(chunks(), media_type="application/octet-stream", headers={
        "Content-Length": str(size),
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name, safe=""),
        "X-Content-SHA256": digest,
    })


@router.delete("/{file_id}", status_code=204, operation_id="files_delete")
def delete_file(file_id: str, request: Request, db: DB, who: Writer):
    storage = request_storage(request)
    # Release the authentication read transaction before waiting on the file lock.
    actor_id = who[0].id
    db.rollback()
    with storage.lock():
        current, _ = identity(request, db)
        if "files.write" not in allowed_permissions(request, db, current):
            reject(403, "permission_denied", "File write permission required")
        row = owned(db, file_id, actor_id)
        digest = row.sha256
        db.delete(row)
        emit(request, db, current, "files.delete", file_id)
        db.commit()
        if not db.scalar(select(FileEntry.id).where(FileEntry.sha256 == digest).limit(1)):
            try:
                storage.delete(digest)
            except PermissionError:
                # Windows may retain a currently downloaded blob; explicit GC removes it later.
                pass
