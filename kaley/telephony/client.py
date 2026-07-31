# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Sortant Twilio : Kaley t'écrit un SMS ou t'appelle. API REST via urllib (0 dép).

    from kaley.telephony import client
    client.send_sms("+33...", "Coucou, ton rapport est prêt.")
    client.call_and_say("+33...", "Rappel : rendez-vous dans 15 minutes.")
"""
from __future__ import annotations

import base64
import logging
import urllib.parse
import urllib.request
from xml.sax.saxutils import escape

from kaley.telephony import settings

log = logging.getLogger("kaley.telephony.client")


def _post(resource: str, data: dict[str, str]) -> str:
    sid, token = settings.account_sid(), settings.auth_token()
    if not (sid and token):
        raise RuntimeError("Twilio non configuré (TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN).")
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/{resource}"
    body = urllib.parse.urlencode(data).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode("ascii")
    req.add_header("Authorization", f"Basic {auth}")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    with urllib.request.urlopen(req, timeout=20) as r:   # noqa: S310 (host fixe api.twilio.com)
        return r.read().decode("utf-8", "replace")


def send_sms(to: str, body: str) -> str:
    """Envoie un SMS. Renvoie la réponse brute Twilio (JSON) ou lève."""
    return _post("Messages.json", {"To": to, "From": settings.number(), "Body": body[:1500]})


def call_and_say(to: str, message: str) -> str:
    """Appelle `to` et fait dire `message` par Kaley (TwiML inline)."""
    # ⚖️ AI Act art. 50 : l'annonce précède TOUJOURS le message, y compris en
    # sortant — c'est là que l'interlocuteur est le plus souvent un tiers.
    twiml = (f'<Response><Say language="fr-FR" voice="{settings.voice()}">'
             f'{escape(settings.ai_disclosure())} {escape(message[:1000])}</Say></Response>')
    return _post("Calls.json", {"To": to, "From": settings.number(), "Twiml": twiml})
