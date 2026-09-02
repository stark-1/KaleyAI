# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Skills de Kaley — procédures réutilisables qu'elle s'écrit à elle-même.

Un skill = un fichier Markdown (``workspace/skills/<nom>.md``) décrivant une
recette : comment faire une tâche récurrente (étapes, outils à utiliser,
format de sortie). Kaley en crée quand elle apprend une procédure, et les
relit pour rejouer la méthode. L'index des skills est injecté dans son
contexte (cf. memory.build_system_prompt).
"""
from __future__ import annotations

import re

from kaley.config import config
from kaley.tools import tool


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "skill"


def list_skill_index() -> str:
    """Index court (nom — description) pour le system prompt."""
    items = []
    for p in sorted(config.skills_dir.glob("*.md")):
        first = p.read_text(encoding="utf-8").splitlines()[:3]
        desc = ""
        for line in first:
            if line.lower().startswith("description"):
                desc = line.split(":", 1)[-1].strip()
        items.append(f"- {p.stem}{(' — ' + desc) if desc else ''}")
    return "\n".join(items)


@tool(
    name="save_skill",
    description="Mémorise une PROCÉDURE réutilisable (un skill) : comment réaliser une "
                "tâche récurrente. À utiliser quand tu as trouvé une bonne méthode pour "
                "quelque chose que Tille redemandera (ex : 'préparer le brief hebdo', "
                "'formater un compte-rendu'). Décris les étapes et les outils à employer.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "Nom court du skill."},
            "description": {"type": "string", "description": "À quoi il sert (1 ligne)."},
            "steps": {"type": "string", "description": "Les étapes / la recette détaillée."},
        },
        "required": ["name", "description", "steps"],
    },
)
async def save_skill(name: str, description: str, steps: str) -> str:
    config.skills_dir.mkdir(parents=True, exist_ok=True)
    path = config.skills_dir / f"{_slug(name)}.md"
    path.write_text(
        f"# {name}\n\ndescription: {description}\n\n## Étapes\n{steps}\n",
        encoding="utf-8",
    )
    return f"Skill « {name} » enregistré."


@tool(
    name="list_skills",
    description="Liste les skills (procédures) déjà enregistrés.",
    parameters={"type": "object", "properties": {}},
)
async def list_skills() -> str:
    idx = list_skill_index()
    return idx or "Aucun skill enregistré pour l'instant."


@tool(
    name="read_skill",
    description="Lit le détail d'un skill par son nom, pour appliquer la procédure.",
    parameters={
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    },
)
async def read_skill(name: str) -> str:
    path = config.skills_dir / f"{_slug(name)}.md"
    if not path.exists():
        return f"Skill « {name} » introuvable. Utilise list_skills pour voir ceux qui existent."
    return path.read_text(encoding="utf-8")


@tool(
    name="delete_skill",
    description="Supprime un skill obsolète.",
    parameters={
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "required": ["name"],
    },
)
async def delete_skill(name: str) -> str:
    path = config.skills_dir / f"{_slug(name)}.md"
    if path.exists():
        path.unlink()
        return f"Skill « {name} » supprimé."
    return f"Skill « {name} » introuvable."
