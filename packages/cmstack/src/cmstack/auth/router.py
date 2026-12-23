import secrets
import threading
import time
from collections import OrderedDict

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Request, Response
from sqlalchemy import delete, select, update

from cmstack.errors import reject
from cmstack.events import emit

from .dependencies import DB, Identity, digest
from .models import LoginSession, User
from .schemas import LoginIn, SessionOut, UserOut

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
hash_slots = threading.BoundedSemaphore(2)
dummy_hash = hasher.hash(secrets.token_urlsafe(32))


class LoginLimiter:
    """Bounded per-process IP limiter; shared infrastructure also enforces limits."""

    def __init__(self):
        self.entries = OrderedDict()
        self.lock = threading.Lock()

    def allow(self, address):
        now = time.monotonic()
        with self.lock:
            start, count = self.entries.pop(address, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            self.entries[address] = (start, count + 1)
            while len(self.entries) > 4096:
                self.entries.popitem(last=False)
            return count < 20


@router.post("/login", response_model=SessionOut, operation_id="auth_login")
def login(body: LoginIn, request: Request, response: Response, db: DB):
    if not request.app.state.login_limiter.allow(
        request.client.host if request.client else "local"
    ):
        reject(429, "rate_limited", "Too many sign-in attempts")
    if not hash_slots.acquire(blocking=False):
        reject(429, "auth_busy", "Please retry shortly")
    try:
        user = db.scalar(select(User).where(User.username == body.username.lower()))
        now = int(time.time())
        try:
            valid = hasher.verify(user.password_hash if user else dummy_hash, body.password)
        except VerificationError:
            valid = False
        if not user or not valid or user.disabled or user.locked_until > now:
            if user:
                # Atomic counter prevents concurrent attempts losing updates.
                db.execute(
                    update(User)
                    .where(User.id == user.id)
                    .values(failed_logins=User.failed_logins + 1)
                )
                db.flush()
                db.refresh(user)
                if user.failed_logins >= 5:
                    user.locked_until = max(user.locked_until, now + 60)
                db.commit()
            reject(401, "invalid_credentials", "Invalid username or password")
        user.failed_logins = 0
        user.locked_until = 0
        if hasher.check_needs_rehash(user.password_hash):
            user.password_hash = hasher.hash(body.password)
        # Rotation and bounded session lifetime; no per-request last-seen write.
        old = request.cookies.get(request.app.state.cookie_name)
        if old:
            db.execute(delete(LoginSession).where(LoginSession.token_hash == digest(old)))
        db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        db.add(
            LoginSession(
                token_hash=digest(token),
                user_id=user.id,
                csrf=csrf,
                expires_at=now + request.app.state.settings.session_seconds,
            )
        )
        emit(request, db, user, "auth.login", user.id)
        db.commit()
        response.set_cookie(
            request.app.state.cookie_name,
            token,
            httponly=True,
            secure=request.app.state.settings.production,
            samesite="lax",
            max_age=request.app.state.settings.session_seconds,
            path="/",
        )
        return SessionOut(user=UserOut.model_validate(user), csrf_token=csrf)
    finally:
        hash_slots.release()


@router.get("/session", response_model=SessionOut, operation_id="auth_session")
def current_session(who: Identity):
    user, session = who
    return SessionOut(user=UserOut.model_validate(user), csrf_token=session.csrf)


@router.post("/logout", status_code=204, operation_id="auth_logout")
def logout(request: Request, response: Response, db: DB, who: Identity):
    db.delete(who[1])
    emit(request, db, who[0], "auth.logout", who[0].id)
    db.commit()
    response.delete_cookie(
        request.app.state.cookie_name,
        path="/",
        secure=request.app.state.settings.production,
        httponly=True,
        samesite="lax",
    )
