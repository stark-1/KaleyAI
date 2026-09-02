# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Routines déléguées — « fais-le sans moi » (mail, autonomie BORNÉE).

Tille définit des règles DÉTERMINISTES : « les mails qui matchent <motif Gmail>
→ <action> ». Kaley les applique toute seule, en continu, et n'en parle que
dans le rapport hebdo. Complète le triage LLM (jugement) par du sur-mesure
exact (règles de Tille, zéro coût, zéro surprise).

Actions autorisées (rien d'autre, jamais) :
  • archiver               — sort de la boîte (réversible)
  • label:<Nom>            — étiquette (créée au besoin, imbriquée OK)
  • brouillon:<consigne>   — prépare un BROUILLON de réponse (n'envoie JAMAIS)

Garde-fous : jamais d'envoi, jamais de suppression ; chaque mail traité UNE
fois par routine (table alerts, marqué APRÈS succès → une panne réessaie) ;
volume borné (KALEY_ROUTINES_MAX, def 15/routine/passage) ; KALEY_ROUTINES=0
coupe le job (les outils de gestion restent).
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone

from kaley.tools import tool

log = logging.getLogger("kaley.routines")

_ACTIONS_HELP = "'archiver', 'label:<Nom>' ou 'brouillon:<consigne>'"


def enabled() -> bool:
    return os.environ.get("KALEY_ROUTINES", "1").strip().lower() not in ("0", "false", "no", "off")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _valid_action(action: str) -> str | None:
    """Normalise l'action ou None si refusée (liste blanche stricte)."""
    a = (action or "").strip()
    if a.lower() == "archiver":
        return "archiver"
    if a.lower().startswith("label:") and a[6:].strip():
        return "label:" + a[6:].strip()[:60]
    if a.lower().startswith("brouillon:") and a[10:].strip():
        return "brouillon:" + a[10:].strip()[:300]
    return None


# ------------------------------------------------------------------ outils

@tool(name="routine_ajouter",
      description="Créer une ROUTINE mail déléguée : « les mails qui matchent <motif> → "
                  "<action> ». Motif = requête Gmail (from:newsletter@x.com, "
                  "subject:facture, list:…). Action = " + _ACTIONS_HELP + ". Kaley "
                  "l'applique ensuite toute seule (jamais d'envoi ni de suppression).",
      parameters={"type": "object", "properties": {
          "nom": {"type": "string", "description": "Nom court de la routine (ex « newsletters »)."},
          "motif": {"type": "string", "description": "Requête Gmail à matcher (ex from:no-reply@…)."},
          "action": {"type": "string", "description": _ACTIONS_HELP}},
          "required": ["nom", "motif", "action"]})
async def routine_ajouter(nom: str, motif: str, action: str) -> str:
    nom, motif = str(nom).strip()[:60], str(motif).strip()[:200]
    if not nom or not motif:
        return "Il faut un nom ET un motif Gmail."
    act = _valid_action(action)
    if act is None:
        return f"Action refusée. Autorisées : {_ACTIONS_HELP}."
    from kaley.db import get_db
    db = get_db()
    if db.query_one("SELECT id FROM routines WHERE nom=?", (nom,)):
        return f"Une routine « {nom} » existe déjà (routine_supprimer d'abord, ou autre nom)."
    db.execute("INSERT INTO routines(created_at, nom, motif, action) VALUES(?,?,?,?)",
               (_now(), nom, motif, act))
    return f"Routine « {nom} » créée ✔ : {motif} → {act}. Active dès le prochain passage (≤30 min)."


@tool(name="routines_lister",
      description="Lister les routines mail déléguées (règles automatiques de Tille) et "
                  "leur activité (nb de mails traités).",
      parameters={"type": "object", "properties": {}})
async def routines_lister() -> str:
    from kaley.db import get_db
    rows = get_db().query("SELECT * FROM routines ORDER BY id")
    if not rows:
        return "Aucune routine définie. (routine_ajouter pour en créer une.)"
    out = ["Routines déléguées :"]
    for r in rows:
        state = "🟢" if r["enabled"] else "⏸️"
        last = r["last_run"][:16].replace("T", " ") if r["last_run"] else "jamais"
        out.append(f"{state} #{r['id']} {r['nom']} : {r['motif'][:40]} → {r['action'][:40]}"
                   f" · {r['run_count']} traité(s) · dernier passage {last}")
    return "\n".join(out)


@tool(name="routine_supprimer",
      description="Supprimer une routine mail (ou la mettre en pause avec pause=true).",
      parameters={"type": "object", "properties": {
          "id": {"type": "integer", "description": "Numéro de la routine (cf routines_lister)."},
          "pause": {"type": "boolean", "default": False,
                    "description": "true = juste mettre en pause/réactiver, false = supprimer."}},
          "required": ["id"]})
async def routine_supprimer(id: int, pause: bool = False) -> str:
    from kaley.db import get_db
    db = get_db()
    try:
        id = int(id)
    except (TypeError, ValueError):
        return "Identifiant invalide."
    row = db.query_one("SELECT id, nom, enabled FROM routines WHERE id=?", (id,))
    if row is None:
        return f"Routine #{id} introuvable."
    if pause:
        newv = 0 if row["enabled"] else 1
        db.execute("UPDATE routines SET enabled=? WHERE id=?", (newv, id))
        return f"Routine « {row['nom']} » {'réactivée 🟢' if newv else 'en pause ⏸️'}."
    db.execute("DELETE FROM routines WHERE id=?", (id,))
    return f"Routine « {row['nom']} » supprimée."


# --------------------------------------------------------------------- job

async def run_once() -> dict:
    """Applique chaque routine active sur les mails récents non encore traités."""
    if not enabled():
        return {"skipped": "désactivé"}
    from kaley import google_auth
    if not google_auth.is_configured():
        return {"skipped": "google non connecté"}
    from kaley.db import get_db
    db = get_db()
    routines = db.query("SELECT * FROM routines WHERE enabled=1 ORDER BY id")
    if not routines:
        return {"routines": 0, "traités": 0}
    cap = int(os.environ.get("KALEY_ROUTINES_MAX", "15") or 15)
    total, drafts = 0, []

    def _apply_routine(r) -> list[str]:
        """Cherche + applique (archiver/label) ; renvoie les ids traités.
        Les brouillons sont juste collectés (LLM = hors thread)."""
        from kaley.tools_google import _label_id
        s = google_auth.service("gmail", "v1")
        q = f"in:inbox ({r['motif']}) newer_than:3d"
        ids = s.users().messages().list(userId="me", q=q, maxResults=cap
                                        ).execute().get("messages", [])[:cap]  # borne aussi côté Kaley
        done_ids = []
        for m in ids:
            key = f"routine:{r['id']}:{m['id']}"
            if db.already_alerted(key, within_hours=24 * 30):
                continue
            act = r["action"]
            try:
                if act == "archiver":
                    s.users().messages().modify(userId="me", id=m["id"],
                                                body={"removeLabelIds": ["INBOX"]}).execute()
                elif act.startswith("label:"):
                    s.users().messages().modify(userId="me", id=m["id"],
                                                body={"addLabelIds": [_label_id(s, act[6:])]}).execute()
                elif act.startswith("brouillon:"):
                    drafts.append((m["id"], act[10:], key))
                    continue                       # marqué traité après le brouillon réussi
                db.record_alert(key)               # APRÈS succès : une panne réessaie
                done_ids.append(m["id"])
            except Exception as exc:  # noqa: BLE001
                log.warning("Routine %s mail %s KO : %s", r["nom"], m["id"], exc)
        return done_ids

    for r in routines:
        try:
            done = await asyncio.to_thread(_apply_routine, r)
        except Exception as exc:  # noqa: BLE001
            log.warning("Routine %s KO : %s", r["nom"], exc)
            continue
        if done:
            db.execute("UPDATE routines SET run_count=run_count+?, last_run=? WHERE id=?",
                       (len(done), _now(), r["id"]))
            total += len(done)

    # Brouillons (LLM) : bornés à 3 par passage pour maîtriser le coût.
    made = 0
    if drafts:
        from kaley.tools_google import draft_reply
        for mid, consigne, key in drafts[:3]:
            try:
                if (await draft_reply(mid, consigne)).startswith("✍️"):
                    db.record_alert(key)
                    made += 1
            except Exception as exc:  # noqa: BLE001
                log.warning("Routine brouillon %s KO : %s", mid, exc)
        if made:
            total += made
    if total:
        log.info("Routines : %d mail(s) traité(s) (%d brouillon(s)).", total, made)
    return {"routines": len(routines), "traités": total, "brouillons": made}


async def run_and_notify() -> None:
    from kaley import activity as _a
    _a.set_source("routine")
    try:
        await run_once()
    except Exception as exc:  # noqa: BLE001
        log.warning("Routines job KO : %s", exc)
