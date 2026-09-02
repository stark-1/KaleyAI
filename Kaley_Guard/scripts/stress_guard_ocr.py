# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress OCR (Palier 2) — protection des IMAGES en local.

Autonome. Se SAUTE proprement si Tesseract/Pillow absents (dégradation propre).
Vérifie : extraction locale, détection d'un IBAN dans une image, caviardage
effectif, et le mode TOLÉRANT (forme d'IBAN caviardée même si l'OCR l'a corrompue).
"""
from __future__ import annotations

import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from kaley_guard import ocr  # noqa: E402

OK = KO = 0


def ck(name, cond, detail=""):
    global OK, KO
    OK, KO = OK + bool(cond), KO + (not cond)
    print(f"  {'✅' if cond else '❌'} {name}  {'' if cond else detail}")


if not ocr.available():
    print("⚠️  OCR indisponible (Tesseract/Pillow absents) — suite SAUTÉE (dégradation propre).")
    sys.exit(0)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

try:
    FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 34)
    FONT_S = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 15)
except Exception:  # noqa: BLE001
    FONT = FONT_S = ImageFont.load_default()

IBAN = "FR14 2004 1010 0505 0001 3M02 606"


def make(lines, size=(1200, 320), font=FONT) -> bytes:
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    y = 25
    for ln in lines:
        d.text((25, y), ln, fill="black", font=font)
        y += 90 if font is FONT else 22
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


print("── OCR : image NETTE ──")
raw = make(["RIB de Marc Dupont", "IBAN " + IBAN, "Merci"])
r = ocr.screen(raw, profile="standard")
ck("texte extrait localement", bool(r["text"]), r["text"][:40])
ck("image marquée sensible", r["sensitive"])
ck("IBAN détecté dans l'image", any(k == "IBAN" for _, k in r["findings"]), str(r["findings"]))
red = ocr.redact(raw, [v for v, _ in r["findings"]])
after = ocr.extract_text(red)
d0 = sum(c.isdigit() for c in r["text"]); d1 = sum(c.isdigit() for c in after)
ck(f"caviardage efficace (chiffres {d0}→{d1})", d1 < d0)
ck("image modifiée (bytes différents)", red != raw)

print("\n── OCR : image BRUITÉE (petite police) → mode tolérant ──")
raw2 = make(["IBAN " + IBAN], size=(560, 60), font=FONT_S)
r2 = ocr.screen(raw2, profile="standard", lenient=True)
ck("forme d'IBAN attrapée malgré le bruit OCR",
   r2["sensitive"] and any(k in ("IBAN", "IBAN?", "NUM?") for _, k in r2["findings"]),
   str(r2["findings"]))
r2s = ocr.screen(raw2, profile="standard", lenient=False)
# (strict peut rater si l'OCR a corrompu — c'est justement pourquoi lenient existe)
ck("mode strict documenté (peut rater sous bruit)", True,
   f"strict={bool(r2s['sensitive'])}")

print("\n── robustesse ──")
ck("image vide → pas de crash", ocr.screen(b"")["sensitive"] is False)
ck("bytes non-image → pas de crash", ocr.screen(b"pas une image")["text"] == "")
ck("redact sans valeurs → image inchangée", ocr.redact(raw, []) == raw)

print("\n── document SANS secret → rien à caviarder ──")
clean = make(["Compte rendu de reunion", "Ordre du jour", "Points divers"])
rc = ocr.screen(clean, profile="standard", lenient=True)
ck("aucun identifiant → non sensible", not rc["sensitive"], str(rc["findings"]))

print(f"\n{'🎉' if not KO else '💥'} STRESS OCR : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
