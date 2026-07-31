# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Préparation de réunion proactive.

Avant un événement de l'agenda, Kaley réunit la MATIÈRE — participants, lieu, et
les derniers échanges mail liés — et envoie un brief à Tille. Complète le rappel
« dans X min » du heartbeat : ici on apporte le contexte pour arriver préparé.

Une seule prépa par événement (table alerts). KALEY_PREP=0 pour couper ;
KALEY_PREP_LOOKAHEAD_MIN (def. 30) = combien de temps avant.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from kaley.config import config

log = logging.getLogger("kaley.prep")

_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def enabled() -> bool:
    return os.environ.get("KALEY_PREP", "1").strip().lower() not in ("0", "false", "no", "off")


async def _brief(ev: dict) -> str:
    from kaley import google_auth
    summary = ev.get("summary", "(sans titre)")
    try:
        when = datetime.fromisoformat(ev["start"]["dateTime"].replace("Z", "+00:00")).astimezone(ZoneInfo(config.timezone)).strftime("%H:%M")
    except Exception:  # noqa: BLE001
        when = "?"
    atts = [a.get("email", "") for a in ev.get("attendees", []) if a.get("email")]
    loc = ev.get("location", "")

    def _search():
        s = google_auth.service("gmail", "v1")
        if atts:
            q = "(" + " OR ".join(f"from:{a} OR to:{a}" for a in atts[:3]) + ") newer_than:60d"
        else:
            q = f'"{summary[:40]}" newer_than:60d'
        ids = s.users().messages().list(userId="me", q=q, maxResults=3).execute().get("messages", [])
        out = []
        for m in ids:
            mm = s.users().messages().get(userId="me", id=m["id"], format="metadata",
                                          metadataHeaders=["From", "Subject"]).execute()
            h = {x["name"]: x["value"] for x in mm.get("payload", {}).get("headers", [])}
            out.append(f"{h.get('From', '?').split('<')[0][:24]} — {h.get('Subject', '')[:42]}")
        return out

    def _drive_docs():
        """Documents Drive liés (par titre de l'événement) — la matière du RDV."""
        s = google_auth.service("drive", "v3")
        needle = summary[:40].replace("'", " ").strip()
        if not needle:
            return []
        res = s.files().list(q=f"fullText contains '{needle}' and trashed=false",
                             pageSize=3, orderBy="modifiedTime desc",
                             fields="files(name,modifiedTime)").execute()
        return [f"{f.get('name', '?')[:44]} (modifié {f.get('modifiedTime', '')[:10]})"
                for f in res.get("files", [])]

    def _commitments():
        """Engagements ouverts impliquant un participant : à aborder pendant le RDV."""
        from kaley.db import get_db
        keys = {a.split("@")[0].lower() for a in atts} | ({summary.lower()[:20]} if summary else set())
        out = []
        for r in get_db().query("SELECT * FROM commitments WHERE status='open' ORDER BY id DESC LIMIT 50"):
            qui = r["qui"].lower()
            if any(k and (k in qui or qui.split("@")[0] in k) for k in keys):
                who = "tu dois" if r["direction"] == "moi" else f"{r['qui']} doit"
                out.append(f"{who} : {r['quoi'][:60]}")
        return out[:4]

    related, docs, engs = await asyncio.gather(
        asyncio.to_thread(_search), asyncio.to_thread(_drive_docs),
        asyncio.to_thread(_commitments), return_exceptions=True)
    related = related if isinstance(related, list) else []
    docs = docs if isinstance(docs, list) else []
    engs = engs if isinstance(engs, list) else []

    lines = [f"📋 Prépa réunion — {summary} (à {when})"]
    if loc:
        lines.append(f"📍 {loc}")
    if atts:
        lines.append("👥 " + ", ".join(a.split("@")[0] for a in atts[:5]))
    if related:
        lines.append("📨 Échanges liés :")
        lines += [f"  • {r}" for r in related]
    elif atts:
        lines.append("📨 Aucun échange récent avec les participants.")
    if docs:
        lines.append("📂 Documents Drive liés :")
        lines += [f"  • {d}" for d in docs]
    if engs:
        lines.append("🤝 Fils ouverts avec eux (à aborder ?) :")
        lines += [f"  • {e}" for e in engs]
    return "\n".join(lines)


async def run_once() -> dict:
    if not enabled():
        return {"skipped": "désactivé"}
    from kaley import google_auth, modes
    if not google_auth.is_configured() or modes.dnd_on():
        return {"skipped": "off"}
    from kaley.db import get_db
    db = get_db()
    now = datetime.now(timezone.utc)
    window = int(os.environ.get("KALEY_PREP_LOOKAHEAD_MIN", "30") or 30)

    def _events():
        svc = google_auth.service("calendar", "v3")
        return svc.events().list(calendarId="primary", timeMin=now.isoformat(),
                                 timeMax=(now + timedelta(minutes=window)).isoformat(),
                                 singleEvents=True, orderBy="startTime", maxResults=10
                                 ).execute().get("items", [])
    try:
        events = await asyncio.to_thread(_events)
    except Exception as exc:  # noqa: BLE001
        log.warning("Prep events KO : %s", exc)
        return {"error": str(exc)[:120]}

    done = 0
    for ev in events:
        uid = ev.get("id", "")
        if not ev.get("start", {}).get("dateTime"):     # journée entière -> pas de prépa minute
            continue
        if db.already_alerted(f"prep:{uid}", within_hours=24):
            continue
        brief = await _brief(ev)
        from kaley import notify
        await notify.push(_bot, _owner_chat_id, brief)
        db.record_alert(f"prep:{uid}")
        done += 1
    if done:
        log.info("Prépa réunion : %d brief(s) envoyé(s).", done)
    return {"préparés": done}


async def run_and_notify() -> None:
    try:
        await run_once()
    except Exception as exc:  # noqa: BLE001
        log.warning("Prep job KO : %s", exc)


# ------------------------------------------------------ prépa À LA DEMANDE

from kaley.tools import tool  # noqa: E402  (en bas : évite l'import circulaire au boot)


@tool(name="preparer_rdv",
      description="Préparer un rendez-vous À LA DEMANDE (sans attendre la prépa automatique "
                  "30 min avant) : participants, derniers échanges mail, documents Drive "
                  "liés, engagements ouverts avec les participants. Sans argument : le "
                  "PROCHAIN rendez-vous de l'agenda ; sinon celui dont le titre matche.",
      parameters={"type": "object", "properties": {
          "titre": {"type": "string",
                    "description": "Filtre optionnel sur le titre de l'événement."}}})
async def preparer_rdv(titre: str = "") -> str:
    from kaley import google_auth
    if not google_auth.is_configured():
        return "Google non connecté (/google reauth)."
    now = datetime.now(timezone.utc)

    def _events():
        svc = google_auth.service("calendar", "v3")
        return svc.events().list(calendarId="primary", timeMin=now.isoformat(),
                                 timeMax=(now + timedelta(days=7)).isoformat(),
                                 singleEvents=True, orderBy="startTime", maxResults=15
                                 ).execute().get("items", [])
    try:
        events = await asyncio.to_thread(_events)
    except Exception as exc:  # noqa: BLE001
        return f"Agenda indisponible ({type(exc).__name__})."
    events = [e for e in events if e.get("start", {}).get("dateTime")]
    needle = (titre or "").strip().lower()
    if needle:
        events = [e for e in events if needle in e.get("summary", "").lower()]
    if not events:
        return ("Aucun rendez-vous à venir" + (f" dont le titre contient « {titre} »" if needle else "")
                + " dans les 7 prochains jours.")
    ev = events[0]
    day = ""
    try:
        day = datetime.fromisoformat(ev["start"]["dateTime"].replace("Z", "+00:00")
                                     ).astimezone(ZoneInfo(config.timezone)).strftime("%A %d/%m ")
    except Exception:  # noqa: BLE001
        pass
    return (day and f"({day.strip()})\n" or "") + await _brief(ev)
