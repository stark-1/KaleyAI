# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Exécuteur de tâches autonome de Kaley.

Boucle de fond qui draine la table ``tasks`` : urgent d'abord, max 2-3 en
parallèle (asyncio + sémaphore). Chaque tâche est exécutée par l'agent (donc
avec ses outils), puis le résultat est notifié à Tille. Reprise après arrêt
gérée au démarrage (les ``in_progress`` repassent en ``pending``).

Outil ``schedule_task`` : permet à Kaley de mettre un travail en file pour le
faire « en fond » pendant qu'elle continue à discuter.
"""
from __future__ import annotations

import asyncio
import logging

from kaley.config import config
from kaley.tools import tool

log = logging.getLogger("kaley.runner")

_bot = None
_owner_chat_id = None


class TaskRunner:
    def __init__(self, max_parallel: int = 2, poll_sec: float = 3.0):
        self.sem = asyncio.Semaphore(max_parallel)
        self.poll_sec = poll_sec
        self._active: set[int] = set()
        self._stop = False

    async def loop(self) -> None:
        log.info("Exécuteur de tâches démarré (max %d en parallèle).", self.sem._value)
        while not self._stop:
            try:
                await self._tick()
            except Exception as exc:  # noqa: BLE001
                log.warning("Boucle exécuteur : %s", exc)
            await asyncio.sleep(self.poll_sec)

    async def _tick(self) -> None:
        from kaley.db import get_db
        db = get_db()
        pending = [t for t in db.pending_tasks()
                   if t["status"] == "pending" and t["id"] not in self._active]
        for t in pending:
            self._active.add(t["id"])
            asyncio.create_task(self._run(dict(t)))

    async def _run(self, t: dict) -> None:
        from kaley import activity as _a; _a.set_source("tâche")
        from kaley.agent import get_agent
        from kaley.db import get_db
        db = get_db()
        tid = t["id"]
        # finally EXTERNE : l'ID est TOUJOURS libéré, même si update_task(in_progress)
        # ou l'acquisition du sémaphore échoue (sinon tâche orpheline bloquée à vie).
        try:
            async with self.sem:
                db.update_task(tid, status="in_progress")
                instructions = t.get("payload") or t.get("title") or ""
                urgent = t.get("level") == "urgent"
                try:
                    result = await get_agent().respond(
                        f"[Tâche de fond] {instructions}",
                        task_id=tid, urgent=urgent, persist=False,
                        budget_as_error=True,
                    )
                    db.update_task(tid, status="completed", result=result)
                    await self._flush_media()
                    if not await self._projet_hook(tid, result, ok=True):
                        await self._notify(f"✅ Tâche #{tid} terminée — {t.get('title','')}\n\n{result}")
                except Exception as exc:  # noqa: BLE001
                    from kaley.llm import BudgetExceeded
                    motif = ("budget épuisé — j'attends que le plafond se libère"
                             if isinstance(exc, BudgetExceeded) else str(exc))
                    db.update_task(tid, status="failed", result=motif)
                    await self._flush_media()   # les fichiers déjà produits ne meurent pas avec l'échec
                    if not await self._projet_hook(tid, motif, ok=False):
                        await self._notify(f"❌ Tâche #{tid} échouée — {motif}")
        finally:
            self._active.discard(tid)

    async def _flush_media(self) -> None:
        """Envoie les images/documents produits par la tâche (revue 16/08 : la
        ContextVar de l'outbox meurt avec la tâche — un PDF d'étape était PERDU,
        jamais envoyé sur Telegram)."""
        if _bot is None or _owner_chat_id is None:
            return
        try:
            from kaley import media
            for img in media.drain():
                await _bot.send_photo(_owner_chat_id, photo=img)
            for fn, fd in media.drain_documents():
                await _bot.send_document(_owner_chat_id, document=fd, filename=fn)
        except Exception as exc:  # noqa: BLE001
            log.warning("envoi média de tâche impossible : %s", exc)

    async def _projet_hook(self, tid: int, result: str, ok: bool) -> bool:
        """Si la tâche était une ÉTAPE DE PROJET : le mode projet gère la suite
        (marquer fait/bloqué, ENCHAÎNER sur l'étape suivante, notifier). Renvoie
        True dans ce cas — le runner n'envoie pas sa notification générique."""
        try:
            from kaley import projets
            return await projets.on_task_done(tid, result, ok, notify=self._notify)
        except Exception as exc:  # noqa: BLE001 — le hook ne casse jamais le runner
            log.warning("hook projet KO : %s", exc)
            return False

    async def _notify(self, text: str) -> None:
        if _bot is None or _owner_chat_id is None:
            return
        try:
            # push() envoie ET trace dans la session : le résultat d'une tâche de
            # fond reste dans l'historique -> Kaley peut y revenir sans se contredire.
            from kaley import notify
            await notify.push(_bot, _owner_chat_id, text)
        except Exception as exc:  # pragma: no cover
            log.warning("Notif tâche impossible : %s", exc)


_runner: TaskRunner | None = None
_task = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot = bot
    _owner_chat_id = owner_chat_id


def start(max_parallel: int = 2) -> TaskRunner:
    global _runner, _task
    if _runner is None:
        _runner = TaskRunner(max_parallel=max_parallel)
        _task = asyncio.create_task(_runner.loop())
    return _runner


async def stop() -> None:
    global _task
    if _runner is not None:
        _runner._stop = True
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except (asyncio.CancelledError, Exception):
            pass
        _task = None


@tool(
    name="schedule_task",
    description="Met un travail en file pour l'exécuter en arrière-plan (pendant que "
                "tu continues à parler avec Tille). Utile pour une tâche longue ou "
                "différée. Tille recevra le résultat.",
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Titre court de la tâche."},
            "instructions": {"type": "string", "description": "Ce qu'il faut faire, en détail."},
            "urgent": {"type": "boolean", "default": False},
        },
        "required": ["title", "instructions"],
    },
)
async def schedule_task(title: str, instructions: str, urgent: bool = False) -> str:
    from kaley.db import get_db
    tid = get_db().add_task(title, level="urgent" if urgent else "normal", payload=instructions)
    return f"Tâche #{tid} mise en file ({'urgente' if urgent else 'normale'}). Je m'en occupe en fond."
