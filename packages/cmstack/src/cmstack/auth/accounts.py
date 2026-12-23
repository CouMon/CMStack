"""Offline account provisioning. No default production credentials or public admin endpoint."""

import getpass
import os
import uuid

from sqlalchemy import select

from cmstack.config import Settings
from cmstack.database import make_engine, session_factory

from .models import User
from .router import hasher
from .schemas import LoginIn


def create_account(args):
    password = os.getenv("CM_ACCOUNT_PASSWORD") or getpass.getpass("New account password: ")
    if not 12 <= len(password) <= 128:
        raise SystemExit("Password must contain 12..128 characters")
    validated = LoginIn(username=args.username, password=password)
    engine = make_engine(Settings.from_env())
    with session_factory(engine)() as db:
        if db.scalar(select(User).where(User.username == validated.username.lower())):
            raise SystemExit("Account already exists; existing credentials were not changed")
        db.add(
            User(
                id=str(uuid.uuid4()),
                username=validated.username.lower(),
                password_hash=hasher.hash(password),
                role=args.role,
            )
        )
        db.commit()
    engine.dispose()
    print("Account created; password was not logged.")
