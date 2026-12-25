from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.research import run_research
from app.agents.runtime import AgentContext
from app.api.deps import AuthContext, get_auth, parse_uuid, require, user_rate_limit
from app.core.cache import LRUCache
from app.core.config import get_settings
from app.core.db import get_db
from app.models import Investigation, InvestigationFinding
from app.security.guardrails import screen_question
from app.services.audit import audit

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    investigation_id: str | None = None
    authorities: list[str] = Field(default_factory=list, max_length=3)
    document_types: list[str] = Field(default_factory=list, max_length=8)


def _get_inv(db: Session, inv_id: str, auth: AuthContext) -> Investigation:
    inv = db.get(Investigation, parse_uuid(inv_id, "conversation"))
    if inv is None or inv.organization_id != auth.org_id:
        raise HTTPException(404, "Conversation not found")
    return inv


def blocked_result(message: str, events: list[dict]) -> dict:
    from app.agents.research import DISCLAIMER

    return {"answer": message, "mode": "blocked", "claims": [], "uncertainties": [], "needs_human_verification": [],
            "insufficient_evidence": False, "sources": [], "retrieval": {}, "warnings": [], "guardrails": events,
            "verification": {"status": "no_claims", "explicit_claims": 0, "verified_explicit_claims": 0,
                             "issues": [], "unsupported_figures": []}, "disclaimer": DISCLAIMER}


@router.post("/ask")
def ask(body: AskIn, auth: AuthContext = Depends(require("assistant.use")),
        _rl: AuthContext = Depends(user_rate_limit("assistant", get_settings().assistant_rate_limit_per_minute)),
        db: Session = Depends(get_db)) -> dict:
    org_id = auth.require_org
    if body.investigation_id:
        inv = _get_inv(db, body.investigation_id, auth)
    else:
        inv = Investigation(organization_id=org_id, user_id=auth.user.id, title=screen_question(body.question).question[:120],
                            kind="research")
        db.add(inv)
        db.flush()
    # Input guardrail: decide before anything is stored or sent to a model; keep only the redacted text.
    verdict = screen_question(body.question)
    question = verdict.question
    history = [{"role": f.role, "content": f.content} for f in db.scalars(
        select(InvestigationFinding).where(InvestigationFinding.investigation_id == inv.id)
        .order_by(InvestigationFinding.created_at.desc()).limit(6)).all()][::-1]
    db.add(InvestigationFinding(organization_id=org_id, investigation_id=inv.id, role="user", content=question))
    db.commit()

    if verdict.blocked:
        result = blocked_result(verdict.message or "This request was blocked.", [e.as_dict() for e in verdict.events])
    else:
        ctx = AgentContext(db=db, org_id=org_id, user_id=auth.user.id, agent="research")
        try:
            result = run_research(ctx, question, history, {"authorities": body.authorities,
                                                           "doc_types": body.document_types})
        except Exception:
            db.commit()  # persist the failed AgentRun record
            raise HTTPException(503, "The research agent failed to complete. Please try again.") from None
        result["guardrails"] = [e.as_dict() for e in verdict.events] + result.get("guardrails", [])
    for ev in result.get("guardrails", []):
        audit(db, "guardrail_triggered", actor_id=auth.user.id, org_id=org_id, target_type="investigation",
              target_id=inv.id, ip=auth.ip, severity="warning" if ev["action"] == "blocked" else "info",
              details={"stage": ev["stage"], "rule": ev["rule"], "action": ev["action"], "detail": ev["detail"][:300]})
    finding = InvestigationFinding(organization_id=org_id, investigation_id=inv.id, role="assistant",
                                   content=result.get("answer", ""), structured=result)
    db.add(finding)
    audit(db, "assistant_query", actor_id=auth.user.id, org_id=org_id, target_type="investigation", target_id=inv.id,
          details={"mode": result.get("mode"), "verification": result.get("verification", {}).get("status")})
    db.commit()
    return {"investigation_id": str(inv.id), "message_id": str(finding.id), **result}


@router.get("/conversations")
def conversations(auth: AuthContext = Depends(require("assistant.use")), db: Session = Depends(get_db),
                  page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100)) -> dict:
    stmt = select(Investigation).where(Investigation.organization_id == auth.org_id,
                                       Investigation.user_id == auth.user.id, Investigation.kind == "research")
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Investigation.updated_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [{"id": str(r.id), "title": r.title, "updated_at": r.updated_at.isoformat()} for r in rows],
            "total": total}


@router.get("/conversations/{inv_id}")
def conversation(inv_id: str, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> dict:
    if not auth.can("assistant.use") and not auth.can("reports.read"):
        raise HTTPException(403, "You do not have permission to perform this action")
    inv = _get_inv(db, inv_id, auth)
    return {"id": str(inv.id), "title": inv.title, "created_at": inv.created_at.isoformat(),
            "messages": [{"id": str(f.id), "role": f.role, "content": f.content, "structured": f.structured,
                          "created_at": f.created_at.isoformat()} for f in inv.findings]}


class RenameIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.patch("/conversations/{inv_id}")
def rename(inv_id: str, body: RenameIn, auth: AuthContext = Depends(require("assistant.use")),
           db: Session = Depends(get_db)) -> dict:
    inv = _get_inv(db, inv_id, auth)
    if inv.user_id != auth.user.id:
        raise HTTPException(403, "Only the owner can rename this conversation")
    inv.title = body.title
    db.commit()
    return {"message": "Renamed"}


@router.delete("/conversations/{inv_id}")
def delete(inv_id: str, auth: AuthContext = Depends(require("assistant.use")), db: Session = Depends(get_db)) -> dict:
    inv = _get_inv(db, inv_id, auth)
    if inv.user_id != auth.user.id:
        raise HTTPException(403, "Only the owner can delete this conversation")
    audit(db, "conversation_deleted", actor_id=auth.user.id, org_id=auth.org_id, target_type="investigation",
          target_id=inv.id)
    db.delete(inv)
    db.commit()
    return {"message": "Deleted"}


TOPIC_LABELS = {
    "payment_aggregators": "Payment aggregators & gateways", "kyc_aml": "KYC & anti-money laundering",
    "digital_lending": "Digital lending", "escrow": "Escrow & nodal accounts", "cybersecurity": "Cyber security",
    "outsourcing": "Outsourcing", "capital_adequacy": "Capital adequacy", "governance": "Governance & board",
    "customer_protection": "Customer protection & grievances", "data_localisation": "Payment data storage",
    "upi_payments": "UPI & prepaid instruments", "nbfc_regulation": "NBFC regulation",
    "securities_markets": "Securities markets", "insurance": "Insurance", "fraud_risk": "Fraud risk",
    "reporting": "Reporting & disclosures", "interest_rates": "Interest rates on loans & deposits",
    "cards_atm": "Cards, ATMs & PoS", "authentication": "Payment authentication",
    "recurring_payments": "E-mandates & recurring payments", "payment_systems": "Payment system operators",
    "government_business": "Government business & bonds", "it_governance": "IT governance & risk",
    "treasury_markets": "Treasury & derivatives",
}


_COVERAGE = LRUCache(max_items=256, ttl_seconds=3600)


@router.get("/coverage")
def coverage(auth: AuthContext = Depends(require("assistant.use")), db: Session = Depends(get_db)) -> dict:
    """What the assistant can answer from: indexed documents per regulator and per topic.

    Topics come from the keyword taxonomy applied at ingestion; suggested questions are fixed
    templates over those topics, not generated text, so they never assert anything.
    """
    from app.api.routes.documents import visible
    from app.models import DocumentVersion, RegulatoryAuthority, RegulatoryDocument

    # Changes only when a document is indexed or removed: key on a cheap stamp of the index state.
    stamp = db.execute(select(func.count(), func.max(DocumentVersion.indexed_at), func.max(RegulatoryDocument.updated_at))
                       .select_from(DocumentVersion)
                       .join(RegulatoryDocument, RegulatoryDocument.current_version_id == DocumentVersion.id)).one()
    key = (str(auth.org_id), *stamp)
    cached = _COVERAGE.get(key)
    if cached is not None:
        return cached

    rows = db.execute(visible(
        select(RegulatoryDocument.id, RegulatoryDocument.title, RegulatoryDocument.topics,
               RegulatoryDocument.publication_date, RegulatoryAuthority.code)
        .join(RegulatoryAuthority, RegulatoryAuthority.id == RegulatoryDocument.authority_id)
        .join(DocumentVersion, DocumentVersion.id == RegulatoryDocument.current_version_id)
        .where(DocumentVersion.status == "indexed"), auth.org_id)).all()
    authorities: dict[str, int] = {}
    topics: dict[str, dict] = {}
    for _id, title, doc_topics, published, code in rows:
        authorities[code] = authorities.get(code, 0) + 1
        for t in doc_topics or []:
            e = topics.setdefault(t, {"topic": t, "label": TOPIC_LABELS.get(t, t.replace("_", " ").capitalize()),
                                      "documents": 0, "authorities": {}, "examples": []})
            e["documents"] += 1
            e["authorities"][code] = e["authorities"].get(code, 0) + 1
            e["examples"].append((published.isoformat() if published else "", title))
    out = []
    for e in sorted(topics.values(), key=lambda x: -x["documents"]):
        main = max(e["authorities"], key=e["authorities"].get)
        e["examples"] = [t for _, t in sorted(e["examples"], reverse=True)[:3]]
        e["question"] = f"What do the {main} documents say about {e['label'].lower()}?"
        out.append(e)
    result = {"documents": len(rows), "authorities": authorities, "topics": out}
    _COVERAGE.set(key, result)
    return result
