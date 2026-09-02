# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Suivi des relances.

Kaley repère les mails qu'ELLE a envoyés et restés SANS réponse depuis quelques
jours, et propose à Tille de relancer. Heuristique : dans un fil récent côté
« envoyés », si le DERNIER message est de Kaley (label SENT) et date de plus de
N jours, c'est qu'on attend une réponse.

KALEY_FOLLOWUP=0 pour couper ; KALEY_FOLLOWUP_DAYS (def. 3) = délai avant relance.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone

log = logging.getLogger("kaley.followup")

_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def enabled() -> bool:
    return os.environ.get("KALEY_FOLLOWUP", "1").strip().lower() not in ("0", "false", "no", "off")


async def pending() -> list[dict]:
    """Fils en attente de réponse (dernier message de Kaley, > N jours). Pur :
    ne notifie pas, ne marque rien — réutilisable (brief, etc.)."""
    if not enabled():
        return []
    from kaley import google_auth, modes
    from kaley.config import config
    if not google_auth.is_configured() or modes.dnd_on():
        return []
    days = int(os.environ.get("KALEY_FOLLOWUP_DAYS", "3") or 3)
    now_ms = datetime.now(timezone.utc).timestamp() * 1000

    def _scan():
        s = google_auth.service("gmail", "v1")
        msgs = s.users().messages().list(userId="me", q="in:sent newer_than:21d",
                                         maxResults=15).execute().get("messages", [])
        seen, waiting = set(), []
        for m in msgs:
            tid = m.get("threadId")
            if not tid or tid in seen:
                continue
            seen.add(tid)
            th = s.users().threads().get(userId="me", id=tid, format="metadata",
                                         metadataHeaders=["To", "Subject"]).execute()
            tmsgs = th.get("messages", [])
            if not tmsgs:
                continue
            last = max(tmsgs, key=lambda x: int(x.get("internalDate", "0")))
            if "SENT" not in (last.get("labelIds") or []):
                continue   # le dernier message n'est pas de nous -> on a déjà une réponse
            age = (now_ms - int(last.get("internalDate", "0"))) / 86400000
            if age < days:
                continue
            h = {x["name"]: x["value"] for x in last.get("payload", {}).get("headers", [])}
            to = (h.get("To") or "").strip()
            # (optim relances) On ne signale PAS : un fil sans destinataire (note à
            # soi, brouillon envoyé) ou un mail que Tille s'est adressé à lui-même —
            # ça n'attend aucune réponse d'un tiers, donc rien à « relancer ».
            if not to:
                continue
            owner = (config.owner_email or "").strip().lower()
            if owner and owner in to.lower():
                continue
            waiting.append({"tid": tid, "to": to,
                            "subject": h.get("Subject", "(sans objet)"), "days": int(age),
                            # 1re ligne du mail : rend identifiable un mail sans objet
                            # dans la liste (« annule tout » avait supprimé à l'aveugle)
                            "snippet": " ".join((last.get("snippet") or "").split())[:80]})
        return waiting

    try:
        return await asyncio.to_thread(_scan)
    except Exception as exc:  # noqa: BLE001
        log.warning("Followup scan KO : %s", exc)
        return []


async def summary_line() -> str:
    """Résumé court des relances en attente (pour le brief), ou '' si rien."""
    w = await pending()
    if not w:
        return ""
    return " ; ".join(f"{(x['to'].split('<')[0] or x['to']).strip()[:20]} ({x['days']}j)" for x in w[:5])


async def run_once() -> dict:
    from kaley.db import get_db
    db = get_db()
    waiting = await pending()
    fresh = [w for w in waiting if not db.already_alerted(f"followup:{w['tid']}", within_hours=24 * 7)]
    if fresh:
        lines = ["📮 En attente de réponse (je peux relancer) :"]
        for w in fresh[:6]:
            to = (w["to"].split("<")[0] or w["to"]).strip()[:24]
            subj = w["subject"][:40]
            if w["subject"] == "(sans objet)" and w.get("snippet"):
                subj = "« " + w["snippet"][:38] + "… »"
            lines.append(f"• {to} — {subj} (depuis {w['days']} j)")
        from kaley import notify
        # On ne marque « alerté » qu'APRÈS un envoi réussi (sinon un échec réseau
        # perd la relance à jamais) — même robustesse que le heartbeat.
        if await notify.push(_bot, _owner_chat_id, "\n".join(lines)):
            for w in fresh:
                db.record_alert(f"followup:{w['tid']}")
            log.info("Relances : %d fil(s) en attente signalé(s).", len(fresh))
    return {"relances": len(fresh)}


async def run_and_notify() -> None:
    from kaley import activity as _a; _a.set_source("relance")
    try:
        await run_once()
    except Exception as exc:  # noqa: BLE001
        log.warning("Followup job KO : %s", exc)
