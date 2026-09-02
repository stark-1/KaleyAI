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


def _garde_nuit(appel: bool) -> str:
    """Garde-fou DANS l'outil (revue 16/08 bis) : une tâche de fond/étape de
    projet pouvait faire SONNER Tille à 3 h du matin — le DND et la fenêtre
    d'appel ne vivaient que dans notify.escalate, jamais ici. '' = autorisé."""
    import os
    try:
        from kaley import modes
        if modes.dnd_on():
            return ("REFUS : mode « ne pas déranger » actif — utilise Telegram "
                    "(ou envoyer_vocal) à la place.")
    except Exception:  # noqa: BLE001
        pass
    if appel:
        try:
            from kaley import clock
            lo = int(os.environ.get("KALEY_CALL_HOURS_START", "7"))
            hi = int(os.environ.get("KALEY_CALL_HOURS_END", "22"))
            h = clock.now_local().hour
            if not (lo <= h < hi):
                return (f"REFUS : il est {h}h chez Tille (fenêtre d'appel {lo}h-{hi}h) "
                        "— ne le réveille pas. Utilise Telegram ou envoyer_vocal. "
                        "Une urgence VITALE nocturne passe par la cellule de crise "
                        "(niveau critique) : son escalade, elle, peut appeler la nuit.")
        except Exception:  # noqa: BLE001
            pass
    return ""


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
    garde = _garde_nuit(appel=False)
    if garde:
        return garde
    from kaley.telephony import settings, client
    try:
        await asyncio.to_thread(client.send_sms, settings.owner_number(), message)
        return "📲 SMS envoyé à Tille."
    except Exception as exc:  # noqa: BLE001
        log.warning("envoyer_sms KO : %s", exc)
        return f"Échec de l'envoi du SMS : {exc}"


@tool(
    name="appeler",
    description="Appelle Tille au téléphone et lui dit un message vocal — ça fait SONNER son "
                "téléphone. À RÉSERVER aux cas importants/urgents. Pour un simple retour audio/vocal "
                "d'information, NE PAS utiliser ceci : préférer `envoyer_vocal` (note vocale Telegram, "
                "gratuite, sans sonnerie). Va toujours vers SON numéro.",
    parameters={"type": "object", "properties": {
        "message": {"type": "string", "description": "Le message vocal à dire (court, en français)."}},
        "required": ["message"]})
async def appeler(message: str) -> str:
    ok, err = _ready()
    if not ok:
        return err
    garde = _garde_nuit(appel=True)
    if garde:
        return garde
    from kaley.telephony import settings, client
    try:
        await asyncio.to_thread(client.call_and_say, settings.owner_number(), message)
        return "📞 Appel lancé vers Tille."
    except Exception as exc:  # noqa: BLE001
        log.warning("appeler KO : %s", exc)
        return f"Échec de l'appel : {exc}"


@tool(
    name="envoyer_vocal",
    description="Envoie une NOTE VOCALE à Tille sur Telegram : le texte est lu à voix haute et "
                "arrive comme un message audio (gratuit, ne fait PAS sonner le téléphone). C'est LE "
                "bon outil dès que Tille demande une réponse « en audio / en vocal / à l'oral / de "
                "vive voix ». À préférer à `appeler`, réservé lui aux urgences (il fait sonner).",
    parameters={"type": "object", "properties": {
        "message": {"type": "string", "description": "Le texte à dire à voix haute (en français, "
                    "sans markdown ni emoji)."}},
        "required": ["message"]})
async def envoyer_vocal(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return "Rien à dire (message vide)."
    from kaley.config import config
    if not config.telegram_token or config.owner_chat_id is None:
        return "Telegram non configuré : impossible d'envoyer un vocal."
    from kaley import voice
    if not voice.has_voice():
        return "Vocal indisponible (LLM/OpenRouter non configuré)."
    audio = await voice.synthesize(voice.clean_for_speech(text))
    if not audio:
        return "Échec de la synthèse vocale — je n'ai pas pu produire l'audio."
    is_ogg = audio[:4] == b"OggS"
    endpoint, field = ("sendVoice", "voice") if is_ogg else ("sendAudio", "audio")
    fname, mime = ("kaley.ogg", "audio/ogg") if is_ogg else ("kaley.wav", "audio/wav")
    import httpx
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.post(
                f"https://api.telegram.org/bot{config.telegram_token}/{endpoint}",
                data={"chat_id": str(config.owner_chat_id)},
                files={field: (fname, audio, mime)})
        if r.status_code != 200:
            log.warning("envoyer_vocal : HTTP %s (%s)", r.status_code, r.text[:200])
            return f"Échec de l'envoi du vocal (HTTP {r.status_code})."
    except Exception as exc:  # noqa: BLE001
        log.warning("envoyer_vocal KO : %s", exc)
        return f"Échec de l'envoi du vocal : {exc}"
    return "🎙 Note vocale envoyée à Tille sur Telegram."
