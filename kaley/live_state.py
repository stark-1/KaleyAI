# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""État du MODE LIVE (téléphone ET PC), partagé entre le dashboard (qui reçoit) et
le cerveau (qui lit), via workspace/live/<nœud>/.

Chaque « nœud » live (ex. `telephone`, `pc`) a son propre dossier avec :
  - la dernière IMAGE (frame.jpg) — caméra du tel OU écran/cam du PC,
  - le dernier CLIP AUDIO (audio.webm),
  - un état JSON (présence, position, batterie, horodatages).
« En ligne » = dernier contact il y a moins de ONLINE_WINDOW_S.

Les flux ne sont PAS analysés en continu : on garde juste le dernier échantillon ;
l'analyse (vision / transcription) se fait À LA DEMANDE via les outils.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

ONLINE_WINDOW_S = 15   # sans contact depuis 15 s → hors ligne (page fermée/arrière-plan)

# Les écritures d'état (touch) viennent TOUTES du process dashboard (frames toutes
# les ~2,5 s + télémétrie), via run_in_threadpool → vrais threads concurrents. Sans
# verrou : lost update (un champ écrasé). Le cerveau ne fait que LIRE.
_lock = threading.Lock()


def _clean(node: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "", (node or "telephone").lower()) or "telephone"


def _dir(node: str) -> Path:
    from kaley.config import config
    d = config.workspace / "live" / _clean(node)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(node: str) -> dict:
    try:
        return json.loads((_dir(node) / "state.json").read_text())
    except Exception:  # noqa: BLE001
        return {}


def touch(node: str, **fields) -> dict:
    # Verrou : read-modify-write atomique (pas de lost update entre frame/télémétrie).
    with _lock:
        st = _read(node)
        st["last_seen"] = time.time()
        for k, v in fields.items():
            if v is not None:
                st[k] = v
        p = _dir(node) / "state.json"
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(st))
        tmp.replace(p)   # remplacement atomique → le cerveau ne lit jamais un fichier tronqué
        return st


def _save(node: str, name: str, data: bytes, ts_key: str) -> None:
    p = _dir(node) / name
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(p)
    touch(node, **{ts_key: time.time()})


def save_frame(node: str, data: bytes) -> None:
    _save(node, "frame.jpg", data, "frame_ts")


def save_audio(node: str, data: bytes) -> None:
    _save(node, "audio.webm", data, "audio_ts")


def _get(node: str, name: str, ts_key: str) -> tuple[bytes | None, float | None]:
    st = _read(node)
    ts = st.get(ts_key)
    p = _dir(node) / name
    if not p.exists() or ts is None:
        return (None, None)
    try:
        return (p.read_bytes(), round(time.time() - ts, 1))
    except Exception:  # noqa: BLE001
        return (None, None)


def get_frame(node: str = "telephone"):
    return _get(node, "frame.jpg", "frame_ts")


def get_audio(node: str = "telephone"):
    return _get(node, "audio.webm", "audio_ts")


def status(node: str) -> dict:
    st = _read(node)
    last = st.get("last_seen")
    age = (time.time() - last) if last else None
    fts, ats = st.get("frame_ts"), st.get("audio_ts")
    return {
        "node": _clean(node),
        "online": bool(age is not None and age < ONLINE_WINDOW_S),
        "age_s": round(age, 1) if age is not None else None,
        "position": st.get("position"),
        "battery": st.get("battery"),
        "frame_age_s": round(time.time() - fts, 1) if fts else None,
        "audio_age_s": round(time.time() - ats, 1) if ats else None,
    }


def nodes() -> list[str]:
    from kaley.config import config
    base = config.workspace / "live"
    if not base.is_dir():
        return []
    return sorted(p.name for p in base.iterdir() if p.is_dir() and (p / "state.json").exists())


def all_status() -> list[dict]:
    return [status(n) for n in nodes()]
