"""Validate runtime boundary without importing developer tools or starting a server."""

import json
import tarfile
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
wheels = list((root / "dist/python").glob("*.whl"))
framework = next(p for p in wheels if p.name.startswith("cmstack-"))
app = next(p for p in wheels if p.name.startswith("cmstack_reference-"))
with zipfile.ZipFile(framework) as f:
    assert not any(path.startswith("reference/") for path in f.namelist())
with zipfile.ZipFile(app) as f:
    assert not any(path.startswith("cmstack/") for path in f.namelist())
with tarfile.open(root / "dist/cmstack-reference-0.1.0.tar.gz") as archive:
    names = archive.getnames()
    assert "apps/reference/web/dist/index.html" in names
    assert "apps/reference/migrations/versions/0001_baseline.py" in names
    assert not any("node_modules" in name or ".venv" in name or ".local" in name for name in names)
    assert not any("p0-b-cmvue-design" in name for name in names)
result = {
    "status": "PASS",
    "framework_wheel_contains_business_code": False,
    "application_wheel_contains_framework_code": False,
    "node_modules_in_runtime_bundle": False,
    "note": "Dependencies installed from platform-specific locked requirements are additional; archive size is not installed footprint.",
}
(root / "reports/runtime-bundle-check.json").write_text(json.dumps(result, indent=2))
print(json.dumps(result))
