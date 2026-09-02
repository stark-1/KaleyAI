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
    """Annonce obligatoire « vous parlez à une IA » (AI Act, art. 50) — TIERS.

    ⚖️ Applicable depuis le 2 août 2026 : tout système d'IA interagissant
    DIRECTEMENT avec une personne physique doit l'en informer. L'exemption
    open source (art. 2(12)) ne couvre PAS l'article 50. Le texte est
    personnalisable (nom de l'assistante), mais l'annonce elle-même n'est pas
    désactivable pour un TIERS : obligation réglementaire, pas une préférence.
    Sanctions : jusqu'à 15 M€ ou 3 % du CA mondial.

    Nuance 50(1) : l'obligation tombe quand c'est « évident » pour un
    interlocuteur normalement informé. Le PROPRIÉTAIRE, qui a lui-même déployé
    l'assistante, sait à qui il parle → ses appels utilisent `owner_intro()`
    (secondes Twilio économisées). Tout autre destinataire garde l'annonce.
    """
    from kaley.config import config
    default = (f"Bonjour, ici {config.assistant_name}, une assistante "
               "conversationnelle automatisée — vous parlez à une intelligence "
               "artificielle.")
    return _env("TELEPHONY_AI_DISCLOSURE") or default  # jamais vide (AI Act)


def owner_intro() -> str:
    """Intro COURTE des appels avec le propriétaire (il sait que c'est une IA) :
    elle se présente, c'est tout. Personnalisable via TELEPHONY_OWNER_INTRO."""
    from kaley.config import config
    return _env("TELEPHONY_OWNER_INTRO") or f"Ici {config.assistant_name}."


def voice() -> str:          return _env("TELEPHONY_VOICE", "Google.fr-FR-Wavenet-C")


# --- Appel TEMPS RÉEL (ConversationRelay) : conversation fluide, interruptible ---
def realtime_enabled() -> bool:
    return _env("KALEY_CALL_REALTIME", "0").strip().lower() in ("1", "true", "yes", "on")


def relay_tts_provider() -> str:
    # ElevenLabs = le rendu le plus naturel (facturé via Twilio, aucune clé en plus).
    return _env("TELEPHONY_RELAY_TTS_PROVIDER", "ElevenLabs")


def relay_voice() -> str:
    # Vide = voix par défaut du fournisseur pour la langue. Sinon id de voix.
    return _env("TELEPHONY_RELAY_VOICE", "")


def ws_token() -> str:
    """Jeton d'accès du WebSocket /relay (le funnel est public : sans jeton
    valide dans l'URL, la connexion est refusée)."""
    return _env("TELEPHONY_WS_TOKEN", "")


def port() -> int:
    try:
        return int(_env("TELEPHONY_PORT", "8080") or 8080)
    except ValueError:
        return 8080


def configured() -> bool:
    """Vrai si les secrets minimaux sont présents."""
    return bool(account_sid() and auth_token() and number())
