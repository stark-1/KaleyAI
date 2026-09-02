# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Sécurité téléphonie : signature Twilio + whitelist du propriétaire.

- valid_signature : vérifie que la requête vient BIEN de Twilio (HMAC-SHA1 signé
  avec l'auth token). Empêche n'importe qui d'appeler le webhook.
- is_owner : Kaley ne répond qu'au numéro de Tille (comme la whitelist Telegram).
"""
from __future__ import annotations

import os

import base64
import hashlib
import hmac
import logging
import re

from kaley.telephony import settings

log = logging.getLogger("kaley.telephony.security")


def valid_signature(full_url: str, params: dict[str, str], signature: str) -> bool:
    """Reproduit l'algorithme Twilio : URL complète + params triés, HMAC-SHA1, base64."""
    token = settings.auth_token()
    if not token:
        return False
    payload = full_url
    for k in sorted(params):
        payload += k + params[k]
    mac = hmac.new(token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1)
    expected = base64.b64encode(mac.digest()).decode("ascii")
    return hmac.compare_digest(expected, signature or "")


def _digits(num: str) -> str:
    return re.sub(r"\D", "", num or "")


def _e164_digits(num: str, country: str = "") -> str:
    """Chiffres d'un numéro, NORMALISÉS en E.164 quand c'est possible.

    Twilio envoie toujours du E.164 (« +33612345678 »). Si le propriétaire a
    configuré son numéro au format NATIONAL (« 06 12 34 56 78 »), il n'a que
    10 chiffres et la comparaison échouait — Kaley ignorait ses propres appels,
    sans message compréhensible (audit 27/07). On convertit « 0X… » en
    « <indicatif>X… » via TELEPHONY_COUNTRY_CODE (défaut 33)."""
    d = _digits(num)
    if not d:
        return ""
    raw = (num or "").strip()
    if raw.startswith("+") or d.startswith("00"):
        return d.lstrip("0") if d.startswith("00") else d
    # Format national « 0X… » → indicatif pays + X…
    if d.startswith("0") and len(d) >= 9:
        cc = (country or os.environ.get("TELEPHONY_COUNTRY_CODE", "33")).strip().lstrip("+")
        if cc.isdigit():
            return cc + d[1:]
    return d


def is_owner(number: str) -> bool:
    """Le numéro appelant est-il celui du propriétaire ?

    Comparaison sur la forme E.164 (indicatif compris) : les deux côtés sont
    normalisés, donc « 0612345678 » configuré et « +33612345678 » reçu se
    reconnaissent. Fail-closed : au moindre doute, on refuse."""
    owner = _e164_digits(settings.owner_number())
    caller = _e164_digits(number)
    if not owner or not caller:
        return False
    if owner == caller:
        return True
    # Filet : suffixe LONG (≥11 chiffres) pour tolérer un formatage exotique
    # sans faire matcher deux pays différents sur les 9 derniers chiffres.
    return len(owner) >= 11 and len(caller) >= 11 and owner[-11:] == caller[-11:]
