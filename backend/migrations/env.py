"""Alembic environment. Uses MIGRATION_DATABASE_URL (schema owner) if set, else DATABASE_URL."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine, pool

from app.models import Base

config = context.config
target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    # Never touch Apache AGE catalog objects or graph schemas.
    if type_ == "table" and (name.startswith("ag_") or getattr(obj, "schema", None) not in (None, "public")):
        return False
    if type_ == "index" and reflected and compare_to is None and name and name.startswith("ag_"):  # noqa: SIM103
        return False
    return True


def _url() -> str:
    url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        from app.core.config import get_settings

        url = get_settings().sqlalchemy_url
    return url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool,
                           connect_args={"options": "-c search_path=public,ag_catalog"})
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True,
                          include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
