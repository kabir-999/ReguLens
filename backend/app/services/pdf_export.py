"""Render a generated report (structured JSON) to PDF with ReportLab.

All dynamic text is escaped before being passed to ReportLab's mini-markup parser.
"""

from __future__ import annotations

import io
from html import escape as _html_escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def escape(text: str) -> str:
    """Escape &, < and > for ReportLab paragraph markup (output encoding, not XML parsing)."""
    return _html_escape(text, quote=False)

INK = colors.HexColor("#111827")
MUTED = colors.HexColor("#64748B")
ACCENT = colors.HexColor("#4F46E5")
LINE = colors.HexColor("#E2E8F0")


def _p(text: object, style) -> Paragraph:
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


def render_report_pdf(content: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title=str(content.get("title", "ReguLens report"))[:200],
                            author="ReguLens")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], textColor=INK, fontSize=18, leading=22, spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=INK, fontSize=12.5, leading=16, spaceBefore=10)
    body = ParagraphStyle("b", parent=ss["BodyText"], textColor=INK, fontSize=9.5, leading=13.5)
    small = ParagraphStyle("s", parent=body, textColor=MUTED, fontSize=8, leading=11)
    quote = ParagraphStyle("q", parent=body, leftIndent=8, textColor=colors.HexColor("#334155"), fontName="Helvetica-Oblique")
    label = ParagraphStyle("l", parent=small, textColor=ACCENT, fontName="Helvetica-Bold")

    story: list = [
        _p("ReguLens · Regulatory intelligence", label),
        _p(content.get("title"), h1),
        _p(f"Generated {content.get('generated_at', '')} · Report type: {content.get('report_type', '')}", small),
        Spacer(1, 4), HRFlowable(width="100%", color=LINE), Spacer(1, 6),
    ]
    es = content.get("executive_summary") or {}
    story += [_p(f"Executive summary — {es.get('label', '')}", h2), _p(es.get("text"), body)]
    ver = (es.get("verification") or {}).get("status")
    if ver:
        story.append(_p(f"Summary verification status: {ver}", small))
    conf = content.get("confidence") or {}
    if conf.get("average_finding_confidence") is not None:
        story.append(_p(f"Average finding confidence: {conf['average_finding_confidence']:.2f} (0–1 scale)", small))

    for sec in content.get("sections", []):
        story.append(_p(sec.get("heading"), h2))
        if sec.get("body"):
            story.append(_p(sec["body"], body))
        for it in sec.get("items", []) or []:
            if not isinstance(it, dict):
                continue
            sid = it.get("source_id")
            lead = f"[{sid}] " if sid else ""
            main = it.get("title") or it.get("obligation") or it.get("action") or it.get("text") or it.get("answer")
            story.append(_p(f"{lead}{main}", body))
            meta = []
            for k in ("category", "business_function", "confidence", "verification_status", "review_status",
                      "effective_date", "explanation_source"):
                if it.get(k) not in (None, "", []):
                    meta.append(f"{k.replace('_', ' ')}: {it[k]}")
            if meta:
                story.append(_p(" · ".join(meta), small))
            if it.get("quote"):
                story.append(_p(f"“{str(it['quote'])[:900]}”", quote))
            if it.get("updated_clause"):
                story.append(_p(f"Updated: “{str(it['updated_clause'])[:700]}”", quote))
            if it.get("previous_clause"):
                story.append(_p(f"Previous: “{str(it['previous_clause'])[:500]}”", quote))
            if it.get("explanation"):
                tag = "AI explanation" if it.get("explanation_source") == "llm" else "Rule-based note"
                story.append(_p(f"{tag}: {it['explanation']}", small))
            if it.get("rationale"):
                story.append(_p(f"AI rationale: {it['rationale']}", small))
            story.append(Spacer(1, 4))

    sources = content.get("sources", [])
    if sources:
        story.append(_p("Sources", h2))
        rows = [["ID", "Authority", "Document", "Clause / page", "Version"]]
        for s in sources[:80]:
            rows.append([s.get("source_id", ""), s.get("authority") or "",
                         _p(f"{s.get('title') or ''} ({s.get('document_number') or 'n/a'})", small),
                         f"{s.get('clause_ref') or '—'} / p.{s.get('page') or '—'}", str(s.get("version_number") or "")])
        t = Table(rows, colWidths=[12 * mm, 18 * mm, 95 * mm, 28 * mm, 14 * mm], repeatRows=1)
        t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("FONT", (0, 1), (-1, -1), "Helvetica", 8),
                               ("LINEBELOW", (0, 0), (-1, 0), 0.6, INK), ("LINEBELOW", (0, 1), (-1, -1), 0.3, LINE),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(t)
    for w in content.get("warnings", []):
        story.append(_p(f"Note: {w}", small))
    story += [Spacer(1, 10), HRFlowable(width="100%", color=LINE), _p(content.get("disclaimer"), small)]

    def _footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, "ReguLens — AI-assisted analysis. Not legal advice.")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()
