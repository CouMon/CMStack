"""Generate small, source-addressable AI metadata; no model or vector database."""

import json
import tomllib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
config = tomllib.loads((root / "cmstack.toml").read_text())
schema = json.loads((root / "contracts/openapi.json").read_text())
package = json.loads((root / "packages/cmvue/package.json").read_text())
components = []
for exported, source in package["exports"].items():
    if source.endswith(".vue"):
        components.append(
            {
                "id": Path(source).stem,
                "import": package["name"] + exported[1:],
                "source": "packages/cmvue/" + source.removeprefix("./"),
                "status": "functional-baseline",
                "api_authority": "Vue source props/slots",
            }
        )
operations = [
    {"id": op["operationId"], "method": method.upper(), "path": path}
    for path, methods in schema["paths"].items()
    for method, op in methods.items()
]
target = root / ".cmstack"
target.mkdir(exist_ok=True)
(target / "components.json").write_text(
    json.dumps({"schema_version": 1, "components": components}, indent=2) + "\n"
)
(target / "project-map.json").write_text(
    json.dumps(
        {
            "schema_version": 1,
            "application": config["application"],
            "boundaries": config["boundaries"],
            "operations": operations,
            "checks": [
                "pytest",
                "cmstack contracts --check",
                "pnpm typecheck",
                "pnpm build",
                "pnpm test:e2e",
            ],
        },
        indent=2,
    )
    + "\n"
)
print("Generated .cmstack metadata; Antigravity proposals untouched")
