# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Backup git de Kaley — commit local + push vers TON dépôt GitHub privé.

Chaque nuit : snapshot cohérent de la base (VACUUM INTO), puis commit de la
mémoire + du code, et push vers GitHub si un remote « origin » est configuré.
Le push n'a lieu que si le remote existe (sinon commit local seulement).

Le token GitHub n'est JAMAIS committé : il vit dans l'URL du remote, stockée
dans .git/config (local, ignoré par git lui-même).
"""
from __future__ import annotations

import os

import logging
import sqlite3
import subprocess
from datetime import datetime, timezone

from kaley.config import config

log = logging.getLogger("kaley.git_backup")
REPO = str(config.workspace.parent)          # racine du projet (dérivée, portable)
SNAPSHOT = config.workspace / "kaley.snapshot.sqlite"


def _git(*args: str, timeout: int = 120) -> tuple[int, str]:
    r = subprocess.run(["git", "-C", REPO, *args], capture_output=True,
                       text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def _make_db_snapshot() -> None:
    """Copie cohérente de la base (sans les fichiers WAL) pour le commit."""
    if not config.db_path.exists():
        return
    SNAPSHOT.unlink(missing_ok=True)
    src = sqlite3.connect(str(config.db_path))
    try:
        src.execute("VACUUM INTO ?", (str(SNAPSHOT),))
    finally:
        src.close()


def has_remote() -> bool:
    code, out = _git("remote")
    return code == 0 and "origin" in out.split()


# Fichiers secrets couverts par secrets.bundle.enc : si l'un d'eux est plus récent
# que le bundle, on le re-chiffre avant le commit nocturne (offsite toujours frais).
_SECRET_SOURCES = (".env", "workspace/mcp.json", "workspace/google/token.json",
                   "workspace/google/client_secret.json", "workspace/google/meta.json",
                   "workspace/node.json", "node/.env",
                   "doc_interne.pdf",
                   "workspace/contacts.json", "workspace/telephony_tiers.log")


def _refresh_manual_pdf() -> None:
    """Reconstruit le manuel PDF si sa source .md a changé (le PDF part ensuite
    offsite via le bundle chiffré). Jamais bloquant."""
    from pathlib import Path
    root = Path(REPO)
    if not (root / "doc_interne.md").exists() \
            or not (root / "scripts/build_manuel.py").exists():
        return          # outillage privé absent (dépôt public) : inerte
    r = subprocess.run([str(root / ".venv/bin/python"), str(root / "scripts/build_manuel.py")],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        log.warning("Rebuild manuel PDF échoué : %s", (r.stdout + r.stderr).strip()[:150])
    elif "régénéré" in r.stdout:
        log.info("Manuel PDF régénéré (source modifiée).")


def _refresh_secrets_bundle() -> None:
    """Re-chiffre secrets.bundle.enc si un secret a changé. Silencieux et sans effet
    si la phrase (workspace/.secrets_pass) est absente — jamais bloquant pour le backup."""
    from pathlib import Path
    root = Path(REPO)
    if not (root / "workspace/.secrets_pass").exists() \
            or not (root / "scripts/backup_secrets.sh").exists():
        return          # outillage privé absent (dépôt public) : inerte
    bundle = root / "secrets.bundle.enc"
    b_mtime = bundle.stat().st_mtime if bundle.exists() else 0.0
    stale = any((root / s).exists() and (root / s).stat().st_mtime > b_mtime
                for s in _SECRET_SOURCES)
    if not stale:
        return
    r = subprocess.run(["bash", str(root / "scripts/backup_secrets.sh")],
                       capture_output=True, text=True, timeout=120)
    if r.returncode == 0:
        log.info("secrets.bundle.enc rafraîchi (un secret avait changé).")
    else:
        log.warning("Rafraîchissement du bundle secrets échoué : %s",
                    (r.stdout + r.stderr).strip()[:150])


def _refresh_media_bundle() -> None:
    """Re-chiffre media.bundle.enc (médias + notes) si le contenu a changé.
    Volumineux mais rarement modifié → mtime check strict, jamais bloquant."""
    from pathlib import Path
    root = Path(REPO)
    if not (root / "workspace/.secrets_pass").exists() \
            or not (root / "scripts/backup_media.sh").exists():
        return          # outillage privé absent (dépôt public) : inerte
    bundle = root / "media.bundle.enc"
    b_mtime = bundle.stat().st_mtime if bundle.exists() else 0.0
    newest = 0.0
    for base in (root / "Kaley_photos",
                 Path(os.environ.get("KALEY_OBSIDIAN_DIR",
                                     str(Path.home() / "Obsidian")))):
        if base.is_dir():
            for p in base.rglob("*"):
                try:
                    newest = max(newest, p.stat().st_mtime)
                except OSError:
                    pass
    if newest <= b_mtime:
        return
    r = subprocess.run(["bash", str(root / "scripts/backup_media.sh")],
                       capture_output=True, text=True, timeout=300)
    if r.returncode == 0:
        log.info("media.bundle.enc rafraîchi (médias modifiés).")
    else:
        log.warning("Rafraîchissement media bundle échoué : %s",
                    (r.stdout + r.stderr).strip()[:150])


def backup(message: str | None = None) -> str:
    """Snapshot + commit + push (si remote). Renvoie un résumé."""
    try:
        _make_db_snapshot()
    except Exception as exc:  # noqa: BLE001
        log.warning("Snapshot DB échoué : %s", exc)
    try:
        _refresh_manual_pdf()      # AVANT le bundle : un PDF frais part chiffré offsite
    except Exception as exc:  # noqa: BLE001
        log.warning("Manuel PDF : %s", exc)
    try:
        _refresh_secrets_bundle()
    except Exception as exc:  # noqa: BLE001
        log.warning("Bundle secrets : %s", exc)
    try:
        _refresh_media_bundle()
    except Exception as exc:  # noqa: BLE001
        log.warning("Bundle media : %s", exc)

    _git("add", "-A")
    msg = message or f"Backup auto {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
    code, out = _git("commit", "-m", msg)
    if "nothing to commit" in out:
        committed = "rien de neuf"
    elif code == 0:
        committed = "commit OK"
    else:
        return f"Commit échoué : {out[:150]}"

    if has_remote():
        pcode, pout = _git("push", "origin", "HEAD", timeout=180)
        pushed = "push OK" if pcode == 0 else f"push KO ({pout[:100]})"
    else:
        pushed = "pas de remote GitHub (commit local seulement)"
    log.info("Backup git : %s, %s", committed, pushed)
    return f"{committed} · {pushed}"


async def backup_job() -> None:
    import asyncio
    try:
        await asyncio.to_thread(backup)
    except Exception as exc:  # noqa: BLE001
        log.warning("Job backup git : %s", exc)
