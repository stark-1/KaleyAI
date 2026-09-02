# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Registre d'AUTO-ÉVOLUTION de Kaley.

Kaley y CONSIGNE des propositions de changement de son propre code — elle N'APPLIQUE
RIEN. Le cycle « Gardé » :

    Kaley propose  →  evolution_log (statut 'proposed')
                   →  export (outil de maintenance)  →  revue humaine
                   →  changements approuvés CODÉS par un assistant de code  →  validés/mergés par Tille

Garde-fous :
- DENYLIST : une proposition qui touche un fichier sensible (secrets, confirmation,
  budget, sécurité téléphonie, le moteur d'évolution lui-même) est REFUSÉE à la
  consignation — elle ne peut même pas la journaliser.
- KILL SWITCH : `KALEY_EVOLUTION=0` désactive la consignation.
- Le registre est append-only + tracké git (chaque backup le fige) ; il est dans la
  denylist → Kaley ne peut pas se réécrire pour masquer une entrée.
"""
from __future__ import annotations

import json
import logging
import os

from kaley.tools import tool

log = logging.getLogger("kaley.evolution")

# Fichiers/chemins qu'une proposition ne peut JAMAIS toucher (blast radius critique).
DENYLIST = (
    ".env", "workspace/google/", "workspace/mcp.json", "workspace/node.json",
    "kaley/confirm.py", "kaley/budget.py", "kaley/evolution.py",
    "kaley/telephony/security.py", "node/security.py", ".git/",
)

_VALID_STATUS = ("proposed", "approved", "rejected", "applied", "rolled_back")


def enabled() -> bool:
    return os.environ.get("KALEY_EVOLUTION", "1").strip().lower() not in ("0", "false", "no", "off")


def _denylisted(scope) -> list:
    """Renvoie les chemins de `scope` qui tombent dans la denylist (vide = OK)."""
    bad = []
    for p in (scope or []):
        low = str(p).replace("\\", "/").lower()
        if any(d.lower() in low for d in DENYLIST):
            bad.append(p)
    return bad


def propose(title, goal, rationale="", scope=None, diff="", tests="", source="kaley") -> dict:
    """Consigne une proposition d'évolution. Refuse si la denylist est touchée."""
    if not enabled():
        return {"status": "disabled", "detail": "auto-évolution désactivée (KALEY_EVOLUTION=0)"}
    scope = list(scope or [])
    bad = _denylisted(scope)
    if bad:
        return {"status": "refused", "detail": f"fichiers protégés (denylist) : {', '.join(bad)}"}
    from kaley.db import get_db, now_iso
    cur = get_db().execute(
        "INSERT INTO evolution_log(ts, source, title, goal, rationale, scope, diff, tests, status) "
        "VALUES (?,?,?,?,?,?,?,?, 'proposed')",
        (now_iso(), str(source), str(title)[:200], str(goal), str(rationale),
         json.dumps(scope), str(diff), str(tests)))
    return {"status": "ok", "id": cur.lastrowid}


def pending() -> list:
    from kaley.db import get_db
    return get_db().query("SELECT * FROM evolution_log WHERE status='proposed' ORDER BY id")


def entries(limit: int = 30) -> list:
    from kaley.db import get_db
    return get_db().query("SELECT * FROM evolution_log ORDER BY id DESC LIMIT ?", (int(limit),))


def record_review(entry_id: int, status: str, reviewer: str = "claude", notes: str = "") -> bool:
    """Marque une entrée revue (approved/rejected). Utilisé par le réviseur/Tille."""
    if status not in _VALID_STATUS:
        raise ValueError(f"statut invalide '{status}' (attendu : {', '.join(_VALID_STATUS)})")
    from kaley.db import get_db, now_iso
    return get_db().execute(
        "UPDATE evolution_log SET status=?, reviewer=?, review_notes=?, reviewed_at=? WHERE id=?",
        (status, reviewer, notes, now_iso(), int(entry_id))).rowcount > 0


def mark_applied(entry_id: int, commit_sha: str = "") -> bool:
    """Marque une entrée APPLIQUÉE (après codage par le réviseur + commit)."""
    from kaley.db import get_db, now_iso
    return get_db().execute(
        "UPDATE evolution_log SET status='applied', applied_at=?, commit_sha=? WHERE id=?",
        (now_iso(), commit_sha, int(entry_id))).rowcount > 0


# ---------------- Outils exposés à Kaley ----------------
@tool(name="proposer_evolution",
      description="AUTO-ÉVOLUTION (mode gardé) : consigne dans le REGISTRE une proposition "
                  "d'amélioration de TON PROPRE code. Tu ne modifies RIEN — tu proposes. Le "
                  "registre sera relu par un assistant de code puis validé par Tille avant tout changement. "
                  "Décris précisément l'objectif, le pourquoi, et les fichiers concernés. "
                  "Interdit : secrets, confirm.py, budget.py, sécurité (refusé automatiquement).",
      parameters={"type": "object", "properties": {
          "titre": {"type": "string", "description": "Titre court de l'amélioration."},
          "objectif": {"type": "string", "description": "Ce que ça change et le résultat visé."},
          "raison": {"type": "string", "description": "Pourquoi c'est utile (le problème résolu)."},
          "fichiers": {"type": "array", "items": {"type": "string"},
                       "description": "Fichiers/chemins concernés (relatifs au dépôt)."},
          "brouillon_diff": {"type": "string", "description": "(Optionnel) esquisse de patch."}},
          "required": ["titre", "objectif", "raison"]})
async def proposer_evolution(titre: str, objectif: str, raison: str,
                             fichiers=None, brouillon_diff: str = "") -> str:
    res = propose(titre, objectif, raison, fichiers, brouillon_diff, source="kaley")
    st = res.get("status")
    if st == "disabled":
        return "Auto-évolution désactivée pour l'instant (KALEY_EVOLUTION=0)."
    if st == "refused":
        return f"Proposition refusée : {res['detail']}. Ces zones sont protégées, je ne peux pas les toucher."
    return (f"Proposition d'évolution #{res['id']} consignée dans le registre. Elle sera "
            f"relue par Claude puis validée par Tille avant tout changement — rien n'est appliqué seul.")


@tool(name="evolution_journal",
      description="Liste les dernières propositions d'auto-évolution du registre et leur statut "
                  "(proposé / approuvé / rejeté / appliqué).",
      parameters={"type": "object", "properties": {}})
async def evolution_journal() -> str:
    rows = entries(limit=15)
    if not rows:
        return "Registre d'évolution vide."
    return "Registre d'évolution :\n" + "\n".join(
        f"#{r['id']} [{r['status']}] {r['title']}" for r in rows)
