# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Mémoire avancée de Kaley (Phase 4) — consolidation épisodique -> sémantique.

Chaque nuit, Kaley relit le journal du jour et la conversation récente, en
extrait les faits/préférences DURABLES sur Tille, et les range en mémoire long
terme (FTS) + MEMORY.md, en évitant les doublons. C'est ce qui fait qu'avec le
temps « Kaley te connaît ».

Sqlite-vec n'est pas nécessaire à cette échelle : FTS5 suffit pour retrouver
les souvenirs pertinents.
"""
from __future__ import annotations

import json
import logging

from kaley.config import config

log = logging.getLogger("kaley.consolidation")

_EXTRACT_PROMPT = (
    "Voici le journal et des échanges récents avec Tille. Extrais UNIQUEMENT les "
    "faits ou préférences DURABLES sur Tille qui resserviront (goûts, habitudes, "
    "contacts, décisions, contraintes). Ignore le jetable et le small-talk. "
    "N'extrais RIEN qui soit DÉJÀ couvert par la mémoire existante ci-dessous, même "
    "reformulé (ex. si « adresse mail de Tille » y est déjà, ne le ré-extrais pas). "
    'Réponds en JSON : une liste d\'objets {"fait": "...", "type": "fact|profile"}. '
    "Liste vide si rien de NOUVEAU et durable.\n\n"
)


async def consolidate() -> int:
    """Renvoie le nombre de nouveaux souvenirs ajoutés."""
    from kaley.db import get_db
    from kaley.llm import get_llm, LLMError
    from kaley.memory import get_memory

    if not config.has_llm:
        return 0
    memory = get_memory()
    db = get_db()

    journal = memory.today_journal().strip()
    recent = db.recent_messages(limit=60)
    convo = "\n".join(f"{r['role']}: {r['content'][:200]}" for r in recent
                      if r["role"] in ("user", "assistant"))
    material = (journal + "\n\n" + convo).strip()
    if len(material) < 40:
        return 0  # rien à consolider

    # Injecte la mémoire EXISTANTE pour que le modèle n'extraie pas de doublons
    # reformulés (cause du regonflement : la dédup FTS ne matche pas les paraphrases).
    try:
        known = db.query("SELECT text FROM memory_entries ORDER BY id DESC LIMIT 80")
        known_block = "\n".join(f"- {r['text']}" for r in known)
    except Exception:  # noqa: BLE001
        known_block = ""
    prompt = (_EXTRACT_PROMPT
              + "=== Mémoire déjà connue (NE PAS ré-extraire) ===\n"
              + (known_block or "(vide)")
              + "\n\n=== Matériel à analyser ===\n" + material[:12000])
    try:
        res = await get_llm().chat(
            [{"role": "user", "content": prompt}],
            max_tokens=1000, use_cache=False, max_retries=1,
        )
    except LLMError as exc:
        log.warning("Consolidation : LLM indisponible (%s)", exc)
        return 0

    facts = _parse_facts(res.text)
    added = 0
    for f in facts:
        text = f.get("fait", "").strip()
        kind = f.get("type", "fact")
        if not text:
            continue
        # Anti-doublon : on saute si déjà connu (recherche FTS).
        if memory.recall(text[:60], limit=1):
            continue
        memory.remember(text, kind=kind if kind in ("fact", "profile") else "fact")
        _append_memory_md(text)
        added += 1
    if added:
        log.info("Consolidation : %d nouveau(x) souvenir(s).", added)
    return added


def _parse_facts(text: str) -> list[dict]:
    text = text.strip()
    # Tolère un bloc ```json ... ```
    if "```" in text:
        text = text.split("```")[1].lstrip("json").strip() if "```" in text else text
    try:
        data = json.loads(text)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, IndexError):
        # Repli : on cherche le premier [...] du texte.
        try:
            start, end = text.index("["), text.rindex("]") + 1
            return json.loads(text[start:end])
        except (ValueError, json.JSONDecodeError):
            return []


def _append_memory_md(text: str) -> None:
    from kaley.db import now_iso
    path = config.memory_md
    line = f"- {text}  _(consolidé {now_iso()[:10]})_\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)


async def consolidate_job() -> None:
    from kaley import activity as _a; _a.set_source("consolidation")
    try:
        await consolidate()
    except Exception as exc:  # noqa: BLE001
        log.warning("Job consolidation : %s", exc)
