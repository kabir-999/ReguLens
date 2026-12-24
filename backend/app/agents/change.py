"""Regulatory Change Agent (LangGraph).

load_versions -> trace_amendments -> diff_clauses -> explain (LLM, optional) -> verify -> finalize

Classification is deterministic (agents.change_detection). The LLM only writes explanations,
which are verified (quotes must exist in the clause texts) and labelled AI-generated.
"""

from __future__ import annotations

import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.change_detection import compare_versions, load_clauses
from app.agents.llm import LLMOutputError, LLMUnavailableError, parse_json
from app.agents.runtime import AgentContext, BudgetExceededError, DeadlineExceededError, graph_config
from app.agents.verification import quote_found
from app.graph.queries import amendment_chain
from app.models import DocumentRelationship, DocumentVersion, RegulatoryDocument
from app.security.prompt_guard import UNTRUSTED_CONTEXT_RULES, neutralise

EXPLAIN_PROMPT = f"""You explain differences between two versions of Indian financial regulatory text.
Rules: describe only what changed between PREVIOUS and UPDATED text; do not speculate about intent; never state
that a document supersedes another unless the text says so; never invent dates or figures. Include one short
verbatim quote from the UPDATED text (or PREVIOUS text for removals) supporting the explanation.
{UNTRUSTED_CONTEXT_RULES}
Return JSON: {{"explanations": [{{"index": 0, "explanation": "2-3 sentences", "practical_impact": "1 sentence",
"quote": "verbatim excerpt", "uncertainty": "what needs human review, or empty"}}]}}"""


class ChangeState(TypedDict, total=False):
    old_version_id: str
    new_version_id: str
    explain: bool
    meta: dict
    relation: dict | None
    chain: dict
    changes: list[dict]
    warnings: list[str]


def _serialise(c) -> dict:
    return {
        "category": c.category, "title": c.title, "similarity": c.similarity, "confidence": c.confidence,
        "rationale": c.rationale, "diff": c.diff, "affected_entities": c.affected_entities,
        "related_obligations": c.obligations,
        "previous": {"clause_ref": c.previous.ref, "text": c.previous.text, "page": c.previous.page,
                     "chunk_id": str(c.previous.chunk_id) if c.previous.chunk_id else None} if c.previous else None,
        "updated": {"clause_ref": c.updated.ref, "text": c.updated.text, "page": c.updated.page,
                    "chunk_id": str(c.updated.chunk_id) if c.updated.chunk_id else None} if c.updated else None,
        "explanation": None, "explanation_source": "rule", "explanation_verified": None,
    }


def build_change_graph(ctx: AgentContext):
    db = ctx.db

    def _visible_version(vid: str) -> tuple[DocumentVersion, RegulatoryDocument]:
        v = db.get(DocumentVersion, uuid.UUID(vid))
        if v is None:
            raise LookupError("Version not found")
        d = db.get(RegulatoryDocument, v.document_id)
        if d.organization_id is not None and d.organization_id != ctx.org_id:
            raise LookupError("Version not found")  # tenant isolation: indistinguishable from missing
        return v, d

    def load_versions(state: ChangeState) -> dict:
        ctx.check()
        ov, od = _visible_version(state["old_version_id"])
        nv, nd = _visible_version(state["new_version_id"])
        meta = {
            "previous": {"document_id": str(od.id), "version_id": str(ov.id), "version_number": ov.version_number,
                         "title": od.title, "document_number": od.document_number,
                         "publication_date": od.publication_date.isoformat() if od.publication_date else None},
            "updated": {"document_id": str(nd.id), "version_id": str(nv.id), "version_number": nv.version_number,
                        "title": nd.title, "document_number": nd.document_number,
                        "publication_date": nd.publication_date.isoformat() if nd.publication_date else None,
                        "effective_date": nd.effective_date.isoformat() if nd.effective_date else None,
                        "effective_date_evidence": nd.effective_date_evidence},
            "same_document": od.id == nd.id,
        }
        ctx.step("load_versions", same_document=meta["same_document"])
        return {"meta": meta, "warnings": []}

    def trace_amendments(state: ChangeState) -> dict:
        meta = state["meta"]
        relation = None
        if not meta["same_document"]:
            rel = db.query(DocumentRelationship).filter(
                DocumentRelationship.source_document_id == uuid.UUID(meta["updated"]["document_id"]),
                DocumentRelationship.target_document_id == uuid.UUID(meta["previous"]["document_id"]),
            ).order_by(DocumentRelationship.confidence.desc()).first()
            if rel:
                relation = {"type": rel.relation_type, "confidence": rel.confidence, "evidence": rel.evidence_text,
                            "page": rel.evidence_page}
        chain = amendment_chain(db, uuid.UUID(meta["updated"]["document_id"]), ctx.org_id, max_depth=4)
        ctx.step("trace_amendments", relation=relation["type"] if relation else None, chain_links=len(chain["links"]))
        warnings = []
        if not meta["same_document"] and relation is None:
            warnings.append("No explicit amendment or supersession statement links these documents. Differences "
                            "are shown for comparison only; ReguLens does not assume either prevails.")
        return {"relation": relation, "chain": chain, "warnings": warnings}

    def diff_clauses(state: ChangeState) -> dict:
        ctx.check()
        meta, rel = state["meta"], state.get("relation")
        explicit = meta["same_document"] or bool(rel and rel["type"] in ("AMENDS", "SUPERSEDES"))
        cands = compare_versions(load_clauses(db, uuid.UUID(meta["previous"]["version_id"])),
                                 load_clauses(db, uuid.UUID(meta["updated"]["version_id"])),
                                 cross_document=not meta["same_document"], explicit_amendment=explicit)
        ctx.step("diff_clauses", changes=len(cands))
        return {"changes": [_serialise(c) for c in cands]}

    def route(state: ChangeState) -> str:
        return "explain" if state.get("explain") and state.get("changes") else "finalize"

    def explain(state: ChangeState) -> dict:
        changes = state["changes"]
        targets = [i for i, c in enumerate(changes) if c["category"] != "clarification"][:8] or list(range(min(5, len(changes))))
        blocks = []
        for i in targets:
            c = changes[i]
            prev = neutralise((c["previous"] or {}).get("text", "")[:1500]) or "(none)"
            upd = neutralise((c["updated"] or {}).get("text", "")[:1500]) or "(none)"
            blocks.append(f"<untrusted_document id=\"change-{i}\">\nINDEX {i} | category: {c['category']}\n"
                          f"PREVIOUS:\n{prev}\nUPDATED:\n{upd}\n</untrusted_document>")
        try:
            resp = ctx.call_llm(EXPLAIN_PROMPT, "\n\n".join(blocks))
            data = parse_json(resp.text)
            for item in data.get("explanations", [])[:20]:
                idx = item.get("index")
                if not isinstance(idx, int) or idx not in targets:
                    continue
                c = changes[idx]
                quote = str(item.get("quote") or "")
                src = " ".join(filter(None, [(c["updated"] or {}).get("text"), (c["previous"] or {}).get("text")]))
                verified = bool(quote) and quote_found(quote, src) >= 88
                c["explanation"] = str(item.get("explanation") or "")[:1500]
                c["practical_impact"] = str(item.get("practical_impact") or "")[:500]
                c["uncertainty"] = str(item.get("uncertainty") or "")[:500]
                c["explanation_quote"] = quote[:600]
                c["explanation_source"] = "llm"
                c["explanation_verified"] = verified
            ctx.step("explain", explained=len(targets))
            return {"changes": changes}
        except (LLMUnavailableError, LLMOutputError, BudgetExceededError, DeadlineExceededError) as exc:
            ctx.step("explain_failed", error=str(exc)[:200])
            return {"warnings": state.get("warnings", []) + [
                "AI explanations unavailable; showing rule-based classification only."]}

    def finalize(state: ChangeState) -> dict:
        ctx.step("finalize")
        return {}

    g = StateGraph(ChangeState)
    for n, f in (("load_versions", load_versions), ("trace_amendments", trace_amendments),
                 ("diff_clauses", diff_clauses), ("explain", explain), ("finalize", finalize)):
        g.add_node(n, f)
    g.add_edge(START, "load_versions")
    g.add_edge("load_versions", "trace_amendments")
    g.add_edge("trace_amendments", "diff_clauses")
    g.add_conditional_edges("diff_clauses", route, {"explain": "explain", "finalize": "finalize"})
    g.add_edge("explain", "finalize")
    g.add_edge("finalize", END)
    return g.compile()


def run_change_analysis(ctx: AgentContext, old_version_id: str, new_version_id: str, explain: bool) -> dict:
    graph = build_change_graph(ctx)
    try:
        out = graph.invoke({"old_version_id": old_version_id, "new_version_id": new_version_id, "explain": explain},
                           graph_config())
        ctx.record("succeeded")
        summary: dict[str, int] = {}
        for c in out.get("changes", []):
            summary[c["category"]] = summary.get(c["category"], 0) + 1
        return {"meta": out["meta"], "relation": out.get("relation"), "amendment_chain": out.get("chain"),
                "changes": out.get("changes", []), "summary": summary, "warnings": out.get("warnings", []),
                "agent": {"trace": ctx.trace, "tokens": ctx.tokens_used}}
    except LookupError:
        ctx.record("failed", "not_found")
        raise
    except Exception as exc:
        ctx.record("failed", f"{type(exc).__name__}: {exc}")
        raise
