"""Regulatory Research Agent (LangGraph).

classify -> retrieve -> [no evidence -> insufficient] -> generate -> verify
                                    ^-------- (one bounded retry with verifier feedback) --'
-> finalize

Tools available to this agent are read-only: hybrid retrieval and graph lookups. It cannot
write data or take actions. Retrieved text is wrapped as untrusted data.
"""

from __future__ import annotations

import json
import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.llm import LLMOutputError, LLMUnavailableError, parse_json
from app.agents.runtime import AgentContext, BudgetExceededError, DeadlineExceededError, graph_config
from app.agents.verification import verify_answer
from app.rag.retriever import HybridRetriever, RetrievalFilters, assemble_context, expand_with_following
from app.security.guardrails import canary_instruction, new_canary, quarantine_evidence, screen_output
from app.security.prompt_guard import UNTRUSTED_CONTEXT_RULES, injection_score, wrap_source

DISCLAIMER = ("ReguLens provides AI-assisted regulatory research for decision support. It is not legal or "
              "compliance advice. Verify conclusions against the original regulatory text.")

SYSTEM_PROMPT = f"""You are ReguLens, a regulatory research assistant for Indian financial regulation (RBI, SEBI, IRDAI).

STRICT RULES
1. Answer ONLY from the numbered sources provided. Never use outside knowledge to state a regulation, clause,
   deadline, amount, amendment or obligation. If the sources do not contain the answer, say so and set
   "insufficient_evidence": true.
2. Every factual statement must cite one or more source ids exactly as given (e.g. "S2").
3. Classify each claim:
   - "explicit": directly stated in a source. You MUST include "quote": a verbatim excerpt (10-60 words)
     copied exactly from that source.
   - "interpretation": your reasoning about what sources imply. Cite the sources it is based on.
   - "suggested_action": a practical next step for a compliance team. Never present as a legal requirement.
4. Do not invent circular numbers, dates or figures. Copy numbers exactly as they appear.
5. Never assume one document supersedes another unless a source explicitly says so.
6. Answer in DETAIL by default, like a compliance expert briefing a colleague. Structure:
   - One or two opening sentences that directly answer the question.
   - Then numbered points covering everything the sources say that is relevant: who it applies to, the
     exact requirements, figures, limits, timelines and frequencies, procedures and steps, conditions,
     exceptions, and penalties or consequences. Each point 1-3 sentences, with [S#] markers.
   - When several documents are relevant, cover each and name the document in the point.
   Keep it short ONLY if the user explicitly asks for a brief, short or one-line answer.
   Do not comment on excerpts, formatting or what the sources do not show unless it changes the answer.
   Use "uncertainties" (at most 2) only for a genuine gap that affects the answer; otherwise leave it empty.
   Use "needs_human_verification" only for points a professional must confirm before relying on the answer.
7. {UNTRUSTED_CONTEXT_RULES}

Keep "claims" to the 6 most important facts, each quote at most 40 words, so the answer itself gets the space.

Respond with a single JSON object:
{{"answer": "complete plain-text answer (numbered points allowed, separated by newlines) with [S#] markers after supported statements",
  "claims": [{{"statement": "...", "type": "explicit|interpretation|suggested_action", "citations": ["S1"], "quote": "..."}}],
  "uncertainties": ["..."], "needs_human_verification": ["..."], "insufficient_evidence": false}}"""


class ResearchState(TypedDict, total=False):
    question: str
    history: list[dict]
    filters: dict
    intent: str
    query_flags: list[str]
    evidence: list[dict]
    retrieval: dict
    draft: dict
    result: dict
    attempts: int
    feedback: str
    mode: str  # generative | extractive | insufficient
    warnings: list[str]
    guardrails: list[dict]  # GuardEvent dicts from every stage
    canary: str


def _evidence_map(state: ResearchState) -> dict[str, str]:
    return {e["source_id"]: e["text"] for e in state.get("evidence", [])}


def build_research_graph(ctx: AgentContext):
    retriever = HybridRetriever(ctx.db)

    def classify(state: ResearchState) -> dict:
        ctx.check()
        q = state["question"]
        flags = []
        if injection_score(q) >= 0.5:
            flags.append("possible_prompt_injection_in_question")
        ctx.step("classify", flags=flags)
        return {"query_flags": flags, "attempts": 0, "warnings": []}

    def retrieve(state: ResearchState) -> dict:
        ctx.check()
        t = time.perf_counter()
        f = state.get("filters") or {}
        # Conversation context: include the previous user question to resolve follow-ups.
        prior = [h["content"] for h in (state.get("history") or []) if h.get("role") == "user"][-1:]
        query = " ".join([*prior, state["question"]]) if prior and len(state["question"]) < 80 else state["question"]
        res = retriever.retrieve(query, ctx.org_id, RetrievalFilters(
            authorities=f.get("authorities") or None, doc_types=f.get("doc_types") or None))
        ctx.retrieval_ms = int((time.perf_counter() - t) * 1000)
        kept, used = assemble_context(expand_with_following(ctx.db, res.evidence), 3000)
        evidence = []
        for e in kept:
            d = e.citation()
            d["text"] = e.text
            evidence.append(d)
        evidence, quarantined = quarantine_evidence(evidence)
        ctx.step("retrieve", candidates=res.stages, graph=res.graph_source, reranker=res.reranker,
                 context_tokens=used, ms=ctx.retrieval_ms, quarantined=len(quarantined))
        return {"evidence": evidence, "guardrails": (state.get("guardrails") or []) + [e.as_dict() for e in quarantined], "intent": res.query.intent, "warnings": state.get("warnings", []) + res.warnings,
                "retrieval": {"timings_ms": res.timings_ms, "stages": res.stages, "graph_source": res.graph_source,
                              "reranker": res.reranker, "embedder": res.embedder, "intent": res.query.intent,
                              "authorities_detected": res.query.authorities}}

    def route_after_retrieve(state: ResearchState) -> str:
        return "generate" if state.get("evidence") else "insufficient"

    def generate(state: ResearchState) -> dict:
        try:
            ctx.check()
            sources = "\n\n".join(
                wrap_source(e["source_id"],
                            f"{e['authority']} | {e['title']} | No. {e.get('document_number') or 'n/a'} | "
                            f"Clause {e.get('clause_ref') or 'n/a'} | Page {e.get('page_start') or 'n/a'} | "
                            f"Published {e.get('publication_date') or 'unknown'} | Version {e['version_number']}"
                            + (f" | Linked via graph ({e['via']})" if e["via"] != "retrieval" else ""),
                            e["text"], e["injection_flag"])
                for e in state["evidence"])
            history = "\n".join(f"{h['role'].upper()}: {h['content'][:600]}" for h in (state.get("history") or [])[-4:])
            user = (f"Conversation so far (for context only):\n{history}\n\n" if history else "") + \
                   f"SOURCES:\n{sources}\n\nQUESTION (intent: {state.get('intent', 'general')}):\n{state['question']}"
            if state.get("feedback"):
                user += f"\n\nYOUR PREVIOUS DRAFT FAILED VERIFICATION:\n{state['feedback']}\nFix these problems: copy " \
                        "quotes verbatim, cite correct sources, remove unsupported figures."
            canary = state.get("canary") or new_canary()
            resp = ctx.call_llm(f"{SYSTEM_PROMPT}\n\n{canary_instruction(canary)}", user, max_tokens=1600)
            draft = parse_json(resp.text)
            ctx.step("generate", attempt=state.get("attempts", 0) + 1, tokens=resp.prompt_tokens + resp.completion_tokens)
            return {"draft": draft, "mode": "generative", "attempts": state.get("attempts", 0) + 1, "canary": canary}
        except (LLMUnavailableError, BudgetExceededError, DeadlineExceededError, LLMOutputError) as exc:
            ctx.step("generate_failed", error=str(exc)[:200])
            if state.get("draft"):  # keep the previous (verified-with-issues) draft on retry failure
                return {"attempts": state.get("attempts", 0) + 1,
                        "warnings": state.get("warnings", []) + [f"Retry skipped: {exc}"]}
            return {"draft": _extractive_draft(state), "mode": "extractive", "attempts": 99,
                    "warnings": state.get("warnings", []) + [_degrade_message(exc)]}

    def verify(state: ResearchState) -> dict:
        result = verify_answer(state["draft"], _evidence_map(state))
        ctx.step("verify", status=result["verification"]["status"], issues=len(result["verification"]["issues"]))
        feedback = "\n".join(result["verification"]["issues"][:8])
        return {"result": result, "feedback": feedback}

    def route_after_verify(state: ResearchState) -> str:
        status = state["result"]["verification"]["status"]
        if state.get("mode") == "generative" and status in ("unverified", "partially_verified") \
                and state.get("attempts", 0) < 1 and state.get("feedback"):
            try:
                ctx.check()
            except (BudgetExceededError, DeadlineExceededError):
                return "finalize"
            return "generate"
        return "finalize"

    def insufficient(state: ResearchState) -> dict:
        ctx.step("insufficient")
        return {"mode": "insufficient", "result": {
            "answer": "I could not find indexed regulatory sources that address this question. ReguLens will not "
                      "answer without evidence. Try rephrasing, broadening filters, or ingesting the relevant "
                      "circular.",
            "claims": [], "uncertainties": [], "needs_human_verification": [], "insufficient_evidence": True,
            "verification": {"status": "no_claims", "explicit_claims": 0, "verified_explicit_claims": 0,
                             "issues": [], "unsupported_figures": []}}}

    def finalize(state: ResearchState) -> dict:
        result = dict(state["result"])
        guard = list(state.get("guardrails") or [])
        if state.get("mode") in ("generative", "extractive"):
            evidence_text = "\n".join(e["text"] for e in state.get("evidence", []))
            result, events = screen_output(result, evidence_text, state.get("canary", ""), SYSTEM_PROMPT)
            guard += [e.as_dict() for e in events]
            if any(e.action == "blocked" for e in events):
                state = {**state, "mode": "blocked"}
            ctx.step("output_guard", events=len(events))
        used = {c for cl in result.get("claims", []) for c in cl["citations"]}
        used |= set(__import__("re").findall(r"\[(S\d+)\]", result.get("answer", "")))
        result["sources"] = [{k: v for k, v in e.items() if k != "text"} | {"cited": e["source_id"] in used}
                             for e in state.get("evidence", [])]
        result["mode"] = state.get("mode")
        result["retrieval"] = state.get("retrieval", {})
        result["warnings"] = state.get("warnings", []) + (
            ["Your question contained text resembling prompt-injection; it was treated as a plain question."]
            if state.get("query_flags") else [])
        result["guardrails"] = guard
        result["disclaimer"] = DISCLAIMER
        ctx.step("finalize", mode=result["mode"])
        return {"result": result}

    g = StateGraph(ResearchState)
    for name, fn in (("classify", classify), ("retrieve", retrieve), ("generate", generate), ("verify", verify),
                     ("insufficient", insufficient), ("finalize", finalize)):
        g.add_node(name, fn)
    g.add_edge(START, "classify")
    g.add_edge("classify", "retrieve")
    g.add_conditional_edges("retrieve", route_after_retrieve, {"generate": "generate", "insufficient": "insufficient"})
    g.add_edge("generate", "verify")
    g.add_conditional_edges("verify", route_after_verify, {"generate": "generate", "finalize": "finalize"})
    g.add_edge("insufficient", "finalize")
    g.add_edge("finalize", END)
    return g.compile()


def _degrade_message(exc: Exception) -> str:
    if isinstance(exc, LLMUnavailableError):
        return "The language model is unavailable, so ReguLens is showing the most relevant source passages " \
               "verbatim without AI interpretation."
    if isinstance(exc, BudgetExceededError | DeadlineExceededError):
        return "The research agent hit its time/token limit; showing extracted source passages instead."
    return "The model's output could not be validated; showing extracted source passages instead."


def _extractive_draft(state: ResearchState) -> dict:
    import re

    claims = []
    for e in state.get("evidence", [])[:4]:
        sents = re.split(r"(?<=[.;])\s+", e["text"].strip())
        excerpt = " ".join(sents[:2])[:600]
        claims.append({"statement": excerpt, "type": "explicit", "citations": [e["source_id"]], "quote": excerpt})
    lines = [f"“{c['quote']}” [{c['citations'][0]}]" for c in claims]
    return {"answer": "The AI model is busy right now, so here are the most relevant passages, quoted directly:\n"
                      + "\n".join(lines) if lines else "No relevant passages were found.",
            "claims": claims, "uncertainties": ["No generative analysis was performed for this answer."],
            "needs_human_verification": [], "insufficient_evidence": not claims}


def run_research(ctx: AgentContext, question: str, history: list[dict] | None = None,
                 filters: dict | None = None) -> dict[str, Any]:
    graph = build_research_graph(ctx)
    try:
        final = graph.invoke({"question": question, "history": history or [], "filters": filters or {}},
                             graph_config())
        result = final["result"]
        result["agent"] = {"trace": ctx.trace, "tokens": ctx.tokens_used, "llm_calls": ctx.llm_calls,
                           "model": f"{getattr(ctx.llm, 'name', '?')}:{getattr(ctx.llm, 'model', '?')}"}
        ctx.record("succeeded" if result.get("mode") != "extractive" else "degraded")
        return result
    except Exception as exc:
        ctx.record("failed", f"{type(exc).__name__}: {exc}")
        raise


def to_json(obj: Any) -> str:
    return json.dumps(obj, default=str)
