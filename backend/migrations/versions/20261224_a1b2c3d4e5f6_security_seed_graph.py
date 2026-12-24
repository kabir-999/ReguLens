"""Append-only audit trigger, RBAC + authority seed data, Apache AGE graph, least-privilege grants.

Revision ID: a1b2c3d4e5f6
Revises: c9cf5b624686
Create Date: 2026-12-24
"""
from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import op

from app.graph.age import EDGE_TYPES, NODE_LABELS
from app.security.rbac import PERMISSIONS, ROLES

revision = "a1b2c3d4e5f6"
down_revision = "c9cf5b624686"
branch_labels = None
depends_on = None

AUTHORITIES = [
    ("RBI", "Reserve Bank of India", "https://www.rbi.org.in/", True),
    ("SEBI", "Securities and Exchange Board of India", "https://www.sebi.gov.in/", True),
    ("IRDAI", "Insurance Regulatory and Development Authority of India", "https://irdai.gov.in/", False),
]
GRAPH = "regulens"
APP_ROLE = "regulens_app"


def upgrade() -> None:
    conn = op.get_bind()

    # --- append-only audit log -------------------------------------------------
    op.execute("""
        CREATE OR REPLACE FUNCTION audit_logs_block_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only (% blocked)', TG_OP USING ERRCODE = 'insufficient_privilege';
        END; $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER audit_logs_no_update_delete BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION audit_logs_block_mutation();
    """)
    op.execute("""
        CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_block_mutation();
    """)

    # --- RBAC seed ---------------------------------------------------------------
    perm_ids = {}
    for key, desc in PERMISSIONS.items():
        pid = uuid.uuid4()
        perm_ids[key] = pid
        conn.execute(sa.text("INSERT INTO permissions (id, key, description) VALUES (:id, :k, :d)"),
                     {"id": pid, "k": key, "d": desc})
    for key, spec in ROLES.items():
        rid = uuid.uuid4()
        conn.execute(sa.text("INSERT INTO roles (id, key, name, description, rank) VALUES (:id, :k, :n, :d, :r)"),
                     {"id": rid, "k": key, "n": spec["name"], "d": spec["description"], "r": spec["rank"]})
        for perm in sorted(spec["permissions"]):
            conn.execute(sa.text("INSERT INTO role_permissions (role_id, permission_id) VALUES (:r, :p)"),
                         {"r": rid, "p": perm_ids[perm]})

    for code, name, site, auto in AUTHORITIES:
        conn.execute(sa.text("INSERT INTO regulatory_authorities (id, code, name, website, discovery_enabled) "
                             "VALUES (:id, :c, :n, :w, :a)"),
                     {"id": uuid.uuid4(), "c": code, "n": name, "w": site, "a": auto})

    # --- Apache AGE graph ----------------------------------------------------------
    has_age = conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'age'")).scalar()
    if has_age:
        exists = conn.execute(sa.text("SELECT 1 FROM ag_catalog.ag_graph WHERE name = :g"), {"g": GRAPH}).scalar()
        if not exists:
            conn.execute(sa.text("SELECT ag_catalog.create_graph(:g)"), {"g": GRAPH})
        for label in sorted(NODE_LABELS):
            conn.execute(sa.text("SELECT ag_catalog.create_vlabel(:g, :l)"), {"g": GRAPH, "l": label})
        for edge in sorted(EDGE_TYPES):
            conn.execute(sa.text("SELECT ag_catalog.create_elabel(:g, :l)"), {"g": GRAPH, "l": edge})
        for label in sorted(NODE_LABELS):
            # Unique-ish lookup index on the stable uid property for fast MERGE/MATCH.
            op.execute(f'CREATE INDEX IF NOT EXISTS "ix_{label.lower()}_uid" ON {GRAPH}."{label}" '
                       f"USING btree (ag_catalog.agtype_access_operator(properties, '\"uid\"'::ag_catalog.agtype))")

    # --- least-privilege runtime role (created by infrastructure init script) -------
    has_role = conn.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": APP_ROLE}).scalar()
    if has_role:
        op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
        op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_logs FROM {APP_ROLE}")
        op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
        op.execute(f"REVOKE INSERT, UPDATE, DELETE ON roles, permissions, role_permissions FROM {APP_ROLE}")
        if has_age:
            op.execute(f"GRANT USAGE ON SCHEMA ag_catalog TO {APP_ROLE}")
            op.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA ag_catalog TO {APP_ROLE}")
            op.execute(f"GRANT USAGE ON SCHEMA {GRAPH} TO {APP_ROLE}")
            op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {GRAPH} TO {APP_ROLE}")
            op.execute(f"GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {GRAPH} TO {APP_ROLE}")


def downgrade() -> None:
    conn = op.get_bind()
    has_age = conn.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'age'")).scalar()
    if has_age and conn.execute(sa.text("SELECT 1 FROM ag_catalog.ag_graph WHERE name = :g"), {"g": GRAPH}).scalar():
        conn.execute(sa.text("SELECT ag_catalog.drop_graph(:g, true)"), {"g": GRAPH})
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_update_delete ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_truncate ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_block_mutation()")
    op.execute("DELETE FROM role_permissions")
    op.execute("DELETE FROM roles")
    op.execute("DELETE FROM permissions")
    op.execute("DELETE FROM regulatory_authorities")
