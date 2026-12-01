"""Alembic environment: points migrations at our models and our DATABASE_URL.

Commands (run from the repo root):
    .venv\\Scripts\\python.exe -m alembic upgrade head          # apply migrations
    .venv\\Scripts\\python.exe -m alembic revision --autogenerate -m "msg"   # new migration
"""
from logging.config import fileConfig

from alembic import context

from backend.app.core.config import settings
from backend.app.database.session import make_engine
from backend.app.models import Base  # importing registers all 19 tables

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# A test can override the URL with `-x db_url=...` or config.set_main_option.
db_url = context.get_x_argument(as_dictionary=True).get("db_url") or config.get_main_option(
    "sqlalchemy.url"
) or settings.database_url


def run_migrations_offline() -> None:
    """Emit SQL to stdout instead of running it (useful for review)."""
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=db_url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(db_url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite can't ALTER most things; batch mode rebuilds tables instead.
            render_as_batch=connection.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
