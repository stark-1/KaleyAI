# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Kaley_Guard — pare-feu de confidentialité local pour applications d'IA.

Anonymise les données sensibles AVANT tout envoi au cloud, garde la table de
correspondance chiffrée EN LOCAL, restitue les vraies valeurs au retour.
v0.5 : cœur texte (règles + coffre + table chiffrée) + proxy local
OpenAI-compatible (SSE, embeddings, audio local) + couches optionnelles
NER/OCR/STT + TAMPON LLM LOCAL (PII contextuelle, Palier 3) + routage
souverain + journal d'audit RGPD.

Module AUTONOME : aucune dépendance vers KaleyAI — n'importe quel programme
peut l'utiliser (bibliothèque) ou s'y brancher (proxy, zéro modification).
"""
from __future__ import annotations

__version__ = "0.5.2"

from kaley_guard.config import GuardConfig
from kaley_guard.engine import GuardEngine

__all__ = ["GuardConfig", "GuardEngine", "__version__"]
