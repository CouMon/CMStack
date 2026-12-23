import json
import os
import secrets
import time
import uuid
from pathlib import Path

from cmstack.config import Settings
from cmstack.database import make_engine, session_factory
from sqlalchemy import func, select

from .auth import hasher
from .models import Item, User


def seed_data(args):
    settings = Settings.from_env()
    if settings.production:
        raise SystemExit("Reference seed is development/benchmark only")
    password = os.getenv("CM_SEED_PASSWORD") or secrets.token_urlsafe(18)
    if len(password) < 12 or len(password) > 128:
        raise SystemExit("Seed password length must be 12..128 characters")
    engine = make_engine(settings)
    with session_factory(engine)() as db:
        if db.scalar(select(func.count()).select_from(User)):
            raise SystemExit(
                "Seed requires a migrated empty database; existing data was not changed"
            )
        count = 100 if args.benchmark else 1
        total = 10000 if args.benchmark else args.items
        encoded = hasher.hash(password)
        for n in range(count):
            uid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"cmstack/user/{n}"))
            db.add(
                User(
                    id=uid,
                    username=args.username.lower() if n == 0 else f"bench{n}",
                    password_hash=encoded,
                    role=args.role if n == 0 else "user",
                )
            )
        db.flush()
        for n in range(total):
            db.add(
                Item(
                    id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"cmstack/item/{n}")),
                    owner_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"cmstack/user/{n % count}")),
                    title=f"Reference item {n:05}",
                    description="x" * 1024,
                    status="open",
                    created_at=1700000000,
                    updated_at=1700000000,
                )
            )
        db.commit()
    engine.dispose()
    path = Path(args.credentials)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "username": args.username,
                "password": password,
                "created_at": int(time.time()),
                "benchmark": args.benchmark,
            }
        ),
        encoding="utf-8",
    )
    if os.name != "nt":
        path.chmod(0o600)
    print(f"Seeded {count} users and {total} items. Local credentials: {path}")
