"""Job kinds for RBI alerts: 'rbi_alerts' (read the feed) and 'rbi_alert' (one circular awaiting upload).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""

from __future__ import annotations

from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None

OLD_TYPES = ("discover", "ingest_url", "ingest_upload", "reindex", "graph_rebuild")
NEW_TYPES = (*OLD_TYPES, "rbi_alerts", "rbi_alert")
OLD_STATUSES = ("queued", "running", "succeeded", "failed", "duplicate", "cancelled")
NEW_STATUSES = (*OLD_STATUSES, "awaiting_upload")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({','.join(repr(v) for v in values)})"


def _replace(types: tuple[str, ...], statuses: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_ingestion_jobs_job_type"), "ingestion_jobs", type_="check")
    op.drop_constraint(op.f("ck_ingestion_jobs_status"), "ingestion_jobs", type_="check")
    op.create_check_constraint(op.f("ck_ingestion_jobs_job_type"), "ingestion_jobs", _in("job_type", types))
    op.create_check_constraint(op.f("ck_ingestion_jobs_status"), "ingestion_jobs", _in("status", statuses))


def upgrade() -> None:
    _replace(NEW_TYPES, NEW_STATUSES)


def downgrade() -> None:
    op.execute("DELETE FROM ingestion_jobs WHERE job_type IN ('rbi_alerts','rbi_alert')")
    _replace(OLD_TYPES, OLD_STATUSES)
