# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Auto-test au démarrage — « je me vérifie et je te dis si je vais bien ».

~90 s après chaque (re)démarrage du cerveau, Kaley se teste elle-même
(sous-systèmes via ``diagnostics`` + les serveurs MCP via ``health``) et envoie
UN message Telegram :

  ✅ « je suis remontée, tout est vert (N connecteurs) »  — bref, une ligne ;
  ⚠️  « X est KO »                                        — détaillé.

Un seul envoi par démarrage (pas un moniteur — le moniteur périodique existe
déjà). Kill-switch : ``KALEY_SELFTEST=0``. Le délai (def. 90 s) laisse le temps
aux MCP et au funnel de finir de monter avant de juger.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger("kaley.selftest")


def enabled() -> bool:
    return os.environ.get("KALEY_SELFTEST", "1").strip() != "0"


def delay_seconds() -> int:
    try:
        return max(10, int(os.environ.get("KALEY_SELFTEST_DELAY", "90")))
    except ValueError:
        return 90


async def collect() -> tuple[list[str], int]:
    """Teste tout (réutilise health/diagnostics). → (liste des KO, total testé)."""
    from kaley import health
    from kaley.diagnostics import gather_results

    kos: list[str] = []
    total = 0
    try:
        for _key, name, ok, detail in await gather_results(health._scheduler):
            total += 1
            if not ok:
                kos.append(f"{name} ({(detail or '?')[:60]})")
    except Exception as exc:  # noqa: BLE001
        kos.append(f"diagnostics ({type(exc).__name__})")
    try:
        for name, ok, _ms, detail in await health._ping_mcp():
            total += 1
            if not ok:
                kos.append(f"MCP {name} ({(detail or '?')[:60]})")
    except Exception as exc:  # noqa: BLE001
        kos.append(f"MCP ({type(exc).__name__})")
    return kos, total


def compose(kos: list[str], total: int) -> str:
    """Le message envoyé à Tille. Court si tout va bien, précis sinon."""
    if not kos:
        return f"✅ Redémarrage vérifié : tout est remonté ({total} connecteurs OK)."
    lines = "\n".join(f"  • {k}" for k in kos[:10])
    more = f"\n  … +{len(kos) - 10} autres" if len(kos) > 10 else ""
    return (f"⚠️ Redémarrage : {len(kos)}/{total} connecteur(s) KO :\n{lines}{more}\n"
            f"Le reste est opérationnel. (/sante pour le détail)")


async def run_and_notify(tg_bot, owner_chat_id) -> None:
    """Le job one-shot planifié après le boot."""
    if not enabled():
        return
    try:
        kos, total = await collect()
        text = compose(kos, total)
        (log.warning if kos else log.info)("Auto-test démarrage : %s",
                                           text.replace("\n", " | "))
        if owner_chat_id is not None:
            await tg_bot.send_message(owner_chat_id, text)
    except Exception:  # noqa: BLE001 — l'auto-test ne doit jamais gêner le boot
        log.exception("Auto-test démarrage : échec d'exécution")
