# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Proxy local OpenAI-compatible — le cœur « produit » (spec § 3.6).

N'importe quelle application pointe son client LLM sur
`http://127.0.0.1:8790/v1` au lieu du cloud : Kaley_Guard masque → transmet
au vrai fournisseur → démasque → répond. ZÉRO modification du code de l'app.

- Auth : l'`Authorization` du client est relayée (ou remplacée par `KG_UPSTREAM_KEY`).
- `stream: true` : VRAI relais du flux SSE, démasqué à la volée (un pseudonyme
  coupé entre deux chunks est retenu puis restitué entier — jamais de fuite).
- `/v1/embeddings` : le champ `input` est masqué avant envoi (les vecteurs de
  retour n'ont rien à démasquer).
- Sujets vie privée (RGPD art. 9) : `KG_TOPICS=alert` (en-tête
  `X-Kaley-Guard-Topics`) ou `block` (refus 403) — les identifiants sont masqués,
  le SUJET est signalé/bloqué.
- Fail-CLOSED par défaut : si le masquage casse, on N'ENVOIE PAS au cloud
  (KG_FAIL=open pour préférer la disponibilité à la confidentialité).
"""
from __future__ import annotations

import json
import logging

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from kaley_guard.config import GuardConfig
from kaley_guard.engine import GuardEngine
from kaley_guard.stream import StreamUnmasker

log = logging.getLogger("kaley_guard.proxy")



def create_app(cfg: GuardConfig | None = None, transport: httpx.AsyncBaseTransport | None = None) -> Starlette:
    cfg = cfg or GuardConfig()
    engine = GuardEngine(cfg)
    client = httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=10.0), transport=transport)

    from kaley_guard import audit as _audit_mod

    def _audit(event: str, *, provider: str = "", used: dict | None = None,
               topics: list[str] | None = None, images: int = 0, detail: str = "") -> None:
        """Trace d'audit RGPD (familles masquées, jamais les valeurs). Fail-safe."""
        _audit_mod.record(cfg, event, provider=provider,
                          masked=_audit_mod.families_of(used or {}),
                          topics=topics or [], images=images, detail=detail)

    def _upstream_headers(request: Request, key: str = "") -> dict:
        """En-têtes vers l'amont — LISTE BLANCHE.

        ⚠️ (audit 26/07) L'ancienne version relayait TOUS les en-têtes du client
        (dont Cookie) et, en failover sans clé propre, envoyait l'Authorization
        du client — donc ta clé Mistral — à Scaleway puis OpenRouter. On ne
        transmet plus que le strict nécessaire, et jamais l'Authorization d'un
        client vers un fournisseur qui n'est pas le sien."""
        keep = {"content-type", "accept", "accept-encoding", "user-agent"}
        h = {k: v for k, v in request.headers.items() if k.lower() in keep}
        if key:
            h["Authorization"] = f"Bearer {key}"
        return h

    def _upstream_headers_for(request: Request, url: str, key: str) -> dict:
        """Comme _upstream_headers, mais décide s'il est LÉGITIME de relayer
        l'Authorization du client vers CE fournisseur précis.

        (audit 26/07) Sans ce garde-fou, un 5xx du 1er fournisseur envoyait la
        clé du client au 2e puis au 3e — ta clé Mistral atterrissait chez
        Scaleway. On ne la relaie qu'au destinataire d'origine : l'amont par
        défaut (KG_UPSTREAM_URL), jamais à un repli."""
        h = _upstream_headers(request, key)
        if not key and request.headers.get("authorization"):
            if url.rstrip("/") == (cfg.upstream_url or "").rstrip("/"):
                h["Authorization"] = request.headers["authorization"]
            else:
                log.warning("failover vers %s : pas de clé propre — l'Authorization "
                            "du client N'EST PAS relayée (protection anti-fuite).", url)
        return h

    async def _failover_post(request: Request, path: str, json_body: dict):
        """Essaie chaque fournisseur de la chaîne (KG_SOVEREIGN) dans l'ordre.
        Renvoie la 1re réponse < 500 ; sinon la dernière réponse 5xx ; None si
        tous injoignables en connexion. `path` = '/chat/completions', etc."""
        last_resp = None
        for url, key in cfg.chain():
            try:
                r = await client.post(f"{url}{path}", json=json_body,
                                      headers=_upstream_headers_for(request, url, key))
            except httpx.HTTPError:
                continue
            if r.status_code < 500:
                return r
            last_resp = r
        return last_resp

    def _guard_headers(n_masked: int, topics: list[str], extra: str = "") -> dict:
        h = {"X-Kaley-Guard": f"masked={n_masked}" + (f";{extra}" if extra else "")}
        if topics and cfg.topics_mode == "alert":
            h["X-Kaley-Guard-Topics"] = ",".join(topics)
        return h

    async def health(_: Request) -> Response:
        return JSONResponse({"ok": True, "service": "kaley_guard", "enabled": cfg.enabled,
                             "upstream": cfg.upstream_url, "profile": cfg.profile,
                             "topics": cfg.topics_mode,
                             "fail": "closed" if cfg.fail_closed else "open"})

    async def models(request: Request) -> Response:
        """Pass-through (la liste des modèles ne contient rien de sensible).
        Failover : premier fournisseur de la chaîne qui répond."""
        last = None
        for url, key in cfg.chain():
            try:
                r = await client.get(f"{url}/models", headers=_upstream_headers_for(request, url, key))
            except httpx.HTTPError:
                continue
            if r.status_code < 500:
                return Response(r.content, status_code=r.status_code,
                                media_type=r.headers.get("content-type", "application/json"))
            last = r
        if last is not None:
            return Response(last.content, status_code=last.status_code,
                            media_type=last.headers.get("content-type", "application/json"))
        return JSONResponse({"error": {"message": "tous les fournisseurs injoignables"}}, status_code=502)

    # ---- chat/completions ---------------------------------------------------

    async def chat(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": {"message": "corps JSON invalide"}}, status_code=400)

        stream = bool(body.get("stream", False))
        used: dict[str, str] = {}
        topics: list[str] = []
        img_extra = ""
        if cfg.enabled:
            try:
                msgs = body.get("messages") or []
                # 1) IMAGES (OCR local) : screener/caviarder AVANT tout envoi
                if cfg.image_mode != "off":
                    msgs, ist = engine.screen_images(msgs, cfg.image_mode)
                    if ist["blocked"]:
                        _audit("chat", images=ist["images"], detail="blocked:image")
                        return JSONResponse({"error": {"message":
                            "Kaley_Guard : image contenant des données sensibles — envoi au cloud "
                            "REFUSÉ (KG_IMAGE=block)."}}, status_code=403)
                    if ist["redacted"]:
                        img_extra = f"images-redacted={ist['redacted']}"
                    elif ist["images"] and not ist["ocr"]:
                        img_extra = "images-unscreened"   # OCR absent : honnêteté
                # 2) sujets RGPD
                if cfg.topics_mode != "off":
                    topics = engine.topics_of(msgs)
                    if topics and cfg.topics_mode == "block":
                        _audit("chat", topics=topics, detail="blocked:topics")
                        return JSONResponse({"error": {"message":
                            "Kaley_Guard : sujet de vie privée détecté "
                            f"({', '.join(topics)}) — envoi au cloud REFUSÉ (KG_TOPICS=block)."}},
                            status_code=403)
                # 3) texte
                body["messages"], used = engine.mask_messages(msgs)
            except Exception:  # noqa: BLE001
                log.exception("masquage en échec")
                if cfg.fail_closed:
                    return JSONResponse({"error": {"message":
                        "Kaley_Guard : masquage en échec — envoi au cloud BLOQUÉ (fail-closed). "
                        "KG_FAIL=open pour préférer la disponibilité."}}, status_code=502)
                # KG_FAIL=open : on continue, mais SANS mentir sur ce qui a été fait.
                # (audit 27/07) Si l'échec survient APRÈS le caviardage OCR,
                # body["messages"] n'a pas été réassigné : les images d'origine
                # partaient, et l'en-tête annonçait quand même « images-redacted=N ».
                img_extra = ""
                used = {}
                log.error("KG_FAIL=open : envoi SANS masquage garanti "
                          "(en-têtes de masquage neutralisés).")

        if not stream:
            return await _chat_plain(request, body, used, topics, img_extra)

        # ---- flux SSE : failover à la connexion, puis relais démasqué -------
        resp = None
        for url, key in cfg.chain():
            try:
                req = client.build_request("POST", f"{url}/chat/completions", json=body,
                                           headers=_upstream_headers_for(request, url, key))
                r = await client.send(req, stream=True)
            except httpx.HTTPError:
                continue
            if r.status_code < 500:
                resp = r
                break
            await r.aclose()
        if resp is None:
            return JSONResponse({"error": {"message": "tous les fournisseurs injoignables"}}, status_code=502)
        _audit("chat", provider=str(resp.request.url.host), used=used, topics=topics,
               detail=("stream" + (";" + img_extra if img_extra else "")))

        ctype = resp.headers.get("content-type", "")
        if resp.status_code != 200 or "text/event-stream" not in ctype:
            # erreur, ou fournisseur qui a répondu non-streamé : on bufferise
            raw = await resp.aread()
            await resp.aclose()
            try:
                data = json.loads(raw)
            except Exception:  # noqa: BLE001
                return Response(raw, status_code=resp.status_code, media_type=ctype or "text/plain")
            if resp.status_code != 200:
                return JSONResponse(data, status_code=resp.status_code)
            engine.unmask_completion(data, used)
            return _as_single_sse(data, _guard_headers(len(used), topics, img_extra))

        # SÉCURITÉ : seulement les pseudonymes de CETTE requête (cf. engine.unmask_text).
        table = dict(used) if cfg.enabled else {}

        async def relay():
            unmaskers: dict[tuple, StreamUnmasker] = {}

            def um(key: tuple) -> StreamUnmasker:
                if key not in unmaskers:
                    unmaskers[key] = StreamUnmasker(table)
                return unmaskers[key]

            try:
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    if not line.startswith("data:"):
                        yield (line + "\n\n").encode()   # commentaires SSE (« : PROCESSING »)
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        # vider les tampons AVANT de clore (amorce jamais refermée)
                        for (i, kind, *rest), u in unmaskers.items():
                            left = u.flush()
                            if not left:
                                continue
                            delta = {"content": left} if kind == "c" else \
                                {"tool_calls": [{"index": rest[0], "function": {"arguments": left}}]}
                            yield f"data: {json.dumps({'object': 'chat.completion.chunk', 'choices': [{'index': i, 'delta': delta}]}, ensure_ascii=False)}\n\n".encode()
                        yield b"data: [DONE]\n\n"
                        continue
                    try:
                        ev = json.loads(payload)
                        for ch in ev.get("choices") or []:
                            i = ch.get("index", 0)
                            d = ch.get("delta") or {}
                            if isinstance(d.get("content"), str) and d["content"]:
                                d["content"] = um((i, "c")).feed(d["content"])
                            for tc in d.get("tool_calls") or []:
                                fn = (tc or {}).get("function") or {}
                                if isinstance(fn.get("arguments"), str) and fn["arguments"]:
                                    fn["arguments"] = um((i, "t", tc.get("index", 0))).feed(fn["arguments"])
                        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                    except Exception:  # noqa: BLE001 — event illisible : relayé tel quel (pseudonymes au pire)
                        yield (line + "\n\n").encode()
            finally:
                # (audit 27/07) Si l'amont coupe ou si le client abandonne, on
                # n'a jamais vu [DONE] : le tampon retenu (≤ 48 car., une amorce
                # de pseudonyme) partait à la poubelle → réponse tronquée en
                # silence. On le vide ici AUSSI, sans jamais laisser fuir de
                # valeur (le tampon ne contient qu'un pseudonyme partiel).
                try:
                    for (i, kind, *rest), u in unmaskers.items():
                        left = u.flush()
                        if not left:
                            continue
                        delta = {"content": left} if kind == "c" else \
                            {"tool_calls": [{"index": rest[0],
                                             "function": {"arguments": left}}]}
                        _ev = {"object": "chat.completion.chunk",
                               "choices": [{"index": i, "delta": delta}]}
                        yield f"data: {json.dumps(_ev, ensure_ascii=False)}\n\n".encode()
                except Exception:  # noqa: BLE001 — jamais bloquant à la fermeture
                    pass
                await resp.aclose()

        return StreamingResponse(relay(), media_type="text/event-stream",
                                 headers=_guard_headers(len(used), topics,
                                                        ";".join(x for x in ("stream", img_extra) if x)))

    async def _chat_plain(request: Request, body: dict,
                          used: dict, topics: list[str], img_extra: str = "") -> Response:
        r = await _failover_post(request, "/chat/completions", body)
        if r is None:
            return JSONResponse({"error": {"message": "tous les fournisseurs injoignables"}}, status_code=502)
        _audit("chat", provider=str(r.request.url.host), used=used, topics=topics,
               detail=img_extra)
        try:
            data = r.json()
        except Exception:  # noqa: BLE001
            return Response(r.content, status_code=r.status_code,
                            media_type=r.headers.get("content-type", "text/plain"))
        unmask_failed = ""
        if cfg.enabled:
            try:
                engine.unmask_completion(data, used)
            except Exception:  # noqa: BLE001 — les pseudonymes restent : aucune fuite
                log.exception("démasquage en échec (pseudonymes laissés tels quels)")
                unmask_failed = "unmask-failed"
        # Erreur amont (4xx/5xx du fournisseur) : on la relaie, mais on AJOUTE un
        # indice « c'est le fournisseur, pas Kaley_Guard » — sinon un 401 (clé
        # invalide/absente) laisse croire à un bug du proxy.
        headers = _guard_headers(len(used), topics,
                                 ";".join(x for x in (unmask_failed, img_extra) if x))
        if r.status_code >= 400:
            headers["X-Kaley-Guard-Upstream"] = f"{r.status_code} from {r.request.url.host}"
            if isinstance(data, dict):
                data.setdefault("kaley_guard_note",
                    f"Erreur {r.status_code} renvoyée par le fournisseur amont "
                    f"({r.request.url.host}) — vérifie ta clé API / KG_UPSTREAM_KEY. "
                    "Kaley_Guard a bien relayé la requête.")
        return JSONResponse(data, status_code=r.status_code, headers=headers)

    def _as_single_sse(data: dict, headers: dict) -> Response:
        base = {k: data.get(k) for k in ("id", "created", "model") if k in data}
        base["object"] = "chat.completion.chunk"
        deltas = [{"index": ch.get("index", 0), "delta": ch.get("message") or {},
                   "finish_reason": ch.get("finish_reason")} for ch in data.get("choices") or []]
        sse = f"data: {json.dumps({**base, 'choices': deltas}, ensure_ascii=False)}\n\ndata: [DONE]\n\n"
        return Response(sse, media_type="text/event-stream", headers=headers)

    # ---- embeddings ---------------------------------------------------------

    async def embeddings(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": {"message": "corps JSON invalide"}}, status_code=400)
        n = 0
        emb_used: dict[str, str] = {}
        emb_topics: list[str] = []
        if cfg.enabled:
            try:
                inp = body.get("input")
                # (audit 28/07) La politique « sujets RGPD art. 9 » ne s'appliquait
                # QU'À /chat/completions. Or le message de refus annonce « envoi au
                # cloud REFUSÉ » sans restriction d'endpoint, et embedder un texte
                # de santé le transmet exactement autant qu'un message de chat :
                # même donnée, même fournisseur, même risque — porte laissée
                # ouverte à côté de la porte fermée. Même politique ici.
                if cfg.topics_mode != "off":
                    texts = [inp] if isinstance(inp, str) else [
                        i for i in (inp or []) if isinstance(i, str)]
                    emb_topics = engine.topics_of(
                        [{"role": "user", "content": t} for t in texts])
                    if emb_topics and cfg.topics_mode == "block":
                        _audit("embeddings", topics=emb_topics, detail="blocked:topics")
                        return JSONResponse({"error": {"message":
                            "Kaley_Guard : sujet de vie privée détecté "
                            f"({', '.join(emb_topics)}) — envoi au cloud REFUSÉ "
                            "(KG_TOPICS=block)."}}, status_code=403)
                if isinstance(inp, str):
                    body["input"], emb_used = engine.mask_text(inp)
                    n = len(emb_used)
                elif isinstance(inp, list):
                    out = []
                    for item in inp:
                        if isinstance(item, str):
                            item, u = engine.mask_text(item)
                            n += len(u)
                            emb_used.update(u)
                        out.append(item)
                    body["input"] = out
            except Exception:  # noqa: BLE001
                log.exception("masquage embeddings en échec")
                if cfg.fail_closed:
                    return JSONResponse({"error": {"message":
                        "Kaley_Guard : masquage en échec — envoi BLOQUÉ (fail-closed)."}}, status_code=502)
        r = await _failover_post(request, "/embeddings", body)
        if r is None:
            return JSONResponse({"error": {"message": "tous les fournisseurs injoignables"}}, status_code=502)
        _audit("embeddings", provider=str(r.request.url.host), used=emb_used,
               topics=emb_topics)
        return Response(r.content, status_code=r.status_code,
                        media_type=r.headers.get("content-type", "application/json"),
                        headers=_guard_headers(n, emb_topics))

    # ---- audio : transcription LOCALE (l'audio ne part jamais au cloud) ------

    async def audio_transcriptions(request: Request) -> Response:
        """Compatible OpenAI `/v1/audio/transcriptions`. Transcrit EN LOCAL
        (faster-whisper) : l'audio ne quitte JAMAIS la machine. Si le STT local
        est indisponible : refus (fail-closed) plutôt que d'envoyer l'audio au cloud."""
        from kaley_guard import stt
        try:
            form = await request.form()
        except Exception:  # noqa: BLE001
            return JSONResponse({"error": {"message": "multipart attendu (champ 'file')"}}, status_code=400)
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            return JSONResponse({"error": {"message": "champ 'file' (audio) manquant"}}, status_code=400)
        audio = await upload.read()

        if cfg.enabled and stt.available():
            text = stt.transcribe(audio)                 # 100% local
            _audit("audio", provider="local", detail="stt=local")
            return JSONResponse({"text": text}, headers={"X-Kaley-Guard": "stt=local"})

        # KG_ENABLED=0 = « passe-plat assumé » : le fail-closed du MASQUAGE n'a
        # pas à bloquer un relais explicitement demandé (audit 27/07 — l'endpoint
        # renvoyait 503 même avec faster-whisper installé, en accusant une
        # dépendance absente alors que la cause était un drapeau sans rapport).
        # STT local indisponible : ne PAS envoyer l'audio au cloud si fail-closed
        if cfg.enabled and cfg.fail_closed:
            return JSONResponse({"error": {"message":
                "Kaley_Guard : transcription LOCALE indisponible (pip install -e '.[stt]') — "
                "audio NON envoyé au cloud (fail-closed). KG_FAIL=open pour relayer au fournisseur."}},
                status_code=503)
        # fail-open : relais au 1er fournisseur (l'audio part au cloud — assumé)
        url, key = cfg.chain()[0]
        try:
            files = {"file": (getattr(upload, "filename", "audio"), audio)}
            data = {k: v for k, v in form.items() if k != "file" and isinstance(v, str)}
            r = await client.post(f"{url}/audio/transcriptions",
                                  headers=_upstream_headers_for(request, url, key),
                                  files=files, data=data)
        except httpx.HTTPError as exc:
            return JSONResponse({"error": {"message": f"fournisseur injoignable : {exc}"}}, status_code=502)
        return Response(r.content, status_code=r.status_code,
                        media_type=r.headers.get("content-type", "application/json"),
                        headers={"X-Kaley-Guard": "stt=upstream(fail-open)"})

    return Starlette(routes=[
        Route("/health", health),
        Route("/v1/models", models),
        Route("/v1/chat/completions", chat, methods=["POST"]),
        Route("/v1/embeddings", embeddings, methods=["POST"]),
        Route("/v1/audio/transcriptions", audio_transcriptions, methods=["POST"]),
    ])
