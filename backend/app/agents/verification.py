"""Verification Agent.

Checks every generated claim against the cited source text, deterministically:
* citation ids must exist in the evidence set supplied to the generator;
* quotes must appear (fuzzy, whitespace/punctuation-normalised) in a cited source;
* numbers, percentages, amounts and dates in a claim must appear in a cited source;
* explicit-regulatory claims without a verified quote are downgraded to "unverified";
* hedged interpretations are flagged as needing human verification;
* answer citation markers that reference unknown sources are stripped.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from app.ingestion.metadata import parse_date

CLAIM_TYPES = ("explicit", "interpretation", "suggested_action")
_NUM = re.compile(r"(?<![\w.])(?:₹|rs\.?\s?|inr\s?)?\d[\d,]*(?:\.\d+)?(?:\s?(?:%|per\s?cent|crore|lakh|days?|months?|years?|hours?))?", re.I)
_HEDGE = re.compile(r"\b(may|might|likely|appears?|seems?|possibly|generally|could|unclear|ambiguous)\b", re.I)
_MARKER = re.compile(r"\[(S\d{1,3})\]")


def _norm(text: str) -> str:
    text = text.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[^a-z0-9%₹.,' ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _num_tokens(text: str) -> set[str]:
    out = set()
    for m in _NUM.finditer(text):
        raw = m.group(0)
        digits = re.sub(r"[^\d.]", "", raw.replace(",", "")).strip(".")
        if not digits or (len(digits) == 1 and "%" not in raw and "per" not in raw.lower()):
            continue  # single digits (e.g. list numbering) are too noisy to verify
        out.add(digits)
    return out


def _dates(text: str) -> set[str]:
    found = set()
    for m in re.finditer(r"[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{4}", text):
        d = parse_date(m.group(0))
        if d:
            found.add(d.isoformat())
    return found


def quote_found(quote: str, source_text: str) -> float:
    q, s = _norm(quote), _norm(source_text)
    if not q:
        return 0.0
    if q in s:
        return 100.0
    # Fuzzy matching tolerates OCR/whitespace noise, but never altered figures: every number in
    # the quote must appear verbatim in the source, otherwise the quote is treated as not found.
    q_digits = set(re.findall(r"\d+(?:\.\d+)?", q.replace(",", "")))
    if q_digits - set(re.findall(r"\d+(?:\.\d+)?", s.replace(",", ""))):
        return 0.0
    if len(q) < 25:
        return fuzz.partial_ratio(q, s) if len(q) > 8 else 0.0
    return fuzz.partial_ratio(q, s)


def _insights(raw) -> dict:
    """Optional, clearly AI-generated context (why it matters, advantages, an example). Never verified as fact."""
    raw = raw if isinstance(raw, dict) else {}
    adv = raw.get("advantages") if isinstance(raw.get("advantages"), list) else []
    return {"why_it_matters": str(raw.get("why_it_matters") or "").strip()[:1200],
            "advantages": [str(a).strip()[:300] for a in adv if str(a).strip()][:5],
            "example": str(raw.get("example") or "").strip()[:1500],
            "example_is_illustrative": bool(raw.get("example_is_illustrative"))}


def verify_answer(draft: dict, evidence: dict[str, str]) -> dict:
    """draft: model output; evidence: {source_id: text}. Returns verified draft + report."""
    claims_out = []
    issues: list[str] = []
    for raw in (draft.get("claims") or [])[:30]:
        if not isinstance(raw, dict):
            continue
        statement = str(raw.get("statement") or "").strip()[:2000]
        if not statement:
            continue
        ctype = raw.get("type") if raw.get("type") in CLAIM_TYPES else "interpretation"
        cites = [c for c in (raw.get("citations") or []) if isinstance(c, str)]
        valid_cites = [c for c in cites if c in evidence]
        quote = str(raw.get("quote") or "").strip()[:2000]
        flags: list[str] = []
        if len(valid_cites) < len(cites):
            flags.append("invalid_citation")
        if not valid_cites and ctype != "suggested_action":
            flags.append("no_valid_citation")
        cited_text = " ".join(evidence[c] for c in valid_cites)
        quote_score = 0.0
        if quote:
            quote_score = max((quote_found(quote, evidence[c]) for c in valid_cites), default=0.0)
            if quote_score < 88:
                flags.append("quote_not_found")
        elif ctype == "explicit":
            flags.append("missing_quote")
        claim_nums = _num_tokens(statement)
        if claim_nums and cited_text:
            src_nums = _num_tokens(cited_text)
            missing = sorted(n for n in claim_nums if n not in src_nums)
            if missing:
                flags.append("unsupported_numbers:" + ",".join(missing[:5]))
        claim_dates = _dates(statement)
        if claim_dates and cited_text:
            missing_d = claim_dates - _dates(cited_text)
            if missing_d:
                flags.append("unsupported_dates:" + ",".join(sorted(missing_d)[:3]))
        if ctype == "interpretation" and _HEDGE.search(statement):
            flags.append("interpretive_ambiguity")

        blocking = {f.split(":")[0] for f in flags} & {"no_valid_citation", "quote_not_found", "missing_quote",
                                                       "unsupported_numbers", "unsupported_dates"}
        if ctype == "explicit":
            status = "verified" if not blocking else "unverified"
        elif ctype == "interpretation":
            status = "supported" if valid_cites and not (blocking - {"missing_quote", "quote_not_found"}) else "unverified"
        else:
            status = "suggestion"
        if status == "unverified":
            issues.append(f"Claim could not be verified against its sources: “{statement[:120]}”")
        claims_out.append({"statement": statement, "type": ctype, "citations": valid_cites, "quote": quote,
                           "quote_match": round(quote_score, 1), "status": status, "flags": flags})

    answer = str(draft.get("answer") or "").strip()[:8000]
    bad_markers = {m for m in _MARKER.findall(answer) if m not in evidence}
    for m in bad_markers:
        answer = answer.replace(f"[{m}]", "")
    if bad_markers:
        issues.append("Removed citation markers that referenced non-existent sources.")
    answer_nums = _num_tokens(answer)
    all_src_nums = _num_tokens(" ".join(evidence.values()))
    stray = sorted(n for n in answer_nums if n not in all_src_nums)
    if stray:
        issues.append("Answer mentions figures not found in any source: " + ", ".join(stray[:5]))

    explicit = [c for c in claims_out if c["type"] == "explicit"]
    verified = [c for c in explicit if c["status"] == "verified"]
    if not claims_out:
        overall = "no_claims"
    elif explicit and len(verified) == len(explicit) and not stray:
        overall = "verified"
    elif verified or any(c["status"] == "supported" for c in claims_out):
        overall = "partially_verified"
    else:
        overall = "unverified"
    return {
        "answer": answer,
        "claims": claims_out,
        "uncertainties": [str(u)[:500] for u in (draft.get("uncertainties") or [])][:10],
        "needs_human_verification": [str(u)[:500] for u in (draft.get("needs_human_verification") or [])][:10]
        + [f"Interpretive claim: {c['statement'][:160]}" for c in claims_out if "interpretive_ambiguity" in c["flags"]][:5],
        "insufficient_evidence": bool(draft.get("insufficient_evidence")),
        "insights": _insights(draft.get("insights")),
        "verification": {
            "status": overall,
            "explicit_claims": len(explicit),
            "verified_explicit_claims": len(verified),
            "issues": issues[:20],
            "unsupported_figures": stray[:10],
        },
    }
