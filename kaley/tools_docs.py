# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils de génération de documents de Kaley.

PDF (fpdf2), Word (python-docx), Excel (openpyxl), PowerPoint (python-pptx).
Le fichier produit est déposé dans l'outbox média et envoyé à Tille sur
Telegram. Tout est en pur Python (aucune dépendance système).
"""
from __future__ import annotations

import io
import json

from kaley import artifacts, media
from kaley.tools import tool


def _safe_name(name: str, ext: str) -> str:
    name = "".join(c for c in name if c.isalnum() or c in " -_").strip() or "document"
    return name if name.lower().endswith(ext) else f"{name}.{ext}"


@tool(
    name="create_pdf",
    description="Crée un document PDF (note, lettre, rapport) et l'envoie à Tille. "
                "Le contenu peut contenir des sauts de ligne.",
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string", "description": "Nom du fichier (sans extension)."},
            "title": {"type": "string"},
            "content": {"type": "string", "description": "Le corps du document."},
        },
        "required": ["filename", "content"],
    },
)
async def create_pdf(filename: str, content: str, title: str = "") -> str:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)
    w = pdf.epw  # largeur utile (page - marges)
    font, clean = _pdf_font(pdf)   # DejaVu (Unicode : €, guillemets, accents) sinon Helvetica+latin
    if title:
        pdf.set_font(font, "B", 16)
        pdf.multi_cell(w, 10, clean(title), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
    pdf.set_font(font, size=12)
    for line in content.split("\n"):
        text = clean(line)
        if text.strip():
            pdf.multi_cell(w, 7, text, new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.ln(7)
    data = bytes(pdf.output())
    name = _safe_name(filename, "pdf")
    media.add_document(name, data)
    artifacts.archive("pdf", name, data, summary=(title or filename))
    return (f"PDF « {filename} » créé et envoyé à Tille SUR TELEGRAM ({len(data)//1024} Ko). "
            "⚠️ PAS envoyé par mail — si Tille voulait un MAIL, utiliser email_owner avec piece_jointe='dernier'.")


def _latin(text: str) -> str:
    # Repli : polices cœur fpdf2 = latin-1 ; on remplace les caractères hors jeu.
    return text.encode("latin-1", "replace").decode("latin-1")


_DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
_DEJAVU_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _pdf_font(pdf):
    """Renvoie (nom_police, nettoyeur). DejaVu = Unicode complet (€, « », accents) ;
    sinon repli Helvetica + latin-1. Portable : ne casse pas si DejaVu est absente."""
    import os
    if os.path.exists(_DEJAVU):
        pdf.add_font("DejaVu", "", _DEJAVU)
        pdf.add_font("DejaVu", "B", _DEJAVU_B if os.path.exists(_DEJAVU_B) else _DEJAVU)
        return "DejaVu", (lambda t: t)
    return "Helvetica", _latin


@tool(
    name="create_docx",
    description="Crée un document Word (.docx) et l'envoie à Tille.",
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string"},
            "title": {"type": "string"},
            "content": {"type": "string", "description": "Corps ; un paragraphe par ligne."},
        },
        "required": ["filename", "content"],
    },
)
async def create_docx(filename: str, content: str, title: str = "") -> str:
    from docx import Document
    doc = Document()
    if title:
        doc.add_heading(title, level=1)
    for para in content.split("\n"):
        doc.add_paragraph(para)
    buf = io.BytesIO()
    doc.save(buf)
    data = buf.getvalue()
    name = _safe_name(filename, "docx")
    media.add_document(name, data)
    artifacts.archive("docx", name, data, summary=(title or filename))
    return (f"Document Word « {filename} » créé et envoyé à Tille SUR TELEGRAM ({len(data)//1024} Ko). "
            "⚠️ PAS envoyé par mail — si Tille voulait un MAIL, utiliser email_owner avec piece_jointe='dernier'.")


@tool(
    name="create_xlsx",
    description="Crée un tableur Excel (.xlsx) à partir de lignes de données et "
                "l'envoie à Tille. Passe les données comme liste de lignes (chaque "
                "ligne = liste de cellules) ; la 1re ligne sert d'en-têtes.",
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string"},
            "rows": {
                "type": "array",
                "items": {"type": "array", "items": {"type": ["string", "number"]}},
                "description": "Lignes du tableau (la première = en-têtes).",
            },
        },
        "required": ["filename", "rows"],
    },
)
async def create_xlsx(filename: str, rows: list) -> str:
    from openpyxl import Workbook
    if isinstance(rows, str):          # le modèle a passé un JSON en chaîne
        try:
            rows = json.loads(rows)
        except json.JSONDecodeError:
            return "Données invalides : passe « rows » comme liste de lignes."
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row if isinstance(row, list) else [row])
    buf = io.BytesIO()
    wb.save(buf)
    data = buf.getvalue()
    name = _safe_name(filename, "xlsx")
    media.add_document(name, data)
    artifacts.archive("xlsx", name, data, summary=f"{filename} ({len(rows)} lignes)")
    return (f"Tableur Excel « {filename} » créé ({len(rows)} lignes) et envoyé à Tille SUR TELEGRAM. "
            "⚠️ PAS envoyé par mail — si Tille voulait un MAIL, utiliser email_owner avec piece_jointe='dernier'.")


@tool(
    name="create_pptx",
    description="Crée une présentation PowerPoint (.pptx) et l'envoie à Tille. "
                "Passe les diapos comme liste d'objets {title, bullets}.",
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string"},
            "slides": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "bullets": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["title"],
                },
            },
        },
        "required": ["filename", "slides"],
    },
)
async def create_pptx(filename: str, slides: list) -> str:
    from pptx import Presentation
    if isinstance(slides, str):
        try:
            slides = json.loads(slides)
        except json.JSONDecodeError:
            return "Données invalides : passe « slides » comme liste d'objets {title, bullets}."
    prs = Presentation()
    layout = prs.slide_layouts[1]  # titre + contenu
    for s in slides:
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = s.get("title", "")
        body = slide.placeholders[1].text_frame
        bullets = s.get("bullets", []) or []
        if bullets:
            body.text = bullets[0]
            for b in bullets[1:]:
                body.add_paragraph().text = b
    buf = io.BytesIO()
    prs.save(buf)
    data = buf.getvalue()
    name = _safe_name(filename, "pptx")
    media.add_document(name, data)
    artifacts.archive("pptx", name, data, summary=f"{filename} ({len(slides)} diapos)")
    return f"Présentation « {filename} » créée ({len(slides)} diapos) et envoyée à Tille."
