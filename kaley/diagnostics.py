# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Diagnostic des sous-systèmes de Kaley.

Vérifie réellement ce qui peut l'être (email/agenda Google, LLM, vocal) et signale
l'état du reste (recherche web, budget, planificateur, rappels). Utilisé par
la commande Telegram /diag et par la console.
"""
from __future__ import annotations

import asyncio
import os

from kaley.config import config


async def _check_email() -> tuple[str, bool, str]:
    # Email = compte Google de Kaley (Zoho désactivé).
    from kaley import google_auth
    if not google_auth.is_configured():
        return ("Email (Google)", False, "Google non connecté — /google reauth")
    try:
        addr = await asyncio.to_thread(google_auth.account_email)
        return ("Email (Google)", addr != "?", f"{addr} OK")
    except Exception as exc:  # noqa: BLE001
        return ("Email (Google)", False, str(exc)[:80])


async def _check_llm() -> tuple[str, bool, str]:
    if not config.has_llm:
        return ("LLM", False, "clé OPENROUTER_API_KEY absente")
    from kaley.llm import get_llm, LLMError
    llm = get_llm()
    try:
        r = await llm.chat([{"role": "user", "content": "ping"}],
                           max_tokens=1, use_cache=False, max_retries=1)
        return ("LLM (OpenRouter)", True, f"{r.model} OK")
    except LLMError as exc:
        return ("LLM (OpenRouter)", False, str(exc)[:80])


async def _check_voice() -> tuple[str, bool, str]:
    from kaley.voice import has_voice, synthesize
    if not has_voice():
        return ("Vocal (OpenRouter)", False, "OpenRouter non configuré")
    audio = await synthesize("ok")  # mini-ping TTS reel
    return ("Vocal (OpenRouter)", bool(audio), "STT+TTS OK" if audio else "TTS injoignable")


def _check_web() -> tuple[str, bool, str]:
    has = bool(os.environ.get("TAVILY_API_KEY", "").strip())
    return ("Recherche web (Tavily)", has, "clé présente" if has else "clé TAVILY_API_KEY absente")


def _check_image() -> tuple[str, bool, str]:
    return ("Génération image", config.has_llm, config.model_image)


def _check_budget() -> tuple[str, bool, str]:
    from kaley.budget import BudgetGuard
    from kaley.db import get_db
    g = BudgetGuard(get_db(), config.budget)
    s = g.summary()
    ok = s["month"] < config.budget.per_month
    return ("Budget", ok, f"{s['month']:.3f}/{s['limit_month']:.0f}$ mois ({s['pct_month']:.0f}%)")


def _check_reminders() -> tuple[str, bool, str]:
    from kaley.db import get_db
    n = get_db().query_one("SELECT COUNT(*) c FROM reminders WHERE status='active'")["c"]
    return ("Rappels", True, f"{n} actif(s)")


def _check_scheduler(scheduler) -> tuple[str, bool, str]:
    if scheduler is None:
        return ("Planificateur", False, "non démarré")
    jobs = scheduler.get_jobs()
    return ("Planificateur", True, f"{len(jobs)} job(s)")


async def gather_results(scheduler=None) -> list[tuple[str, str, bool, str]]:
    """Lance tous les checks sous-systèmes et renvoie, pour chacun,
    (clé_stable, nom_affiché, ok, détail). La clé stable sert de connecteur
    dans l'historique de santé (insensible aux variations du détail)."""
    # Checks I/O en parallèle.
    email, llm, voice = await asyncio.gather(_check_email(), _check_llm(), _check_voice())
    pairs = [
        ("llm", llm),
        ("email", email),
        ("vocal", voice),
        ("web", _check_web()),
        ("image", _check_image()),
        ("rappels", _check_reminders()),
        ("planificateur", _check_scheduler(scheduler)),
        ("budget", _check_budget()),
    ]
    return [(key, name, ok, detail) for key, (name, ok, detail) in pairs]


async def run_diagnostics(scheduler=None) -> str:
    results = await gather_results(scheduler)
    lines = ["🩺 Diagnostic Kaley\n"]
    for _key, name, ok, detail in results:
        lines.append(f"{'✅' if ok else '❌'} {name} — {detail}")
    return "\n".join(lines)
