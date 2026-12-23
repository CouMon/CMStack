"""Build and audit P1-C wheels offline. Requires uv with cached build dependencies."""

import argparse
import ast
import base64
import csv
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "examples/automation-studio/vendor"
MODULES = "ai audit configuration dictionaries files menus notify rbac tasks users".split()
DEV = {
    f"cmstack/{name}.py"
    for name in (
        "ai_tools benchmark build change_guard context context_engine contracts design_bridge "
        "efficiency_lab inventory_template mcp_stdio module_generator module_install quality_engine scaffold"
    ).split()
}
NOTICE = "cmstack/templates/THIRD_PARTY_NOTICES.txt"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bytecode(name):
    return "__pycache__" in Path(name).parts or name.lower().endswith((".pyc", ".pyo"))


def verified_files(wheel):
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names) or any(map(bytecode, names)):
            raise ValueError(f"{wheel.name} contains duplicate entries or bytecode")
        files = {name: archive.read(name) for name in names}
    (record,) = [name for name in names if name.endswith(".dist-info/RECORD")]
    rows = list(csv.reader(io.StringIO(files[record].decode("utf-8"))))
    if len(rows) != len(names) or {row[0] for row in rows} != set(names):
        raise ValueError(f"{wheel.name} has incomplete or duplicate RECORD entries")
    for name, digest, size in rows:
        data = files[name]
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
        expected = ("", "") if name == record else ("sha256=" + encoded, str(len(data)))
        if (digest, size) != expected:
            raise ValueError(f"{wheel.name} invalid RECORD hash or size for {name}")
    return files


def classify(name):
    if name.startswith("cmstack/templates/"):
        return "templates"
    if name in DEV:
        return "development_python"
    if name == "cmstack/cli.py":
        return "shared_cli"
    if "/assets/migrations/" in name and name.endswith(".py"):
        return "migration_python"
    if name.endswith(".py"):
        return "runtime_python"
    return "module_assets"


def serve_branch(source):
    # Compare only the dispatch body. Shared parser registration can still affect startup.
    branches = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.If)
        and any(isinstance(n, ast.Constant) and n.value == "serve" for n in ast.walk(node.test))
    ]
    if len(branches) != 1:
        raise ValueError("Cannot isolate the serve branch for comparison")
    return [ast.dump(statement) for statement in branches[0].body]


def requirements(data):
    metadata = BytesParser().parsebytes(data)
    return metadata["Requires-Python"], sorted(metadata.get_all("Requires-Dist", []))


def build_one(uv, stage, module, delivery):
    project = ROOT / "packages/modules" / module if module else ROOT
    src = Path("src" if module else "packages/cmstack/src")
    package = src / ("cmstack_official" if module else "cmstack")
    stage.mkdir()
    for name in ("pyproject.toml", "LICENSE"):
        shutil.copyfile(project / name, stage / name)
    shutil.copytree(
        project / package,
        stage / package,
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.pyo", "*.egg-info", "build", "dist"
        ),
    )
    payload = {
        f.relative_to(stage / src).as_posix(): f.read_bytes()
        for f in (stage / package).rglob("*")
        if f.is_file()
    }
    subprocess.run(
        [
            uv,
            "build",
            "--offline",
            "--no-config",
            "--wheel",
            "--no-build-logs",
            "--python",
            sys.executable,
            "--out-dir",
            str(delivery),
        ],
        cwd=stage,
        check=True,
        env={**os.environ, "SOURCE_DATE_EPOCH": "1704067200"},
        stdout=sys.stderr,
    )
    dist = f"cmstack_module_{module}-0.1.0" if module else "cmstack-0.2.2"
    wheel = delivery / f"{dist}-py3-none-any.whl"
    files = verified_files(wheel)
    info = f"{dist}.dist-info/"
    if {n: b for n, b in files.items() if not n.startswith(info)} != payload:
        raise ValueError(f"{wheel.name} package contents differ from staged source")
    if files[info + "licenses/LICENSE"] != (stage / "LICENSE").read_bytes():
        raise ValueError(f"{wheel.name} has incorrect license text")
    return wheel, files, info


def build(output):
    output = output.resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError(f"Expected empty output directory: {output}")
    uv = shutil.which("uv", path=str(Path(sys.executable).parent)) or shutil.which("uv")
    if not uv:
        raise RuntimeError("Install the project's uv development dependency")
    baseline = json.loads((ROOT / "reports/p1b/wheel-content-check.json").read_bytes())
    wheels, comparison, licenses = {}, {}, []
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="p1c-") as tmp:
        delivery = Path(tmp) / "delivery"
        delivery.mkdir()
        for module in [None, *MODULES]:
            wheel, files, info = build_one(uv, Path(tmp) / (module or "core"), module, delivery)
            previous = VENDOR / wheel.name
            checksum = sha256(previous)
            if checksum != baseline[wheel.name]["sha256"]:
                raise ValueError(f"{wheel.name} vendor hash differs from P1-B evidence")
            with ZipFile(previous) as old:
                before = {n: old.read(n) for n in old.namelist() if not bytecode(n)}
            for name in sorted(before.keys() | files.keys()):
                if name.startswith(info):
                    continue
                group = comparison.setdefault(classify(name), {"identical": 0, "changes": {}})
                if files.get(name) == before.get(name):
                    group["identical"] += 1
                else:
                    action = (
                        "added"
                        if name not in before
                        else "removed"
                        if name not in files
                        else "modified"
                    )
                    group["changes"][name] = action
            metadata = info + "METADATA"
            wheels[wheel.name] = {
                "sha256": sha256(wheel),
                "p1b_sha256": checksum,
                "record_verified": len(files),
                "bytecode": 0,
                "requirements_equal": requirements(files[metadata])
                == requirements(before[metadata]),
                "metadata_equal": files[metadata] == before[metadata],
            }
            licenses.append(
                f"----- {wheel.name} -----\n" + files[info + "licenses/LICENSE"].decode()
            )
            if not module:
                cli = "cmstack/cli.py"
                serve_equal = serve_branch(files[cli]) == serve_branch(before[cli])
                if not files[NOTICE].strip():
                    raise ValueError("Core third-party notices are empty")
                (delivery / "THIRD_PARTY_NOTICES.txt").write_bytes(files[NOTICE])
                (delivery / "LICENSE").write_bytes(files[info + "licenses/LICENSE"])
        (delivery / "MODULE_LICENSES.txt").write_text(
            "\n".join(licenses), encoding="utf-8", newline="\n"
        )
        notices = {
            name: sha256(delivery / name)
            for name in ("LICENSE", "MODULE_LICENSES.txt", "THIRD_PARTY_NOTICES.txt")
        }
        output.mkdir(exist_ok=True)
        for name in [*wheels, *notices]:
            (delivery / name).rename(output / name)
    return {
        "wheels": wheels,
        "notices": notices,
        "vs_p1b": comparison,
        "serve_body_ast_equal": serve_equal,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New or empty wheel directory")
    print(json.dumps(build(parser.parse_args().output), indent=2))
