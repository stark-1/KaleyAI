# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur MCP GitHub — dépôts, issues, fichiers, commits via l'API REST.

Token fine-grained dans .env (GITHUB_TOKEN). Owner par défaut :
GITHUB_DEFAULT_OWNER. Les outils acceptent « owner/repo » ou juste « repo »
(complété avec l'owner par défaut). Auth : Bearer.

Selon les permissions du token : Contents (lire fichiers/commits/dépôts)
toujours OK ; Issues (lire/créer) seulement si accordé — sinon message clair.
"""
import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("github")
API = "https://api.github.com"


def _headers():
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if not tok:
        return None
    return {"Authorization": f"Bearer {tok}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}


def _repo(depot: str) -> str:
    """Normalise « repo » -> « owner/repo » avec l'owner par défaut."""
    depot = depot.strip()
    if "/" in depot:
        return depot
    owner = os.environ.get("GITHUB_DEFAULT_OWNER", "").strip()
    return f"{owner}/{depot}" if owner else depot


def _err(e: httpx.HTTPStatusError) -> str:
    code = e.response.status_code
    if code in (403, 404):
        return ("Accès refusé ou introuvable (403/404) : le token n'a peut-être "
                "pas la permission requise, ou le dépôt n'est pas autorisé pour ce token.")
    return f"GitHub a répondu {code}."


@mcp.tool()
def depots() -> str:
    """Liste les dépôts accessibles par le token (avec droit d'écriture ou non)."""
    h = _headers()
    if not h:
        return "GitHub non configuré (GITHUB_TOKEN manquant)."
    try:
        r = httpx.get(f"{API}/user/repos", headers=h,
                      params={"per_page": 100, "sort": "updated"}, timeout=20)
        r.raise_for_status()
        items = r.json()
    except httpx.HTTPStatusError as e:
        return _err(e)
    except httpx.HTTPError as e:
        return f"GitHub indisponible : {e}"
    lines = []
    for repo in items:
        vis = "privé" if repo["private"] else "public"
        push = "écriture" if repo["permissions"].get("push") else "lecture"
        lines.append(f"- {repo['full_name']} ({vis}, {push})")
    return "\n".join(lines) or "Aucun dépôt accessible."


@mcp.tool()
def lister_issues(depot: str, etat: str = "open") -> str:
    """Liste les issues d'un dépôt. `etat` : open, closed ou all."""
    h = _headers()
    if not h:
        return "GitHub non configuré (GITHUB_TOKEN manquant)."
    try:
        r = httpx.get(f"{API}/repos/{_repo(depot)}/issues", headers=h,
                      params={"state": etat.strip(), "per_page": 50}, timeout=20)
        r.raise_for_status()
        items = r.json()
    except httpx.HTTPStatusError as e:
        return _err(e)
    except httpx.HTTPError as e:
        return f"GitHub indisponible : {e}"
    # L'API renvoie aussi les PR dans /issues : on les écarte.
    issues = [i for i in items if "pull_request" not in i]
    if not issues:
        return f"Aucune issue ({etat}) dans {_repo(depot)}."
    return "\n".join(f"#{i['number']} [{i['state']}] {i['title']}" for i in issues)


@mcp.tool()
def creer_issue(depot: str, titre: str, corps: str = "") -> str:
    """Crée une issue. Nécessite la permission Issues:write sur le token."""
    h = _headers()
    if not h:
        return "GitHub non configuré (GITHUB_TOKEN manquant)."
    try:
        r = httpx.post(f"{API}/repos/{_repo(depot)}/issues", headers=h,
                       json={"title": titre, "body": corps}, timeout=20)
        r.raise_for_status()
        i = r.json()
    except httpx.HTTPStatusError as e:
        return _err(e)
    except httpx.HTTPError as e:
        return f"GitHub indisponible : {e}"
    return f"Issue créée : #{i['number']} « {i['title']} » → {i['html_url']}"


@mcp.tool()
def lire_fichier(depot: str, chemin: str, branche: str = "") -> str:
    """Lit le contenu d'un fichier d'un dépôt. `branche` vide = branche par défaut."""
    h = _headers()
    if not h:
        return "GitHub non configuré (GITHUB_TOKEN manquant)."
    params = {"ref": branche.strip()} if branche.strip() else {}
    try:
        r = httpx.get(f"{API}/repos/{_repo(depot)}/contents/{chemin.strip()}",
                      headers=h, params=params, timeout=20)
        r.raise_for_status()
        data = r.json()
    except httpx.HTTPStatusError as e:
        return _err(e)
    except httpx.HTTPError as e:
        return f"GitHub indisponible : {e}"
    if isinstance(data, list):
        return "Dossier :\n" + "\n".join(f"- {x['name']}" for x in data)
    import base64
    try:
        content = base64.b64decode(data.get("content", "")).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return f"Fichier binaire ({data.get('size', '?')} octets) — non affichable."
    return content[:8000] + ("\n…(tronqué)" if len(content) > 8000 else "")


@mcp.tool()
def commits_recents(depot: str, nombre: int = 10) -> str:
    """Liste les derniers commits d'un dépôt (message + auteur + date)."""
    h = _headers()
    if not h:
        return "GitHub non configuré (GITHUB_TOKEN manquant)."
    try:
        r = httpx.get(f"{API}/repos/{_repo(depot)}/commits", headers=h,
                      params={"per_page": max(1, min(50, int(nombre)))}, timeout=20)
        r.raise_for_status()
        items = r.json()
    except httpx.HTTPStatusError as e:
        return _err(e)
    except httpx.HTTPError as e:
        return f"GitHub indisponible : {e}"
    lines = []
    for c in items:
        msg = c["commit"]["message"].splitlines()[0]
        when = c["commit"]["author"]["date"][:10]
        who = c["commit"]["author"]["name"]
        lines.append(f"- {c['sha'][:7]} {when} {who} : {msg}")
    return "\n".join(lines) or "Aucun commit."


if __name__ == "__main__":
    mcp.run()
