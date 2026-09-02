# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils cellule de crise (mode militaire) — voir kaley/crise.py.

Le GATE vit DANS l'outil d'ouverture (pas dans le jugement du cerveau) : un
modèle puissant décide GO/NO-GO. Pas assez d'infos → l'outil renvoie les
questions à poser. Pas justifié → refus motivé. Tille peut forcer, mais
seulement s'il insiste EXPLICITEMENT après un refus.
"""
from __future__ import annotations

import logging

from kaley.tools import tool

log = logging.getLogger("kaley.tools_crise")


@tool(
    name="cellule_crise_ouvrir",
    description="Active la CELLULE DE CRISE (mode militaire, COD) : débat d'agents "
                "spécialisés sur les meilleurs modèles, plan d'action, Telegram au "
                "rouge, escalade SMS/appel, dossier documenté, suivi automatique. "
                "AVANT d'appeler : rassemble le MAXIMUM d'informations (quoi, où, "
                "qui, depuis quand, gravité). Un officier de garde évalue et peut "
                "REFUSER ou exiger des précisions — relaie fidèlement ses questions "
                "ou son refus à Tille. forcer=true UNIQUEMENT si Tille insiste "
                "explicitement après un refus.",
    parameters={"type": "object", "properties": {
        "titre": {"type": "string", "description": "Nom court de l'événement (ex. « Inondation maison », « Cambriolage »)."},
        "situation": {"type": "string", "description": "TOUT ce qu'on sait : faits, lieu, personnes, chronologie, enjeux, ce qui a déjà été fait."},
        "forcer": {"type": "boolean", "description": "Passer outre un refus (défaut false — seulement sur insistance explicite de Tille)."}},
        "required": ["titre", "situation"]})
async def cellule_crise_ouvrir(titre: str, situation: str, forcer: bool = False) -> str:
    from kaley import crise
    if not crise.enabled():
        return "Cellule de crise désactivée (KALEY_CRISE=0)."
    if crise.is_active():
        return ("Une cellule est DÉJÀ ouverte — une seule crise à la fois. "
                + crise.status_text())
    if len((situation or "").strip()) < 30:
        return ("REFUS (infos insuffisantes) : décris la situation — quoi exactement, "
                "où, qui est concerné, depuis quand, quelle gravité, qu'as-tu déjà fait ?")
    if forcer:
        verdict = {"go": True, "niveau": "important", "motif": "activation FORCÉE par Tille"}
    else:
        verdict = await crise.evaluer(f"{titre}\n\n{situation}")
    if not verdict["go"]:
        if verdict.get("questions"):
            return ("⚠️ Cellule PAS ENCORE activée — l'officier de garde exige ces "
                    "précisions :\n" + "\n".join(f"• {q}" for q in verdict["questions"])
                    + "\n\nRéponds-moi et je relance l'évaluation.")
        return ("❌ REFUS d'activer la cellule de crise : " + (verdict.get("motif") or
                "l'événement ne le justifie pas.") + "\nJe reste à ta disposition en "
                "conversation normale — dis « active quand même » pour forcer.")
    log.info("Cellule de crise : GO (%s, niveau %s)", titre, verdict["niveau"])
    return await crise.ouvrir(titre, situation, verdict["niveau"])


@tool(
    name="cellule_crise_point",
    description="Pendant une crise OUVERTE : consigne une évolution en main courante "
                "(update), et/ou re-réunit la cellule d'agents pour refaire le plan "
                "si la situation a significativement changé (reconvoquer=true).",
    parameters={"type": "object", "properties": {
        "update": {"type": "string", "description": "L'évolution à consigner (factuel, horodaté automatiquement)."},
        "reconvoquer": {"type": "boolean", "description": "Re-débat complet de la cellule + plan mis à jour (défaut false)."}},
        "required": []})
async def cellule_crise_point(update: str = "", reconvoquer: bool = False) -> str:
    from kaley import crise
    return await crise.point(update, reconvoquer)


@tool(
    name="cellule_crise_fermer",
    description="Clôt la cellule de crise : RETEX (retour d'expérience) généré et "
                "envoyé, bannière rouge retirée, retour au vert. Demande d'abord un "
                "bilan à Tille si possible.",
    parameters={"type": "object", "properties": {
        "bilan": {"type": "string", "description": "Bilan/issue de la crise selon Tille (optionnel)."}},
        "required": []})
async def cellule_crise_fermer(bilan: str = "") -> str:
    from kaley import crise
    return await crise.fermer(bilan)
