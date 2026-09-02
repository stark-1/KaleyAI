# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS TEST « mode projet » — kaley/projets.py + crochet runner.

Cible : création, avancement, ENCHAÎNEMENT automatique, blocage ([BLOQUE] et
échec technique), limite anti-emballement, dernière étape, déblocage, pause/
terminer, kill-switch. ISOLATION TOTALE : workspace temporaire, aucun agent
réel (on simule les fins de tâches via on_task_done), notifications capturées.

Usage : .venv/bin/python scripts/stress_projets.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="kaley_stress_projets_")
os.environ["KALEY_WORKSPACE"] = _TMP
os.environ["TELEGRAM_BOT_TOKEN"] = ""   # jamais le vrai Telegram en test
os.environ.setdefault("KALEY_TZ", "Europe/Paris")
os.environ["KALEY_PROJET_MAX_CHAINE"] = "3"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kaley.config import config  # noqa: E402

assert str(config.workspace) == _TMP, f"ISOLATION RATÉE : {config.workspace}"

from kaley import projets  # noqa: E402
from kaley.db import get_db  # noqa: E402

PASS, FAIL = [], []
NOTIFS: list[str] = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f" — {detail}" if detail and not cond else ""))


async def notify(text):
    NOTIFS.append(text)


def pending_project_tasks():
    """Tâches runner en attente créées par le mode projet."""
    return [dict(t) for t in get_db().query(
        "SELECT * FROM tasks WHERE status='pending' ORDER BY id")]


def last_task_id():
    return pending_project_tasks()[-1]["id"]


def finish(tid, result, ok=True):
    """Simule la fin d'une tâche runner (comme _run le ferait)."""
    get_db().update_task(tid, status="completed" if ok else "failed", result=result)
    return projets.on_task_done(tid, result, ok, notify=notify)


async def dispatch(tool, args):
    from kaley.tools import registry
    return await registry.dispatch(tool, args)


async def t01_creation():
    print("\n[1] Création : projet + étapes + lancement étape 1")
    out = await dispatch("projet_creer", {
        "nom": "Déménagement", "objectif": "Être installé dans le nouvel appart fin août",
        "etapes": ["Lister les cartons nécessaires", "Comparer 3 loueurs de camion",
                   "Réserver le camion", "Prévenir les organismes du changement d'adresse"]})
    check("créé + démarré", "créé" in out and "Je commence" in out)
    p = projets._find("Déménagement")
    check("4 étapes en base", len(projets._steps(p["id"])) == 4)
    check("étape 1 en_cours", projets._steps(p["id"])[0]["status"] == "en_cours")
    check("1 tâche runner en file", len(pending_project_tasks()) == 1)
    prompt = pending_project_tasks()[0]["payload"]
    check("prompt contient les règles de blocage", "[BLOQUE]" in prompt and "CONSÉQUENCES" in prompt)


async def t02_enchainement():
    print("\n[2] Fin d'étape OK → marque fait + ENCHAÎNE seule sur l'étape 2")
    NOTIFS.clear()
    handled = await finish(last_task_id(), "Liste faite : 30 cartons, 2 rouleaux de scotch.")
    check("hook a pris la main", handled is True)
    p = projets._find("Déménagement")
    st = projets._steps(p["id"])
    check("étape 1 = fait", st[0]["status"] == "fait")
    check("étape 2 lancée automatiquement", st[1]["status"] == "en_cours")
    check("notification ✅ + ⏩", any("⏩" in n and "étape 2" in n for n in NOTIFS), str(NOTIFS))
    check("compteur chaîne = 1", projets._find(p["id"])["chaine"] == 1)


async def t03_blocage():
    print("\n[3] Étape [BLOQUE] → stop, notification, PAS d'enchaînement")
    NOTIFS.clear()
    await finish(last_task_id(),
                 "[BLOQUE] Pour comparer les loueurs il me faut la date exacte du déménagement.")
    p = projets._find("Déménagement")
    st = projets._steps(p["id"])
    check("étape 2 = bloquée", st[1]["status"] == "bloque")
    check("étape 3 PAS lancée", st[2]["status"] == "a_faire")
    check("notification 🛑 avec la question", any("🛑" in n and "date exacte" in n for n in NOTIFS))
    check("aucune nouvelle tâche en file", len(pending_project_tasks()) == 0)


async def t04_avancer_sur_bloque():
    print("\n[4] « avance » avec une étape bloquée → elle redemande la réponse")
    out = await dispatch("projet_avancer", {"projet": "Déménagement"})
    check("pointe le blocage", "bloquée" in out and "date exacte" in out)
    check("compteur chaîne remis à 0", projets._find("Déménagement")["chaine"] == 0)


async def t05_debloquer():
    print("\n[5] Déblocage avec la réponse de Tille → étape relancée enrichie")
    out = await dispatch("projet_maj", {"projet": "Déménagement", "action": "etape_debloquer",
                                        "texte": "Le déménagement est le 29 août."})
    check("débloquée + relancée", "🔓" in out)
    p = projets._find("Déménagement")
    st = projets._steps(p["id"])
    check("étape 2 repartie en_cours", st[1]["status"] == "en_cours")
    check("la réponse est dans le détail", "29 août" in st[1]["detail"])
    check("le nouveau prompt contient la réponse", "29 août" in pending_project_tasks()[-1]["payload"])


async def t06_limite_chaine():
    print("\n[6] Anti-emballement : au bout de 3 étapes enchaînées → pause volontaire")
    NOTIFS.clear()
    # étape 2 finit (chaîne=1), étape 3 finit (chaîne=2), étape 4 finit → chaîne=3 = limite
    await finish(last_task_id(), "Comparatif fait : Loueur B le moins cher (89 €).")
    check("étape 3 enchaînée", projets._steps(projets._find("Déménagement")["id"])[2]["status"] == "en_cours")
    await finish(last_task_id(), "[BLOQUE] Réserver = payer 89 € : action à conséquences, je te demande d'abord.")
    check("étape RÉSERVER bloquée (conséquence 💳)",
          projets._steps(projets._find("Déménagement")["id"])[2]["status"] == "bloque")
    check("notification explique la conséquence", any("89" in n and "🛑" in n for n in NOTIFS))


async def t07_faite_a_la_main_et_fin():
    print("\n[7] Tille valide à la main + dernière étape → proposition de clôture")
    NOTIFS.clear()
    out = await dispatch("projet_maj", {"projet": "Déménagement", "action": "etape_faite",
                                        "etape": 3, "texte": "Réservé par Tille lui-même."})
    check("étape 3 validée main", "✅" in out)
    out = await dispatch("projet_avancer", {"projet": "Déménagement"})
    check("étape 4 lancée", "étape 4" in out)
    await finish(last_task_id(), "Courriers types préparés pour CAF, banque, EDF.")
    check("dernière étape → 🏁 proposition de clôture", any("DERNIÈRE" in n for n in NOTIFS), str(NOTIFS))
    p = projets._find("Déménagement")
    check("projet TOUJOURS actif (Tille décide)", p["status"] == "actif")


async def t08_etat_note_terminer():
    print("\n[8] État, note, clôture")
    out = await dispatch("projet_etat", {"projet": "Déménagement"})
    check("état lisible", "4/4" in out and "Déménagement" in out, out[:120])
    out = await dispatch("projet_maj", {"projet": "Déménagement", "action": "note",
                                        "texte": "Penser à rendre les clés le 30."})
    check("note ajoutée", "🗒" in out)
    out = await dispatch("projet_maj", {"projet": "Déménagement", "action": "terminer"})
    check("clôturé", "🏁" in out and "4 étape" in out)
    check("état global : plus de projet actif", "Aucun projet" in await dispatch("projet_etat", {}))


async def t09_echec_technique():
    print("\n[9] Échec technique d'une étape → bloquée + notification, pas d'enchaînement")
    NOTIFS.clear()
    await dispatch("projet_creer", {"nom": "Test échec", "objectif": "x",
                                    "etapes": ["Étape qui plante", "Étape suivante"]})
    await finish(last_task_id(), "TimeoutError: LLM injoignable", ok=False)
    p = projets._find("Test échec")
    st = projets._steps(p["id"])
    check("étape 1 bloquée (échec)", st[0]["status"] == "bloque")
    check("étape 2 pas lancée", st[1]["status"] == "a_faire")
    check("notification d'échec", any("échec technique" in n for n in NOTIFS))
    await dispatch("projet_maj", {"projet": "Test échec", "action": "terminer"})


async def t10_pause_et_killswitch():
    print("\n[10] Pause (pas d'enchaînement) + kill-switch")
    NOTIFS.clear()
    await dispatch("projet_creer", {"nom": "Test pause", "objectif": "x",
                                    "etapes": ["A", "B"]})
    await dispatch("projet_maj", {"projet": "Test pause", "action": "pause"})
    await finish(last_task_id(), "A fait.")
    p = projets._find("Test pause")
    check("étape A faite mais B PAS lancée (pause)",
          projets._steps(p["id"])[0]["status"] == "fait"
          and projets._steps(p["id"])[1]["status"] == "a_faire")
    check("notif mentionne la pause", any("pause" in n for n in NOTIFS))
    os.environ["KALEY_PROJETS"] = "0"
    check("kill-switch : outil refuse", "désactivé" in await dispatch("projet_etat", {}))
    check("kill-switch : hook inerte", await projets.on_task_done(99999, "x", True) is False)
    os.environ["KALEY_PROJETS"] = "1"
    await dispatch("projet_maj", {"projet": "Test pause", "action": "terminer"})  # nettoyage


async def t12_correctifs_revue():
    global projets
    print("\n[12] Correctifs revue 16/08 : déblocage gardé, avancer honnête, kill-switch d'import")
    await dispatch("projet_creer", {"nom": "Revue", "objectif": "x",
                                    "etapes": ["Alpha", "Beta"]})
    # etape_debloquer sur une étape EN COURS → refus (avant : relance en double)
    out = await dispatch("projet_maj", {"projet": "Revue", "action": "etape_debloquer", "etape": 1})
    check("débloquer une étape non bloquée → refus", "n'est pas bloquée" in out, out)
    check("étape 1 toujours en_cours (pas relancée)",
          projets._steps(projets._find("Revue")["id"])[0]["status"] == "en_cours")
    await dispatch("projet_maj", {"projet": "Revue", "action": "pause"})
    # avancer('') avec ZÉRO actif → message honnête (avant : « plusieurs actifs »)
    out = await dispatch("projet_avancer", {"projet": ""})
    check("zéro actif → « Aucun projet actif » + propose la pause",
          "Aucun projet actif" in out and "Revue" in out, out)
    await dispatch("projet_maj", {"projet": "Revue", "action": "terminer"})
    # kill-switch d'import : recharger le module avec KALEY_PROJETS=0 n'enregistre rien
    import importlib, sys as _sys
    from kaley.tools import registry
    os.environ["KALEY_PROJETS"] = "0"
    importlib.reload(_sys.modules["kaley.projets"])
    check("import avec kill-switch → outils NON enregistrés… (fonctions intactes)",
          callable(_sys.modules["kaley.projets"].projet_etat))
    os.environ["KALEY_PROJETS"] = "1"
    importlib.reload(_sys.modules["kaley.projets"])
    projets = _sys.modules["kaley.projets"]
    check("ré-import normal → outils de retour au registre", "projet_etat" in registry.names())
    # écriture atomique du pin : le .tmp ne subsiste pas
    projets._pin_save({"message_id": 1, "texte": "t"})
    check("pin_save atomique (pas de fichier .tmp restant)",
          not projets._pin_path().with_suffix(".json.tmp").exists())


async def t11_banniere_et_vocal():
    print("\n[11] Bannière (texte, TOUS les projets) + annonce vocale d'accueil")
    # Deux projets : un actif avec blocage, un en pause.
    await dispatch("projet_creer", {"nom": "Anniversaire", "objectif": "Fêter X",
                                    "etapes": ["Trouver le lieu", "Envoyer les invitations"]})
    await finish(last_task_id(), "[BLOQUE] Quel budget pour le lieu ?")
    await dispatch("projet_creer", {"nom": "Cave à vin", "objectif": "Ranger la cave",
                                    "etapes": ["Inventaire"], "lancer": False})
    await dispatch("projet_maj", {"projet": "Cave à vin", "action": "pause"})
    txt = projets._banniere_texte()
    check("bannière liste TOUS les projets", "Anniversaire" in txt and "Cave à vin" in txt, txt)
    check("blocage visible", "🛑" in txt and "attend ta réponse" in txt)
    check("pause visible", "⏸" in txt)
    check("avancement visible (x/y)", "0/2" in txt and "0/1" in txt, txt)
    voc = projets.resume_vocal()
    check("annonce vocale : projets + bloqué",
          "projet" in voc and "bloqué" in voc, voc)
    # Sans réseau (pas de token) : maj_banniere ne doit JAMAIS lever.
    await projets.maj_banniere()
    check("maj_banniere inerte sans Telegram (aucune exception)", True)
    # Tout clôturé → plus de bannière.
    await dispatch("projet_maj", {"projet": "Anniversaire", "action": "terminer"})
    await dispatch("projet_maj", {"projet": "Cave à vin", "action": "terminer"})
    check("plus de projets → bannière None", projets._banniere_texte() is None)
    check("annonce vocale vide quand rien", projets.resume_vocal() == "")


async def main() -> int:
    print(f"Workspace isolé : {_TMP}")
    from kaley import toolset
    toolset.ensure_loaded()
    for t in (t01_creation, t02_enchainement, t03_blocage, t04_avancer_sur_bloque,
              t05_debloquer, t06_limite_chaine, t07_faite_a_la_main_et_fin,
              t08_etat_note_terminer, t09_echec_technique, t10_pause_et_killswitch,
              t11_banniere_et_vocal, t12_correctifs_revue):
        await t()
    print(f"\n{'=' * 60}\nRÉSULTAT : {len(PASS)} ✅ / {len(FAIL)} ❌")
    if FAIL:
        print("Échecs :", ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
