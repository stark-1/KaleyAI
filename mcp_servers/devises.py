# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP devises — taux de change via Frankfurter (gratuit, sans clé)."""
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("devises", log_level="WARNING")
API = "https://api.frankfurter.dev/v1/latest"


@mcp.tool()
def convertir(montant: float = 1.0, de: str = "EUR", vers: str = "USD") -> str:
    """Convertit un montant d'une devise à une autre (codes ISO : EUR, USD, GBP...)."""
    de, vers = de.strip().upper(), vers.strip().upper()
    try:
        r = httpx.get(API, params={"amount": montant, "from": de, "to": vers},
                      timeout=15, follow_redirects=True)
        r.raise_for_status()
        data = r.json()
    except httpx.HTTPError as e:
        return f"Conversion indisponible : {e}"
    rates = data.get("rates", {})
    if vers not in rates:
        return f"Devise inconnue : {vers}."
    val = rates[vers]
    taux = val / montant if montant else 0
    return f"{montant} {de} = {val:.2f} {vers}  (1 {de} = {taux:.4f} {vers}, le {data.get('date')})"


if __name__ == "__main__":
    mcp.run()
