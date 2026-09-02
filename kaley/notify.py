# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Envoi proactif AVEC trace.

Un message proactif (initiative, digest de tri, relance, prépa, heartbeat…) part
sur Telegram ET est enregistré comme message `assistant` dans la session courante.
Deux effets : (1) si Tille y répond, sa réponse a le contexte ; (2) le message
proactif compte comme activité récente -> la réponse reste dans la MÊME session
(pas de « je n'ai pas le contexte »).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re

log = logging.getLogger("kaley.notify")

_esc_lock = asyncio.Lock()   # sérialise l'escalade (quota SMS/appel /jour) — anti-course


async def push(bot, owner_chat_id, text: str) -> bool:
    """Envoie `text` à Tille et le trace en base (session courante).
    Renvoie True si l'envoi a réussi."""
    if bot is None or owner_chat_id is None or not text:
        return False
    try:  # mode crise : tout message sortant passe au rouge (préfixe 🔴)
        from kaley import crise
        text = crise.decorate(text)
    except Exception:  # noqa: BLE001
        pass
    try:
        from kaley.telegram_bot import split_message
        for chunk in split_message(text):
            await bot.send_message(owner_chat_id, chunk)
    except Exception as exc:  # noqa: BLE001
        log.warning("push : envoi impossible (%s)", exc)
        return False
    try:
        from kaley import sessions
        from kaley.db import get_db
        db = get_db()
        db.add_message("assistant", text, session_id=sessions.current(db))
    except Exception as exc:  # noqa: BLE001
        log.warning("push : trace impossible (%s)", exc)
    return True


async def relay_telegram(text: str) -> bool:
    """Recopie `text` dans le Telegram de Tille via l'API Bot HTTP — fonctionne
    depuis N'IMPORTE quel process (sans instance du bot). Sert au MIROIR des
    canaux : un SMS/appel entrant est affiché dans Telegram, pour tout voir au
    même endroit. Ne trace RIEN en base (l'échange est déjà loggé par respond,
    même session). Désactivable par KALEY_RELAY_TG=0."""
    if os.environ.get("KALEY_RELAY_TG", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    from kaley.config import config
    tok, chat = config.telegram_token, config.owner_chat_id
    if not tok or chat is None or not (text or "").strip():
        return False
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                             json={"chat_id": chat, "text": text[:4000],
                                   "disable_notification": True})
        if r.status_code != 200:
            log.warning("relay_telegram : HTTP %s", r.status_code)
        return r.status_code == 200
    except Exception as exc:  # noqa: BLE001
        log.warning("relay_telegram KO (%s)", exc)
        return False


# ---------------------------------------------------------------------------
# Escalade par canal selon l'enjeu : Telegram (toujours) -> SMS (important) ->
# Appel (critique, en journée seulement). Comme une vraie secrétaire.
# ---------------------------------------------------------------------------
def _int_env(key: str, default: int) -> int:
    try:
        return int(os.environ.get(key, str(default)) or default)
    except ValueError:
        return default


def _esc_state_path():
    from kaley.config import config
    return config.workspace / "escalate_state.json"


def _esc_load(day: str) -> dict:
    try:
        st = json.loads(_esc_state_path().read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st = {}
    if st.get("date") != day:
        st = {"date": day, "sms": 0, "call": 0}
    return st


def _esc_save(st: dict) -> None:
    try:
        _esc_state_path().write_text(json.dumps(st), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _for_speech(text: str) -> str:
    """Nettoie un texte pour la synthèse vocale (retire emojis/markdown)."""
    t = re.sub(r"[*_`#>|]", " ", text)
    t = "".join(ch for ch in t if ch.isalnum() or ch in " .,;:!?'’\"()/-\néàâäîïôöùûüçœÉÀÂÄÎÏÔÖÙÛÜÇŒ")
    return re.sub(r"\s+", " ", t).strip()


async def escalate(bot, owner_chat_id, text: str, level: str = "normal", *, spoken: str | None = None) -> bool:
    """Envoie `text` sur Telegram (toujours). Si `level` est 'important' -> aussi
    SMS ; si 'critical' -> aussi appel (7h-22h seulement). Garde-fous : DND,
    téléphonie configurée, quotas/jour. Renvoie le résultat de l'envoi Telegram.
    """
    sent = await push(bot, owner_chat_id, text)
    if level not in ("important", "critical"):
        return sent
    try:
        from kaley import modes
        if modes.dnd_on():
            return sent          # ne pas déranger : pas de SMS/appel
    except Exception:  # noqa: BLE001
        pass
    try:
        from kaley.telephony import client, settings
        if not settings.configured() or not settings.owner_number():
            return sent          # téléphonie absente -> Telegram a suffi
        from kaley import clock
        # Verrou : deux escalades quasi-simultanées ne doivent pas dépasser le quota/jour.
        async with _esc_lock:
            now = clock.now_local()
            st = _esc_load(now.strftime("%Y-%m-%d"))
            to = settings.owner_number()
            # SMS : important + critique (aussi le "message" qui reste si l'appel est raté)
            if st.get("sms", 0) < _int_env("KALEY_ESC_SMS_MAX", 5):
                try:
                    await asyncio.to_thread(client.send_sms, to, text[:1400])
                    st["sms"] = st.get("sms", 0) + 1
                except Exception as exc:  # noqa: BLE001
                    log.warning("escalate : SMS KO (%s)", exc)
            # Appel : critique seulement, en journée — SAUF cellule de crise
            # ACTIVE (correcteur exigeant 16/08 : aucun chemin d'urgence vitale
            # nocturne n'existait, contrairement à ce que les messages promettaient).
            if level == "critical":
                lo, hi = _int_env("KALEY_CALL_HOURS_START", 7), _int_env("KALEY_CALL_HOURS_END", 22)
                nuit_ok = False
                try:
                    from kaley import crise as _crise
                    nuit_ok = _crise.is_active()
                except Exception:  # noqa: BLE001
                    pass
                if (lo <= now.hour < hi or nuit_ok) and st.get("call", 0) < _int_env("KALEY_ESC_CALL_MAX", 3):
                    try:
                        await asyncio.to_thread(client.call_and_say, to, _for_speech(spoken or text)[:800])
                        st["call"] = st.get("call", 0) + 1
                    except Exception as exc:  # noqa: BLE001
                        log.warning("escalate : appel KO (%s)", exc)
            _esc_save(st)
    except Exception as exc:  # noqa: BLE001
        log.warning("escalate : canaux intrusifs KO (%s)", exc)
    return sent
