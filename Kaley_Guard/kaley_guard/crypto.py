# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Socle crypto partagé (coffre + table) : clé locale, AES-256-GCM, verrou fichier.

La clé (32 octets) est générée localement au premier usage, chmod 600, jamais
transmise, jamais commitée. Tout fichier chiffré = en-tête magique + nonce + ct.
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"KGV1"     # en-tête des fichiers chiffrés Kaley_Guard
_NONCE = 12

try:
    import fcntl

    @contextmanager
    def file_lock(path: Path):
        """Verrou INTER-PROCESSUS (flock) : plusieurs programmes peuvent partager
        le même workspace (proxy + bibliothèque + appli hôte) sans se perdre
        d'écritures au read-modify-write."""
        lp = path.with_suffix(path.suffix + ".lock")
        with open(lp, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
except ImportError:  # pas de fcntl (Windows) : verrou thread seulement
    @contextmanager
    def file_lock(path: Path):  # noqa: ARG001
        yield


def atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    try:
        os.chmod(tmp, mode)
    except OSError:
        pass
    tmp.replace(path)


def resolve_key(key_path: Path, key_hex: str = "") -> bytes:
    """Clé effective : `key_hex` (64 hex — fournie par le développeur, ex. depuis
    son gestionnaire de secrets via KG_KEY) prime ; sinon fichier local
    (auto-généré au premier usage)."""
    if key_hex:
        k = bytes.fromhex(key_hex)
        if len(k) != 32:
            raise ValueError("KG_KEY doit faire 64 caractères hexadécimaux (32 octets)")
        return k
    return load_or_create_key(key_path)


def load_or_create_key(key_path: Path) -> bytes:
    try:
        k = key_path.read_bytes()
        if len(k) == 32:
            return k
    except OSError:
        pass
    k = os.urandom(32)
    atomic_write(key_path, k)
    return k


def encrypt(key: bytes, plaintext: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, plaintext, None)


def decrypt(key: bytes, blob: bytes) -> bytes:
    if not blob.startswith(MAGIC):
        raise ValueError("pas un fichier chiffré Kaley_Guard")
    body = blob[len(MAGIC):]
    return AESGCM(key).decrypt(body[:_NONCE], body[_NONCE:], None)
