# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Moniteur de disponibilité de Kaley.

À chaque cycle (planifié par le heartbeat, def. 15 min), on teste l'état de
chaque connecteur et on l'enregistre dans la table ``health_checks`` :

  - les 16 serveurs MCP, pingés individuellement via ``list_tools()`` + latence ;
  - les 8 sous-systèmes de ``diagnostics`` (LLM, Email, Vocal, Web, Image,
    Rappels, Planificateur, Budget).

Le bot écrit ; le tableau de bord CLI (``sante.py``) et la commande Telegram
``/sante`` lisent. Les deux passent par SQLite, donc fonctionnent même depuis
un autre process.
"""
from __future__ import annotations

import asyncio
import logging
from time import perf_counter

log = logging.getLogger("kaley.health")

CATEGORY_MCP = "mcp"
CATEGORY_SYS = "systeme"
PING_TIMEOUT = 8          # secondes par ping MCP
RETENTION_DAYS = 35       # on garde ~5 semaines d'historique

_scheduler = None


def set_runtime(scheduler) -> None:
    """Mémorise le scheduler (pour le check 'Planificateur')."""
    global _scheduler
    _scheduler = scheduler


async def _ping_mcp_one(name: str, session) -> tuple[str, bool, int | None, str]:
    t0 = perf_counter()
    try:
        await asyncio.wait_for(session.list_tools(), timeout=PING_TIMEOUT)
        ms = int((perf_counter() - t0) * 1000)
        return (name, True, ms, f"{ms} ms")
    except asyncio.TimeoutError:
        return (name, False, int(PING_TIMEOUT * 1000), f"timeout > {PING_TIMEOUT}s")
    except Exception as exc:  # noqa: BLE001
        ms = int((perf_counter() - t0) * 1000)
        return (name, False, ms, (str(exc)[:80] or type(exc).__name__))


async def _ping_mcp() -> list[tuple[str, bool, int | None, str]]:
    """Ping de chaque serveur MCP. Les serveurs configurés mais non connectés
    (échec au démarrage) sont remontés en KO."""
    from kaley.mcp_client import get_manager
    mgr = get_manager()
    live = dict(mgr.sessions)
    configured = list(mgr.load_servers().keys())

    results = await asyncio.gather(
        *(_ping_mcp_one(name, sess) for name, sess in live.items())
    ) if live else []
    results = list(results)

    for name in configured:
        if name not in live:
            results.append((name, False, None, "non connecté (échec au démarrage)"))
    return results


async def run_and_store() -> None:
    """Un cycle complet de health-check : teste tout, persiste, purge l'ancien."""
    from datetime import datetime, timedelta, timezone
    from kaley.db import get_db
    db = get_db()

    # 1) sous-systèmes (diagnostics) — clés stables
    try:
        from kaley.diagnostics import gather_results
        sys_results = await gather_results(_scheduler)
    except Exception as exc:  # noqa: BLE001
        log.warning("Health : diagnostics sous-systèmes en échec (%s)", exc)
        sys_results = []
    for key, _name, ok, detail in sys_results:
        db.record_health(CATEGORY_SYS, key, ok, None, (detail or "")[:200])

    # 2) serveurs MCP
    try:
        mcp_results = await _ping_mcp()
    except Exception as exc:  # noqa: BLE001
        log.warning("Health : ping MCP en échec (%s)", exc)
        mcp_results = []
    for name, ok, ms, detail in mcp_results:
        db.record_health(CATEGORY_MCP, name, ok, ms, (detail or "")[:200])

    # 3) rétention
    before = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
    try:
        db.health_purge(before)
    except Exception:  # noqa: BLE001
        pass
    # Ledger d'alertes/acquittements : au-delà de 400 j (> plus grande fenêtre de dédup).
    try:
        db.alerts_purge((datetime.now(timezone.utc) - timedelta(days=400)).isoformat())
    except Exception:  # noqa: BLE001
        pass
    # Bus d'activité (dashboard temps réel) : on ne garde que 2 jours.
    try:
        db.execute("DELETE FROM activity_log WHERE ts < ?",
                   ((datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),))
    except Exception:  # noqa: BLE001
        pass

    n_ko = sum(1 for r in sys_results if not r[2]) + sum(1 for r in mcp_results if not r[1])
    total = len(sys_results) + len(mcp_results)
    if n_ko:   # on ne loggue QUE les problèmes (sinon spam toutes les 15 min)
        kos = [r[0] for r in sys_results if not r[2]] + [r[0] for r in mcp_results if not r[1]]
        log.warning("Health-check : %d/%d connecteur(s) KO : %s", n_ko, total, ", ".join(kos))
    else:
        log.debug("Health-check : %d connecteurs OK.", total)
