# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Routeur de modèle — décide si une requête mérite le modèle PUISSANT.

Par défaut Kaley répond avec le modèle économique (rapide, pas cher, fiable
depuis le fix de la fenêtre d'historique). Pour les tâches manifestement
complexes (analyse, code, rédaction longue, raisonnement), elle escalade
toute seule vers le modèle puissant (config.model_powerful).

Heuristique volontairement simple et locale (zéro appel LLM, zéro latence).
Désactivable : KALEY_AUTO_ROUTING=off → toujours le modèle par défaut.
"""
from __future__ import annotations

import os

# Indices de complexité : analyse, code, rédaction, raisonnement.
_KEYWORDS = (
    "analyse", "analyser", "compare", "comparer", "stratég", "raisonne",
    "raisonnement", "débogue", "débogue", "debug", "corrige le code",
    "écris un programme", "écris du code", "code-moi", "programme qui",
    "rédige", "dissert", "argumente", "démontre", "optimise", "audit",
    "refactor", "en profondeur", "approfondi", "explique en détail",
    "plan détaillé", "réfléchis bien", "complexe", "synthèse", "synthétise",
)
_LONG_THRESHOLD = 400          # caractères : requête longue/détaillée


def needs_powerful(text: str) -> bool:
    """True si la requête mérite le modèle puissant."""
    if os.environ.get("KALEY_AUTO_ROUTING", "on").strip().lower() == "off":
        return False
    t = text or ""
    if len(t) > _LONG_THRESHOLD:        # demande longue/détaillée
        return True
    if "```" in t:                      # contient du code
        return True
    low = t.lower()
    return any(k in low for k in _KEYWORDS)
