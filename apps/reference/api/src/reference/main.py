"""Reference application owns its module catalog and migration history."""

from dataclasses import replace

from cmstack.application import create_application
from cmstack.config import Settings
from cmstack.project import catalog, enabled_modules

SCHEMA_HEAD = "0001_baseline"


def create_app(settings: Settings | None = None):
    if settings is None:
        settings = replace(Settings.from_env(), enabled_modules=enabled_modules())
    return create_application(settings, catalog(), {SCHEMA_HEAD}, title="CMStack Reference")
