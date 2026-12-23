from dataclasses import dataclass
from importlib import import_module

from .manifest import ModuleManifest, order_modules


@dataclass(frozen=True)
class Module:
    id: str
    entry: str
    requires: tuple[str, ...] = ()


def load_modules(app, catalog: dict[str, Module], enabled: tuple[str, ...]):
    if all(isinstance(module, ModuleManifest) for module in catalog.values()):
        return assemble_modules(app, catalog, enabled)
    visited, active = set(), set()
    ordered = []

    def visit(name):
        if name in active:
            raise ValueError(f"Module cycle: {name}")
        if name in visited:
            return
        if name not in catalog or name not in enabled:
            raise ValueError(f"Module not enabled or unknown: {name}")
        active.add(name)
        module = catalog[name]
        for dependency in module.requires:
            visit(dependency)
        # Import only after the dependency graph has been validated by the caller below.
        active.remove(name)
        visited.add(name)
        ordered.append(name)

    for name in enabled:
        visit(name)
    seen = set()
    for name in ordered:
        router = import_module(catalog[name].entry).router
        for route in router.routes:
            for method in route.methods or ():
                key = (method, route.path)
                if key in seen:
                    raise ValueError(f"Duplicate route: {key}")
                seen.add(key)
        app.include_router(router)


def import_entry(entry):
    module, _, attribute = entry.partition(":")
    imported = import_module(module)
    return getattr(imported, attribute or "router")


def assemble_modules(app, catalog, enabled):
    from sqlalchemy.engine import make_url

    database = make_url(app.state.settings.database_url).get_backend_name()
    ordered = order_modules(catalog, enabled, database)
    permissions = {
        key: tuple(roles) for module in ordered for key, roles in module.permissions.items()
    }
    app.state.permissions = permissions
    app.state.modules = tuple(ordered)
    app.state.streaming_bodies = {}
    app.state.independent_transactions = set()
    for hook in ["permission_resolver", "audit_sink"]:
        entries = [getattr(module, hook) for module in ordered if getattr(module, hook)]
        if len(entries) > 1:
            raise ValueError(f"Only one enabled {hook} provider is supported")
        setattr(app.state, hook, import_entry(entries[0]) if entries else None)
    routers, paths, operations = [], set(), set()
    for module in ordered:
        for entry in module.models:
            import_module(entry)
        if not module.router:
            continue
        router = import_entry(module.router)
        discovered = set()
        discovered_streams = set()
        for route in router.routes:
            operation = getattr(route, "operation_id", None)
            if not operation or operation in operations:
                raise ValueError(f"Missing or duplicate operationId: {operation}")
            operations.add(operation)
            permission = module.operations.get(operation)
            if operation in module.independent_transactions:
                if "{" in route.path or route.methods != {"POST"}:
                    raise ValueError("Independent transactions require a literal POST route")
                app.state.independent_transactions.add(("POST", route.path))
            if operation in module.streaming_bodies:
                if not permission or "{" in route.path or route.methods != {"POST"}:
                    raise ValueError("Streaming requires a protected, literal POST route")
                app.state.streaming_bodies[("POST", route.path)] = module.streaming_bodies[operation]
                discovered_streams.add(operation)
                route.openapi_extra = {
                    **(route.openapi_extra or {}),
                    "x-cmstack-streaming-max-bytes": module.streaming_bodies[operation],
                }
            if permission:
                discovered.add(operation)
                route.openapi_extra = {
                    **(route.openapi_extra or {}),
                    "x-cmstack-permission": permission,
                }
                # Every declared protected operation must enforce the same permission.
                if not dependency_permission(route.dependant, permission):
                    raise ValueError(f"Permission dependency missing: {operation}: {permission}")
            for method in route.methods or ():
                key = (method, route.path)
                if key in paths:
                    raise ValueError(f"Duplicate route: {key}")
                paths.add(key)
        if discovered != set(module.operations):
            raise ValueError(f"Unknown permission operation: {module.id}")
        if discovered_streams != set(module.streaming_bodies):
            raise ValueError(f"Unknown streaming operation: {module.id}")
        routers.append(router)
    for router in routers:
        app.include_router(router)
    return ordered


def dependency_permission(dependant, permission):
    return getattr(dependant.call, "cmstack_permission", None) == permission or any(
        dependency_permission(child, permission) for child in dependant.dependencies
    )
