# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Horloge de Kaley — toujours le fuseau de TILLE (config.timezone), jamais celui
du serveur. À utiliser partout où une décision dépend de « quelle heure / quel
jour il est pour Tille » (initiative proactive, rappels, fenêtres horaires…)."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from kaley.config import config


def tz() -> "ZoneInfo | timezone":
    try:
        return ZoneInfo(config.timezone)
    except Exception:  # noqa: BLE001
        return timezone.utc


def now_local() -> datetime:
    """Maintenant, dans le fuseau de Tille (tz-aware)."""
    return datetime.now(tz())


def to_local(dt: datetime) -> datetime:
    """Convertit un datetime (aware) dans le fuseau de Tille."""
    return dt.astimezone(tz())
