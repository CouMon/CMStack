import argparse
import json


def main():
    parser = argparse.ArgumentParser(prog="cmstack-files")
    commands = parser.add_subparsers(dest="command", required=True)
    backup = commands.add_parser("backup")
    backup.add_argument("destination")
    restore = commands.add_parser("restore")
    restore.add_argument("archive")
    restore.add_argument("--database", required=True)
    restore.add_argument("--storage", required=True)
    check = commands.add_parser("check")
    check.add_argument("--delete-orphans", action="store_true")
    args = parser.parse_args()
    from cmstack.project import validate_project

    if "files" not in {m.id for m in validate_project()}:
        parser.error("Files module is disabled")
    from cmstack.config import Settings
    from cmstack.database import make_engine

    from . import recovery
    from .storage import configured_storage

    settings = Settings.from_env()
    engine = make_engine(settings)
    try:
        if args.command == "backup":
            result = recovery.backup(engine, configured_storage(), args.destination)
        elif args.command == "restore":
            result = recovery.restore(settings.database_url, args.archive, args.database, args.storage)
        else:
            result = recovery.reconcile(engine, configured_storage(), args.delete_orphans)
        print(json.dumps(result))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
