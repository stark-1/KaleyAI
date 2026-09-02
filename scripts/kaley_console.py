#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Console Kaley — parle à Kaley dans le terminal, comme Claude Code.

N'utilise PAS le bot Telegram (donc aucun conflit 409) : appelle directement le
cerveau. Peut tourner EN PARALLÈLE du service `kaley`. Les confirmations d'actions
se font DANS le terminal (o/N). Kaley a tous ses outils, dont Kaley_Codex.

  cd <racine du projet> && .venv/bin/python scripts/kaley_console.py
  (option) KALEY_CODEX_DIR=/chemin/projet  pour cibler un projet de code
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def _console_confirm(question: str) -> bool:
    ans = await asyncio.to_thread(input, f"\n🔐 {question}\n   Confirmer ? [o/N] ")
    return ans.strip().lower() in ("o", "oui", "y", "yes")


async def _save_media(workspace: Path) -> list[str]:
    """Récupère images/documents produits par le tour et les écrit sur disque."""
    from kaley import media
    out_dir = workspace / "console_out"
    saved = []
    imgs = media.drain()
    docs = media.drain_documents()
    if imgs or docs:
        out_dir.mkdir(parents=True, exist_ok=True)
    for i, data in enumerate(imgs):
        f = out_dir / f"image_{i}.png"
        f.write_bytes(data)
        saved.append(str(f))
    for name, data in docs:
        f = out_dir / name
        f.write_bytes(data)
        saved.append(str(f))
    return saved


async def main() -> None:
    import kaley.config  # noqa: F401 — charge .env
    from kaley.config import config
    from kaley.toolset import ensure_loaded
    from kaley.agent import get_agent
    from kaley import confirm, activity

    ensure_loaded()
    confirm.set_asker(_console_confirm)   # confirmations dans le terminal
    agent = get_agent()

    print("╭───────────────────────────────────────────────╮")
    print("│  🤖  Console Kaley — comme Claude Code          │")
    print("│  Tape ton message. Commandes : /quit  /projet  │")
    print("╰───────────────────────────────────────────────╯")
    import os as _os
    proj = _os.environ.get("KALEY_CODEX_DIR") or str(config.workspace / "projects")
    print(f"   Projet Kaley_Codex : {proj}")

    while True:
        try:
            line = await asyncio.to_thread(input, "\n\033[1mToi ›\033[0m ")
        except (EOFError, KeyboardInterrupt):
            break
        line = line.strip()
        if not line:
            continue
        if line in ("/quit", "/exit", "/q"):
            break
        if line == "/projet":
            from kaley.tools_codex import code_projet
            print(await code_projet())
            continue
        activity.set_source("console")
        try:
            reply = await agent.respond(line, channel="console")
        except Exception as e:  # noqa: BLE001
            reply = f"[erreur : {type(e).__name__}: {e}]"
        print(f"\n\033[36mKaley ›\033[0m {reply}")
        for path in await _save_media(config.workspace):
            print(f"   📎 {path}")

    print(f"\n👋 À plus, {config.owner_name}.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
