# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Portail de confirmation — un outil demande un OUI/NON à Tille et l'attend.

Utilisé pour les actions conséquentes du navigateur (clic, saisie, soumission,
téléchargement) : l'outil appelle ``await ask("...")`` ; Kaley envoie un message
Telegram avec deux boutons ; l'outil reste en pause jusqu'à la réponse (ou un
timeout, qui vaut « non »). Mécanique : une Future par demande, résolue par un
CallbackQueryHandler côté bot.
"""
from __future__ import annotations

import asyncio
import logging

log = logging.getLogger("kaley.confirm")

_bot = None
_owner_chat_id = None
_pending: dict[str, asyncio.Future] = {}
_seq = 0
_asker = None   # canal de confirmation alternatif (ex. console terminal) : async (q)->bool


def set_runtime(bot, owner_chat_id) -> None:
    global _bot, _owner_chat_id
    _bot, _owner_chat_id = bot, owner_chat_id


def set_asker(fn) -> None:
    """Remplace le canal de confirmation par un callback async (question)->bool.
    Utilisé par la console terminal pour demander OUI/NON dans le terminal au lieu
    de Telegram. Passer None restaure le canal Telegram."""
    global _asker
    _asker = fn


async def ask(question: str, timeout: float = 600.0) -> bool:
    """Demande une confirmation à Tille. Renvoie True si OUI, False sinon
    (refus, timeout, ou bot non configuré → on n'agit PAS par défaut)."""
    global _seq
    if _asker is not None:
        try:
            return bool(await _asker(question))
        except Exception as exc:  # noqa: BLE001
            log.warning("Confirmation (canal alternatif) échouée : %s — refus.", exc)
            return False
    if _bot is None or _owner_chat_id is None:
        log.warning("Confirmation impossible (bot non prêt) — action refusée par défaut.")
        return False
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    _seq += 1
    cid = f"c{_seq}"
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()
    _pending[cid] = fut
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Oui", callback_data=f"cfm:{cid}:1"),
        InlineKeyboardButton("❌ Non", callback_data=f"cfm:{cid}:0"),
    ]])
    try:
        await _bot.send_message(_owner_chat_id, f"🔐 Confirmation requise :\n{question}",
                                reply_markup=kb)
    except Exception as exc:  # noqa: BLE001
        _pending.pop(cid, None)
        log.warning("Envoi confirmation impossible : %s", exc)
        return False
    try:
        return bool(await asyncio.wait_for(fut, timeout=timeout))
    except asyncio.TimeoutError:
        return False
    finally:
        _pending.pop(cid, None)


async def handle_callback(update, ctx) -> None:
    """CallbackQueryHandler : résout la Future quand Tille tape Oui/Non."""
    q = update.callback_query
    if q is None:
        return
    data = q.data or ""
    if not data.startswith("cfm:"):
        return
    # Seul le propriétaire décide. Par défaut on REFUSE si on ne peut pas
    # prouver l'origine (q.message absent sur les vieux callbacks).
    if _owner_chat_id is not None and (q.message is None or q.message.chat_id != _owner_chat_id):
        return await q.answer("Non autorisé.")
    try:
        _, cid, val = data.split(":")
    except ValueError:
        return await q.answer()
    decided = (val == "1")
    fut = _pending.get(cid)
    if fut is None or fut.done():
        # Demande déjà résolue ou expirée (timeout) : ne pas faire croire à une validation.
        await q.answer("Demande expirée ou déjà traitée.")
        try:
            await q.edit_message_text("⌛ Demande expirée (déjà traitée ou trop tard).")
        except Exception:  # noqa: BLE001
            pass
        return
    fut.set_result(decided)
    await q.answer("Confirmé" if decided else "Refusé")
    try:
        await q.edit_message_text(("✅ Confirmé." if decided else "❌ Refusé.")
                                  + " (action " + ("validée)" if decided else "annulée)"))
    except Exception:  # noqa: BLE001
        pass
