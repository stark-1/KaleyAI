# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Heartbeat de Kaley — surveillance proactive des mails.

Vérifie périodiquement les mails non lus et alerte Tille sur Telegram.
Anti-doublon : chaque mail n'est signalé qu'une fois (table ``alerts``).
Au tout premier passage, on établit une baseline (on marque les non-lus
existants sans alerter) pour ne pas déverser tout l'historique.

C'est un compromis pragmatique au « heartbeat événementiel » du doc : sans
push IMAP, on sonde à intervalle (configurable), mais on reste silencieux
quand il n'y a rien de neuf.
"""
from __future__ import annotations

import asyncio
import logging

from kaley.config import config

log = logging.getLogger("kaley.heartbeat")

_bot = None
_owner_chat_id = None
MAX_ALERTS_PER_CYCLE = 5

# Mots-clés SERRÉS : un mail dont l'objet en contient un est jugé urgent -> SMS.
# Volontairement plus restrictif que la liste large de initiative.py.
_SMS_KW = ("urgent", "action requise", "échéance", "echeance", "expire",
           "impayé", "impaye", "sécurité", "securite", "alerte", "immédiat", "immediat")


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot = bot
    _owner_chat_id = owner_chat_id


async def check_calendar() -> None:
    """Surveille l'agenda : mémorise chaque nouvel événement et rappelle ceux
    qui approchent (dans la fenêtre KALEY_EVENT_LOOKAHEAD_MIN, def. 45 min)."""
    from kaley import activity as _a; _a.set_source("heartbeat"); _a.record("google", "surveillance agenda")
    import os
    from datetime import datetime, timezone, timedelta
    from kaley import google_auth, modes
    from kaley.db import get_db
    if modes.dnd_on() or not google_auth.is_configured() or _bot is None or _owner_chat_id is None:
        return
    db = get_db()
    now = datetime.now(timezone.utc)
    try:
        svc = await asyncio.to_thread(google_auth.service, "calendar", "v3")
        items = await asyncio.to_thread(lambda: svc.events().list(
            calendarId="primary", timeMin=now.isoformat(),
            timeMax=(now + timedelta(hours=36)).isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=25).execute().get("items", []))
    except Exception as exc:  # noqa: BLE001
        log.warning("Heartbeat agenda (Google) : %s", exc)
        return
    lookahead = int(os.environ.get("KALEY_EVENT_LOOKAHEAD_MIN", "45"))
    for ev in items:
        uid = ev.get("id") or ev.get("summary", "")
        summary = ev.get("summary", "(sans titre)")
        raw = ev.get("start", {}).get("dateTime")
        if not raw:        # événement « journée entière » : pas de rappel à la minute
            continue
        try:
            start = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except Exception:  # noqa: BLE001
            continue
        from kaley import clock
        when = clock.to_local(start)   # fuseau de Tille
        # 1) mémorisation (une seule fois)
        if not db.already_alerted(f"gcalmem:{uid}", within_hours=24 * 60):
            db.record_alert(f"gcalmem:{uid}")
            from kaley.memory import get_memory
            get_memory().remember(
                f"Événement agenda : {summary} le {when.strftime('%d/%m à %H:%M')}", kind="fact")
        # 2) rappel quand il approche (une seule fois)
        mins = (start - now).total_seconds() / 60
        if 0 <= mins <= lookahead and not db.already_alerted(f"gcalrem:{uid}", within_hours=24):
            db.record_alert(f"gcalrem:{uid}")
            from kaley import notify
            lvl = "critical" if mins <= 30 else "important"   # <30 min = minuté -> appel
            await notify.escalate(
                _bot, _owner_chat_id,
                f"⏰ Dans {int(mins)} min : {summary} (à {when.strftime('%H:%M')})", level=lvl,
                spoken=f"Rappel : {summary}, dans {int(mins)} minutes.")


async def check_mail() -> None:
    from kaley import activity as _a; _a.set_source("heartbeat"); _a.record("google", "surveillance mails")
    # Surveillance de la boîte GOOGLE de Kaley — Zoho désactivé.
    from kaley import google_auth, modes
    from kaley.db import get_db
    if modes.dnd_on() or not google_auth.is_configured() or _bot is None or _owner_chat_id is None:
        return

    db = get_db()
    try:
        svc = await asyncio.to_thread(google_auth.service, "gmail", "v1")
        ids = await asyncio.to_thread(
            lambda: svc.users().messages().list(
                userId="me", q="is:unread in:inbox", maxResults=15).execute().get("messages", []))
    except Exception as exc:  # noqa: BLE001
        log.warning("Heartbeat mail (Gmail) : %s", exc)
        return

    # Premier passage (clé 'gmail:' inédite) = baseline, on ne déverse pas tout.
    first_run = db.query_one("SELECT 1 FROM alerts WHERE key LIKE 'gmail:%' LIMIT 1") is None
    pending = []  # (key, from, subject) — pas encore marqués alertés
    for m in ids:
        key = f"gmail:{m['id']}"
        if db.already_alerted(key, within_hours=24 * 30):
            continue
        try:
            msg = await asyncio.to_thread(lambda mid=m["id"]: svc.users().messages().get(
                userId="me", id=mid, format="metadata",
                metadataHeaders=["From", "Subject"]).execute())
            h = {x["name"]: x["value"] for x in msg.get("payload", {}).get("headers", [])}
            pending.append((key, h.get("From", "?"), h.get("Subject", "(sans objet)")))
        except Exception:  # noqa: BLE001
            pending.append((key, "?", "(mail)"))

    if first_run:
        # Baseline silencieuse : on marque les non-lus actuels comme vus, PLUS un
        # marqueur même si la boîte est vide — sinon le 1er vrai mail serait avalé.
        for key, _, _ in pending:
            db.record_alert(key)
        db.record_alert("gmail:baseline")
        log.info("Heartbeat : baseline Gmail établie (%d non-lus ignorés).", len(pending))
        return
    if not pending:
        return

    shown = pending[:MAX_ALERTS_PER_CYCLE]
    lines = [f"• {frm[:35]} — {subj[:50]}" for _, frm, subj in shown]
    extra = len(pending) - len(shown)
    if extra > 0:
        lines.append(f"… +{extra} autre(s)")
    text = "📬 Nouveau(x) mail(s) Google :\n" + "\n".join(lines)
    # Un mail vraiment urgent (mots-clés serrés) -> escalade SMS.
    urgent = any(any(k in (subj or "").lower() for k in _SMS_KW) for _, _, subj in pending)
    from kaley import notify
    # On ne marque « alerté » qu'APRÈS un envoi réussi : une panne réseau passagère
    # ne fait plus perdre définitivement la notification. (Trace en session : contexte
    # si Tille répond au digest.)
    if await notify.escalate(_bot, _owner_chat_id, text,
                             level="important" if urgent else "normal"):
        for key, _, _ in pending:
            db.record_alert(key)
