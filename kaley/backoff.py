# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Délai de réessai : backoff exponentiel + jitter.

Pattern réseau standard : le délai double à chaque tentative (plafonné), et un
aléa de ±25 % désynchronise les clients (évite que tous retentent en même
temps — l'« effet troupeau »).
"""
from __future__ import annotations

import random


def backoff_delay(attempt: int, base: float = 1.0, cap: float = 20.0) -> float:
    """Délai en secondes pour la tentative n° `attempt` (commence à 0)."""
    raw = min(base * (2 ** max(0, attempt)), cap)
    return raw * random.uniform(0.75, 1.25)   # jitter +/- 25 %
