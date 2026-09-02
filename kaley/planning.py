# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Envois téléphoniques PROGRAMMÉS — SMS/appel différés (Tille ou un tiers).

Distinct des rappels (`reminders.py`) : ici l'action est DÉTERMINISTE (pas
d'appel LLM à l'heure dite — on connaît déjà destinataire, numéro et message) et,
pour un tiers, PRÉ-AUTORISÉE par double contrôle AU MOMENT DE LA PROGRAMMATION
(Tille peut dormir à l'heure de l'envoi). ``fire_scheduled_send`` est une fonction
de module référencée par chemin → le job survit aux redémarrages (jobstore
SQLAlchemy). Métadonnées : table ``scheduled_sends``. Réconciliation périodique
comme les rappels (un envoi créé hors-cerveau est replanifié dans la minute).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

log = logging.getLogger("kaley.planning")

_scheduler = None
_bot = None
_owner_chat_id: int | None = None
_tz_name: str | None = None      # rempli par set_runtime (process cerveau)


def set_runtime(scheduler, bot, owner_chat_id: int | None, tz_name: str) -> None:
    global _scheduler, _bot, _owner_chat_id, _tz_name
    _scheduler = scheduler
    _bot = bot
    _owner_chat_id = owner_chat_id
    _tz_name = tz_name


def _tzname() -> str:
    """Fuseau de Tille, FIABLE DANS TOUS LES PROCESS. Bug vécu (revue 16/08) :
    l'outil s'exécute aussi dans le process téléphonie, où set_runtime n'est
    jamais appelé — un fuseau par défaut erroné décalait les horaires
    de plusieurs heures. On lit KALEY_TZ (config) partout, set_runtime ne fait que confirmer."""
    if _tz_name:
        return _tz_name
    try:
        from kaley.config import config
        return config.timezone or "Europe/Paris"
    except Exception:  # noqa: BLE001
        return "Europe/Paris"


def normalize_date(spec: str, tz: ZoneInfo) -> tuple[datetime, str]:
    """ISO datetime, corrigée si passée — MÊME heuristique que les rappels
    (réutilise reminders._normalize_date : une seule implémentation à corriger)."""
    from kaley.reminders import _normalize_date
    return _normalize_date(spec, tz)


def build_trigger(kind: str, spec: str, *, normalize: bool = True):
    """Trigger APScheduler. normalize=False (replanification) : une date PASSÉE
    doit lever, pas être décalée en douce au lendemain (bug vécu : un envoi raté
    re-glissait de +1 jour chaque minute, pour toujours)."""
    tz = ZoneInfo(_tzname())
    if kind == "date":
        if normalize:
            run, _ = normalize_date(spec, tz)
        else:
            run = datetime.fromisoformat(spec)
            if run.tzinfo is None:
                run = run.replace(tzinfo=tz)
            if run < datetime.now(tz) - timedelta(hours=1):
                raise ValueError(f"date déjà passée : {spec}")
        return DateTrigger(run_date=run, timezone=tz)
    if kind == "cron":
        return CronTrigger.from_crontab(spec, timezone=tz)
    raise ValueError(f"type de planification inconnu : {kind}")


async def _notify(text: str) -> None:
    if _bot is None or _owner_chat_id is None:
        return
    try:
        from kaley import notify
        await notify.push(_bot, _owner_chat_id, text)
    except Exception as exc:  # noqa: BLE001
        log.warning("notif planif KO : %s", exc)


async def fire_scheduled_send(send_id: int) -> None:
    """Déclenché par APScheduler à l'heure dite. Exécute l'envoi DÉTERMINISTE."""
    from kaley import activity as _a; _a.set_source("planifié")
    from kaley.db import get_db
    db = get_db()
    from kaley.db import now_iso
    # RÉCLAMATION ATOMIQUE (revue 16/08) : la réconciliation-minute pouvait
    # replanifier un envoi PENDANT qu'il partait (2-4 s de fenêtre) → SMS/appel
    # au tiers en DOUBLE. Un seul exécutant passe ce verrou ; les autres sortent.
    cur = db.execute("UPDATE scheduled_sends SET status='sending', claimed_at=? "
                     "WHERE id=? AND status='active'", (now_iso(), send_id))
    if cur.rowcount != 1:
        log.warning("Envoi #%s : occurrence sautée (déjà en cours d'envoi ou close).", send_id)
        return
    row = db.query_one("SELECT * FROM scheduled_sends WHERE id=?", (send_id,))
    if row is None:
        return
    nom, numero, canal, cible = row["dest_nom"], row["numero"], row["canal"], row["cible"]

    # Garde-fous fail-closed re-vérifiés à l'heure de l'envoi.
    if not row["autorise"]:
        await _notify(f"⚠️ Envoi programmé #{send_id} à {nom} NON exécuté : jamais autorisé.")
        _close(db, send_id, row)
        return
    from kaley.telephony import settings
    if not settings.configured():
        # ÉCHEC DÉFINITIF pour un ponctuel (revue 16/08) : le laisser 'active'
        # faisait re-glisser l'envoi de +1 jour chaque minute, à l'infini.
        _fail(db, send_id, row)
        await _notify(f"❌ Envoi programmé #{send_id} à {nom} : téléphonie indisponible — "
                      + ("abandonné (reprogramme-le si besoin)." if row["kind"] == "date"
                         else "cette occurrence est sautée."))
        return
    if cible == "tiers":
        import os
        if os.environ.get("KALEY_TELEPHONY_TIERS", "0").strip().lower() not in ("1", "true", "yes", "on"):
            await _notify(f"⚠️ Envoi programmé #{send_id} à {nom} annulé : "
                          "la téléphonie vers un tiers a été désactivée depuis.")
            _close(db, send_id, row)
            return

    import asyncio
    from kaley.telephony import client
    try:
        if canal == "sms":
            await asyncio.to_thread(client.send_sms, numero, row["message"])
            verbe = "SMS envoyé"
        else:
            await asyncio.to_thread(client.call_and_say, numero, row["message"])
            verbe = "Appel lancé"
    except Exception as exc:  # noqa: BLE001
        log.warning("fire_scheduled_send %s KO : %s", send_id, exc)
        _fail(db, send_id, row)
        await _notify(f"❌ Envoi programmé #{send_id} — échec vers {nom} ({numero}) : {exc}\n"
                      + ("Abandonné : reprogramme-le une fois le souci réglé."
                         if row["kind"] == "date" else "Prochaine occurrence au planning normal."))
        return
    _audit(canal, nom, numero, row["message"])
    log.info("Envoi programmé #%s exécuté (%s → %s).", send_id, canal, numero)
    await _notify(f"⏰ {verbe} comme prévu → {nom} ({numero}).\n« {row['message'][:200]} »")
    _close(db, send_id, row)


def _close(db, send_id: int, row) -> None:
    db.execute("UPDATE scheduled_sends SET status=? WHERE id=?",
               ("done" if row["kind"] == "date" else "active", send_id))


def _fail(db, send_id: int, row) -> None:
    """Un PONCTUEL raté est clos en 'failed' (jamais re-tenté en douce) ; un
    récurrent REVIENT à 'active' : sa prochaine occurrence est légitime."""
    db.execute("UPDATE scheduled_sends SET status=? WHERE id=?",
               ("failed" if row["kind"] == "date" else "active", send_id))


def _audit(canal: str, nom: str, numero: str, message: str) -> None:
    # Cœur unique dans contacts.py — importer tools_telephony_tiers ici
    # ENREGISTRAIT ses 7 outils même avec l'opt-in coupé (revue 16/08 bis).
    from kaley.contacts import audit_tiers
    audit_tiers(f"planifié:{canal}", nom, numero, message)


def create(canal: str, cible: str, dest_nom: str, numero: str, message: str,
           kind: str, spec: str, autorise: bool) -> tuple[int, str]:
    """Enregistre + planifie un envoi. Renvoie (id, quand_lisible). Lève si trigger invalide."""
    from kaley.db import get_db, now_iso
    db = get_db()
    if kind == "date":
        _, spec = normalize_date(spec, ZoneInfo(_tzname()))
    trigger = build_trigger(kind, spec)               # valide AVANT insert (lève sinon)
    cur = db.execute(
        "INSERT INTO scheduled_sends(created_at, canal, cible, dest_nom, numero, message, "
        "kind, spec, status, autorise) VALUES (?,?,?,?,?,?,?,?, 'active', ?)",
        (now_iso(), canal, cible, dest_nom, numero, message, kind, spec, 1 if autorise else 0))
    sid = cur.lastrowid
    when = spec
    if _scheduler is not None:
        _scheduler.add_job(fire_scheduled_send, trigger=trigger, id=f"send_{sid}",
                           args=[sid], replace_existing=True, misfire_grace_time=3600)
        job = _scheduler.get_job(f"send_{sid}")
        nxt = getattr(job, "next_run_time", None)
        if nxt:
            when = nxt.strftime("%Y-%m-%d %H:%M")
    return sid, when


def schedule_existing() -> list[str]:
    """Replanifie les envois actifs (créés hors-ligne / après redémarrage).

    ⚠️ SANS re-normalisation (revue 16/08) : un ponctuel dont l'heure est passée
    depuis > 1 h n'est PAS re-décalé au lendemain — marqué 'missed'. Passé de
    < 1 h : rattrapé immédiatement (DateTrigger + misfire_grace_time). Récupère
    aussi les envois coincés en 'sending' > 15 min (crash mi-envoi) → 'failed'.
    Renvoie les MESSAGES à notifier (la notif se fait dans reconcile_and_notify :
    cette fonction tourne parfois dans un thread SANS boucle asyncio — le
    create_task d'avant partait dans le vide, revue 16/08 bis)."""
    if _scheduler is None:
        return []
    from kaley.db import get_db, now_iso
    db = get_db()
    a_notifier: list[str] = []
    # Crash mi-envoi : 'sending' depuis > 15 min = jamais terminé. Un PONCTUEL
    # est abandonné ; un RÉCURRENT revient 'active' (correcteur exigeant 16/08 :
    # le passer 'failed' tuait TOUTE la récurrence sur un seul crash — zombie).
    stale = (datetime.now(ZoneInfo("UTC")) - timedelta(minutes=15)).isoformat()
    for row in db.query("SELECT * FROM scheduled_sends WHERE status='sending' "
                        "AND coalesce(claimed_at,'') < ?", (stale,)):
        recurrent = row["kind"] == "cron"
        db.execute("UPDATE scheduled_sends SET status=? WHERE id=?",
                   ("active" if recurrent else "failed", row["id"]))
        a_notifier.append(f"⚠️ Envoi programmé #{row['id']} ({row['canal']} → {row['dest_nom']}) "
                          "interrompu en plein envoi (redémarrage ?) — "
                          + ("la récurrence continue, mais vérifie si cette occurrence est partie."
                             if recurrent else
                             "abandonné : vérifie s'il est parti puis reprogramme si besoin."))
    # Jobs ZOMBIES : un job APScheduler dont la ligne n'est plus active tirerait
    # dans le vide à chaque occurrence (claim raté en silence) — on le retire.
    try:
        actifs = {f"send_{r['id']}" for r in db.query(
            "SELECT id FROM scheduled_sends WHERE status IN ('active','sending')")}
        for job in _scheduler.get_jobs():
            if job.id.startswith("send_") and job.id not in actifs:
                _scheduler.remove_job(job.id)
                log.info("Job zombie retiré : %s", job.id)
    except Exception as exc:  # noqa: BLE001
        log.debug("purge jobs zombies KO : %s", exc)
    for row in db.query("SELECT * FROM scheduled_sends WHERE status='active'"):
        jid = f"send_{row['id']}"
        if _scheduler.get_job(jid):
            continue
        try:
            _scheduler.add_job(fire_scheduled_send,
                               trigger=build_trigger(row["kind"], row["spec"], normalize=False),
                               id=jid, args=[row["id"]], replace_existing=True,
                               misfire_grace_time=3600)
        except Exception as exc:  # noqa: BLE001 — date passée depuis > 1 h, spec invalide…
            log.warning("Envoi programmé %s manqué (%s) — marqué 'missed'.", row["id"], exc)
            db.execute("UPDATE scheduled_sends SET status='missed' WHERE id=?", (row["id"],))
            a_notifier.append(f"⚠️ Envoi programmé #{row['id']} ({row['canal']} → "
                              f"{row['dest_nom']}) MANQUÉ (heure dépassée pendant une "
                              "coupure). Reprogramme-le si besoin.")
    return a_notifier


async def reconcile_and_notify() -> None:
    """Job minute du cerveau : réconcilie ET notifie (dans la boucle asyncio)."""
    import asyncio as _aio
    try:
        msgs = await _aio.to_thread(schedule_existing)
    except Exception as exc:  # noqa: BLE001
        log.warning("réconciliation envois KO : %s", exc)
        return
    for m in msgs:
        await _notify(m)


def listing() -> list:
    from kaley.db import get_db
    return get_db().query("SELECT * FROM scheduled_sends WHERE status='active' ORDER BY id")


def cancel(send_id: int) -> bool:
    from kaley.db import get_db
    db = get_db()
    row = db.query_one("SELECT * FROM scheduled_sends WHERE id=?", (send_id,))
    if row is None or row["status"] != "active":
        return False
    db.execute("UPDATE scheduled_sends SET status='cancelled' WHERE id=?", (send_id,))
    if _scheduler is not None and _scheduler.get_job(f"send_{send_id}"):
        _scheduler.remove_job(f"send_{send_id}")
    return True
