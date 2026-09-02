# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Le COFFRE — valeurs déclarées sensibles par l'utilisateur (persistantes).

CHIFFRÉ AU REPOS (AES-256-GCM, même clé locale que la table) — cohérent avec la
promesse « base jamais en clair ». Migration transparente : un ancien coffre v1
en JSON clair (`[{value, label, kind}]`, format partagé avec KaleyAI) est lu tel
quel et re-chiffré à la première écriture. chmod 600, JAMAIS commité.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from kaley_guard import crypto

log = logging.getLogger("kaley_guard.vault")


class VaultUnreadable(RuntimeError):
    """Coffre présent mais indéchiffrable — ne JAMAIS traiter comme vide."""


class Vault:
    def __init__(self, path: Path, key_path: Path | None = None, key_hex: str = ""):
        self.path = Path(path)
        self.key_path = Path(key_path) if key_path else self.path.with_name("guard.key")
        self.key_hex = key_hex

    def _key(self) -> bytes:
        return crypto.resolve_key(self.key_path, self.key_hex)

    def _load(self) -> list[dict]:
        try:
            raw = self.path.read_bytes()
        except OSError:
            return []
        if raw.startswith(crypto.MAGIC):
            try:
                return json.loads(crypto.decrypt(self._key(), raw))
            except Exception as exc:  # noqa: BLE001
                # FAIL-CLOSED (audit 26/07) : « illisible » ≠ « vide ». Requalifier
                # une corruption en coffre vide revenait à envoyer les secrets EN
                # CLAIR au cloud. On lève : l'appelant (engine) décide selon KG_FAIL.
                log.error("coffre chiffré ILLISIBLE (clé changée ou fichier corrompu) — "
                          "refus de considérer le coffre comme vide.")
                raise VaultUnreadable("coffre chiffré illisible") from exc
        try:
            return json.loads(raw)   # héritage v1 : JSON clair (migré à la 1re écriture)
        except Exception as exc:  # noqa: BLE001
            # (audit 27/07) Un fichier PRÉSENT mais ni chiffré ni JSON valide est
            # CORROMPU, pas « hérité vide » : le requalifier en [] rouvrait le
            # fail-open que le bloc ci-dessus vient de fermer. Fichier absent =
            # légitime (return [] plus haut) ; fichier illisible = refus.
            if raw.strip():
                log.error("coffre présent mais ILLISIBLE (ni chiffré, ni JSON) — refus.")
                raise VaultUnreadable("coffre illisible (format inconnu)") from exc
            return []

    def _save(self, items: list[dict]) -> None:
        blob = crypto.encrypt(self._key(), json.dumps(items, ensure_ascii=False).encode())
        crypto.atomic_write(self.path, blob)

    def add(self, value: str, label: str = "", kind: str = "SECRET") -> bool:
        value = (value or "").strip()
        if len(value) < 3:
            return False
        kind = re.sub(r"[^A-Z]", "", (kind or "SECRET").upper()) or "SECRET"
        with crypto.file_lock(self.path):
            items = self._load()
            if any(i["value"] == value for i in items):
                return True  # déjà protégé (idempotent)
            items.append({"value": value, "label": (label or "")[:60], "kind": kind})
            self._save(items)
        return True

    def remove(self, label_or_value: str) -> int:
        key = (label_or_value or "").strip().lower()
        with crypto.file_lock(self.path):
            items = self._load()
            kept = [i for i in items if key not in (i["label"].lower(), i["value"].lower())]
            if len(kept) != len(items):
                self._save(kept)
        return len(items) - len(kept)

    def migrate_if_clear(self) -> bool:
        """Re-chiffre immédiatement un coffre v1 en clair. Renvoie True si migré."""
        try:
            raw = self.path.read_bytes()
        except OSError:
            return False
        if raw.startswith(crypto.MAGIC):
            return False
        with crypto.file_lock(self.path):
            items = self._load()
            if items:
                self._save(items)
                log.info("coffre migré : JSON clair → chiffré AES-256-GCM")
                return True
        return False

    def items(self) -> list[dict]:
        return self._load()

    def list_masked(self) -> list[dict]:
        """Liste SANS révéler les valeurs (label + type + aperçu masqué)."""
        out = []
        for i in self._load():
            v = i["value"]
            preview = (v[:2] + "…" + v[-2:]) if len(v) > 6 else "…"
            out.append({"label": i["label"] or "(sans nom)", "kind": i["kind"], "apercu": preview})
        return out

    def labels_in(self, text: str) -> list[str]:
        """Valeurs du coffre présentes dans `text` → labels (jamais les valeurs).
        Garde-fou sortant : à vérifier avant d'envoyer un texte à un tiers."""
        if not text:
            return []
        return [i["label"] or i["kind"] for i in self._load()
                if i.get("value") and i["value"] in text]


class MemoryVault(Vault):
    """Coffre en RAM (mode éphémère) : même interface, rien au repos —
    tout disparaît avec le processus."""

    def __init__(self):  # noqa: super non appelé — pas de fichiers
        self._items: list[dict] = []

    def _load(self) -> list[dict]:
        return list(self._items)

    def _save(self, items: list[dict]) -> None:
        self._items = list(items)

    def add(self, value: str, label: str = "", kind: str = "SECRET") -> bool:
        value = (value or "").strip()
        if len(value) < 3:
            return False
        kind = re.sub(r"[^A-Z]", "", (kind or "SECRET").upper()) or "SECRET"
        if any(i["value"] == value for i in self._items):
            return True
        self._items.append({"value": value, "label": (label or "")[:60], "kind": kind})
        return True

    def remove(self, label_or_value: str) -> int:
        key = (label_or_value or "").strip().lower()
        before = len(self._items)
        self._items = [i for i in self._items
                       if key not in (i["label"].lower(), i["value"].lower())]
        return before - len(self._items)

    def migrate_if_clear(self) -> bool:
        return False


class NullVault(MemoryVault):
    """Coffre DÉSACTIVÉ (KG_VAULT=0) : le développeur ne veut que la détection
    automatique — add() refuse, tout le reste est vide."""

    def add(self, value: str, label: str = "", kind: str = "SECRET") -> bool:  # noqa: ARG002
        return False
