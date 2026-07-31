# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Réglages téléphonie (Twilio) — lus dans l'environnement (.env), jamais en dur.

Variables attendues (dans .env) :
  TWILIO_ACCOUNT_SID   = ACxxxxxxxx...
  TWILIO_AUTH_TOKEN    = xxxxxxxx...
  TWILIO_NUMBER        = +33XXXXXXXXX   (le numéro Twilio de Kaley)
  TWILIO_OWNER_NUMBER  = +33XXXXXXXXX  (TON numéro — seul autorisé)
  TELEPHONY_PUBLIC_URL = https://xxxx.ngrok.io   (l'URL publique du tunnel)
  TELEPHONY_PORT       = 8080           (port local d'écoute, def 8080)
  TELEPHONY_VOICE      = Google.fr-FR-Wavenet-C  (voix TTS Twilio, optionnel)
"""
from __future__ import annotations

import os

# Charge .env même quand le serveur téléphonie tourne dans un process séparé
# (sans importer tout kaley.config). N'écrase pas les variables déjà présentes.
try:
    from pathlib import Path

    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
except Exception:  # noqa: BLE001
    pass


def _env(key: str, default: str = "") -> str:
    return (os.environ.get(key, default) or "").strip()


def account_sid() -> str:   return _env("TWILIO_ACCOUNT_SID")
def auth_token() -> str:     return _env("TWILIO_AUTH_TOKEN")
def number() -> str:         return _env("TWILIO_NUMBER")
def owner_number() -> str:   return _env("TWILIO_OWNER_NUMBER")
def public_url() -> str:     return _env("TELEPHONY_PUBLIC_URL").rstrip("/")
def ai_disclosure() -> str:
    """Annonce obligatoire « vous parlez à une IA » (AI Act, art. 50).

    ⚖️ Applicable depuis le 2 août 2026 : tout système d'IA interagissant
    DIRECTEMENT avec une personne physique doit l'en informer. L'exemption
    open source (art. 2(12)) ne couvre PAS l'article 50. Le texte est
    personnalisable (nom de l'assistante), mais l'annonce elle-même n'est pas
    désactivable : c'est une obligation réglementaire, pas une préférence.
    Sanctions : jusqu'à 15 M€ ou 3 % du CA mondial.
    """
    from kaley.config import config
    default = (f"Bonjour, ici {config.assistant_name}, une assistante "
               "conversationnelle automatisée — vous parlez à une intelligence "
               "artificielle.")
    return _env("TELEPHONY_AI_DISCLOSURE") or default  # jamais vide (AI Act)


def voice() -> str:          return _env("TELEPHONY_VOICE", "Google.fr-FR-Wavenet-C")


def port() -> int:
    try:
        return int(_env("TELEPHONY_PORT", "8080") or 8080)
    except ValueError:
        return 8080


def configured() -> bool:
    """Vrai si les secrets minimaux sont présents."""
    return bool(account_sid() and auth_token() and number())
