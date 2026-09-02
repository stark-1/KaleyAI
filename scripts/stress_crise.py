# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS TEST « cellule de crise » (mode militaire) — kaley/crise.py.

Cible : gate (refus/questions/go/forcer), cycle de vie (ouvrir/point/
reconvoquer/fermer), passage au rouge (decorate), suivi automatique,
double-ouverture, kill-switch. ISOLATION TOTALE : workspace temporaire,
LLM mocké (0 coût), Telegram HTTP inerte (pas de token), notify capturé.

Usage : .venv/bin/python scripts/stress_crise.py
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile

# --- ISOLATION AVANT TOUT IMPORT KALEY ---------------------------------------
_TMP = tempfile.mkdtemp(prefix="kaley_stress_crise_")
os.environ["KALEY_WORKSPACE"] = _TMP
os.environ.setdefault("KALEY_TZ", "Europe/Paris")
os.environ["KALEY_CRISE_SUIVI_MIN"] = "10"
# Pas de token Telegram : _tg/_tg_document doivent dégrader proprement.
os.environ["TELEGRAM_BOT_TOKEN"] = ""

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kaley.config import config  # noqa: E402

assert str(config.workspace) == _TMP, f"ISOLATION RATÉE : {config.workspace}"
assert not config.telegram_token, "ISOLATION RATÉE : token Telegram présent"

from pathlib import Path  # noqa: E402

from kaley import crise, llm as llm_mod, notify  # noqa: E402

PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(f"  {'✅' if cond else '❌'} {name}" + (f" — {detail}" if detail and not cond else ""))


# --- MOCKS --------------------------------------------------------------------
class FakeLLMResult:
    def __init__(self, text): self.text, self.cost = text, 0.0


class FakeLLM:
    """Répond selon le prompt système : gate → JSON piloté par SCRIPT, rôles →
    texte marqué. Compte les appels pour vérifier le débat multi-agents."""
    def __init__(self):
        self.gate_payload = '{"go": true, "niveau": "critique", "questions": [], "motif": "ok"}'
        self.calls = []                       # [(model_override|powerful, system[:30])]
        self.fail_models = set()              # modèles « en panne » (test repli)

    async def chat(self, messages, **kw):
        sysc = (messages[0].get("content") or "")[:60] if messages else ""
        model = kw.get("model_override") or ("POWERFUL" if kw.get("powerful") else "default")
        self.calls.append((model, sysc))
        if model in self.fail_models:
            raise RuntimeError(f"panne simulée {model}")
        if "officier de permanence" in sysc:
            return FakeLLMResult(self.gate_payload)
        if "DIRECTEUR" in sysc:
            return FakeLLMResult("## SITUATION\nok\n## ACTIONS IMMÉDIATES\n1. Agir (Tille, "
                                 "maintenant)\n2. Vérifier\n## ACTIONS 24-72H\n3. Suivre\n"
                                 "## RISQUES & POINTS DE VIGILANCE\nras\n## COMMUNICATION\nras\n"
                                 "## PROCHAIN POINT\n1h")
        if "RETEX" in sysc:
            return FakeLLMResult("## Chronologie\nok\n## Ce qui a marché\ntout")
        return FakeLLMResult(f"[avis {model}] analyse du rôle.")


FAKE = FakeLLM()
llm_mod.get_llm = lambda: FAKE

PUSHED: list[str] = []
ESCALATED: list[tuple[str, str]] = []
_orig_push = notify.push


async def fake_push(bot, chat_id, text: str) -> bool:
    PUSHED.append(text)
    return True


async def fake_escalate(bot, chat_id, text, level="normal", *, spoken=None):
    ESCALATED.append((level, text))
    return True

notify.push = fake_push
notify.escalate = fake_escalate

# web_search absent du registre en test → _recherche doit dégrader proprement.


# --- TESTS --------------------------------------------------------------------
async def t01_gate_infos_insuffisantes():
    print("\n[1] Gate : situation trop maigre → refus SANS appel LLM")
    from kaley.tools_crise import cellule_crise_ouvrir
    n0 = len(FAKE.calls)
    out = await cellule_crise_ouvrir.__wrapped__("Feu", "au secours") \
        if hasattr(cellule_crise_ouvrir, "__wrapped__") else None
    if out is None:  # l'objet @tool n'expose pas __wrapped__ : passer par le registre
        from kaley.tools import registry
        out = await registry.dispatch("cellule_crise_ouvrir",
                                      {"titre": "Feu", "situation": "au secours"})
    check("refus infos insuffisantes", "insuffisantes" in out)
    check("aucun appel LLM déclenché", len(FAKE.calls) == n0)
    check("pas de crise ouverte", not crise.is_active())


async def t02_gate_questions():
    print("\n[2] Gate : l'officier exige des précisions → questions relayées")
    from kaley.tools import registry
    FAKE.gate_payload = ('{"go": false, "niveau": "important", '
                         '"questions": ["Où exactement ?", "Des blessés ?"], "motif": "flou"}')
    out = await registry.dispatch("cellule_crise_ouvrir", {
        "titre": "Inondation", "situation": "Il y a de l'eau qui monte dans la rue depuis ce matin."})
    check("questions relayées", "Où exactement ?" in out and "Des blessés ?" in out)
    check("pas activée", not crise.is_active())


async def t03_gate_refus():
    print("\n[3] Gate : événement banal → REFUS motivé")
    from kaley.tools import registry
    FAKE.gate_payload = ('{"go": false, "niveau": "important", "questions": [], '
                         '"motif": "une ampoule grillée ne justifie pas une cellule de crise"}')
    out = await registry.dispatch("cellule_crise_ouvrir", {
        "titre": "Ampoule salon", "situation": "L'ampoule du salon a grillé hier soir vers 22h, "
        "je voudrais mobiliser la cellule pour gérer ça."})
    check("refus motivé", "REFUS" in out and "ampoule" in out)
    check("propose le forçage", "active quand même" in out)
    check("pas activée", not crise.is_active())


async def t04_ouverture_critique():
    print("\n[4] GO critique : débat 5 rôles + contradicteur + direction, dossier, rouge, escalade")
    from kaley.tools import registry
    FAKE.gate_payload = '{"go": true, "niveau": "critique", "questions": [], "motif": "grave"}'
    n0 = len(FAKE.calls)
    out = await registry.dispatch("cellule_crise_ouvrir", {
        "titre": "Crue du fleuve", "situation": "Crue majeure annoncée sur la commune "
        "dans 36h, rez-de-chaussée inondable, il faut organiser la protection et l'évacuation."})
    check("cellule ouverte", crise.is_active())
    check("réponse contient le plan", "ACTIONS IMMÉDIATES" in out)
    # 1 gate + 5 rôles + 1 contradicteur + 1 direction = 8 appels
    check("8 appels LLM (gate+5+contra+dir)", len(FAKE.calls) - n0 == 8,
          f"{len(FAKE.calls) - n0} appels")
    models = {m for m, _ in FAKE.calls[n0 + 1:]}
    check("panel multi-modèles utilisé", len(models) >= 3, str(models))
    d = Path(crise.state()["dossier"])
    for f in ("BRIEF.md", "CELLULE_1.md", "PLAN_ACTION.md", "JOURNAL.md"):
        check(f"dossier/{f} écrit", (d / f).exists())
    check("escalade CRITICAL (SMS+appel)", any(lv == "critical" for lv, _ in ESCALATED),
          str(ESCALATED))
    check("decorate passe au rouge", crise.decorate("Bonjour").startswith("🔴"))
    check("decorate sans double préfixe", crise.decorate("🔴 déjà") == "🔴 déjà")


async def t05_double_ouverture():
    print("\n[5] Double ouverture → refusée")
    from kaley.tools import registry
    out = await registry.dispatch("cellule_crise_ouvrir", {
        "titre": "Autre chose", "situation": "Deuxième événement grave en même temps, "
        "il faudrait une deuxième cellule pour le gérer aussi."})
    check("refus 2e cellule", "DÉJÀ ouverte" in out)


async def t06_point_et_journal():
    print("\n[6] Point de situation : main courante + compteur")
    from kaley.tools import registry
    out = await registry.dispatch("cellule_crise_point",
                                  {"update": "Meubles surélevés, papiers importants mis à l'abri."})
    check("point noté", "main courante" in out)
    j = (Path(crise.state()["dossier"]) / "JOURNAL.md").read_text(encoding="utf-8")
    check("journal contient l'update", "Meubles surélevés" in j)
    check("compteur points", crise.state()["points"] == 1)


async def t07_suivi_auto():
    print("\n[7] Suivi auto : idle > seuil → point poussé ; sinon silencieux")
    st = crise.state()
    n0 = len(PUSHED)
    await crise.suivi_job()                          # dernier_point à l'instant → silencieux
    check("silencieux si récent", len(PUSHED) == n0)
    from datetime import datetime, timedelta
    st["dernier_point"] = (datetime.fromisoformat(st["dernier_point"])
                           - timedelta(minutes=999)).isoformat()
    crise._save(st)
    await crise.suivi_job()
    check("point auto poussé", len(PUSHED) == n0 + 1)
    check("point auto contient les actions", "ACTIONS" not in PUSHED[-1]
          and "Agir" in PUSHED[-1], PUSHED[-1][:120])
    check("point auto est rouge", PUSHED[-1].startswith("🔴"))


async def t08_reconvoquer():
    print("\n[8] Re-réunir la cellule : CELLULE_2.md + plan mis à jour")
    from kaley.tools import registry
    out = await registry.dispatch("cellule_crise_point",
                                  {"update": "La décrue est annoncée plus tôt que prévu.",
                                   "reconvoquer": True})
    d = Path(crise.state()["dossier"])
    check("CELLULE_2.md écrit", (d / "CELLULE_2.md").exists())
    check("plan renvoyé", "ACTIONS IMMÉDIATES" in out)
    check("compteur débats", crise.state()["cellules"] == 2)


async def t09_repli_modele():
    print("\n[9] Panne d'un labo du panel → repli modèle puissant, débat complet quand même")
    await crise.fermer("test intermédiaire")          # repartir propre
    from kaley.tools import registry
    FAKE.fail_models = {"openai/gpt-5.1"}
    FAKE.gate_payload = '{"go": true, "niveau": "important", "questions": [], "motif": "ok"}'
    out = await registry.dispatch("cellule_crise_ouvrir", {
        "titre": "Fuite majeure", "situation": "Fuite d'eau majeure dans la maison, plafond "
        "du salon menace de tomber, l'électricité grésille dans la pièce."})
    check("ouverte malgré la panne d'un labo", crise.is_active())
    check("repli POWERFUL utilisé", any(m == "POWERFUL" for m, _ in FAKE.calls[-8:]))
    check("escalade IMPORTANT (SMS)", ESCALATED[-1][0] == "important")
    FAKE.fail_models = set()


async def t10_fermeture():
    print("\n[10] Clôture : RETEX, état inactif, retour au vert")
    out = await crise.fermer("Fuite colmatée par le plombier, plafond étayé.")
    check("message de clôture", "CLOSE" in out)
    check("RETEX écrit", (Path(crise.state()["dossier"]) / "RETEX.md").exists())
    check("état inactif", not crise.is_active())
    check("decorate redevenu no-op", crise.decorate("Bonjour") == "Bonjour")
    from kaley.tools import registry
    check("point sans crise → message propre",
          "Aucune cellule" in await registry.dispatch("cellule_crise_point", {}))
    check("fermer sans crise → message propre",
          "Aucune cellule" in await crise.fermer())


async def t11_forcer():
    print("\n[11] Forçage : Tille insiste → ouverture SANS gate")
    from kaley.tools import registry
    n0 = len(FAKE.calls)
    out = await registry.dispatch("cellule_crise_ouvrir", {
        "titre": "Intuition", "situation": "Rien de prouvé mais je sens qu'un gros problème "
        "arrive au travail, je veux la cellule malgré ton refus précédent.", "forcer": True})
    check("ouverte en forçage", crise.is_active())
    gates = [c for c in FAKE.calls[n0:] if "officier de permanence" in c[1]]
    check("gate court-circuité", len(gates) == 0)
    await crise.fermer("exercice")


async def t12_kill_switch():
    print("\n[12] Kill-switch KALEY_CRISE=0")
    os.environ["KALEY_CRISE"] = "0"
    check("enabled() coupé", not crise.enabled())
    check("is_active() coupé", not crise.is_active())
    check("status explicite", "désactivée" in crise.status_text())
    from kaley.tools import registry
    out = await registry.dispatch("cellule_crise_ouvrir",
                                  {"titre": "X", "situation": "Y" * 50})
    check("outil refuse", "désactivée" in out)
    os.environ["KALEY_CRISE"] = "1"


async def main() -> int:
    print(f"Workspace isolé : {_TMP}")
    from kaley import toolset
    toolset.ensure_loaded()
    for t in (t01_gate_infos_insuffisantes, t02_gate_questions, t03_gate_refus,
              t04_ouverture_critique, t05_double_ouverture, t06_point_et_journal,
              t07_suivi_auto, t08_reconvoquer, t09_repli_modele, t10_fermeture,
              t11_forcer, t12_kill_switch):
        await t()
    print(f"\n{'=' * 60}\nRÉSULTAT : {len(PASS)} ✅ / {len(FAIL)} ❌")
    if FAIL:
        print("Échecs :", ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
