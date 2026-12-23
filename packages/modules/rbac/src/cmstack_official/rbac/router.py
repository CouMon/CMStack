import uuid
from typing import Annotated

from cmstack.auth.dependencies import DB, Identity
from cmstack.auth.models import User
from cmstack.auth.permissions import allowed_permissions, require_permission
from cmstack.errors import reject
from cmstack.module_support import Page, Record, commit, found, page
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Query, Request
from pydantic import Field
from sqlalchemy import delete, select

from .models import Assignment, Grant, Role

router = APIRouter(prefix="/api/v1/system/rbac", tags=["rbac"])
Reader = Annotated[tuple, require_permission("rbac.read")]
Writer = Annotated[tuple, require_permission("rbac.manage")]


class RoleIn(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True


class RoleOut(Record):
    id: str
    name: str
    enabled: bool


class Permissions(StrictModel):
    permissions: list[str] = Field(max_length=256)


class Roles(StrictModel):
    role_ids: list[uuid.UUID] = Field(max_length=32)


@router.get("/effective", response_model=Permissions, operation_id="rbac_effective")
def effective(request: Request, db: DB, who: Identity):
    return Permissions(permissions=sorted(allowed_permissions(request, db, who[0])))


@router.get("/permissions", response_model=Permissions, operation_id="rbac_permissions")
def permissions(request: Request, who: Reader):
    return Permissions(permissions=sorted(request.app.state.permissions))


@router.get("/roles", response_model=Page[RoleOut], operation_id="rbac_roles")
def roles(
    db: DB,
    who: Reader,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
):
    return page(db, select(Role).order_by(Role.name), RoleOut, limit, offset)


@router.post("/roles", response_model=RoleOut, status_code=201, operation_id="rbac_create_role")
def create_role(body: RoleIn, request: Request, db: DB, who: Writer):
    role = Role(id=str(uuid.uuid4()), **body.model_dump())
    db.add(role)
    commit(request, db, who[0], "rbac.create_role", role.id, {"name": body.name})
    return role


@router.patch("/roles/{role_id}", response_model=RoleOut, operation_id="rbac_update_role")
def update_role(role_id: uuid.UUID, body: RoleIn, request: Request, db: DB, who: Writer):
    role = found(db, Role, role_id)
    role.name, role.enabled = body.name, body.enabled
    commit(request, db, who[0], "rbac.update_role", role.id, {"enabled": body.enabled})
    return role


@router.get(
    "/roles/{role_id}/permissions", response_model=Permissions, operation_id="rbac_role_permissions"
)
def role_permissions(role_id: uuid.UUID, db: DB, who: Reader):
    found(db, Role, role_id)
    return Permissions(
        permissions=list(
            db.scalars(
                select(Grant.permission)
                .where(Grant.role_id == str(role_id))
                .order_by(Grant.permission)
            )
        )
    )


@router.put(
    "/roles/{role_id}/permissions",
    response_model=Permissions,
    operation_id="rbac_assign_permissions",
)
def assign_permissions(
    role_id: uuid.UUID, body: Permissions, request: Request, db: DB, who: Writer
):
    found(db, Role, role_id)
    values = set(body.permissions)
    if values - set(request.app.state.permissions):
        reject(422, "unknown_permission", "Permissions must be registered by enabled modules")
    db.execute(delete(Grant).where(Grant.role_id == str(role_id)))
    db.add_all(Grant(role_id=str(role_id), permission=p) for p in sorted(values))
    commit(request, db, who[0], "rbac.assign_permissions", role_id, {"permissions": sorted(values)})
    return Permissions(permissions=sorted(values))


@router.get("/users/{user_id}/roles", response_model=Roles, operation_id="rbac_user_roles")
def user_roles(user_id: uuid.UUID, db: DB, who: Reader):
    found(db, User, user_id)
    return Roles(
        role_ids=list(
            db.scalars(select(Assignment.role_id).where(Assignment.user_id == str(user_id)))
        )
    )


@router.put("/users/{user_id}/roles", response_model=Roles, operation_id="rbac_assign_roles")
def assign_roles(user_id: uuid.UUID, body: Roles, request: Request, db: DB, who: Writer):
    user = found(db, User, user_id)
    if user.role == "admin":
        reject(403, "protected_account", "Bootstrap administrators do not use role assignments")
    ids = {str(x) for x in body.role_ids}
    existing = set(db.scalars(select(Role.id).where(Role.id.in_(ids))))
    if existing != ids:
        reject(422, "unknown_role", "Role does not exist")
    db.execute(delete(Assignment).where(Assignment.user_id == user.id))
    db.add_all(Assignment(user_id=user.id, role_id=x) for x in sorted(ids))
    commit(request, db, who[0], "rbac.assign_roles", user.id, {"role_ids": sorted(ids)})
    return Roles(role_ids=sorted(ids))
