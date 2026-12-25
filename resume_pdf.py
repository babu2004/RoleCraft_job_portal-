"""Printable resume PDF generation using ReportLab Platypus flowables."""

from html import escape
from io import BytesIO


def _paragraph(text, style):
    from reportlab.platypus import Paragraph

    safe = escape(str(text or "")).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")
    return Paragraph(safe, style)


def generate_resume_pdf(data, template="classic"):
    """Create a paginated PDF byte string from validated resume data."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Spacer, KeepTogether

    accent = colors.HexColor("#0F5B78" if template == "modern" else "#18324B")
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=letter, rightMargin=.65 * inch, leftMargin=.65 * inch,
        topMargin=.58 * inch, bottomMargin=.58 * inch, title="Resume",
        author=(data.get("contact") or {}).get("name", ""),
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ResumeTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=22, leading=26, textColor=accent, alignment=TA_CENTER if template == "modern" else TA_LEFT, spaceAfter=5, wordWrap="CJK")
    contact_style = ParagraphStyle("ResumeContact", parent=styles["Normal"], fontSize=9, leading=13, textColor=colors.HexColor("#425466"), alignment=TA_CENTER if template == "modern" else TA_LEFT, spaceAfter=12, wordWrap="CJK")
    heading_style = ParagraphStyle("ResumeHeading", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=accent, spaceBefore=10, spaceAfter=4, keepWithNext=True, wordWrap="CJK")
    body_style = ParagraphStyle("ResumeBody", parent=styles["BodyText"], fontSize=9.5, leading=13, spaceAfter=4, wordWrap="CJK")
    entry_style = ParagraphStyle("ResumeEntry", parent=body_style, fontName="Helvetica-Bold", spaceBefore=4, spaceAfter=2, keepWithNext=True)

    story = []
    contact = data.get("contact") or {}
    story.append(_paragraph(contact.get("name", "Resume"), title_style))
    contact_line = " · ".join(value for value in (contact.get("email"), contact.get("phone"), contact.get("location"), contact.get("website")) if value)
    if contact_line:
        story.append(_paragraph(contact_line, contact_style))

    def section(title, values):
        if values:
            story.append(_paragraph(title.upper(), heading_style))
            story.append(_paragraph(" ", body_style))

    if data.get("summary"):
        section("Professional Summary", True)
        story.append(_paragraph(data["summary"], body_style))
    for key, heading, title_keys, meta_keys in (
        ("experience", "Work Experience", ("title", "company"), ("location", "dates")),
        ("education", "Education", ("credential", "school"), ("location", "dates")),
        ("projects", "Projects", ("name",), ("technologies", "link")),
    ):
        entries = data.get(key) or []
        if entries:
            section(heading, entries)
            for entry in entries:
                primary = " — ".join(value for value in (entry.get(field) for field in title_keys) if value)
                meta = " · ".join(value for value in (entry.get(field) for field in meta_keys) if value)
                group = []
                if primary:
                    group.append(_paragraph(primary, entry_style))
                if meta:
                    group.append(_paragraph(meta, body_style))
                if entry.get("details"):
                    group.append(_paragraph(entry["details"], body_style))
                if group:
                    story.extend(group)
    skills = data.get("skills") or []
    if skills:
        section("Skills", skills)
        story.append(_paragraph(" · ".join(skills), body_style))

    document.build(story)
    return buffer.getvalue()
