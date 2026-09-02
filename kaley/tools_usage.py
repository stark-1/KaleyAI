# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outil de suivi de consommation — crédits OpenRouter + budget interne du mois."""
from __future__ import annotations

from kaley.tools import tool


def _ms():
    from kaley.budget import _month_start_iso
    return _month_start_iso()


@tool(
    name="conso_openrouter",
    description="Donne l'état de la consommation : crédits OpenRouter (dépensé / "
                "restant) et budget interne du mois. À utiliser quand Tille demande "
                "où en est le budget, la conso, les crédits ou les dépenses.",
    parameters={"type": "object", "properties": {}},
)
async def conso_openrouter() -> str:
    import httpx
    from kaley.config import config
    from kaley.db import get_db

    lines = []
    # 1) Crédits réels chez OpenRouter (source de vérité).
    if config.has_llm:
        h = {"Authorization": f"Bearer {config.openrouter_api_key}"}
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                cr = (await c.get("https://openrouter.ai/api/v1/credits",
                                  headers=h)).json().get("data", {})
            total = float(cr.get("total_credits") or 0)
            used = float(cr.get("total_usage") or 0)
            lines.append(
                f"OpenRouter : {used:.2f}$ utilisés sur {total:.2f}$ crédités "
                f"→ il reste {total - used:.2f}$.")
        except Exception as e:  # noqa: BLE001
            lines.append(f"OpenRouter : conso indisponible ({type(e).__name__}).")
    else:
        lines.append("OpenRouter : pas de clé configurée.")

    # 2) Suivi interne du mois (alimente le garde-fou budget).
    row = get_db().query_one(
        "SELECT COALESCE(SUM(cost_usd),0) s FROM costs "
        "WHERE ts >= ?", (_ms(),))
    lines.append(
        f"Ce mois (suivi interne) : {row['s']:.2f}$ / plafond "
        f"{config.budget.per_month:.0f}$.")
    return "\n".join(lines)
