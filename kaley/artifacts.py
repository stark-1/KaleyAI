# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Archivage des créations de Kaley (images, PDF, documents).

Chaque artefact produit est écrit sur disque (config.artifacts_dir, par défaut
~/Documents/Kaley) avec un nom daté stable, et indexé en base (table artifacts).
But : pouvoir y revenir plus tard — « reprends le PDF d'hier », « renvoie la
photo ». L'archivage est best-effort : il ne doit JAMAIS faire échouer l'envoi.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("kaley.artifacts")


def _dir() -> Path:
    from kaley.config import config
    d = config.artifacts_dir
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe(name: str) -> str:
    name = re.sub(r"[^\w.\- ]", "_", name).strip().replace(" ", "_")
    return name or "artefact"


def archive(kind: str, filename: str, data: bytes, summary: str = "") -> dict | None:
    """Écrit l'artefact sur disque + l'indexe en base. Renvoie ses métadonnées
    (ou None si l'archivage échoue — l'envoi continue quoi qu'il arrive)."""
    try:
        from kaley.db import get_db
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        safe = _safe(filename)
        path = _dir() / f"{stamp}_{safe}"
        path.write_bytes(data)
        aid = get_db().add_artifact(kind, safe, str(path), summary[:300], len(data))
        log.info("Artefact archivé #%d %s (%d Ko)", aid, safe, len(data) // 1024)
        return {"id": aid, "kind": kind, "filename": safe, "path": str(path),
                "summary": summary, "bytes_len": len(data)}
    except Exception as exc:  # noqa: BLE001 — best effort
        log.warning("Archivage artefact échoué (%s)", exc)
        return None


def listing(query: str = "", limit: int = 20) -> list[dict]:
    from kaley.db import get_db
    return [dict(r) for r in get_db().list_artifacts(limit=limit, query=query)]


def get(ident) -> dict | None:
    from kaley.db import get_db
    row = get_db().get_artifact(ident)
    return dict(row) if row else None


def load_bytes(ident) -> tuple[str, bytes] | None:
    """(filename, octets) d'un artefact archivé, ou None s'il n'existe plus."""
    meta = get(ident)
    if not meta:
        return None
    p = Path(meta["path"])
    if not p.exists():
        return None
    return meta["filename"], p.read_bytes()
