import os
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///.local/reference.db"
    origin: str = "http://127.0.0.1:8000"
    production: bool = False
    sqlite_journal: str = "DELETE"
    session_seconds: int = 8 * 3600
    pool_size: int = 2
    static_dir: Path | None = None
    enabled_modules: tuple[str, ...] = ("auth", "items")
    app_id: str = "reference"

    def __post_init__(self):
        if not 1 <= self.pool_size <= 8:
            raise ValueError("Connection pool must be bounded between 1 and 8")
        if not 60 <= self.session_seconds <= 86400:
            raise ValueError("Session lifetime must be between 60 and 86400 seconds")

    @classmethod
    def from_env(cls):
        environment = os.getenv("CM_ENV", "development")
        if environment not in {"development", "production", "test"}:
            raise ValueError("CM_ENV must be development, test, or production")
        production = environment == "production"
        origin = os.getenv("CM_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
        if production and not origin.startswith("https://"):
            raise ValueError("Production requires an HTTPS CM_ORIGIN")
        static = os.getenv("CM_STATIC_DIR")
        app_id = os.getenv("CM_APP_ID", "reference")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", app_id):
            raise ValueError("Invalid CM_APP_ID")
        return cls(
            database_url=os.getenv("CM_DATABASE_URL", "sqlite:///.local/reference.db"),
            origin=origin,
            production=production,
            sqlite_journal=os.getenv("CM_SQLITE_JOURNAL", "WAL" if production else "DELETE"),
            pool_size=int(os.getenv("CM_POOL_SIZE", "2")),
            static_dir=Path(static).resolve() if static else None,
            enabled_modules=tuple(os.getenv("CM_MODULES", "auth,items").split(",")),
            app_id=app_id,
        )
