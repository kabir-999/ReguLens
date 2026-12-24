"""Regulatory metadata extraction (deterministic, evidence-preserving).

Every extracted value carries the text span it came from. Nothing is inferred without
textual evidence: e.g. an effective date is only set when the document states one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

_MONTH_RE = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
DATE_PATTERNS = [
    re.compile(rf"\b{_MONTH_RE}\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I),          # March 17, 2020
    re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH_RE}\.?,?\s+(\d{{4}})\b", re.I),  # 17 March 2020
    re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b"),                              # 17.03.2020
    re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"),                                          # 2020-03-17
]

# Circular / document number formats used by RBI, SEBI, IRDAI.
REF_PATTERNS = [
    re.compile(r"\bRBI/\d{4}-\d{2,4}/\d{1,4}\b"),
    re.compile(r"\bRBI/[A-Z]{2,10}/\d{4}-\d{2,4}/\d{1,4}\b"),
    re.compile(r"\b(?:[A-Z]{2,10}\.){1,5}(?:[A-Z]{2,10}\.)?No\.?\s?[A-Z]?-?\d{1,5}/[\d.\-]+/\d{4}-\d{2,4}\b"),
    re.compile(r"\bCO\.[A-Z.]+No\.?\s?S?-?\d{1,5}/[\d.\-]+/\d{4}-\d{2,4}\b"),
    re.compile(r"\bSEBI/HO/[A-Za-z0-9/\-]+/\d{4}/\d{1,5}\b"),
    re.compile(r"\bSEBI/[A-Z]{2,6}/[A-Za-z0-9/\-]{3,60}/\d{4}/\d{1,5}\b"),
    re.compile(r"\bIRDAI?/[A-Z0-9&/\-]{3,80}/\d{4}(?:-\d{2})?\b"),
    re.compile(r"\bRBI/DO[A-Z]/\d{4}-\d{2}/\d{1,4}\b"),
]

DOC_TYPE_RULES = [
    ("master_direction", re.compile(r"\bMaster\s+Directions?\b", re.I)),
    ("master_circular", re.compile(r"\bMaster\s+Circular\b", re.I)),
    ("regulation", re.compile(r"\bRegulations,?\s+\d{4}\b", re.I)),
    ("press_release", re.compile(r"\bPress\s+Release\b", re.I)),
    ("notification", re.compile(r"\bNotification\s+No\.?", re.I)),
    ("guideline", re.compile(r"\bGuidelines\s+on\b", re.I)),
    ("circular", re.compile(r"\bCircular\b|\bRBI/\d{4}-\d{2}/\d+|SEBI/HO/", re.I)),
]

TOPIC_TAXONOMY: dict[str, list[str]] = {
    "payment_aggregators": ["payment aggregator", "payment gateway", "pa-cb", "cross-border payment aggregator"],
    "kyc_aml": ["know your customer", "kyc", "anti-money laundering", "aml", "cft", "customer due diligence"],
    "digital_lending": ["digital lending", "lending service provider", "loan service provider", "dla"],
    "escrow": ["escrow account", "nodal account"],
    "cybersecurity": ["cyber security", "cybersecurity", "information security", "cyber resilience"],
    "outsourcing": ["outsourcing", "service provider", "third-party"],
    "capital_adequacy": ["capital adequacy", "crar", "tier i", "risk weight"],
    "governance": ["board of directors", "corporate governance", "fit and proper"],
    "customer_protection": ["grievance redress", "customer protection", "ombudsman", "fair practices"],
    "data_localisation": ["storage of payment system data", "data localisation", "data localization"],
    "upi_payments": ["unified payments interface", "upi", "prepaid payment instrument", "ppi"],
    "nbfc_regulation": ["non-banking financial compan", "nbfc", "scale based regulation"],
    "securities_markets": ["stock exchange", "depository participant", "depositories", "mutual fund", "portfolio manager", "investment adviser"],
    "insurance": ["insurer", "insurance intermediar", "policyholder", "corporate agent"],
    "fraud_risk": ["fraud risk", "frauds", "early warning signal"],
    "reporting": ["reporting requirement", "submit a report", "returns", "disclosure"],
    "interest_rates": ["interest rate on advances", "interest rates on advances", "interest rate on deposits",
                       "interest rates on deposits", "external benchmark", "floating rate", "penal charges"],
    "cards_atm": ["debit card", "credit card", "automated teller machine", "atm", "point of sale",
                  "card-based", "card transaction", "white label atm"],
    "authentication": ["additional factor of authentication", "authentication mechanism", "two-factor authentication"],
    "recurring_payments": ["e-mandate", "recurring transaction", "standing instruction"],
    "payment_systems": ["payment system operator", "payment system provider", "bharat bill payment",
                        "authorisation to operate", "payment and settlement systems act"],
    "government_business": ["agency bank", "agency commission", "government business", "government pension",
                            "savings bonds", "relief bonds"],
    "it_governance": ["it governance", "information technology", "it risk", "it outsourcing"],
    "treasury_markets": ["interest rate derivative", "primary dealer", "government securities", "money market"],
}

ENTITY_TAXONOMY: dict[str, list[str]] = {
    "payment_aggregator": ["payment aggregator"],
    "payment_gateway": ["payment gateway"],
    "bank": ["scheduled commercial bank", "banks", "bank "],
    "nbfc": ["non-banking financial compan", "nbfc"],
    "fintech_lender": ["digital lending", "lending service provider", "regulated entit"],
    "ppi_issuer": ["prepaid payment instrument", "ppi issuer"],
    "investment_platform": ["stock broker", "investment adviser", "portfolio manager", "mutual fund"],
    "insurance_intermediary": ["insurance intermediar", "corporate agent", "insurance broker", "web aggregator"],
    "cooperative_bank": ["co-operative bank", "cooperative bank"],
}

RELATION_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("SUPERSEDES", re.compile(r"\bin\s+supersession\s+of\b", re.I), 0.92),
    ("SUPERSEDES", re.compile(r"\bsupersed(?:es|ed|ing)\b", re.I), 0.85),
    ("SUPERSEDES", re.compile(r"\b(?:stand|stands|shall\s+stand|are\s+hereby|is\s+hereby)\s+(?:withdrawn|repealed)\b", re.I), 0.8),
    ("AMENDS", re.compile(r"\bin\s+partial\s+modification\s+of\b", re.I), 0.88),
    ("AMENDS", re.compile(r"\b(?:is|are|shall\s+be|stands)\s+(?:hereby\s+)?amended\b", re.I), 0.8),
    ("AMENDS", re.compile(r"\bamendments?\s+to\b", re.I), 0.75),
    ("REFERENCES", re.compile(r"\b(?:please\s+)?refer(?:ence)?\s+(?:is\s+invited\s+)?to\b", re.I), 0.7),
    ("REFERENCES", re.compile(r"\bin\s+terms\s+of\b", re.I), 0.65),
    ("REFERENCES", re.compile(r"\bvide\b", re.I), 0.65),
]

EFFECTIVE_PATTERNS = [
    re.compile(r"(?:shall|will)\s+come\s+into\s+(?:force|effect)\s+(?:with\s+effect\s+)?(?:from|on)\s+(?P<d>[^.;\n]{4,40})", re.I),
    re.compile(r"(?:shall\s+be\s+|are\s+|is\s+)?effective\s+(?:from|on)\s+(?P<d>[^.;\n]{4,40})", re.I),
    re.compile(r"with\s+effect\s+from\s+(?P<d>[^.;\n]{4,40})", re.I),
    re.compile(r"\bw\.e\.f\.?\s+(?P<d>[^.;\n]{4,40})", re.I),
]


@dataclass
class Relation:
    relation_type: str
    target_reference: str
    confidence: float
    evidence: str
    page: int | None


@dataclass
class DocMetadata:
    document_number: str | None = None
    title: str | None = None
    document_type: str = "other"
    publication_date: date | None = None
    publication_date_evidence: str | None = None
    effective_date: date | None = None
    effective_date_evidence: str | None = None
    topics: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)
    own_references: list[str] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    deadlines: list[dict] = field(default_factory=list)


def _mk_date(y: int, m: int, d: int) -> date | None:
    try:
        if 1950 <= y <= 2100:
            return date(y, m, d)
    except ValueError:
        return None
    return None


def parse_date(text: str) -> date | None:
    for i, pat in enumerate(DATE_PATTERNS):
        m = pat.search(text)
        if not m:
            continue
        g = m.groups()
        if i == 0:
            return _mk_date(int(g[2]), MONTHS[g[0].lower()[:3]], int(g[1]))
        if i == 1:
            return _mk_date(int(g[2]), MONTHS[g[1].lower()[:3]], int(g[0]))
        if i == 2:
            return _mk_date(int(g[2]), int(g[1]), int(g[0]))  # Indian format DD.MM.YYYY
        if i == 3:
            return _mk_date(int(g[0]), int(g[1]), int(g[2]))
    return None


def find_references(text: str) -> list[str]:
    spans: list[tuple[int, int, str]] = []
    for pat in REF_PATTERNS:
        for m in pat.finditer(text):
            spans.append((m.start(), m.end(), m.group(0)))
    # Drop matches nested inside a longer match (e.g. "CO.PD.No.1" inside "DPSS.CO.PD.No.1").
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    refs: list[str] = []
    kept: list[tuple[int, int]] = []
    for start, end, raw in spans:
        if any(ks <= start and end <= ke for ks, ke in kept):
            continue
        kept.append((start, end))
        ref = normalise_ref(raw)
        if ref not in refs:
            refs.append(ref)
    return refs


def normalise_ref(ref: str) -> str:
    """Canonical form: no whitespace, upper case, with the conventional 'No.' spelling."""
    ref = re.sub(r"\s+", "", ref.strip().rstrip(".,;"))
    return ref.upper().replace("NO.", "No.")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.;])\s+(?=[A-Z(])|\n(?=\(?\d{1,2}(?:\.\d{1,2})*[.)]?\s)|\n(?=\([a-z]{1,3}\)\s)", text)
    return [" ".join(s.split()) for s in parts if s.strip()]


def _header_block(first_page: str) -> str:
    """Text before the salutation/subject: where a circular states its own identifiers."""
    m = re.search(r"^\s*(madam|dear\s+sir|sir\s*/|sub(?:ject)?\s*:)", first_page, re.I | re.M)
    return first_page[: m.start()] if m else first_page[:600]


# A named instrument, possibly wrapped across lines:
# "Reserve Bank of India (Commercial Banks - Internal Ombudsman) Directions, 2026 (Updated as on ...)"
_INSTRUMENT_RE = re.compile(
    r"(?:Master\s+Directions?\s*[-–—:]\s*)?Reserve\s+Bank\s+of\s+India\s*[(\[](?:[^()\[\]]|\([^()]*\)){3,300}[)\]]"
    r"(?:\s+(?:Second|Third|Fourth|Fifth)?\s*Amendment)?\s+Directions?,\s*\d{4}"
    r"(?:\s*\(Updated\s+as\s+on\s+[^)]{4,40}\))?", re.I)
# "These Directions shall be called the “Digital Payments - E-mandate Framework, 2026”."
_SELF_NAMED_RE = re.compile(r"shall\s+be\s+called\s+(?:the\s+)?[\"“‘']([^\"”’']{8,300})[\"”’']", re.I)
_NOT_TITLE_START = re.compile(r"^(?:\d+[.)]|please|in\s+exercise|reference|as\s+you|we\s+|the\s+reserve|it\s+has|kindly)", re.I)


def _title_after_salutation(first_page: str) -> str | None:
    """RBI circulars put the subject in a short block right after "Madam / Dear Sir,"."""
    m = re.search(r"^\s*(?:madam|dear\s+sir)[^\n]*\n", first_page, re.I | re.M)
    if not m:
        return None
    for block in re.split(r"\n\s*\n", first_page[m.end():])[:3]:
        text = " ".join(block.split())
        if not text:
            continue
        if 10 <= len(text) <= 300 and not _NOT_TITLE_START.match(text) and not text.endswith((".", ":")):
            return text
        return None
    return None


def _guess_title(first_page: str, number: str | None) -> str | None:
    flat = " ".join(first_page.split())
    m = _INSTRUMENT_RE.search(flat)
    if m:
        return m.group(0)[:500]
    m = _SELF_NAMED_RE.search(flat)
    if m:
        return m.group(1).strip()[:500]
    after = _title_after_salutation(first_page)
    if after:
        return after[:500]
    lines = [ln.strip() for ln in first_page.splitlines() if ln.strip()]
    skip = re.compile(
        r"^(reserve bank of india|securities and exchange board|insurance regulatory|www\.|tel|fax|email|"
        r"department|central office|mumbai|new delhi|hyderabad|rbi/|sebi/|irdai|madam|dear|sir|all\b|the\s+chairman|"
        r"notification|circular|to\b|page\s+\d|\d{1,2}[./-]\d{1,2}|"
        + _MONTH_RE + r")", re.I)
    for idx, ln in enumerate(lines[:40]):
        low = ln.lower()
        if low.startswith(("sub:", "subject:", "sub :", "subject :")):
            return ln.split(":", 1)[1].strip()[:500] or None
        if low.startswith(("madam", "dear sir", "sir /", "sir/")):
            # title is usually the line(s) immediately preceding the salutation
            cand = [c for c in lines[max(0, idx - 3):idx] if not skip.match(c) and len(c) > 8]
            if cand:
                return " ".join(cand)[-500:]
    for ln in lines[:25]:
        if 15 <= len(ln) <= 300 and not skip.match(ln) and (number is None or number not in ln):
            latin = sum(ch.isascii() and ch.isalpha() for ch in ln)
            if latin / max(len(ln), 1) > 0.6:  # skips the Hindi letterhead
                return ln[:500]
    return None


def _term_re(term: str) -> re.Pattern[str]:
    # Whole words, so "upi" does not match "occupied" nor "ppi" "shipping". Terms ending in a
    # partial word ("non-banking financial compan") stay open at the end to match its forms.
    end = r"\b" if len(term) <= 5 or term[-1] in "sdy" else ""
    return re.compile(r"\b" + re.escape(term) + end)


def _match_taxonomy(text: str, taxonomy: dict[str, list[str]], min_hits: int = 1, limit: int = 6) -> list[str]:
    low = text.lower()
    out = []
    for key, terms in taxonomy.items():
        hits = sum(len(_term_re(t).findall(low)) for t in terms)
        if hits >= min_hits:
            out.append((key, hits))
    ranked = sorted(out, key=lambda x: -x[1])
    # Keep the dominant topics: a passing mention next to a document's real subject is noise.
    top = ranked[0][1] if ranked else 0
    return [k for k, h in ranked if h >= max(min_hits, top * 0.1)][:limit]


def extract_metadata(pages: list[tuple[int, str]], hint_title: str | None = None) -> DocMetadata:
    """pages: (page_number, text) pairs."""
    meta = DocMetadata()
    full = "\n".join(t for _, t in pages)
    head = "\n".join(t for _, t in pages[:2])[:6000]

    refs_head = find_references(head[:2500])
    meta.document_number = refs_head[0] if refs_head else None
    own_refs = set(find_references(_header_block(pages[0][1] if pages else "")))
    if meta.document_number:
        own_refs.add(meta.document_number)
    meta.own_references = sorted(own_refs)
    for doc_type, pat in DOC_TYPE_RULES:
        if pat.search(head[:3000]):
            meta.document_type = doc_type
            break

    # Publication date: first explicit date in the document header.
    for line in head[:2500].splitlines():
        d = parse_date(line)
        if d:
            meta.publication_date, meta.publication_date_evidence = d, line.strip()[:300]
            break

    for pat in EFFECTIVE_PATTERNS:
        m = pat.search(full)
        if m:
            d = parse_date(m.group("d"))
            if d:
                start = max(0, m.start() - 160)
                meta.effective_date = d
                meta.effective_date_evidence = " ".join(full[start:m.end() + 20].split())
                break
        elif re.search(r"come\s+into\s+(?:force|effect)\s+with\s+immediate\s+effect|with\s+immediate\s+effect", full, re.I):
            meta.effective_date_evidence = "States 'with immediate effect' (no explicit calendar date)."

    meta.title = hint_title or _guess_title(pages[0][1] if pages else "", meta.document_number)
    meta.topics = _match_taxonomy(full, TOPIC_TAXONOMY, 2)
    meta.entities = _match_taxonomy(full, ENTITY_TAXONOMY, 2)
    meta.references = [r for r in find_references(full) if r not in own_refs][:100]

    seen: set[tuple[str, str]] = set()
    for page_no, text in pages:
        for sent in _sentences(text):
            refs = [r for r in find_references(sent) if r not in own_refs]
            if not refs:
                continue
            for rel_type, pat, conf in RELATION_RULES:
                if pat.search(sent):
                    for ref in refs:
                        key = (rel_type, ref)
                        if key in seen:
                            continue
                        seen.add(key)
                        meta.relations.append(Relation(rel_type, ref, conf, sent[:700], page_no))
                    break
            else:
                for ref in refs:
                    if ("REFERENCES", ref) not in seen and ("RELATED_TO", ref) not in seen:
                        seen.add(("RELATED_TO", ref))
                        meta.relations.append(Relation("RELATED_TO", ref, 0.5, sent[:700], page_no))
            # Deadline statements with explicit dates.
        for m in re.finditer(r"(?:on\s+or\s+before|not\s+later\s+than|by|within)\s+([^.;\n]{4,40})", text, re.I):
            d = parse_date(m.group(1))
            if d:
                s = max(0, m.start() - 200)
                meta.deadlines.append({"date": d.isoformat(), "evidence": " ".join(text[s:m.end()].split()),
                                       "page": page_no})
    meta.deadlines = meta.deadlines[:30]
    return meta
