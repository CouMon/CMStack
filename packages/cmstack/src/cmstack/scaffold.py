"""Small file templates for independently installed applications and owned modules."""

import json
import re
import shutil
import zipfile
from pathlib import Path

from . import __version__
from .context import write_context
from .manifest import IDENTIFIER, ModuleManifest, order_modules
from .project import catalog, configuration, enabled_modules, validate_project, write_module_state

TEMPLATES = Path(__file__).parent / "templates"


def _is_distribution_file(name):
    """Return false for interpreter-generated cache files in carried artifacts."""
    path = Path(name)
    return "__pycache__" not in path.parts and path.suffix not in {".pyc", ".pyo"}


def _repack_wheel_without_bytecode(source, target):
    """Copy a Core wheel without caches and regenerate its RECORD hashes."""
    import base64
    import csv
    import hashlib
    import io

    with zipfile.ZipFile(source) as incoming:
        names = [
            info.filename
            for info in incoming.infolist()
            if not info.is_dir()
            and _is_distribution_file(info.filename)
            and not info.filename.endswith((".dist-info/RECORD", ".dist-info/RECORD.jws", ".dist-info/RECORD.p7s"))
        ]
        record_names = [
            name for name in incoming.namelist() if name.endswith(".dist-info/RECORD")
        ]
        if len(record_names) != 1:
            raise ValueError("Framework wheel must contain exactly one dist-info/RECORD")
        record_name = record_names[0]
        records = []
        target.parent.mkdir(parents=True, exist_ok=True)
        if len(names) + 1 == len(incoming.namelist()):
            # Preserve the release digest when there is nothing to strip.
            shutil.copyfile(source, target)
            return
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as outgoing:
            for name in names:
                data = incoming.read(name)
                outgoing.writestr(name, data)
                digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
                records.append([name, "sha256=" + digest, len(data)])
            output = io.StringIO(newline="")
            csv.writer(output, lineterminator="\n").writerows([*records, [record_name, "", ""]])
            outgoing.writestr(record_name, output.getvalue())


def installed_framework_wheel(target):
    """Carry the installed release into a new app without needing a package index.

    RECORD describes the new wheel archive, not the installer-created scripts or
    bytecode. Editable development checkouts must supply a built wheel explicitly.
    """
    import base64
    import csv
    import hashlib
    import io
    from importlib.metadata import distribution
    from urllib.parse import urlsplit
    from urllib.request import url2pathname

    package = distribution("cmstack")
    # A local wheel install normally records the source archive and its digest.
    # Carry those exact bytes when available. Index installs can still work offline.
    origin = json.loads(package.read_text("direct_url.json") or "{}")
    url = urlsplit(origin.get("url", ""))
    digest = origin.get("archive_info", {}).get("hashes", {}).get("sha256")
    if url.scheme == "file" and not url.netloc and digest:
        source = Path(url2pathname(url.path))
        if source.name == target.name and source.is_file():
            if hashlib.sha256(source.read_bytes()).hexdigest() == digest:
                _repack_wheel_without_bytecode(source, target)
                return
    files = [
        file
        for file in package.files or []
        if (file.parts[0] == "cmstack" or file.parts[0].startswith("cmstack-"))
        and _is_distribution_file(file.as_posix())
        and file.name not in {"RECORD", "INSTALLER", "REQUESTED", "direct_url.json"}
    ]
    if not any(str(file) == "cmstack/__init__.py" for file in files):
        raise ValueError("Editable framework requires --framework-wheel from python -m build")
    records = []
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file in files:
            data = package.locate_file(file).read_bytes()
            name = file.as_posix()
            archive.writestr(name, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            records.append([name, "sha256=" + digest, len(data)])
        record_name = f"cmstack-{__version__}.dist-info/RECORD"
        output = io.StringIO(newline="")
        csv.writer(output, lineterminator="\n").writerows([*records, [record_name, "", ""]])
        archive.writestr(record_name, output.getvalue())


def write(root, name, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _cmvue_semantic_version(name):
    """Return a SemVer precedence key for a versioned CMVue archive name."""
    match = re.fullmatch(
        r"cmvue-ui-(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
        r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
        r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\.tgz",
        name,
    )
    if match is None:
        return None

    major, minor, patch = (int(match.group(index)) for index in range(1, 4))
    prerelease = match.group(4)
    if prerelease is None:
        return major, minor, patch, 1, ()

    identifiers = []
    for identifier in prerelease.split("."):
        if identifier.isdigit():
            if len(identifier) > 1 and identifier.startswith("0"):
                return None
            identifiers.append((0, int(identifier)))
        else:
            identifiers.append((1, identifier))
    return major, minor, patch, 0, tuple(identifiers)


def _latest_cmvue_package(candidates):
    """Select the highest valid SemVer CMVue archive deterministically."""
    versioned = [
        (version, candidate.name, candidate)
        for candidate in candidates
        if (version := _cmvue_semantic_version(candidate.name)) is not None
    ]
    return max(versioned, default=(None, None, None), key=lambda item: (item[0], item[1]))[2]


def create_project(args):
    root = args.directory.resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError("Create requires an empty directory")
    if args.name is None:
        args.name = root.name if re.fullmatch(r"[a-z][a-z0-9-]{0,47}", root.name) else "cmstack-app"
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,47}", args.name):
        raise ValueError("Project name must use lowercase letters, digits and hyphens")
    license_declaration = getattr(args, "license", None)
    if license_declaration is not None and not re.fullmatch(
        r"[A-Za-z0-9(][A-Za-z0-9.+() -]{0,254}", license_declaration
    ):
        raise ValueError("License declaration must be a plain SPDX identifier or expression")
    artifacts = {}
    for key, prefix in [
        ("framework_wheel", "cmstack-"),
        ("cmvue_package", "cmvue-ui-"),
        ("sdk_package", "cmstack-sdk-"),
    ]:
        supplied = getattr(args, key)
        suffix = ".whl" if key == "framework_wheel" else ".tgz"
        candidates = sorted((TEMPLATES / "vendor").glob(prefix + "*" + suffix))
        if key == "cmvue_package" and supplied is None:
            source = _latest_cmvue_package(candidates)
        else:
            source = supplied or (candidates[0] if len(candidates) == 1 else None)
        if key == "framework_wheel" and source is None:
            continue  # Installed releases carry their own wheel into the new application.
        if source is None or not source.is_file() or source.suffix != suffix:
            raise ValueError(f"Missing {key.replace('_', ' ')} artifact")
        artifacts[key] = source.resolve()
    root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TEMPLATES / "THIRD_PARTY_NOTICES.txt", root / "THIRD_PARTY_NOTICES.txt")
    for key, source in artifacts.items():
        target = root / "vendor" / source.name
        target.parent.mkdir(exist_ok=True)
        if key == "framework_wheel":
            _repack_wheel_without_bytecode(source, target)
        else:
            shutil.copyfile(source, target)
    if "framework_wheel" not in artifacts:
        target = root / "vendor" / f"cmstack-{__version__}-py3-none-any.whl"
        installed_framework_wheel(target)
        artifacts["framework_wheel"] = target
    cmvue = "file:../vendor/" + artifacts["cmvue_package"].name
    sdk = "file:../vendor/" + artifacts["sdk_package"].name
    framework = "vendor/" + artifacts["framework_wheel"].name
    carried = re.fullmatch(r"cmstack-(\d+\.\d+\.\d+)-.+\.whl", artifacts["framework_wheel"].name)
    core_version = carried[1] if carried else __version__
    if license_declaration is not None:
        license_metadata = f"license = {{ text = {json.dumps(license_declaration)} }}\n"
    else:
        license_metadata = ""
    write(
        root,
        "pyproject.toml",
        f'''[build-system]
requires = ["setuptools>=75", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "{args.name}"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["cmstack=={core_version}"]
{license_metadata.rstrip()}

[project.optional-dependencies]
dev = ["build>=1.2,<2", "pytest>=8,<10", "httpx>=0.28,<1", "ruff>=0.9,<1"]

[tool.setuptools.packages.find]
where = ["src"]
''',
    )
    write(
        root,
        "cmstack.toml",
        f'''[project]
name = "{args.name}"

[application]
factory = "app.main:create_app"
account = "cmstack.auth.accounts:create_account"

[frontend]
source = "web/src"
dist = "web/dist"
routes = "web/src/generated/routes.ts"

[contracts]
openapi = "contracts/openapi.json"
typescript = "web/src/generated/schema.d.ts"

[boundaries]
application = ["src/app", "web/src/modules", "migrations", "modules"]
generated = ["contracts", "web/src/generated", "project-map.json", ".cmstack"]
framework = ["vendor"]

[components]
packages = ["web/node_modules/@cmvue/ui/package.json"]

[modules]
enabled = ["auth"]
manifests = ["modules/auth.json"]
''',
    )
    write(root, "src/app/__init__.py", "")
    write(
        root,
        "src/app/main.py",
        "from cmstack.project import assemble_project\n\ncreate_app = assemble_project\n",
    )
    write(
        root,
        "modules/auth.json",
        json.dumps(
            {
                "schema_version": 1,
                "id": "auth",
                "version": "1.0.0",
                "router": "cmstack.auth.router",
                "models": ["cmstack.auth.models"],
            },
            indent=2,
        )
        + "\n",
    )
    write(
        root,
        "alembic.ini",
        "[alembic]\nscript_location = %(here)s/migrations\nprepend_sys_path = .\npath_separator = os\n",
    )
    write(root, "migrations/env.py", (TEMPLATES / "migrations-env.py.txt").read_text())
    write(root, "migrations/versions/0001_auth.py", (TEMPLATES / "0001_auth.py.txt").read_text())
    for name in ["requirements-lite.lock", "requirements-standard.lock"]:
        shutil.copyfile(TEMPLATES / name, root / name)
    write(
        root,
        "package.json",
        json.dumps(
            {
                "private": True,
                "name": args.name,
                "version": "0.1.0",
                "packageManager": "pnpm@10.34.5",
                "scripts": {
                    "sdk": "openapi-typescript contracts/openapi.json -o web/src/generated/schema.d.ts",
                    "typecheck": "pnpm --dir web typecheck",
                    "build": "pnpm --dir web build",
                },
                "devDependencies": {"openapi-typescript": "7.13.0"},
            },
            indent=2,
        )
        + "\n",
    )
    write(root, "pnpm-workspace.yaml", "packages:\n  - web\n")
    write(
        root,
        "web/package.json",
        json.dumps(
            {
                "name": args.name + "-web",
                "private": True,
                "version": "0.1.0",
                "type": "module",
                "scripts": {
                    "dev": "vite --host 127.0.0.1",
                    "build": "vue-tsc --noEmit && vite build",
                    "typecheck": "vue-tsc --noEmit",
                },
                "dependencies": {
                    "vue": "3.5.47",
                    "vue-router": "4.6.4",
                    "@cmvue/ui": cmvue,
                    "@cmstack/sdk": sdk,
                },
                "devDependencies": {
                    "vite": "8.4.1",
                    "@vitejs/plugin-vue": "6.1.1",
                    "vue-tsc": "3.4.1",
                    "typescript": "5.9.3",
                },
            },
            indent=2,
        )
        + "\n",
    )
    write(
        root,
        ".npmrc",
        "store-dir=.tools/pnpm-store\nfetch-retries=2\nfetch-retry-maxtimeout=15000\n",
    )
    write(
        root,
        "web/tsconfig.json",
        json.dumps(
            {
                "compilerOptions": {
                    "target": "ES2022",
                    "module": "ESNext",
                    "moduleResolution": "Bundler",
                    "strict": True,
                    "skipLibCheck": True,
                    "lib": ["ES2022", "DOM", "DOM.Iterable"],
                    "types": ["vite/client"],
                    "noEmit": True,
                },
                "include": ["src/main.ts"],
            },
            indent=2,
        ),
    )
    write(
        root,
        "web/index.html",
        '<!doctype html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>'
        + args.name
        + '</title></head><body><div id="app"></div><script type="module" src="/src/main.ts"></script></body></html>\n',
    )
    write(
        root,
        "web/vite.config.ts",
        "import { defineConfig } from 'vite'\nimport vue from '@vitejs/plugin-vue'\nexport default defineConfig({ plugins: [vue()], build: { manifest: true }, server: { proxy: { '/api': 'http://127.0.0.1:8000' } } })\n",
    )
    write(
        root,
        "web/src/main.ts",
        "import { createApp } from 'vue'\nimport { createRouter, createWebHistory } from 'vue-router'\nimport { moduleRoutes } from './generated/routes'\nimport App from './App.vue'\nimport '@cmvue/ui/styles.css'\nimport './styles.css'\ncreateApp(App).use(createRouter({ history: createWebHistory(), routes: moduleRoutes })).mount('#app')\n",
    )
    write(
        root,
        "web/src/api.ts",
        "import { ref } from 'vue'\nexport const userRole = ref('')\nimport { createCMClient } from '@cmstack/sdk'\nimport type { paths } from './generated/schema'\nlet csrf = ''\nexport function setCSRF(value: string) { csrf = value }\nexport const api = createCMClient<paths>({ csrfToken: () => csrf })\n",
    )
    write(root, "web/src/App.vue", (TEMPLATES / "App.vue.txt").read_text(encoding="utf-8"))
    write(root, "web/src/styles.css", (TEMPLATES / "styles.css.txt").read_text(encoding="utf-8"))
    write(
        root,
        "AGENTS.md",
        """# Application working rules

Read cmstack.toml, PROJECT_MAP.md and project-map.json first.

- Search with `cmstack ai context search QUERY --max-files 5`. Exclude credentials and production data.
- Save `cmstack ai task start --scope src/app` to a fresh file under reports/ before edits. Repeat --scope for each permitted path. Run `cmstack ai task review reports/before.json` afterwards.
- Inspect `cmstack ai design inspect` before UI changes. Preserve accepted regions even in external editors.
- Preview `cmstack ai module generate spec.json` before adding `--write`. Edit application-owned source.
- Use `cmstack ai guard snapshot` and `guard preview` with a narrow `--scope`. Direct edits bypass Guard.
- Generate contracts and TypeScript from Pydantic with `cmstack contracts --sdk`. Do not edit generated files.
- Keep ownership, permission, CSRF, revocable sessions and FULL database durability.
- Explicit migrations only. Production changes require a backup and verified recovery.
- Production runs static files plus one API and its database. Node is a build tool.
- Keep Lite idle/peak under 150/250 MB, Standard under 350/500 MB, full cgroup accounting.
- Run `cmstack ai quality check PATH...` for changed files. Report skips. Use `--full` for all checks.
- Verify `cmstack doctor`, `cmstack contracts --check --sdk`, pytest and `cmstack build` for release.
""",
    )
    write(
        root,
        "GEMINI.md",
        "Follow [AGENTS.md](AGENTS.md). Use `cmstack ai --help` or the optional local "
        "`cmstack ai mcp` stdio adapter from this application root. Report unverified checks.\n",
    )
    write(
        root,
        "PROJECT_MAP.md",
        "# Project map\n\nGenerated project-map.json lists modules, operations and boundaries.\n\n| Concern | Source |\n| --- | --- |\n| Application factory | src/app/main.py |\n| Module declarations | modules/*.json |\n| User business code | src/app/modules, web/src/modules |\n| Installed schema | migrations, src/app/modules/*/migrations |\n| Generated API and SDK | contracts, web/src/generated |\n| Framework artifacts | vendor |\n",
    )
    write(
        root,
        ".gitignore",
        ".venv/\n.local/\n.tools/\n.cmstack/context-index.json\nnode_modules/\nweb/dist/\ndist/\nbuild/\n__pycache__/\n*.egg-info/\n.env\n*.db*\n",
    )
    write(
        root,
        "README.md",
        f"""# {args.name}

This independently generated application owns its modules, database and frontend.

```sh
python -m venv .venv
# Activate the virtual environment for your shell.
python -m pip install --require-hashes -r requirements-lite.lock
python -m pip install --no-deps {framework}
python -m pip install -e '.[dev]'
pnpm install
cmstack ai module generate --name inventory
cmstack ai module generate --name inventory --write
cmstack contracts --sdk
cmstack migrate
cmstack account --username owner --role admin
cmstack build
cmstack dev
```

Set CM_DATABASE_URL for PostgreSQL and use requirements-standard.lock. Production
uses CM_ENV=production, an HTTPS CM_ORIGIN, Nginx and explicit verified migrations.
No license is assigned to this application by default. Choose an SPDX license
with `cmstack create --license MIT` only when you have authority to do so, then
add the matching application license text. This is separate from CMStack Core's
license and from third-party component licenses. Update the supplied root
THIRD_PARTY_NOTICES.txt whenever your selected components change. `cmstack build`
includes that file in dist/application.tar.gz when present, and reports clearly
when it is absent. Review component wheel license metadata and frontend notices
before publishing the runtime archive.

`cmstack build` produces dist/application.tar.gz with wheels and static files.
The runtime archive requires Python and the database, plus Nginx for public TLS.
Node is required only during development/build. Keep runtime credentials outside Git.
Use cmstack backup and cmstack restore to verify recovery into a new target.
""",
    )
    write_context(root)
    print(f"Created independent application: {root}")
    print("See README.md for setup. Preview a module with cmstack ai module generate --name inventory")


def add_module(args):
    from sqlalchemy.engine import make_url

    from .config import Settings

    database = make_url(Settings.from_env().database_url).get_backend_name()
    if not re.fullmatch(IDENTIFIER, args.name):
        raise ValueError("Module name must use lowercase letters, digits and underscores")
    config = configuration()
    declarations = catalog()
    enabled = list(enabled_modules())
    manifests = list(config.get("modules", {}).get("manifests", []))
    if getattr(args, "manifest", None):
        if args.disable or args.enable or args.name in declarations:
            raise ValueError("Register a new module separately from enable/disable")
        path = args.manifest.resolve()
        if not path.is_relative_to(Path.cwd().resolve()) or not path.is_file():
            raise ValueError("Manifest must exist inside this application")
        module = ModuleManifest.model_validate_json(path.read_text(encoding="utf-8"))
        if module.id != args.name:
            raise ValueError("Manifest ID must match the registered name")
        order_modules(
            {**declarations, module.id: module},
            [*enabled, module.id],
            database,
        )
        write_module_state(
            config, [*enabled, module.id], [*manifests, path.relative_to(Path.cwd()).as_posix()]
        )
        write_context()
        return
    if args.disable or args.enable:
        if args.disable and args.enable or args.name not in declarations:
            raise ValueError("Choose --enable or --disable for a registered module")
        if args.disable:
            enabled = [name for name in enabled if name != args.name]
        elif args.name not in enabled:
            enabled.append(args.name)
        order_modules(declarations, enabled, database)
        write_module_state(config, enabled, manifests)
        write_context()
        return
    if args.name in declarations:
        raise ValueError("Module is already registered")
    from .module_install import generate_template
    manifest = generate_template(args.name, getattr(args, "template", None))
    manifests.append(manifest.as_posix())
    enabled.append(args.name)
    write_module_state(config, enabled, manifests)
    validate_project(database=database)
    write_context()
    print(f"Added {args.name} module. Run contracts --sdk and migrate explicitly.")
