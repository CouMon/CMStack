"""Optional transactional audit dispatch. No sink means no module import or write."""


def emit(request, db, actor, action, target, changes=None):
    sink = getattr(request.app.state, "audit_sink", None)
    if sink is not None:
        sink(request, db, actor, action, target, changes or {})
