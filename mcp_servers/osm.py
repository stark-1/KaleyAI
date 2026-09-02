# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP cartes — OpenStreetMap (Nominatim géocodage + OSRM itinéraire).

Gratuit, sans clé. Nominatim exige un User-Agent identifiable.
"""
import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("cartes", log_level="WARNING")
UA = {"User-Agent": "KaleyAI/1.0 (assistant personnel)"}


def _geocode(adresse: str):
    r = httpx.get("https://nominatim.openstreetmap.org/search",
                  params={"q": adresse, "format": "json", "limit": 1},
                  headers=UA, timeout=15)
    r.raise_for_status()
    res = r.json()
    return res[0] if res else None


@mcp.tool()
def trouver_adresse(adresse: str) -> str:
    """Géocode une adresse ou un lieu : renvoie le nom complet et les coordonnées."""
    try:
        loc = _geocode(adresse)
    except httpx.HTTPError as e:
        return f"Recherche impossible : {e}"
    if not loc:
        return f"Lieu introuvable : {adresse}."
    return f"{loc['display_name']}\nCoordonnées : {loc['lat']}, {loc['lon']}"


@mcp.tool()
def itineraire(depart: str, arrivee: str) -> str:
    """Calcule un itinéraire en voiture entre deux lieux : distance et durée."""
    try:
        a, b = _geocode(depart), _geocode(arrivee)
        if not a or not b:
            return "Un des deux lieux est introuvable."
        url = (f"https://router.project-osrm.org/route/v1/driving/"
               f"{a['lon']},{a['lat']};{b['lon']},{b['lat']}")
        r = httpx.get(url, params={"overview": "false"}, headers=UA, timeout=20)
        r.raise_for_status()
        route = r.json()["routes"][0]
    except (httpx.HTTPError, KeyError, IndexError) as e:
        return f"Itinéraire impossible : {e}"
    km = route["distance"] / 1000
    mn = route["duration"] / 60
    return (f"De « {depart} » à « {arrivee} » (voiture) :\n"
            f"Distance : {km:.0f} km\nDurée : {mn:.0f} min (~{mn/60:.1f} h)")


if __name__ == "__main__":
    mcp.run()
