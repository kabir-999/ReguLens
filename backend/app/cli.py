"""Operator CLI.

    python -m app.cli create-superadmin --email admin@example.com --name "Platform Admin" --org "Platform"
    python -m app.cli grant-superadmin --email someone@example.com
    python -m app.cli revoke-superadmin --email someone@example.com
    python -m app.cli reindex-all          # queue re-embedding of every indexed version (after restore / model change)
    python -m app.cli rebuild-graph        # recreate the AGE graph from relational data (after restore); run as schema owner

The password is read interactively (never from argv, which leaks into shell history and
process listings), or from the REGULENS_ADMIN_PASSWORD environment variable for automation.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import UTC, datetime

from app.core.db import get_sessionmaker
from app.security.tokens import validate_password_strength
from app.services import auth_service as svc
from app.services.audit import audit


def _password(email: str) -> str:
    pw = os.environ.get("REGULENS_ADMIN_PASSWORD")
    if not pw:
        pw = getpass.getpass("Password: ")
        if pw != getpass.getpass("Confirm password: "):
            sys.exit("Passwords do not match.")
    problems = validate_password_strength(pw, email)
    if problems:
        sys.exit(" ".join(problems))
    return pw


def create_superadmin(email: str, name: str, org: str) -> None:
    db = get_sessionmaker()()
    try:
        if svc.find_user_by_email(db, email):
            sys.exit("A user with that email already exists. Use grant-superadmin instead.")
        user, _token = svc.create_user_with_org(db, name, email, _password(email), org)
        user.is_superadmin = True
        user.email_verified_at = datetime.now(UTC)  # operator-created account; email ownership asserted by the operator
        audit(db, "superadmin_created", actor_id=None, target_type="user", target_id=user.id, severity="critical",
              details={"via": "cli"})
        db.commit()
        print(f"Super admin created: {user.email}")
    finally:
        db.close()


def set_superadmin(email: str, value: bool) -> None:
    db = get_sessionmaker()()
    try:
        user = svc.find_user_by_email(db, email)
        if user is None:
            sys.exit("No user with that email.")
        user.is_superadmin = value
        if not value:
            svc.revoke_all_sessions(db, user.id)
        audit(db, "superadmin_granted" if value else "superadmin_revoked", actor_id=None, target_type="user",
              target_id=user.id, severity="critical", details={"via": "cli"})
        db.commit()
        print(f"{'Granted' if value else 'Revoked'} super admin for {user.email}")
    finally:
        db.close()


def reindex_all() -> None:
    from sqlalchemy import select

    from app.models import DocumentVersion
    from app.workers.queue import enqueue

    db = get_sessionmaker()()
    try:
        ids = db.scalars(select(DocumentVersion.id).where(DocumentVersion.status == "indexed")).all()
        for vid in ids:
            enqueue(db, "reindex", payload={"version_id": str(vid)})
        db.commit()
        print(f"Queued {len(ids)} reindex job(s)")
    finally:
        db.close()


def refresh_metadata(authority: str | None = None) -> None:
    """Re-extract titles and topics from each stored PDF (after improving the extractors), then
    queue a re-embed for documents whose title changed, since titles are part of the embedded text.
    Titles that came from a regulator feed (documents with a source URL) are kept."""
    from sqlalchemy import select

    from app.ingestion.metadata import extract_metadata
    from app.ingestion.pdf import extract_pdf
    from app.models import DocumentVersion, RegulatoryAuthority, RegulatoryDocument
    from app.security.uploads import resolve_storage_path
    from app.workers.queue import enqueue

    db = get_sessionmaker()()
    try:
        stmt = select(RegulatoryDocument).join(RegulatoryAuthority)
        if authority:
            stmt = stmt.where(RegulatoryAuthority.code == authority)
        retitled = retagged = 0
        for doc in db.scalars(stmt).all():
            v = db.get(DocumentVersion, doc.current_version_id) if doc.current_version_id else None
            if v is None or v.status != "indexed":
                continue
            pages = [(p.number, p.text) for p in extract_pdf(resolve_storage_path(v.storage_path).read_bytes()).pages]
            meta = extract_metadata(pages)
            if meta.topics != (doc.topics or []):
                doc.topics = meta.topics
                retagged += 1
            if meta.title and meta.title != doc.title and not doc.source_url:  # feed titles are authoritative
                doc.title = meta.title[:1000]
                enqueue(db, "reindex", payload={"version_id": str(v.id)})
                retitled += 1
        db.commit()
        print(f"Updated topics on {retagged} and titles on {retitled} document(s); queued {retitled} re-embed job(s).")
        print("Run 'python -m app.cli rebuild-graph' afterwards to refresh topic links in the graph.")
    finally:
        db.close()


def rebuild_graph(app_role: str = "regulens_app") -> None:
    """Create the graph if missing, re-project every document, and grant the runtime role access.

    Needs the schema-owner role (the `migrate` service's credentials): creating a graph creates a schema.
    """
    import re

    from sqlalchemy import text

    from app.graph.age import AGEGraph
    from app.graph.sync import rebuild_all

    db = get_sessionmaker()()
    try:
        g = AGEGraph(db)
        g.ensure_graph()
        db.commit()
        result = rebuild_all(db)
        db.commit()
        if not re.fullmatch(r"[a-z_][a-z0-9_]{2,62}", g.graph):
            raise SystemExit("Invalid graph name")
        if db.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": app_role}).scalar():
            # Identifiers cannot be bound parameters: compose them with psycopg's identifier quoting.
            from psycopg import sql

            grants = ("GRANT USAGE ON SCHEMA {schema} TO {role}",
                      "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {role}",
                      "GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA {schema} TO {role}")
            with db.connection().connection.cursor() as cur:
                for template in grants:
                    cur.execute(sql.SQL(template).format(schema=sql.Identifier(g.graph), role=sql.Identifier(app_role)))
            db.commit()
        audit(db, "graph_rebuilt_cli", severity="warning", details=result)
        db.commit()
        print(f"Graph rebuilt: {result}")
    finally:
        db.close()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-superadmin")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--org", default="Platform Administration")
    for name in ("grant-superadmin", "revoke-superadmin"):
        sub.add_parser(name).add_argument("--email", required=True)
    sub.add_parser("reindex-all")
    sub.add_parser("rebuild-graph")
    sub.add_parser("refresh-metadata").add_argument("--authority", choices=["RBI", "SEBI", "IRDAI"])
    a = p.parse_args(argv)
    if a.cmd == "reindex-all":
        reindex_all()
    elif a.cmd == "refresh-metadata":
        refresh_metadata(a.authority)
    elif a.cmd == "rebuild-graph":
        rebuild_graph()
    elif a.cmd == "create-superadmin":
        create_superadmin(a.email, a.name, a.org)
    else:
        set_superadmin(a.email, a.cmd == "grant-superadmin")


if __name__ == "__main__":
    main()
