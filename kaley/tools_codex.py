# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Kaley_Codex — assistance codage façon Claude Code.

Kaley LIT / ÉCRIT / ÉDITE / EXÉCUTE dans un DOSSIER PROJET dédié, et ITÈRE
(lire → éditer → tester → corriger) via sa boucle multi-outils normale. Pour un
gros chantier parallèle, elle peut aussi convoquer_agents.

Sécurité (garde-fous stricts) :
- Tout est CONFINÉ au dossier projet (`KALEY_CODEX_DIR`, défaut `workspace/projects`).
  Chemins résolus ; toute évasion hors du dossier (`..`, absolu externe) est refusée.
- DENYLIST dure : jamais lire/écrire un secret ou fichier critique de Kaley, même si
  le projet pointe sur le dépôt (.env, workspace/google, mcp.json, node.json,
  confirm.py, budget.py, security.py, .git/config).
- `code_executer` (shell réel, hors bac à sable) exige la CONFIRMATION de Tille
  (fail-closed) + timeout, et est bloqué en mode /lecture.
- Lecture/écriture LIBRES dans le projet (c'est l'espace de travail voulu).
"""
from __future__ import annotations

import os
from pathlib import Path

from kaley.tools import tool

# Fragments de chemin JAMAIS accessibles (même si le projet = le dépôt Kaley).
_DENY = ("/.env", "/.git/config", "/workspace/google/", "/workspace/mcp.json",
         "/workspace/node.json", "/kaley/confirm.py", "/kaley/budget.py",
         "/security.py", "/node/.env")

_MAX_READ = 100_000     # octets max lus d'un coup (garde-fou contexte)


def _root() -> Path:
    d = os.environ.get("KALEY_CODEX_DIR", "").strip()
    if d:
        root = Path(d).expanduser().resolve()
    else:
        from kaley.config import config
        root = (config.workspace / "projects").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _resolve(rel: str) -> Path | None:
    """Chemin absolu SÛR sous le projet, ou None (évasion / denylist)."""
    root = _root()
    try:
        p = (root / (rel or "")).resolve()
        p.relative_to(root)                       # doit rester sous la racine
    except (ValueError, OSError):
        return None
    tail = str(p)[len(str(root)):].lower().replace("\\", "/")
    if any(d in tail for d in _DENY):
        return None
    return p


async def _guard_exec(cmd: str) -> str | None:
    """None = on peut exécuter ; sinon la string de refus. Confirmation fail-closed."""
    import os as _os
    from kaley import modes
    if modes.lecture_on():
        return "👁️ Mode /lecture actif — exécution de code bloquée."
    if _os.environ.get("KALEY_CODEX_CONFIRM", "1").strip().lower() in ("0", "false", "no", "off"):
        return None
    from kaley import confirm
    return None if await confirm.ask(f"🛠️ Kaley_Codex — exécuter dans le projet :\n{cmd[:200]}") \
        else "Exécution annulée par Tille."


@tool(name="code_projet",
      description="Kaley_Codex : montre le DOSSIER PROJET courant et son contenu de premier niveau. "
                  "Point de départ d'une session de codage. Change de projet via KALEY_CODEX_DIR.",
      parameters={"type": "object", "properties": {}})
async def code_projet() -> str:
    root = _root()
    try:
        items = sorted(p.name + ("/" if p.is_dir() else "") for p in root.iterdir())
    except OSError as e:
        return f"Projet {root} illisible ({e})."
    return f"Projet : {root}\n" + ("\n".join("  " + i for i in items) if items else "  (vide)")


@tool(name="code_lister",
      description="Kaley_Codex : liste récursivement les fichiers du projet (ou d'un sous-dossier), "
                  "pour se repérer avant de lire/éditer. Ignore .git, __pycache__, node_modules, .venv.",
      parameters={"type": "object", "properties": {
          "sous_dossier": {"type": "string", "description": "Sous-chemin relatif (défaut : racine)."}}})
async def code_lister(sous_dossier: str = "") -> str:
    base = _resolve(sous_dossier)
    if base is None or not base.exists():
        return "Chemin hors projet, protégé, ou inexistant."
    root = _root()
    skip = {".git", "__pycache__", "node_modules", ".venv", ".mypy_cache", "dist", "build"}
    out = []
    for dirpath, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if d not in skip]
        for f in sorted(files):
            out.append(str(Path(dirpath, f).relative_to(root)))
            if len(out) >= 400:
                out.append("… (liste tronquée à 400)")
                return "\n".join(out)
    return "\n".join(out) or "(aucun fichier)"


@tool(name="code_lire",
      description="Kaley_Codex : lit le contenu d'un fichier du projet (avec numéros de ligne).",
      parameters={"type": "object", "properties": {
          "chemin": {"type": "string", "description": "Chemin relatif au projet."}},
          "required": ["chemin"]})
async def code_lire(chemin: str) -> str:
    p = _resolve(chemin)
    if p is None:
        return "Chemin hors projet ou protégé (denylist)."
    if not p.is_file():
        return f"« {chemin} » n'est pas un fichier."
    try:
        data = p.read_bytes()[:_MAX_READ]
        text = data.decode("utf-8", "replace")
    except OSError as e:
        return f"Lecture impossible ({e})."
    lines = text.splitlines()
    body = "\n".join(f"{i+1:>4}  {ln}" for i, ln in enumerate(lines))
    trunc = "\n… (tronqué)" if len(data) >= _MAX_READ else ""
    return f"# {chemin} ({len(lines)} lignes)\n{body}{trunc}"


@tool(name="code_ecrire",
      description="Kaley_Codex : écrit (crée ou remplace) un fichier du projet. Crée les dossiers "
                  "parents. Pour une petite modification ciblée, préfère code_editer.",
      parameters={"type": "object", "properties": {
          "chemin": {"type": "string", "description": "Chemin relatif au projet."},
          "contenu": {"type": "string", "description": "Contenu complet du fichier."}},
          "required": ["chemin", "contenu"]})
async def code_ecrire(chemin: str, contenu: str) -> str:
    from kaley import modes
    if modes.lecture_on():
        return "👁️ Mode /lecture actif — écriture bloquée."
    p = _resolve(chemin)
    if p is None:
        return "Chemin hors projet ou protégé (denylist) — refusé."
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contenu, encoding="utf-8")
    except OSError as e:
        return f"Écriture impossible ({e})."
    return f"Écrit {chemin} ({len(contenu.splitlines())} lignes)."


@tool(name="code_editer",
      description="Kaley_Codex : remplace une portion EXACTE de texte dans un fichier (comme un "
                  "patch ciblé). `ancien` doit apparaître une seule fois. Édition sûre et minimale.",
      parameters={"type": "object", "properties": {
          "chemin": {"type": "string", "description": "Chemin relatif au projet."},
          "ancien": {"type": "string", "description": "Texte exact à remplacer (doit être unique)."},
          "nouveau": {"type": "string", "description": "Texte de remplacement."}},
          "required": ["chemin", "ancien", "nouveau"]})
async def code_editer(chemin: str, ancien: str, nouveau: str) -> str:
    from kaley import modes
    if modes.lecture_on():
        return "👁️ Mode /lecture actif — édition bloquée."
    p = _resolve(chemin)
    if p is None:
        return "Chemin hors projet ou protégé (denylist) — refusé."
    if not p.is_file():
        return f"« {chemin} » n'existe pas."
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as e:
        return f"Lecture impossible ({e})."
    n = text.count(ancien)
    if n == 0:
        return "Le texte à remplacer est introuvable (vérifie l'indentation exacte)."
    if n > 1:
        return f"Le texte apparaît {n} fois — ambigu. Ajoute du contexte pour le rendre unique."
    p.write_text(text.replace(ancien, nouveau, 1), encoding="utf-8")
    return f"Édité {chemin} (1 remplacement)."


@tool(name="code_executer",
      description="Kaley_Codex : exécute une COMMANDE SHELL dans le dossier projet (tests, build, "
                  "git, lint…). Sous CONFIRMATION de Tille. C'est ainsi qu'elle vérifie son code "
                  "et itère. Ex. 'python -m pytest', 'npm test', 'git diff', 'python fichier.py'.",
      parameters={"type": "object", "properties": {
          "commande": {"type": "string", "description": "Ligne de commande à exécuter dans le projet."},
          "timeout": {"type": "integer", "description": "Secondes avant abandon (défaut 120)."}},
          "required": ["commande"]})
async def code_executer(commande: str, timeout: int = 120) -> str:
    import asyncio
    stop = await _guard_exec(commande)
    if stop:
        return stop
    root = _root()
    try:
        proc = await asyncio.create_subprocess_shell(
            commande, cwd=str(root),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except Exception as e:  # noqa: BLE001
        return f"Lancement impossible ({type(e).__name__}: {e})."
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=max(1, int(timeout)))
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
        return f"⏱️ Commande interrompue après {timeout}s : {commande}"
    txt = (out or b"").decode("utf-8", "replace")
    if len(txt) > 6000:
        txt = txt[:3000] + "\n…(sortie tronquée)…\n" + txt[-2500:]
    return f"$ {commande}\n[code {proc.returncode}]\n{txt or '(aucune sortie)'}"
