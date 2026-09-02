# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP crypto — prix temps réel via CoinGecko (gratuit, sans clé)."""
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("crypto", log_level="WARNING")
API = "https://api.coingecko.com/api/v3/simple/price"

# Alias FR/communs -> ids CoinGecko
ALIAS = {
    "btc": "bitcoin", "bitcoin": "bitcoin", "eth": "ethereum", "ethereum": "ethereum",
    "sol": "solana", "solana": "solana", "bnb": "binancecoin", "xrp": "ripple",
    "ada": "cardano", "doge": "dogecoin", "dot": "polkadot", "matic": "matic-network",
}


@mcp.tool()
def prix_crypto(monnaies: str = "bitcoin,ethereum", devise: str = "eur") -> str:
    """Prix d'une ou plusieurs cryptos. monnaies = liste séparée par virgules
    (ex 'btc,eth,sol'). devise = eur ou usd."""
    ids = [ALIAS.get(m.strip().lower(), m.strip().lower()) for m in monnaies.split(",")]
    devise = devise.strip().lower()
    try:
        r = httpx.get(API, params={"ids": ",".join(ids), "vs_currencies": devise,
                                   "include_24hr_change": "true"}, timeout=15)
        r.raise_for_status()
        data = r.json()
    except httpx.HTTPError as e:
        return f"Prix indisponibles : {e}"
    if not data:
        return "Aucune crypto trouvée (vérifie les noms)."
    sym = {"eur": "€", "usd": "$"}.get(devise, devise)
    out = []
    for cid, vals in data.items():
        price = vals.get(devise)
        chg = vals.get(f"{devise}_24h_change")
        line = f"{cid} : {price:,.2f} {sym}".replace(",", " ")
        if chg is not None:
            line += f"  ({chg:+.1f}% / 24h)"
        out.append(line)
    return "\n".join(out)


if __name__ == "__main__":
    mcp.run()
