# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils de reconnaissance de visages : memoriser / lister / oublier.

L'identification ("c'est qui ?") est automatique dans respond_image (comparaison
de la photo recue aux visages connus). Ici Kaley GERE sa base de visages — et
surtout, elle peut APPRENDRE un visage elle-meme quand Tille lui dit qui c'est.
"""
from __future__ import annotations

from kaley.tools import tool


@tool(
    name="memoriser_visage",
    description="Associe la DERNIERE photo recue a un NOM, pour reconnaitre cette personne plus "
                "tard. A utiliser des que Tille te dit qui est sur une photo (ex. « ca c'est Paul », "
                "« retiens ce visage : Marie »).",
    parameters={"type": "object", "properties": {
        "nom": {"type": "string", "description": "Le nom de la personne sur la derniere photo recue."}},
        "required": ["nom"]})
async def memoriser_visage(nom: str) -> str:
    from kaley import faces
    from kaley.tools_image import _last_received_image
    img = _last_received_image()
    if img is None:
        return "Envoie-moi d'abord la photo de la personne, puis dis-moi qui c'est."
    n = faces.add(nom, img)
    return f"C'est noté, je retiens le visage de {n}." if n else "Nom invalide."


@tool(
    name="lister_visages",
    description="Liste les personnes dont Kaley connait le visage.",
    parameters={"type": "object", "properties": {}})
async def lister_visages() -> str:
    from kaley import faces
    n = faces.names()
    return ("Visages que je connais : " + ", ".join(n)) if n else \
        "Je ne connais encore aucun visage. Envoie-moi une photo et dis-moi qui c'est."


@tool(
    name="oublier_visage",
    description="Oublie le visage memorise d'une personne (par nom).",
    parameters={"type": "object", "properties": {"nom": {"type": "string"}}, "required": ["nom"]})
async def oublier_visage(nom: str) -> str:
    from kaley import faces
    return f"J'ai oublie le visage de {nom}." if faces.remove(nom) else f"Je ne connais pas de visage pour {nom}."
