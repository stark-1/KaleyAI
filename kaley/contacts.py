# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Carnet de contacts autorisés pour la téléphonie vers un TIERS.

Kaley ne peut, par défaut, joindre QUE Tille (owner). Pour appeler/texter
quelqu'un d'autre, il faut : (1) l'option `KALEY_TELEPHONY_TIERS=1`, (2) une
DÉROGATION explicite de Tille à chaque envoi (bouton Telegram). Ce module ne
fait que RÉSOUDRE un destinataire (« Marc » → +33…) et tenir un carnet — il
n'envoie rien. Fichier `workspace/contacts.json` (gitignoré, données perso).
"""
from __future__ import annotations

import json
import logging
import os
import re

log = logging.getLogger("kaley.contacts")


def _path():
    from kaley.config import config
    return config.workspace / "contacts.json"


def _load() -> dict:
    try:
        d = json.loads(_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 — absent / illisible → carnet vide
        return {}


def _save(d: dict) -> None:
    _path().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def _key(nom: str) -> str:
    """Clé de carnet robuste à la DICTÉE (revue 16/08 bis) : accents décomposés
    retirés (« Rémy » NFD = « Rémy » NFC), tirets = espaces (« Jean-Marc » =
    « Jean Marc »), espaces compactés, minuscules."""
    import unicodedata
    s = unicodedata.normalize("NFKD", (nom or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("-", " ").replace("'", " ")
    return re.sub(r"\s+", " ", s.strip().lower())


def _entree(d: dict, nom: str):
    """Cherche une entrée par clé normalisée SANS réécrire le carnet (correcteur
    exigeant 16/08 : la re-normalisation en masse ÉCRASAIT les homonymes —
    « Jean-Marc » et « Jean Marc » fusionnaient, un numéro disparaissait)."""
    k = _key(nom)
    ent = d.get(k)
    if isinstance(ent, dict):
        return k, ent
    for kk, v in d.items():
        if isinstance(v, dict) and _key(v.get("nom", kk)) == k:
            return kk, v
    return k, None


def to_e164(raw: str, country: str | None = None) -> str | None:
    """Numéro → E.164 « +CC… », ou None si non exploitable.

    « +33XXXXXXXXX » inchangé ; « 06XXXXXXXX » → indicatif national
    (`TELEPHONY_COUNTRY_CODE`, défaut 33) ; « 0033… » → « +33… ». Longueur
    E.164 : 8 à 15 chiffres. Le numéro résolu est TOUJOURS montré à Tille dans
    la dérogation, donc une conversion douteuse est rattrapable à l'œil."""
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        return None
    s = (raw or "").strip()
    if s.startswith("+"):
        e = digits
    elif digits.startswith("00"):
        e = digits[2:]
    elif digits.startswith("0") and len(digits) >= 9:
        cc = (country or os.environ.get("TELEPHONY_COUNTRY_CODE", "33")).strip().lstrip("+")
        e = (cc + digits[1:]) if cc.isdigit() else digits
    else:
        e = digits                      # international déjà sans « + »
    return "+" + e if e.isdigit() and 8 <= len(e) <= 15 else None


def _looks_like_number(dest: str) -> bool:
    s = (dest or "").strip()
    return bool(re.fullmatch(r"[+0-9][0-9 .()\-]{5,}", s))


def resolve(destinataire: str) -> tuple[str | None, str | None]:
    """(nom_affiché, numéro_E164) pour un nom OU un numéro brut, sinon (None, None).

    LOCAL seulement (rapide, sans réseau). Le repli Google Contacts vit dans
    `resolve_google` (bloquant) — les outils tiers enchaînent les deux."""
    dest = (destinataire or "").strip()
    if not dest:
        return None, None
    if _looks_like_number(dest):
        num = to_e164(dest)
        return (dest, num) if num else (None, None)
    _, ent = _entree(_load(), dest)
    if ent:
        return ent.get("nom", dest), ent.get("numero")
    return None, None


def resolve_google(nom: str) -> tuple[str | None, str | None]:
    """Repli Google Contacts : cherche `nom` dans le carnet Google du propriétaire
    (People API, scope déjà accordé) → (nom_affiché, numéro_E164) ou (None, None).

    BLOQUANT (réseau) : appeler via asyncio.to_thread. Best-effort — toute panne
    (jeton, réseau, aucun numéro) renvoie (None, None), jamais d'exception. Le
    numéro RÉSOLU est de toute façon remontré à Tille au 2e contrôle, donc une
    conversion douteuse (national → indicatif défaut) reste rattrapable à l'œil."""
    nom = (nom or "").strip()
    if not nom:
        return None, None
    try:
        from kaley import google_auth
        if not google_auth.is_configured():
            return None, None
        svc = google_auth.service("people", "v1")
        res = svc.people().searchContacts(
            query=nom, readMask="names,phoneNumbers").execute()
        for r in res.get("results", []):
            p = r.get("person", {})
            phones = p.get("phoneNumbers", [])
            if not phones:
                continue
            display = (p.get("names", [{}])[0].get("displayName") or nom)
            # canonicalForm = déjà E.164 (fiable) ; sinon on normalise le brut.
            raw = phones[0].get("canonicalForm") or phones[0].get("value", "")
            num = to_e164(raw)
            if num:
                return display, num
        return None, None
    except Exception as exc:  # noqa: BLE001
        log.warning("resolve_google KO (%s) — repli sans Google.", exc)
        return None, None


def add(nom: str, numero: str) -> tuple[bool, str]:
    nom = (nom or "").strip()
    num = to_e164(numero)
    if not nom:
        return False, "Nom manquant."
    if not num:
        return False, (f"Numéro « {numero} » invalide — donne-le au format international "
                       "(ex. +33XXXXXXXXX) ou national (06XXXXXXXX).")
    d = _load()
    ancienne_cle, _ = _entree(d, nom)
    d.pop(ancienne_cle, None)               # mise à jour propre, jamais de doublon
    d[_key(nom)] = {"nom": nom, "numero": num}
    _save(d)
    return True, f"{nom} → {num}"


def remove(nom: str) -> bool:
    d = _load()
    cle, ent = _entree(d, nom)
    if ent is not None and cle in d:
        del d[cle]
        _save(d)
        return True
    return False


def listing() -> list[dict]:
    return sorted(_load().values(), key=lambda e: e.get("nom", "").lower())


def audit_tiers(kind: str, nom: str, numero: str, message: str) -> None:
    """Journal d'audit des envois vers un tiers — CŒUR UNIQUE (importable sans
    effet de bord : ni @tool ni enregistrement). Utilisé par les outils tiers
    ET les envois programmés."""
    try:
        from kaley import clock
        from kaley.config import config
        line = (f"{clock.now_local().isoformat()}\t{kind}\t{nom}\t{numero}\t"
                f"{(message or '')[:200].replace(chr(9), ' ').replace(chr(10), ' ')}\n")
        with (config.workspace / "telephony_tiers.log").open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:  # noqa: BLE001
        log.debug("audit tiers inécrivable")
