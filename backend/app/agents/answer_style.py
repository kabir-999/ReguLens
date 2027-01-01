"""Read how the user wants the answer shaped (length, extras) from the question itself.

Deterministic, so the model gets one explicit instruction instead of guessing, and the output
budget matches the requested length.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
        "ten": 10, "a single": 1, "single": 1}
_COUNT_RE = re.compile(
    r"\b(?:in|within|under|using|with|max(?:imum)?|only|just)?\s*(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|a single|single)"
    r"\s*(?:-\s*)?(lines?|sentences?|points?|bullets?|bullet points?|words?|paragraphs?)\b", re.I)
_BRIEF_RE = re.compile(r"\b(brief(?:ly)?|short(?:ly)?|quick(?:ly)?|concise(?:ly)?|summar(?:y|ise|ize)|tl;?dr|"
                       r"in a nutshell|one[- ]liner|gist|just tell me|simply)\b", re.I)
_DETAIL_RE = re.compile(r"\b(detail(?:ed|s)?|in depth|in-depth|elaborate|comprehensive(?:ly)?|everything|"
                        r"explain (?:fully|thoroughly)|thorough(?:ly)?|step by step|all about)\b", re.I)
_EXTRA_RE = {
    "example": re.compile(r"\b(examples?|illustrat\w*|scenario|case stud\w*|for instance)\b", re.I),
    "advantages": re.compile(r"\b(advantages?|benefits?|pros?|merits?|upsides?)\b", re.I),
    "why_it_matters": re.compile(r"\b(why|need|importance|important|purpose|significance|rationale)\b", re.I),
}


@dataclass(frozen=True)
class AnswerStyle:
    kind: str  # exact | brief | detailed
    instruction: str
    extras: tuple[str, ...]  # which insight fields to fill
    max_tokens: int


def answer_style(question: str) -> AnswerStyle:
    q = question or ""
    asked = tuple(k for k, rx in _EXTRA_RE.items() if rx.search(q))
    m = _COUNT_RE.search(q)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM[m.group(1).lower()]
        unit = m.group(2).lower().rstrip("s").replace("bullet point", "point").replace("bullet", "point")
        instruction = (f"The user asked for exactly {n} {unit}{'s' if n != 1 else ''}. The \"answer\" field MUST be "
                       f"exactly {n} {unit}{'s' if n != 1 else ''}"
                       + (" (one per line, numbered)" if unit in ("line", "point", "sentence") and n > 1 else "")
                       + ". Pack the most important facts into that space. No preamble.")
        return AnswerStyle("exact", instruction, asked, 350 + 40 * n if unit != "word" else 300 + 2 * n)
    if _BRIEF_RE.search(q) and not _DETAIL_RE.search(q):
        return AnswerStyle("brief", "The user wants a brief answer: 3-4 lines covering only the key requirement, "
                                    "figures and who it applies to. No preamble.", asked, 700)
    return AnswerStyle(
        "detailed",
        "Answer in detail (10-12 lines): one or two opening sentences that directly answer the question, then "
        "numbered points covering who it applies to, the exact requirements, figures, limits, timelines, "
        "procedures, conditions, exceptions and consequences. When several documents are relevant, name each.",
        ("why_it_matters", "advantages", "example"), 1800)
