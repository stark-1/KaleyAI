# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Point d'entrée runtime de Kaley.

Démarre le cerveau, reprend les tâches après un arrêt, lance le bot Telegram
et le planificateur. Boucle asyncio unique (PTB gère la boucle ; APScheduler
s'y greffe).

Usage :
    python -m kaley.main
"""
from __future__ import annotations

import logging

from telegram.ext import Application

from kaley.agent import get_agent
from kaley.budget import BudgetGuard
from kaley.config import config
from kaley.db import get_db, now_iso
from kaley.llm import get_llm
from kaley.memory import get_memory
from kaley.scheduler import build_scheduler, schedule_morning_brief
from kaley.telegram_bot import KaleyBot

from logging.handlers import TimedRotatingFileHandler

_file_handler = TimedRotatingFileHandler(
    config.logs_dir / "kaley.log", when="midnight", backupCount=30, encoding="utf-8",
)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
    handlers=[logging.StreamHandler(), _file_handler],
)
# On tait le bruit de polling (getUpdates toutes les 10s) et les libs bavardes ;
# les logs kaley.* restent en INFO.
for noisy in ("httpx", "httpcore", "telegram.ext.Updater", "telegram.ext.Application",
              "apscheduler.scheduler", "apscheduler.executors.default"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("kaley.main")


async def resume_after_reboot(bot: KaleyBot) -> None:
    """Reprise : on remet les tâches 'in_progress' interrompues en file."""
    db = get_db()
    pending = db.pending_tasks()
    stuck = [t for t in pending if t["status"] == "in_progress"]
    for t in stuck:
        db.update_task(t["id"], status="pending")
    if pending:
        log.info("Reprise : %d tâche(s) en file (%d interrompue(s) requeue).",
                 len(pending), len(stuck))
        if bot.owner_chat_id is not None and bot.app is not None:
            try:
                await bot.app.bot.send_message(
                    bot.owner_chat_id,
                    f"Redémarrage. {len(pending)} tâche(s) en file, je reprends.",
                )
            except Exception as exc:  # pragma: no cover
                log.warning("Notif reprise impossible : %s", exc)


def make_morning_brief(bot: KaleyBot):
    async def _brief() -> None:
        from kaley import activity as _a; _a.set_source("brief")
        if bot.owner_chat_id is None or bot.app is None:
            return
        from kaley import modes
        if modes.dnd_on():          # respecte « ne pas déranger », comme les autres jobs proactifs
            return
        agent = get_agent()
        from kaley import followups
        relances = await followups.summary_line()
        prompt = (
            "C'est le brief matinal. Utilise tes outils MAINTENANT : "
            "agenda_google_lister (événements du jour), gmail_lister(query=\"is:unread\") "
            "(mails non lus), taches_google_lister (tes tâches en cours), list_reminders "
            "(rappels actifs). "
            + (f"Relances en attente (mails sans réponse) : {relances}. " if relances else "")
            + "Puis rédige un brief court structuré : PROGRAMME (agenda + rappels du jour), "
            "TÂCHES (tâches en cours + relances à faire), ATTENTION (mails/échéances "
            "importants), À SAVOIR (le reste). Factuel, direct. Section vide → « rien »."
        )
        text = await agent.respond(prompt, persist=False)
        # push() trace le brief dans la session -> Kaley peut y revenir sans se contredire.
        from kaley import notify
        await notify.push(bot.app.bot, bot.owner_chat_id, f"☀️ Brief\n\n{text}")
    return _brief


def _sentinel():
    return config.workspace / ".running"


async def on_post_init(app: Application) -> None:
    bot: KaleyBot = app.bot_data["kaley_bot"]

    # Menu natif Telegram (liste cliquable sur « / ») — best-effort, jamais bloquant.
    await bot.publish_menu(app)

    # Détection de crash : si la sentinelle existe encore, l'arrêt précédent
    # n'était pas propre (crash / kill). On prévient Tille.
    sentinel = _sentinel()
    crashed = sentinel.exists()
    sentinel.write_text(now_iso(), encoding="utf-8")
    if crashed and bot.owner_chat_id is not None:
        try:
            await app.bot.send_message(
                bot.owner_chat_id,
                "⚠️ Je redémarre après un arrêt inattendu (crash). Tout est relancé.",
            )
        except Exception:  # pragma: no cover
            pass

    await resume_after_reboot(bot)
    await bot.announce_online()

    sched = build_scheduler(config)
    schedule_morning_brief(sched, config, make_morning_brief(bot))
    sched.start()
    app.bot_data["scheduler"] = sched

    # Outils + rappels persistants.
    from kaley.toolset import ensure_loaded
    from kaley.tools import registry
    from kaley import reminders, heartbeat
    ensure_loaded()
    reminders.set_runtime(sched, app.bot, bot.owner_chat_id, config.timezone)
    reminders.schedule_existing()
    # Réconciliation périodique : un rappel créé par un AUTRE process (téléphonie,
    # conversation vocale live — qui n'ont pas de scheduler) est inséré 'active' en
    # base mais pas planifié. On rejoue schedule_existing (idempotent) chaque minute
    # pour le récupérer, sans attendre un redémarrage du cerveau.
    from apscheduler.triggers.interval import IntervalTrigger as _IT
    sched.add_job(reminders.schedule_existing, trigger=_IT(minutes=1),
                  id="reminders_reconcile", max_instances=1, replace_existing=True)

    # Envois téléphoniques PROGRAMMÉS (SMS/appel différés, Tille ou tiers pré-autorisé).
    from kaley import planning
    planning.set_runtime(sched, app.bot, bot.owner_chat_id, config.timezone)
    await planning.reconcile_and_notify()   # boot = LE moment des envois manqués : notifier !
    sched.add_job(planning.reconcile_and_notify, trigger=_IT(minutes=1),
                  id="sends_reconcile", max_instances=1, replace_existing=True)

    # Exécuteur de tâches autonome (drague la file en fond).
    from kaley import runner
    runner.set_runtime(app.bot, bot.owner_chat_id)
    runner.start(max_parallel=2)

    # Mode projet : réconciliation des étapes figées (hook interrompu par un
    # crash/verrou → l'étape restait « en cours » à vie, revue 16/08 bis).
    from kaley import projets as _projets
    _projets.set_runtime(app.bot, bot.owner_chat_id)
    if _projets.enabled():
        sched.add_job(_projets.reconcile_steps, trigger=_IT(minutes=2),
                      id="projets_reconcile", max_instances=1, replace_existing=True)

    # Sauvegarde locale quotidienne (3h du matin).
    from kaley.backup import make_backup_async
    from apscheduler.triggers.cron import CronTrigger as _Cron
    sched.add_job(make_backup_async, trigger=_Cron(hour=3, minute=0),
                  id="daily_backup", jobstore="memory", replace_existing=True)

    # Consolidation mémoire nocturne (2h) : épisodique -> sémantique.
    from kaley.consolidation import consolidate_job
    sched.add_job(consolidate_job, trigger=_Cron(hour=2, minute=0),
                  id="memory_consolidation", jobstore="memory", replace_existing=True)

    # Backup git quotidien (3h30) : commit mémoire + code, push si remote GitHub.
    from kaley.git_backup import backup_job
    sched.add_job(backup_job, trigger=_Cron(hour=3, minute=30),
                  id="git_backup", jobstore="memory", replace_existing=True)

    # Portail de confirmation (actions navigateur sous validation Telegram).
    from kaley import confirm
    confirm.set_runtime(app.bot, bot.owner_chat_id)

    # Heartbeat : surveillance proactive des mails (boîte Google de Kaley).
    heartbeat.set_runtime(app.bot, bot.owner_chat_id)
    from kaley import google_auth as _ga_hb
    if _ga_hb.is_configured() and config.heartbeat_min > 0:
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(heartbeat.check_mail,
                      trigger=IntervalTrigger(minutes=config.heartbeat_min),
                      id="heartbeat_mail", jobstore="memory",
                      replace_existing=True, misfire_grace_time=120)
        log.info("Heartbeat mail (Gmail) toutes les %d min.", config.heartbeat_min)

    # Heartbeat agenda (Google) : rappel des événements proches + mémorisation.
    if _ga_hb.is_configured():
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(heartbeat.check_calendar,
                      trigger=IntervalTrigger(minutes=15),
                      id="heartbeat_agenda", jobstore="memory",
                      replace_existing=True, misfire_grace_time=120)
        log.info("Heartbeat agenda (Google) toutes les 15 min.")

    # Tri AUTONOME de la boîte Gmail de Kaley : classe, archive le bruit, digest.
    from kaley import triage
    triage.set_runtime(app.bot, bot.owner_chat_id)
    if _ga_hb.is_configured() and triage.enabled():
        import os as _os_t
        from apscheduler.triggers.interval import IntervalTrigger
        _th = float(_os_t.environ.get("KALEY_TRIAGE_HOURS", "6") or 6)
        sched.add_job(triage.run_and_notify,
                      trigger=IntervalTrigger(hours=_th),
                      id="triage_gmail", jobstore="memory",
                      replace_existing=True, misfire_grace_time=300)
        log.info("Tri autonome Gmail toutes les %g h.", _th)

    # Prépa de réunion proactive : brief de contexte (participants + mails liés)
    # avant chaque événement de l'agenda.
    from kaley import meetingprep
    meetingprep.set_runtime(app.bot, bot.owner_chat_id)
    if _ga_hb.is_configured() and meetingprep.enabled():
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(meetingprep.run_and_notify, trigger=IntervalTrigger(minutes=15),
                      id="meeting_prep", jobstore="memory", replace_existing=True,
                      misfire_grace_time=120)
        log.info("Prépa de réunion proactive toutes les 15 min.")

    # Suivi des relances : signale les mails de Kaley restés sans réponse (1×/jour).
    from kaley import followups
    followups.set_runtime(app.bot, bot.owner_chat_id)
    if _ga_hb.is_configured() and followups.enabled():
        sched.add_job(followups.run_and_notify, trigger=_Cron(hour=9, minute=30),
                      id="followups", jobstore="memory", replace_existing=True,
                      misfire_grace_time=600)
        log.info("Suivi des relances quotidien (9h30).")

    # Suivi d'engagements : relance matinale (9h15) + extraction nocturne (21h45)
    # des promesses du jour. Les outils (noter/lister/régler) marchent sans job.
    from kaley import engagements
    engagements.set_runtime(app.bot, bot.owner_chat_id)
    if engagements.enabled():
        sched.add_job(engagements.run_and_notify, trigger=_Cron(hour=9, minute=15),
                      id="engagements_nudge", jobstore="memory", replace_existing=True,
                      misfire_grace_time=600)
        sched.add_job(engagements.extract_job, trigger=_Cron(hour=21, minute=45),
                      id="engagements_extract", jobstore="memory", replace_existing=True,
                      misfire_grace_time=600)
        log.info("Suivi d'engagements : relance 9h15, extraction 21h45.")

    # Brief du soir bidirectionnel : demain + propositions numérotées (« fais 1 et 3 »).
    from kaley import brief_soir
    brief_soir.set_runtime(app.bot, bot.owner_chat_id)
    _bs = brief_soir.schedule_spec()
    if _bs is not None:
        sched.add_job(brief_soir.run_and_notify, trigger=_Cron(hour=_bs[0], minute=_bs[1]),
                      id="brief_soir", jobstore="memory", replace_existing=True,
                      misfire_grace_time=1800)
        log.info("Brief du soir à %02dh%02d.", _bs[0], _bs[1])

    # Routines mail déléguées : règles déterministes de Tille, appliquées seules.
    from kaley import routines as _routines
    if _ga_hb.is_configured() and _routines.enabled():
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(_routines.run_and_notify, trigger=IntervalTrigger(minutes=30),
                      id="routines_mail", jobstore="memory", replace_existing=True,
                      misfire_grace_time=300)
        log.info("Routines mail déléguées toutes les 30 min.")

    # Rapport hebdomadaire : Kaley rend compte de sa semaine (dimanche soir).
    from kaley import rapport_hebdo
    rapport_hebdo.set_runtime(app.bot, bot.owner_chat_id)
    if rapport_hebdo.enabled():
        sched.add_job(rapport_hebdo.run_and_notify,
                      trigger=_Cron(day_of_week="sun", hour=rapport_hebdo.hour(), minute=0),
                      id="rapport_hebdo", jobstore="memory", replace_existing=True,
                      misfire_grace_time=3600)
        log.info("Rapport hebdo le dimanche %dh.", rapport_hebdo.hour())

    # Veille de la marque KaleyAI : à chaque échéance INPI, Kaley alerte par mail + appel.
    import os as _os_mv
    if _os_mv.environ.get("KALEY_MARQUE_VEILLE", "0").strip().lower() in ("1", "true", "yes", "on"):
        try:
            from kaley import marque_veille
        except ImportError:      # module absent de cette distribution : option sans effet
            marque_veille = None
        if marque_veille is not None:
            sched.add_job(marque_veille.run_and_notify, trigger=_Cron(hour=9, minute=0),
                          id="marque_veille", jobstore="memory", replace_existing=True,
                          misfire_grace_time=3600)
            log.info("Veille marque : vérification quotidienne 9h.")

    # Initiative proactive : Kaley décide d'elle-même quoi te dire d'utile (anti-spam).
    from kaley import initiative
    initiative.set_runtime(app.bot, bot.owner_chat_id)
    if _ga_hb.is_configured() and initiative.enabled():
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(initiative.run_and_notify, trigger=IntervalTrigger(minutes=30),
                      id="initiative", jobstore="memory", replace_existing=True,
                      misfire_grace_time=300)
        log.info("Initiative proactive (vérif 30 min, cadence adaptative).")

    # Cellule de crise (mode militaire) : suivi automatique tant qu'une crise
    # est ouverte (point de situation déterministe, coût 0). KALEY_CRISE=0 coupe.
    from kaley import crise as _crise
    _crise.set_runtime(app.bot, bot.owner_chat_id)
    if _crise.enabled():
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(_crise.suivi_job, trigger=IntervalTrigger(minutes=5),
                      id="crise_suivi", jobstore="memory", replace_existing=True,
                      misfire_grace_time=120)
        log.info("Cellule de crise armée (/crise) — suivi auto toutes les 5 min si ouverte.")


    # Client MCP : charge les serveurs d'outils externes configurés (mcp.json).
    from kaley.mcp_client import get_manager
    try:
        nmcp = await get_manager().start()
        if nmcp:
            log.info("MCP : %d outil(s) externe(s) chargé(s).", nmcp)
    except Exception as exc:  # noqa: BLE001
        log.warning("MCP : démarrage impossible (%s)", exc)

    # Moniteur de disponibilité : ping des MCP + sous-systèmes, historisé en
    # base (table health_checks) pour le tableau de bord santé (sante.py / /sante).
    import asyncio as _asyncio
    import os as _os
    from kaley import health
    health.set_runtime(sched)
    _health_min = int(_os.environ.get("KALEY_HEALTH_CHECK_MIN", "15"))
    if _health_min > 0:
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(health.run_and_store,
                      trigger=IntervalTrigger(minutes=_health_min),
                      id="health_check", jobstore="memory",
                      replace_existing=True, misfire_grace_time=120)
        _asyncio.create_task(health.run_and_store())   # 1er relevé immédiat
        log.info("Moniteur de disponibilité toutes les %d min.", _health_min)

    # Auto-test au démarrage : ~90 s après le boot, Kaley se teste et envoie
    # « ✅ tout est remonté » ou « ⚠️ X KO » (une fois par démarrage).
    from kaley import selftest
    if selftest.enabled():
        from datetime import datetime as _dt, timedelta as _td
        from apscheduler.triggers.date import DateTrigger as _Date
        sched.add_job(
            selftest.run_and_notify, args=(app.bot, bot.owner_chat_id),
            trigger=_Date(run_date=_dt.now() + _td(seconds=selftest.delay_seconds())),
            id="startup_selftest", jobstore="memory", replace_existing=True,
            misfire_grace_time=300,
        )
        log.info("Auto-test de démarrage planifié (+%ds).", selftest.delay_seconds())

    # Veilleur du jeton Google : prévient Tille avant/à l'expiration (~7 j en mode Test).
    from kaley import google_auth as _ga
    _ga.set_runtime(app.bot, bot.owner_chat_id)
    if _ga.is_configured():
        from apscheduler.triggers.interval import IntervalTrigger
        sched.add_job(_ga.watch_and_alert, trigger=IntervalTrigger(hours=12),
                      id="google_watch", jobstore="memory", replace_existing=True,
                      misfire_grace_time=300)
        _asyncio.create_task(_ga.watch_and_alert())   # vérif immédiate
        log.info("Veilleur jeton Google actif (toutes les 12 h).")

    from kaley import sandbox as _sandbox_mod
    log.info("Bac à sable d'exécution — %s", _sandbox_mod.describe())

    from kaley import llm_override as _ovr
    if _ovr.is_active():
        log.warning("⚠️ Switch LOCAL Ollama ACTIF (modèle %s) — /ollama off pour le cloud.",
                    _ovr.get()["model"])

    log.info("Kaley prête. %d outils | modèle défaut=%s | budget mois=%.0f$",
             len(registry.names()), config.model_default, config.budget.per_month)


async def on_post_shutdown(app: Application) -> None:
    """Arrêt propre : on retire la sentinelle pour ne pas crier au crash."""
    try:
        from kaley import runner
        await runner.stop()
    except Exception:  # pragma: no cover
        pass
    try:
        from kaley.mcp_client import get_manager
        await get_manager().stop()
    except Exception:  # pragma: no cover
        pass
    try:
        _sentinel().unlink(missing_ok=True)
    except Exception:  # pragma: no cover
        pass


def main() -> None:
    db = get_db()
    memory = get_memory()  # crée les fichiers si workspace vide
    llm = get_llm()
    agent = get_agent()
    guard = BudgetGuard(db, config.budget)

    log.info("Workspace : %s", config.workspace)
    log.info("LLM configuré : %s | Telegram configuré : %s",
             config.has_llm, config.has_telegram)
    _ = memory, llm, agent  # déjà câblés via les singletons

    if not config.has_telegram:
        print(
            "\n[!] TELEGRAM_BOT_TOKEN manquant.\n"
            "    Crée un bot via @BotFather, mets le token dans .env, puis relance.\n"
            "    En attendant, teste le cerveau hors-Telegram :\n"
            "        ./.venv/bin/python scripts/kaley_console.py\n"
        )
        return

    bot = KaleyBot(config, db, agent, guard)
    app = bot.build()
    app.bot_data["kaley_bot"] = bot
    app.post_init = on_post_init
    app.post_shutdown = on_post_shutdown

    if config.owner_chat_id is None:
        print(
            "\n[setup] TELEGRAM_OWNER_CHAT_ID vide.\n"
            "        Envoie /start à ton bot : il te donnera ton chat_id.\n"
            "        Copie-le dans .env puis relance pour verrouiller la whitelist.\n"
        )

    log.info("Démarrage du bot Telegram (polling)…")
    # bootstrap_retries=-1 : si Telegram est momentanément injoignable (blocage ISP,
    # coupure réseau), le bot RÉESSAIE indéfiniment au lieu d'ABANDONNER (défaut 0 →
    # tout le process meurt → crash-loop qui re-spawn les 15 MCP). Ici il attend
    # patiemment que Telegram revienne, scheduler + MCP + proactif restent vivants.
    app.run_polling(allowed_updates=["message", "callback_query"],  # callback_query = boutons Oui/Non
                    bootstrap_retries=-1)


if __name__ == "__main__":
    main()
