# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Client LLM de Kaley — OpenRouter, chaîne de modèles.

- Cascade : modèle ``default`` pour la plupart des tâches, ``powerful`` à la
  demande (raisonnement complexe).
- Failover natif OpenRouter : on passe la liste ``models`` (primaire → repli
  défaut → ``model_fallback``, dernier recours) ; si le primaire échoue,
  OpenRouter route vers le suivant.
- Cache LRU + TTL sur prompts identiques -> économie 20-30 %.
- Circuit breaker : si OpenRouter tombe, on coupe, on retente après un délai,
  puis reprise automatique.
- Garde-fou : vérifie le budget avant chaque appel, enregistre le coût après.
"""
from __future__ import annotations

import copy
import logging

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from kaley.budget import BudgetGuard, BudgetState, Decision
from kaley.config import Config

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


log = logging.getLogger("kaley.llm")


class _NeverRaised(Exception):
    """Sentinelle : rend `except ()` inoffensif quand Guard est absent."""


class LLMError(RuntimeError):
    pass


class BudgetExceeded(LLMError):
    def __init__(self, state: BudgetState):
        super().__init__(state.reason)
        self.state = state


class CircuitOpen(LLMError):
    pass


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tok: int
    completion_tok: int
    cost: float
    cache_hit: bool = False
    economy: bool = False  # vrai si le garde-fou a forcé le modèle économique
    degraded: bool = False  # vrai si servi par le secours local (OpenRouter down)
    tool_calls: list[dict] | None = None  # tool_calls bruts renvoyés par l'API
    finish_reason: str | None = None


# ---------------------------------------------------------------------------
# Cache LRU + TTL
# ---------------------------------------------------------------------------
class TTLCache:
    def __init__(self, maxsize: int = 256, ttl: float = 600.0):
        self.maxsize = maxsize
        self.ttl = ttl
        self._store: OrderedDict[str, tuple[float, LLMResult]] = OrderedDict()

    @staticmethod
    def key(model: str, messages: list[dict], extra: str = "") -> str:
        blob = json.dumps([model, messages, extra], sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def get(self, key: str) -> LLMResult | None:
        item = self._store.get(key)
        if item is None:
            return None
        ts, result = item
        if (time.monotonic() - ts) > self.ttl:
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return result

    def put(self, key: str, result: LLMResult) -> None:
        self._store[key] = (time.monotonic(), result)
        self._store.move_to_end(key)
        while len(self._store) > self.maxsize:
            self._store.popitem(last=False)


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------
class CircuitBreaker:
    """OpenRouter down -> arrêt -> retry après cooldown -> reprise auto."""

    def __init__(self, fail_threshold: int = 3, recovery_sec: float = 300.0):
        self.fail_threshold = fail_threshold
        self.recovery_sec = recovery_sec
        self.failures = 0
        self.opened_at: float | None = None

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if (time.monotonic() - self.opened_at) >= self.recovery_sec:
            return "half_open"
        return "open"

    def before(self) -> None:
        if self.state == "open":
            remaining = self.recovery_sec - (time.monotonic() - self.opened_at)
            raise CircuitOpen(
                f"OpenRouter injoignable, circuit ouvert. Reprise dans {remaining:.0f}s."
            )

    def on_success(self) -> None:
        self.failures = 0
        self.opened_at = None

    def on_failure(self) -> None:
        self.failures += 1
        if self.failures >= self.fail_threshold:
            self.opened_at = time.monotonic()


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class LLMClient:
    def __init__(self, cfg: Config, guard: BudgetGuard):
        self.cfg = cfg
        self.guard = guard
        self.cache = TTLCache()
        self.breaker = CircuitBreaker()
        self._client: httpx.AsyncClient | None = None

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(120.0, connect=10.0),
                headers={
                    "Authorization": f"Bearer {self.cfg.openrouter_api_key}",
                    "HTTP-Referer": "https://github.com/stark-1/KaleyAI",
                    "X-Title": "Kaley AI",
                },
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def chat(self, messages: list[dict], **kw) -> LLMResult:
        # ===== Généralisation : « Tille »/« Kaley » → les noms de CET utilisateur.
        # Appliquée ICI, au goulot unique (audit 26/07) : la substituer dans chaque
        # module laissait passer les prompts oubliés — consolidation.py envoyait
        # « Tille » au LLM d'un nouvel utilisateur. No-op si les noms par défaut
        # sont conservés (donc rétro-compatible à l'octet près).
        try:
            from kaley.config import personalize
            messages = [{**m, "content": personalize(m["content"])}
                        if isinstance(m.get("content"), str) else m
                        for m in messages]
        except Exception:  # noqa: BLE001 — jamais bloquant
            pass

        # ===== Kaley_Guard : pare-feu de confidentialité LOCAL =====
        # Seul goulot du pipeline → on masque les données sensibles AVANT le cloud,
        # on démasque la réponse (texte + arguments d'outils) APRÈS, en local.
        # No-op total si Guard désactivé ou rien de sensible (mapping vide).
        from kaley import guard
        # Types résolus AVANT le try (audit 27/07) : évalués dans la clause
        # `except`, ils dépendaient de l'état au moment de l'erreur — un moteur
        # en échec renvoyait un tuple vide, qui ne matche jamais.
        _policy = guard._policy_exceptions() or (_NeverRaised,)
        try:
            # IMAGES d'abord (audit 27/07) : le masquage texte ne voit pas les
            # parts image_url. Sans ça, /guard on + photo d'un RIB = image
            # intacte chez le fournisseur, alors que le README promet « les
            # identifiants ne partent pas en clair ». Screening 100 % local
            # (OCR) : caviardage, ou refus si KG_IMAGE=block.
            try:
                # RÉASSIGNER (audit 28/07) : la liste caviardée est une NOUVELLE
                # liste. L'ignorer = envoyer l'original en journalisant l'inverse.
                messages, _ist = guard.screen_images(messages)
                if _ist.get("blocked"):
                    raise guard.MaskingBlocked(
                        "image contenant des données sensibles — "
                        "caviardage impossible ou KG_IMAGE=block")
                if _ist.get("redacted"):
                    log.info("Kaley_Guard : %d image(s) caviardée(s) avant envoi.",
                             _ist["redacted"])
            except guard.MaskingBlocked:
                raise
            except Exception:  # noqa: BLE001 — screening d'image ≠ masquage texte
                log.exception("Kaley_Guard : screening d'images indisponible.")
            messages, _gmap = guard.mask_messages(messages)
        except guard.MaskingBlocked:
            # (audit 28/07 — agents) Le refus IMAGE (levé 20 lignes plus haut)
            # n'est ni dans `_policy` (exceptions du MOTEUR) ni censé finir dans
            # le filet générique : il y tombait pourtant, qui loggait « envoi
            # SANS masquage » et CONTINUAIT — l'image bloquée partait intacte,
            # et le texte aussi (mask_messages jamais atteint sur ce chemin).
            # Le fail-open muet une 4e fois, dans le correctif du 3e.
            raise
        except _policy as exc:
            # REFUS du pare-feu (coffre/table illisible, valeur non masquable) :
            # le moteur lève EXACTEMENT pour empêcher un envoi en clair. On
            # ABANDONNE la requête — l'avaler la transformait en envoi non masqué
            # (audit 27/07 : fail-open muet, le pire des trois comportements).
            log.error("Kaley_Guard REFUSE l'envoi (%s : %s) — requête LLM abandonnée.",
                      type(exc).__name__, exc)
            raise guard.MaskingBlocked(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 — panne du pare-feu ≠ refus
            log.exception("Kaley_Guard indisponible (%s) — envoi SANS masquage.",
                          type(exc).__name__)
            _gmap = {}
        res = await self._chat_impl(messages, **kw)
        if _gmap:
            # COPIE avant démasquage (audit 27/07) : `_chat_impl` a déjà mis
            # `res` en cache ; démasquer en place réécrivait l'objet RÉFÉRENCÉ
            # par le cache, qui se retrouvait à contenir les vraies valeurs sous
            # une clé calculée sur le texte masqué. Sans conséquence tant que le
            # cache est en RAM — mais l'invariant « le cache ne contient que du
            # masqué » doit tenir AVANT qu'on lui ajoute une persistance.
            res = copy.deepcopy(res)
            try:
                guard.unmask_result(res, _gmap)
            except Exception:  # noqa: BLE001
                pass
        return res

    async def _chat_impl(
        self,
        messages: list[dict],
        *,
        powerful: bool = False,
        task_id: int | None = None,
        urgent: bool = False,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        use_cache: bool = True,
        max_retries: int = 2,
        tools: list[dict] | None = None,
        model_override: str | None = None,
    ) -> LLMResult:
        # --- switch d'urgence manuel : tout le raisonnement passe par Ollama
        # local si activé (bypass OpenRouter / budget / circuit-breaker). ---
        from kaley import llm_override
        ov = llm_override.get()
        if ov["active"] and ov["model"]:
            res = await self._call_local(messages, ov["model"], ov["url"],
                                         temperature, max_tokens, tools, max_retries)
            self.guard.record(res.model, res.prompt_tok, res.completion_tok,
                              task_id=task_id, cost_override=0.0)
            res.cost = 0.0
            return res

        if not self.cfg.has_llm:
            raise LLMError("Pas de clé OPENROUTER_API_KEY — mode hors-ligne.")

        # Avec des outils, on ne met jamais en cache (les appels d'outils
        # doivent réellement s'exécuter à chaque tour).
        if tools:
            use_cache = False

        # --- garde-fou avant appel ---
        state = self.guard.check(task_id=task_id, urgent=urgent)
        if state.blocked:
            raise BudgetExceeded(state)
        economy = state.force_economy or state.decision == Decision.ECONOMY

        # model_override (ex : vision) prime ; sinon, en mode économie on force
        # le modèle par défaut, sinon on respecte le choix powerful.
        if model_override:
            primary = fallback = model_override
        else:
            primary = self.cfg.model_default if economy else (
                self.cfg.model_powerful if powerful else self.cfg.model_default
            )
            fallback = self.cfg.model_default

        # --- cache ---
        cache_key = self.cache.key(primary, messages, extra=f"{temperature}:{max_tokens}")
        if use_cache:
            hit = self.cache.get(cache_key)
            if hit is not None:
                self.guard.record(hit.model, hit.prompt_tok, hit.completion_tok,
                                  task_id=task_id, cache_hit=True)
                return LLMResult(hit.text, hit.model, hit.prompt_tok,
                                 hit.completion_tok, 0.0, cache_hit=True, economy=economy)

        # --- modèles à tenter (failover natif OpenRouter) : primaire, puis repli
        # défaut, puis dernier recours (model_fallback). Pas de repli pour la
        # vision (model_override) : un modèle texte ne saurait pas lire l'image.
        models = [primary]
        if not model_override:
            for m in (fallback, self.cfg.model_fallback):
                if m and m not in models:
                    models.append(m)

        import time as _t
        _t0 = _t.monotonic()
        try:
            result = await self._call_with_retries(
                messages, models, temperature, max_tokens, max_retries, tools
            )
        except (CircuitOpen, LLMError) as exc:
            # OpenRouter est down (circuit ouvert) ou l'appel a échoué. Dernier
            # rempart AVANT de renoncer : bascule AUTO sur les secours configurés,
            # dans l'ordre (API directe, puis modèle local). But : « Kaley ne tombe
            # jamais ». On NE bascule PAS sur une erreur CLIENT 4xx (requête/auth
            # cassée : un secours ne la corrigera pas) ni sur un dépassement de
            # budget (BudgetExceeded est levé plus haut, donc jamais ici).
            st = getattr(exc, "status", None)
            is_client_bug = st is not None and 400 <= st < 500 and st != 429
            options = [] if is_client_bug else self._emergency_options()
            if not options:
                raise
            result = used_opt = None
            for opt in options:
                try:
                    result = await self._call_local(
                        messages, opt["model"], opt["url"], temperature, max_tokens,
                        tools, max_retries=1, api_key=opt["key"], label=opt["label"])
                    used_opt = opt
                    break
                except LLMError:
                    continue
            if result is None:
                raise exc  # tous les secours injoignables → on remonte la panne d'origine
            result.degraded = True
            # Un secours SANS clé = Ollama (local/GPU) = GRATUIT → coût 0 forcé (sinon
            # estimate_cost facturerait un coût fantôme sur un modèle inconnu, ce qui
            # pourrait remplir le budget et BLOQUER Kaley pendant la panne — l'inverse
            # du but). Une API directe (Plan B, avec clé) est payante → on laisse estimer.
            free = used_opt.get("key") is None
            if free:
                result.cost = 0.0
            self.guard.record(result.model, result.prompt_tok, result.completion_tok,
                              task_id=task_id, cost_override=0.0 if free else (result.cost or None))
            result.economy = economy
            try:
                from kaley import activity
                activity.record("llm", f"{result.model} (secours : {used_opt['label']})",
                                latency_ms=int((_t.monotonic() - _t0) * 1000))
            except Exception:  # noqa: BLE001
                pass
            return result
        try:
            from kaley import activity
            activity.record("llm", result.model, latency_ms=int((_t.monotonic() - _t0) * 1000))
        except Exception:  # noqa: BLE001
            pass
        result.economy = economy

        cost = self.guard.record(
            result.model, result.prompt_tok, result.completion_tok,
            task_id=task_id, cost_override=result.cost or None,
        )
        result.cost = cost
        if use_cache:
            self.cache.put(cache_key, result)
        return result

    async def _call_with_retries(
        self, messages, models, temperature, max_tokens, max_retries, tools=None,
    ) -> LLMResult:
        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            self.breaker.before()  # peut lever CircuitOpen
            try:
                res = await self._raw_call(messages, models, temperature, max_tokens, tools)
                self.breaker.on_success()
                return res
            except LLMError as exc:
                st = getattr(exc, "status", None)
                if st is not None and 400 <= st < 500 and st != 429:
                    # Erreur CLIENT (requête/auth/not-found invalide) : pas une
                    # panne d'OpenRouter -> ne pas ouvrir le circuit, ne pas
                    # réessayer (ça ne se corrige pas tout seul).
                    raise
                last_err = exc
                self.breaker.on_failure()
            except httpx.HTTPError as exc:
                last_err = exc
                self.breaker.on_failure()
            if attempt < max_retries:
                from kaley.backoff import backoff_delay
                await asyncio.sleep(backoff_delay(attempt, base=1.5))  # backoff + jitter
        raise LLMError(f"Échec appel LLM après {max_retries + 1} tentatives : {last_err}")

    async def _raw_call(
        self, messages, models, temperature, max_tokens, tools=None,
    ) -> LLMResult:
        client = await self._http()
        payload = {
            "model": models[0],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "usage": {"include": True},  # OpenRouter renvoie le coût réel
        }
        if len(models) > 1:
            payload["models"] = models  # failover natif
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        resp = await client.post(OPENROUTER_URL, json=payload)
        if resp.status_code >= 400:
            err = LLMError(f"OpenRouter {resp.status_code}: {resp.text[:300]}")
            err.status = resp.status_code  # type: ignore[attr-defined]
            raise err
        try:
            data = resp.json()
        except ValueError as exc:
            # 200 avec corps non-JSON (page d'erreur de proxy, réponse tronquée) :
            # doit rester une LLMError pour déclencher retry/bascule secours.
            raise LLMError(f"Réponse OpenRouter non-JSON : {resp.text[:200]!r}") from exc
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"Réponse OpenRouter sans 'choices' : {str(data)[:200]}")
        choice = choices[0]
        msg = choice.get("message", {}) or {}
        text = msg.get("content") or ""
        usage = data.get("usage", {}) or {}
        return LLMResult(
            text=text,
            model=data.get("model", models[0]),
            prompt_tok=int(usage.get("prompt_tokens", 0)),
            completion_tok=int(usage.get("completion_tokens", 0)),
            cost=float(usage.get("cost", 0.0) or 0.0),
            tool_calls=msg.get("tool_calls") or None,
            finish_reason=choice.get("finish_reason"),
        )

    async def _call_local(self, messages, model, url, temperature, max_tokens,
                          tools=None, max_retries=2, api_key=None, label="secours") -> LLMResult:
        """Appel à un endpoint OpenAI-compatible HORS OpenRouter : Ollama local
        (api_key=None → l'auth OpenRouter du client partagé est ignorée par Ollama)
        OU une API DIRECTE de secours (DeepSeek/OpenAI/Groq… → api_key fourni,
        envoyé en Authorization par requête, écrase celui d'OpenRouter). Pas de
        budget/circuit-breaker/failover : c'est le dernier rempart."""
        client = await self._http()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        last_err = None
        for attempt in range(max_retries + 1):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code >= 400:
                    raise LLMError(f"{label} {resp.status_code}: {resp.text[:200]}")
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise LLMError(f"Réponse {label} non-JSON : {resp.text[:200]!r}") from exc
                choice = (data.get("choices") or [{}])[0]
                msg = choice.get("message", {}) or {}
                usage = data.get("usage", {}) or {}
                return LLMResult(
                    text=msg.get("content") or "",
                    model=data.get("model", model),
                    prompt_tok=int(usage.get("prompt_tokens", 0)),
                    completion_tok=int(usage.get("completion_tokens", 0)),
                    cost=0.0,
                    tool_calls=msg.get("tool_calls") or None,
                    finish_reason=choice.get("finish_reason"),
                )
            except (httpx.HTTPError, LLMError) as exc:
                last_err = exc
                if attempt < max_retries:
                    from kaley.backoff import backoff_delay
                    await asyncio.sleep(backoff_delay(attempt, base=1.0))
        raise LLMError(f"Secours « {label} » injoignable ({url}) après {max_retries + 1} essais : {last_err}.")

    def _emergency_options(self) -> list[dict]:
        """Ordre des secours quand OpenRouter est HS (chacun inerte si non configuré).
        1) API DIRECTE (KALEY_EMERGENCY_API_*) — DeepSeek/OpenAI/Groq… ; puis
        2) modèle LOCAL (KALEY_EMERGENCY_MODEL via Ollama). Vide = « ne rien tenter »."""
        opts = []
        # Plan B — API directe OpenAI-compatible.
        if self.cfg.emergency_api_url and self.cfg.emergency_api_model:
            opts.append({"url": self.cfg.emergency_api_url, "key": self.cfg.emergency_api_key or None,
                         "model": self.cfg.emergency_api_model, "label": "API directe"})
        # Plan C — Ollama sur GPU loué (GPU loué) ou local (URL vide → localhost).
        if self.cfg.model_emergency_local:
            from kaley import llm_override
            url = self.cfg.emergency_local_url or llm_override.DEFAULT_URL
            label = "Ollama GPU" if self.cfg.emergency_local_url else "Ollama local"
            opts.append({"url": url, "key": None,
                         "model": self.cfg.model_emergency_local, "label": label})
        return opts


_llm: LLMClient | None = None


def get_llm() -> LLMClient:
    global _llm
    if _llm is None:
        from kaley.config import config
        from kaley.db import get_db
        guard = BudgetGuard(get_db(), config.budget)
        _llm = LLMClient(config, guard)
    return _llm


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()
