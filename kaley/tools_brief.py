# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Brief consolidé du jour — née du REGISTRE D'AUTO-ÉVOLUTION (proposition #3 de Kaley).

Un seul outil qui agrège agenda Google + tâches Google + rappels actifs, au lieu
des 3 appels séquentiels que Kaley enchaînait à chaque « qu'est-ce qu'on a de
prévu ? ». Les 3 sources sont interrogées EN PARALLÈLE et chaque section dégrade
proprement (une panne Google ne prive pas Tille de ses rappels locaux).

Cycle gardé : proposé par Kaley → revu/codé par Claude → validé par Tille.
"""
from __future__ import annotations

import asyncio

from kaley.tools import tool


async def _section(label: str, coro) -> str:
    """Une source du brief : son échec devient une ligne d'erreur, jamais un crash."""
    try:
        body = await coro
    except Exception as exc:  # noqa: BLE001
        body = f"(indisponible : {type(exc).__name__})"
    return f"{label}\n{body}"


@tool(name="brief_jour",
      description="Vue CONSOLIDÉE du planning en UN SEUL appel : agenda Google + tâches "
                  "Google + rappels actifs (interrogés en parallèle). À utiliser dès que "
                  "Tille demande « qu'est-ce qu'on a de prévu / en cours ? » — au lieu "
                  "d'enchaîner agenda_google_lister, taches_google_lister et list_reminders.",
      parameters={"type": "object", "properties": {
          "max_evenements": {"type": "integer", "default": 10,
                             "description": "Nombre max d'événements d'agenda."}}})
async def brief_jour(max_evenements: int = 10) -> str:
    from kaley.reminders import list_reminders
    from kaley.tools_google import agenda_google_lister, taches_google_lister
    try:
        max_evenements = max(1, min(int(max_evenements), 25))
    except (TypeError, ValueError):
        max_evenements = 10
    parts = await asyncio.gather(
        _section("📅 Agenda :", agenda_google_lister(max=max_evenements)),
        _section("✅ Tâches Google :", taches_google_lister()),
        _section("⏰ Rappels actifs :", list_reminders()),
    )
    return "\n\n".join(parts)
