# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Bus d'activité léger de Kaley — télémétrie temps réel pour le dashboard.

Chaque appel LLM / outil / serveur MCP émet un événement dans la table
``activity_log`` (partagée entre les processus via SQLite). Un `source` porté par
un contextvar dit QUI agit : un canal (Tille via telegram/sms/appel) ou un job
AUTONOME (heartbeat, initiative, triage, rappel, brief…). Le dashboard lit ça
pour n'allumer les flux QUE sur l'activité réelle, autonome comprise.

Best-effort absolu : ne bloque jamais, n'échoue jamais (un souci de télémétrie ne
doit pas perturber Kaley).
"""
from __future__ import annotations


_EXT_PREFIXES = ()
import contextvars

_SOURCE: contextvars.ContextVar = contextvars.ContextVar("activity_source", default=None)


def set_source(src: str) -> None:
    try:
        _SOURCE.set(src)
    except Exception:  # noqa: BLE001
        pass


def source():
    try:
        return _SOURCE.get()
    except Exception:  # noqa: BLE001
        return None


def tool_system(tool: str):
    """Mappe un nom d'outil vers un « système » du schéma (ou None)."""
    t = (tool or "").strip()
    if t.startswith(("gmail", "agenda_google", "taches_google", "drive", "photos", "contacts", "creer_google_doc")):
        return "google"
    if t in ("web_search", "fetch_url", "download_file", "get_weather", "convoquer_agents"):
        return "web"
    if t.startswith(("naviguer", "browse_page", "lire_page", "cliquer", "saisir", "screenshot_page",
                     "capture_navigateur", "elements_page", "fermer_navigateur")):
        return "browser"
    if t in ("recall", "remember", "oublier", "chercher_historique", "note_about_tille", "note_about_owner",
             "enregistrer_preference", "oublier_preference", "lister_preferences"):
        return "memory"
    if t.startswith("mcp_"):
        return "mcp"
    if t == "reflexion_approfondie":
        return "llm"
    if _EXT_PREFIXES and t.startswith(_EXT_PREFIXES):
        return "node"
    return None


def record(system: str, detail: str = "", src: str | None = None, latency_ms: int | None = None) -> None:
    """Trace un événement d'activité (best-effort)."""
    try:
        from kaley.db import get_db, now_iso
        s = src or source() or "?"
        get_db().execute(
            "INSERT INTO activity_log(ts, source, system, detail, latency_ms) VALUES (?,?,?,?,?)",
            (now_iso(), s, system or "", str(detail)[:100], latency_ms),
        )
    except Exception:  # noqa: BLE001
        pass
