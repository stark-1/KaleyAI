# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Planificateur de Kaley — APScheduler + SQLAlchemyJobStore (persistant).

Phase 1 : brief matinal 7h (heure locale configurée). Les jobs survivent aux
redémarrages grâce au jobstore SQLite. Rappels ponctuels/cron/intervalle
viendront s'ajouter ici en Phase 2.
"""
from __future__ import annotations

import logging
from zoneinfo import ZoneInfo

from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from kaley.config import Config

log = logging.getLogger("kaley.scheduler")


def build_scheduler(cfg: Config) -> AsyncIOScheduler:
    # 'default' = persistant (rappels ponctuels Phase 2, survivent au reboot).
    # 'memory'  = volatile (jobs récurrents recréés à chaque démarrage, comme
    #             le brief : pas besoin de pickler une closure).
    tz = ZoneInfo(cfg.timezone)
    sched = AsyncIOScheduler(
        jobstores={
            "default": SQLAlchemyJobStore(url=f"sqlite:///{cfg.workspace / 'jobs.sqlite'}"),
            "memory": MemoryJobStore(),
        },
        timezone=tz,
    )
    return sched


def schedule_morning_brief(sched: AsyncIOScheduler, cfg: Config, brief_coro) -> None:
    tz = ZoneInfo(cfg.timezone)
    sched.add_job(
        brief_coro,
        trigger=CronTrigger(hour=cfg.brief_hour, minute=0, timezone=tz),
        id="morning_brief",
        jobstore="memory",          # volatile -> pas de sérialisation
        replace_existing=True,
        misfire_grace_time=3600,
    )
    log.info("Brief matinal programmé à %dh (%s)", cfg.brief_hour, cfg.timezone)
