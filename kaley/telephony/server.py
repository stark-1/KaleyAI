# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Serveur webhook téléphonie de Kaley (Twilio) — SMS + Voix.

Sur starlette/uvicorn (déjà installés). Réutilise le CERVEAU de Kaley
(get_agent().respond) → elle répond par SMS/appel avec sa mémoire et ses outils.

Routes :
  GET  /health        — sonde
  POST /sms           — SMS entrant  -> réponse SMS (TwiML <Message>)
  POST /voice         — appel entrant -> TEMPS RÉEL (ConversationRelay) si
                        KALEY_CALL_REALTIME=1, sinon flux classique (<Gather>)
  POST /voice/handle  — parole transcrite -> réponse vocale (<Say>) + relance
  POST /voice/fallback— fin/échec de session temps réel -> repli flux classique
  WS   /relay         — ConversationRelay (texte) : STT/TTS par Twilio,
                        cerveau Kaley au milieu, interruptible (jeton requis)
  WS   /media         — Media Streams (audio brut) — SCAFFOLD non branché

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
    full_url = base + request.url.path + (f"?{request.url.query}" if request.url.query else "")
    ok = security.valid_signature(full_url, params, sig)
    if not ok:
        log.warning("Signature Twilio invalide sur %s", request.url.path)
    return ok


def _flooding(request) -> bool:
    return not _rate_ok(_client_ip(request))


# Sur les canaux téléphonie, la réponse EST déjà le SMS / la voix : on retire les
# outils d'auto-envoi pour éviter un double envoi ou une confusion. ⚠️ envoyer_vocal
# reste DISPONIBLE (décision Tille 16/08) : pendant un appel, « envoie-moi ça en
# vocal » dépose une note réécoutable dans Telegram = trace dans l'historique.
_CHANNEL_EXCLUDE = {"envoyer_sms", "appeler"}


async def _reason(prefix: str, text: str, channel: str = "sms",
                  patience_confirm: float = 0) -> str:
    """patience_confirm : combien de temps un outil à CONFIRMATION peut attendre
    le clic Telegram. 0 pour les webhooks classiques/SMS (Twilio coupe à ~15 s :
    les boutons partent, la réponse dit « pas encore validé ») ; 60 s en temps
    réel (pas de timeout webhook, silence acceptable)."""
    from kaley import confirm
    from kaley.agent import get_agent
    try:
        with confirm.timeout_hint(patience_confirm):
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
def _etat_accueil() -> str:
    """Une phrase d'état (info pure) : crise en cours / projets en cours."""
    etat = ""
    try:
        from kaley import crise as _crise, projets as _projets
        if _crise.is_active():
            etat += "Cellule de crise active. "
        etat += _projets.resume_vocal()
    except Exception:  # noqa: BLE001 — l'accueil ne casse jamais pour un état
        pass
    return etat


def _say(text: str) -> str:
    """<Say> sûr : attribut voice via quoteattr, contenu via escape (revue
    16/08 bis : un guillemet dans TELEPHONY_VOICE ou un & dans l'intro cassait
    le TwiML du flux classique — celui censé SAUVER l'appel)."""
    from xml.sax.saxutils import quoteattr
    return (f'<Say language="fr-FR" voice={quoteattr(settings.voice())}>'
            f'{escape(text)}</Say>')


def _gather_twiml(*, classic: bool = False) -> str:
    """Flux CLASSIQUE (tour par tour) : accueil + écoute. classic=True : la
    relance en fin de tour reste en classique (après une panne temps réel,
    on ne RETENTE PAS le temps réel dans le même appel — revue 16/08 bis)."""
    cible = "/voice?classic=1" if classic else "/voice"
    return (f'<Gather input="speech" language="fr-FR" speechTimeout="auto" '
            f'action="/voice/handle{"?classic=1" if classic else ""}" method="POST">'
            + _say(f"{settings.owner_intro()} {_etat_accueil()}Je t'écoute.")
            + f'</Gather><Redirect method="POST">{cible}</Redirect>')


def _realtime_ok() -> bool:
    """Le temps réel n'est tenté QUE si la config est complète (revue 16/08 :
    jeton ou URL publique manquants = chaque appel subissait une poignée de
    main vouée à l'échec puis « Je repasse en mode classique », en boucle)."""
    if not settings.realtime_enabled():
        return False
    if not settings.ws_token() or not settings.public_url():
        log.warning("Temps réel activé mais TELEPHONY_WS_TOKEN/PUBLIC_URL manquant "
                    "— flux classique utilisé.")
        return False
    return True


def _relay_twiml() -> str:
    """Flux TEMPS RÉEL (ConversationRelay) : conversation fluide, Kaley est
    interruptible ; si la session échoue, /voice/fallback reprend en classique.
    ⚠️ Valeurs dynamiques en ATTRIBUTS XML → quoteattr (escape() n'échappe pas
    les guillemets : un « " » dans l'intro faisait tomber l'appel, erreur 12100)."""
    from xml.sax.saxutils import quoteattr
    base = settings.public_url().replace("https://", "wss://").replace("http://", "ws://")
    url = f"{base}/relay?tok={settings.ws_token()}"
    accueil = f"{settings.owner_intro()} {_etat_accueil()}Je t'écoute."
    v = f' voice={quoteattr(settings.relay_voice())}' if settings.relay_voice() else ""
    return (f'<Connect action="/voice/fallback">'
            f'<ConversationRelay url={quoteattr(url)} language="fr-FR" '
            f'ttsProvider={quoteattr(settings.relay_tts_provider())}{v} '
            f'interruptible="any" welcomeGreeting={quoteattr(accueil)}/>'
            f'</Connect>')


async def voice(request):
    if _flooding(request):
        return PlainTextResponse("slow down", status_code=429)
    params = await _form(request)
    if not _check(request, params):
        return PlainTextResponse("forbidden", status_code=403)
    if not security.is_owner(params.get("From", "")):
        return _twiml(_say("Désolée, je ne réponds qu'à mon propriétaire.") + "<Hangup/>")
    # ⚖️ AI Act art. 50(1) : seul le PROPRIÉTAIRE arrive ici (contrôle is_owner
    # ci-dessus) et il sait qu'il appelle son IA — exemption « évidence » → intro
    # courte. TEMPS RÉEL si activé, sinon flux classique tour par tour.
    if request.query_params.get("classic") == "1":
        return _twiml(_gather_twiml(classic=True))
    if _realtime_ok():
        return _twiml(_relay_twiml())
    return _twiml(_gather_twiml())


async def voice_fallback(request):
    """Retour de <Connect action> : si la session temps réel a ÉCHOUÉ, on
    reprend l'appel en flux CLASSIQUE (l'appel ne tombe jamais) ; sinon fin."""
    if _flooding(request):
        return PlainTextResponse("slow down", status_code=429)
    params = await _form(request)
    if not _check(request, params):
        return PlainTextResponse("forbidden", status_code=403)
    if not security.is_owner(params.get("From", "")):
        return _twiml("<Hangup/>")
    status = params.get("SessionStatus", "")
    if status == "failed":
        log.warning("Temps réel KO (%s %s) — repli sur le flux classique.",
                    params.get("ErrorCode", "?"), params.get("ErrorMessage", "")[:120])
        return _twiml(_say("Je repasse en mode classique.") + _gather_twiml(classic=True))
    return _twiml("<Hangup/>")


async def voice_handle(request):
    if _flooding(request):
        return PlainTextResponse("slow down", status_code=429)
    params = await _form(request)
    if not _check(request, params):
        return PlainTextResponse("forbidden", status_code=403)
    if not security.is_owner(params.get("From", "")):
        return _twiml("<Hangup/>")
    speech = params.get("SpeechResult", "").strip()
    classic = request.query_params.get("classic") == "1"
    suffixe = "?classic=1" if classic else ""
    cible = f"/voice{suffixe}"
    if not speech:
        return _twiml(_say("Je n'ai pas entendu, redis-moi ?")
                      + f'<Redirect method="POST">{cible}</Redirect>')
    reply = await _reason("[Appel de Tille — ta réponse sera dite à voix haute, sois "
                          "brève et naturelle]", speech, channel="appel")
    mirror = f"📞 Appel\n🧑 Toi : {speech}\n💬 Kaley : {reply}"
    return _twiml(
        _say(reply[:1000])
        + f'<Gather input="speech" language="fr-FR" speechTimeout="auto" '
        f'action="/voice/handle{suffixe}" method="POST"/>'
        f'<Redirect method="POST">{cible}</Redirect>',
        background=_relay(mirror))


# -------------------------------------------- CONVERSATION RELAY (temps réel) —
class RelayBridge:
    """Pont ConversationRelay ↔ cerveau de Kaley. Twilio fait la reconnaissance
    vocale et la synthèse (voix naturelle, interruptible) ; nous, on reçoit le
    TEXTE de Tille et on renvoie le TEXTE de Kaley. Testable hors réseau :
    `reason` et `send` sont injectables."""

    def __init__(self, reason=None, send=None, mirror=None):
        self.reason = reason or (lambda text: _reason(
            "[Appel de Tille en TEMPS RÉEL — réponse dite à voix haute, sois "
            "brève et naturelle, phrases courtes]", text, channel="appel",
            patience_confirm=60))
        self.send = send                    # async (dict) -> None
        self.mirror = mirror                # (str) -> None (miroir Telegram)
        self.calls = 0

    async def handle(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "setup":
            log.info("Temps réel : session %s démarrée.", msg.get("sessionId", "?")[:12])
            return
        if kind == "interrupt":
            log.info("Temps réel : Tille a coupé Kaley (naturel, rien à faire).")
            return
        if kind != "prompt":
            return
        texte = (msg.get("voicePrompt") or "").strip()
        if not texte:
            return
        self.calls += 1
        reply = await self.reason(texte)
        if self.send is not None:
            await self.send({"type": "text", "token": reply, "last": True})
        if self.mirror is not None:
            try:
                self.mirror(f"📞 Appel (temps réel)\n🧑 Toi : {texte}\n💬 Kaley : {reply}")
            except Exception:  # noqa: BLE001
                pass


def _ws_ip(websocket) -> str:
    xff = websocket.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return getattr(websocket.client, "host", "?") or "?"


def _relay_max_tours() -> int:
    try:
        return int(os.environ.get("TELEPHONY_RELAY_MAX_TOURS", "120") or 120)
    except ValueError:
        return 120


async def relay_ws(websocket):
    """WebSocket ConversationRelay. Le funnel est PUBLIC → jeton obligatoire
    (?tok=…), rate-limit par IP et PLAFOND de tours par session (revue 16/08 :
    sans plafond, un jeton fuité = appels LLM facturés sans limite)."""
    tok = settings.ws_token()
    if not tok or websocket.query_params.get("tok", "") != tok:
        await websocket.close(code=4403)
        log.warning("WS /relay refusé (jeton absent/incorrect).")
        return
    if not _rate_ok(_ws_ip(websocket)):
        await websocket.close(code=4429)
        log.warning("WS /relay refusé (rate-limit IP).")
        return
    await websocket.accept()
    from kaley.notify import relay_telegram
    import asyncio as _aio

    async def send(payload: dict) -> None:
        await websocket.send_text(json.dumps(payload))

    _bg: set = set()      # réfs fortes : sans elles, la boucle (weakrefs) peut
                          # laisser le GC avaler la tâche miroir en plein vol
    def _mirror(m):
        t = _aio.get_running_loop().create_task(relay_telegram(m))
        _bg.add(t)
        t.add_done_callback(_bg.discard)

    bridge = RelayBridge(send=send, mirror=_mirror)
    import time as _t
    fenetre: deque = deque()
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            fenetre.append(_t.monotonic())
            while fenetre and _t.monotonic() - fenetre[0] > 60:
                fenetre.popleft()
            if len(fenetre) > 20:      # 20 tours/min max par session (anti-abus)
                log.warning("Temps réel : débit excessif — session close.")
                await websocket.close(code=4429)
                break
            await bridge.handle(msg)
            if bridge.calls >= _relay_max_tours():
                log.warning("Temps réel : plafond de %d tours atteint — session close.",
                            bridge.calls)
                await websocket.close(code=4408)
                break
    except Exception as exc:  # noqa: BLE001
        from starlette.websockets import WebSocketDisconnect
        if isinstance(exc, WebSocketDisconnect):
            log.info("Temps réel : session terminée (%d tour(s)).", bridge.calls)
        else:                          # vrai bug : ne plus le déguiser en fin normale
            log.exception("Temps réel : erreur de session après %d tour(s).", bridge.calls)
            try:
                await websocket.close(code=1011)
            except Exception:  # noqa: BLE001
                pass


# ------------------------------------------------- MEDIA STREAMS (temps réel) —
async def media(websocket):
    """WebSocket Twilio Media Streams : audio μ-law 8 kHz bidirectionnel.

    SCAFFOLD : accepte le flux et log les events. À BRANCHER sur Gemini Live /
    OpenAI Realtime (STT<->LLM<->TTS full-duplex + barge-in) pour l'« omni ».
    """
    tok = settings.ws_token()
    if not tok or websocket.query_params.get("tok", "") != tok:
        await websocket.close(code=4403)      # même règle que /relay (funnel public)
        return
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
    Route("/voice/fallback", voice_fallback, methods=["POST"]),
    WebSocketRoute("/relay", relay_ws),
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
