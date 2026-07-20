from io import BytesIO
from html import escape
from pathlib import Path


def safe_paragraph_text(value):
    text = "Not answered" if value is None or value == "" else str(value)
    return escape(text).replace("\n", "<br/>")


def register_pdf_font(styles):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for font_path in (
        "/Library/Fonts/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    ):
        if Path(font_path).exists():
            pdfmetrics.registerFont(TTFont("SchoolUnicode", font_path))
            for style in styles.byName.values():
                style.fontName = "SchoolUnicode"
            return "SchoolUnicode"
    return "Helvetica"


def build_response_pdf(submission, answer_rows):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=42, leftMargin=42, topMargin=42, bottomMargin=42)
    styles = getSampleStyleSheet()
    register_pdf_font(styles)
    story = [
        Paragraph(safe_paragraph_text(submission.quiz.title), styles["Title"]),
        Paragraph(f"Student: {safe_paragraph_text(submission.student_name)}", styles["Normal"]),
        Paragraph(f"Class: {safe_paragraph_text(submission.class_name)}", styles["Normal"]),
        Paragraph(f"Subject: {safe_paragraph_text(submission.subject)}", styles["Normal"]),
        Paragraph(f"Submitted: {submission.submitted_at.strftime('%Y-%m-%d %H:%M')}", styles["Normal"]),
        Spacer(1, 0.25 * inch),
    ]
    for index, row in enumerate(answer_rows, start=1):
        story.append(Paragraph(f"Q{index}. {safe_paragraph_text(row['question'].question_text)}", styles["Heading3"]))
        story.append(Paragraph(safe_paragraph_text(row["answer"]), styles["BodyText"]))
        story.append(Spacer(1, 0.16 * inch))
    doc.build(story)
    buffer.seek(0)
    return buffer


def build_grades_pdf(quiz, submissions, grade_rows):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=42, leftMargin=42, topMargin=42, bottomMargin=42)
    styles = getSampleStyleSheet()
    font_name = register_pdf_font(styles)
    story = [
        Paragraph(f"Grades - {safe_paragraph_text(quiz.title)}", styles["Title"]),
        Paragraph(f"Class: {safe_paragraph_text(quiz.class_name or 'All classes')}", styles["Normal"]),
        Paragraph(f"Subject: {safe_paragraph_text(quiz.subject or 'Not specified')}", styles["Normal"]),
        Paragraph(f"Quiz Date: {quiz.created_at.strftime('%Y-%m-%d')}", styles["Normal"]),
        Spacer(1, 0.25 * inch),
    ]
    table_data = [["Student", "Class", "Subject", "Status", "Marks"]]
    for submission in submissions:
        row = grade_rows.get(submission.id, {})
        table_data.append([
            submission.student_name,
            submission.class_name,
            submission.subject,
            "Graded" if submission.graded_at else "Submitted, not graded",
            row.get("marks", "Pending"),
        ])
    if len(table_data) == 1:
        table_data.append(["Quiz not attempted", "", "", "", ""])
    table = Table(table_data, colWidths=[1.7 * inch, 1.1 * inch, 1.25 * inch, 1.6 * inch, 1.2 * inch])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef7")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#c8d1df")),
        ("FONTNAME", (0, 0), (-1, -1), font_name),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)
    doc.build(story)
    buffer.seek(0)
    return buffer
