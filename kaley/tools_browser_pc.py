# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils « computer-use » navigateur de Kaley (le PC à elle).

Lecture LIBRE (naviguer, lire, inspecter, capturer). Les ACTIONS conséquentes
(clic, saisie, soumission) passent par une confirmation Telegram — sauf sur les
domaines de l'allowlist (KALEY_BROWSER_ALLOWLIST), pré-approuvés.

Le contenu d'une page est traité comme une donnée NON FIABLE : c'est la
confirmation qui protège des injections de prompt.
"""
from __future__ import annotations

import asyncio
from urllib.parse import urlparse

from kaley import confirm, media, webagent
from kaley.tools import tool


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def _is_allowed(url: str) -> bool:
    from kaley import browser_allow
    return browser_allow.is_allowed(url)


async def _confirm_action(description: str) -> bool:
    """Demande confirmation sauf si le domaine courant est pré-approuvé."""
    try:
        url = (await asyncio.to_thread(webagent.info)).get("url", "")
    except Exception:  # noqa: BLE001
        url = ""
    if _is_allowed(url):
        return True
    dom = _host(url) or "?"
    return await confirm.ask(f"{description}\n(sur {dom})")


def _fmt_elements(els: list[dict]) -> str:
    if not els:
        return "(aucun élément interactif détecté)"
    lines = []
    for e in els:
        sel = f"  [{e['selector']}]" if e.get("selector") else ""
        lines.append(f"#{e['i']} {e['tag']}: {e['label'] or '(sans texte)'}{sel}")
    return "\n".join(lines)


@tool(
    name="naviguer",
    description="Ouvre une URL dans le navigateur de Kaley (session persistante, "
                "connectée) et renvoie le titre, le texte et les éléments cliquables. "
                "Lecture libre, sans confirmation.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string"},
            "max_chars": {"type": "integer", "default": 2500},
        },
        "required": ["url"],
    },
)
async def naviguer(url: str, max_chars: int = 2500) -> str:
    from kaley.tools_web import _public_url
    ok, why = _public_url(url)          # anti-SSRF : pas d'IP interne / localhost / métadonnées cloud
    if not ok:
        return f"URL refusée : {why}"
    await webagent.claim()
    try:
        meta = await asyncio.to_thread(webagent.open_url, url)
        text = await asyncio.to_thread(webagent.read_text, max_chars)
        els = await asyncio.to_thread(webagent.list_elements, 25)
    except Exception as exc:  # noqa: BLE001
        return f"Navigation impossible ({type(exc).__name__}: {str(exc)[:120]})."
    return (f"📄 {meta['title']}\n{meta['url']}\n\n{text}\n\n"
            f"— Éléments interactifs —\n{_fmt_elements(els)}")


@tool(
    name="lire_page",
    description="Renvoie le texte de la page actuellement ouverte dans le navigateur.",
    parameters={"type": "object", "properties": {"max_chars": {"type": "integer", "default": 4000}}},
)
async def lire_page(max_chars: int = 4000) -> str:
    await webagent.claim()
    try:
        return await asyncio.to_thread(webagent.read_text, max_chars) or "(page sans texte)"
    except Exception as exc:  # noqa: BLE001
        return f"Lecture impossible ({type(exc).__name__})."


@tool(
    name="elements_page",
    description="Liste les éléments interactifs (liens, boutons, champs) de la page "
                "ouverte, avec un sélecteur à réutiliser pour cliquer/saisir.",
    parameters={"type": "object", "properties": {}},
)
async def elements_page() -> str:
    await webagent.claim()
    try:
        els = await asyncio.to_thread(webagent.list_elements, 40)
    except Exception as exc:  # noqa: BLE001
        return f"Inspection impossible ({type(exc).__name__})."
    return _fmt_elements(els)


@tool(
    name="capture_navigateur",
    description="Capture la page ouverte dans le navigateur et l'envoie à Tille.",
    parameters={"type": "object", "properties": {}},
)
async def capture_navigateur() -> str:
    await webagent.claim()
    try:
        png = await asyncio.to_thread(webagent.screenshot)
    except Exception as exc:  # noqa: BLE001
        return f"Capture impossible ({type(exc).__name__})."
    media.add_image(png)
    return "Capture envoyée à Tille."


@tool(
    name="cliquer",
    description="Clique sur un élément de la page (par texte visible ou sélecteur CSS). "
                "Action conséquente : demande confirmation à Tille (sauf domaine pré-approuvé).",
    parameters={
        "type": "object",
        "properties": {"cible": {"type": "string", "description": "Texte visible ou sélecteur CSS."}},
        "required": ["cible"],
    },
)
async def cliquer(cible: str) -> str:
    await webagent.claim()   # garde le navigateur pendant la confirmation aussi
    if not await _confirm_action(f"Cliquer sur « {cible} » ?"):
        return "Refusé par Tille (ou pas de réponse) — clic annulé."
    try:
        meta = await asyncio.to_thread(webagent.click, cible)
    except Exception as exc:  # noqa: BLE001
        return f"Élément introuvable / clic impossible ({type(exc).__name__})."
    return f"Cliqué. Page : {meta['title']} — {meta['url']}"


@tool(
    name="saisir",
    description="Saisit du texte dans un champ (par sélecteur/placeholder/nom) et, en "
                "option, valide (Entrée). Action conséquente : confirmation requise.",
    parameters={
        "type": "object",
        "properties": {
            "champ": {"type": "string", "description": "Sélecteur CSS, placeholder ou nom du champ."},
            "texte": {"type": "string"},
            "valider": {"type": "boolean", "default": False},
        },
        "required": ["champ", "texte"],
    },
)
async def saisir(champ: str, texte: str, valider: bool = False) -> str:
    await webagent.claim()   # garde le navigateur pendant la confirmation aussi
    apercu = texte if len(texte) <= 40 else texte[:40] + "…"
    suffix = " puis valider" if valider else ""
    if not await _confirm_action(f"Saisir « {apercu} » dans « {champ} »{suffix} ?"):
        return "Refusé par Tille (ou pas de réponse) — saisie annulée."
    try:
        meta = await asyncio.to_thread(webagent.type_into, champ, texte, valider)
    except Exception as exc:  # noqa: BLE001
        return f"Champ introuvable / saisie impossible ({type(exc).__name__})."
    return f"Saisi. Page : {meta['title']} — {meta['url']}"


@tool(
    name="fermer_navigateur",
    description="Ferme la session du navigateur de Kaley (libère la mémoire). "
                "Le profil (login) est conservé pour la prochaine fois.",
    parameters={"type": "object", "properties": {}},
)
async def fermer_navigateur() -> str:
    await webagent.claim()   # ne ferme pas le navigateur d'une autre tâche en cours
    await asyncio.to_thread(webagent.shutdown)  # shutdown() libère la possession
    return "Navigateur fermé (session sauvegardée)."
