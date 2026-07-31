# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Ingestion PUSH de télémétrie (appareils sans serveur, ex. un téléphone).

Un appareil « push » envoie périodiquement sa télémétrie (batterie, position…)
en HTTP sortant vers `POST /sensors` (dashboard, réseau privé, header X-Kaley-Token).
On stocke la DERNIÈRE valeur par (appareil, alias) dans la table push_sensors,
consultable au dashboard sans code en plus.

Contrat de charge utile (souple) :
  {"node": "phone",
   "sensors": {"batterie": {"value": 87, "unit": "%"},
               "position": {"text": "48.85,2.35"}, ...}}
Sont AUSSI acceptés les objets bruts téléphone `battery` / `location` (aplatis ici) pour
tolérer un script minimal.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re

log = logging.getLogger("kaley.push")

# Au-delà de cet âge, une valeur push est considérée PÉRIMÉE (téléphone éteint/
# verrouillé/hors ligne) : exclue des règles pour ne pas déclencher sur du gelé.
STALE_AFTER_S = 1800  # 30 min (le script pousse ~toutes les 5 min)


def token() -> str:
    return os.environ.get("KALEY_PUSH_TOKEN", "").strip()


def check_token(supplied: str | None) -> bool:
    """Constant-time, fail-closed : sans KALEY_PUSH_TOKEN configuré → refus."""
    want = token()
    if not want:
        return False
    return hmac.compare_digest(want, (supplied or "").strip())


def _num(v):
    """Nombre si convertible (accepte '87', '87%', '31.2 C'), sinon None."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"-?\d+(?:\.\d+)?", v)
        if m:
            try:
                return float(m.group())
            except ValueError:
                return None
    return None


def _flatten(payload: dict) -> list[tuple]:
    """(alias, value|None, unit|None, text) prêts à stocker, depuis la charge utile."""
    rows = []

    def add(alias, value=None, unit=None, text=None):
        alias = re.sub(r"[^a-zA-Z0-9_]+", "_", str(alias)).strip("_").lower()
        if alias:
            rows.append((alias, value, unit, text))

    sensors = payload.get("sensors")
    if isinstance(sensors, dict):
        for alias, v in sensors.items():
            if isinstance(v, dict):
                num = v.get("value")
                num = _num(num) if num is not None else None
                # texte : explicite si fourni ; sinon rien pour une valeur numérique
                # propre ; sinon le JSON brut (capteur non numérique).
                if v.get("text") is not None:
                    text = str(v["text"])
                elif num is not None:
                    text = None
                else:
                    text = json.dumps(v, ensure_ascii=False)
                add(alias, num, v.get("unit"), text)
            else:
                add(alias, _num(v), None, None if _num(v) is not None else str(v))

    # Objets bruts téléphone tolérés (script minimal) ---------------------------
    bat = payload.get("battery")
    if isinstance(bat, dict):
        if "percentage" in bat:
            add("batterie", _num(bat.get("percentage")), "%")
        if "temperature" in bat:
            add("batterie_temp", _num(bat.get("temperature")), "C")
        if bat.get("status"):
            add("batterie_etat", None, None, str(bat["status"]))
    loc = payload.get("location")
    if isinstance(loc, dict) and loc.get("latitude") is not None:
        add("latitude", _num(loc.get("latitude")))
        add("longitude", _num(loc.get("longitude")))
        add("position", None, None, f"{loc.get('latitude')},{loc.get('longitude')}")
    return rows


def store(payload: dict) -> dict:
    """Enregistre la télémétrie d'un nœud push. Renvoie {node, stored:[alias...]}."""
    if not isinstance(payload, dict):
        return {"status": "error", "detail": "charge utile non-objet"}
    node = re.sub(r"[^a-zA-Z0-9_]+", "_", str(payload.get("node") or "phone")).strip("_").lower() or "phone"
    rows = _flatten(payload)
    if not rows:
        return {"status": "error", "detail": "aucun capteur reconnu dans la charge utile"}
    from kaley.db import get_db, now_iso
    db = get_db()
    ts = now_iso()
    for alias, value, unit, text in rows:
        db.execute(
            "INSERT INTO push_sensors(node, alias, value, unit, text, updated_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(node, alias) DO UPDATE SET "
            "value=excluded.value, unit=excluded.unit, text=excluded.text, updated_at=excluded.updated_at",
            (node, alias, value, unit, text, ts))
    return {"status": "ok", "node": node, "stored": [r[0] for r in rows]}


def latest(node: str | None = None, include_stale: bool = True) -> list[dict]:
    """Dernières valeurs push. include_stale=False → seulement les fraîches (< STALE_AFTER_S)."""
    from datetime import datetime, timezone
    from kaley.db import get_db
    rows = get_db().query(
        "SELECT node, alias, value, unit, text, updated_at FROM push_sensors"
        + (" WHERE node=?" if node else "") + " ORDER BY node, alias",
        (node,) if node else ())
    now = datetime.now(timezone.utc)
    out = []
    for r in rows:
        try:
            age = (now - datetime.fromisoformat(r["updated_at"])).total_seconds()
        except Exception:  # noqa: BLE001
            age = None
        if not include_stale and (age is None or age > STALE_AFTER_S):
            continue
        out.append({"node": r["node"], "alias": r["alias"], "value": r["value"],
                    "unit": r["unit"], "text": r["text"],
                    "age_s": round(age, 1) if age is not None else None})
    return out


def push_nodes() -> list[str]:
    from kaley.db import get_db
    return [r["node"] for r in get_db().query("SELECT DISTINCT node FROM push_sensors ORDER BY node")]
