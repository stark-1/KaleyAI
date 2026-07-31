# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur webhook téléphonie de Kaley (Twilio) — SMS + Voix.

Sur starlette/uvicorn (déjà installés). Réutilise le CERVEAU de Kaley
(get_agent().respond) → elle répond par SMS/appel avec sa mémoire et ses outils.

Routes :
  GET  /health        — sonde
  POST /sms           — SMS entrant  -> réponse SMS (TwiML <Message>)
  POST /voice         — appel entrant -> demande de parler (<Gather speech>)
  POST /voice/handle  — parole transcrite -> réponse vocale (<Say>) + relance
  WS   /media         — Media Streams (temps réel « omni ») — SCAFFOLD à brancher

Lancement :
  TELEPHONY_PORT=8080 python -m kaley.telephony.server
puis exposer via tunnel (ngrok http 8080) et configurer les webhooks Twilio
vers  <URL_PUBLIQUE>/sms  et  <URL_PUBLIQUE>/voice .

Sécurité : signature Twilio vérifiée + seul TWILIO_OWNER_NUMBER est servi.
"""
from __future__ import annotations

import json
import logging
import os
import time
from collections import deque
from xml.sax.saxutils import escape

from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route, WebSocketRoute

from kaley.telephony import security, settings

log = logging.getLogger("kaley.telephony.server")

_XML = '<?xml version="1.0" encoding="UTF-8"?>'

# --- Anti-flood : fenêtre glissante par IP (défense DoS/abus, avant tout traitement).
_HITS: dict[str, deque] = {}
_RL_WINDOW = 60.0


def _rl_max() -> int:
    try:
        return int(os.environ.get("TELEPHONY_RATE_MAX", "60") or 60)
    except ValueError:
        return 60


def _client_ip(request) -> str:
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return getattr(request.client, "host", "?") or "?"


def _rate_ok(ip: str) -> bool:
    now = time.monotonic()
    dq = _HITS.setdefault(ip, deque())
    while dq and now - dq[0] > _RL_WINDOW:
        dq.popleft()
    if len(_HITS) > 4096:      # évite une croissance sans fin (X-Forwarded-For variés)
        for k in [k for k, d in _HITS.items() if not d]:
            del _HITS[k]
    if len(dq) >= _rl_max():
        return False
    dq.append(now)
    return True


def _ip_allowed(ip: str) -> bool:
    """Optionnel : si TELEPHONY_TRUST_IPS est défini, n'accepte que ces IP (CIDR)."""
    trust = (os.environ.get("TELEPHONY_TRUST_IPS", "") or "").strip()
    if not trust:
        return True   # non configuré -> on s'appuie sur la signature Twilio
    import ipaddress
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for net in trust.split(","):
        net = net.strip()
        try:
            if addr in ipaddress.ip_network(net, strict=False):
                return True
        except ValueError:
            continue
    return False


def _twiml(inner: str, background=None) -> Response:
    return Response(f"{_XML}<Response>{inner}</Response>", media_type="text/xml",
                    background=background)


def _relay(text: str):
    """BackgroundTask : recopie un échange SMS/appel dans Telegram (miroir), sans
    ralentir la réponse Twilio. Silencieux si le relais est coupé."""
    from kaley.notify import relay_telegram
    return BackgroundTask(relay_telegram, text)


async def _form(request):
    form = await request.form()
    return {k: str(v) for k, v in form.items()}


def _check(request, params: dict) -> bool:
    """IP autorisée (optionnel) + signature Twilio. Fail-closed."""
    ip = _client_ip(request)
    if not _ip_allowed(ip):
        log.warning("IP non autorisée sur %s : %s", request.url.path, ip)
        return False
    sig = request.headers.get("X-Twilio-Signature", "")
    base = settings.public_url() or str(request.base_url).rstrip("/")
    full_url = base + request.url.path
    ok = security.valid_signature(full_url, params, sig)
    if not ok:
        log.warning("Signature Twilio invalide sur %s", request.url.path)
    return ok


def _flooding(request) -> bool:
    return not _rate_ok(_client_ip(request))


# Sur les canaux téléphonie, la réponse EST déjà le SMS / la voix : on retire les
# outils d'auto-envoi pour éviter un double envoi ou une confusion.
_CHANNEL_EXCLUDE = {"envoyer_sms", "appeler"}


async def _reason(prefix: str, text: str, channel: str = "sms") -> str:
    from kaley.agent import get_agent
    try:
        return await get_agent().respond(f"{prefix} {text}".strip(),
                                         exclude_tools=_CHANNEL_EXCLUDE, channel=channel)
    except Exception as exc:  # noqa: BLE001
        log.warning("respond KO (%s) : %s", prefix, exc)
        return "Désolée, j'ai eu un souci technique. Réessaie."


# --------------------------------------------------------------------------- SMS
async def sms(request):
    if _flooding(request):
        return PlainTextResponse("slow down", status_code=429)
    params = await _form(request)
    if not _check(request, params):
        return PlainTextResponse("forbidden", status_code=403)
    frm = params.get("From", "")
    if not security.is_owner(frm):
        log.info("SMS d'un numéro non autorisé (%s) ignoré.", frm[-4:])
        return _twiml("")   # silence : on ne répond pas aux inconnus
    body = params.get("Body", "").strip()
    reply = await _reason("[SMS reçu de Tille — réponds-lui directement, ta réponse "
                          "lui sera envoyée par SMS. Sois concise.]", body)
    mirror = f"📩 SMS\n🧑 Toi : {body}\n💬 Kaley : {reply}"
    return _twiml(f"<Message>{escape(reply[:1500])}</Message>", background=_relay(mirror))


# ------------------------------------------------------------------------- VOICE
async def voice(request):
    if _flooding(request):
        return PlainTextResponse("slow down", status_code=429)
    params = await _form(request)
    if not _check(request, params):
        return PlainTextResponse("forbidden", status_code=403)
    if not security.is_owner(params.get("From", "")):
        return _twiml(f'<Say language="fr-FR" voice="{settings.voice()}">'
                      "Désolée, je ne réponds qu'à mon propriétaire.</Say><Hangup/>")
    # ⚖️ AI Act art. 50 : l'interlocuteur DOIT savoir qu'il parle à une IA.
    # Annonce non désactivable (obligation réglementaire, pas une préférence).
    g = (f'<Gather input="speech" language="fr-FR" speechTimeout="auto" '
         f'action="/voice/handle" method="POST">'
         f'<Say language="fr-FR" voice="{settings.voice()}">'
         f"{settings.ai_disclosure()} Je t'écoute.</Say></Gather>"
         '<Redirect method="POST">/voice</Redirect>')
    return _twiml(g)


async def voice_handle(request):
    if _flooding(request):
        return PlainTextResponse("slow down", status_code=429)
    params = await _form(request)
    if not _check(request, params):
        return PlainTextResponse("forbidden", status_code=403)
    if not security.is_owner(params.get("From", "")):
        return _twiml("<Hangup/>")
    speech = params.get("SpeechResult", "").strip()
    v = settings.voice()
    if not speech:
        return _twiml(f'<Say language="fr-FR" voice="{v}">Je n\'ai pas entendu, '
                      'redis-moi ?</Say><Redirect method="POST">/voice</Redirect>')
    reply = await _reason("[Appel de Tille — ta réponse sera dite à voix haute, sois "
                          "brève et naturelle]", speech, channel="appel")
    mirror = f"📞 Appel\n🧑 Toi : {speech}\n💬 Kaley : {reply}"
    return _twiml(
        f'<Say language="fr-FR" voice="{v}">{escape(reply[:1000])}</Say>'
        f'<Gather input="speech" language="fr-FR" speechTimeout="auto" '
        f'action="/voice/handle" method="POST"/>'
        '<Redirect method="POST">/voice</Redirect>',
        background=_relay(mirror))


# ------------------------------------------------- MEDIA STREAMS (temps réel) —
async def media(websocket):
    """WebSocket Twilio Media Streams : audio μ-law 8 kHz bidirectionnel.

    SCAFFOLD : accepte le flux et log les events. À BRANCHER sur Gemini Live /
    OpenAI Realtime (STT<->LLM<->TTS full-duplex + barge-in) pour l'« omni ».
    """
    await websocket.accept()
    stream_sid = None
    try:
        while True:
            raw = await websocket.receive_text()
            ev = json.loads(raw)
            kind = ev.get("event")
            if kind == "start":
                stream_sid = ev.get("start", {}).get("streamSid")
                log.info("Media Stream démarré : %s", stream_sid)
            elif kind == "media":
                # ev["media"]["payload"] = audio base64 μ-law 8k
                # TODO: pousser vers le modèle realtime, récupérer l'audio, renvoyer
                #   await websocket.send_text(json.dumps({"event":"media",
                #       "streamSid": stream_sid, "media": {"payload": <b64>}}))
                pass
            elif kind == "stop":
                log.info("Media Stream arrêté : %s", stream_sid)
                break
    except Exception as exc:  # noqa: BLE001
        log.info("Media Stream fermé : %s", exc)


async def health(request):
    return PlainTextResponse("ok")   # jamais de fuite d'état/config


app = Starlette(routes=[
    Route("/health", health, methods=["GET"]),
    Route("/sms", sms, methods=["POST"]),
    Route("/voice", voice, methods=["POST"]),
    Route("/voice/handle", voice_handle, methods=["POST"]),
    WebSocketRoute("/media", media),
])


def main() -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO)
    if not settings.configured():
        log.warning("⚠️  Twilio non configuré — renseigne TWILIO_* dans .env.")
    # 127.0.0.1 par défaut : NON exposé au réseau, seul le tunnel local (ngrok)
    # y accède. Mettre TELEPHONY_HOST=0.0.0.0 seulement derrière un reverse-proxy.
    host = (os.environ.get("TELEPHONY_HOST", "127.0.0.1") or "127.0.0.1").strip()
    log.info("Téléphonie Kaley sur %s:%d (webhooks: /sms, /voice)", host, settings.port())
    uvicorn.run(app, host=host, port=settings.port())


if __name__ == "__main__":
    main()
