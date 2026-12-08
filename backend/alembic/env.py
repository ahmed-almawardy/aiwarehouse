"""Alembic async environment; imports every mapped model for autogeneration."""
from logging.config import fileConfig
import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import settings
from app.db.base import Base
import app.models  # noqa: F401 - importing the package registers every mapped table

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

# The URL lives in Settings/.env and may contain percent-encoded credentials.
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
target_metadata = Base.metadata


def _configure_context(**kwargs):
    context.configure(
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_schemas=False,
        render_as_batch=False,
        **kwargs,
    )


def run_migrations_offline() -> None:
    raise SystemExit(
        "Offline Alembic SQL generation (--sql) is not supported: AI Warehouse revisions inspect the live schema "
        "to adopt databases created before Alembic. Run `alembic upgrade head` against PostgreSQL instead."
    )


def _run_sync_migrations(connection) -> None:
    _configure_context(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    try:
        async with connectable.connect() as connection:
            await connection.run_sync(_run_sync_migrations)
    finally:
        await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
