"""Structured PDF report renderer using ReportLab with clickable citations and page numbers."""

from datetime import UTC, datetime
import io
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

from app.models.report import ResearchReport


def _safe_text(value: object) -> str:
    return escape(str(value or "").replace("\x00", "").strip())


def _safe_link_markup(url: str) -> str:
    escaped = _safe_text(url)
    scheme = urlparse(url).scheme.lower()
    if scheme in ("http", "https"):
        return f'<link href="{escaped}" color="#1d4ed8"><u>{escaped}</u></link>'
    return escaped


def build_report_pdf_bytes(report: ResearchReport) -> bytes:
    """Render a persisted ResearchReport into a clean, page-numbered PDF binary."""
    data = report.report_data if isinstance(report.report_data, dict) else {}
    buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer,
        pagesize=LETTER,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.8 * inch,
        bottomMargin=0.75 * inch,
        title=str(data.get("title") or report.title),
        author="WebMind AI 2.0",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=19,
        leading=24,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=6,
    )
    meta_style = ParagraphStyle(
        "ReportMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#475569"),
        spaceAfter=10,
    )
    h2_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=13,
        leading=17,
        textColor=colors.HexColor("#1e293b"),
        spaceBefore=12,
        spaceAfter=5,
    )
    h3_style = ParagraphStyle(
        "SubHeading",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor("#334155"),
        spaceBefore=7,
        spaceAfter=2,
    )
    body_style = ParagraphStyle(
        "ReportBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        leading=14.5,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=6,
    )
    citation_style = ParagraphStyle(
        "CitationBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        leftIndent=10,
        textColor=colors.HexColor("#334155"),
        spaceAfter=6,
    )
    warning_style = ParagraphStyle(
        "InsufficientBanner",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=14,
        backColor=colors.HexColor("#fef3c7"),
        borderPadding=6,
        textColor=colors.HexColor("#92400e"),
        spaceAfter=10,
    )

    created_at = report.created_at
    if created_at.tzinfo is None:
        created_utc = created_at.replace(tzinfo=UTC)
    else:
        created_utc = created_at.astimezone(UTC)
    generated_date = created_utc.strftime("%Y-%m-%d %H:%M UTC")

    story: list = []
    story.append(Paragraph(_safe_text(data.get("title") or report.title), title_style))
    story.append(
        Paragraph(
            f"Generated: {_safe_text(generated_date)} &nbsp;|&nbsp; Report ID: {_safe_text(report.id)}",
            meta_style,
        )
    )
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cbd5e1"), spaceAfter=10))

    if data.get("insufficient_evidence"):
        story.append(
            Paragraph(
                "NOTICE: Insufficient grounded evidence was found in the active project knowledge base "
                "for one or more aspects of this objective.",
                warning_style,
            )
        )

    story.append(Paragraph("1. Research Objective", h2_style))
    story.append(Paragraph(_safe_text(data.get("research_objective") or report.research_objective), body_style))

    story.append(Paragraph("2. Executive Summary", h2_style))
    story.append(Paragraph(_safe_text(data.get("executive_summary") or ""), body_style))

    sources_examined = data.get("sources_examined") or []
    story.append(Paragraph("3. Sources Examined", h2_style))
    if not sources_examined:
        story.append(Paragraph("No indexed sources matched the research objective.", body_style))
    else:
        for src in sources_examined:
            pages = src.get("page_numbers") or []
            page_txt = f" | PDF Pages: {', '.join(str(p) for p in pages)}" if pages else ""
            ctype = str(src.get("content_type") or "text/html")
            story.append(
                Paragraph(
                    f"&bull; <b>{_safe_text(src.get('title'))}</b> ({_safe_text(ctype)}{_safe_text(page_txt)})<br/>"
                    f"{_safe_link_markup(str(src.get('canonical_url') or ''))}",
                    citation_style,
                )
            )

    findings = data.get("key_findings") or []
    story.append(Paragraph("4. Key Findings", h2_style))
    if not findings:
        story.append(Paragraph("No verified findings were generated due to insufficient evidence.", body_style))
    else:
        for idx, finding in enumerate(findings, start=1):
            heading = _safe_text(finding.get("heading") or f"Finding {idx}")
            summary = _safe_text(finding.get("summary") or "")
            story.append(Paragraph(f"{idx}. {heading}", h3_style))
            story.append(Paragraph(summary, body_style))

    comparative = data.get("comparative_analysis")
    if isinstance(comparative, str) and comparative.strip():
        story.append(Paragraph("5. Comparative Analysis", h2_style))
        story.append(Paragraph(_safe_text(comparative), body_style))

    evidence_items = data.get("evidence_and_citations") or []
    story.append(Paragraph("6. Evidence & Citations", h2_style))
    if not evidence_items:
        story.append(Paragraph("No evidence passages attached.", body_style))
    else:
        for ev in evidence_items:
            cid = _safe_text(ev.get("citation_id"))
            title = _safe_text(ev.get("title"))
            section = _safe_text(ev.get("section_heading") or "")
            pages = ev.get("page_numbers") or []
            page_str = (
                f" | Page {', '.join(str(p) for p in pages)}" if pages else ""
            )
            sec_str = f" | Section: {section}" if section else ""
            excerpt = _safe_text(ev.get("excerpt") or "")
            url = str(ev.get("canonical_url") or "")
            story.append(
                Paragraph(
                    f"<b>[{cid}] {title}</b>{_safe_text(sec_str)}{_safe_text(page_str)}<br/>"
                    f"<i>\"{excerpt}\"</i><br/>"
                    f"{_safe_link_markup(url)}",
                    citation_style,
                )
            )

    gaps = data.get("limitations_and_gaps") or []
    story.append(Paragraph("7. Limitations & Information Gaps", h2_style))
    if not gaps:
        story.append(Paragraph("No additional limitations recorded.", body_style))
    else:
        for gap in gaps:
            story.append(Paragraph(f"&bull; {_safe_text(gap)}", body_style))

    story.append(Paragraph("8. Conclusion", h2_style))
    story.append(Paragraph(_safe_text(data.get("conclusion") or ""), body_style))

    references = data.get("references") or []
    story.append(Paragraph("9. References", h2_style))
    if not references:
        story.append(Paragraph("No references.", body_style))
    else:
        for ref in references:
            cid = _safe_text(ref.get("citation_id"))
            title = _safe_text(ref.get("title"))
            page_label = f" ({_safe_text(ref.get('page_label'))})" if ref.get("page_label") else ""
            url = str(ref.get("canonical_url") or "")
            story.append(
                Paragraph(
                    f"[{cid}] {title}{page_label} — {_safe_link_markup(url)}",
                    citation_style,
                )
            )

    story.append(Spacer(1, 8))

    def _draw_footer(canvas_obj, _doc) -> None:
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.setFillColor(colors.HexColor("#64748b"))
        canvas_obj.drawString(0.75 * inch, 0.45 * inch, f"WebMind AI 2.0 | Generated {generated_date}")
        canvas_obj.drawRightString(
            LETTER[0] - 0.75 * inch,
            0.45 * inch,
            f"Page {canvas_obj.getPageNumber()}",
        )
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=_draw_footer, onLaterPages=_draw_footer)
    return buffer.getvalue()
