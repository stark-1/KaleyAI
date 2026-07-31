# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outils téléphonie : Kaley peut ENVOYER un SMS ou APPELER Tille.

Toujours vers le numéro de Tille (TWILIO_OWNER_NUMBER) — jamais un tiers. Sortant
uniquement (aucune ouverture Internet). L'envoi réseau (urllib) tourne dans un
thread pour ne pas bloquer la boucle asyncio.
"""
from __future__ import annotations

import asyncio
import logging

from kaley.tools import tool

log = logging.getLogger("kaley.tools_telephony")


def _ready() -> tuple[bool, str]:
    from kaley.telephony import settings
    if not settings.configured():
        return False, "Téléphonie non configurée (secrets Twilio absents)."
    if not settings.owner_number():
        return False, "Numéro de Tille inconnu (TWILIO_OWNER_NUMBER)."
    return True, ""


@tool(
    name="envoyer_sms",
    description="Envoie un SMS à Tille sur son téléphone. Utile pour le joindre HORS Telegram "
                "(alerte, rappel, « c'est prêt »). Va toujours vers SON numéro. Sois brève.",
    parameters={"type": "object", "properties": {
        "message": {"type": "string", "description": "Le texte du SMS (court)."}},
        "required": ["message"]})
async def envoyer_sms(message: str) -> str:
    ok, err = _ready()
    if not ok:
        return err
    from kaley.telephony import settings, client
    try:
        await asyncio.to_thread(client.send_sms, settings.owner_number(), message)
        return "📲 SMS envoyé à Tille."
    except Exception as exc:  # noqa: BLE001
        log.warning("envoyer_sms KO : %s", exc)
        return f"Échec de l'envoi du SMS : {exc}"


@tool(
    name="appeler",
    description="Appelle Tille au téléphone et lui dit un message vocal. À RÉSERVER aux cas "
                "importants/urgents (ça fait sonner son téléphone). Va toujours vers SON numéro.",
    parameters={"type": "object", "properties": {
        "message": {"type": "string", "description": "Le message vocal à dire (court, en français)."}},
        "required": ["message"]})
async def appeler(message: str) -> str:
    ok, err = _ready()
    if not ok:
        return err
    from kaley.telephony import settings, client
    try:
        await asyncio.to_thread(client.call_and_say, settings.owner_number(), message)
        return "📞 Appel lancé vers Tille."
    except Exception as exc:  # noqa: BLE001
        log.warning("appeler KO : %s", exc)
        return f"Échec de l'appel : {exc}"
