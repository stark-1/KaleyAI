# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""« Le PC de Kaley » — espace de travail unifié et isolé.

Tout ce que Kaley écrit (code/scripts, téléchargements du navigateur, documents
édités, profil du navigateur) vit ICI, et nulle part ailleurs : le sandbox
bwrap monte le reste du disque en lecture seule. C'est sa machine à elle.

  ~/Kaley_PC/
    ├── work/             cwd du shell/code (sandbox bwrap)
    ├── downloads/        téléchargements du navigateur
    ├── docs/             documents qu'elle lit/édite
    └── browser-profile/  session persistante du navigateur (cookies/login à elle)

Emplacement configurable via KALEY_PC_DIR.
"""
from __future__ import annotations

import os
from pathlib import Path

PC_DIR = Path(os.environ.get("KALEY_PC_DIR", str(Path.home() / "Kaley_PC")))
WORK = PC_DIR / "work"
DOWNLOADS = PC_DIR / "downloads"
DOCS = PC_DIR / "docs"
# Le profil du navigateur doit vivre dans une zone accessible au Firefox snap
# (confinement AppArmor) — sinon geckodriver échoue à écrire les préférences.
BROWSER_PROFILE = Path.home() / "snap" / "firefox" / "common" / "kaley-pc-profile"


def ensure() -> Path:
    """Crée l'arborescence si besoin et renvoie la racine (zone inscriptible)."""
    for d in (PC_DIR, WORK, DOWNLOADS, DOCS):
        d.mkdir(parents=True, exist_ok=True)
    return PC_DIR


def resolve(path: str | Path) -> Path:
    """Résout un chemin DANS le PC de Kaley. Un chemin relatif est ancré sur
    docs/ ; un chemin absolu doit rester sous PC_DIR (sinon ValueError)."""
    ensure()
    p = Path(path)
    if not p.is_absolute():
        p = DOCS / p
    p = p.resolve()
    root = PC_DIR.resolve()
    if root not in p.parents and p != root:
        raise ValueError(f"Hors du PC de Kaley : {p} (autorisé : {root})")
    return p
