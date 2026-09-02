# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Rappels et routines de Kaley (langage naturel -> planifié).

Trois types (cf. doc) :
  - date     : ponctuel  -> "Demain 8h, pain"
  - cron     : routine   -> "Tous les matins 7h, bourse"
  - interval : intervalle -> "Toutes les 2h, check mails"

Persistance : métadonnées en SQLite (table ``reminders``) + jobs dans le
jobstore SQLAlchemy d'APScheduler. ``fire_reminder`` est une fonction de
module (référencée par chemin), donc le job survit aux redémarrages.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from kaley.tools import tool

log = logging.getLogger("kaley.reminders")

# Renseignés au démarrage du runtime (main.on_post_init).
_scheduler = None
_bot = None
_owner_chat_id: int | None = None
_tz_name = ""      # vide = lire KALEY_TZ (fiable dans TOUS les process, revue 16/08)


def _tzname() -> str:
    """Fuseau de Tille même dans les process où set_runtime n'est pas appelé
    (téléphonie, live) : un défaut en dur 'Europe/Paris' décalait de 6 h les
    rappels dictés par SMS/appel pour un propriétaire hors de ce fuseau."""
    if _tz_name:
        return _tz_name
    try:
        from kaley.config import config
        return config.timezone or "Europe/Paris"
    except Exception:  # noqa: BLE001
        return "Europe/Paris"


def set_runtime(scheduler, bot, owner_chat_id: int | None, tz_name: str) -> None:
    global _scheduler, _bot, _owner_chat_id, _tz_name
    _scheduler = scheduler
    _bot = bot
    _owner_chat_id = owner_chat_id
    _tz_name = tz_name


async def fire_reminder(reminder_id: int) -> None:
    """Déclenché par APScheduler. Envoie le rappel sur Telegram."""
    from kaley import activity as _a; _a.set_source("rappel")
    from kaley.db import get_db
    db = get_db()
    row = db.query_one("SELECT * FROM reminders WHERE id=?", (reminder_id,))
    if row is None or row["status"] != "active":
        return
    text = row["text"]
    try:
        is_action = bool(row["action"])
    except (IndexError, KeyError):
        is_action = False

    if is_action:
        # TÂCHE : on EXÉCUTE vraiment l'instruction à l'heure dite, puis on envoie le résultat.
        try:
            from kaley.agent import get_agent
            result = await get_agent().respond(
                f"[Tâche programmée — exécute-la MAINTENANT et donne le résultat] {text}",
                persist=False)
        except Exception as exc:  # noqa: BLE001
            result = f"Je n'ai pas réussi à exécuter la tâche programmée : {exc}"
        if _bot is not None and _owner_chat_id is not None:
            try:
                # push() TRACE le message dans la session -> Kaley peut le retrouver
                # ensuite (« c'était quoi ce truc ? ») au lieu de se désavouer.
                from kaley import notify, media
                await notify.push(_bot, _owner_chat_id, f"⏰ Tâche « {text} » :\n\n{result}")
                for img in media.drain():
                    await _bot.send_photo(_owner_chat_id, photo=img)
                for fn, fd in media.drain_documents():
                    await _bot.send_document(_owner_chat_id, document=fd, filename=fn)
            except Exception as exc:  # pragma: no cover
                log.warning("Envoi tâche %s impossible : %s", reminder_id, exc)
    elif _bot is not None and _owner_chat_id is not None:
        try:
            from kaley import notify
            await notify.push(_bot, _owner_chat_id, f"⏰ Rappel : {text}")
        except Exception as exc:  # pragma: no cover
            log.warning("Envoi rappel %s impossible : %s", reminder_id, exc)

    if row["kind"] == "date":
        db.execute("UPDATE reminders SET status='done' WHERE id=?", (reminder_id,))


def _normalize_date(spec: str, tz: ZoneInfo) -> tuple[datetime, str]:
    """Parse une date ISO et la corrige si elle tombe dans le passé.

    Les petits modèles se trompent souvent d'année. Si la date est passée, on
    avance vers la prochaine occurrence plausible (année courante, puis +1)."""
    run_date = datetime.fromisoformat(spec)
    if run_date.tzinfo is None:
        run_date = run_date.replace(tzinfo=tz)
    now = datetime.now(tz)
    if run_date < now:
        from datetime import timedelta
        # Passé de MOINS d'un jour (ex. « 13h » alors qu'il est 14h) -> demain,
        # PAS l'an prochain. Sinon (vraie erreur d'année) : année suivante plausible.
        if now - run_date < timedelta(days=1):
            run_date = run_date + timedelta(days=1)
        else:
            for year in (now.year, now.year + 1):
                try:
                    candidate = run_date.replace(year=year)
                except ValueError:  # 29 févr. sur année non bissextile
                    continue
                if candidate > now:
                    run_date = candidate
                    break
    return run_date, run_date.isoformat()


def _build_trigger(kind: str, spec: str):
    tz = ZoneInfo(_tzname())
    if kind == "date":
        run_date, _ = _normalize_date(spec, tz)
        return DateTrigger(run_date=run_date, timezone=tz)
    if kind == "cron":
        return CronTrigger.from_crontab(spec, timezone=tz)
    if kind == "interval":
        return IntervalTrigger(seconds=int(spec), timezone=tz)
    raise ValueError(f"type de rappel inconnu : {kind}")


def schedule_existing() -> None:
    """Recharge les rappels actifs au démarrage (pour les 'date' créés hors-ligne,
    les récurrents sont déjà rechargés par le jobstore)."""
    if _scheduler is None:
        return
    from kaley.db import get_db
    db = get_db()
    rows = db.query("SELECT * FROM reminders WHERE status='active'")
    for row in rows:
        job_id = f"rem_{row['id']}"
        if _scheduler.get_job(job_id):
            continue
        try:
            _scheduler.add_job(
                fire_reminder, trigger=_build_trigger(row["kind"], row["spec"]),
                id=job_id, args=[row["id"]], replace_existing=True,
                misfire_grace_time=3600,
            )
        except Exception as exc:  # rappel 'date' déjà passé, etc.
            log.info("Rappel %s non replanifié : %s", row["id"], exc)
            db.execute("UPDATE reminders SET status='done' WHERE id=?", (row["id"],))


# --------------------------------------------------------------------------
# Outils exposés au LLM
# --------------------------------------------------------------------------
# Verbes qui impliquent une ACTION que KALEY doit accomplir à l'heure dite
# (donc une tâche à EXÉCUTER, pas un simple mémo qui la ping). Texte sans accents.
_ACTION_RE = re.compile(
    r"\bappel(le|les|er|ez)\b|telephon|\bsonne|\benvo(ie|ies|yer|yez)\b.{0,60}(mail|sms|message|email|courriel|update|vocal)")


def _implies_action(text: str) -> bool:
    """Vrai si le texte décrit une action de Kaley (appeler/téléphoner/envoyer un
    mail-SMS…). Filet anti « appelle-moi à 12h » enregistré à tort comme simple ping.
    Ne détecte PAS « rappelle-moi »/« rappeler » (mémo), ni le NOM « appel » nu
    (« l'appel d'offres ») — seulement les formes verbales appelle/appeler/appelez."""
    t = "".join(c for c in unicodedata.normalize("NFKD", text or "")
                if not unicodedata.combining(c)).lower()
    return bool(_ACTION_RE.search(t))


@tool(
    name="set_reminder",
    description="Programme un rappel OU une TÂCHE différée. Convertis l'expression de Tille en "
                "paramètres : kind='date' + spec=datetime ISO (ex '2026-06-11T08:00:00') pour du "
                "ponctuel ; kind='cron' + spec=expression cron (ex '0 7 * * *') pour une routine ; "
                "kind='interval' + spec=secondes. Utilise l'heure locale du contexte (attention à "
                "« demain » = jour suivant). IMPORTANT : mets action=true dès que TU dois FAIRE "
                "quelque chose à l'heure dite — en particulier **APPELER Tille** (« appelle-moi à "
                "12h »), lui ENVOYER un SMS/mail, faire une recherche, générer/envoyer un rapport. "
                "action=false SEULEMENT pour un mémo que Tille doit voir (« pense à acheter du pain »).",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Le message du rappel, ou l'instruction de la tâche à exécuter."},
            "kind": {"type": "string", "enum": ["date", "cron", "interval"]},
            "spec": {"type": "string", "description": "datetime ISO, expr cron, ou secondes."},
            "action": {"type": "boolean", "description": "true = exécuter la tâche à l'heure dite ; false = simple rappel."},
        },
        "required": ["text", "kind", "spec"],
    },
)
async def set_reminder(text: str, kind: str, spec: str, action: bool = False) -> str:
    from kaley.db import get_db, now_iso
    db = get_db()
    # Filet : « appelle-moi / envoie un mail… » est une action à EXÉCUTER, pas un
    # simple ping. On corrige un action=false mal choisi (jamais l'inverse).
    if not action and _implies_action(text):
        action = True
    # Valide le trigger avant d'enregistrer ; corrige une date passée.
    try:
        if kind == "date":
            _, spec = _normalize_date(spec, ZoneInfo(_tzname()))
        trigger = _build_trigger(kind, spec)
    except Exception as exc:
        return f"Spécification invalide ({exc}). Reformule."
    cur = db.execute(
        "INSERT INTO reminders(created_at, kind, spec, text, status, action) VALUES (?,?,?,?, 'active', ?)",
        (now_iso(), kind, spec, text, 1 if action else 0),
    )
    rid = cur.lastrowid
    if _scheduler is None:
        # Process sans scheduler (téléphonie, conversation vocale live) : la
        # réconciliation périodique du cerveau (schedule_existing /min) le planifiera
        # dans la minute — pas besoin d'attendre un redémarrage.
        return f"Rappel #{rid} enregistré (« {text} ») — actif dans un instant."
    _scheduler.add_job(
        fire_reminder, trigger=trigger, id=f"rem_{rid}", args=[rid],
        replace_existing=True, misfire_grace_time=3600,
    )
    job = _scheduler.get_job(f"rem_{rid}")
    nxt = getattr(job, "next_run_time", None)
    when = nxt.strftime("%Y-%m-%d %H:%M") if nxt else spec
    label, verb = ("Tâche", "je l'exécuterai et t'enverrai le résultat") if action else \
                  ("Rappel", "je te le rappellerai")
    return f"{label} #{rid} programmé : « {text} » → {when} ({verb})."


@tool(
    name="list_reminders",
    description="Liste les rappels actifs de Tille.",
    parameters={"type": "object", "properties": {}},
)
async def list_reminders() -> str:
    from kaley.db import get_db
    db = get_db()
    rows = db.query("SELECT * FROM reminders WHERE status='active' ORDER BY id")
    if not rows:
        return "Aucun rappel actif."
    out = []
    for r in rows:
        nxt = ""
        if _scheduler is not None:
            job = _scheduler.get_job(f"rem_{r['id']}")
            if job and getattr(job, "next_run_time", None):
                nxt = " → " + job.next_run_time.strftime("%Y-%m-%d %H:%M")
        out.append(f"#{r['id']} [{r['kind']}] {r['text']}{nxt}")
    return "\n".join(out)


@tool(
    name="cancel_reminder",
    description="Annule un rappel par son numéro.",
    parameters={
        "type": "object",
        "properties": {"reminder_id": {"type": "integer"}},
        "required": ["reminder_id"],
    },
)
async def cancel_reminder(reminder_id: int) -> str:
    from kaley.db import get_db
    db = get_db()
    row = db.query_one("SELECT * FROM reminders WHERE id=?", (reminder_id,))
    if row is None:
        return f"Rappel #{reminder_id} introuvable."
    db.execute("UPDATE reminders SET status='cancelled' WHERE id=?", (reminder_id,))
    if _scheduler is not None and _scheduler.get_job(f"rem_{reminder_id}"):
        _scheduler.remove_job(f"rem_{reminder_id}")
    return f"Rappel #{reminder_id} annulé."
