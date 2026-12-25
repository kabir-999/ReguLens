"""Compliance Impact Agent (LangGraph, with a human-approval interrupt).

load_profile -> plan_queries -> retrieve -> extract_obligations -> verify -> persist
-> propose_action_plan -> [INTERRUPT: human approval] -> create_tasks

The graph is checkpointed (PostgresSaver) and pauses before `create_tasks`. Tasks are created
only after an authorised reviewer approves the action plan through the API, which resumes
the same thread. The agent never creates tasks on its own authority.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.change_detection import OBLIGATION_RE
from app.agents.llm import LLMOutputError, LLMUnavailableError, parse_json
from app.agents.runtime import AgentContext, BudgetExceededError, DeadlineExceededError, graph_config
from app.agents.verification import quote_found
from app.core.config import get_settings
from app.core.logging import get_logger
from app.graph.sync import sync_obligation
from app.ingestion.metadata import parse_date
from app.models import (
    ActionPlan,
    ComplianceObligation,
    ComplianceTask,
    ImpactAssessment,
    TaskActivity,
)
from app.rag.retriever import HybridRetriever, RetrievalFilters
from app.repositories.preload import preload
from app.security.prompt_guard import UNTRUSTED_CONTEXT_RULES, wrap_source

log = get_logger("impact")

ENTITY_LABELS = {
    "payment_aggregator": "payment aggregator", "nbfc": "non-banking financial company NBFC", "bank": "bank",
    "fintech_lender": "digital lending fintech lending service provider",
    "investment_platform": "investment platform stock broker investment adviser",
    "insurance_intermediary": "insurance intermediary corporate agent broker",
}
ENTITY_AUTHORITIES = {"investment_platform": ["SEBI"], "insurance_intermediary": ["IRDAI"]}
DEFAULT_FUNCTIONS = {
    "payment_aggregator": ["merchant onboarding and KYC", "escrow account and settlement", "net worth and capital",
                           "data storage and security", "customer grievance redressal", "governance and reporting"],
    "nbfc": ["lending and fair practices", "KYC and AML", "capital adequacy", "governance and board oversight",
             "outsourcing", "regulatory reporting"],
    "bank": ["KYC and AML", "digital payments security", "outsourcing", "customer service and grievance",
             "capital and liquidity", "fraud risk management"],
    "fintech_lender": ["digital lending app disclosures", "loan disbursal and repayment flows",
                       "lending service provider arrangements", "data privacy and consent", "grievance redressal",
                       "KYC"],
    "investment_platform": ["client onboarding and KYC", "investor grievance", "cybersecurity",
                            "risk disclosures", "record keeping and reporting"],
    "insurance_intermediary": ["registration and conduct", "policyholder protection", "commission and remuneration",
                               "KYC and AML", "grievance redressal"],
}

EXTRACT_PROMPT = f"""You identify compliance obligations in Indian financial regulatory text for a specific business.
For each source, extract obligations that may apply to the described organisation. Rules:
- Use only the provided sources. "quote" must be copied verbatim from the cited source (10-60 words).
- "applicability_rationale" explains why it MAY apply; this is a suggestion, not a legal determination.
- "effective_date" only if the source states an explicit date (YYYY-MM-DD), else null.
- "confidence" in [0,1]: how likely the obligation applies to this organisation.
- List facts about the organisation you would need to confirm applicability in "missing_information".
{UNTRUSTED_CONTEXT_RULES}
Return JSON: {{"obligations": [{{"source_id": "S1", "description": "...", "quote": "...", "business_function": "...",
"applicability_rationale": "...", "suggested_action": "...", "effective_date": null, "confidence": 0.6}}],
"missing_information": ["..."]}}"""


class ImpactState(TypedDict, total=False):
    assessment_id: str
    profile: dict
    queries: list[dict]
    evidence: list[dict]
    obligations: list[dict]
    missing_information: list[str]
    obligation_ids: list[str]
    action_plan_id: str
    created_task_ids: list[str]
    warnings: list[str]
    mode: str


@lru_cache
def get_checkpointer():
    """PostgresSaver in normal operation; in-memory saver for the test environment."""
    s = get_settings()
    if s.environment == "test":
        return InMemorySaver()
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    url = s.sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://")
    pool = ConnectionPool(url, min_size=1, max_size=4, open=True,
                          kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
    # Tables are created by the migration (as the schema owner); the runtime role has DML only.
    return PostgresSaver(pool)


def build_impact_graph(ctx: AgentContext):
    db = ctx.db
    retriever = HybridRetriever(db)

    def load_profile(state: ImpactState) -> dict:
        a = db.get(ImpactAssessment, uuid.UUID(state["assessment_id"]))
        if a is None or a.organization_id != ctx.org_id:
            raise LookupError("Assessment not found")
        p = a.profile
        functions = p.business_functions or DEFAULT_FUNCTIONS.get(p.entity_type, [])
        ctx.step("load_profile", entity_type=p.entity_type, functions=len(functions))
        return {"profile": {"id": str(p.id), "name": p.name, "entity_type": p.entity_type, "functions": functions,
                            "description": p.description}, "warnings": [], "mode": "generative"}

    def plan_queries(state: ImpactState) -> dict:
        p = state["profile"]
        label = ENTITY_LABELS.get(p["entity_type"], p["entity_type"])
        queries = [{"function": f, "query": f"{label} requirements for {f}"} for f in p["functions"][:8]]
        ctx.step("plan_queries", n=len(queries))
        return {"queries": queries}

    def retrieve(state: ImpactState) -> dict:
        seen: set[str] = set()
        evidence = []
        auths = ENTITY_AUTHORITIES.get(state["profile"]["entity_type"])
        for q in state["queries"]:
            ctx.check()
            res = retriever.retrieve(q["query"], ctx.org_id, RetrievalFilters(authorities=auths), final_k=4,
                                     use_graph=False)
            for e in res.evidence:
                if str(e.chunk_id) in seen:
                    continue
                seen.add(str(e.chunk_id))
                d = e.citation()
                d.update({"text": e.text, "function": q["function"], "source_id": f"S{len(evidence) + 1}"})
                evidence.append(d)
        ctx.step("retrieve", evidence=len(evidence))
        warnings = [] if evidence else ["No relevant regulations were found in the indexed corpus for this profile."]
        return {"evidence": evidence, "warnings": state.get("warnings", []) + warnings}

    def extract_obligations(state: ImpactState) -> dict:
        p = state["profile"]
        evidence = state.get("evidence", [])
        obligations: list[dict] = []
        missing: list[str] = []
        mode = "generative"
        for i in range(0, len(evidence), 6):
            batch = evidence[i:i + 6]
            try:
                ctx.check()
                sources = "\n\n".join(wrap_source(
                    e["source_id"], f"{e['authority']} | {e['title']} | Clause {e.get('clause_ref') or 'n/a'} | "
                    f"Page {e.get('page_start')} | business function searched: {e['function']}",
                    e["text"][:2500], e["injection_flag"]) for e in batch)
                user = (f"ORGANISATION: {p['name']} — type: {p['entity_type']}; functions: {', '.join(p['functions'])}; "
                        f"description: {p['description'][:800]}\n\nSOURCES:\n{sources}")
                data = parse_json(ctx.call_llm(EXTRACT_PROMPT, user, max_tokens=2000).text)
                obligations.extend(o for o in data.get("obligations", []) if isinstance(o, dict))
                missing.extend(str(m)[:300] for m in data.get("missing_information", [])[:5])
            except (LLMUnavailableError, LLMOutputError, BudgetExceededError, DeadlineExceededError) as exc:
                mode = "extractive"
                ctx.step("extract_fallback", error=str(exc)[:160])
                obligations.extend(_rule_obligations(batch))
        ctx.step("extract_obligations", n=len(obligations), mode=mode)
        warnings = state.get("warnings", [])
        if mode == "extractive":
            warnings = [*warnings, "Language model unavailable for part of the assessment: obligations were "
                        "identified from obligation language only, without applicability analysis."]
        return {"obligations": obligations[:60], "missing_information": list(dict.fromkeys(missing))[:12],
                "mode": mode, "warnings": warnings}

    def verify(state: ImpactState) -> dict:
        ev = {e["source_id"]: e for e in state.get("evidence", [])}
        verified = []
        for o in state.get("obligations", []):
            src = ev.get(str(o.get("source_id")))
            if src is None or not str(o.get("description") or "").strip():
                continue
            quote = str(o.get("quote") or "")
            match = quote_found(quote, src["text"]) if quote else 0
            eff = None
            if o.get("effective_date"):
                try:
                    cand = date.fromisoformat(str(o["effective_date"])[:10])
                    # keep only if the date is literally present in the source text
                    if any(parse_date(m) == cand for m in _date_mentions(src["text"])):
                        eff = cand.isoformat()
                except ValueError:
                    eff = None
            try:
                conf = max(0.0, min(1.0, float(o.get("confidence", 0.5))))
            except (TypeError, ValueError):
                conf = 0.5
            status = "verified" if match >= 88 else "unverified"
            if status == "unverified":
                conf = round(conf * 0.5, 2)
                quote = src["text"][:400]
            verified.append({**o, "quote": quote, "effective_date": eff, "confidence": conf,
                             "verification_status": status, "source": src})
        ctx.step("verify", kept=len(verified))
        return {"obligations": verified}

    def persist(state: ImpactState) -> dict:
        a = db.get(ImpactAssessment, uuid.UUID(state["assessment_id"]))
        ids = []
        for o in state.get("obligations", []):
            src = o["source"]
            row = ComplianceObligation(
                organization_id=ctx.org_id, assessment_id=a.id, document_id=uuid.UUID(src["document_id"]),
                version_id=uuid.UUID(src["version_id"]), chunk_id=uuid.UUID(src["chunk_id"]),
                clause_ref=src.get("clause_ref"), page=src.get("page_start"),
                description=str(o["description"])[:2000], source_quote=o["quote"][:3000],
                business_function=str(o.get("business_function") or src["function"])[:80],
                effective_date=date.fromisoformat(o["effective_date"]) if o.get("effective_date") else None,
                suggested_action=str(o.get("suggested_action") or "")[:2000] or None,
                applicability_rationale=str(o.get("applicability_rationale") or "")[:2000] or None,
                confidence=o["confidence"], verification_status=o["verification_status"],
            )
            db.add(row)
            db.flush()
            ids.append(str(row.id))
            sync_obligation(db, row)
        a.missing_information = state.get("missing_information", [])
        a.summary = (f"{len(ids)} potentially relevant obligations identified across "
                     f"{len(state['profile']['functions'])} business functions. Applicability is an AI suggestion "
                     "and must be reviewed.")
        db.commit()
        ctx.step("persist", obligations=len(ids))
        return {"obligation_ids": ids}

    def propose_action_plan(state: ImpactState) -> dict:
        items = []
        preload(db, ComplianceObligation, [uuid.UUID(oid) for oid in state.get("obligation_ids", [])])
        for oid in state.get("obligation_ids", []):
            o = db.get(ComplianceObligation, uuid.UUID(oid))
            if not o.suggested_action:
                continue
            due = o.effective_date if (o.effective_date and o.effective_date > date.today()) else None
            items.append({"obligation_id": oid, "title": o.suggested_action[:200],
                          "description": f"{o.description}\n\nSource quote: “{o.source_quote[:500]}”",
                          "priority": "high" if o.confidence >= 0.7 else "medium",
                          "due_date": due.isoformat() if due else None, "include": True})
        plan = ActionPlan(organization_id=ctx.org_id, assessment_id=uuid.UUID(state["assessment_id"]),
                          agent_thread_id=state["assessment_id"], items=items[:40], status="pending_review",
                          created_by=ctx.user_id)
        db.add(plan)
        a = db.get(ImpactAssessment, uuid.UUID(state["assessment_id"]))
        a.status = "awaiting_review"
        db.commit()
        ctx.step("propose_action_plan", items=len(items))
        return {"action_plan_id": str(plan.id)}

    def create_tasks(state: ImpactState) -> dict:
        """Runs only when the graph is resumed after human review."""
        plan = db.get(ActionPlan, uuid.UUID(state["action_plan_id"]))
        a = db.get(ImpactAssessment, uuid.UUID(state["assessment_id"]))
        created = []
        if plan.status == "approved":
            for item in plan.items:
                if not item.get("include", True):
                    continue
                task = ComplianceTask(
                    organization_id=plan.organization_id, title=item["title"][:300],
                    description=item.get("description", "")[:5000], priority=item.get("priority", "medium"),
                    due_date=date.fromisoformat(item["due_date"]) if item.get("due_date") else None,
                    obligation_id=uuid.UUID(item["obligation_id"]) if item.get("obligation_id") else None,
                    action_plan_id=plan.id, source="ai_plan", created_by=plan.reviewed_by,
                )
                db.add(task)
                db.flush()
                db.add(TaskActivity(organization_id=plan.organization_id, task_id=task.id, actor_id=plan.reviewed_by,
                                    action="created_from_approved_ai_plan", details={"action_plan_id": str(plan.id)}))
                created.append(str(task.id))
        a.status = "completed"
        db.commit()
        ctx.step("create_tasks", created=len(created), plan_status=plan.status)
        return {"created_task_ids": created}

    g = StateGraph(ImpactState)
    for n, f in (("load_profile", load_profile), ("plan_queries", plan_queries), ("retrieve", retrieve),
                 ("extract_obligations", extract_obligations), ("verify", verify), ("persist", persist),
                 ("propose_action_plan", propose_action_plan), ("create_tasks", create_tasks)):
        g.add_node(n, f)
    g.add_edge(START, "load_profile")
    g.add_edge("load_profile", "plan_queries")
    g.add_edge("plan_queries", "retrieve")
    g.add_edge("retrieve", "extract_obligations")
    g.add_edge("extract_obligations", "verify")
    g.add_edge("verify", "persist")
    g.add_edge("persist", "propose_action_plan")
    g.add_edge("propose_action_plan", "create_tasks")
    g.add_edge("create_tasks", END)
    return g.compile(checkpointer=get_checkpointer(), interrupt_before=["create_tasks"])


def _date_mentions(text: str) -> list[str]:
    import re

    return re.findall(r"[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|"
                      r"\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{4}-\d{2}-\d{2}", text)


def _rule_obligations(batch: list[dict]) -> list[dict]:
    import re

    out = []
    for e in batch:
        for sent in re.split(r"(?<=[.;])\s+", e["text"]):
            if OBLIGATION_RE.search(sent) and 40 < len(sent) < 700:
                out.append({"source_id": e["source_id"], "description": sent.strip(), "quote": sent.strip(),
                            "business_function": e["function"],
                            "applicability_rationale": "Contains obligation language; applicability to this "
                                                       "organisation was not analysed (language model unavailable).",
                            "suggested_action": None, "effective_date": None, "confidence": 0.35})
                break
    return out


def start_assessment(ctx: AgentContext, assessment_id: uuid.UUID) -> None:
    graph = build_impact_graph(ctx)
    try:
        graph.invoke({"assessment_id": str(assessment_id)}, graph_config(str(assessment_id)))
        a = ctx.db.get(ImpactAssessment, assessment_id)
        a.agent_trace = ctx.trace[-60:]
        ctx.record("awaiting_review")
        ctx.db.commit()
    except Exception as exc:
        ctx.db.rollback()
        a = ctx.db.get(ImpactAssessment, assessment_id)
        if a:
            a.status = "failed"
            a.error = f"{type(exc).__name__}: {str(exc)[:500]}"
            a.agent_trace = ctx.trace[-60:]
        ctx.record("failed", f"{type(exc).__name__}: {exc}")
        ctx.db.commit()
        log.exception("impact_assessment_failed", assessment_id=str(assessment_id))


def resume_after_review(ctx: AgentContext, assessment_id: uuid.UUID) -> list[str]:
    """Resume the interrupted graph thread after an ActionPlan decision was recorded."""
    graph = build_impact_graph(ctx)
    cfg = graph_config(str(assessment_id))
    snapshot = graph.get_state(cfg)
    if not snapshot.next or "create_tasks" not in snapshot.next:
        raise RuntimeError("Assessment is not awaiting approval")
    out = graph.invoke(None, cfg)
    ctx.record("succeeded")
    ctx.db.commit()
    return out.get("created_task_ids", [])


def mark_reviewed(plan: ActionPlan, reviewer_id: uuid.UUID, approve: bool, note: str | None, items: list[dict] | None):
    if items is not None:
        by_id = {i["obligation_id"]: i for i in items if i.get("obligation_id")}
        plan.items = [{**it, "include": bool(by_id.get(it["obligation_id"], it).get("include", True))}
                      for it in plan.items]
    plan.status = "approved" if approve else "rejected"
    plan.reviewed_by = reviewer_id
    plan.reviewed_at = datetime.now(UTC)
    plan.review_note = (note or "")[:2000] or None
