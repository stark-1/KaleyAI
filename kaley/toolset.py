# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Chargement des outils : importer ce module enregistre tous les outils.

Idempotent — l'enregistrement écrase par nom, donc plusieurs imports sont sûrs.

DÉGRAISSAGE (2026-07-21, « the best part is no part ») : chaque outil enregistré
est envoyé au LLM à CHAQUE tour (tokens + confusion). On n'enregistre donc que
l'utile MAINTENANT :
  - intégrations optionnelles : chargées seulement si déclarées ;
  - tools_browser (2 outils one-shot) : retiré — doublon de la pile session
    tools_browser_pc (naviguer/lire_page/capture_navigateur).
Trappe de secours : KALEY_TOOLS_FULL=1 recharge tout.
"""
from __future__ import annotations

import os


def load_tools() -> None:
    # Les imports déclenchent les décorateurs @tool.
    from kaley import (  # noqa: F401
        tools_web, tools_memory, tools_code, tools_email, tools_image, tools_docs,
        tools_skills, tools_weather, tools_selfie, tools_artifacts,
        tools_usage, tools_reasoning, reminders, runner,
        tools_browser_pc, tools_docedit,   # computer-use : navigateur + édition docs
        tools_google,                      # Gmail / Agenda / Drive / Contacts / Tâches
        tools_google_photos,               # Google Photos : son album à elle
        tools_agents,                      # multi-agent : convoquer une équipe de sous-agents
        tools_services,                    # services longue durée (serveurs) lancés par Kaley
        tools_faces,                       # reconnaissance de visages (memoriser/lister/oublier)
        tools_telephony,                   # SMS / appel sortant vers Tille (Twilio)
        tools_codex,                       # Kaley_Codex : assistance codage (lire/éditer/exécuter dans un projet)
        evolution,                         # registre d'auto-évolution (gardé : proposer, jamais appliquer seule)
        tools_brief,                       # brief consolidé agenda+tâches+rappels (évolution #3, proposée par Kaley)
        tools_live,                        # mode LIVE téléphone (page /live) : Kaley voit/localise en direct
        engagements,                       # suivi d'engagements : noter/lister/régler (+ relance auto)
        brief_soir,                        # brief du soir bidirectionnel : actions_du_soir / action_soir_regler
        routines,                          # routines mail déléguées : règles de Tille appliquées en autonomie
        meetingprep,                       # prépa de RDV à la demande (preparer_rdv)
        rapport_hebdo,                     # bilan hebdomadaire de Kaley (rapport_hebdo)
        tools_guard,                       # Kaley_Guard : coffre de confidentialité local (guard_coffre / guard_etat)
    )

    # Téléphonie vers un TIERS (SMS/appel à autrui) — capacité SENSIBLE, OPT-IN
    # (KALEY_TELEPHONY_TIERS=1) + dérogation de Tille à chaque envoi. Absente par
    # défaut : une IA ne texte pas des inconnus sans que le propriétaire l'ait voulu.
    if os.environ.get("KALEY_TELEPHONY_TIERS", "0").strip().lower() in ("1", "true", "yes", "on"):
        from kaley import tools_telephony_tiers  # noqa: F401

    # Mode PROJET (travail actif enchaîné) — kill-switch KALEY_PROJETS=0.
    if os.environ.get("KALEY_PROJETS", "1").strip().lower() not in ("0", "false", "no", "off"):
        from kaley import projets  # noqa: F401

    # Cellule de crise (mode militaire) — kill-switch KALEY_CRISE=0.
    # ⚠️ tester l'env AVANT d'importer (l'import déclenche les @tool).
    if os.environ.get("KALEY_CRISE", "1").strip().lower() not in ("0", "false", "no", "off"):
        from kaley import tools_crise  # noqa: F401

    # Module optionnel — opt-in
    # (KALEY_MARQUE_VEILLE=1). ⚠️ tester l'env AVANT d'importer : l'import
    # déclenche les décorateurs @tool (piège attrapé par test).
    if os.environ.get("KALEY_MARQUE_VEILLE", "0").strip().lower() in ("1", "true", "yes", "on"):
        try:
            from kaley import marque_veille  # noqa: F401
        except ImportError:      # module absent de cette distribution : sans effet
            pass

    full = os.environ.get("KALEY_TOOLS_FULL", "0").strip() == "1"


    if full:  # ancien navigateur one-shot (browse_page/screenshot_page)
        from kaley import tools_browser  # noqa: F401


_loaded = False


def ensure_loaded() -> None:
    global _loaded
    if not _loaded:
        load_tools()
        _loaded = True
