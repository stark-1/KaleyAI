# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP de démo (pour tester le client de Kaley).

Expose deux outils triviaux via stdio. Sert d'exemple : on peut remplacer par
n'importe quel vrai serveur MCP (filesystem, base de données, API…).
"""
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("demo")


@mcp.tool()
def add(a: int, b: int) -> int:
    """Additionne deux nombres."""
    return a + b


@mcp.tool()
def shout(text: str) -> str:
    """Renvoie le texte en majuscules."""
    return text.upper()


if __name__ == "__main__":
    mcp.run()
