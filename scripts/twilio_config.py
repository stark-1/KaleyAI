#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Configure les webhooks Twilio (SMS + Voix) du numéro vers l'URL publique.

À lancer UNE FOIS que le tunnel (Tailscale Funnel / autre) est actif et fournit
une URL HTTPS stable :

    python scripts/twilio_config.py https://kaley.ton-tailnet.ts.net
    # (ou, si TELEPHONY_PUBLIC_URL est déjà dans .env :)
    python scripts/twilio_config.py

Pointe : <URL>/sms (SMS entrants) et <URL>/voice (appels entrants).
"""
from __future__ import annotations

import base64
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

import kaley.config  # noqa: F401 — charge .env
from kaley.telephony import settings


def _api(method: str, path: str, data: dict | None = None):
    sid, tok = settings.account_sid(), settings.auth_token()
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/{path}"
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, data=body, method=method)
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{tok}".encode()).decode())
    if data:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8", "replace"))


def main() -> int:
    if not settings.configured():
        print("❌ Twilio non configuré (.env)."); return 1
    base = (sys.argv[1] if len(sys.argv) > 1 else settings.public_url()).rstrip("/")
    if not base.startswith("https://"):
        print(f"❌ URL publique HTTPS requise (reçu : {base!r})."); return 1
    num = settings.number()
    code, d = _api("GET", "IncomingPhoneNumbers.json?PhoneNumber=" + urllib.parse.quote(num))
    items = d.get("incoming_phone_numbers", []) if isinstance(d, dict) else []
    if not items:
        print(f"❌ Numéro {num} introuvable sur le compte."); return 1
    psid = items[0]["sid"]
    code, d = _api("POST", f"IncomingPhoneNumbers/{psid}.json", {
        "SmsUrl": base + "/sms", "SmsMethod": "POST",
        "VoiceUrl": base + "/voice", "VoiceMethod": "POST"})
    if code < 300:
        print("✅ Webhooks Twilio configurés :")
        print("   SMS  ->", d.get("sms_url"))
        print("   Voix ->", d.get("voice_url"))
        print("\nPense à mettre TELEPHONY_PUBLIC_URL dans .env puis :")
        print("   systemctl --user restart kaley-telephony.service")
        return 0
    print("❌ Échec :", code, d)
    return 1


if __name__ == "__main__":
    sys.exit(main())
