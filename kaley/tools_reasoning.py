# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outil de raisonnement approfondi — modèle « thinking » à la demande.

Pour les problèmes complexes (analyse, calcul, décision, plan, code difficile),
Kaley bascule sur un modèle de raisonnement puissant (par défaut
qwen3-235b-a22b-thinking, ~0.10$/M) qui réfléchit étape par étape. Option
`avec_recherche` : il s'appuie d'abord sur une recherche web (Tavily).
"""
from __future__ import annotations

import os

from kaley.tools import tool

_DEFAULT = "qwen/qwen3-235b-a22b-thinking-2507"

_SYS = (
    "Tu es en mode RAISONNEMENT APPROFONDI. Décompose le problème, raisonne "
    "rigoureusement étape par étape, vérifie ton raisonnement, puis donne une "
    "réponse claire, structurée et exacte. Pas de bavardage ni de flagornerie."
)


@tool(
    name="reflexion_approfondie",
    description="Pour un problème COMPLEXE (analyse difficile, calcul, décision "
                "importante, planification, code ardu, comparaison fine) : confie-le "
                "à un modèle de raisonnement puissant qui réfléchit étape par étape. "
                "Mets avec_recherche=true pour qu'il s'appuie d'abord sur une "
                "recherche web (sujets factuels/actualité). À réserver aux questions "
                "qui le méritent (ça coûte un peu plus que ta réponse normale).",
    parameters={
        "type": "object",
        "properties": {
            "question": {"type": "string",
                         "description": "Le problème à résoudre, formulé en détail."},
            "avec_recherche": {"type": "boolean",
                               "description": "Recherche web préalable (def. false)."},
        },
        "required": ["question"],
    },
)
async def reflexion_approfondie(question: str, avec_recherche: bool = False) -> str:
    from kaley.llm import BudgetExceeded, CircuitOpen, LLMError, get_llm

    contexte = ""
    if avec_recherche:
        from kaley.tools import registry
        try:
            contexte = await registry.dispatch(
                "web_search", {"query": question, "max_results": 5})
        except Exception:  # noqa: BLE001
            contexte = ""

    user = question if not contexte else f"{question}\n\n--- Recherche web ---\n{contexte}"
    from kaley.config import config
    model = config.model_reasoning or _DEFAULT
    try:
        res = await get_llm().chat(
            [{"role": "system", "content": _SYS},
             {"role": "user", "content": user}],
            model_override=model, max_tokens=6000, temperature=0.2, use_cache=False,
        )
    except (BudgetExceeded, CircuitOpen, LLMError) as exc:
        return f"Réflexion approfondie impossible : {exc}"
    return (res.text or "").strip() or "(le modèle de raisonnement n'a rien renvoyé)"
