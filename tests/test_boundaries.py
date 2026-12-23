"""Protect ownership and export behavior important to upgrades."""

import ast
import json
from pathlib import Path


def test_framework_has_no_reference_imports():
    for path in Path("packages/cmstack/src/cmstack").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(not alias.name.startswith("reference") for alias in node.names), path
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("reference"), path


def test_openapi_committed_matches_application():
    from reference.main import create_app

    assert json.loads(Path("contracts/openapi.json").read_text()) == create_app().openapi()
