# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils d'édition de documents pour le PC de Kaley.

Édition de classeurs (.xlsx), documents (.docx) et formulaires PDF, plus l'OCR
de scans/images via le modèle vision. La LECTURE accepte n'importe quel chemin ;
l'ÉCRITURE se fait sur place si le fichier est déjà dans ~/Kaley_PC, sinon sur
une COPIE déposée dans ~/Kaley_PC/docs (on ne modifie jamais l'original de Tille
sans le vouloir).
"""
from __future__ import annotations

import asyncio
import base64
import shutil
from pathlib import Path

from kaley import pc
from kaley.config import config
from kaley.tools import tool


def _read_path(fichier: str) -> Path:
    p = Path(fichier).expanduser()
    if not p.is_absolute():
        p = pc.DOCS / fichier
    return p


def _editable(fichier: str) -> tuple[Path, str]:
    """Renvoie (chemin éditable, note). Sur place si déjà dans le PC de Kaley,
    sinon une copie dans ~/Kaley_PC/docs."""
    pc.ensure()
    src = _read_path(fichier)
    root = pc.PC_DIR.resolve()
    if src.exists() and (root in src.resolve().parents):
        return src, "(sur place)"
    dst = pc.DOCS / src.name
    if src.exists():
        shutil.copy2(src, dst)
    return dst, f"(copie éditée → {dst})"


@tool(
    name="lire_classeur",
    description="Lit un classeur Excel (.xlsx) et renvoie son contenu (feuilles et cellules).",
    parameters={"type": "object", "properties": {"fichier": {"type": "string"},
                "max_lignes": {"type": "integer", "default": 50}}, "required": ["fichier"]},
)
async def lire_classeur(fichier: str, max_lignes: int = 50) -> str:
    def _do():
        import openpyxl
        wb = openpyxl.load_workbook(_read_path(fichier), data_only=True)
        out = []
        for ws in wb.worksheets:
            out.append(f"— Feuille « {ws.title} » ({ws.max_row}×{ws.max_column}) —")
            for r in ws.iter_rows(max_row=min(ws.max_row, max_lignes), values_only=True):
                out.append(" | ".join("" if v is None else str(v) for v in r))
        return "\n".join(out) or "(classeur vide)"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return f"Lecture impossible ({type(exc).__name__}: {str(exc)[:120]})."


@tool(
    name="editer_classeur",
    description="Modifie des cellules d'un classeur Excel (.xlsx). modifs = liste "
                "d'objets {cellule:'A1', valeur:'x', feuille?:'Feuil1'}. Crée le "
                "fichier s'il n'existe pas.",
    parameters={
        "type": "object",
        "properties": {
            "fichier": {"type": "string"},
            "modifs": {"type": "array", "items": {"type": "object", "properties": {
                "cellule": {"type": "string"}, "valeur": {}, "feuille": {"type": "string"}}}},
        },
        "required": ["fichier", "modifs"],
    },
)
async def editer_classeur(fichier: str, modifs: list) -> str:
    def _do():
        import openpyxl
        path, note = _editable(fichier)
        if path.exists():
            wb = openpyxl.load_workbook(path)
        else:
            wb = openpyxl.Workbook()
        for m in modifs:
            ws = wb[m["feuille"]] if m.get("feuille") and m["feuille"] in wb.sheetnames else wb.active
            ws[m["cellule"]] = m.get("valeur")
        path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(path)
        return f"✅ {len(modifs)} cellule(s) modifiée(s) dans {path.name} {note}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return f"Édition impossible ({type(exc).__name__}: {str(exc)[:120]})."


@tool(
    name="editer_document",
    description="Édite un document Word (.docx) : action='ajouter' (ajoute un "
                "paragraphe `texte`) ou 'remplacer' (remplace `ancien` par `nouveau`).",
    parameters={
        "type": "object",
        "properties": {
            "fichier": {"type": "string"},
            "action": {"type": "string", "enum": ["ajouter", "remplacer"]},
            "texte": {"type": "string"}, "ancien": {"type": "string"}, "nouveau": {"type": "string"},
        },
        "required": ["fichier", "action"],
    },
)
async def editer_document(fichier: str, action: str, texte: str = "",
                          ancien: str = "", nouveau: str = "") -> str:
    def _do():
        import docx
        path, note = _editable(fichier)
        doc = docx.Document(str(path)) if path.exists() else docx.Document()
        if action == "ajouter":
            doc.add_paragraph(texte)
            msg = "paragraphe ajouté"
        else:
            n = 0
            for p in doc.paragraphs:
                if ancien and ancien in p.text:
                    # Word fractionne souvent un mot sur plusieurs runs : on
                    # recombine le paragraphe pour remplacer de façon fiable.
                    nouveau_txt = p.text.replace(ancien, nouveau)
                    for r in list(p.runs):
                        r.text = ""
                    if p.runs:
                        p.runs[0].text = nouveau_txt
                    else:
                        p.add_run(nouveau_txt)
                    n += 1
            msg = f"{n} remplacement(s)"
        path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(path))
        return f"✅ {msg} dans {path.name} {note}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return f"Édition impossible ({type(exc).__name__}: {str(exc)[:120]})."


@tool(
    name="remplir_pdf",
    description="Remplit les champs d'un formulaire PDF. champs = objet "
                "{nom_du_champ: valeur}. Le PDF rempli est enregistré dans ~/Kaley_PC/docs.",
    parameters={"type": "object", "properties": {
        "fichier": {"type": "string"}, "champs": {"type": "object"}}, "required": ["fichier", "champs"]},
)
async def remplir_pdf(fichier: str, champs: dict) -> str:
    def _do():
        # pypdf (BSD) plutôt que PyMuPDF (AGPL/commercial Artifex) : PyMuPDF
        # contaminait la licence et rendait la double licence impossible
        # (audit 26/07). pypdf couvre le remplissage de formulaires.
        from pypdf import PdfReader, PdfWriter
        path, note = _editable(fichier)
        reader = PdfReader(str(path))
        writer = PdfWriter(clone_from=reader)
        n = 0
        for page in writer.pages:
            names = {a.get("/T") for a in (page.get("/Annots") or [])
                     if hasattr(a, "get")} if page.get("/Annots") else set()
            todo = {k: str(v) for k, v in champs.items() if k in names}
            if todo:
                writer.update_page_form_field_values(page, todo)
                n += len(todo)
        import os
        tmp = str(path) + ".tmp.pdf"          # éviter de réécrire le fichier ouvert
        with open(tmp, "wb") as fh:
            writer.write(fh)
        os.replace(tmp, str(path))
        return f"✅ {n} champ(s) rempli(s) dans {path.name} {note}"
    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001
        return f"Remplissage impossible ({type(exc).__name__}: {str(exc)[:120]})."


@tool(
    name="ocr_document",
    description="Lit le texte d'un document scanné ou d'une image (PDF-image, PNG, "
                "JPG, WEBP) par OCR via le modèle vision. Renvoie le texte transcrit.",
    parameters={"type": "object", "properties": {"fichier": {"type": "string"},
                "max_pages": {"type": "integer", "default": 4}}, "required": ["fichier"]},
)
async def ocr_document(fichier: str, max_pages: int = 4) -> str:
    p = _read_path(fichier)
    if not p.exists():
        return f"Fichier introuvable : {p}"
    images: list[tuple[str, bytes]] = []
    try:
        if p.suffix.lower() == ".pdf":
            # pypdfium2 (Apache/BSD) plutôt que PyMuPDF (AGPL) — même raison.
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(str(p))
            try:
                import io
                for i in range(min(len(doc), max_pages)):
                    bmp = doc[i].render(scale=150 / 72)
                    buf = io.BytesIO()
                    bmp.to_pil().save(buf, format="PNG")
                    images.append(("image/png", buf.getvalue()))
            finally:
                doc.close()
        elif p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            mime = "image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "image/" + p.suffix.lower().lstrip(".")
            images.append((mime, p.read_bytes()))
        else:
            return "Format non géré (PDF image, PNG, JPG, WEBP)."
    except Exception as exc:  # noqa: BLE001
        return f"Préparation OCR impossible ({type(exc).__name__})."

    content = [{"type": "text", "text": "Transcris fidèlement TOUT le texte de ce document, "
                "en conservant la mise en forme et l'ordre. Réponds uniquement le texte."}]
    for mime, b in images:
        url = f"data:{mime};base64," + base64.b64encode(b).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": url}})
    try:
        from kaley.llm import get_llm
        res = await get_llm().chat([{"role": "user", "content": content}],
                                   model_override=config.model_vision, max_tokens=2000,
                                   use_cache=False)
        return res.text or "(aucun texte détecté)"
    except Exception as exc:  # noqa: BLE001
        return f"OCR impossible ({type(exc).__name__}: {str(exc)[:120]})."
