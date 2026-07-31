# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP ntfy — notifications push sur le téléphone de Tille.

ntfy.sh est gratuit, sans compte : Tille installe l'app ntfy, s'abonne à un
« topic » (nom secret), et Kaley publie dessus. Le topic vient de la variable
d'environnement KALEY_NTFY_TOPIC.
"""
import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ntfy")
SERVER = os.environ.get("KALEY_NTFY_SERVER", "https://ntfy.sh")
TOPIC = os.environ.get("KALEY_NTFY_TOPIC", "")


@mcp.tool()
def notifier(message: str, titre: str = "Kaley", priorite: str = "default") -> str:
    """Envoie une notification push sur le téléphone de Tille (via ntfy).
    priorite : min, low, default, high, urgent."""
    if not TOPIC:
        return ("ntfy non configuré : définis KALEY_NTFY_TOPIC dans .env et abonne-toi "
                "à ce topic dans l'app ntfy.")
    try:
        r = httpx.post(f"{SERVER}/{TOPIC}", data=message.encode("utf-8"),
                       headers={"Title": titre, "Priority": priorite}, timeout=15)
        r.raise_for_status()
    except httpx.HTTPError as e:
        return f"Notification échouée : {e}"
    return "Notification envoyée sur le téléphone de Tille ✅."


if __name__ == "__main__":
    mcp.run()
