"""Permission declarations are enforced after the revocable identity check."""

from fastapi import Depends, Request

from cmstack.errors import reject

from .dependencies import DB, identity


def allowed_permissions(request, db, user):
    resolver = getattr(request.app.state, "permission_resolver", None)
    if resolver is not None:
        return resolver(request, db, user)
    return {p for p, roles in request.app.state.permissions.items() if user.role in roles}


def require_permission(permission):
    def check(request: Request, db: DB):
        # Run the two database-backed checks in one worker-thread invocation.
        # Both still read current session/account/grant state on every request.
        who = identity(request, db)
        if permission not in allowed_permissions(request, db, who[0]):
            reject(403, "permission_denied", "Permission required")
        return who

    check.cmstack_permission = permission
    return Depends(check)
