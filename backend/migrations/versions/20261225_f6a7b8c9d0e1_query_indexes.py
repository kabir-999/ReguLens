"""Indexes for the columns the app filters and sorts by: conversations, chat history, audit events, document list.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
"""

from __future__ import annotations

from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_investigations_user_kind_updated", "investigations", ["user_id", "kind", "updated_at"]),
    ("ix_findings_investigation_created", "investigation_findings", ["investigation_id", "created_at"]),
    ("ix_audit_org_action_created", "audit_logs", ["organization_id", "action", "created_at"]),
    ("ix_regdoc_updated_at", "regulatory_documents", ["updated_at"]),
)


def upgrade() -> None:
    for name, table, cols in INDEXES:
        op.create_index(name, table, cols)


def downgrade() -> None:
    for name, table, _cols in reversed(INDEXES):
        op.drop_index(name, table_name=table)
