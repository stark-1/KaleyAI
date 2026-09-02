# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Sessions de conversation de Kaley — un fil Telegram unique, multi-sessions.

Par défaut AUTOMATIQUE : un silence de plus de GAP_HOURS (def. 3 h) ouvre une
nouvelle session → Kaley ne « continue » pas un vieux sujet quand tu reviens.
Commandes optionnelles pour gérer à la main : /nouveau, /reprendre, /sessions.

La mémoire LONG TERME (faits, préférences) reste GLOBALE, hors sessions.
Réglage : KALEY_SESSION_GAP_H.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from kaley.config import config

GAP_HOURS = float(os.environ.get("KALEY_SESSION_GAP_H", "3"))
_STATE = config.workspace / "session_state.json"


_cache: dict = {"mtime": None, "data": {}}


def _state() -> dict:
    # Cache invalidé par mtime : pas de lecture disque si le fichier n'a pas changé.
    try:
        m = _STATE.stat().st_mtime
    except OSError:
        return {}
    if _cache["mtime"] != m:
        try:
            _cache["data"] = json.loads(_STATE.read_text(encoding="utf-8"))
            _cache["mtime"] = m
        except Exception:  # noqa: BLE001
            return {}
    return dict(_cache["data"])


def _save(s: dict) -> None:
    # Écriture atomique : session_state.json est écrit par plusieurs process
    # (cerveau + conversation vocale live) → un lecteur ne doit pas tomber sur un
    # fichier tronqué (→ _state() renverrait {} → nouvelle session parasite).
    # Tmp UNIQUE par écriture : avec un nom fixe, deux écrivains concurrents se
    # volent le fichier (le replace du 1er efface le tmp du 2e → FileNotFoundError).
    import os as _os
    import threading as _th
    tmp = _STATE.with_suffix(f".{_os.getpid()}.{_th.get_ident()}.tmp")
    tmp.write_text(json.dumps(s), encoding="utf-8")
    try:
        tmp.replace(_STATE)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    try:
        _cache["data"] = dict(s)
        _cache["mtime"] = _STATE.stat().st_mtime
    except OSError:  # noqa: BLE001
        pass


def _max_sid(db) -> int:
    r = db.query_one("SELECT COALESCE(MAX(session_id),0) m FROM messages")
    return int(r["m"]) if r else 0


def resolve(db) -> int:
    """Session du PROCHAIN message : forcée (/nouveau, /reprendre), sinon auto
    (nouvelle si silence > GAP_HOURS), sinon on continue la session courante.

    Sous VERROU inter-process (revue 16/08 bis) : un tour SMS/live simultané
    relisait puis réécrivait l'état SANS la clé `forced` posée par /nouveau —
    la nouvelle session demandée par Tille sautait en silence."""
    from kaley.filelock import flock
    with flock(_STATE):
        return _resolve_verrouille(db)


def _resolve_verrouille(db) -> int:
    st = _state()          # le cache mtime relit le fichier s'il a changé
    forced = st.get("forced")
    if forced is not None:
        st["forced"] = None
        st["current"] = int(forced)
        _save(st)
        return int(forced)
    # On se base sur le dernier message de DIALOGUE (pas les tool/system/photos
    # qui pourraient faire dérailler le fil) ; la continuation suit le pointeur courant.
    last = db.query_one(
        "SELECT session_id, ts FROM messages WHERE role IN ('user','assistant') "
        "ORDER BY id DESC LIMIT 1")
    if last is None:
        sid = 1
    else:
        try:
            gap = (datetime.now(timezone.utc) - datetime.fromisoformat(last["ts"])).total_seconds() / 3600
        except Exception:  # noqa: BLE001
            gap = 0.0
        if gap >= GAP_HOURS:
            sid = _max_sid(db) + 1
        else:
            cur = st.get("current")
            sid = int(cur) if cur is not None else int(last["session_id"])
    st["current"] = sid
    _save(st)
    return sid


def current(db) -> int:
    st = _state()
    if st.get("current") is not None:
        return int(st["current"])
    last = db.query_one("SELECT session_id FROM messages ORDER BY id DESC LIMIT 1")
    return int(last["session_id"]) if last else 1


def new_session(db, title: str = "") -> int:
    """Force une nouvelle session au prochain message. Sous verrou : un resolve
    concurrent (SMS/live) ne doit pas écraser le `forced` qu'on pose ici."""
    from kaley.filelock import flock
    with flock(_STATE):
        return _new_session_verrouille(db, title)


def _new_session_verrouille(db, title: str = "") -> int:
    st = _state()
    sid = _max_sid(db) + 1
    st["forced"] = sid
    st["current"] = sid          # affichage cohérent dès /nouveau
    titles = st.get("titles", {})
    if title.strip():
        titles[str(sid)] = title.strip()[:40]
    st["titles"] = titles
    _save(st)
    return sid


def resume(db, sid: int) -> bool:
    """Reprend une session existante au prochain message (sous verrou, idem)."""
    if not db.query_one("SELECT 1 FROM messages WHERE session_id=? LIMIT 1", (sid,)):
        return False
    from kaley.filelock import flock
    with flock(_STATE):
        st = _state()
    st["forced"] = int(sid)
    st["current"] = int(sid)
    _save(st)
    return True


def title_of(db, sid: int) -> str:
    t = _state().get("titles", {}).get(str(sid))
    if t:
        return t
    fm = db.query_one("SELECT content FROM messages WHERE session_id=? AND role='user' ORDER BY id LIMIT 1", (sid,))
    return (" ".join((fm["content"] if fm else "").split())[:40]) or "(vide)"


def list_sessions(db, limit: int = 10) -> list[dict]:
    rows = db.query(
        "SELECT session_id, COUNT(*) n, MAX(ts) last_ts FROM messages "
        "WHERE role IN ('user','assistant') GROUP BY session_id ORDER BY session_id DESC LIMIT ?", (limit,))
    cur = current(db)
    return [{"id": int(r["session_id"]), "title": title_of(db, int(r["session_id"])),
             "count": r["n"], "last": r["last_ts"], "current": int(r["session_id"]) == cur}
            for r in rows]
