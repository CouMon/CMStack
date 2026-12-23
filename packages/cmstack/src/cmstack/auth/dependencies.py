import hashlib
import secrets
import time
from typing import Annotated

import anyio
from fastapi import Depends, Request
from sqlalchemy import bindparam, select
from sqlalchemy.orm import Session

from cmstack.errors import reject

from .models import LoginSession, User

SESSION_IDENTITY = (
    select(LoginSession, User)
    .join(User, User.id == LoginSession.user_id)
    .where(LoginSession.token_hash == bindparam("token_hash"))
)


async def db_session(request: Request):
    # Wait without occupying worker threads that active requests need to finish.
    # Hold the slot through cancellation-safe rollback and connection return.
    async with request.app.state.db_slots:
        # Session construction is lazy. Only close can do blocking I/O here.
        session = request.app.state.sessions()
        try:
            yield session
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(
                    session.close, limiter=request.app.state.db_cleanup
                )


DB = Annotated[Session, Depends(db_session)]


def digest(token: str):
    return hashlib.sha256(token.encode()).hexdigest()


def identity(request: Request, db: DB):
    token = request.cookies.get(request.app.state.cookie_name, "")
    if not token or len(token) > 256:
        reject(401, "unauthenticated", "Sign in required")
    # Fetch the revocable session and current account in one database round trip.
    # No identity cache: revocation and account disablement apply on every request.
    row = db.execute(SESSION_IDENTITY, {"token_hash": digest(token)}).one_or_none()
    if not row or row[0].expires_at <= int(time.time()):
        reject(401, "unauthenticated", "Session expired or invalid")
    session, user = row
    if user.disabled:
        reject(401, "unauthenticated", "Account unavailable")
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if not secrets.compare_digest(request.headers.get("x-csrf-token", ""), session.csrf):
            reject(403, "csrf_rejected", "Invalid CSRF token")
    return user, session


Identity = Annotated[tuple[User, LoginSession], Depends(identity)]
