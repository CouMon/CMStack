"""Install trusted module wheels and declarative templates at development time."""

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path, PurePosixPath

from .manifest import ModuleManifest


def safe_relative(value):
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise ValueError("Module asset path must be project relative")
    return path


def materialize(bundle, read, root=Path(".")):
    declaration = ModuleManifest.model_validate(bundle["manifest"])
    assets = bundle.get("files", {})
    targets = {
        str(safe_relative(target)): read(str(safe_relative(source)))
        for target, source in assets.items()
    }
    manifest_path = f"modules/{declaration.id}.json"
    targets[manifest_path] = (
        json.dumps(declaration.model_dump(mode="json"), indent=2) + "\n"
    ).encode()
    for name in targets:
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()) or path.exists():
            raise ValueError(f"Module destination already exists or escapes project: {name}")
    for name, content in targets.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return Path(manifest_path)


def install_wheel(wheel, root=Path(".")):
    wheel = wheel.resolve()
    if wheel.suffix != ".whl":
        raise ValueError("Install requires a trusted module wheel")
    with zipfile.ZipFile(wheel) as archive:
        bundles = [name for name in archive.namelist() if name.endswith("/cmstack-module.json")]
        if len(bundles) != 1:
            raise ValueError("Module wheel must contain exactly one cmstack-module.json")
        name = bundles[0]
        bundle = json.loads(archive.read(name))
        base = name.rsplit("/", 1)[0]
        # Inspect every asset and collision before installing executable Python code.
        for target, source in bundle.get("files", {}).items():
            safe_relative(source)
            destination = root / str(safe_relative(target))
            if not destination.resolve().is_relative_to(root.resolve()) or destination.exists():
                raise ValueError(f"Module asset exists or escapes project: {target}")
            archive.getinfo(base + "/" + source)
        module = ModuleManifest.model_validate(bundle["manifest"])
        declaration = root / f"modules/{module.id}.json"
        if not declaration.resolve().is_relative_to(root.resolve()) or declaration.exists():
            raise ValueError("Module is already installed")
        vendor = root / "vendor" / wheel.name
        if not vendor.resolve().is_relative_to(root.resolve()):
            raise ValueError("Module vendor destination escapes project")
        from sqlalchemy.engine import make_url

        from .config import Settings
        from .manifest import order_modules
        from .project import catalog, enabled_modules

        order_modules(
            {**catalog(root), module.id: module},
            [*enabled_modules(root), module.id],
            make_url(Settings.from_env().database_url).get_backend_name(),
        )
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--no-deps", str(wheel)], check=True
        )
        result = materialize(bundle, lambda path: archive.read(base + "/" + path), root)
    vendor = root / "vendor" / wheel.name
    vendor.parent.mkdir(exist_ok=True)
    if vendor.resolve() != wheel:
        shutil.copyfile(wheel, vendor)
    return result


def generate_template(name, template=None):
    from .scaffold import TEMPLATES

    directory = template or TEMPLATES / "modules" / name
    bundle = json.loads((directory / "cmstack-module.json").read_text(encoding="utf-8"))
    if bundle["manifest"]["id"] != name:
        raise ValueError("Template module ID does not match")
    return materialize(bundle, lambda path: (directory / path).read_bytes())
