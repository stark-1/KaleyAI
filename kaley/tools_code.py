# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils d'exécution de Kaley : shell et Python (équivalent Claude Code léger).

Kaley exécute elle-même ses scripts, sans agent secondaire. Tout tourne dans
un bac à sable (``workspace/sandbox``) avec timeout et capture de sortie.

Sécurité : une denylist refuse les commandes catastrophiques (suppression
système, fork bomb, formatage…). Les actions vraiment irréversibles relèvent
de la confirmation centralisée (cf. doc) — ici on bloque le pire et on laisse
Kaley demander à Tille de lancer elle-même au besoin.
"""
from __future__ import annotations

import asyncio
import re

from kaley.config import config
from kaley.tools import tool

# Motifs catastrophiques — refus immédiat. (Défense en profondeur : le bac à
# sable bwrap limite déjà l'écriture au dossier de travail ; cette denylist
# attrape les cas évidents quel que soit l'ordre des flags.)
# ⚠️ DENYLIST = défense en profondeur, PAS une garantie : elle attrape les
# catastrophes évidentes, pas un contournement délibéré (`__import__('os')`,
# concaténation de noms…). La vraie barrière est le bac à sable bwrap.
_DANGER = [
    # rm sur chemin racine/home/glob, flags dans N'IMPORTE QUEL ordre
    # (-rf, -fr, -r -f, --recursive…) ; un rm relatif simple reste autorisé.
    r"\brm\s+(?:-{1,2}[a-zA-Z-]+\s+)*(?:/|~|\*|\$HOME|\$\{HOME)",
    r"\brm\b[^|\n]*--no-preserve-root",
    r"\bfind\b[^|\n]*\s-delete\b",
    r"\bshred\b",
    r":\(\)\s*\{",                 # fork bomb
    r"\bmkfs\b",
    r"\bdd\b.*\bof=/dev/",
    r">\s*/dev/sd",
    r"\b(shutdown|reboot|halt|poweroff)\b",
    r"\bchmod\s+-R\s+777\s+/",
    # --- équivalents PYTHON (run_python passe le même filtre depuis l'audit
    #     26/07 : la denylist était purement orientée shell) ---
    r"shutil\.rmtree\s*\(\s*[\"']\s*[/~]",          # rmtree('/'), rmtree('~')
    r"shutil\.rmtree\s*\(\s*(?:os\.path\.expanduser|Path\.home)",
    r"os\.(?:remove|unlink|rmdir)\s*\(\s*[\"']\s*/(?:\s*[\"']|etc|boot|bin|usr|var)",
    r"os\.system\s*\(|subprocess\.(?:run|Popen|call|check_output)\s*\(",  # ré-évasion shell
    r"pathlib\.Path\s*\(\s*[\"']/[\"']\s*\)\s*\.\s*rmdir",
    r"\b(curl|wget)\b.*\|\s*(sudo\s+)?(bash|sh|python\d?|perl)\b",  # pipe-to-shell
]
_DANGER_RE = [re.compile(p) for p in _DANGER]


def _sandbox():
    # Le « PC de Kaley » : zone de travail unifiée et inscriptible (le reste du
    # disque est en lecture seule sous bwrap). Cf. kaley/pc.py.
    from kaley import pc
    return pc.ensure()


def _is_dangerous(command: str) -> bool:
    return any(rx.search(command) for rx in _DANGER_RE)


async def _run(cmd: list[str] | str, *, shell: bool, timeout: int) -> str:
    from kaley import sandbox
    cwd = str(_sandbox())
    # Enveloppe la commande dans l'isolation (bwrap si dispo) et pose les
    # limites de ressources dans l'enfant.
    argv, use_shell = sandbox.build_command(cmd, shell=shell, sandbox_dir=cwd)
    preexec = sandbox.resource_limiter()
    try:
        if use_shell:
            proc = await asyncio.create_subprocess_shell(
                argv, cwd=cwd, preexec_fn=preexec,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
        else:
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=cwd, preexec_fn=preexec,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
    except Exception as exc:  # noqa: BLE001
        return f"Lancement impossible : {exc}"

    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return f"⏱ Timeout après {timeout}s — commande tuée."

    text = (out or b"").decode("utf-8", errors="replace")
    if len(text) > 3000:
        text = text[:3000] + "\n…(tronqué)"
    return f"[exit {proc.returncode}]\n{text or '(aucune sortie)'}"


@tool(
    name="run_shell",
    description="Exécute une commande shell dans le bac à sable de Kaley (git, "
                "pytest, ls, scripts…). Sortie et code retour renvoyés. Refuse les "
                "commandes destructrices système.",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "La commande bash à exécuter."},
            "timeout": {"type": "integer", "description": "Timeout en secondes (def. 30).",
                        "default": 30},
        },
        "required": ["command"],
    },
)
async def run_shell(command: str, timeout: int = 30) -> str:
    if _is_dangerous(command):
        return ("Refusé : commande potentiellement destructrice. Si c'est "
                "volontaire, demande à Tille de la lancer elle-même.")
    return await _run(command, shell=True, timeout=min(timeout, 600))


@tool(
    name="run_python",
    description="Exécute un court script Python (calculs, manipulation de fichiers "
                "dans le bac à sable) et renvoie sa sortie.",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Le code Python à exécuter."},
            "timeout": {"type": "integer", "default": 30},
        },
        "required": ["code"],
    },
)
async def run_python(code: str, timeout: int = 30) -> str:
    import sys
    # La denylist s'applique AUSSI ici : run_shell la consultait, pas run_python —
    # `os.system("rm -rf ~")` passait donc sans contrôle (audit 26/07).
    if _is_dangerous(code):
        return ("Refusé : code potentiellement destructeur. Si c'est "
                "volontaire, demande au propriétaire de le lancer lui-même.")
    return await _run([sys.executable, "-c", code], shell=False, timeout=min(timeout, 600))
