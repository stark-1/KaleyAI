# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Table de correspondance pseudonyme ↔ valeur réelle — CHIFFRÉE au repos.

- AES-256-GCM (socle `crypto`), clé locale, chmod 600, jamais transmise.
- STABLE : une valeur garde le même pseudonyme (`[[IBAN_1]]`) sur toute sa vie
  — cohérence intra ET inter-conversations (piège n°1 de la spec).
- CANONIQUE : « 06.12.34.56.78 » et « 0612345678 » = même donnée → même
  pseudonyme (clé de table = forme canonique, valeur restituée = 1re rencontrée).
- Rétention : `ttl_days` (0 = jamais purgé) + `purge()` manuel.
- Multi-processus : flock + relecture à chaque opération, écriture atomique.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from kaley_guard import crypto
from kaley_guard.crypto import file_lock  # ré-export (compat)
from kaley_guard.detect import canon

log = logging.getLogger("kaley_guard.mapping")

__all__ = ["EncryptedMapping", "file_lock"]


# Schéma de la table — VERSIONNÉ : le format est amené à évoluer (entités NER
# « Personne_A », portée par session, rotation de clé…). Une version supérieure
# lue par un code ancien = table considérée illisible (fail-safe) ; un code neuf
# migrera les versions antérieures champ par champ (les entrées sont des dicts
# extensibles : v/k/t aujourd'hui, +type d'entité/session demain).
_SCHEMA = 1
class MappingUnreadable(RuntimeError):
    """Table présente mais indéchiffrable — ne JAMAIS repartir à vide."""


_EMPTY = {"version": _SCHEMA, "counters": {}, "entries": {}}


class EncryptedMapping:
    def __init__(self, key_path: Path, map_path: Path, ttl_days: float = 0, key_hex: str = ""):
        self.key_path = Path(key_path)
        self.map_path = Path(map_path)
        self.ttl_days = ttl_days
        self.key_hex = key_hex

    def _key(self) -> bytes:
        return crypto.resolve_key(self.key_path, self.key_hex)

    def _load(self) -> dict:
        # entries : {ph: {"v": 1re valeur rencontrée, "k": forme canonique, "t": epoch}}
        try:
            raw = self.map_path.read_bytes()
        except OSError:
            return dict(_EMPTY, counters={}, entries={})
        try:
            data = json.loads(crypto.decrypt(self._key(), raw))
        except Exception as exc:  # noqa: BLE001
            # FAIL-CLOSED (audit 26/07) : repartir à vide REMET LES COMPTEURS À
            # ZÉRO — [[IBAN_1]] d'une ancienne conversation désignerait alors
            # l'IBAN de quelqu'un d'autre. Incident de confidentialité, pas
            # simple perte de service.
            log.error("table de correspondance ILLISIBLE — refus de repartir à vide.")
            raise MappingUnreadable("table de correspondance illisible") from exc
        if data.get("version", 1) > _SCHEMA:
            # FAIL-SAFE (audit 26/07) : repartir à vide réattribuerait [[IBAN_1]]
            # à une AUTRE valeur, et le _save() suivant écraserait une table plus
            # récente. On refuse, exactement comme pour une table illisible.
            log.error("table de version %s > %s (module plus ancien que la table) — refus.",
                      data.get("version"), _SCHEMA)
            raise MappingUnreadable(
                f"table de schéma v{data.get('version')} > v{_SCHEMA} : "
                "mets à jour kaley-guard (ne PAS écraser la table).")
        data.setdefault("version", _SCHEMA)
        if self.ttl_days > 0:
            limit = time.time() - self.ttl_days * 86400
            data["entries"] = {p: e for p, e in data["entries"].items() if e.get("t", 0) >= limit}
        return data

    def _save(self, data: dict) -> None:
        data["version"] = _SCHEMA
        blob = crypto.encrypt(self._key(), json.dumps(data, ensure_ascii=False).encode())
        crypto.atomic_write(self.map_path, blob)

    # ---- opérations ---------------------------------------------------------

    def assign(self, value: str, kind: str) -> str:
        """Pseudonyme STABLE pour `value` (le crée au besoin). Deux graphies de
        la même donnée (forme canonique identique) partagent le pseudonyme."""
        ck = canon(value)
        with file_lock(self.map_path):
            data = self._load()
            for ph, e in data["entries"].items():
                if e["v"] == value or e.get("k") == ck:
                    return ph
            n = data["counters"].get(kind, 0) + 1
            data["counters"][kind] = n
            ph = f"[[{kind}_{n}]]"
            data["entries"][ph] = {"v": value, "k": ck, "t": time.time()}
            self._save(data)
            return ph

    def table(self) -> dict[str, str]:
        """{pseudonyme: valeur_réelle} — pour la restitution locale."""
        return {ph: e["v"] for ph, e in self._load()["entries"].items()}

    def purge(self) -> int:
        """Efface toute la table (les valeurs, pas la clé). Renvoie le nombre effacé."""
        with file_lock(self.map_path):
            data = self._load()
            n = len(data["entries"])
            self._save({"counters": {}, "entries": {}})
            return n


class MemoryMapping:
    """Table en RAM (mode éphémère KG_EPHEMERAL=1) : mêmes garanties de stabilité
    et de canonicité PENDANT la vie du processus — rien au repos, rien à chiffrer,
    tout disparaît à l'arrêt. Pour les intégrations qui ne veulent aucun état local."""

    def __init__(self):
        self._lock = threading.Lock()
        self._data = {"version": _SCHEMA, "counters": {}, "entries": {}}

    def assign(self, value: str, kind: str) -> str:
        ck = canon(value)
        with self._lock:
            for ph, e in self._data["entries"].items():
                if e["v"] == value or e.get("k") == ck:
                    return ph
            n = self._data["counters"].get(kind, 0) + 1
            self._data["counters"][kind] = n
            ph = f"[[{kind}_{n}]]"
            self._data["entries"][ph] = {"v": value, "k": ck, "t": time.time()}
            return ph

    def table(self) -> dict[str, str]:
        return {ph: e["v"] for ph, e in self._data["entries"].items()}

    def purge(self) -> int:
        with self._lock:
            n = len(self._data["entries"])
            self._data = {"version": _SCHEMA, "counters": {}, "entries": {}}
            return n
