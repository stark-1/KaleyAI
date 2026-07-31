# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Authentification Google de Kaley (OAuth, compte compte-assistante).

Kaley accède à SON compte Google (Gmail, Agenda, Drive, Docs, Sheets, Contacts,
Tâches). Le secret client et le jeton vivent dans workspace/google/ (gitignoré).

En mode « Test » côté Google, le jeton expire ~tous les 7 jours : un veilleur
(watch_and_alert) prévient Tille sur Telegram, et la commande /google reauth
permet de tout refaire depuis le chat (auth_url → exchange).

Autorisation manuelle possible aussi :  .venv/bin/python -m kaley.google_auth
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs

from kaley.config import config

log = logging.getLogger("kaley.google")

# Le jeton est rafraîchi/écrit depuis plusieurs threads (heartbeat mail + agenda
# + outils, tous via asyncio.to_thread) : un verrou sérialise refresh + écriture.
_TOKEN_LOCK = threading.Lock()


def _atomic_write(path, text: str) -> None:
    """Écrit via un fichier temporaire + os.replace : pas de token.json tronqué
    si deux threads écrivent en même temps (ou si on est interrompu)."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/contacts",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/presentations",
    # Google Photos : upload + lecture des médias CRÉÉS PAR L'APP uniquement
    # (restriction Google 2025 ; suffit pour « les photos de Kaley »).
    "https://www.googleapis.com/auth/photoslibrary.appendonly",
    "https://www.googleapis.com/auth/photoslibrary.readonly.appcreateddata",
    "https://www.googleapis.com/auth/photoslibrary.edit.appcreateddata",  # retirer d'un album
]
REDIRECT_URI = "http://localhost:8765/"
EXPIRY_DAYS = 7          # règle Google pour les apps en mode Test
WARN_DAYS = 6            # on prévient un jour avant

_DIR = config.workspace / "google"
CLIENT_SECRET = _DIR / "client_secret.json"
TOKEN = _DIR / "token.json"
META = _DIR / "meta.json"
VERIFIER = _DIR / ".verifier"

_bot = None
_owner_chat_id = None


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def is_configured() -> bool:
    return TOKEN.exists()


# ── jeton / credentials ──
def _save_token(creds) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    with _TOKEN_LOCK:
        _atomic_write(TOKEN, creds.to_json())
        _atomic_write(META, json.dumps({"granted_at": datetime.now(timezone.utc).isoformat()}))


def get_credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    if not TOKEN.exists():
        raise RuntimeError("Pas de jeton Google — /google reauth")
    # Sérialise refresh + écriture : deux threads ne corrompent pas token.json.
    with _TOKEN_LOCK:
        creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())      # lève RefreshError si le refresh_token est mort
                _atomic_write(TOKEN, creds.to_json())
            else:
                raise RuntimeError("Jeton Google invalide — /google reauth")
    return creds


def service(api: str, version: str):
    from googleapiclient.discovery import build
    return build(api, version, credentials=get_credentials(), cache_discovery=False)


def token_age_days() -> float | None:
    try:
        granted = json.loads(META.read_text())["granted_at"]
        return (datetime.now(timezone.utc) - datetime.fromisoformat(granted)).total_seconds() / 86400
    except Exception:  # noqa: BLE001
        return None


def account_email() -> str:
    try:
        return service("gmail", "v1").users().getProfile(userId="me").execute().get("emailAddress", "?")
    except Exception:  # noqa: BLE001
        return "?"


def status() -> dict:
    if not TOKEN.exists():
        return {"configured": False}
    age = token_age_days()
    alive = True
    try:
        get_credentials()
    except Exception:  # noqa: BLE001
        alive = False
    left = None if age is None else max(0, EXPIRY_DAYS - age)
    return {"configured": True, "alive": alive, "age_days": age, "days_left": left}


# ── flux OAuth (réutilisable : CLI + Telegram) ──
def auth_url() -> str:
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not CLIENT_SECRET.exists():
        raise RuntimeError(f"client_secret.json manquant dans {_DIR}")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    flow.redirect_uri = REDIRECT_URI
    url, _ = flow.authorization_url(prompt="consent", access_type="offline",
                                    include_granted_scopes="true")
    _DIR.mkdir(parents=True, exist_ok=True)
    VERIFIER.write_text(flow.code_verifier)
    return url


def exchange(redirect_or_code: str) -> str:
    """Échange le code (ou l'URL de redirection) contre un jeton. Renvoie l'email."""
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    from google_auth_oauthlib.flow import InstalledAppFlow
    s = redirect_or_code.strip()
    code = parse_qs(urlparse(s).query).get("code", [s])[0]
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    flow.redirect_uri = REDIRECT_URI
    if VERIFIER.exists():
        flow.code_verifier = VERIFIER.read_text().strip()
    flow.fetch_token(code=code)
    _save_token(flow.credentials)
    VERIFIER.unlink(missing_ok=True)
    return account_email()


# ── veilleur : prévenir Tille avant/à l'expiration ──
async def watch_and_alert() -> None:
    import asyncio
    from datetime import date
    from kaley.db import get_db
    if not TOKEN.exists() or _bot is None or _owner_chat_id is None:
        return
    # On alerte UNIQUEMENT si le refresh échoue réellement (jeton mort). L'ancien
    # rappel « âge >= 6 j → reauth hebdo » était un faux positif : le jeton refresh
    # 14 j+ sans souci (la règle « mode Test = 7 j » ne s'applique pas ici).
    try:
        await asyncio.to_thread(get_credentials)   # refresh : teste si le jeton vit encore
        return                                      # OK → rien à signaler
    except Exception:  # noqa: BLE001
        pass
    db = get_db()
    key = f"google_reauth:{date.today().isoformat()}"
    if db.already_alerted(key, within_hours=20):
        return
    db.record_alert(key)
    try:
        await _bot.send_message(
            _owner_chat_id,
            "🔑 Reconnexion Google nécessaire (le refresh du jeton a échoué). Tape **/google reauth**.")
    except Exception as exc:  # noqa: BLE001
        log.warning("Alerte Google impossible : %s", exc)


def _grant() -> None:
    """Autorisation interactive en ligne de commande."""
    url = auth_url()
    print("\n1) Ouvre ce lien (connecté au compte de l'assistante) :\n\n" + url)
    print("\n2) Autorise (app non vérifiée → Avancé → Accéder à Kaley).")
    print("3) Copie l'URL http://localhost:8765/... de redirection.\n")
    resp = input("Colle l'URL (ou le code) : ").strip()
    print(f"\n✅ Reconnectée : {exchange(resp)}")


if __name__ == "__main__":
    _grant()
