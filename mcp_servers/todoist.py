# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP Todoist — gestion de tâches via l'API unifiée v1.

Token dans .env (TODOIST_API_TOKEN). Permet à Kaley de lire, créer et clôturer
des tâches Todoist, et de lister les projets. Auth : Bearer.

Note : l'ancienne API REST v2 renvoie désormais 410 Gone ; on utilise l'API v1
(https://api.todoist.com/api/v1), réponses paginées {results, next_cursor}.
"""
import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("todoist")
API = "https://api.todoist.com/api/v1"


def _headers():
    tok = os.environ.get("TODOIST_API_TOKEN", "").strip()
    return {"Authorization": f"Bearer {tok}"} if tok else None


def _results(payload):
    """L'API v1 renvoie {results:[...]} ; on tolère aussi une liste brute."""
    return payload.get("results", []) if isinstance(payload, dict) else payload


@mcp.tool()
def taches(filtre: str = "") -> str:
    """Liste les tâches actives. `filtre` optionnel en syntaxe Todoist
    (« today », « overdue », « today | overdue », « #Courses »...)."""
    h = _headers()
    if not h:
        return "Todoist non configuré (TODOIST_API_TOKEN manquant)."
    try:
        if filtre.strip():
            r = httpx.get(f"{API}/tasks/filter", headers=h,
                          params={"query": filtre.strip()}, timeout=20)
        else:
            r = httpx.get(f"{API}/tasks", headers=h, timeout=20)
        r.raise_for_status()
        items = _results(r.json())
    except httpx.HTTPError as e:
        return f"Todoist indisponible : {e}"
    if not items:
        return "Aucune tâche." + (f" (filtre : {filtre})" if filtre.strip() else "")
    lines = []
    for t in items[:50]:
        due = t.get("due") or {}
        when = f" — {due.get('string')}" if due.get("string") else ""
        prio = t.get("priority", 1)
        flag = " ⚑" if prio >= 3 else ""
        lines.append(f"[{t['id']}] {t['content']}{when}{flag}")
    return "\n".join(lines)


@mcp.tool()
def creer_tache(contenu: str, echeance: str = "", priorite: int = 1) -> str:
    """Crée une tâche. `echeance` en langage naturel (« demain 9h », « lundi »,
    « every monday »). `priorite` 1 (normale) à 4 (urgente)."""
    h = _headers()
    if not h:
        return "Todoist non configuré (TODOIST_API_TOKEN manquant)."
    body = {"content": contenu, "priority": max(1, min(4, int(priorite)))}
    if echeance.strip():
        body["due_string"] = echeance.strip()
        body["due_lang"] = "fr"
    try:
        r = httpx.post(f"{API}/tasks", headers=h, json=body, timeout=20)
        r.raise_for_status()
        t = r.json()
    except httpx.HTTPError as e:
        return f"Création impossible : {e}"
    due = (t.get("due") or {}).get("string", "")
    return f"Tâche créée [{t['id']}] : {t['content']}" + (f" (échéance : {due})" if due else "")


@mcp.tool()
def terminer_tache(id: str) -> str:
    """Marque une tâche comme terminée (clôture). `id` = identifiant Todoist."""
    h = _headers()
    if not h:
        return "Todoist non configuré (TODOIST_API_TOKEN manquant)."
    try:
        r = httpx.post(f"{API}/tasks/{id.strip()}/close", headers=h, timeout=20)
        r.raise_for_status()
    except httpx.HTTPError as e:
        return f"Clôture impossible : {e}"
    return f"Tâche {id} terminée. ✅"


@mcp.tool()
def projets() -> str:
    """Liste les projets Todoist (avec leur identifiant)."""
    h = _headers()
    if not h:
        return "Todoist non configuré (TODOIST_API_TOKEN manquant)."
    try:
        r = httpx.get(f"{API}/projects", headers=h, timeout=20)
        r.raise_for_status()
        items = _results(r.json())
    except httpx.HTTPError as e:
        return f"Todoist indisponible : {e}"
    return "\n".join(f"[{p['id']}] {p['name']}" for p in items) or "Aucun projet."


if __name__ == "__main__":
    mcp.run()
