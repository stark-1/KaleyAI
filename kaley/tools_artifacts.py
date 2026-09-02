# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils « créations » : retrouver et réutiliser les artefacts archivés.

Kaley archive chaque image/document qu'elle produit (kaley/artifacts.py). Ces
outils lui permettent d'y revenir des jours plus tard : lister, rouvrir (pour
relire le contenu et le retravailler), ou renvoyer tel quel.
"""
from __future__ import annotations

from kaley import artifacts, media
from kaley.tools import tool


@tool(
    name="lister_creations",
    description="Liste tes créations récentes archivées (images, PDF, documents) "
                "avec leur identifiant, pour en reprendre une. Filtre optionnel "
                "par mot-clé (nom de fichier ou sujet).",
    parameters={"type": "object", "properties": {
        "query": {"type": "string", "description": "Mot-clé optionnel."},
    }},
)
async def lister_creations(query: str = "") -> str:
    items = artifacts.listing(query=query, limit=20)
    if not items:
        return "Aucune création archivée" + (f" pour « {query} »." if query else ".")
    lines = []
    for a in items:
        when = a["ts"][:16].replace("T", " ")
        extra = f" — {a['summary']}" if a.get("summary") else ""
        lines.append(f"[{a['id']}] {when} · {a['kind']} · {a['filename']}{extra}")
    return "\n".join(lines)


@tool(
    name="rouvrir_creation",
    description="Retrouve une création archivée par son identifiant (ex : 3) ou un "
                "mot-clé. Renvoie ses infos + le chemin du fichier. Pour un "
                "document, lis ensuite son contenu avec mcp_documents_lire_document "
                "puis régénère-le modifié. Pour le renvoyer tel quel : "
                "renvoyer_creation.",
    parameters={"type": "object", "properties": {
        "reference": {"type": "string", "description": "Identifiant ou mot-clé."},
    }, "required": ["reference"]},
)
async def rouvrir_creation(reference: str) -> str:
    a = artifacts.get(reference)
    if not a:
        return f"Aucune création trouvée pour « {reference} »."
    subj = f"\nSujet : {a['summary']}" if a.get("summary") else ""
    return (f"[{a['id']}] {a['kind']} · {a['filename']}\nChemin : {a['path']}{subj}\n"
            f"({a['bytes_len'] // 1024} Ko, créé le {a['ts'][:16].replace('T', ' ')})")


@tool(
    name="renvoyer_creation",
    description="Renvoie à Tille une création déjà archivée, telle quelle, par "
                "identifiant (ex : 3) ou mot-clé. Utile quand il redemande un "
                "fichier déjà produit, sans le recréer.",
    parameters={"type": "object", "properties": {
        "reference": {"type": "string", "description": "Identifiant ou mot-clé."},
    }, "required": ["reference"]},
)
async def renvoyer_creation(reference: str) -> str:
    a = artifacts.get(reference)
    if not a:
        return f"Aucune création trouvée pour « {reference} »."
    loaded = artifacts.load_bytes(a["id"])
    if not loaded:
        return "Le fichier n'existe plus sur le disque."
    filename, data = loaded
    if a["kind"] == "image":
        media.add_image(data)
    else:
        media.add_document(filename, data)
    return f"« {filename} » renvoyé à Tille."
