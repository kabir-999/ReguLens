"""Clause-aware chunking for regulatory documents.

Chunks follow the document's own numbering (chapters, numbered paragraphs, sub-clauses,
annexes). Small units are merged with their neighbours inside the same section; oversized
clauses are split first at sub-clause boundaries and only then at sentence boundaries, so a
chunk never silently spans two numbered clauses. Tables become dedicated chunks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHAPTER_RE = re.compile(r"^(?:CHAPTER|Chapter|PART|Part|SECTION|Section)\s+([IVXLC]+|\d{1,3}|[A-Z])\b[\s.:\-–]*(.*)$")
ANNEX_RE = re.compile(r"^(Annex(?:ure)?|Appendix|Schedule)\s*[-–:]?\s*([IVXLC\d]+|[A-Z])?\b[\s.:\-–]*(.*)$", re.I)
NUMBERED_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})(?:\.|\))?\s+(?=[A-Z(\"'‘“])(.*)$")
SUBCLAUSE_RE = re.compile(r"^\(\s*([a-z]{1,2}|[ivxl]{1,6}|\d{1,2})\s*\)\s+(.*)$")

TARGET_TOKENS = 380
MAX_TOKENS = 520
MIN_TOKENS = 45


@dataclass
class Chunk:
    text: str
    clause_ref: str | None
    section_ref: str | None
    heading: str | None
    page_start: int
    page_end: int
    is_table: bool = False

    @property
    def token_count(self) -> int:
        return estimate_tokens(self.text)


@dataclass
class _Unit:
    clause_ref: str | None
    section_ref: str | None
    heading: str | None
    lines: list[tuple[int, str]]  # (page, line)
    sub_starts: list[int]  # indexes in lines where sub-clauses start


def estimate_tokens(text: str) -> int:
    return int(len(re.findall(r"\S+", text)) * 1.33) + 1


def _looks_like_date_or_amount(line: str) -> bool:
    return bool(re.match(r"^\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|^\d+(?:\.\d+)?\s*(?:lakh|crore|%|per\s+cent)", line, re.I))


def _segment(pages: list[tuple[int, str]]) -> list[_Unit]:
    units: list[_Unit] = []
    section_ref: str | None = None
    current = _Unit(None, None, "Preamble", [], [])

    def flush() -> None:
        nonlocal current
        if any(t.strip() for _, t in current.lines):
            units.append(current)

    for page_no, text in pages:
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            m_ch = CHAPTER_RE.match(line)
            m_an = ANNEX_RE.match(line) if len(line) < 160 else None
            m_num = NUMBERED_RE.match(line) if not _looks_like_date_or_amount(line) else None
            if m_ch and len(line) < 160:
                flush()
                section_ref = f"{line.split()[0].title()} {m_ch.group(1)}"
                current = _Unit(None, section_ref, (m_ch.group(2) or line)[:300] or line[:300], [(page_no, line)], [])
            elif m_an and (m_an.group(2) or line.lower().startswith(("annex", "appendix"))):
                flush()
                section_ref = f"{m_an.group(1).title()} {m_an.group(2) or ''}".strip()
                current = _Unit(section_ref, section_ref, line[:300], [(page_no, line)], [])
            elif m_num and len(m_num.group(1).split(".")) <= 4:
                flush()
                ref = m_num.group(1)
                rest = m_num.group(2)
                heading = rest if len(rest) < 120 and not rest.rstrip().endswith((".", ";", ",")) else None
                current = _Unit(ref, section_ref, heading, [(page_no, line)], [])
            else:
                if SUBCLAUSE_RE.match(line):
                    current.sub_starts.append(len(current.lines))
                current.lines.append((page_no, line))
    flush()
    return units


def _join(lines: list[tuple[int, str]]) -> str:
    text = " ".join(t for _, t in lines)
    # restore list structure for readability
    text = re.sub(r"\s+(\((?:[a-z]{1,2}|[ivxl]{1,6})\)\s)", r"\n\1", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _split_sentences(text: str, max_tokens: int) -> list[str]:
    sents = re.split(r"(?<=[.;:])\s+(?=[A-Z(])", text)
    parts, buf = [], ""
    for s in sents:
        if buf and estimate_tokens(buf + " " + s) > max_tokens:
            parts.append(buf.strip())
            buf = s
        else:
            buf = f"{buf} {s}" if buf else s
    if buf.strip():
        parts.append(buf.strip())
    # hard split runaway sentences
    out = []
    for p in parts:
        words = p.split()
        while estimate_tokens(" ".join(words)) > MAX_TOKENS * 1.5:
            out.append(" ".join(words[:300]))
            words = words[300:]
        out.append(" ".join(words))
    return [o for o in out if o]


def _unit_to_chunks(u: _Unit) -> list[Chunk]:
    text = _join(u.lines)
    pages = [p for p, _ in u.lines]
    if estimate_tokens(text) <= MAX_TOKENS:
        return [Chunk(text, u.clause_ref, u.section_ref, u.heading, min(pages), max(pages))]
    # split at sub-clause boundaries first
    bounds = [0, *[s for s in u.sub_starts if s > 0], len(u.lines)]
    groups: list[list[tuple[int, str]]] = []
    buf: list[tuple[int, str]] = []
    for a, b in zip(bounds, bounds[1:], strict=False):
        seg = u.lines[a:b]
        if buf and estimate_tokens(_join(buf + seg)) > TARGET_TOKENS:
            groups.append(buf)
            buf = []
        buf = buf + seg
    if buf:
        groups.append(buf)
    chunks: list[Chunk] = []
    for g in groups:
        g_text = _join(g)
        g_pages = [p for p, _ in g]
        pieces = [g_text] if estimate_tokens(g_text) <= MAX_TOKENS else _split_sentences(g_text, TARGET_TOKENS)
        for piece in pieces:
            chunks.append(Chunk(piece, u.clause_ref, u.section_ref, u.heading, min(g_pages), max(g_pages)))
    if len(chunks) > 1:
        lead = f"[{u.clause_ref or u.section_ref or 'Preamble'} continued] "
        for i, c in enumerate(chunks[1:], start=2):
            c.text = lead + c.text
            c.heading = (u.heading or "") + f" (part {i})" if u.heading else f"(part {i})"
    return chunks


def chunk_document(pages: list[tuple[int, str]], tables: list[tuple[int, str]] | None = None) -> list[Chunk]:
    units = _segment(pages)
    chunks: list[Chunk] = []
    for u in units:
        chunks.extend(_unit_to_chunks(u))
    # merge undersized chunks with the following chunk when they share a section and the
    # first has no clause number of its own (e.g. headings, preamble fragments)
    merged: list[Chunk] = []
    for c in chunks:
        prev = merged[-1] if merged else None
        if (prev and prev.token_count < MIN_TOKENS and prev.section_ref == c.section_ref
                and (prev.clause_ref is None or prev.clause_ref == c.clause_ref or prev.heading == prev.text.strip())
                and prev.token_count + c.token_count <= MAX_TOKENS):
            merged[-1] = Chunk(prev.text + "\n" + c.text, c.clause_ref or prev.clause_ref, c.section_ref,
                               prev.heading or c.heading, prev.page_start, c.page_end)
        else:
            merged.append(c)
    for page_no, md in tables or []:
        owner = next((c for c in reversed(merged) if c.page_start <= page_no), None)
        merged.append(Chunk(md, owner.clause_ref if owner else None, owner.section_ref if owner else None,
                            "Table", page_no, page_no, is_table=True))
    return [c for c in merged if c.text.strip()]
