# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Bascules de comportement de Kaley (lean — façon « modes » Claude Code).

- LECTURE seule : elle lit/cherche/résume/informe mais N'AGIT PAS (aucun envoi,
  écriture, suppression, exécution). Les outils d'action sont bloqués.
- NE PAS DÉRANGER : coupe ses alertes proactives (heartbeat mail/agenda).

Persisté dans le workspace. Tout désactivé par défaut.
"""
from __future__ import annotations

import json

from kaley.config import config

_STATE = config.workspace / "modes.json"

# Mots-clés des outils d'ACTION (bloqués en lecture seule).
_ACTION_HINTS = (
    "envoyer", "envoi", "supprimer", "creer", "créer", "ajouter", "add", "send",
    "delete", "remplir", "editer", "edit", "televerser", "upload", "write", "move",
    "create", "commit", "reset", "checkout", "cliquer", "saisir", "brouillon",
    "draft", "schedule", "save_skill", "delete_skill",
    "note_about", "remember", "terminer", "mark_read", "ma_photo",
)  # PAS "reminder"/"rappel" : casserait list_reminders (lecture).
# Outils d'action explicites (non couverts par les mots-clés ci-dessus).
_ACTION_NAMES = {"run_shell", "run_python", "generate_image", "editer_image",
                 "email_owner", "download_file", "set_reminder", "cancel_reminder"}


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
    _STATE.write_text(json.dumps(s), encoding="utf-8")
    try:
        _cache["data"] = dict(s)
        _cache["mtime"] = _STATE.stat().st_mtime
    except OSError:  # noqa: BLE001
        pass


def lecture_on() -> bool:
    return bool(_state().get("lecture"))


def dnd_on() -> bool:
    return bool(_state().get("dnd"))


def toggle_lecture() -> bool:
    s = _state(); s["lecture"] = not s.get("lecture"); _save(s); return s["lecture"]


def toggle_dnd() -> bool:
    s = _state(); s["dnd"] = not s.get("dnd"); _save(s); return s["dnd"]


def is_action_tool(name: str) -> bool:
    n = name.lower()
    return n in _ACTION_NAMES or any(h in n for h in _ACTION_HINTS)


def blocked_in_lecture(name: str) -> bool:
    return lecture_on() and is_action_tool(name)


def status_line() -> str:
    bits = []
    if lecture_on():
        bits.append("👁️ lecture seule")
    if dnd_on():
        bits.append("🤫 alertes en pause")
    return " · ".join(bits)
