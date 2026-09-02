#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Tableau de bord SANTÉ / DISPONIBILITÉ de Kaley.

Lit l'historique des health-checks (table ``health_checks``, alimentée par le
bot toutes les ~15 min) et affiche, par connecteur :
  - l'état courant (✅/❌ + latence + fraîcheur du dernier relevé) ;
  - le taux de disponibilité sur 24 h et 7 j ;
  - une grille « statut par jour » sur 14 jours (style GitHub) ;
  - les incidents récents (passages OK→KO).

    python sante.py            # instantané
    python sante.py --live     # rafraîchi toutes les 5 s
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone

from kaley.db import get_db

# Couleurs ANSI (mêmes que activite.py)
DIM, B, GRN, YEL, RED, CYN, RST = (
    "\033[2m", "\033[1m", "\033[32m", "\033[33m", "\033[31m", "\033[36m", "\033[0m"
)

SYS_LABELS = {
    "llm": "LLM", "email": "Email", "vocal": "Vocal", "web": "Web",
    "image": "Image", "rappels": "Rappels", "planificateur": "Planif.",
    "budget": "Budget",
}
GRID_DAYS = 14


def _label(category: str, connector: str) -> str:
    return SYS_LABELS.get(connector, connector) if category == "systeme" else connector


def _ratio_cell(ratio: float | None) -> str:
    if ratio is None:
        return f"{DIM}·{RST}"
    if ratio >= 0.999:
        return f"{GRN}█{RST}"
    if ratio >= 0.90:
        return f"{YEL}█{RST}"
    return f"{RED}█{RST}"


def _pct(oks: int, total: int) -> str:
    if total == 0:
        return f"{DIM}  —  {RST}"
    r = oks / total
    col = GRN if r >= 0.999 else (YEL if r >= 0.90 else RED)
    return f"{col}{r * 100:5.1f}%{RST}"


def _age(ts: str) -> str:
    try:
        delta = datetime.now(timezone.utc) - datetime.fromisoformat(ts)
        m = int(delta.total_seconds() // 60)
    except Exception:
        return "?"
    if m < 1:
        return "à l'instant"
    if m < 60:
        return f"il y a {m} min"
    h = m // 60
    return f"il y a {h} h" if h < 24 else f"il y a {h // 24} j"


def dashboard() -> str:
    db = get_db()
    current = db.health_current()
    now = datetime.now(timezone.utc)
    now_local = datetime.now().strftime("%d/%m %H:%M:%S")

    lines = [
        f"{B}╔════════════════════════════════════════════════════╗{RST}",
        f"{B}  KALEY — santé & disponibilité{RST}{DIM}           {now_local}{RST}",
        f"{B}╚════════════════════════════════════════════════════╝{RST}",
    ]

    if not current:
        lines.append(f"{DIM}  Aucun relevé pour l'instant — le 1er health-check arrive "
                     f"dans ≤ 15 min après le démarrage du service.{RST}")
        return "\n".join(lines)

    last_ts = max(r["ts"] for r in current)
    n_ko = sum(1 for r in current if not r["ok"])
    health_dot = f"{GRN}● tout vert{RST}" if n_ko == 0 else f"{RED}● {n_ko} connecteur(s) KO{RST}"
    lines.append(f"  {health_dot}   {DIM}dernier relevé {_age(last_ts)}{RST}")

    # Fenêtres pour l'uptime.
    since_24h = (now - timedelta(hours=24)).isoformat()
    since_7j = (now - timedelta(days=7)).isoformat()

    # Grille jour : on agrège les lignes brutes par (connecteur, jour local).
    since_grid = (now - timedelta(days=GRID_DAYS)).isoformat()
    raw = db.health_rows_since(since_grid)
    days = [(datetime.now().date() - timedelta(days=i)) for i in range(GRID_DAYS - 1, -1, -1)]
    grid: dict[str, dict] = {}
    for r in raw:
        try:
            d = datetime.fromisoformat(r["ts"]).astimezone().date()
        except Exception:
            continue
        cell = grid.setdefault(r["connector"], {}).setdefault(d, [0, 0])
        cell[1] += 1
        cell[0] += int(r["ok"])

    def _section(title: str, rows: list) -> None:
        if not rows:
            return
        lines.append(f"{DIM}  ──────────────────────────────────────────────────{RST}")
        lines.append(f"  {B}{title}{RST}{DIM}              24h     7j     14 jours{RST}")
        for r in rows:
            conn = r["connector"]
            name = _label(r["category"], conn)
            dot = f"{GRN}✅{RST}" if r["ok"] else f"{RED}❌{RST}"
            lat = f"{r['latency_ms']:>4}ms" if r["latency_ms"] is not None else "     "
            u24 = _pct(*db.health_uptime(conn, since_24h))
            u7 = _pct(*db.health_uptime(conn, since_7j))
            cells = ""
            for d in days:
                c = grid.get(conn, {}).get(d)
                cells += _ratio_cell(c[0] / c[1] if c and c[1] else None)
            lines.append(f"  {dot} {name:<13}{DIM}{lat}{RST} {u24} {u7}  {cells}")

    systeme = [r for r in current if r["category"] == "systeme"]
    mcp = [r for r in current if r["category"] == "mcp"]
    _section("Sous-systèmes", systeme)
    _section(f"Serveurs MCP ({len(mcp)})", mcp)

    # Légende grille + incidents.
    lines.append(f"{DIM}  grille : {GRN}█{DIM} 100%  {YEL}█{DIM} ≥90%  {RED}█{DIM} <90%  · sans donnée"
                 f"   (gauche=il y a {GRID_DAYS}j, droite=aujourd'hui){RST}")

    incidents = _recent_incidents(db, since_7j)
    lines.append(f"{DIM}  ──────────────────────────────────────────────────{RST}")
    lines.append(f"  {B}Incidents (7 j) :{RST}")
    if not incidents:
        lines.append(f"{GRN}    aucun incident — 100% sur la période 🎉{RST}")
    else:
        for ts, conn, detail in incidents[:12]:
            when = datetime.fromisoformat(ts).astimezone().strftime("%d/%m %H:%M")
            lines.append(f"  {RED}✗{RST} {DIM}{when}{RST} {conn} — {detail[:42]}")
    return "\n".join(lines)


def _recent_incidents(db, since_iso: str) -> list[tuple[str, str, str]]:
    """Détecte les passages OK→KO par connecteur (début d'incident)."""
    rows = db.health_rows_since(since_iso)
    detail_by_id = {}
    out = []
    prev: dict[str, int] = {}
    for r in rows:
        conn = r["connector"]
        ok = int(r["ok"])
        if prev.get(conn, 1) == 1 and ok == 0:   # transition vert -> rouge
            out.append((r["ts"], conn))
        prev[conn] = ok
    # On récupère le détail du KO pour chaque incident.
    enriched = []
    for ts, conn in out:
        row = db.query_one(
            "SELECT detail FROM health_checks WHERE connector=? AND ts=? LIMIT 1",
            (conn, ts),
        )
        enriched.append((ts, conn, (row["detail"] if row and row["detail"] else "KO")))
    enriched.sort(reverse=True)
    return enriched


def summary_text() -> str:
    """Résumé texte brut (sans ANSI) pour Telegram /sante."""
    db = get_db()
    current = db.health_current()
    if not current:
        return "📡 Santé : aucun relevé encore (1ᵉʳ check ≤ 15 min après le démarrage)."
    now = datetime.now(timezone.utc)
    since24 = (now - timedelta(hours=24)).isoformat()
    last_ts = max(r["ts"] for r in current)
    n_ko = sum(1 for r in current if not r["ok"])
    head = "✅ tout vert" if n_ko == 0 else f"⚠️ {n_ko} connecteur(s) KO"
    out = [f"📡 Santé Kaley — {head}  ({_age(last_ts)})", ""]

    sysrows = [r for r in current if r["category"] == "systeme"]
    if sysrows:
        out.append("Sous-systèmes :")
        for r in sysrows:
            mark = "✅" if r["ok"] else "❌"
            oks, t = db.health_uptime(r["connector"], since24)
            up = f"{oks / t * 100:.0f}% 24h" if t else "—"
            out.append(f"  {mark} {_label('systeme', r['connector'])} · {up}")

    mcp = [r for r in current if r["category"] == "mcp"]
    if mcp:
        up_mcp = sum(1 for r in mcp if r["ok"])
        lats = [r["latency_ms"] for r in mcp if r["ok"] and r["latency_ms"] is not None]
        avg = f", latence moy. {int(sum(lats) / len(lats))} ms" if lats else ""
        out.append("")
        out.append(f"MCP : {up_mcp}/{len(mcp)} en ligne{avg}")
        for r in mcp:
            if not r["ok"]:
                out.append(f"  ❌ {r['connector']} — {(r['detail'] or 'KO')[:40]}")
    return "\n".join(out)


def main() -> None:
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--live":
        try:
            while True:
                print("\033[2J\033[H", end="")
                print(dashboard())
                print(f"\n{DIM}  (rafraîchi toutes les 5 s — Ctrl-C pour quitter){RST}")
                time.sleep(5.0)
        except KeyboardInterrupt:
            print(f"\n{DIM}— fin —{RST}")
    else:
        print(dashboard())


if __name__ == "__main__":
    main()
