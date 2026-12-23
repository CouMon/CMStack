from typing import Annotated

from cmstack.auth.dependencies import DB, Identity
from cmstack.auth.permissions import allowed_permissions, require_permission
from cmstack.errors import reject
from cmstack.module_support import commit
from cmstack.schemas import StrictModel
from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select

from .models import MenuOverride

router = APIRouter(prefix="/api/v1/system/menus", tags=["menus"])
Manager = Annotated[tuple, require_permission("menus.manage")]


class MenuIn(StrictModel):
    label: str = Field(min_length=1, max_length=80)
    order: int = Field(default=0, ge=-10000, le=10000)
    enabled: bool = True


class MenuOut(MenuIn):
    name: str
    path: str
    module: str
    permission: str | None


def declared(request):
    return {r.name: (m.id, r) for m in request.app.state.modules for r in m.frontend}


def entries(request, db):
    overrides = {m.name: m for m in db.scalars(select(MenuOverride))}
    result = []
    for name, (module, route) in declared(request).items():
        override = overrides.get(name)
        result.append(
            MenuOut(
                name=name,
                module=module,
                path=route.path,
                permission=route.permission,
                label=override.label if override else route.label or name,
                order=override.order if override else route.order,
                enabled=override.enabled if override else True,
            )
        )
    return sorted(result, key=lambda x: (x.order, x.name))


@router.get("", response_model=list[MenuOut], operation_id="menus_visible")
def visible(request: Request, db: DB, who: Identity):
    allowed = allowed_permissions(request, db, who[0])
    return [
        m
        for m in entries(request, db)
        if m.enabled and (m.permission is None or m.permission in allowed)
    ]


@router.get("/manage", response_model=list[MenuOut], operation_id="menus_manage_list")
def manage_list(request: Request, db: DB, who: Manager):
    return entries(request, db)


@router.put("/{name}", response_model=MenuOut, operation_id="menus_update")
def update_menu(name: str, body: MenuIn, request: Request, db: DB, who: Manager):
    if name not in declared(request):
        reject(404, "not_found", "Enabled module route not found")
    row = db.get(MenuOverride, name)
    if row is None:
        row = MenuOverride(name=name)
        db.add(row)
    for key, value in body.model_dump().items():
        setattr(row, key, value)
    commit(request, db, who[0], "menus.update", name, body.model_dump())
    return next(x for x in entries(request, db) if x.name == name)
