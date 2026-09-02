# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Switch d'urgence manuel : bascule le cerveau LLM vers un Ollama local.

INACTIF par défaut. Activé à la main (commande Telegram /ollama on <modèle>).
Quand actif, TOUS les appels texte de l'agent passent par Ollama (endpoint
OpenAI-compatible) avec le modèle choisi — en contournant OpenRouter, le budget
et le circuit-breaker (local = gratuit). L'état est persisté dans le workspace,
donc il survit à un redémarrage (utile en cas de panne prolongée d'OpenRouter).

La voix (STT/TTS) et la génération d'images restent en cloud : Ollama ne les
fait pas. C'est un secours pour le raisonnement texte uniquement.

Endpoint configurable : KALEY_OLLAMA_URL (def. http://localhost:11434/v1/chat/completions),
ce qui permet aussi de pointer un Ollama distant (ex. via Tailscale) plus tard.
"""
from __future__ import annotations

import json
import os

from kaley.config import config

DEFAULT_URL = os.environ.get(
    "KALEY_OLLAMA_URL", "http://localhost:11434/v1/chat/completions"
)
_PATH = config.workspace / "llm_override.json"


def get() -> dict:
    try:
        d = json.loads(_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        d = {}
    return {
        "active": bool(d.get("active")),
        "model": d.get("model", ""),
        "url": d.get("url") or DEFAULT_URL,
    }


def is_active() -> bool:
    return get()["active"]


def _save(d: dict) -> dict:
    _PATH.write_text(json.dumps(d), encoding="utf-8")
    return d


def activate(model: str, url: str | None = None) -> dict:
    return _save({"active": True, "model": model, "url": url or DEFAULT_URL})


def deactivate() -> dict:
    d = get()
    d["active"] = False
    return _save(d)


async def probe(timeout: float = 3.0) -> tuple[bool, list[str]]:
    """Ping Ollama et liste les modèles installés. (False, []) si injoignable."""
    import httpx
    base = (get()["url"]).split("/v1/")[0]
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            r = await c.get(base + "/api/tags")
            r.raise_for_status()
            return True, [m.get("name", "?") for m in r.json().get("models", [])]
    except Exception:  # noqa: BLE001
        return False, []
