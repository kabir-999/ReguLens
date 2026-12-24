"""LangGraph checkpoint tables, created by the schema owner.

The Impact agent checkpoints its state in PostgreSQL so it can pause for human approval. The
checkpointer's own `setup()` issues DDL, which the least-privilege runtime role must not be able
to do, so the tables are created here and the runtime role only gets DML on them.

Revision ID: d4e5f6a7b8c9
Revises: a1b2c3d4e5f6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4e5f6a7b8c9"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None

APP_ROLE = "regulens_app"
TABLES = ("checkpoint_migrations", "checkpoints", "checkpoint_blobs", "checkpoint_writes")


def upgrade() -> None:
    from langgraph.checkpoint.postgres import PostgresSaver

    bind = op.get_bind()
    # The checkpointer's migrations include statements that cannot run inside a transaction
    # (e.g. CREATE INDEX CONCURRENTLY), so they use their own autocommit connection with the
    # same (owner) credentials as this migration.
    url = bind.engine.url.render_as_string(hide_password=False).replace("postgresql+psycopg://", "postgresql://")
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()
    if bind.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}).scalar():
        for table in TABLES:
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")


def downgrade() -> None:
    for table in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
