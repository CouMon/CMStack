"""Development-only generation of immutable initial module migrations and package manifests."""

import importlib
import json
import sys
from pathlib import Path

from alembic.autogenerate import render_python_code
from alembic.operations.ops import CreateTableOp, UpgradeOps

ROOT = Path(__file__).resolve().parents[1]
NAMES = ["users", "rbac", "menus", "configuration", "dictionaries", "audit"]
existing = list((ROOT / "packages/modules").glob("*/src/cmstack_official/*/assets/migrations/*.py"))
if existing:
    raise SystemExit(
        "Initial generation only: existing migrations are immutable; add a new revision"
    )
for name in NAMES:
    sys.path.insert(0, str(ROOT / "packages/modules" / name / "src"))
from cmstack.auth import models as auth_models  # noqa: E402,F401
from cmstack.database import Base  # noqa: E402

permissions = {
    "users": {"users.read": ["admin"], "users.write": ["admin"]},
    "rbac": {"rbac.read": ["admin"], "rbac.manage": ["admin"]},
    "menus": {"menus.manage": ["admin"]},
    "configuration": {"configuration.read": ["admin"], "configuration.write": ["admin"]},
    "dictionaries": {"dictionaries.read": ["user", "admin"], "dictionaries.write": ["admin"]},
    "audit": {"audit.read": ["admin"], "audit.retain": ["admin"]},
}
labels = {
    "users": "Users",
    "rbac": "Roles and permissions",
    "menus": "Menus",
    "configuration": "System configuration",
    "dictionaries": "Data dictionaries",
    "audit": "Operation audit",
}
for index, name in enumerate(NAMES):
    pkg = ROOT / "packages/modules" / name / "src/cmstack_official" / name
    prior = set(Base.metadata.tables)
    module = importlib.import_module(f"cmstack_official.{name}.models")
    tables = [t for t in Base.metadata.sorted_tables if t.name not in prior]
    operations = []
    from alembic.operations.ops import CreateIndexOp

    for table in tables:
        operations.append(CreateTableOp.from_table(table))
        operations.extend(
            CreateIndexOp.from_index(i) for i in sorted(table.indexes, key=lambda x: x.name)
        )
    code = render_python_code(UpgradeOps(operations))
    migration = pkg / "assets/migrations" / f"p1a_{name}_001.py"
    migration.parent.mkdir(parents=True, exist_ok=True)
    migration.write_text(
        f'''"""Initial {name} schema; explicit migration, no startup DDL."""
from alembic import op
import sqlalchemy as sa

revision = "p1a_{name}_001"
down_revision = "0001_auth"
branch_labels = ("{name}",)
depends_on = None


def upgrade():
{code}


def downgrade():
    raise RuntimeError("Module disablement retains data; destructive downgrade requires a recovery plan")
''',
        encoding="utf-8",
    )
    router = importlib.import_module(f"cmstack_official.{name}.router").router
    from cmstack.modules import dependency_permission

    protected = {}
    for route in router.routes:
        for permission in permissions[name]:
            if dependency_permission(route.dependant, permission):
                protected[route.operation_id] = permission
    manifest = {
        "schema_version": 1,
        "id": name,
        "version": "0.1.0",
        "core": ">=0.2.1,<0.3.0",
        "requires": {"auth": "^1.0.0"},
        "router": f"cmstack_official.{name}.router",
        "models": [f"cmstack_official.{name}.models"],
        "permissions": permissions[name],
        "operations": protected,
        "migrations": [f"migrations/modules/{name}"],
        "frontend": [
            {
                "path": "/system/" + name,
                "name": name,
                "component": f"modules/{name}/Page.vue",
                "permission": next(iter(permissions[name])),
                "label": labels[name],
                "order": index,
            }
        ],
    }
    if name == "rbac":
        manifest["permission_resolver"] = "cmstack_official.rbac.permissions:resolve"
    if name == "audit":
        manifest["audit_sink"] = "cmstack_official.audit.events:record"
    files = {
        f"migrations/modules/{name}/{migration.name}": "assets/migrations/" + migration.name,
        f"web/src/modules/{name}/Page.vue": "assets/Page.vue",
    }
    (pkg / "cmstack-module.json").write_text(
        json.dumps({"manifest": manifest, "files": files}, indent=2) + "\n", encoding="utf-8"
    )
print("Generated six package manifests and explicit Alembic branches")
