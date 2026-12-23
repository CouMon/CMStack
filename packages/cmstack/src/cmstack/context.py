"""Finite, generated development context. No resident agent service."""

import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from .manifest import Declaration, ModuleManifest, order_modules
from .project import catalog, configuration, enabled_modules


class Component(Declaration):
    id: str
    import_path: str
    source: str
    api_authority: str = "Vue source props/slots"


class ComponentRegistry(Declaration):
    schema_version: Literal[1] = 1
    components: list[Component]


class TaskSpec(Declaration):
    schema_version: Literal[1] = 1
    id: str
    objective: str = Field(min_length=1)
    allowed_paths: list[str] = Field(min_length=1)
    constraints: list[str] = Field(default_factory=list)
    checks: list[str] = Field(min_length=1)


class CheckResult(Declaration):
    command: str
    status: Literal["PASS", "FAIL", "UNVERIFIED"]
    evidence: str


class TaskResult(Declaration):
    schema_version: Literal[1] = 1
    task_id: str
    status: Literal["PASS", "FAIL", "UNVERIFIED"]
    changed_files: list[str]
    checks: list[CheckResult]
    limitations: list[str] = Field(default_factory=list)


def generated_context(root=Path(".")):
    from sqlalchemy.engine import make_url

    from .config import Settings

    config = configuration(root)
    declarations = catalog(root)
    enabled = enabled_modules(root)
    ordered = order_modules(
        declarations, enabled, make_url(Settings.from_env().database_url).get_backend_name()
    )
    frontend = config.get("frontend", {})
    routes = []
    for module in ordered:
        for route in module.frontend:
            component = (root / frontend.get("source", "web/src") / route.component).resolve()
            source = (root / frontend.get("source", "web/src")).resolve()
            if not component.is_relative_to(source) or not component.is_file():
                raise ValueError(f"Missing frontend module component: {route.component}")
            routes.append(
                "  { path: "
                + json.dumps(route.path)
                + ", name: "
                + json.dumps(route.name)
                + ", component: () => import("
                + json.dumps("../" + route.component)
                + "), meta: { permission: "
                + json.dumps(route.permission)
                + " } },"
            )
    result = {}
    if frontend:
        result[frontend.get("routes", "web/src/generated/routes.ts")] = (
            "// Generated from enabled ModuleManifest v1 declarations.\n"
            "export const moduleRoutes = [\n" + "\n".join(routes) + "\n]\n"
        )
        navigation = [
            {
                "name": route.name,
                "path": route.path,
                "label": route.label or route.name,
                "order": route.order,
                "permission": route.permission,
                "roles": module.permissions.get(route.permission, ["user", "admin"]),
            }
            for module in ordered
            for route in module.frontend
        ]
        code = "// Generated from enabled modules; server permission checks remain authoritative.\n"
        code += (
            "import { api, userRole } from '../api'\n"
            if "menus" in enabled or "rbac" in enabled
            else "import { userRole } from '../api'\n"
        )
        code += (
            "const declared: {name:string;path:string;label:string;order:number;permission:string|null;roles:string[]}[] = "
            + json.dumps(navigation)
            + "\n"
        )
        code += "export async function loadNavigation() {\n"
        if "menus" in enabled:
            code += "  const result = await api.GET('/api/v1/system/menus')\n  if (!result.data) throw new Error(result.error?.detail ?? 'Unable to load navigation')\n  return result.data\n"
        elif "rbac" in enabled:
            code += "  const result = await api.GET('/api/v1/system/rbac/effective')\n  if (!result.data) throw new Error(result.error?.detail ?? 'Unable to load permissions')\n  return declared.filter(route => !route.permission || result.data.permissions.includes(route.permission))\n"
        else:
            code += "  return declared.filter(route => !route.permission || route.roles.includes(userRole.value)).sort((a,b) => a.order-b.order)\n"
        result[
            str(
                Path(frontend.get("routes", "web/src/generated/routes.ts")).with_name(
                    "navigation.ts"
                )
            )
        ] = code + "}\n"
    contract_path = root / config.get("contracts", {}).get("openapi", "contracts/openapi.json")
    schema = json.loads(contract_path.read_text(encoding="utf-8")) if contract_path.exists() else {}
    operations = [
        {"id": operation["operationId"], "method": method.upper(), "path": path}
        for path, methods in schema.get("paths", {}).items()
        for method, operation in methods.items()
        if "operationId" in operation
    ]
    data = {
        "schema_version": 1,
        "application": config["application"],
        "boundaries": config.get("boundaries", {}),
        "modules": [m.model_dump(mode="json") for m in declarations.values()],
        "enabled_modules": list(enabled),
        "operations": operations,
        "checks": ["cmstack doctor", "cmstack contracts --check --sdk", "pytest", "cmstack build"],
    }
    result["project-map.json"] = json.dumps(data, indent=2) + "\n"
    result[".cmstack/project-map.json"] = result["project-map.json"]
    result[".cmstack/modules.json"] = (
        json.dumps(
            {
                "schema_version": 1,
                "enabled": list(enabled),
                "modules": [m.model_dump(mode="json") for m in declarations.values()],
            },
            indent=2,
        )
        + "\n"
    )
    for model in [ModuleManifest, ComponentRegistry, TaskSpec, TaskResult]:
        result[f".cmstack/schemas/{model.__name__}.schema.json"] = (
            json.dumps(model.model_json_schema(), indent=2) + "\n"
        )
    components = []
    for name in config.get("components", {}).get("packages", []):
        if not (root / name).is_file():
            continue
        package = json.loads((root / name).read_text(encoding="utf-8"))
        for exported, source in package.get("exports", {}).items():
            if source.endswith(".vue"):
                components.append(
                    Component(
                        id=Path(source).stem,
                        import_path=package["name"] + exported.removeprefix("."),
                        source=(Path(name).parent / source).as_posix(),
                    )
                )
    result[".cmstack/components.json"] = (
        ComponentRegistry(components=components).model_dump_json(indent=2) + "\n"
    )
    return result


def write_context(root=Path("."), check=False):
    for name, content in generated_context(root).items():
        target = root / name
        if check:
            if not target.exists() or target.read_text(encoding="utf-8") != content:
                raise ValueError(f"Generated context drift: {name}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
