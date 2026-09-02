# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Palier 3 — modèle tampon LOCAL : détection PII CONTEXTUELLE par petit LLM.

Les règles attrapent le STRUCTURÉ (IBAN mod-97, cartes Luhn…), le NER attrape
les ENTITÉS (noms/lieux/orgs). Reste le CONTEXTUEL, que seule la compréhension
attrape : « le code du portail est 4712 », « mon mot de passe c'est azerty12 »,
« je gagne 3 200 € par mois ». C'est le rôle de cette couche.

SOUVERAINETÉ ABSOLUE : le modèle tourne EN LOCAL (Ollama, llama.cpp server,
vLLM… tout endpoint OpenAI-compatible sur localhost). Cette couche n'appellera
JAMAIS une URL non-locale : garde-fou codé en dur — un pare-feu vie privée qui
enverrait le texte au cloud pour le protéger serait une farce.

ANTI-HALLUCINATION : un LLM peut inventer. Chaque valeur retournée est donc
validée VERBATIM (sous-chaîne exacte du texte) avant d'être masquée — une
valeur inventée est jetée. Le LLM propose, le code dispose.

OPTIONNEL, dégradation propre : `KG_LLM=off` par défaut ; endpoint absent ou
timeout → [] et le cœur règles continue. Best-effort, comme le NER : pour une
GARANTIE, le coffre reste la référence.

Env : KG_LLM (off|on, déf. off), KG_LLM_URL (déf. http://127.0.0.1:11434/v1 —
Ollama), KG_LLM_MODEL (déf. qwen2.5:1.5b), KG_LLM_TIMEOUT (s, déf. 20).
Mise en route type :  ollama pull qwen2.5:1.5b  →  KG_LLM=on

Note : seuls les ~6000 premiers caractères d'un message sont soumis au tampon
LLM (borne de coût/latence) ; au-delà, les couches règles/NER continuent de
couvrir tout le texte.
"""
from __future__ import annotations

import json
import logging
import os
import re
from urllib.parse import urlparse

log = logging.getLogger("kaley_guard.detect_llm")

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_CHARS = 6000

# Familles autorisées en sortie du LLM → pseudonymes [[FAMILLE_n]].
# (Les sujets art. 9 — santé, opinions… — ne sont PAS masqués par principe :
# c'est le rôle de KG_TOPICS. Le LLM ne doit remonter que des IDENTIFIANTS.)
_KINDS = {
    "SECRET": "SECRET",        # mots de passe, codes, PIN, phrases de récup…
    "CODE": "SECRET",
    "MOTDEPASSE": "SECRET",
    "PERSONNE": "PERSONNE",
    "LIEU": "LIEU",
    "ADRESSE": "LIEU",
    "ORG": "ORG",
    "DATE_NAISSANCE": "DATENAISSANCE",
    "MONTANT": "MONTANT",      # salaires, soldes, loyers — révélateurs
    "IDENTIFIANT": "SECRET",   # logins, n° de dossier/client/contrat
}

_PROMPT = (
    "Tu es un détecteur de données sensibles pour un pare-feu de confidentialité. "
    "Extrait du texte les valeurs qu'un tiers ne devrait pas voir : mots de passe, "
    "codes/PIN, identifiants, noms de personnes, adresses/lieux précis, organisations, "
    "dates de naissance, montants personnels (salaire, solde, loyer).\n"
    "RÈGLES STRICTES :\n"
    "1. Copie chaque valeur MOT POUR MOT depuis le texte (aucune reformulation).\n"
    "2. Types autorisés : SECRET, PERSONNE, LIEU, ORG, DATE_NAISSANCE, MONTANT, IDENTIFIANT.\n"
    "3. N'extrait PAS les sujets (maladie, opinion…) — seulement des valeurs précises.\n"
    "4. Rien de sensible → liste vide.\n"
    "Réponds UNIQUEMENT en JSON : {\"items\": [{\"valeur\": \"...\", \"type\": \"...\"}]}"
)

# Cache de sonde : (url_sondée -> bool joignable). Re-sondé si l'URL change,
# et ré-essayé périodiquement pour ne pas figer « absent » si Ollama démarre après.
_PROBE: dict[str, tuple[float, bool]] = {}
_PROBE_TTL = 60.0            # re-sonde un endpoint au plus toutes les 60 s
_clock = 0.0                 # horloge logique (Date.now indispo ici) : incrémentée par appel


def _cfg() -> tuple[str, str, float]:
    try:
        timeout = float(os.environ.get("KG_LLM_TIMEOUT", "20") or 20)
    except ValueError:
        timeout = 20.0
    return (os.environ.get("KG_LLM_URL", "").strip() or "http://127.0.0.1:11434/v1",
            os.environ.get("KG_LLM_MODEL", "").strip() or "qwen2.5:1.5b",
            timeout)


def _is_local(url: str) -> bool:
    """Garde-fou DUR : uniquement la machine locale. Une URL malformée (ex.
    IPv6 mal fermée) ou sans schéma → NON local (refusé), jamais d'exception."""
    try:
        p = urlparse(url)
    except ValueError:
        return False
    if p.scheme not in ("http", "https"):   # « 127.0.0.1:11434 » sans http:// → refusé
        return False
    try:
        host = (p.hostname or "").lower()
    except ValueError:
        return False
    return host in _LOCAL_HOSTS


def available() -> bool:
    """True si l'endpoint LOCAL répond à /models avec un code OK. Re-sondé quand
    l'URL change ou après _PROBE_TTL (Ollama peut démarrer après le 1er appel)."""
    global _clock
    url, _, _ = _cfg()
    if not _is_local(url):
        # log une seule fois par URL refusée (évite le spam)
        if _PROBE.get(url) != (0.0, False):
            log.warning("KG_LLM_URL non-locale/malformée (%r) — couche LLM REFUSÉE "
                        "(souveraineté).", url)
            _PROBE[url] = (0.0, False)
        return False
    _clock += 1.0
    cached = _PROBE.get(url)
    if cached is not None and (_clock - cached[0]) < _PROBE_TTL:
        return cached[1]
    ok = False
    try:
        import httpx
        r = httpx.get(f"{url.rstrip('/')}/models", timeout=3)
        ok = (r.status_code < 400)          # 404/500 → PAS un endpoint valide
    except Exception:  # noqa: BLE001
        ok = False
    _PROBE[url] = (_clock, ok)
    log.info("Tampon LLM local (%s) : %s", url, "ok" if ok else "indisponible")
    return ok


def detect_llm(text: str) -> list[tuple[str, str]]:
    """Texte → [(valeur, famille)] via le LLM LOCAL. [] si indisponible/échec.
    Chaque valeur est validée VERBATIM (anti-hallucination). Ne lève JAMAIS."""
    try:
        if not text or not text.strip() or not available():
            return []
        url, model, timeout = _cfg()
        if not _is_local(url):              # re-check APRÈS available() : URL a pu changer
            return []
        import httpx
        r = httpx.post(
            f"{url.rstrip('/')}/chat/completions",
            json={"model": model, "temperature": 0, "max_tokens": 500,
                  "messages": [{"role": "system", "content": _PROMPT},
                               {"role": "user", "content": text[:_MAX_CHARS]}]},
            timeout=timeout)
        r.raise_for_status()
        content = (r.json()["choices"][0]["message"]["content"] or "").strip()
    except Exception as exc:  # noqa: BLE001 — best-effort, jamais bloquant
        log.warning("Tampon LLM : appel échoué (%s)", type(exc).__name__)
        return []

    # Le modèle peut ajouter du texte autour ou après le JSON. On tente d'abord
    # un parse direct, puis on cherche le PREMIER objet {...} équilibré.
    items = _extract_items(content)
    if items is None:
        return []

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for it in items[:20]:                       # borne anti-emballement
        if not isinstance(it, dict):
            continue
        val = str(it.get("valeur", "")).strip()
        kind = _KINDS.get(str(it.get("type", "")).strip().upper())
        if not kind or len(val) < 3 or val in seen:
            continue
        if val not in text:                     # ANTI-HALLUCINATION : verbatim ou rien
            log.debug("Tampon LLM : valeur non-verbatim écartée (%r)", val[:30])
            continue
        seen.add(val)
        out.append((val, kind))
    return out


def _extract_items(content: str) -> list | None:
    """JSON du modèle → liste d'items. Robuste au texte parasite avant/après et
    aux ```json … ```. None si rien d'exploitable (≠ [] = « rien de sensible »)."""
    if not content:
        return None
    # 1) parse direct
    try:
        d = json.loads(content)
        if isinstance(d, dict):
            return d.get("items", [])
    except (json.JSONDecodeError, ValueError):
        pass
    # 2) premier objet {...} ÉQUILIBRÉ (pas de regex greedy qui avale un } tardif)
    depth = start = 0
    for i, ch in enumerate(content):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    d = json.loads(content[start:i + 1])
                    if isinstance(d, dict):
                        return d.get("items", [])
                except (json.JSONDecodeError, ValueError):
                    continue
    return None
