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


# Codes d'erreur Twilio fréquents → explication actionnable (les numéros
# ÉTRANGERS déclenchent surtout 21408/21215 : permissions géographiques).
_TWILIO_ERRORS = {
    21408: "destination NON AUTORISÉE pour les SMS (Twilio Console → Messaging "
           "Geographic Permissions : activer le pays du destinataire)",
    21215: "destination NON AUTORISÉE pour les appels (Twilio Console → Voice "
           "Geographic Permissions : activer le pays du destinataire)",
    21211: "numéro de destinataire INVALIDE (vérifier le format +indicatif…)",
    21614: "numéro invalide pour recevoir des SMS (fixe ? mauvais indicatif ?)",
    21606: "le numéro Twilio expéditeur ne peut pas émettre vers cette destination",
}


def explain_http_error(exc) -> str:
    """Corps d'erreur Twilio (JSON) → message en clair. Robuste : au pire,
    renvoie le libellé HTTP d'origine."""
    try:
        import json
        payload = json.loads(exc.read().decode("utf-8", "replace"))
        code, msg = payload.get("code"), payload.get("message", "")
        known = _TWILIO_ERRORS.get(code)
        if known:
            return f"Twilio {code} : {known}"
        if code or msg:
            return f"Twilio {code} : {msg}"
    except Exception:  # noqa: BLE001
        pass
    return f"Twilio HTTP {getattr(exc, 'code', '?')} : {getattr(exc, 'reason', exc)}"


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
    try:
        with urllib.request.urlopen(req, timeout=20) as r:   # noqa: S310 (host fixe api.twilio.com)
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        # Sans ça, l'appelant ne voit que « HTTP Error 400 » — illisible, surtout
        # pour un envoi à l'étranger bloqué par les permissions géographiques.
        raise RuntimeError(explain_http_error(exc)) from exc


def send_sms(to: str, body: str) -> str:
    """Envoie un SMS. Renvoie la réponse brute Twilio (JSON) ou lève."""
    return _post("Messages.json", {"To": to, "From": settings.number(), "Body": body[:1500]})


def call_and_say(to: str, message: str) -> str:
    """Appelle `to` et fait dire `message` par Kaley (TwiML inline).

    ⚖️ AI Act art. 50 : pour un TIERS, l'annonce IA complète précède toujours le
    message. Pour le PROPRIÉTAIRE (exemption « évidence », 50(1) — il a déployé
    l'assistante lui-même), intro courte : chaque seconde d'appel est facturée."""
    from kaley.telephony import security
    if security.is_owner(to):
        intro = settings.owner_intro()
        # Pas de doublon si le message commence déjà par « Ici Kaley… ».
        if intro and message.strip().lower().startswith(intro.strip().lower().rstrip(".")):
            intro = ""
    else:
        intro = settings.ai_disclosure()
    say = f"{intro} {message[:1000]}".strip()
    twiml = (f'<Response><Say language="fr-FR" voice="{settings.voice()}">'
             f'{escape(say)}</Say></Response>')
    return _post("Calls.json", {"To": to, "From": settings.number(), "Twiml": twiml})
