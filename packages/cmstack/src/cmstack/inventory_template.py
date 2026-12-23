"""Compatibility entry for the data-driven inventory template."""

import json
from pathlib import Path

from .module_install import materialize
from .scaffold import TEMPLATES


def generate_inventory(root: Path):
    template = TEMPLATES / "modules/inventory"
    bundle = json.loads((template / "cmstack-module.json").read_text(encoding="utf-8"))
    return materialize(bundle, lambda path: (template / path).read_bytes(), root)
