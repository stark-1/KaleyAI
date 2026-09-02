# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Outbox média par tour de conversation.

Un outil (ex : generate_image) ne peut renvoyer que du texte au LLM. Pour
faire remonter une image jusqu'à Telegram, l'outil la dépose ici ; le canal
(bot Telegram / console) draine l'outbox après chaque réponse et l'envoie.

Isolation : ContextVar -> chaque tâche de handler (un message = une tâche)
a sa propre liste, donc pas de collision entre conversations parallèles.
"""
from __future__ import annotations

from contextvars import ContextVar

_outbox: ContextVar[list[bytes]] = ContextVar("kaley_image_outbox", default=None)
_docs: ContextVar[list[tuple[str, bytes]]] = ContextVar("kaley_doc_outbox", default=None)


def reset() -> None:
    """À appeler au début d'un tour (dans Agent.respond)."""
    _outbox.set([])
    _docs.set([])


def add_image(data: bytes) -> None:
    box = _outbox.get()
    if box is None:
        box = []
        _outbox.set(box)
    box.append(data)


def drain() -> list[bytes]:
    """Récupère et vide les images du tour courant."""
    box = _outbox.get()
    if not box:
        return []
    images = list(box)
    box.clear()
    return images


def add_document(filename: str, data: bytes) -> None:
    box = _docs.get()
    if box is None:
        box = []
        _docs.set(box)
    box.append((filename, data))


def drain_documents() -> list[tuple[str, bytes]]:
    """Récupère et vide les documents (nom, octets) du tour courant."""
    box = _docs.get()
    if not box:
        return []
    docs = list(box)
    box.clear()
    return docs
