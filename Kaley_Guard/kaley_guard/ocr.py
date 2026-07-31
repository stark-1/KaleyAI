# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""OCR local (Palier 2) — protéger les IMAGES avant le cloud vision.

Une photo de RIB / passeport / écran = des pixels envoyés au modèle de vision
cloud. Parade LOCALE : Tesseract extrait le texte SUR LA MACHINE, on le passe au
détecteur (règles + coffre + NER), et selon la politique on **caviarde** les zones
sensibles (rectangles noirs) ou on **bloque** l'envoi. L'audio/pixels ne partent
jamais tant qu'ils n'ont pas été screenés localement.

OPTIONNEL, dégradation propre : sans Tesseract/Pillow/pytesseract, `available()`
est False et rien ne casse (la règle « ne pas montrer un secret à la caméra »
reste le filet). Env : KG_OCR_LANG (défaut « fra+eng »).
"""
from __future__ import annotations

import io
import logging
import os

log = logging.getLogger("kaley_guard.ocr")

_STATE: bool | None = None


def _lang() -> str:
    return os.environ.get("KG_OCR_LANG", "").strip() or "fra+eng"


def available() -> bool:
    """True si Tesseract + Pillow + pytesseract sont présents."""
    global _STATE
    if _STATE is None:
        try:
            import pytesseract
            from PIL import Image  # noqa: F401
            pytesseract.get_tesseract_version()
            _STATE = True
        except Exception:  # noqa: BLE001 — binaire/deps absents = dégradation propre
            _STATE = False
    return _STATE


def extract_text(image_bytes: bytes) -> str:
    """Texte OCR d'une image (bytes). '' si OCR indisponible/échec."""
    if not available() or not image_bytes:
        return ""
    try:
        import pytesseract
        from PIL import Image
        img = Image.open(io.BytesIO(image_bytes))
        return pytesseract.image_to_string(img, lang=_lang()) or ""
    except Exception as exc:  # noqa: BLE001
        log.warning("OCR extraction échouée (%s)", type(exc).__name__)
        return ""


# Formes LÂCHES pour l'OCR (bruité) : une forme d'IBAN/carte même mal lue doit être
# caviardée — l'OCR corrompt un chiffre et la validation stricte (mod-97/Luhn) échoue,
# mieux vaut sur-caviarder une image que laisser fuir un RIB.
import re as _re  # noqa: E402
_LOOSE_IBAN = _re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]{2,4}){3,8}\b")
_LOOSE_DIGITS = _re.compile(r"(?:\d[ .-]?){12,}")


def _loose_hits(text: str) -> list[tuple[str, str]]:
    out = []
    for m in _LOOSE_IBAN.finditer(text):
        out.append((m.group(0).strip(), "IBAN?"))
    for m in _LOOSE_DIGITS.finditer(text):
        if sum(c.isdigit() for c in m.group(0)) >= 12:
            out.append((m.group(0).strip(), "NUM?"))
    return out


def screen(image_bytes: bytes, vault_items: list[dict] | None = None,
           profile: str = "standard", use_ner: bool = False, lenient: bool = True) -> dict:
    """Analyse une image : {text, findings:[(val,kind)], sensitive:bool}.
    N'ENVOIE RIEN — juste l'analyse locale. `lenient` (défaut) ajoute les formes
    d'identifiants même non validées (l'OCR corrompt les chiffres)."""
    from kaley_guard.detect import detect, dedup_longest
    text = extract_text(image_bytes)
    if not text:
        return {"text": "", "findings": [], "sensitive": False}
    hits = detect(text, vault_items or [], profile)
    if use_ner:
        try:
            from kaley_guard.detect_ner import detect_ner
            hits = hits + detect_ner(text)
        except Exception:  # noqa: BLE001
            pass
    if lenient:
        hits = hits + _loose_hits(text)
    hits = dedup_longest(hits)
    return {"text": text, "findings": hits, "sensitive": bool(hits)}


def redact(image_bytes: bytes, values: list[str]) -> bytes:
    """Caviarde (rectangles noirs) les mots de l'image appartenant à une des
    `values` sensibles. Renvoie l'image PNG modifiée (ou l'originale si OCR off)."""
    if not available() or not image_bytes or not values:
        return image_bytes
    try:
        import pytesseract
        from PIL import Image, ImageDraw
        img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        # tokens sensibles (normalisés) à noircir mot par mot
        toks: set[str] = set()
        for v in values:
            for w in v.replace("\n", " ").split():
                w = "".join(c for c in w.lower() if c.isalnum())
                if len(w) >= 2:
                    toks.add(w)
        data = pytesseract.image_to_data(img, lang=_lang(), output_type=pytesseract.Output.DICT)
        draw = ImageDraw.Draw(img)
        n = len(data["text"])
        redacted = 0
        for i in range(n):
            word = "".join(c for c in (data["text"][i] or "").lower() if c.isalnum())
            if word and word in toks:
                x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
                draw.rectangle([x - 2, y - 2, x + w + 2, y + h + 2], fill="black")
                redacted += 1
        out = io.BytesIO()
        img.save(out, format="PNG")
        log.info("OCR : %d zone(s) caviardée(s)", redacted)
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001
        log.warning("OCR redaction échouée (%s) — image inchangée", type(exc).__name__)
        return image_bytes
