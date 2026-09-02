# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Préférences de Tille pour le comportement AUTONOME de Kaley.

Tille pose ses règles en langage naturel (« garde les mails de sécurité visibles »,
« classe les factures dans Finance/Factures », « n'archive jamais les mails de la
banque »…). Elles vivent dans sa mémoire (workspace/preferences.md) et sont
INJECTÉES dans ses décisions : le tri Gmail et le prompt système général. Donc
Kaley les respecte partout, sans qu'on ait à les répéter.
"""
from __future__ import annotations

from kaley.config import config

_PATH = config.workspace / "preferences.md"
_HEADER = "# Préférences de Tille (comportement autonome de Kaley)\n"
_cache: dict = {"mtime": None, "data": []}


def _load() -> list[str]:
    try:
        m = _PATH.stat().st_mtime
    except OSError:
        return []
    if _cache["mtime"] != m:
        try:
            out = []
            for line in _PATH.read_text(encoding="utf-8").splitlines():
                s = line.strip().lstrip("-•* ").strip()
                if s and not s.startswith("#"):
                    out.append(s)
            _cache["data"], _cache["mtime"] = out, m
        except Exception:  # noqa: BLE001
            return []
    return list(_cache["data"])


def _save(prefs: list[str]) -> None:
    _PATH.write_text(_HEADER + "".join(f"- {p}\n" for p in prefs), encoding="utf-8")
    _cache["mtime"] = None


def all() -> list[str]:
    return _load()


def text() -> str:
    return "\n".join(f"- {p}" for p in _load())


def add(pref: str) -> str:
    pref = " ".join(str(pref).strip().lstrip("-•* ").split())
    if not pref:
        return ""
    cur = _load()
    if pref.lower() in (c.lower() for c in cur):
        return pref
    cur.append(pref)
    _save(cur)
    return pref


def remove(substr: str) -> int:
    substr = substr.strip().lower()
    cur = _load()
    kept = [c for c in cur if substr not in c.lower()]
    n = len(cur) - len(kept)
    if n:
        _save(kept)
    return n
