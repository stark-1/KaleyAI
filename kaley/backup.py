# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Sauvegarde locale de Kaley.

Snapshot quotidien du workspace (base SQLite cohérente + fichiers mémoire) en
``backups/kaley-AAAAMMJJ-HHMMSS.tar.gz``, on garde les 7 derniers.

Note : c'est une sauvegarde LOCALE (protège des suppressions accidentelles,
pas d'une perte de la VM). Pour une copie hors-site (GitHub), il faut installer
git : ``sudo apt install git`` — ensuite on branchera le push.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from kaley.config import config

log = logging.getLogger("kaley.backup")
KEEP = 7


def _backups_dir() -> Path:
    d = config.workspace / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_backup() -> Path | None:
    bdir = _backups_dir()
    # UTC conscient (audit 27/07) : datetime.now() naïf faisait dépendre le
    # nom du fichier du fuseau de la machine, alors que tout le reste (now_iso)
    # est en UTC — deux sauvegardes « de la même heure » sur deux machines.
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    archive = bdir / f"kaley-{stamp}.tar.gz"

    # Snapshot SQLite cohérent (VACUUM INTO) plutôt que copier un fichier en WAL.
    db_snapshot = None
    try:
        if config.db_path.exists():
            _fd, _tmp = tempfile.mkstemp(suffix=".sqlite")
            os.close(_fd)                      # ne pas fuiter le descripteur
            db_snapshot = Path(_tmp)
            db_snapshot.unlink(missing_ok=True)
            src = sqlite3.connect(str(config.db_path))
            try:
                src.execute("VACUUM INTO ?", (str(db_snapshot),))
            finally:
                src.close()
    except Exception as exc:  # noqa: BLE001
        log.warning("Snapshot DB échoué (%s), on sauvegarde le fichier brut.", exc)
        db_snapshot = None

    try:
        with tarfile.open(archive, "w:gz") as tar:
            if db_snapshot and db_snapshot.exists():
                tar.add(db_snapshot, arcname="kaley.sqlite")
            elif config.db_path.exists():
                tar.add(config.db_path, arcname="kaley.sqlite")
            for md in ("IDENTITY.md", "MEMORY.md", "HEARTBEAT.md", "costs.md"):
                p = config.workspace / md
                if p.exists():
                    tar.add(p, arcname=md)
            if config.memory_dir.exists():
                tar.add(config.memory_dir, arcname="memory")
    finally:
        if db_snapshot:
            db_snapshot.unlink(missing_ok=True)

    _prune(bdir)
    log.info("Backup créé : %s (%d Ko)", archive.name, archive.stat().st_size // 1024)
    return archive


def _prune(bdir: Path) -> None:
    archives = sorted(bdir.glob("kaley-*.tar.gz"))
    for old in archives[:-KEEP]:
        old.unlink(missing_ok=True)


async def make_backup_async() -> None:
    import asyncio
    await asyncio.to_thread(make_backup)
