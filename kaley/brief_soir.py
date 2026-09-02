# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Brief du soir BIDIRECTIONNEL — « voilà demain, je peux m'occuper de 1, 2, 3 ».

Chaque soir, Kaley prépare DEMAIN : agenda, tâches, relances en attente,
engagements en retard — et surtout des PROPOSITIONS NUMÉROTÉES d'actions
qu'elle peut faire elle-même. Tille répond « fais 1 et 3 » : Kaley relit le
lot en base (outil `actions_du_soir`) et exécute chaque instruction avec ses
outils habituels (brouillons, rappels, prépa…).

Un seul brief par soir (table alerts). Les propositions sont DÉTERMINISTES
(construites depuis les données, pas d'appel LLM) : coût zéro, zéro dérive.

Réglages : KALEY_BRIEF_SOIR (def « 19:30 », « 0 » pour couper).
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from kaley.config import config
from kaley.tools import tool

log = logging.getLogger("kaley.brief_soir")

_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def schedule_spec() -> tuple[int, int] | None:
    """(heure, minute) locale du brief du soir, ou None si coupé."""
    raw = os.environ.get("KALEY_BRIEF_SOIR", "19:30").strip().lower()
    if raw in ("0", "false", "no", "off", ""):
        return None
    try:
        h, m = (raw.split(":") + ["0"])[:2]
        return max(0, min(23, int(h))), max(0, min(59, int(m)))
    except ValueError:
        return 19, 30


def _local_now() -> datetime:
    return datetime.now(ZoneInfo(config.timezone))


# --------------------------------------------------------------- collecte

async def _tomorrow_events() -> list[dict]:
    """Événements de DEMAIN (heure locale). Dégrade en [] si Google absent."""
    from kaley import google_auth
    if not google_auth.is_configured():
        return []
    loc = _local_now()
    start = (loc + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)

    def _fetch():
        svc = google_auth.service("calendar", "v3")
        return svc.events().list(calendarId="primary",
                                 timeMin=start.astimezone(timezone.utc).isoformat(),
                                 timeMax=end.astimezone(timezone.utc).isoformat(),
                                 singleEvents=True, orderBy="startTime", maxResults=10
                                 ).execute().get("items", [])
    try:
        return await asyncio.to_thread(_fetch)
    except Exception as exc:  # noqa: BLE001
        log.warning("Brief soir : agenda KO (%s)", exc)
        return []


def _fmt_event(ev: dict) -> str:
    s = ev.get("start", {})
    if s.get("dateTime"):
        try:
            hh = datetime.fromisoformat(s["dateTime"].replace("Z", "+00:00")).astimezone(ZoneInfo(config.timezone)).strftime("%H:%M")
        except ValueError:
            hh = "?"
    else:
        hh = "journée"
    return f"{hh} — {ev.get('summary', '(sans titre)')[:50]}"


# ----------------------------------------------------------- propositions

def _build_proposals(events: list[dict], followups_pending: list[dict],
                     engagements_late: list[dict]) -> list[dict]:
    """Propositions DÉTERMINISTES {label, instruction}, max 6, priorisées :
    relances mail > engagements 'eux' > engagements 'moi' > prépa RDV."""
    props: list[dict] = []
    for w in followups_pending[:3]:
        to = (w["to"].split("<")[0] or w["to"]).strip()[:40]
        # (repasse 31/07) Objet vide → on identifie le mail par son extrait et on
        # demande de PRÉCISER le sujet, au lieu de « Relancer (sans objet) ».
        if w["subject"] == "(sans objet)":
            hint = w.get("snippet") or ""
            props.append({
                "label": f"Préciser le sujet du mail à {to}"
                         + (f" — « {hint[:34]}… »" if hint else "") + f" (depuis {w['days']} j)",
                "instruction": (f"Le mail à {w['to']} (fil Gmail {w['tid']}, sans objet, sans réponse "
                                f"depuis {w['days']} j) commence par « {hint} ». Demande à Tille de "
                                "quoi il s'agit avant de rédiger la moindre relance."),
            })
        else:
            props.append({
                "label": f"Relancer {to} — « {w['subject'][:40]} » (sans réponse depuis {w['days']} j)",
                "instruction": (f"Rédige un BROUILLON de mail de relance courtois à {w['to']} au sujet de "
                                f"« {w['subject']} » (fil Gmail {w['tid']}, sans réponse depuis {w['days']} jours), "
                                "montre-le à Tille pour validation avant tout envoi."),
            })
    for c in engagements_late:
        if len(props) >= 5:
            break
        if c["direction"] == "eux":
            props.append({
                "label": f"Relancer {c['qui']} : {c['quoi'][:45]}",
                "instruction": (f"Prépare une relance (brouillon mail ou message) à {c['qui']} concernant : "
                                f"{c['quoi']} (engagement #{c['id']}). Validation Tille avant envoi."),
            })
        else:
            props.append({
                "label": f"Te rappeler demain matin : {c['quoi'][:45]}",
                "instruction": (f"Crée un rappel demain à 08:30 pour Tille : {c['quoi']} "
                                f"(promesse faite à {c['qui']}, engagement #{c['id']})."),
            })
    for ev in events[:2]:
        if len(props) >= 6:
            break
        if ev.get("attendees"):
            props.append({
                "label": f"Préparer le RDV « {ev.get('summary', '?')[:40]} »",
                "instruction": (f"Prépare le rendez-vous « {ev.get('summary', '')} » de demain : derniers "
                                "échanges avec les participants, documents liés, points à aborder."),
            })
    return props[:6]


# ---------------------------------------------------------------- le brief

async def run_once(force: bool = False) -> dict:
    if schedule_spec() is None and not force:
        return {"skipped": "désactivé"}
    from kaley import modes
    if modes.dnd_on() and not force:
        return {"skipped": "dnd"}
    from kaley.db import get_db
    db = get_db()
    today = _local_now().strftime("%Y-%m-%d")
    if not force and db.already_alerted(f"briefsoir:{today}", within_hours=20):
        return {"skipped": "déjà envoyé"}

    from kaley import engagements, followups
    events, fups, late = await asyncio.gather(_tomorrow_events(), followups.pending(),
                                              engagements.pending_nudges())
    props = _build_proposals(events, fups, late)

    lines = ["🌙 Brief du soir — demain t'attend :"]
    if events:
        lines += [f"  • {_fmt_event(ev)}" for ev in events[:6]]
    else:
        lines.append("  • (rien à l'agenda demain)")
    if props:
        batch = datetime.now(timezone.utc).isoformat()
        lines.append("\nJe peux m'en occuper ce soir ou demain tôt :")
        for i, p in enumerate(props, 1):
            db.execute("INSERT INTO brief_actions(batch_ts, num, label, instruction) VALUES(?,?,?,?)",
                       (batch, i, p["label"], p["instruction"]))
            lines.append(f"  {i}. {p['label']}")
        lines.append("\nRéponds « fais 1 et 3 » (ou « fais tout ») et je m'en occupe.")
    from kaley import notify
    sent = await notify.push(_bot, _owner_chat_id, "\n".join(lines))
    if sent:
        db.record_alert(f"briefsoir:{today}")
    return {"envoyé": bool(sent), "propositions": len(props)}


async def run_and_notify() -> None:
    from kaley import activity as _a
    _a.set_source("brief_soir")
    try:
        await run_once()
    except Exception as exc:  # noqa: BLE001
        log.warning("Brief du soir KO : %s", exc)


# ------------------------------------------------------------------ outils

@tool(name="actions_du_soir",
      description="Relire les propositions NUMÉROTÉES du dernier brief du soir, avec leur "
                  "instruction exacte. À utiliser dès que Tille répond « fais 1 et 3 », "
                  "« fais tout », « ok pour la 2 »… : exécuter chaque instruction demandée "
                  "avec les outils habituels, puis les marquer via action_soir_regler.",
      parameters={"type": "object", "properties": {}})
async def actions_du_soir() -> str:
    from kaley.db import get_db
    db = get_db()
    last = db.query_one("SELECT batch_ts FROM brief_actions ORDER BY id DESC LIMIT 1")
    if last is None:
        return "Aucun brief du soir avec propositions pour l'instant."
    rows = db.query("SELECT num, label, instruction, status FROM brief_actions "
                    "WHERE batch_ts=? ORDER BY num", (last["batch_ts"],))
    age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(last["batch_ts"])).total_seconds() / 3600
    out = [f"Propositions du brief du soir (il y a {age_h:.0f} h) :"]
    for r in rows:
        mark = {"proposed": "⏳", "done": "✅", "skipped": "✖️"}[r["status"]] if r["status"] in (
            "proposed", "done", "skipped") else "•"
        out.append(f"{mark} {r['num']}. {r['label']}\n    → CONSIGNE : {r['instruction']}")
    return "\n".join(out)


@tool(name="action_soir_regler",
      description="Marquer une proposition du brief du soir comme faite ('done') ou écartée "
                  "('skipped'), après l'avoir exécutée (ou si Tille n'en veut pas).",
      parameters={"type": "object", "properties": {
          "num": {"type": "integer", "description": "Numéro de la proposition."},
          "statut": {"type": "string", "enum": ["done", "skipped"], "default": "done"}},
          "required": ["num"]})
async def action_soir_regler(num: int, statut: str = "done") -> str:
    from kaley.db import get_db
    db = get_db()
    statut = "skipped" if str(statut).strip().lower() == "skipped" else "done"
    last = db.query_one("SELECT batch_ts FROM brief_actions ORDER BY id DESC LIMIT 1")
    if last is None:
        return "Aucun lot de propositions."
    try:
        num = int(num)
    except (TypeError, ValueError):
        return "Numéro invalide."
    cur = db.execute("UPDATE brief_actions SET status=? WHERE batch_ts=? AND num=?",
                     (statut, last["batch_ts"], num))
    if cur.rowcount == 0:
        return f"Pas de proposition n° {num} dans le dernier brief."
    return f"Proposition {num} : {'✅ faite' if statut == 'done' else '✖️ écartée'}."
