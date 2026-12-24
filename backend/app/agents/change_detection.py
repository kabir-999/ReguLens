"""Deterministic clause-level comparison of two document versions.

Produces evidence-backed change candidates. Classification is rule-based and conservative;
the Regulatory Change Agent may add an LLM explanation, which is stored separately and
labelled as AI-generated.
"""

from __future__ import annotations

import difflib
import re
import uuid
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.metadata import ENTITY_TAXONOMY
from app.models import DocumentChunk

OBLIGATION_RE = re.compile(r"\b(shall|must|required\s+to|is\s+required|are\s+required|mandatory|should\s+ensure)\b", re.I)
NUMBER_RE = re.compile(r"(?:₹|rs\.?|inr)?\s?\d[\d,]*(?:\.\d+)?\s?(?:%|per\s?cent|crore|lakh|days?|months?|years?|hours?)?", re.I)
MODAL_RE = re.compile(r"\b(shall|must|may|should|will)\b", re.I)


@dataclass
class Clause:
    key: str
    ref: str | None
    heading: str | None
    text: str
    page: int | None
    chunk_id: uuid.UUID | None


@dataclass
class ChangeCandidate:
    category: str
    title: str
    previous: Clause | None
    updated: Clause | None
    similarity: float
    confidence: float
    rationale: str
    diff: list[dict] = field(default_factory=list)
    affected_entities: list[str] = field(default_factory=list)
    obligations: list[str] = field(default_factory=list)


def load_clauses(db: Session, version_id: uuid.UUID) -> list[Clause]:
    chunks = db.scalars(select(DocumentChunk).where(DocumentChunk.version_id == version_id, DocumentChunk.is_table.is_(False))
                        .order_by(DocumentChunk.chunk_index)).all()
    grouped: dict[str, Clause] = {}
    order: list[str] = []
    for ch in chunks:
        key = ch.clause_ref or f"_{ch.chunk_index}"
        text = re.sub(r"^\[[^\]]{1,80} continued\]\s*", "", ch.text)
        if key in grouped:
            grouped[key].text += "\n" + text
        else:
            grouped[key] = Clause(key, ch.clause_ref, ch.heading, text, ch.page_start, ch.id)
            order.append(key)
    return [grouped[k] for k in order]


def word_diff(a: str, b: str, limit: int = 4000) -> list[dict]:
    aw, bw = a.split()[:limit], b.split()[:limit]
    ops = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=aw, b=bw, autojunk=False).get_opcodes():
        if tag == "equal":
            ops.append({"op": "equal", "text": " ".join(aw[i1:i2])})
        elif tag == "delete":
            ops.append({"op": "delete", "text": " ".join(aw[i1:i2])})
        elif tag == "insert":
            ops.append({"op": "insert", "text": " ".join(bw[j1:j2])})
        else:
            ops.append({"op": "delete", "text": " ".join(aw[i1:i2])})
            ops.append({"op": "insert", "text": " ".join(bw[j1:j2])})
    return ops


def _numbers(text: str) -> set[str]:
    return {re.sub(r"\s+", "", m.group(0)).lower() for m in NUMBER_RE.finditer(text) if any(c.isdigit() for c in m.group(0))}


def _entities(text: str) -> list[str]:
    low = text.lower()
    return [k for k, terms in ENTITY_TAXONOMY.items() if any(t in low for t in terms)][:6]


def _obligations(text: str) -> list[str]:
    sents = re.split(r"(?<=[.;])\s+", text)
    return [s.strip()[:400] for s in sents if OBLIGATION_RE.search(s)][:5]


def _label(c: Clause) -> str:
    return f"Clause {c.ref}" if c.ref else (c.heading or c.text[:60])


def compare_versions(old: list[Clause], new: list[Clause], cross_document: bool = False,
                     explicit_amendment: bool = False, max_changes: int = 80) -> list[ChangeCandidate]:
    """Align clauses and classify differences.

    cross_document: comparing two different documents (e.g. amending circular vs master direction).
    explicit_amendment: the newer document explicitly states it amends/supersedes the older one.
    """
    pairs: list[tuple[Clause | None, Clause | None, float, str]] = []
    old_by_ref = {c.ref: c for c in old if c.ref}
    used_old: set[str] = set()
    unmatched_new: list[Clause] = []
    for c in new:
        if not cross_document and c.ref and c.ref in old_by_ref and old_by_ref[c.ref].key not in used_old:
            o = old_by_ref[c.ref]
            sim = fuzz.ratio(o.text, c.text)
            # same number but completely different text => renumbering; fall back to fuzzy matching
            if sim >= 40:
                pairs.append((o, c, sim, "clause_number"))
                used_old.add(o.key)
                continue
        unmatched_new.append(c)
    remaining_old = [o for o in old if o.key not in used_old]
    still_new: list[Clause] = []
    for c in unmatched_new:
        best, best_sim = None, 0.0
        for o in remaining_old:
            if o.key in used_old:
                continue
            sim = fuzz.token_set_ratio(o.text, c.text) * 0.5 + fuzz.ratio(o.text, c.text) * 0.5
            if sim > best_sim:
                best, best_sim = o, sim
        threshold = 62 if cross_document else 68
        if best is not None and best_sim >= threshold:
            pairs.append((best, c, best_sim, "text_similarity"))
            used_old.add(best.key)
        else:
            still_new.append(c)

    out: list[ChangeCandidate] = []
    for o, c, sim, method in pairs:
        if o is None or c is None:
            continue
        if fuzz.ratio(o.text, c.text) >= 99:
            continue
        nums_changed = _numbers(o.text) != _numbers(c.text)
        modals_old = {m.lower() for m in MODAL_RE.findall(o.text)}
        modals_new = {m.lower() for m in MODAL_RE.findall(c.text)}
        modal_tightened = ("may" in modals_old and not ({"shall", "must"} & modals_old) and ({"shall", "must"} & modals_new))
        ratio = fuzz.ratio(o.text, c.text)
        if cross_document and not explicit_amendment and nums_changed:
            category = "potential_conflict"
            rationale = ("Two documents without an explicit amendment relationship state different figures on "
                         "similar text. Requires human review; neither is assumed to prevail.")
            conf = 0.45
        elif nums_changed or modal_tightened or ratio < 85:
            category = "modified_requirement"
            parts = []
            if nums_changed:
                parts.append("numerical values or time limits differ")
            if modal_tightened:
                parts.append("permissive language became mandatory")
            if ratio < 85:
                parts.append(f"substantial rewording (text similarity {ratio:.0f}%)")
            rationale = "; ".join(parts).capitalize() + "."
            conf = 0.82 if method == "clause_number" else 0.66
        else:
            category = "clarification"
            rationale = f"Wording changed without numeric or modal changes (text similarity {ratio:.0f}%)."
            conf = 0.7 if method == "clause_number" else 0.55
        out.append(ChangeCandidate(
            category, f"{_label(c)} — {category.replace('_', ' ')}", o, c, round(sim, 1), conf, rationale,
            word_diff(o.text, c.text), _entities(c.text), _obligations(c.text),
        ))
    if not cross_document:
        for c in still_new:
            is_obl = bool(OBLIGATION_RE.search(c.text))
            out.append(ChangeCandidate(
                "new_requirement" if is_obl else "clarification",
                f"{_label(c)} — {'new requirement' if is_obl else 'new text'}", None, c, 0.0,
                0.75 if is_obl else 0.5,
                "Clause present only in the newer version" + (" and contains obligation language." if is_obl else "."),
                [{"op": "insert", "text": c.text}], _entities(c.text), _obligations(c.text),
            ))
        for o in remaining_old:
            if o.key in used_old:
                continue
            out.append(ChangeCandidate(
                "removed_requirement", f"{_label(o)} — removed", o, None, 0.0,
                0.7 if OBLIGATION_RE.search(o.text) else 0.5,
                "Clause present only in the previous version.", [{"op": "delete", "text": o.text}],
                _entities(o.text), _obligations(o.text),
            ))
    priority = {"potential_conflict": 0, "modified_requirement": 1, "new_requirement": 2, "removed_requirement": 3,
                "clarification": 4}
    out.sort(key=lambda c: (priority.get(c.category, 9), -c.confidence))
    return out[:max_changes]
