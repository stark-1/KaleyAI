# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outil météo de Kaley — Open-Meteo (gratuit, sans clé).

Géocodage (ville -> coordonnées) puis prévisions. Plus fiable et structuré
que la recherche web pour la météo.
"""
from __future__ import annotations

import httpx

from kaley.tools import tool

GEO = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"

# Codes météo WMO -> description FR
_WMO = {
    0: "ciel dégagé", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert",
    45: "brouillard", 48: "brouillard givrant",
    51: "bruine légère", 53: "bruine", 55: "bruine dense",
    61: "pluie faible", 63: "pluie", 65: "pluie forte",
    66: "pluie verglaçante", 67: "pluie verglaçante forte",
    71: "neige faible", 73: "neige", 75: "neige forte", 77: "grésil",
    80: "averses faibles", 81: "averses", 82: "averses violentes",
    85: "averses de neige", 86: "fortes averses de neige",
    95: "orage", 96: "orage avec grêle", 99: "orage violent avec grêle",
}


@tool(
    name="get_weather",
    description="Donne la météo actuelle et les prévisions d'une ville (données "
                "fiables Open-Meteo). À préférer à la recherche web pour la météo.",
    parameters={
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "Nom de la ville."},
            "days": {"type": "integer", "description": "Nombre de jours de prévision (1-7).",
                     "default": 3},
        },
        "required": ["city"],
    },
)
async def get_weather(city: str, days: int = 3) -> str:
    days = max(1, min(int(days), 7))
    try:
        async with httpx.AsyncClient(timeout=15.0) as c:
            g = (await c.get(GEO, params={"name": city, "count": 1, "language": "fr"})).json()
            if not g.get("results"):
                return f"Ville introuvable : {city}."
            loc = g["results"][0]
            lat, lon = loc["latitude"], loc["longitude"]
            label = f"{loc['name']}" + (f" ({loc.get('country','')})" if loc.get("country") else "")
            f = (await c.get(FORECAST, params={
                "latitude": lat, "longitude": lon,
                "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
                "daily": "temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max",
                "forecast_days": days, "timezone": "auto",
            })).json()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        return f"Météo indisponible : {exc}"

    cur = f.get("current", {})
    desc = _WMO.get(cur.get("weather_code"), "")
    lines = [f"Météo {label} — maintenant : {cur.get('temperature_2m')}°C, {desc}, "
             f"vent {cur.get('wind_speed_10m')} km/h, humidité {cur.get('relative_humidity_2m')}%."]
    daily = f.get("daily", {})
    dates = daily.get("time", [])
    for i, d in enumerate(dates):
        dd = _WMO.get(daily["weather_code"][i], "")
        lines.append(f"- {d} : {daily['temperature_2m_min'][i]}–{daily['temperature_2m_max'][i]}°C, "
                     f"{dd}, pluie {daily['precipitation_probability_max'][i]}%")
    return "\n".join(lines)
