# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Console CLI de Kaley.

    python scripts/kaley_console.py            # interactif (REPL)
    python scripts/kaley_console.py --watch    # suit le fil en direct
    python scripts/kaley_console.py --logs     # tail des logs
    python scripts/kaley_console.py --debug    # interactif, logs verbeux

Le mode interactif passe par le même cerveau (Agent) que Telegram, donc on
peut tout tester sans bot ni token. Sans clé OpenRouter, l'agent répond avec
un message d'erreur propre — le pipeline reste vérifiable.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import time

from kaley.agent import get_agent
from kaley.budget import BudgetGuard
from kaley.config import config
from kaley.db import get_db


def _print_banner() -> None:
    print("=" * 56)
    print("  Kaley — console")
    print(f"  workspace : {config.workspace}")
    print(f"  LLM       : {'OK' if config.has_llm else 'absent (mode hors-ligne)'}")
    print(f"  modèle    : {config.model_default}")
    print("  commandes : /status /costs /recent /now /help /quit")
    print("=" * 56)


def _local_command(cmd: str) -> bool:
    """Gère les commandes / locales. Renvoie True si géré."""
    db = get_db()
    guard = BudgetGuard(db, config.budget)
    cmd = cmd.strip().lower()
    if cmd in ("/quit", "/exit"):
        print("À plus.")
        raise SystemExit(0)
    if cmd == "/help":
        print("/status /costs /recent /now /help /quit")
        return True
    if cmd == "/status":
        s = guard.summary()
        pending = db.pending_tasks()
        print(f"en ligne · tâches en file: {len(pending)} · "
              f"mois {s['month']:.3f}/{s['limit_month']:.0f}$ ({s['pct_month']:.1f}%)")
        return True
    if cmd == "/costs":
        s = guard.summary()
        print(f"jour {s['today']:.4f}/{s['limit_day']:.0f}$ · "
              f"mois {s['month']:.4f}/{s['limit_month']:.0f}$ ({s['pct_month']:.1f}%)")
        return True
    if cmd == "/diag":
        import asyncio as _aio
        from kaley.diagnostics import run_diagnostics
        print(_aio.run(run_diagnostics()))
        return True
    if cmd == "/recent":
        rows = db.recent_messages(limit=10)
        for r in rows:
            print(f"  {r['role'][:4]}: {r['content'][:70]}")
        return True
    if cmd == "/now":
        ip = [t for t in db.pending_tasks() if t["status"] == "in_progress"]
        print("\n".join(f"  - {t['title']}" for t in ip) if ip else "  rien en cours")
        return True
    return False


async def interactive(debug: bool = False) -> None:
    if debug:
        logging.getLogger("kaley").setLevel(logging.DEBUG)
    get_db()
    from kaley.memory import get_memory
    get_memory()  # seed les fichiers si besoin
    agent = get_agent()
    _print_banner()
    loop = asyncio.get_event_loop()
    while True:
        try:
            user = await loop.run_in_executor(None, input, "\ntoi > ")
        except (EOFError, KeyboardInterrupt):
            print("\nÀ plus.")
            return
        user = user.strip()
        if not user:
            continue
        if user.startswith("/"):
            try:
                if _local_command(user):
                    continue
            except SystemExit:
                return
        reply = await agent.respond(user)
        print(f"\nKaley > {reply}")


def watch() -> None:
    """Suit le fil de conversation en direct (nouveaux messages)."""
    db = get_db()
    print("— watch (Ctrl-C pour quitter) —")
    last_id = 0
    rows = db.recent_messages(limit=5)
    for r in rows:
        last_id = r["id"]
        print(f"  {r['role'][:4]}: {r['content'][:80]}")
    try:
        while True:
            new = db.query("SELECT * FROM messages WHERE id > ? ORDER BY id", (last_id,))
            for r in new:
                last_id = r["id"]
                print(f"  {r['role'][:4]}: {r['content'][:80]}")
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n— fin watch —")


def tail_logs() -> None:
    logfile = config.logs_dir / "kaley.log"
    if not logfile.exists():
        print(f"Pas de log encore ({logfile}).")
        return
    print(f"— tail {logfile} (Ctrl-C pour quitter) —")
    try:
        with logfile.open("r", encoding="utf-8") as fh:
            fh.seek(0, 2)  # fin de fichier
            while True:
                line = fh.readline()
                if line:
                    print(line.rstrip())
                else:
                    time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n— fin logs —")


def main() -> None:
    parser = argparse.ArgumentParser(description="Console Kaley")
    parser.add_argument("--watch", action="store_true", help="suit le fil en direct")
    parser.add_argument("--logs", action="store_true", help="tail des logs")
    parser.add_argument("--debug", action="store_true", help="logs verbeux")
    args = parser.parse_args()

    if args.watch:
        watch()
    elif args.logs:
        tail_logs()
    else:
        asyncio.run(interactive(debug=args.debug))


if __name__ == "__main__":
    main()
