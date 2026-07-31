# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Kaley convoque une ÉQUIPE de sous-agents (multi-agent, façon Claude Code).

Pour une demande qui se décompose en plusieurs parties INDÉPENDANTES (rechercher
A, B et C ; comparer X/Y/Z ; traiter plusieurs dossiers), Kaley peut lancer
plusieurs sous-agents EN PARALLÈLE, chacun travaillant sa sous-tâche avec accès
aux outils, puis synthétiser leurs résultats en une seule réponse.

Garde-fous :
- chaque sous-agent tourne en ``persist=False`` + ``history_limit=0`` -> il ne
  voit PAS la conversation et n'écrit RIEN dans le fil (zéro pollution mémoire) ;
- il hérite des protections normales (sandbox, confirmation mail, mode lecture)
  car tout passe par ``registry.dispatch`` ;
- anti-récursion : un sous-agent ne peut pas en convoquer d'autres (contextvar) ;
- plafonds : au plus MAX_AGENTS sous-agents, CONCURRENCY en parallèle ; le
  garde-fou budgétaire s'applique à chaque appel.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging

from kaley.tools import tool

log = logging.getLogger("kaley.agents")

MAX_AGENTS = 5
CONCURRENCY = 3

# Profondeur de convocation : 0 = agent principal, >0 = déjà dans un sous-agent.
_depth: contextvars.ContextVar[int] = contextvars.ContextVar("kaley_agent_depth", default=0)


def _build_agent():
    from kaley.agent import Agent
    from kaley.config import config
    from kaley.db import get_db
    from kaley.llm import get_llm
    from kaley.memory import get_memory
    return Agent(config, get_db(), get_memory(), get_llm())


def _normalize(taches) -> list[str]:
    if isinstance(taches, str):
        s = taches.strip()
        if s.startswith("["):
            try:
                taches = json.loads(s)
            except json.JSONDecodeError:
                taches = [s]
        else:
            taches = [s]
    out = []
    for t in (taches or []):
        t = str(t).strip()
        if t:
            out.append(t)
    return out[:MAX_AGENTS]


def _rec_start(batch: str, tache: str) -> int | None:
    """Trace le démarrage d'un sous-agent (visible sur le dashboard). Best-effort."""
    try:
        from kaley.db import get_db, now_iso
        from kaley import activity
        cur = get_db().execute(
            "INSERT INTO agent_runs(started_at, status, batch, task, source) "
            "VALUES (?, 'running', ?, ?, ?)",
            (now_iso(), batch, tache[:200], activity.source()))
        return cur.lastrowid
    except Exception:  # noqa: BLE001
        return None


def _rec_end(run_id: int | None, status: str, result: str) -> None:
    if run_id is None:
        return
    try:
        from kaley.db import get_db, now_iso
        get_db().execute(
            "UPDATE agent_runs SET status=?, finished_at=?, result=? WHERE id=?",
            (status, now_iso(), (result or "")[:200], run_id))
    except Exception:  # noqa: BLE001
        pass


def _new_batch() -> str:
    """Nouvel id de lot (timestamp ISO) + entretien best-effort de la table :
    purge des runs terminés de plus de 6 h et marque 'failed' les runs 'running'
    bloqués depuis > 15 min (process interrompu). Seuils calculés en Python pour
    rester au même format que now_iso() (le 'T'/offset casse la comparaison SQLite)."""
    from datetime import datetime, timedelta, timezone
    from kaley.db import get_db, now_iso
    ts = now_iso()
    try:
        db = get_db()
        old = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
        db.execute("DELETE FROM agent_runs WHERE status!='running' AND finished_at < ?", (old,))
        stale = (datetime.now(timezone.utc) - timedelta(minutes=15)).isoformat()
        db.execute("UPDATE agent_runs SET status='failed', finished_at=?, result='(interrompu)' "
                   "WHERE status='running' AND started_at < ?", (ts, stale))
    except Exception:  # noqa: BLE001
        pass
    return ts


async def _run_one(idx: int, tache: str, sem: asyncio.Semaphore, batch: str = "") -> str:
    async with sem:
        run_id = _rec_start(batch, tache)
        try:
            agent = _build_agent()
            # Sous-agent ISOLÉ : pas d'historique, rien de persisté.
            out = await agent.respond(tache, persist=False, history_limit=0, use_tools=True)
            _rec_end(run_id, "done", out)
            return out
        except Exception as exc:  # noqa: BLE001
            log.warning("Sous-agent %d a échoué : %s", idx + 1, exc)
            _rec_end(run_id, "failed", f"échec: {exc}")
            return f"(le sous-agent {idx + 1} a échoué : {exc})"


async def _synthesize(taches: list[str], results: list[str]) -> str:
    from kaley.llm import get_llm, LLMError
    bloc = "\n\n".join(
        f"### Sous-tâche {i + 1} : {t}\nRésultat :\n{r}"
        for i, (t, r) in enumerate(zip(taches, results))
    )
    msgs = [
        {"role": "system", "content":
            "Tu fusionnes les résultats de plusieurs agents en UNE réponse unique, "
            "cohérente, complète et sans répétition, pour Tille. Garde l'essentiel, "
            "signale les contradictions éventuelles. Pas de bavardage."},
        {"role": "user", "content":
            "Une demande a été découpée en sous-tâches traitées en parallèle. "
            "Voici leurs résultats :\n\n" + bloc + "\n\nFais-en une synthèse claire."},
    ]
    try:
        res = await get_llm().chat(msgs, max_tokens=1200, temperature=0.4, use_cache=False)
        return (res.text or "").strip() or bloc
    except LLMError:
        return bloc


@tool(
    name="convoquer_agents",
    description="Convoque une ÉQUIPE de sous-agents qui travaillent EN PARALLÈLE, "
                "chacun sur une sous-tâche indépendante, puis synthétise leurs "
                "réponses. À utiliser quand la demande se décompose en plusieurs "
                "parties autonomes (ex. rechercher/analyser/comparer plusieurs "
                "sujets, traiter plusieurs dossiers d'un coup). Chaque sous-tâche "
                "doit être une instruction COMPLÈTE et AUTONOME (le sous-agent ne "
                "voit pas la conversation). Pour une seule tâche simple, réponds "
                "toi-même au lieu de convoquer.",
    parameters={
        "type": "object",
        "properties": {
            "taches": {
                "type": "array",
                "items": {"type": "string"},
                "description": "2 à 5 sous-tâches INDÉPENDANTES, chacune formulée "
                               "comme une instruction complète et autonome.",
            },
            "synthese": {
                "type": "boolean",
                "description": "Fusionner les résultats en une réponse unique (défaut: true).",
            },
        },
        "required": ["taches"],
    },
)
async def convoquer_agents(taches, synthese: bool = True) -> str:
    if _depth.get() > 0:
        return ("Refusé : un sous-agent ne peut pas en convoquer d'autres "
                "(protection anti-récursion).")
    taches = _normalize(taches)
    if not taches:
        return "Aucune sous-tâche exploitable fournie."
    batch = _new_batch()
    if len(taches) == 1:
        # Pas besoin d'une équipe pour une seule tâche : on la traite directement.
        token = _depth.set(_depth.get() + 1)
        try:
            sem = asyncio.Semaphore(CONCURRENCY)
            return (await _run_one(0, taches[0], sem, batch))
        finally:
            _depth.reset(token)

    log.info("Convocation de %d sous-agents (parallélisme %d).", len(taches), CONCURRENCY)
    token = _depth.set(_depth.get() + 1)
    try:
        sem = asyncio.Semaphore(CONCURRENCY)
        results = await asyncio.gather(*[_run_one(i, t, sem, batch) for i, t in enumerate(taches)])
    finally:
        _depth.reset(token)

    if synthese:
        return await _synthesize(taches, results)
    return "\n\n".join(
        f"🔹 Agent {i + 1} — {t[:60]}\n{r}"
        for i, (t, r) in enumerate(zip(taches, results))
    )
