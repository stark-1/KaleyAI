# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress AUDIT RGPD — le journal prouve sans jamais fuiter.

Via un fournisseur MOCKÉ (rien ne part sur Internet) :
- KG_AUDIT coupé (défaut) : AUCUN fichier créé ;
- KG_AUDIT=on : une ligne par requête chat (ts, provider, familles, compteurs) ;
- le journal ne contient JAMAIS la valeur réelle NI le pseudonyme ;
- familles correctes (TEL+IBAN mélangés → compteurs distincts) ;
- embeddings audités ; requête sans donnée sensible → pas de champ masked ;
- blocage sujets (KG_TOPICS=block) → événement "blocked:topics" ;
- fichier en 0600 ; audit inécrivable → la requête passe quand même (fail-safe).
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile

WS = tempfile.mkdtemp(prefix="kg_audit_")
os.environ["KG_WORKSPACE"] = WS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.proxy import create_app  # noqa: E402

OK = KO = 0


def ck(name, cond, detail=""):
    global OK, KO
    OK, KO = OK + bool(cond), KO + (not cond)
    print(f"  {'✅' if cond else '❌'} {name}  {'' if cond else detail}")


IBAN = "FR14 2004 1010 0505 0001 3M02 606"
TEL = "06 12 34 56 78"


def upstream(request):
    return httpx.Response(200, json={"id": "x", "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "vu"},
         "embedding": []}]})


def newc(**env):
    for k in ("KG_AUDIT", "KG_TOPICS"):
        os.environ.pop(k, None)
    os.environ.update(env)
    return TestClient(create_app(GuardConfig(), transport=httpx.MockTransport(upstream)))


AUDIT = os.path.join(WS, "guard_audit.jsonl")


def lines():
    if not os.path.exists(AUDIT):
        return []
    return [json.loads(x) for x in open(AUDIT, encoding="utf-8") if x.strip()]


print("── coupé par défaut ──")
c = newc()
c.post("/v1/chat/completions", json={"model": "x", "messages": [
    {"role": "user", "content": f"vire sur {IBAN}"}]})
ck("KG_AUDIT absent → aucun fichier", not os.path.exists(AUDIT))

print("── audit actif : une ligne, familles exactes, zéro fuite ──")
c = newc(KG_AUDIT="on")
r = c.post("/v1/chat/completions", json={"model": "x", "messages": [
    {"role": "user", "content": f"appelle le {TEL} et vire sur {IBAN}"}]})
ck("requête 200", r.status_code == 200)
ls = lines()
ck("1 ligne d'audit", len(ls) == 1, str(ls))
line = ls[-1] if ls else {}
ck("familles TEL=1 + IBAN=1", line.get("masked") == {"TEL": 1, "IBAN": 1}, str(line))
raw = open(AUDIT, encoding="utf-8").read()
ck("JAMAIS la valeur réelle", "0505 0001" not in raw and "12 34 56" not in raw)
ck("JAMAIS le pseudonyme", "[[IBAN_1]]" not in raw and "[[TEL_1]]" not in raw)
ck("provider présent", bool(line.get("provider")), str(line))
ck("fichier en 0600", stat.S_IMODE(os.stat(AUDIT).st_mode) == 0o600)

print("── requête sans donnée sensible : ligne SANS champ masked ──")
c.post("/v1/chat/completions", json={"model": "x", "messages": [
    {"role": "user", "content": "quelle heure est-il ?"}]})
ls = lines()
ck("2e ligne écrite", len(ls) == 2, str(len(ls)))
ck("pas de champ masked (rien masqué)", "masked" not in ls[-1], str(ls[-1]))

print("── embeddings audités ──")
c.post("/v1/embeddings", json={"model": "x", "input": f"contact : {TEL}"})
ls = lines()
ck("ligne embeddings", ls[-1].get("event") == "embeddings", str(ls[-1]))
ck("famille TEL", ls[-1].get("masked") == {"TEL": 1}, str(ls[-1]))

print("── blocage sujets tracé ──")
c = newc(KG_AUDIT="on", KG_TOPICS="block")
r = c.post("/v1/chat/completions", json={"model": "x", "messages": [
    {"role": "user", "content": "mon médecin dit que mon cancer progresse"}]})
ck("requête refusée 403", r.status_code == 403, str(r.status_code))
ls = lines()
ck("événement blocked:topics", ls[-1].get("detail") == "blocked:topics", str(ls[-1]))
ck("sujet signalé sans le texte", "cancer" not in open(AUDIT, encoding="utf-8").read())

print("── fail-safe : audit inécrivable → la requête PASSE ──")
c = newc(KG_AUDIT="/proc/interdit/audit.jsonl")   # inécrivable
r = c.post("/v1/chat/completions", json={"model": "x", "messages": [
    {"role": "user", "content": f"vire sur {IBAN}"}]})
ck("200 malgré l'audit KO (témoin, pas juge)", r.status_code == 200, str(r.status_code))

print()
print(f"🎉 STRESS AUDIT : {OK} OK, {KO} KO" if not KO else f"❌ STRESS AUDIT : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
