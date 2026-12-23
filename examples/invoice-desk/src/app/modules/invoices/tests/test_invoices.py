"""Check the installed module's actual registration and permission dependencies."""

from pathlib import Path

from cmstack.modules import dependency_permission, import_entry
from cmstack.project import catalog


def test_module_manifest_declares_routes_and_permissions():
    root = Path(__file__).resolve().parents[5]
    manifest = catalog(root)["invoices"]
    assert manifest.router == "app.modules.invoices.router"
    assert manifest.permissions["invoices.read"] == ["user", "admin"]
    assert manifest.permissions["invoices.write"] == ["admin"]
    router = import_entry(manifest.router)
    assert {route.operation_id for route in router.routes} == set(manifest.operations) == {
        "invoices_list", "invoices_get", "invoices_create",
        "invoices_update", "invoices_delete",
    }
    for route in router.routes:
        permission = "invoices.read" if route.methods == {"GET"} else "invoices.write"
        assert manifest.operations[route.operation_id] == permission
        assert dependency_permission(route.dependant, permission)
