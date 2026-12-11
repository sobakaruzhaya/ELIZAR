"""Build encrypted reports before publishing their database paths."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import msoffcrypto
from docx import Document

import config


def _write_docx(document, target, password):
    with TemporaryDirectory(dir=target.parent) as directory:
        plain = Path(directory) / "plain.docx"
        encrypted = Path(directory) / "encrypted.docx"
        document.save(plain)
        with plain.open("rb") as source, encrypted.open("wb") as output:
            msoffcrypto.OfficeFile(source).encrypt(password, output)
        encrypted.replace(target)


def write_transcript(lines, target, password):
    template = config.BOT_DIR / "app" / "decryption.docx"
    document = Document(template)
    for line in lines:
        document.add_paragraph(line)
    _write_docx(document, target, password)


def write_protocol(minutes, docx_path, pdf_path, password):
    """Publish both forms from the same validated set of decisions."""
    with TemporaryDirectory(dir=pdf_path.parent) as directory:
        staging = Path(directory)
        for brief, word, pdf in (
            (False, docx_path, pdf_path),
            (True, docx_path.with_name("brief.docx"), pdf_path.with_name("brief.pdf")),
        ):
            _render_form(minutes, brief, staging / word.name, staging / pdf.name, password)
        for path in staging.iterdir():
            path.replace(pdf_path.parent / path.name)


def _render_form(minutes, brief, word, pdf, password):
    from io import BytesIO
    from xml.sax.saxutils import escape

    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt
    from pypdf import PdfWriter
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    form = "brief.docx" if brief else "full.docx"
    doc = Document(config.BOT_DIR / "templates" / form)
    section = doc.sections[0]
    dimensions = (section.page_width.pt, section.page_height.pt)
    margins = dict(leftMargin=section.left_margin.pt, rightMargin=section.right_margin.pt,
                   topMargin=section.top_margin.pt, bottomMargin=section.bottom_margin.pt)
    body = doc.element.body
    body.clear_content()  # Keep the template's section properties and page geometry.
    fonts = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
    regular, bold = fonts / "times.ttf", fonts / "timesbd.ttf"
    if not regular.is_file():
        fonts = Path("/usr/share/fonts/truetype/dejavu")
        regular, bold = fonts / "DejaVuSerif.ttf", fonts / "DejaVuSerif-Bold.ttf"
    pdfmetrics.registerFont(TTFont("MinutesRoman", str(regular)))
    pdfmetrics.registerFont(TTFont("MinutesBold", str(bold)))

    story = []
    for role, text in minutes.blocks(brief):
        centered = role in {"center", "title", "metadata"}
        strong = role in {"title", "heading", "label"}
        size = 16 if role == "title" else 12
        before = 10 if role in {"heading", "signature"} else 0
        keep = role in {"title", "heading", "label"} or (role == "signature" and text.startswith("Председатель"))
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if centered else WD_ALIGN_PARAGRAPH.LEFT
        fmt = paragraph.paragraph_format
        fmt.space_before, fmt.space_after = Pt(before), Pt(4)
        fmt.line_spacing = 1.12
        fmt.keep_with_next = keep
        run = paragraph.add_run(text)
        run.font.name, run.font.size, run.bold = "Times New Roman", Pt(size), strong
        style = ParagraphStyle(role, fontName="MinutesBold" if strong else "MinutesRoman",
                               fontSize=size, leading=size * 1.2, spaceBefore=before, spaceAfter=4,
                               keepWithNext=keep, alignment=TA_CENTER if centered else TA_LEFT)
        story.append(Paragraph(escape(text), style))
    with BytesIO() as plain:
        SimpleDocTemplate(plain, pagesize=dimensions, **margins).build(story)
        plain.seek(0)
        with PdfWriter(clone_from=plain) as writer:
            writer.encrypt(password, algorithm="AES-256")
            writer.write(str(pdf))
    _write_docx(doc, word, password)
