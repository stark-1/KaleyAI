# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress NER — la couche « intelligente » (entités personnes/lieux/orgs).

Autonome, isolé (workspace temporaire), fournisseur non requis. Se SAUTE proprement
si spaCy/modèle FR absents (dégradation propre garantie). Vérifie surtout que la
FONCTIONNALITÉ n'est jamais cassée : les verbes/mots utiles restent, seuls les noms
partent en pseudonyme, round-trip exact.
"""
from __future__ import annotations

import os
import sys
import tempfile

os.environ["KG_WORKSPACE"] = tempfile.mkdtemp(prefix="kg_ner_")
os.environ["KG_NER"] = "on"
os.environ["KG_PROFILE"] = "standard"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kaley_guard.config import GuardConfig       # noqa: E402
from kaley_guard.detect_ner import available      # noqa: E402
from kaley_guard.engine import GuardEngine        # noqa: E402

OK = KO = 0


def ck(name: str, cond: bool, detail: str = "") -> None:
    global OK, KO
    if cond:
        OK += 1
        print(f"  ✅ {name}")
    else:
        KO += 1
        print(f"  ❌ {name}  {detail}")


if not available():
    print("⚠️  NER indisponible (spaCy/modèle FR absents) — suite SAUTÉE (dégradation propre).")
    print("   (c'est un comportement VALIDE : le cœur règles tourne sans NER.)")
    sys.exit(0)

eng = GuardEngine(GuardConfig())


def mask(t: str):
    m, u = eng.mask_messages([{"role": "user", "content": t}])
    return m[0]["content"], u


print("── NER : détection intelligente ──")
c, u = mask("Rappelle Marc Dupont demain")
ck("personne masquée", "Marc Dupont" not in c and "[[PERSONNE_" in c, c)
ck("verbe préservé (Rappelle)", c.startswith("Rappelle "), c)
c, u = mask("préviens la société Renault")
ck("organisation masquée", "Renault" not in c and "[[ORG_" in c, c)
c, u = mask("le rendez-vous est à Bordeaux")
ck("lieu masqué", "Bordeaux" not in c and "[[LIEU_" in c, c)

print("\n── FONCTIONNALITÉ jamais cassée (mitigation verbes) ──")
for verbe in ["Vire", "Appelle", "Envoie", "Contacte", "Réserve", "Annule", "Confirme"]:
    c, _ = mask(f"{verbe} 500 euros à Jean Martin")
    ck(f"« {verbe} » (verbe) préservé", c.startswith(verbe + " "), c)

print("\n── round-trip exact ──")
for t in ["Rappelle Sophie et Marc au sujet du contrat",
          "Vire à Paul Durand sur FR14 2004 1010 0505 0001 3M02 606",
          "réunion avec Renault et Airbus à Toulouse mardi"]:
    c, u = mask(t)
    ck(f"round-trip: {t[:40]}…", eng.unmask_text(c, u) == t, c)

print("\n── cohérence : même nom → même pseudonyme ──")
c, u = mask("Marc a vu Marc puis Marc est parti")
ck("3× « Marc » → 1 seul pseudonyme", c.count("[[PERSONNE") == 3 and len(set(
    p for p in c.split() if p.startswith("[[PERSONNE"))) == 1, c)

print("\n── NER + règles cohabitent (identifiant + entité dans la même phrase) ──")
# nom COMPLET (fiable) : le NER rate parfois un prénom isolé — la garantie est au coffre.
c, u = mask("Vire à Marc Dupont sur FR14 2004 1010 0505 0001 3M02 606 avant 18h")
ck("IBAN masqué en entier", "[[IBAN_1]]" in c, c)
ck("nom complet masqué aussi", "[[PERSONNE_1]]" in c, c)
ck("verbe + 'avant 18h' préservés", c.startswith("Vire ") and "avant 18h" in c, c)

print("\n── robustesse : rien ne casse ──")
for t in ["", "   ", "123 456", "aucune entité ici juste du texte", "é" * 50]:
    try:
        mask(t)
        ck(f"pas de crash sur {t[:15]!r}", True)
    except Exception as e:  # noqa: BLE001
        ck(f"pas de crash sur {t[:15]!r}", False, str(e))

print("\n── NER off = strictement no-op ──")
os.environ["KG_NER"] = "off"
eng2 = GuardEngine(GuardConfig())
m, u = eng2.mask_messages([{"role": "user", "content": "Rappelle Marc Dupont"}])
ck("NER off : nom NON masqué (couche désactivée)", "Marc Dupont" in m[0]["content"], m[0]["content"])

print(f"\n{'🎉' if not KO else '💥'} STRESS NER : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
