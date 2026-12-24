"""Append-only audit logging + security event logging."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.core.metrics import metrics
from app.models import AuditLog

log = get_logger("audit")


def audit(
    db: Session,
    action: str,
    *,
    actor_id: uuid.UUID | None = None,
    org_id: uuid.UUID | None = None,
    target_type: str | None = None,
    target_id: Any = None,
    ip: str | None = None,
    user_agent: str | None = None,
    severity: str = "info",
    details: dict | None = None,
) -> None:
    """Add an audit row to the current transaction (caller commits) and emit a structured log."""
    safe_details = {k: v for k, v in (details or {}).items() if "password" not in k and "token" not in k}
    db.add(
        AuditLog(
            organization_id=org_id,
            actor_user_id=actor_id,
            action=action,
            severity=severity,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            ip_address=ip if ip and ip != "unknown" and ip != "testclient" else None,
            user_agent=(user_agent or "")[:400] or None,
            details=safe_details,
        )
    )
    metrics.inc("audit_events_total", {"action": action})
    if severity in ("warning", "critical"):
        metrics.inc("security_events_total", {"type": action})
    log.info("audit", action=action, actor=str(actor_id) if actor_id else None,
             org=str(org_id) if org_id else None, target_type=target_type,
             target_id=str(target_id) if target_id else None, severity=severity)
