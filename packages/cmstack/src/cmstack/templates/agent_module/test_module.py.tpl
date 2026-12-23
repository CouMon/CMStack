"""Check the installed module's actual registration and permission dependencies."""

from pathlib import Path

from cmstack.modules import dependency_permission, import_entry
from cmstack.project import catalog


def test_module_manifest_declares_routes_and_permissions():
    root = Path(__file__).resolve().parents[5]
    manifest = catalog(root)["{{MODULE_ID}}"]
    assert manifest.router == "{{PYTHON_MODULE}}"
    assert manifest.permissions["{{READ_PERMISSION}}"] == ["user", "admin"]
    assert manifest.permissions["{{WRITE_PERMISSION}}"] == ["admin"]
    router = import_entry(manifest.router)
    assert {route.operation_id for route in router.routes} == set(manifest.operations) == {
        "{{MODULE_ID}}_list", "{{MODULE_ID}}_get", "{{MODULE_ID}}_create",
        "{{MODULE_ID}}_update", "{{MODULE_ID}}_delete",
    }
    for route in router.routes:
        permission = "{{READ_PERMISSION}}" if route.methods == {"GET"} else "{{WRITE_PERMISSION}}"
        assert manifest.operations[route.operation_id] == permission
        assert dependency_permission(route.dependant, permission)
