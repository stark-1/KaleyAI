# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Suivi d'engagements — « elle tient les fils ».

Une vraie secrétaire n'oublie pas les promesses : celles de Tille (« je rappelle
Marc demain ») et celles des autres (« le comptable doit m'envoyer le devis »).
Trois chemins d'entrée :
  1. EN CONVERSATION : Kaley note l'engagement dès qu'elle l'entend
     (outil `engagement_noter` — le plus fiable, zéro coût) ;
  2. LA NUIT : extraction LLM des messages du jour (filet de sécurité,
     job 21h45, dédupliquée) ;
  3. MANUEL : Tille demande explicitement.

Relance : chaque matin (9h15), les engagements en retard (échéance passée, ou
sans échéance depuis N jours) sont rappelés UNE fois par 48 h (table alerts).

Réglages : KALEY_ENGAGEMENTS=0 coupe tout ; KALEY_ENGAGEMENT_DAYS (def 3) =
délai avant relance d'un engagement sans échéance ; KALEY_ENGAGEMENT_EXTRACT=0
coupe la seule extraction nocturne (les outils restent).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone

from kaley.tools import tool

log = logging.getLogger("kaley.engagements")

_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def enabled() -> bool:
    return os.environ.get("KALEY_ENGAGEMENTS", "1").strip().lower() not in ("0", "false", "no", "off")


def _extract_enabled() -> bool:
    return os.environ.get("KALEY_ENGAGEMENT_EXTRACT", "1").strip().lower() not in ("0", "false", "no", "off")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _norm_key(qui: str, quoi: str) -> str:
    """Clé de dédup : même personne + même début d'engagement = même chose."""
    return (qui.strip().lower() + "|" + re.sub(r"\s+", " ", quoi.strip().lower())[:60])


def _parse_due(echeance: str | None) -> str | None:
    """Échéance ISO tolérante ('2026-07-20', '2026-07-20 14:00') ; invalide → None."""
    if not echeance or not str(echeance).strip():
        return None
    raw = str(echeance).strip().replace(" ", "T")
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            from zoneinfo import ZoneInfo
            from kaley.config import config
            dt = dt.replace(tzinfo=ZoneInfo(config.timezone))
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _exists_open(db, qui: str, quoi: str) -> bool:
    key = _norm_key(qui, quoi)
    for r in db.query("SELECT qui, quoi FROM commitments WHERE status='open'"):
        if _norm_key(r["qui"], r["quoi"]) == key:
            return True
    return False


# Ce qui, à lui seul, ne décrit RIEN de suivable — capté pendant nos tests ou
# dicté trop vite. Un engagement « test/test » ou « truc à faire » relancé chaque
# jour n'aide personne : mieux vaut demander à préciser (choix Tille).
_VAGUE_WORDS = {
    "test", "todo", "to do", "truc", "machin", "chose", "ça", "ca", "rien",
    "à faire", "a faire", "faire", "voir", "?", "...", "…", "n/a", "na", "-",
    "quelqu'un", "quelquun", "qqn", "moi", "toi",
}


def _is_vague(qui: str, quoi: str) -> bool:
    """Un engagement est trop flou pour être suivi/relancé utilement ?
    (repasse 31/07) Déclenche une demande de clarification plutôt qu'un suivi bidon."""
    q = (quoi or "").strip().lower()
    w = (qui or "").strip().lower()
    if len(q.replace(" ", "")) < 4 or q in _VAGUE_WORDS:
        return True
    if not w or w in _VAGUE_WORDS:
        return True
    return False


# ---------------------------------------------------------------- outils Kaley

@tool(name="engagement_noter",
      description="NOTER un engagement dès qu'il apparaît dans la conversation : promesse de "
                  "Tille (« je rappelle Marc demain » → direction 'moi') ou attente envers "
                  "quelqu'un (« le comptable doit m'envoyer le devis » → direction 'eux'). "
                  "Kaley relancera automatiquement si ça traîne. À utiliser SPONTANÉMENT, "
                  "sans demander la permission — noter n'engage à rien.",
      parameters={"type": "object", "properties": {
          "direction": {"type": "string", "enum": ["moi", "eux"],
                        "description": "'moi' = Tille doit faire ; 'eux' = on attend de quelqu'un."},
          "qui": {"type": "string", "description": "La personne concernée (nom ou email)."},
          "quoi": {"type": "string", "description": "L'engagement, en une phrase claire."},
          "echeance": {"type": "string", "description": "Échéance ISO si connue (ex 2026-07-20), sinon vide."}},
          "required": ["direction", "qui", "quoi"]})
async def engagement_noter(direction: str, qui: str, quoi: str, echeance: str | None = None) -> str:
    if not enabled():
        return "Suivi d'engagements désactivé (KALEY_ENGAGEMENTS=0)."
    direction = "eux" if str(direction).strip().lower() == "eux" else "moi"
    qui, quoi = str(qui).strip()[:120], str(quoi).strip()[:300]
    if not qui or not quoi:
        return "Engagement incomplet : il faut QUI et QUOI."
    if _is_vague(qui, quoi):
        # (repasse 31/07) On DEMANDE au lieu de noter du flou : le LLM relaie la
        # question à Tille, qui peut re-noter précisément. Rien n'est inséré.
        return ("C'est un peu flou pour un suivi fiable — précise QUI exactement "
                "et QUOI concrètement (l'action attendue), et je le note. "
                "Sinon je laisse tomber.")
    from kaley.db import get_db
    db = get_db()
    if _exists_open(db, qui, quoi):
        return f"Déjà suivi : {qui} — {quoi[:60]}."
    due = _parse_due(echeance)
    db.execute("INSERT INTO commitments(created_at, direction, qui, quoi, source, due_at) "
               "VALUES(?,?,?,?,?,?)", (_now(), direction, qui, quoi, "conversation", due))
    lab = "je te le rappellerai" if direction == "moi" else f"je surveille que {qui} le fasse"
    return f"Noté ✔ ({lab}{' — échéance ' + due[:10] if due else ''})."


@tool(name="engagements_lister",
      description="Lister les engagements suivis (promesses de Tille et attentes envers les "
                  "autres). Par défaut les ouverts ; statut 'done'/'dropped'/'all' possible.",
      parameters={"type": "object", "properties": {
          "statut": {"type": "string", "default": "open",
                     "description": "open (défaut) | done | dropped | all"}}})
async def engagements_lister(statut: str = "open") -> str:
    from kaley.db import get_db
    db = get_db()
    statut = (statut or "open").strip().lower()
    if statut == "all":
        rows = db.query("SELECT * FROM commitments ORDER BY id DESC LIMIT 30")
    else:
        rows = db.query("SELECT * FROM commitments WHERE status=? ORDER BY id DESC LIMIT 30", (statut,))
    if not rows:
        return "Aucun engagement suivi." if statut == "open" else f"Aucun engagement '{statut}'."
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        age = (now - datetime.fromisoformat(r["created_at"])).days
        who = "TOI → " + r["qui"] if r["direction"] == "moi" else r["qui"] + " → TOI"
        due = f" · échéance {r['due_at'][:10]}" if r["due_at"] else ""
        mark = {"open": "⏳", "done": "✅", "dropped": "✖️"}.get(r["status"], "•")
        out.append(f"{mark} #{r['id']} {who} : {r['quoi'][:80]} ({age} j{due})")
    return "\n".join(out)


@tool(name="engagement_regler",
      description="Régler un engagement suivi : 'done' (fait/reçu) ou 'dropped' (abandonné). "
                  "À utiliser dès que Tille dit que c'est fait, ou que la réponse est arrivée.",
      parameters={"type": "object", "properties": {
          "id": {"type": "integer", "description": "Numéro de l'engagement (cf engagements_lister)."},
          "statut": {"type": "string", "enum": ["done", "dropped"], "default": "done"}},
          "required": ["id"]})
async def engagement_regler(id: int, statut: str = "done") -> str:
    from kaley.db import get_db
    db = get_db()
    statut = "dropped" if str(statut).strip().lower() == "dropped" else "done"
    try:
        id = int(id)
    except (TypeError, ValueError):
        return "Identifiant invalide."
    row = db.query_one("SELECT id, qui, quoi, status FROM commitments WHERE id=?", (id,))
    if row is None:
        return f"Engagement #{id} introuvable."
    if row["status"] not in ("open", "draft"):   # 'draft' réglable aussi (« oublie #N »)
        return f"Engagement #{id} déjà réglé ({row['status']})."
    db.execute("UPDATE commitments SET status=?, settled_at=? WHERE id=?", (statut, _now(), id))
    return f"Engagement #{id} ({row['qui']} — {row['quoi'][:50]}) : {'✅ fait' if statut == 'done' else '✖️ abandonné'}."


@tool(name="engagement_preciser",
      description="Préciser un engagement FLOU capté automatiquement (statut brouillon) : donne le "
                  "vrai QUI et QUOI, il devient un suivi actif. À utiliser quand Tille répond à un "
                  "« 🤔 Engagement flou capté cette nuit ».",
      parameters={"type": "object", "properties": {
          "id": {"type": "integer", "description": "Numéro de l'engagement brouillon (#N)."},
          "qui": {"type": "string", "description": "Le vrai destinataire / la personne concernée."},
          "quoi": {"type": "string", "description": "L'action concrète attendue."}},
          "required": ["id", "qui", "quoi"]})
async def engagement_preciser(id: int, qui: str, quoi: str) -> str:
    from kaley.db import get_db
    db = get_db()
    try:
        id = int(id)
    except (TypeError, ValueError):
        return "Identifiant invalide."
    qui, quoi = str(qui).strip()[:120], str(quoi).strip()[:300]
    if _is_vague(qui, quoi):
        return "Toujours trop flou — donne un destinataire et une action concrets."
    row = db.query_one("SELECT id, status FROM commitments WHERE id=?", (id,))
    if row is None:
        return f"Engagement #{id} introuvable."
    if row["status"] != "draft":
        return f"Engagement #{id} n'est pas un brouillon (statut {row['status']})."
    db.execute("UPDATE commitments SET qui=?, quoi=?, status='open' WHERE id=?", (qui, quoi, id))
    return f"Engagement #{id} précisé et activé : {qui} — {quoi[:60]}. Je le suivrai."


# ------------------------------------------------------- relance quotidienne

async def pending_nudges() -> list[dict]:
    """Engagements ouverts À RELANCER : échéance passée, ou sans échéance depuis
    N jours. Pur (ne notifie pas) — réutilisable par le brief du soir."""
    if not enabled():
        return []
    from kaley.db import get_db
    db = get_db()
    days = int(os.environ.get("KALEY_ENGAGEMENT_DAYS", "3") or 3)
    now = datetime.now(timezone.utc)
    out = []
    for r in db.query("SELECT * FROM commitments WHERE status='open' ORDER BY id"):
        overdue = False
        if r["due_at"]:
            try:
                overdue = datetime.fromisoformat(r["due_at"]) <= now
            except ValueError:
                overdue = False
        else:
            overdue = (now - datetime.fromisoformat(r["created_at"])).days >= days
        if overdue:
            out.append(dict(r))
    return out


async def run_once() -> dict:
    """Relance matinale : signale les engagements en retard, une fois par 48 h."""
    from kaley.db import get_db
    db = get_db()
    late = await pending_nudges()
    fresh = [c for c in late if not db.already_alerted(f"engagement:{c['id']}", within_hours=48)]
    if fresh:
        lines = ["🤝 Engagements à ne pas laisser filer :"]
        for c in fresh[:8]:
            who = "TU as promis à " + c["qui"] if c["direction"] == "moi" else "en attente de " + c["qui"]
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(c["created_at"])).days
            lines.append(f"• #{c['id']} {who} : {c['quoi'][:70]} ({age} j)")
        lines.append("(« réglé 3 » quand c'est fait, ou je peux relancer.)")
        from kaley import notify
        # Marqué « alerté » APRÈS envoi réussi (même robustesse que followups).
        if await notify.push(_bot, _owner_chat_id, "\n".join(lines)):
            for c in fresh:
                db.record_alert(f"engagement:{c['id']}")
                db.execute("UPDATE commitments SET nudge_count=nudge_count+1 WHERE id=?", (c["id"],))
            log.info("Engagements : %d relance(s) envoyée(s).", len(fresh))
    return {"relances": len(fresh)}


async def run_and_notify() -> None:
    from kaley import activity as _a
    _a.set_source("engagement")
    try:
        await run_once()
    except Exception as exc:  # noqa: BLE001
        log.warning("Engagements job KO : %s", exc)


# ----------------------------------------------- extraction nocturne (filet)

_EXTRACT_PROMPT = """Tu analyses la journée de conversation d'un assistant avec son propriétaire (Tille).
Repère UNIQUEMENT les engagements clairs et encore d'actualité :
- promesses de Tille envers quelqu'un (« je rappelle Marc demain ») → direction "moi"
- choses que Tille ATTEND de quelqu'un (« le comptable doit m'envoyer le devis ») → direction "eux"
IGNORE : les intentions vagues, ce qui est déjà fait, les engagements envers l'assistant lui-même.
Réponds en JSON STRICT, rien d'autre :
{"engagements": [{"direction": "moi"|"eux", "qui": "...", "quoi": "...", "echeance": "YYYY-MM-DD"|null}]}
Si rien : {"engagements": []}
--- MESSAGES DU JOUR ---
"""


def _extract_json(text: str) -> str:
    m = re.search(r"\{.*\}", text, re.S)
    return m.group(0) if m else "{}"


async def extract_from_today() -> dict:
    """Filet de sécurité nocturne : relit les messages du jour et note les
    engagements que Kaley n'aurait pas captés en direct. Dédupliqué."""
    if not (enabled() and _extract_enabled()):
        return {"skipped": "off"}
    from kaley.db import get_db
    db = get_db()
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    rows = db.query("SELECT role, content FROM messages WHERE ts>=? AND role IN ('user','assistant') "
                    "ORDER BY id DESC LIMIT 80", (since,))
    if not rows:
        return {"extraits": 0}
    convo = "\n".join(f"[{r['role']}] {r['content'][:280]}" for r in reversed(rows))
    from kaley.llm import get_llm
    try:
        res = await get_llm().chat([{"role": "user", "content": _EXTRACT_PROMPT + convo}],
                                   temperature=0.1, max_tokens=800)
        data = json.loads(_extract_json(res.text or "{}"))
    except Exception as exc:  # noqa: BLE001
        log.warning("Extraction engagements KO : %s", exc)
        return {"error": str(exc)[:120]}
    added = 0
    drafts = []   # (repasse 31/07) captés mais flous → à clarifier, pas à relancer
    for e in (data.get("engagements") or [])[:10]:
        qui = str(e.get("qui") or "").strip()[:120]
        quoi = str(e.get("quoi") or "").strip()[:300]
        if not qui or not quoi or _exists_open(db, qui, quoi):
            continue
        direction = "eux" if str(e.get("direction")) == "eux" else "moi"
        # Flou → statut 'draft' : stocké (rien de perdu) mais EXCLU des relances
        # (pending_nudges ne prend que 'open'). On demandera à préciser le matin.
        status = "draft" if _is_vague(qui, quoi) else "open"
        cur = db.execute("INSERT INTO commitments(created_at, direction, qui, quoi, source, due_at, status) "
                         "VALUES(?,?,?,?,?,?,?)",
                         (_now(), direction, qui, quoi, "extraction", _parse_due(e.get("echeance")), status))
        if status == "draft":
            drafts.append({"id": cur.lastrowid, "qui": qui, "quoi": quoi})
        else:
            added += 1
    if added:
        log.info("Extraction nocturne : %d engagement(s) noté(s).", added)
    if drafts:
        await _signal_drafts(db, drafts)
    return {"extraits": added, "drafts": len(drafts)}


async def _signal_drafts(db, drafts: list[dict]) -> None:
    """Signale UNE fois les engagements flous captés, pour que Tille précise ou oublie."""
    fresh = [d for d in drafts if not db.already_alerted(f"clarify:{d['id']}", within_hours=24 * 30)]
    if not fresh:
        return
    lines = ["🤔 Engagement(s) flou(s) capté(s) cette nuit — précise, ou dis « oublie #N » :"]
    for d in fresh[:6]:
        lines.append(f"• #{d['id']} « {d['qui']} — {d['quoi'][:60]} »")
    from kaley import notify
    if await notify.push(_bot, _owner_chat_id, "\n".join(lines)):
        for d in fresh:
            db.record_alert(f"clarify:{d['id']}")
        log.info("Clarification : %d engagement(s) flou(s) signalé(s).", len(fresh))


async def extract_job() -> None:
    from kaley import activity as _a
    _a.set_source("engagement")
    try:
        await extract_from_today()
    except Exception as exc:  # noqa: BLE001
        log.warning("Extraction engagements job KO : %s", exc)
