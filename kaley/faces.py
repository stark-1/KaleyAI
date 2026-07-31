# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Visages connus de Kaley — associe un NOM a une photo de reference, pour
reconnaitre les gens sur les images qu'on lui envoie.

Stocke dans workspace/faces/<slug>.jpg + index.json. Kaley peut en ajouter
ELLE-MEME (outil memoriser_visage) quand Tille lui dit qui est sur une photo.
"""
from __future__ import annotations

import json
import re

from kaley.config import config

_DIR = config.workspace / "faces"
_INDEX = _DIR / "index.json"


def _slug(name: str) -> str:
    return re.sub(r"[^\w-]", "_", str(name).strip().lower())[:40] or "x"


def _load() -> dict:
    try:
        return json.loads(_INDEX.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(idx: dict) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    _INDEX.write_text(json.dumps(idx, ensure_ascii=False), encoding="utf-8")


def add(name: str, jpg: bytes) -> str:
    name = " ".join(str(name).split())
    if not name or not jpg:
        return ""
    _DIR.mkdir(parents=True, exist_ok=True)
    slug = _slug(name)
    (_DIR / f"{slug}.jpg").write_bytes(jpg)
    idx = _load()
    idx[slug] = name
    _save(idx)
    return name


def remove(name: str) -> bool:
    slug = _slug(name)
    idx = _load()
    if slug in idx:
        del idx[slug]
        _save(idx)
        (_DIR / f"{slug}.jpg").unlink(missing_ok=True)
        return True
    return False


def names() -> list[str]:
    return sorted(_load().values())


def references(limit: int = 6) -> list[tuple[str, bytes]]:
    """(nom, octets jpg) des visages connus, jusqu'a `limit`."""
    out = []
    for slug, name in list(_load().items())[:limit]:
        p = _DIR / f"{slug}.jpg"
        if p.exists():
            try:
                out.append((name, p.read_bytes()))
            except Exception:  # noqa: BLE001
                pass
    return out
