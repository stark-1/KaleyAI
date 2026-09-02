# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP traduction — DeepL (plan API Free).

Clé dans .env (DEEPL_API_KEY). Le suffixe « :fx » indique le plan gratuit :
on route alors vers api-free.deepl.com (sinon api.deepl.com pour le payant).
Quota gratuit : 500 000 caractères/mois ; au-delà DeepL refuse (pas de facture).
"""
import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("traduction", log_level="WARNING")


def _conf():
    key = os.environ.get("DEEPL_API_KEY", "").strip()
    base = "https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com"
    return key, base


@mcp.tool()
def traduire(texte: str, vers: str = "FR", de: str = "") -> str:
    """Traduit un texte avec DeepL (qualité pro).

    vers : langue cible (EN, FR, DE, ES, IT, PT-BR, EN-US...). de : langue
    source, vide = détection automatique. Renvoie la traduction (+ la langue
    source détectée).
    """
    key, base = _conf()
    if not key:
        return "Traduction non configurée (DEEPL_API_KEY manquant)."
    data = {"text": texte, "target_lang": vers.strip().upper()}
    if de.strip():
        data["source_lang"] = de.strip().upper()
    try:
        r = httpx.post(
            f"{base}/v2/translate",
            data=data,
            headers={"Authorization": f"DeepL-Auth-Key {key}"},
            timeout=20,
        )
        if r.status_code == 456:
            return "Quota DeepL épuisé pour ce mois (500k caractères). Réessaie le mois prochain."
        r.raise_for_status()
        tr = r.json()["translations"][0]
    except httpx.HTTPError as e:
        return f"Traduction indisponible : {e}"
    src = tr.get("detected_source_language", de.upper() or "?")
    return f"{tr['text']}\n\n(source : {src} → {vers.strip().upper()})"


@mcp.tool()
def langues_supportees(sens: str = "cible") -> str:
    """Liste les langues gérées par DeepL. sens : « cible » ou « source »."""
    key, base = _conf()
    if not key:
        return "Traduction non configurée (DEEPL_API_KEY manquant)."
    typ = "source" if sens.lower().startswith("s") else "target"
    try:
        r = httpx.get(
            f"{base}/v2/languages",
            params={"type": typ},
            headers={"Authorization": f"DeepL-Auth-Key {key}"},
            timeout=20,
        )
        r.raise_for_status()
        langs = r.json()
    except httpx.HTTPError as e:
        return f"Liste indisponible : {e}"
    return ", ".join(f"{l['language']} ({l['name']})" for l in langs)


if __name__ == "__main__":
    mcp.run()
