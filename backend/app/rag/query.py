"""Query preprocessing and intent classification (deterministic, auditable)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from app.ingestion.metadata import find_references

GLOSSARY = {
    r"\bPAs?\b": "payment aggregator",
    r"\bPGs?\b": "payment gateway",
    r"\bKYC\b": "know your customer KYC",
    r"\bAML\b": "anti-money laundering AML",
    r"\bNBFCs?\b": "non-banking financial company NBFC",
    r"\bPPIs?\b": "prepaid payment instrument PPI",
    r"\bUPI\b": "unified payments interface UPI",
    r"\bREs?\b": "regulated entity",
    r"\bLSPs?\b": "lending service provider",
    r"\bDLAs?\b": "digital lending app",
    r"\bCRAR\b": "capital to risk-weighted assets ratio CRAR",
    r"\bMD\b": "master direction",
    r"\bT\+1\b": "T+1 settlement",
}

AUTHORITY_HINTS = {
    "RBI": re.compile(r"\b(RBI|Reserve Bank)\b", re.I),
    "SEBI": re.compile(r"\b(SEBI|Securities and Exchange Board)\b", re.I),
    "IRDAI": re.compile(r"\b(IRDAI?|Insurance Regulatory)\b", re.I),
}

INTENTS: list[tuple[str, re.Pattern[str]]] = [
    ("comparison", re.compile(r"\b(compare|comparison|difference|differ|changed?|previous(ly)?|versus|vs\.?|before and after|old and new)\b", re.I)),
    ("deadline", re.compile(r"\b(deadline|due date|by when|timeline|effective (date|from)|come into (force|effect)|when (does|do|will|must))\b", re.I)),
    ("amendment", re.compile(r"\b(amend(ed|ment)?s?|supersed\w*|repeal\w*|withdrawn|modif\w+)\b", re.I)),
    ("definition", re.compile(r"\b(what is|what are|define|definition|meaning of|means)\b", re.I)),
    ("applicability", re.compile(r"\b(appl(y|ies|icable|icability)|does .* need|am i required|are we required|who must)\b", re.I)),
    ("requirement", re.compile(r"\b(requirement|require[sd]?|obligation|must|mandatory|shall|need to|norms?|guidelines?)\b", re.I)),
]


@dataclass
class ProcessedQuery:
    original: str
    normalized: str
    expanded: str
    intent: str
    authorities: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    year_from: int | None = None
    year_to: int | None = None


def preprocess(query: str) -> ProcessedQuery:
    normalized = " ".join(query.strip().split())[:2000]
    expansions = []
    for pat, exp in GLOSSARY.items():
        if re.search(pat, normalized):
            expansions.append(exp)
    expanded = normalized + (" " + " ".join(expansions) if expansions else "")
    intent = "general"
    for name, pat in INTENTS:
        if pat.search(normalized):
            intent = name
            break
    authorities = [code for code, pat in AUTHORITY_HINTS.items() if pat.search(normalized)]
    years = [int(y) for y in re.findall(r"\b(20[0-3]\d|19[89]\d)\b", normalized)]
    yf = yt = None
    if years and re.search(r"\b(since|after|from)\b", normalized, re.I):
        yf = min(years)
    elif years and re.search(r"\b(before|until|prior to)\b", normalized, re.I):
        yt = max(years)
    elif years:
        yf, yt = min(years), max(years)
    if yt and yt > date.today().year + 1:
        yt = None
    return ProcessedQuery(normalized, normalized, expanded, intent, authorities, find_references(normalized), yf, yt)
