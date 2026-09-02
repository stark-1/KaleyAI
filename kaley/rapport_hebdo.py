# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Rapport hebdomadaire — Kaley rend compte de SA semaine.

Chaque dimanche 18 h, Kaley envoie le bilan de ce qu'elle a fait en autonomie :
échanges, coûts, mails triés/routines, prépa de réunions, relances, engagements
suivis/réglés, incidents de santé, propositions d'évolution. La transparence qui
nourrit la confiance — et le point d'entrée de son amélioration continue.

100 % DÉTERMINISTE (lecture des tables, zéro appel LLM) : coût nul, robuste,
stress-testable. Un seul envoi par semaine (table alerts, clé ISO-semaine).

Réglages : KALEY_RAPPORT_HEBDO=0 coupe l'envoi auto (l'outil reste) ;
KALEY_RAPPORT_HEBDO_HOUR (def 18) = heure locale du dimanche.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from kaley.tools import tool

log = logging.getLogger("kaley.rapport")

_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def enabled() -> bool:
    return os.environ.get("KALEY_RAPPORT_HEBDO", "1").strip().lower() not in ("0", "false", "no", "off")


def hour() -> int:
    try:
        return max(0, min(23, int(os.environ.get("KALEY_RAPPORT_HEBDO_HOUR", "18") or 18)))
    except ValueError:
        return 18


def _count_alerts(db, prefix: str, since: str) -> int:
    r = db.query_one("SELECT COUNT(*) AS n FROM alerts WHERE key LIKE ? AND ts>=?",
                     (prefix + ":%", since))
    return int(r["n"]) if r else 0


def build_report() -> str:
    """Le bilan de la semaine, depuis les tables. Chaque section dégrade seule."""
    from kaley.db import get_db
    db = get_db()
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    lines = ["📊 Ma semaine — rapport de Kaley"]

    # Échanges
    try:
        r = db.query_one("SELECT SUM(role='user') AS u, SUM(role='assistant') AS a "
                         "FROM messages WHERE ts>=?", (since,))
        lines.append(f"💬 Échanges : {int(r['u'] or 0)} messages de toi, {int(r['a'] or 0)} réponses.")
    except Exception:  # noqa: BLE001
        pass

    # Autonomie (dédup alerts = actions réellement faites)
    try:
        tri = _count_alerts(db, "triage", since)
        rout = _count_alerts(db, "routine", since)
        prep = _count_alerts(db, "prep", since)
        fup = _count_alerts(db, "followup", since)
        eng_n = _count_alerts(db, "engagement", since)
        auto = []
        if tri:
            auto.append(f"{tri} mails triés")
        if rout:
            auto.append(f"{rout} traités par tes routines")
        if prep:
            auto.append(f"{prep} réunions préparées")
        if fup:
            auto.append(f"{fup} relances mail signalées")
        if eng_n:
            auto.append(f"{eng_n} rappels d'engagements")
        lines.append("🤖 En autonomie : " + (", ".join(auto) + "." if auto else "semaine calme."))
    except Exception:  # noqa: BLE001
        pass

    # Engagements
    try:
        opened = db.query_one("SELECT COUNT(*) AS n FROM commitments WHERE created_at>=?", (since,))["n"]
        settled = db.query_one("SELECT COUNT(*) AS n FROM commitments WHERE settled_at>=?", (since,))["n"]
        still = db.query_one("SELECT COUNT(*) AS n FROM commitments WHERE status='open'")["n"]
        if opened or settled or still:
            lines.append(f"🤝 Engagements : {opened} noté(s), {settled} réglé(s), {still} encore ouvert(s).")
    except Exception:  # noqa: BLE001
        pass

    # Rappels
    try:
        r = db.query_one("SELECT SUM(status='done') AS d, SUM(status='active') AS a "
                         "FROM reminders WHERE created_at>=?", (since,))
        if r and (r["d"] or r["a"]):
            lines.append(f"⏰ Rappels : {int(r['d'] or 0)} déclenché(s) cette semaine, {int(r['a'] or 0)} à venir.")
    except Exception:  # noqa: BLE001
        pass

    # Coûts
    try:
        r = db.query_one("SELECT SUM(cost_usd) AS c, COUNT(*) AS n FROM costs WHERE ts>=?", (since,))
        top = db.query("SELECT model, SUM(cost_usd) AS c FROM costs WHERE ts>=? "
                       "GROUP BY model ORDER BY c DESC LIMIT 2", (since,))
        det = " (" + ", ".join(f"{t['model'].split('/')[-1]} {t['c']:.2f}$" for t in top) + ")" if top else ""
        lines.append(f"💰 Coût : {float(r['c'] or 0):.2f} $ sur {int(r['n'] or 0)} appels{det}.")
    except Exception:  # noqa: BLE001
        pass

    # Incidents (santé)
    try:
        bad = db.query("SELECT connector, COUNT(*) AS n FROM health_checks WHERE ts>=? AND ok=0 "
                       "GROUP BY connector ORDER BY n DESC LIMIT 3", (since,))
        if bad:
            lines.append("⚠️ Incidents : " + ", ".join(f"{b['connector']} ×{b['n']}" for b in bad) + ".")
        else:
            lines.append("✅ Zéro incident de santé cette semaine.")
    except Exception:  # noqa: BLE001
        pass

    # Auto-évolution
    try:
        r = db.query_one("SELECT COUNT(*) AS n FROM evolution_log WHERE ts>=?", (since,))
        if r and r["n"]:
            lines.append(f"🌱 Auto-évolution : {r['n']} proposition(s) cette semaine (registre).")
    except Exception:  # noqa: BLE001
        pass

    lines.append("\nUn réglage à changer, une routine à ajouter ? Dis-le-moi.")
    return "\n".join(lines)


async def run_once(force: bool = False) -> dict:
    if not enabled() and not force:
        return {"skipped": "désactivé"}
    from kaley import modes
    if modes.dnd_on() and not force:
        return {"skipped": "dnd"}
    from kaley.db import get_db
    db = get_db()
    y, w, _ = datetime.now(timezone.utc).isocalendar()
    key = f"rapport:{y}-W{w:02d}"
    if not force and db.already_alerted(key, within_hours=24 * 6):
        return {"skipped": "déjà envoyé"}
    text = build_report()
    from kaley import notify
    sent = await notify.push(_bot, _owner_chat_id, text)
    if sent:
        db.record_alert(key)
    return {"envoyé": bool(sent)}


async def run_and_notify() -> None:
    from kaley import activity as _a
    _a.set_source("rapport")
    try:
        await run_once()
    except Exception as exc:  # noqa: BLE001
        log.warning("Rapport hebdo KO : %s", exc)


@tool(name="rapport_hebdo",
      description="Le bilan de la semaine de Kaley À LA DEMANDE : ce qu'elle a fait en "
                  "autonomie (tri, routines, prépas, relances), engagements, rappels, "
                  "coûts, incidents. (Envoyé automatiquement le dimanche soir aussi.)",
      parameters={"type": "object", "properties": {}})
async def rapport_hebdo() -> str:
    return build_report()
