# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Journal d'audit RGPD — la conformité PROUVABLE, sans jamais logger les valeurs.

Chaque requête qui traverse le proxy peut laisser une trace : QUAND, vers QUEL
fournisseur, COMBIEN de données ont été masquées et de quelles FAMILLES
(``{"TEL": 2, "IBAN": 1}``), quels sujets sensibles signalés. **Jamais** les
valeurs, **jamais** les pseudonymes, **jamais** le texte : le journal est
lui-même sans donnée personnelle — il prouve la protection sans en créer une.

Format : JSON Lines, une ligne par événement, fichier en 0600.
Env : ``KG_AUDIT`` — vide/0 = coupé (défaut) ; ``1``/``on`` = chemin par défaut
(``<workspace>/guard_audit.jsonl``) ; sinon = chemin du fichier.

Fail-safe : une erreur d'écriture du journal ne bloque JAMAIS une requête
(l'audit est un témoin, pas un juge).
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("kaley_guard.audit")

_PH = re.compile(r"\[\[([A-Za-z0-9]+)_\d+\]\]")


def path_for(cfg) -> Path | None:
    """Chemin du journal, ou None si l'audit est coupé."""
    raw = os.environ.get("KG_AUDIT", "").strip()
    if raw.lower() in ("", "0", "off", "false", "no"):
        return None
    if raw.lower() in ("1", "on", "true", "yes"):
        return Path(cfg.workspace) / "guard_audit.jsonl"
    return Path(raw)


def families_of(used: dict[str, str]) -> dict[str, int]:
    """{pseudonyme: valeur} → compteurs par famille : {"TEL": 2, "IBAN": 1}.
    Dérivé du NOM du pseudonyme ([[KIND_n]]) — les valeurs ne sont pas lues."""
    c: Counter = Counter()
    for ph in used:
        m = _PH.match(ph)
        c[m.group(1) if m else "AUTRE"] += 1
    return dict(c)


def record(cfg, event: str, *, provider: str = "", masked: dict[str, int] | None = None,
           topics: list[str] | None = None, images: int = 0, detail: str = "") -> None:
    """Ajoute une ligne d'audit. Silencieux si coupé ; n'échoue jamais."""
    p = path_for(cfg)
    if p is None:
        return
    try:
        line = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
        }
        if provider:
            line["provider"] = provider
        if masked:
            line["masked"] = masked
        if topics:
            line["topics"] = topics
        if images:
            line["images"] = images
        if detail:
            line["detail"] = detail[:120]
        p.parent.mkdir(parents=True, exist_ok=True)
        existed = p.exists()
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
        if not existed:
            os.chmod(p, 0o600)
    except Exception as exc:  # noqa: BLE001 — témoin, pas juge
        log.warning("audit inécrivable (%s)", type(exc).__name__)
