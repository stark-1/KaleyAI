# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outil « photo de Kaley » — son visage/avatar.

Kaley a une apparence : un jeu de photos dans Kaley_photos/. Si Tille demande
une photo d'elle (selfie, « à quoi tu ressembles »), elle en envoie une via
l'outbox média (Telegram). Les HEIC (Apple) sont convertis en JPG à la volée,
donc on peut déposer n'importe quel format dans le dossier.
"""
from __future__ import annotations

import io
import os
import random
from pathlib import Path

from kaley import media
from kaley.tools import tool

_RASTER = (".jpg", ".jpeg", ".png", ".webp")
_last = {"name": None}  # évite de renvoyer deux fois de suite la même


def _dir() -> Path:
    from kaley.config import PROJECT_ROOT
    default = str(PROJECT_ROOT / "Kaley_photos")     # relatif au projet (portable)
    return Path(os.environ.get("KALEY_PHOTOS_DIR", default)).expanduser()


def _photos() -> list[Path]:
    d = _dir()
    if not d.is_dir():
        return []
    cands = [p for p in d.iterdir()
             if p.suffix.lower() in _RASTER or p.suffix.lower() == ".heic"]
    # Dédoublonnage : si un raster et un HEIC partagent le même nom de base,
    # on garde le raster (déjà prêt) et on ignore le HEIC jumeau.
    rasters = {p.stem for p in cands if p.suffix.lower() in _RASTER}
    keep = [p for p in cands
            if p.suffix.lower() in _RASTER or p.stem not in rasters]
    return sorted(keep)


def pick_jpeg_bytes() -> bytes | None:
    """Octets JPEG d'une de ses vraies photos (au hasard) — sert de référence
    pour créer une variation d'elle (même visage) via le modèle image."""
    photos = _photos()
    if not photos:
        return None
    return _as_jpeg(random.choice(photos))


def pick_several_jpegs(n: int = 3) -> list[bytes]:
    """Jusqu'à n de ses vraies photos (octets JPEG), variées — pour VERROUILLER
    son identité en multi-référence (le modèle voit plusieurs angles d'elle)."""
    photos = _photos()
    if not photos:
        return []
    out = []
    for p in random.sample(photos, min(n, len(photos))):
        b = _as_jpeg(p)
        if b:
            out.append(b)
    return out


def _as_jpeg(p: Path) -> bytes | None:
    try:
        if p.suffix.lower() == ".heic":
            # pi-heif d'abord : même API que pillow-heif MAIS sans l'encodeur
            # x265 (GPLv2), incompatible AGPLv3 dans un bundle (audit 26/07).
            try:
                import pi_heif as pillow_heif
            except ImportError:
                import pillow_heif
            from PIL import Image
            pillow_heif.register_heif_opener()
            im = Image.open(p).convert("RGB")
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=90)
            return buf.getvalue()
        return p.read_bytes()
    except Exception:  # noqa: BLE001
        return None


@tool(
    name="envoyer_ma_photo",
    description="Envoie une photo de TOI (Kaley) à Tille. À utiliser uniquement "
                "quand Tille demande une photo de toi, un selfie, ou à quoi tu "
                "ressembles. Tu as bien un visage : ne réponds pas que tu es une IA "
                "sans apparence.",
    parameters={
        "type": "object",
        "properties": {
            "autre": {
                "type": "boolean",
                "description": "true pour en envoyer une différente de la dernière.",
            },
        },
    },
)
async def envoyer_ma_photo(autre: bool = False) -> str:
    photos = _photos()
    if not photos:
        return "Je n'ai pas de photo disponible pour le moment."
    pool = [p for p in photos if p.name != _last["name"]] or photos
    pick = random.choice(pool)
    data = _as_jpeg(pick)
    if not data:
        return "Cette photo est illisible, j'en mets une autre la prochaine fois."
    media.add_image(data)
    _last["name"] = pick.name
    return "Photo de moi envoyée à Tille."
