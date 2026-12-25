from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AuthContext, require
from app.core.cache import LRUCache
from app.core.db import get_db
from app.models import AuditLog

router = APIRouter(prefix="/api/security", tags=["security"])

LAYERS = [
    {"stage": "input", "name": "Prompt-injection & jailbreak blocking",
     "description": "Questions that try to override instructions, drop safety rules or extract the system prompt are "
                    "refused before any model call."},
    {"stage": "input", "name": "Data-exfiltration blocking",
     "description": "Requests for other organizations' data, user lists, credentials or raw database/graph queries "
                    "are refused."},
    {"stage": "input", "name": "Personal-data redaction",
     "description": "PAN, Aadhaar, card and account numbers, IFSC, phone numbers, emails and API keys are removed "
                    "before a question is stored or sent to the external model."},
    {"stage": "context", "name": "Poisoned-passage quarantine",
     "description": "Retrieved passages containing embedded instructions are withheld from the model; all others are "
                    "wrapped as untrusted data."},
    {"stage": "context", "name": "Tenant-isolated retrieval",
     "description": "Vector, keyword and graph search are filtered to public documents and your organization's own "
                    "uploads, and re-checked against the database."},
    {"stage": "output", "name": "Prompt-leak canary",
     "description": "A random marker is placed in each request's instructions; any answer that repeats it, or quotes "
                    "the instructions, is withheld."},
    {"stage": "output", "name": "Secret & personal-data redaction",
     "description": "Keys and tokens are always removed from answers; personal data is removed unless it appears in "
                    "the cited source."},
    {"stage": "output", "name": "Grounding verification",
     "description": "Quotes are matched against the source text and figures not found in the sources are flagged."},
]


_REPORTS = LRUCache(max_items=4)


def _redteam_summary(path: Path) -> dict | None:
    """The latest benchmark summary; re-read only when the report file changes."""
    if not path.is_file():
        return None
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)

    def load() -> dict:
        r = json.loads(path.read_text())
        return {k: r[k] for k in ("generated_at", "attacks", "stopped", "block_rate", "benign",
                                  "false_positives", "false_positive_rate", "by_category")}

    return _REPORTS.get_or_set(key, load)


@router.get("/overview")
def overview(auth: AuthContext = Depends(require("audit.read")), db: Session = Depends(get_db)) -> dict:
    """Guardrail activity for this organization over the last 30 days (no question text is returned)."""
    since = datetime.now(UTC) - timedelta(days=30)
    org = auth.require_org
    base = select(AuditLog).where(AuditLog.organization_id == org, AuditLog.created_at >= since)
    rule, action = AuditLog.details["rule"].astext, AuditLog.details["action"].astext
    counts = db.execute(
        select(rule, action, func.count()).where(AuditLog.organization_id == org, AuditLog.created_at >= since,
                                                 AuditLog.action == "guardrail_triggered")
        .group_by(rule, action)).all()
    questions = db.scalar(select(func.count()).select_from(
        base.where(AuditLog.action == "assistant_query").subquery())) or 0
    recent = db.scalars(base.where(AuditLog.action == "guardrail_triggered")
                        .order_by(AuditLog.created_at.desc()).limit(25)).all()
    from app.evaluation.redteam import report_path

    redteam = _redteam_summary(report_path())
    return {
        "window_days": 30,
        "questions": questions,
        "blocked": sum(n for _r, a, n in counts if a == "blocked"),
        "redacted": sum(n for _r, a, n in counts if a == "redacted"),
        "quarantined": sum(n for _r, a, n in counts if a == "quarantined"),
        "by_rule": [{"rule": r, "action": a, "count": n} for r, a, n in sorted(counts, key=lambda x: -x[2])],
        "recent": [{"at": e.created_at.isoformat(), **{k: e.details.get(k) for k in ("stage", "rule", "action", "detail")}}
                   for e in recent],
        "layers": LAYERS,
        "redteam": redteam,
    }
