"""Build static frontend and independently installable application runtime."""

import gzip
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from . import __version__
from .cli import application_entry, resolve
from .context import write_context
from .contracts import export_contract
from .project import catalog, configuration


def _is_runtime_file(path):
    path = Path(path)
    if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo", ".tgz"}:
        return False
    if path.name.startswith("cmstack-") and path.suffix == ".whl":
        return path.name.startswith(f"cmstack-{__version__}-")
    return True


def _add_third_party_notices(entries, root=Path(".")):
    notice = root / "THIRD_PARTY_NOTICES.txt"
    if not notice.is_file():
        print(
            "NOTICE: THIRD_PARTY_NOTICES.txt is absent. Review bundled component license "
            "metadata and include required notices before redistribution."
        )
        return False
    entries["THIRD_PARTY_NOTICES.txt"] = notice
    return True


def build_project():
    config = configuration()
    frontend = config.get("frontend", {})
    export_contract(resolve(application_entry("factory")), config.get("contracts", {}), sdk=True)
    write_context()
    pnpm = shutil.which("pnpm")
    if not pnpm:
        raise RuntimeError("pnpm is required to build static assets")
    subprocess.run([pnpm, "build"], check=True)
    dist = Path(frontend.get("dist", "web/dist"))
    sizes = {
        suffix: sum(len(gzip.compress(p.read_bytes(), mtime=0)) for p in dist.rglob("*" + suffix))
        for suffix in [".js", ".css"]
    }
    if sizes[".js"] > 120 * 1024 or sizes[".css"] > 25 * 1024:
        raise ValueError(f"Frontend compressed budget exceeded: {sizes}")
    for project in config.get("build", {}).get("python_projects", ["."]):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "build",
                "--wheel",
                project,
                "--outdir",
                str(Path("dist/python").resolve()),
            ],
            check=True,
        )
    entries = {}
    _add_third_party_notices(entries)
    for name in [
        "cmstack.toml",
        "alembic.ini",
        "requirements-lite.lock",
        "requirements-standard.lock",
    ]:
        entries[name] = Path(name)
    for name in config.get("modules", {}).get("manifests", []):
        entries[name] = Path(name)
    from .project import migration_config

    script = migration_config().get_main_option("script_location")
    migration_dirs = [directory for module in catalog().values() for directory in module.migrations]
    for directory in [
        "modules",
        script,
        "contracts",
        *migration_dirs,
        str(dist),
        "dist/python",
        "vendor",
    ]:
        for path in Path(directory).rglob("*"):
            if path.is_file() and _is_runtime_file(path):
                absolute = path.resolve()
                if not absolute.is_relative_to(Path.cwd().resolve()):
                    raise ValueError(f"Runtime file escapes project: {path}")
                entries[absolute.relative_to(Path.cwd().resolve()).as_posix()] = path
    core = [
        name for name in entries if Path(name).name.startswith("cmstack-") and name.endswith(".whl")
    ]
    if len(core) != 1:
        raise ValueError(f"Runtime bundle requires exactly one Core {__version__} wheel")
    manifest = {
        "format": 1,
        "node_required_at_runtime": False,
        "frontend_gzip_bytes": sizes,
        "files": [
            {"path": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for name, path in sorted(entries.items())
        ],
    }
    Path("dist/runtime-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    with tarfile.open("dist/application.tar.gz", "w:gz") as archive:
        for name, path in sorted(entries.items()):
            archive.add(path, arcname=name, recursive=False)
        archive.add("dist/runtime-manifest.json", arcname="runtime-manifest.json")
    print(json.dumps({"runtime": "dist/application.tar.gz", "frontend_gzip_bytes": sizes}))
