# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Kaley_Guard — pare-feu de confidentialité LOCAL (adaptateur KaleyAI).

Le CŒUR (détection, coffre, table de correspondance chiffrée) vit dans le
module autonome `Kaley_Guard/` (destiné à son propre repo, branchable par
n'importe quel programme — proxy OpenAI-compatible inclus). Ici : la POLITIQUE
KaleyAI seulement — 2 états pilotés par /guard, DORMANT par défaut (choix
Tille), kill switch KALEY_GUARD=0.

⚠️ COMPORTEMENT EN CAS D'ÉCHEC (précisé le 2026-07-27) :
  • Guard DORMANT (défaut) ou indisponible → aucun masquage, le LLM répond
    normalement : le pare-feu ne casse jamais Kaley.
  • Guard ACTIF + coffre/table ILLISIBLES → la requête LLM est ABANDONNÉE
    (fail-closed, défaut de KG_FAIL). C'est visible pour l'utilisateur, et
    volontaire : mieux vaut une erreur qu'un envoi en clair. `KG_FAIL=open`
    inverse ce choix (masquage par règles conservé, coffre/pseudonymes perdus).

  Toi → Kaley (ta VM) → [GUARD masque] → LLM cloud (ne voit que « [[IBAN_1]] »)
                       ← [GUARD démasque] ← réponse

Le LLM raisonne sur des masques ; les ACTIONS (mail, appel…) utilisent les
VRAIES valeurs, car le démasquage a lieu avant l'exécution des outils.

Coffre partagé : `workspace/.guard_vault.json` (chmod 600, GITIGNORÉ).
Clé AES + table chiffrée : `workspace/.guard_key` / `.guard_map.enc` (gitignorés).
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from pathlib import Path

from kaley.config import config

log = logging.getLogger("kaley.guard")

_LOCK = threading.Lock()
_STATE = config.workspace / "guard.json"            # {level:int} — non sensible

_ENGINE = None
_ENGINE_ERR = False


def _ensure_guard_path() -> None:
    """Rend `kaley_guard` importable — SANS construire le moteur.

    PRIORITÉ AU PAQUET INSTALLÉ (`pip install -e .` depuis un clone kaley-guard) : sinon une copie
    embarquée figée gagnerait pour toujours. On ne retombe sur la copie locale
    que si le paquet est absent (append, jamais insert)."""
    try:
        import kaley_guard  # noqa: F401  (paquet installé)
    except ImportError:
        root = str(Path(__file__).resolve().parent.parent / "Kaley_Guard")
        if root not in sys.path:
            sys.path.append(root)


def _engine():
    """Cœur Kaley_Guard (module autonome). None si indisponible (fail-open :
    dormant en pratique dans KaleyAI, on log fort et on n'y touche plus)."""
    global _ENGINE, _ENGINE_ERR
    if _ENGINE is None and not _ENGINE_ERR:
        try:
            # PRIORITÉ AU PAQUET INSTALLÉ (`pip install -e .` d'un clone) : sinon une
            # copie embarquée figée gagnerait pour toujours et masquerait les mises
            # à jour. On ne retombe sur la copie locale que si le paquet est absent.
            _ensure_guard_path()
            from kaley_guard.config import GuardConfig
            from kaley_guard.engine import GuardEngine
            cfg = GuardConfig(
                workspace=config.workspace,
                vault_path=config.workspace / ".guard_vault.json",
                key_path=config.workspace / ".guard_key",
                map_path=config.workspace / ".guard_map.enc",
            )
            _ENGINE = GuardEngine(cfg)
        except Exception as exc:  # noqa: BLE001
            # (audit 27/07) Une exception de POLITIQUE (coffre/table illisibles)
            # ne doit PAS être requalifiée en « pare-feu indisponible » : ça
            # renvoyait les messages NON MASQUÉS, exactement ce que le refus
            # cherchait à empêcher. Seule une vraie panne rend Guard inerte.
            if type(exc).__name__ in ("VaultUnreadable", "MappingUnreadable",
                                      "MaskingIncomplete"):
                log.error("Kaley_Guard REFUSE de démarrer (%s) — la requête sera "
                          "abandonnée plutôt qu'envoyée en clair.", exc)
                raise
            _ENGINE_ERR = True
            log.exception("cœur Kaley_Guard indisponible — pare-feu inerte (fail-open)")
    return _ENGINE


# ---- niveau (politique KaleyAI) ---------------------------------------------

def _kill() -> bool:
    return os.environ.get("KALEY_GUARD", "1").strip().lower() in ("0", "false", "no", "off")


# Version de la copie EMBARQUÉE (Kaley_Guard/). Sert à détecter une divergence
# avec un paquet installé depuis un clone du dépôt kaley-guard (v0.5.2 = même code).
VENDORED_GUARD_VERSION = "0.5.2"


class MaskingBlocked(RuntimeError):
    """Le pare-feu REFUSE l'envoi : coffre/table illisible, ou valeur non masquable.

    ⚠️ Ces cas ne doivent JAMAIS être avalés (audit 27/07) : le moteur lève
    EXACTEMENT pour empêcher un envoi en clair. Les attraper silencieusement
    transformait un blocage en envoi non masqué."""


def _policy_exceptions() -> tuple:
    """Types d'exception du moteur qui signifient « NE PAS ENVOYER »."""
    # ⚠️ NE PAS appeler _engine() ici (audit 27/07) : il peut lever une exception
    # de politique, qui atterrissait dans CE except → tuple vide → l'exception
    # n'était plus reconnue → envoi en clair. Le garde-fou s'annulait lui-même.
    try:
        _ensure_guard_path()
        from kaley_guard.vault import VaultUnreadable
        from kaley_guard.mapping import MappingUnreadable
        from kaley_guard.engine import MaskingIncomplete
        return (VaultUnreadable, MappingUnreadable, MaskingIncomplete)
    except ImportError:      # module absent : aucune politique à appliquer
        return ()


def level() -> int:
    # DORMANT par défaut (choix Tille). Se réveille avec /guard on (level=1).
    # Le vrai module vit dans Kaley_Guard/ (ou le paquet `kaley-guard`).
    if _kill():
        return 0
    try:
        return int(json.loads(_STATE.read_text()).get("level", 0))
    except Exception:  # noqa: BLE001
        return 0  # défaut : dormant


def set_level(n: int) -> int:
    n = max(0, min(1, int(n)))   # 2 états : 0 = désactivé, 1 = actif
    # (incident 28/07) Un script de TEST a allumé le pare-feu sur l'instance de
    # PRODUCTION — silencieusement, parce qu'il avait oublié d'isoler son
    # workspace. Seul le flair du propriétaire l'a rattrapé. L'état d'un
    # pare-feu de confidentialité ne doit JAMAIS changer sans laisser de trace.
    _before = level()
    if _before != n:
        log.warning("Kaley_Guard : état %s → %s (pid %s, workspace %s)",
                    _before, n, os.getpid(), _STATE.parent)
    with _LOCK:
        tmp = _STATE.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"level": n}))
        tmp.replace(_STATE)
    return n


def enabled() -> bool:
    return level() > 0


# ---- coffre (délégué au cœur) -----------------------------------------------

def vault_degraded() -> bool:
    """Vrai si le coffre a basculé EN RAM (dégradation KG_FAIL=open) : les
    valeurs ajoutées disparaîtront au redémarrage (audit 27/07 — l'outil
    répondait « je la garde en local » alors qu'elle n'était plus persistée)."""
    eng = _engine()
    if eng is None:
        return False
    return type(eng.vault).__name__ == "MemoryVault" and not eng.cfg.ephemeral


def limits_line() -> str:
    """Ce que le pare-feu NE couvre pas, dit à l'endroit où l'on décide d'y croire.

    (audit 28/07) Le README annonce « proof of concept, no guarantee » ; l'interface
    disait « ne quittera jamais ta machine ». C'est l'interface qu'on lit avant de
    photographier un RIB. Deux défauts d'application SILENCIEUSE (protection
    calculée puis jetée, log annonçant le succès) ont été trouvés en une semaine
    d'audit : la bonne posture par défaut est de supposer qu'il en reste.
    """
    try:
        _ensure_guard_path()
        from kaley_guard import ocr
        img = "images screenées (OCR local actif)" if ocr.available() else \
              "⚠️ IMAGES NON screenées (OCR local absent : une photo de RIB part INTACTE)"
    except Exception:  # noqa: BLE001
        img = "⚠️ IMAGES NON screenées (OCR local indisponible)"
    return ("⚠️ PoC, sans garantie : protège les données à FORME reconnaissable "
            f"(IBAN, carte, tél, email) — pas le texte libre. {img}. "
            "Vérifie toi-même avant de t'y fier.")


def vault_add(value: str, label: str = "", kind: str = "SECRET") -> bool:
    eng = _engine()
    return eng.vault.add(value, label, kind) if eng else False


def vault_remove(label_or_value: str) -> int:
    eng = _engine()
    return eng.vault.remove(label_or_value) if eng else 0


def vault_list() -> list[dict]:
    """Liste SANS révéler les valeurs (juste label + type + aperçu masqué)."""
    eng = _engine()
    return eng.vault.list_masked() if eng else []


# ---- masquage / démasquage (délégué au cœur) --------------------------------

def mask_messages(messages: list[dict]) -> tuple[list[dict], dict]:
    """Retourne (messages_masqués, mapping placeholder→valeur_réelle).
    No-op (renvoie l'original + {}) si Guard désactivé ou rien de sensible."""
    eng = _engine()
    if not enabled() or eng is None or not messages:
        return messages, {}
    return eng.mask_messages(messages)


def screen_images(messages: list[dict]) -> tuple[list[dict], dict]:
    """Screene EN LOCAL les images des messages (OCR → caviardage ou blocage).

    (audit 27/07) `mask_messages` ne traite QUE les parts `type == "text"` :
    photographier un RIB ou une ordonnance envoyait l'image INTACTE au
    fournisseur, pare-feu allumé. Le module savait le faire (`screen_images`,
    testé, documenté) — mais seul le proxy autonome l'appelait ; KaleyAI, non.

    Renvoie (messages_screenés, stats). ⚠️ `screen_images` NE MODIFIE PAS la
    liste en place : il en reconstruit une neuve. L'appelant DOIT réassigner —
    sinon l'image est lue, le RIB détecté, le caviardage calculé… puis jeté, et
    l'original part au cloud pendant que le log annonce « caviardée ».
    (audit 28/07 : c'est exactement le défaut corrigé dans le proxy — body
    ["messages"] jamais réassigné — que j'avais reproduit à l'identique ici.)

    No-op honnête si Guard est désactivé ou si l'OCR local n'est pas installé
    (`stats["ocr"] is False`) : on ne prétend jamais avoir screené ce qu'on n'a
    pas pu lire.
    """
    eng = _engine()
    if not enabled() or eng is None or not messages:
        return messages, {"ocr": False, "images": 0}
    return eng.screen_images(messages, getattr(eng.cfg, "image_mode", "redact"))


def unmask_result(res, mapping: dict) -> None:
    """Remet les vraies valeurs dans le résultat LLM (texte + arguments d'outils),
    EN LOCAL, avant que Kaley n'agisse. Modifie `res` en place."""
    eng = _engine()
    if not mapping or eng is None:
        return
    try:
        res.text = eng.unmask_text(res.text, mapping)
    except Exception:  # noqa: BLE001
        pass
    for tc in (getattr(res, "tool_calls", None) or []):
        try:
            fn = tc.get("function") or {}
            if isinstance(fn.get("arguments"), str):
                fn["arguments"] = eng.unmask_text(fn["arguments"], mapping)
        except Exception:  # noqa: BLE001
            pass


# ---- garde-fou sortant ------------------------------------------------------

def contains_vault(text: str) -> list[str]:
    """Valeurs du COFFRE présentes dans `text` (pour signaler un envoi à un tiers).
    Renvoie la liste des labels concernés (jamais les valeurs). Actif même si le
    masquage est dormant : le coffre existe dès qu'on y met une valeur."""
    eng = _engine()
    return eng.contains_vault(text or "") if eng else []
