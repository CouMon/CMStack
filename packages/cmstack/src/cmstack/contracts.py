"""OpenAPI export, conservative compatibility checks and generated TS types."""

import json
import shutil
import subprocess
from pathlib import Path

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


def validate_contract(schema):
    operations = set()
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            if method not in HTTP_METHODS:
                continue
            identifier = operation.get("operationId")
            if not identifier or identifier in operations:
                raise ValueError(f"Missing or duplicate operationId: {method} {path}")
            operations.add(identifier)


def breaking_changes(previous, current):
    """Fail closed on changed existing shapes. Additive endpoints/schemas are allowed.

    This conservative policy can flag compatible changes for explicit baseline review.
    It cannot silently approve an unknown schema transformation.
    """
    changes = []
    for path, methods in previous.get("paths", {}).items():
        for method, operation in methods.items():
            if method not in HTTP_METHODS:
                continue
            candidate = current.get("paths", {}).get(path, {}).get(method)
            if candidate is None:
                changes.append(f"Removed operation: {method.upper()} {path}")
                continue
            for field in [
                "operationId",
                "parameters",
                "requestBody",
                "responses",
                "security",
                "x-cmstack-permission",
                "x-cmstack-csrf-header",
            ]:
                if operation.get(field) != candidate.get(field):
                    changes.append(f"Changed {field}: {method.upper()} {path}")
    for name, old in previous.get("components", {}).get("schemas", {}).items():
        new = current.get("components", {}).get("schemas", {}).get(name)
        if old != new:
            changes.append(f"Changed or removed schema: {name}")
    for name, old in previous.get("components", {}).get("securitySchemes", {}).items():
        if current.get("components", {}).get("securitySchemes", {}).get(name) != old:
            changes.append(f"Changed security scheme: {name}")
    return changes


def encoded_schema(factory):
    schema = factory().openapi()
    validate_contract(schema)
    return schema, json.dumps(schema, indent=2, sort_keys=True) + "\n"


def generate_types(target, output, check=False):
    pnpm = shutil.which("pnpm")
    if not pnpm:
        raise RuntimeError("pnpm and openapi-typescript are required for SDK generation")
    temporary = output.with_name(output.name + ".check") if check else output
    temporary.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [pnpm, "exec", "openapi-typescript", str(target), "-o", str(temporary)], check=True
        )
        if check and (not output.exists() or output.read_bytes() != temporary.read_bytes()):
            raise RuntimeError("Generated TypeScript drift: run cmstack contracts --sdk")
    finally:
        if check:
            temporary.unlink(missing_ok=True)


def export_contract(factory, config, check=False, sdk=False, against=None):
    target = Path(config.get("openapi", "contracts/openapi.json"))
    schema, encoded = encoded_schema(factory)
    if against:
        changes = breaking_changes(json.loads(Path(against).read_text(encoding="utf-8")), schema)
        if changes:
            raise ValueError("Contract compatibility requires review:\n" + "\n".join(changes))
    if check:
        if not target.exists() or target.read_text(encoding="utf-8") != encoded:
            raise ValueError("OpenAPI drift: run cmstack contracts --sdk")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(encoded, encoding="utf-8")
    if sdk:
        generate_types(
            target, Path(config.get("typescript", "web/src/generated/schema.d.ts")), check
        )
