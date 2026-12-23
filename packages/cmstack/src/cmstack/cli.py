import argparse
import json
import os
import sqlite3
import tomllib
from importlib import import_module
from pathlib import Path

from . import __version__


def _add_workspace_option(parser, flag="--workspace"):
    """Allow a workspace flag both before and after an ``ai`` subcommand."""
    parser.add_argument(
        flag,
        dest="workspace_root",
        type=Path,
        default=argparse.SUPPRESS,
        help="Development workspace root (all paths must remain inside it)",
    )


def _build_ai_parser(parent):
    ai = parent.add_parser("ai", help="Local development AI tools")
    _add_workspace_option(ai)
    ai.set_defaults(workspace_root=Path("."))
    commands = ai.add_subparsers(dest="ai_command", required=True)

    context = commands.add_parser("context", help="Build and search local context")
    context_commands = context.add_subparsers(dest="context_command", required=True)
    for name in ("index", "status"):
        command = context_commands.add_parser(name)
        command.add_argument("--diagnostics", action="store_true")
        _add_workspace_option(command)
    search = context_commands.add_parser("search")
    search.add_argument("query", nargs="?")
    search.add_argument("--query", dest="query_option")
    search.add_argument("--category", dest="categories", action="append")
    search.add_argument("--max-files", type=int, default=8)
    search.add_argument("--max-chars", type=int, default=12_000)
    search.add_argument("--excerpt-chars", type=int, default=900)
    search.add_argument("--diagnostics", action="store_true", help="Include phase timings and counts")
    _add_workspace_option(search)

    task = commands.add_parser("task", help="Compare workspace scope, contracts and accepted regions")
    task_commands = task.add_subparsers(dest="task_command", required=True)
    before = task_commands.add_parser("start", help="Print a baseline before editing")
    before.add_argument("--scope", dest="allowed_paths", action="append", required=True)
    before.add_argument("--contract", dest="contracts", action="append")
    _add_workspace_option(before)
    after = task_commands.add_parser("review", help="Review changes against a trusted baseline")
    after.add_argument("baseline", help="Task start JSON path or '-' for stdin")
    _add_workspace_option(after)

    module = commands.add_parser("module", help="Generate an application module")
    module_commands = module.add_subparsers(dest="module_command", required=True)
    generate = module_commands.add_parser("generate")
    direct_generate = commands.add_parser("generate-module", help="Generate an application module")
    for command in (generate, direct_generate):
        command.add_argument(
            "declaration", nargs="?", help="JSON declaration path or '-' for stdin"
        )
        command.add_argument("--input")
        command.add_argument("--name", help="Preview a starter module with one name field")
        mode = command.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="Preview only (default)")
        mode.add_argument("--write", action="store_true", help="Create the proposed module")
        _add_workspace_option(command)

    guard = commands.add_parser("guard", help="Review contained source changes")
    guard_commands = guard.add_subparsers(dest="guard_command", required=True)
    snapshot = guard_commands.add_parser("snapshot")
    snapshot.add_argument("paths", nargs="*")
    snapshot.add_argument("--input", dest="input")
    snapshot.add_argument("--scope", dest="allowed_paths", action="append")
    _add_workspace_option(snapshot)
    preview = guard_commands.add_parser("preview")
    preview.add_argument("path", nargs="?")
    preview.add_argument("--snapshot", help="Snapshot JSON path or '-' for stdin")
    preview.add_argument("--input", dest="input")
    preview.add_argument("--new-text")
    preview.add_argument("--new-file")
    preview.add_argument("--write", action="store_true")
    preview.add_argument("--scope", dest="allowed_paths", action="append")
    _add_workspace_option(preview)
    drift = guard_commands.add_parser(
        "check", help="Check contract hashes and dependency proposals"
    )
    drift.add_argument("paths", nargs="*")
    drift.add_argument("--snapshot")
    drift.add_argument("--input")
    drift.add_argument("--proposals", help="JSON file mapping proposal names to dependencies")
    drift.add_argument("--scope", dest="allowed_paths", action="append")
    _add_workspace_option(drift)

    quality = commands.add_parser("quality", help="Run repository-defined quality checks")
    quality_commands = quality.add_subparsers(dest="quality_command", required=True)
    check = quality_commands.add_parser("check")
    check.add_argument("changed_paths", nargs="*", default=[])
    check.add_argument("--path", dest="extra_paths", action="append", default=[])
    check.add_argument("--input", dest="input")
    check.add_argument("--full", action="store_true", default=None)
    _add_workspace_option(check)

    design = commands.add_parser("design", help="Inspect application-owned design inputs")
    design_commands = design.add_subparsers(dest="design_command", required=True)
    inspect = design_commands.add_parser("inspect")
    inspect.add_argument("--tokens", "--tokens-path", dest="tokens_path")
    inspect.add_argument("--spec", "--spec-path", dest="spec_path")
    inspect.add_argument("--regions", "--regions-path", dest="regions_path")
    inspect.add_argument("--input", dest="input")
    _add_workspace_option(inspect)
    design_import = design_commands.add_parser("import", help="Import approved local JSON")
    design_import.add_argument("source")
    design_import.add_argument("--overwrite", action="store_true")
    _add_workspace_option(design_import)
    accept = design_commands.add_parser("accept", help="Protect a file or inclusive line range")
    accept.add_argument("path")
    accept.add_argument("--start-line", type=int)
    accept.add_argument("--end-line", type=int)
    accept.add_argument("--reason", default="")
    _add_workspace_option(accept)

    lab = commands.add_parser("lab", help="Record repeatable efficiency trials")
    lab_commands = lab.add_subparsers(dest="lab_command", required=True)
    lab_list_parser = lab_commands.add_parser("list")
    _add_workspace_option(lab_list_parser)
    start = lab_commands.add_parser("start")
    start.add_argument("task")
    start.add_argument("--run-id", required=True)
    start.add_argument("--workspace", dest="target_workspace", required=True)
    start.add_argument("--context-file", dest="context_files", action="append", default=[])
    start.add_argument("--interventions", type=int)
    start.add_argument("--output", required=True)
    _add_workspace_option(start, flag="--workspace-root")
    finish = lab_commands.add_parser("finish")
    finish.add_argument("run_file")
    finish.add_argument(
        "--acceptance", choices=["PASS", "FAIL", "UNVERIFIED"], default="UNVERIFIED"
    )
    finish.add_argument("--test", dest="tests", action="append", default=[])
    finish.add_argument("--check", dest="checks", action="append", default=[])
    counts = finish.add_mutually_exclusive_group()
    counts.add_argument("--interventions", type=int)
    counts.add_argument("--interventions-unknown", action="store_true")
    finish.add_argument("--model-tokens", type=int)
    _add_workspace_option(finish)

    mcp = commands.add_parser("mcp", help="Serve the same tools over stdio JSON-RPC")
    _add_workspace_option(mcp)
    return ai


def _ai_arguments(args):
    """Convert argparse's namespace into the shared tool argument mapping."""
    values = vars(args).copy()
    if args.ai_command == "context":
        if args.context_command == "search":
            values["query"] = args.query_option or args.query
        return f"context.{args.context_command}", values
    if args.ai_command == "module":
        if args.module_command != "generate":
            raise ValueError(f"Unknown module command: {args.module_command}")
        return "module.generate", values
    if args.ai_command == "generate-module":
        return "generate-module", values
    if args.ai_command == "guard":
        return f"guard.{args.guard_command}", values
    if args.ai_command == "task":
        return f"task.{args.task_command}", values
    if args.ai_command == "quality":
        values["changed_paths"] = list(args.changed_paths) + list(args.extra_paths)
        return "quality.check", values
    if args.ai_command == "design":
        return f"design.{args.design_command}", values
    if args.ai_command == "lab":
        return f"lab.{args.lab_command}", values
    raise ValueError(f"Unknown AI command: {args.ai_command}")


def _dispatch_ai(args) -> int:
    import sys

    from .ai_tools import run_tool, tool_specs
    from .context_engine import _redact_secrets

    root = Path(getattr(args, "workspace_root", Path("."))).expanduser().resolve()
    try:
        if args.ai_command == "mcp":
            from .mcp_stdio import StdioMCPServer

            StdioMCPServer(tool_specs(root)).serve(sys.stdin.buffer, sys.stdout.buffer)
            return 0
        if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        name, values = _ai_arguments(args)
        values.pop("workspace_root", None)
        for key in ("input", "declaration", "snapshot", "proposals", "baseline"):
            if values.get(key) == "-":
                values[key] = json.load(getattr(sys.stdin, "buffer", sys.stdin))
        result = run_tool(name, values, root)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        message = _redact_secrets(str(exc)) if not hasattr(exc, "errors") else "Invalid declaration"
        print(
            json.dumps(
                {"error": {"type": type(exc).__name__, "message": message}}, ensure_ascii=False
            )
        )
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if name in {"quality.check", "guard.check", "task.review"} and result["status"] != "PASS":
        return 1
    return 0


def application_entry(name):
    config = tomllib.loads(Path("cmstack.toml").read_text(encoding="utf-8"))
    return config["application"][name]


def resolve(entry):
    module, attribute = entry.split(":", 1)
    return getattr(import_module(module), attribute)


def main():
    parser = argparse.ArgumentParser(prog="cmstack")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    _build_ai_parser(commands)
    commands.add_parser("doctor")
    create = commands.add_parser("create", aliases=["init"], help="Create an independent application")
    create.add_argument("directory", type=Path)
    create.add_argument("--name", help="Defaults to the directory name when it is a valid project ID")
    create.add_argument("--license", help="Optional application SPDX identifier or expression")
    create.add_argument("--framework-wheel", type=Path)
    create.add_argument("--cmvue-package", type=Path)
    create.add_argument("--sdk-package", type=Path)
    add = commands.add_parser("add-module")
    add.add_argument("name")
    add.add_argument(
        "--manifest", type=Path, help="Register an application-owned ModuleManifest JSON"
    )
    add.add_argument("--disable", action="store_true")
    add.add_argument("--enable", action="store_true")
    add.add_argument("--template", type=Path)
    install = commands.add_parser("install-module")
    install.add_argument("wheel", type=Path)
    dev = commands.add_parser("dev")
    dev.add_argument("--host", default="127.0.0.1")
    dev.add_argument("--port", type=int, default=8000)
    dev.add_argument("--reload", action="store_true")
    commands.add_parser("build")
    benchmark = commands.add_parser("benchmark")
    benchmark.add_argument("arguments", nargs=argparse.REMAINDER)
    account = commands.add_parser("account")
    account.add_argument("--username", required=True)
    account.add_argument("--role", choices=["user", "admin"], default="user")
    migrate = commands.add_parser("migrate")
    migrate.add_argument("--config", default="alembic.ini")
    migrate.add_argument("--check", action="store_true")
    migrate.add_argument("--backup", type=Path)
    backup = commands.add_parser("backup")
    backup.add_argument("destination", type=Path)
    restore = commands.add_parser("restore")
    restore.add_argument("archive", type=Path)
    restore.add_argument("--destination", required=True)
    seed = commands.add_parser("seed")
    seed.add_argument("--username", default="owner")
    seed.add_argument("--role", choices=["user", "admin"], default="user")
    seed.add_argument("--items", type=int, default=12)
    seed.add_argument("--benchmark", action="store_true")
    seed.add_argument("--credentials", default=".local/credentials.json")
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--static")
    serve.add_argument(
        "--no-access-log",
        action="store_true",
        help="Leave request logging to the reverse proxy. Application logs remain enabled.",
    )
    contracts = commands.add_parser("contracts")
    contracts.add_argument("--check", action="store_true")
    contracts.add_argument("--sdk", action="store_true")
    contracts.add_argument("--against", type=Path)
    args, remaining = parser.parse_known_args()
    if remaining and args.command != "benchmark":
        parser.error("unrecognized arguments: " + " ".join(remaining))
    if args.command == "ai":
        return _dispatch_ai(args)
    if args.command in {"create", "init"}:
        from .scaffold import create_project

        create_project(args)
    elif args.command == "add-module":
        from .scaffold import add_module

        add_module(args)
    elif args.command == "install-module":
        from types import SimpleNamespace

        from .module_install import install_wheel
        from .scaffold import add_module

        path = install_wheel(args.wheel)
        add_module(SimpleNamespace(name=path.stem, manifest=path, enable=False, disable=False))
    elif args.command == "build":
        from .build import build_project

        build_project()
    elif args.command == "benchmark":
        # Forward benchmark options in their original order to the existing adapter.
        import sys

        from .benchmark import main as benchmark_main

        benchmark_main(sys.argv[2:])
    elif args.command == "doctor":
        from .config import Settings
        from .database import sqlite_wal_fixed
        from .project import catalog, configuration, enabled_modules, validate_project

        s = Settings.from_env()
        print(
            json.dumps(
                {
                    "cmstack": __version__,
                    "python": os.sys.version.split()[0],
                    "sqlite": sqlite3.sqlite_version,
                    "sqlite_wal_fixed": sqlite_wal_fixed(),
                    "journal": s.sqlite_journal,
                    "production": s.production,
                    "project": configuration().get("project", {}),
                    "modules": [
                        m.id
                        for m in validate_project(
                            database="postgresql"
                            if s.database_url.startswith("postgresql")
                            else "sqlite"
                        )
                    ],
                    "registered_modules": list(catalog()),
                    "enabled_modules": enabled_modules(),
                    "linux_cgroup": Path("/sys/fs/cgroup/cgroup.controllers").exists(),
                    "required_production_services": [
                        "nginx",
                        "python",
                        "postgresql (Standard only)",
                    ],
                },
                indent=2,
            )
        )
    elif args.command == "migrate":
        from alembic import command

        from .config import Settings
        from .project import migration_config
        from .recovery import verify_receipt

        settings = Settings.from_env()
        if args.check:
            command.check(migration_config(args.config))
        else:
            if settings.production:
                if not args.backup:
                    raise SystemExit(
                        "Production migration requires --backup with verified recovery"
                    )
                verify_receipt(settings.database_url, args.backup)
            command.upgrade(migration_config(args.config), "heads")
    elif args.command in {"backup", "restore"}:
        from .config import Settings
        from .recovery import backup_database, restore_database

        url = Settings.from_env().database_url
        receipt = (
            backup_database(url, args.destination)
            if args.command == "backup"
            else restore_database(url, args.archive, args.destination)
        )
        print(json.dumps(receipt, indent=2))
    elif args.command == "account":
        resolve(application_entry("account"))(args)
    elif args.command == "seed":
        resolve(application_entry("seed"))(args)
    elif args.command in {"serve", "dev"}:
        if args.command == "dev" and os.getenv("CM_ENV") == "production":
            raise SystemExit("Development server cannot run with CM_ENV=production")
        config = tomllib.loads(Path("cmstack.toml").read_text(encoding="utf-8"))
        static = getattr(args, "static", None) or config.get("frontend", {}).get("dist", "web/dist")
        if Path(static).is_dir():
            os.environ["CM_STATIC_DIR"] = str(Path(static).resolve())
        import uvicorn

        uvicorn.run(
            application_entry("factory"),
            factory=True,
            host=args.host,
            port=args.port,
            workers=1,
            loop="asyncio",
            http="h11",
            proxy_headers=True,
            forwarded_allow_ips="127.0.0.1",
            limit_concurrency=512,
            timeout_keep_alive=5,
            access_log=not getattr(args, "no_access_log", False),
            reload=getattr(args, "reload", False),
        )
    elif args.command == "contracts":
        from .context import write_context
        from .contracts import export_contract
        from .project import configuration

        export_contract(
            resolve(application_entry("factory")),
            configuration().get("contracts", {}),
            check=args.check,
            sdk=args.sdk,
            against=args.against,
        )
        write_context(check=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
