# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils navigateur de Kaley (Selenium + Firefox).

À utiliser quand ``fetch_url`` (simple HTTP) ne suffit pas : pages dynamiques
en JavaScript, contenu chargé après coup. Plus lourd, donc en dernier recours.
"""
from __future__ import annotations

import asyncio

from kaley import browser, media
from kaley.tools import tool


@tool(
    name="browse_page",
    description="Ouvre une URL dans un VRAI navigateur (exécute le JavaScript) et "
                "renvoie le texte de la page. À utiliser seulement quand fetch_url "
                "donne une page vide ou incomplète (site dynamique). Plus lent.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "max_chars": {"type": "integer", "default": 4000},
        },
        "required": ["url"],
    },
)
async def browse_page(url: str, max_chars: int = 4000) -> str:
    from kaley.tools_web import _public_url
    ok, why = _public_url(url)          # anti-SSRF : pas d'IP interne / localhost / métadonnées cloud
    if not ok:
        return f"URL refusée : {why}"
    try:
        text = await asyncio.to_thread(browser.render_text, url, max_chars)
    except Exception as exc:  # noqa: BLE001
        return f"Navigation impossible ({type(exc).__name__}). Le site bloque peut-être les robots."
    return text or "(page sans texte lisible)"


@tool(
    name="screenshot_page",
    description="Capture une page web (rendu navigateur) et l'envoie à Tille. "
                "Utile pour lui montrer à quoi ressemble une page.",
    parameters={
        "type": "object",
        "properties": {"url": {"type": "string"}},
        "required": ["url"],
    },
)
async def screenshot_page(url: str) -> str:
    try:
        png = await asyncio.to_thread(browser.screenshot, url)
    except Exception as exc:  # noqa: BLE001
        return f"Capture impossible ({type(exc).__name__})."
    media.add_image(png)
    return "Capture envoyée à Tille."
