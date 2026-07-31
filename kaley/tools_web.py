# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils web de Kaley : recherche (Tavily) et lecture de page (httpx + BS4).

Recherche générale -> Tavily API. Lecture de page -> httpx + BeautifulSoup.
Site bloqué / captcha -> Kaley le signale (Tille interviendra, cf. Phase 3).
Sans clé Tavily, ``web_search`` renvoie un message clair plutôt que de planter.
"""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from kaley import media
from kaley.tools import tool


def _public_url(url: str) -> tuple[bool, str]:
    """Anti-SSRF : refuse tout ce qui n'est pas http/https vers une IP PUBLIQUE
    (bloque 127.0.0.1, le réseau local, et 169.254.169.254 = métadonnées cloud)."""
    try:
        u = urlparse(url)
    except Exception:  # noqa: BLE001
        return False, "URL invalide."
    if u.scheme not in ("http", "https"):
        return False, "schéma non autorisé (http/https uniquement)."
    host = u.hostname
    if not host:
        return False, "URL sans hôte."
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False, "hôte introuvable."
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            return False, "adresse interne/privée refusée (anti-SSRF)."
    return True, ""


@tool(
    name="web_search",
    description="Recherche des informations à jour sur le web. À utiliser pour "
                "toute question factuelle récente, actualité, prix, horaires, etc.",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "La requête de recherche."},
            "max_results": {"type": "integer", "description": "Nombre de résultats (def. 5).",
                            "default": 5},
        },
        "required": ["query"],
    },
)
async def web_search(query: str, max_results: int = 5) -> str:
    api_key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not api_key:
        return ("Recherche indisponible : clé TAVILY_API_KEY absente. "
                "Ajoute-la dans .env (1000 crédits gratuits sur tavily.com).")
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": api_key,
                    "query": query,
                    "max_results": max_results,
                    "include_answer": True,
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        return f"Recherche échouée : {exc}"

    lines = []
    if data.get("answer"):
        lines.append(f"Réponse : {data['answer']}")
    for r in data.get("results", [])[:max_results]:
        title = r.get("title", "")
        url = r.get("url", "")
        snippet = (r.get("content", "") or "")[:200]
        lines.append(f"- {title} ({url})\n  {snippet}")
    return "\n".join(lines) if lines else "Aucun résultat."


@tool(
    name="fetch_url",
    description="Récupère et extrait le texte lisible d'une page web précise "
                "(article, doc). Utiliser quand on a déjà l'URL.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "L'URL complète à lire."},
            "max_chars": {"type": "integer", "description": "Longueur max du texte (def. 3000).",
                          "default": 3000},
        },
        "required": ["url"],
    },
)
async def fetch_url(url: str, max_chars: int = 3000) -> str:
    ok, why = _public_url(url)
    if not ok:
        return f"Refusé : {why}"
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True,
                                     headers={"User-Agent": "KaleyAI/0.2"}) as client:
            resp = await client.get(url)
            if resp.status_code == 403 or resp.status_code == 429:
                return (f"Page bloquée (HTTP {resp.status_code}) — Cloudflare/captcha "
                        f"probable. Tille devra peut-être intervenir.")
            resp.raise_for_status()
            html = resp.text
    except httpx.HTTPError as exc:
        return f"Lecture impossible : {exc}"

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()
    text = " ".join(soup.get_text(separator=" ").split())
    return text[:max_chars] + ("…" if len(text) > max_chars else "")


@tool(
    name="download_file",
    description="Télécharge un fichier depuis une URL directe (PDF, image, doc…) et "
                "l'envoie à Tille. Pour récupérer une pièce jointe, une facture en ligne, "
                "etc. (pas de navigation JavaScript/login complexe).",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "URL directe du fichier."},
            "filename": {"type": "string", "description": "Nom à donner (optionnel)."},
        },
        "required": ["url"],
    },
)
async def download_file(url: str, filename: str = "") -> str:
    ok, why = _public_url(url)
    if not ok:
        return f"Refusé : {why}"
    try:
        async with httpx.AsyncClient(timeout=40.0, follow_redirects=True,
                                     headers={"User-Agent": "KaleyAI/0.3"}) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.content
    except httpx.HTTPError as exc:
        return f"Téléchargement impossible : {exc}"
    if len(data) > 45 * 1024 * 1024:
        return "Fichier trop volumineux (>45 Mo) pour Telegram."
    if not filename:
        filename = url.rstrip("/").split("/")[-1].split("?")[0] or "fichier"
    media.add_document(filename, data)
    return f"Fichier « {filename} » téléchargé ({len(data)//1024} Ko) et envoyé à Tille."
