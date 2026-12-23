import argparse
import json


def main():
    parser = argparse.ArgumentParser(prog="cmstack-tasks")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--once", action="store_true")
    start.add_argument("--worker-id")
    start.add_argument("--poll-seconds", type=float, default=1)
    start.add_argument("--lease-seconds", type=int, default=30)
    stop = commands.add_parser("stop")
    stop.add_argument("worker_id")
    commands.add_parser("handlers")
    args = parser.parse_args()
    from .registry import handlers

    registry = handlers()  # Reject disabled module before importing worker/runtime models.
    if args.command == "handlers":
        print(json.dumps(sorted(registry)))
        return
    from cmstack.config import Settings
    from cmstack.database import make_engine

    from .worker import TaskWorker, request_stop

    engine = make_engine(Settings.from_env())
    try:
        if args.command == "stop":
            request_stop(engine, args.worker_id)
        else:
            worker = TaskWorker(engine, worker_id=args.worker_id, poll_seconds=args.poll_seconds,
                                lease_seconds=args.lease_seconds)
            print(json.dumps({"worker_id": worker.id}), flush=True)
            worker.run(once=args.once)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
