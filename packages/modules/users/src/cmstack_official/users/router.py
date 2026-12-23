import uuid
from typing import Annotated

from cmstack.auth.dependencies import DB
from cmstack.auth.models import LoginSession, User
from cmstack.auth.permissions import require_permission
from cmstack.auth.router import hash_slots, hasher
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, found
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from .models import Profile

router = APIRouter(prefix="/api/v1/system/users", tags=["users"])
Reader = Annotated[tuple, require_permission("users.read")]
Writer = Annotated[tuple, require_permission("users.write")]


class UserCreate(StrictModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    display_name: str = Field(default="", max_length=100)
    password: str = Field(min_length=12, max_length=128)


class UserUpdate(StrictModel):
    username: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    display_name: str = Field(max_length=100)
    disabled: bool


class PasswordReset(StrictModel):
    password: str = Field(min_length=12, max_length=128)


class ManagedUser(Record):
    id: str
    username: str
    display_name: str
    disabled: bool
    bootstrap_admin: bool


def output(user, profile=None):
    return ManagedUser(
        id=user.id,
        username=user.username,
        display_name=profile.display_name if profile else "",
        disabled=bool(user.disabled),
        bootstrap_admin=user.role == "admin",
    )


def mutable_user(db, user_id, actor):
    user = found(db, User, user_id)
    # Bootstrap authority is deliberately managed by the offline account CLI.
    if user.role == "admin":
        reject(
            403, "protected_account", "Bootstrap administrators require offline account management"
        )
    if user.id == actor.id:
        reject(403, "self_management", "Use another administrator to change your account")
    return user


def password_hash(password):
    if not hash_slots.acquire(blocking=False):
        reject(429, "auth_busy", "Password operation busy; retry shortly")
    try:
        return hasher.hash(password)
    finally:
        hash_slots.release()


@router.get("", response_model=Page[ManagedUser], operation_id="users_list")
def list_users(
    db: DB,
    who: Reader,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    rows = db.execute(
        select(User, Profile)
        .outerjoin(Profile, Profile.user_id == User.id)
        .order_by(User.username)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return Page[ManagedUser](
        items=[output(*row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.post("", response_model=ManagedUser, status_code=201, operation_id="users_create")
def create_user(body: UserCreate, request: Request, db: DB, who: Writer):
    user = User(
        id=str(uuid.uuid4()),
        username=body.username.lower(),
        password_hash=password_hash(body.password),
        role="user",
        disabled=0,
    )
    profile = Profile(user_id=user.id, display_name=body.display_name)
    db.add(user)
    # No ORM relationship is needed; flush parent before foreign-key child.
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        reject(409, "conflict", "Username already exists")
    db.add(profile)
    commit(request, db, who[0], "users.create", user.id, {"username": user.username})
    return output(user, profile)


@router.patch("/{user_id}", response_model=ManagedUser, operation_id="users_update")
def update_user(user_id: uuid.UUID, body: UserUpdate, request: Request, db: DB, who: Writer):
    user = mutable_user(db, user_id, who[0])
    profile = db.get(Profile, user.id)
    if body.disabled:
        db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    # Query before mutating: uniqueness errors belong to the atomic commit below.
    user.username = body.username.lower()
    user.disabled = int(body.disabled)
    if profile is None:
        profile = Profile(user_id=user.id)
        db.add(profile)
    profile.display_name = body.display_name
    commit(request, db, who[0], "users.update", user.id, {"disabled": body.disabled})
    return output(user, profile)


@router.post("/{user_id}/reset-password", status_code=204, operation_id="users_reset_password")
def reset_password(user_id: uuid.UUID, body: PasswordReset, request: Request, db: DB, who: Writer):
    user = mutable_user(db, user_id, who[0])
    user.password_hash = password_hash(body.password)
    user.failed_logins = 0
    user.locked_until = 0
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    commit(request, db, who[0], "users.reset_password", user.id)


@router.post("/{user_id}/revoke-sessions", status_code=204, operation_id="users_revoke_sessions")
def revoke_sessions(user_id: uuid.UUID, request: Request, db: DB, who: Writer):
    user = mutable_user(db, user_id, who[0])
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id))
    commit(request, db, who[0], "users.revoke_sessions", user.id)
