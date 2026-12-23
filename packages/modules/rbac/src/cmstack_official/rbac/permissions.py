from sqlalchemy import bindparam, select

from .models import Assignment, Grant, Role

PERMISSIONS_FOR_USER = (
    select(Grant.permission)
    .join(Role, Role.id == Grant.role_id)
    .join(Assignment, Assignment.role_id == Role.id)
    .where(Assignment.user_id == bindparam("user_id"), Role.enabled.is_(True))
)


def resolve(request, db, user):
    declared = request.app.state.permissions
    if user.role == "admin":
        return set(declared)
    # Reuse the statement, never its rows. Every request observes committed grants.
    values = db.scalars(PERMISSIONS_FOR_USER, {"user_id": user.id})
    return set(values).intersection(declared)
