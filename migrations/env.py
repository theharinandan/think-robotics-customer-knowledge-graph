"""Alembic environment: uses SUTRA's configured engine (PostgreSQL or SQLite)."""
from __future__ import annotations

from alembic import context

from backend.database import get_engine
from backend.models import metadata

config = context.config
target_metadata = metadata


def run_migrations_offline() -> None:
    from backend.config import get_settings
    context.configure(url=get_settings().database_url, target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = config.attributes.get("engine") or get_engine()
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
