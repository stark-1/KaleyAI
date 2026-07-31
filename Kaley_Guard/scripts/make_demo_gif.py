# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Génère docs/demo.gif — la démo « 10 secondes » de Kaley_Guard.

Gauche : ce que TU tapes (avec le vrai IBAN). Droite : ce que le FOURNISSEUR
reçoit (les pseudonymes). Bas : la réponse, restituée en local. Pur Pillow,
zéro dépendance externe, reproductible : python scripts/make_demo_gif.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "docs" / "demo.gif"
W, H = 880, 460
BG = (13, 17, 23)          # fond « GitHub dark »
PANEL = (22, 27, 34)
BORDER = (48, 54, 61)
TXT = (230, 237, 243)
DIM = (139, 148, 158)
RED = (248, 81, 73)        # donnée sensible
GREEN = (63, 185, 80)      # pseudonyme / protégé
BLUE = (88, 166, 255)

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
F = ImageFont.truetype(MONO, 15)
FS = ImageFont.truetype(MONO, 12)
FB = ImageFont.truetype(MONO_B, 16)

USER_LINES = [  # (texte, sensible?)
    [("Vire 850 € sur", False)],
    [("FR14 2004 1010 0505", True), (" 0001 3M02 606,", True)],
    [("appelle le ", False), ("06 12 34 56 78", True)],
    [("et préviens ", False), ("jean@exemple.fr", True)],
]
CLOUD_LINES = [
    [("Vire 850 € sur", False)],
    [("[[IBAN_1]]", True), (",", False)],
    [("appelle le ", False), ("[[TEL_1]]", True)],
    [("et préviens ", False), ("[[EMAIL_1]]", True)],
]
REPLY = "✓ Virement de 850 € vers FR14 2004…1 préparé — restitué EN LOCAL."


def panel(d, x, y, w, h, title, color):
    d.rounded_rectangle([x, y, x + w, y + h], 10, fill=PANEL, outline=BORDER, width=1)
    d.text((x + 14, y + 10), title, font=FB, fill=color)


def draw(step_user: int, show_cloud: int, show_reply: bool, t: int) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((W // 2 - 150, 16), "Kaley Guard — pare-feu vie privée", font=FB, fill=TXT)
    d.text((W // 2 - 168, 40), "Structured identifiers are masked before the cloud.", font=FS, fill=DIM)

    px, py, pw, ph = 24, 70, 400, 220
    qx = W - 24 - pw
    panel(d, px, py, pw, ph, "TU TAPES", BLUE)
    panel(d, qx, py, pw, ph, "LE FOURNISSEUR REÇOIT", GREEN)

    # gauche : machine à écrire
    chars = 0
    for li, line in enumerate(USER_LINES):
        x = px + 16
        for seg, sens in line:
            for ch in seg:
                if chars >= step_user:
                    break
                d.text((x, py + 44 + li * 26), ch, font=F, fill=RED if sens else TXT)
                x += d.textlength(ch, font=F)
                chars += 1
    if step_user < 999:  # curseur
        d.rectangle([x + 1, py + 44 + min(len(USER_LINES) - 1, 3) * 26,
                     x + 9, py + 60 + min(len(USER_LINES) - 1, 3) * 26], fill=TXT)

    # flèche centrale
    if show_cloud:
        cy = py + ph // 2
        d.line([px + pw + 8, cy, qx - 14, cy], fill=DIM, width=2)
        d.polygon([(qx - 14, cy - 6), (qx - 14, cy + 6), (qx - 4, cy)], fill=DIM)
        d.text((px + pw + 12, cy + 10), "masqué", font=FS, fill=GREEN)

    # droite : version masquée
    for li in range(min(show_cloud, len(CLOUD_LINES))):
        x = qx + 16
        for seg, ph_ in CLOUD_LINES[li]:
            d.text((x, py + 44 + li * 26), seg, font=F, fill=GREEN if ph_ else TXT)
            x += d.textlength(seg, font=F)

    # bas : réponse restituée
    by = py + ph + 26
    d.rounded_rectangle([24, by, W - 24, by + 72], 10, fill=PANEL, outline=BORDER, width=1)
    d.text((38, by + 8), "LA RÉPONSE TE REVIENT", font=FB, fill=BLUE)
    if show_reply:
        d.text((38, by + 38), REPLY[:max(0, t)], font=F, fill=TXT)

    d.text((24, H - 26), "local proxy  ·  OpenAI-compatible  ·  AES-256-GCM  ·  fail-closed  ·  PoC",
           font=FS, fill=DIM)
    return img


def main() -> None:
    total_chars = sum(len(s) for line in USER_LINES for s, _ in line)
    frames, durs = [], []
    # 1) frappe (2 chars/frame)
    for c in range(0, total_chars + 1, 2):
        frames.append(draw(c, 0, False, 0)); durs.append(55)
    # 2) masquage : les lignes du fournisseur apparaissent
    for k in range(1, len(CLOUD_LINES) + 1):
        frames.append(draw(999, k, False, 0)); durs.append(330)
    # 3) pause
    frames.append(draw(999, 9, False, 0)); durs.append(600)
    # 4) réponse restituée (machine à écrire rapide)
    for t in range(0, len(REPLY) + 1, 3):
        frames.append(draw(999, 9, True, t)); durs.append(45)
    # 5) tableau final
    frames.append(draw(999, 9, True, 999)); durs.append(3200)

    OUT.parent.mkdir(exist_ok=True)
    frames[0].save(OUT, save_all=True, append_images=frames[1:],
                   duration=durs, loop=0, optimize=True)
    print(f"OK : {OUT} ({OUT.stat().st_size // 1024} Ko, {len(frames)} images)")


if __name__ == "__main__":
    main()
