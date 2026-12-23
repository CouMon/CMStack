from alembic import context
from cmstack.config import Settings
from cmstack.database import make_engine
from cmstack.project import migration_metadata

metadata = migration_metadata()

if context.is_offline_mode():
    context.configure(url=Settings.from_env().database_url, target_metadata=metadata,
                      literal_binds=True, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = make_engine(Settings.from_env())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata,
                          render_as_batch=connection.dialect.name == "sqlite", compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()
