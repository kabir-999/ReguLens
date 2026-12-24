"""PDF text + table extraction with structure preservation and OCR fallback.

PyMuPDF is the primary extractor. Pages with no extractable text (scanned) fall back to
Tesseract OCR when available. Tables are detected with PyMuPDF's table finder and emitted
as Markdown blocks so they survive chunking. Running headers/footers repeated across pages
are stripped. Docling can be enabled for higher-fidelity layout analysis (optional extra).
"""

from __future__ import annotations

import re
import shutil
from collections import Counter
from dataclasses import dataclass, field

import pymupdf as fitz

from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger("pdf")


@dataclass
class PageText:
    number: int  # 1-based
    text: str
    tables: list[str] = field(default_factory=list)
    ocr: bool = False


@dataclass
class ExtractedDocument:
    pages: list[PageText]
    page_count: int
    method: str  # text | ocr | mixed
    metadata: dict

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)


def _ocr_available() -> bool:
    return get_settings().ocr_enabled and shutil.which("tesseract") is not None


def _ocr_page(page: fitz.Page) -> str:
    import io

    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=220)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    return pytesseract.image_to_string(img, lang="eng", timeout=120)


def _table_to_markdown(rows: list[list[str | None]]) -> str:
    clean = [[(c or "").replace("\n", " ").strip() for c in row] for row in rows if row]
    clean = [r for r in clean if any(r)]
    if len(clean) < 2:
        return ""
    width = max(len(r) for r in clean)
    clean = [r + [""] * (width - len(r)) for r in clean]
    out = ["| " + " | ".join(clean[0]) + " |", "|" + "---|" * width]
    out += ["| " + " | ".join(r) + " |" for r in clean[1:]]
    return "\n".join(out)


def _strip_running_lines(pages: list[PageText]) -> None:
    if len(pages) < 3:
        return
    counter: Counter[str] = Counter()
    for p in pages:
        lines = [ln.strip() for ln in p.text.splitlines() if ln.strip()]
        edge = set(lines[:2] + lines[-2:])
        counter.update(re.sub(r"\d+", "#", ln) for ln in edge)
    threshold = max(3, int(len(pages) * 0.6))
    running = {ln for ln, n in counter.items() if n >= threshold and len(ln) < 120}
    if not running:
        return
    for p in pages:
        kept = [ln for ln in p.text.splitlines() if re.sub(r"\d+", "#", ln.strip()) not in running]
        p.text = "\n".join(kept)


def _normalise(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"-\n(?=[a-z])", "", text)  # de-hyphenate line breaks
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pdf(content: bytes) -> ExtractedDocument:
    doc = fitz.open(stream=content, filetype="pdf")
    try:
        pages: list[PageText] = []
        ocr_pages = 0
        ocr_ok = _ocr_available()
        for i, page in enumerate(doc):
            text = page.get_text("text", sort=True) or ""
            tables: list[str] = []
            try:
                found = page.find_tables()
                for t in found.tables[:10]:
                    md = _table_to_markdown(t.extract())
                    if md:
                        tables.append(md)
            except Exception as exc:  # table finder is best-effort
                log.debug("table_extract_failed", page=i + 1, error=str(exc)[:100])
            is_ocr = False
            if len(text.strip()) < 40 and ocr_ok and (page.get_images() or not text.strip()):
                try:
                    text = _ocr_page(page)
                    is_ocr = True
                    ocr_pages += 1
                except Exception as exc:
                    log.warning("ocr_failed", page=i + 1, error=str(exc)[:200])
            pages.append(PageText(number=i + 1, text=_normalise(text), tables=tables, ocr=is_ocr))
        _strip_running_lines(pages)
        method = "text" if ocr_pages == 0 else ("ocr" if ocr_pages == len(pages) else "mixed")
        meta = {k: v for k, v in (doc.metadata or {}).items() if v and k in ("title", "author", "subject",
                                                                                "creationDate", "modDate")}
        return ExtractedDocument(pages=pages, page_count=doc.page_count, method=method, metadata=meta)
    finally:
        doc.close()
