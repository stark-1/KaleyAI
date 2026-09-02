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

# Indice de PATIENCE par contexte (correcteur exigeant 16/08) : un webhook Twilio
# classique/SMS meurt à ~15 s — attendre 600 s y tuait le tour. 0 = envoyer les
# boutons puis répondre tout de suite « pas encore validé » ; None = défaut.
import contextvars
_timeout_hint: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "confirm_timeout_hint", default=None)


def timeout_hint(seconds: float | None):
    """Contexte : with confirm.timeout_hint(60): … — borne l'attente des ask()."""
    class _Ctx:
        def __enter__(self):
            self._tok = _timeout_hint.set(seconds)
        def __exit__(self, *a):
            _timeout_hint.reset(self._tok)
    return _Ctx()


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
        # Process SANS bot (téléphonie, dashboard) — revue 16/08 bis : avant, on
        # répondait « refusé » sans JAMAIS demander à Tille (le double contrôle
        # pendant un appel était impossible par construction). Désormais : les
        # boutons partent par l'API HTTP, le clic est traité par le CERVEAU qui
        # écrit la réponse en base, et on la lit ici. Fail-closed inchangé.
        return await _ask_cross_process(question, timeout)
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


async def _ask_cross_process(question: str, timeout: float) -> bool:
    """Question posée DEPUIS un process sans bot : ligne en base + boutons par
    HTTP ; le cerveau (handle_callback, préfixe cfx) écrit yes/no ; on scrute."""
    from kaley.config import config
    from kaley.db import get_db, now_iso
    if not config.telegram_token or config.owner_chat_id is None:
        log.warning("Confirmation impossible (ni bot ni token) — refus par défaut.")
        return False
    db = get_db()
    try:      # purge opportuniste (la table ne doit pas grossir sans fin)
        from datetime import datetime, timedelta, timezone
        vieux = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        db.execute("DELETE FROM confirmations WHERE created_at < ?", (vieux,))
    except Exception:  # noqa: BLE001
        pass
    cid = db.execute("INSERT INTO confirmations(created_at, question, status) "
                     "VALUES (?,?, 'pending')", (now_iso(), question)).lastrowid
    import httpx
    kb = {"inline_keyboard": [[
        {"text": "✅ Oui", "callback_data": f"cfx:{cid}:1"},
        {"text": "❌ Non", "callback_data": f"cfx:{cid}:0"},
    ]]}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(
                f"https://api.telegram.org/bot{config.telegram_token}/sendMessage",
                json={"chat_id": config.owner_chat_id,
                      "text": f"🔐 Confirmation requise :\n{question}",
                      "reply_markup": kb})
        if r.status_code != 200:
            log.warning("Confirmation inter-process : envoi KO (%s) — refus.", r.status_code)
            return False
    except Exception as exc:  # noqa: BLE001
        log.warning("Confirmation inter-process : envoi KO (%s) — refus.", exc)
        return False
    hint = _timeout_hint.get()
    attente = timeout if hint is None else min(timeout, hint)
    deadline = asyncio.get_running_loop().time() + attente
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(2.0)
        row = get_db().query_one("SELECT status FROM confirmations WHERE id=?", (cid,))
        if row and row["status"] in ("yes", "no"):
            return row["status"] == "yes"
    # Timeout = refus (fail-closed) — et on EXPIRE la ligne : un clic tardif ne
    # doit plus afficher « ✅ Confirmé » pour une action jamais faite (mensonge
    # attrapé par le correcteur exigeant 16/08).
    get_db().execute("UPDATE confirmations SET status='expired' "
                     "WHERE id=? AND status='pending'", (cid,))
    return False


async def handle_callback(update, ctx) -> None:
    """CallbackQueryHandler : résout la Future quand Tille tape Oui/Non.
    Préfixe cfm = Future locale (cerveau) ; cfx = confirmation INTER-PROCESS
    (posée par la téléphonie/le dashboard, réponse écrite en base)."""
    q = update.callback_query
    if q is None:
        return
    data = q.data or ""
    if data.startswith("cfx:"):
        if _owner_chat_id is not None and (q.message is None or q.message.chat_id != _owner_chat_id):
            return await q.answer("Non autorisé.")
        try:
            _, cid, val = data.split(":")
            from kaley.db import get_db
            cur = get_db().execute(
                "UPDATE confirmations SET status=? WHERE id=? AND status='pending'",
                ("yes" if val == "1" else "no", int(cid)))
            fraiche = cur.rowcount == 1
        except Exception:  # noqa: BLE001
            return await q.answer("Erreur.")
        await q.answer("Confirmé" if val == "1" else "Refusé")
        try:
            await q.edit_message_text(
                ("✅ Confirmé." if val == "1" else "❌ Refusé.") if fraiche
                else "⌛ Demande expirée (déjà traitée ou trop tard).")
        except Exception:  # noqa: BLE001
            pass
        return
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
