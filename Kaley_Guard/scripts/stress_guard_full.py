#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS FULL Kaley_Guard — version EXTERNE (module + proxy) et version KaleyAI.

Va au-delà de stress_guard.py (32 checks de base) : adversarial, concurrence
multi-threads ET multi-instances (flock), charge (100 secrets, 100 Ko, 30 tours),
pannes (fournisseur 500/timeout, clé perdue, TTL, cœur absent), proxy en VRAI
SUBPROCESS réseau (comme un programme externe), et chemin KaleyAI complet
(llm.chat mocké, confirmation gmail, kill switch).

ISOLATION TOTALE : workspaces temporaires, fournisseur mocké, 0 coût, 0 réseau
externe. Ne touche ni au coffre réel ni à la Kaley qui tourne.

Usage : .venv/bin/python Kaley_Guard/scripts/stress_guard_full.py
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent          # Kaley_Guard/
_REPO = _ROOT.parent                                     # le monorepo/
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_REPO))

_TMP = Path(tempfile.mkdtemp(prefix="sgf_"))
os.environ["KG_WORKSPACE"] = str(_TMP / "kg")
os.environ["KALEY_WORKSPACE"] = str((_TMP / "kaley").resolve())
(_TMP / "kaley").mkdir()

import httpx  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.engine import GuardEngine  # noqa: E402
from kaley_guard.mapping import EncryptedMapping  # noqa: E402
from kaley_guard.proxy import create_app  # noqa: E402

IBAN = "FR76 3000 4000 0312 3456 7890 143"
IBAN2 = "DE89 3704 0044 0532 0130 00"
CARTE = "4539 1488 0343 6467"
MDP = "S3cret-Tr3s-Long!"

OK = 0
KO = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global OK, KO
    if cond:
        OK += 1
        print(f"  ✅ {name}")
    else:
        KO += 1
        print(f"  ❌ {name} {detail}")


def ws(name: str) -> GuardConfig:
    return GuardConfig(workspace=_TMP / name)


# ═════════ A. VERSION EXTERNE — cœur : adversarial & robustesse ═════════
print("A — Cœur : adversarial & robustesse")
eng = GuardEngine(ws("a"))
eng.vault.add(MDP, "MDP banque", "MDP")

for label, weird in [("liste vide", []), ("sans content", [{"role": "user"}]),
                     ("content None", [{"role": "user", "content": None}]),
                     ("content liste vide", [{"role": "user", "content": []}])]:
    try:
        m, u = eng.mask_messages(weird)
        check(f"entrée tordue : {label}", True)
    except Exception as exc:  # noqa: BLE001
        check(f"entrée tordue : {label}", False, repr(exc))

uni = "möt-de-pâsse-€uro-🌟-ключ"
eng.vault.add(uni, "unicode", "MDP")
m, u = eng.mask_messages([{"role": "user", "content": f"code: {uni}"}])
check("secret unicode/emoji masqué + round-trip",
      uni not in m[0]["content"] and uni in eng.unmask_text(m[0]["content"], u))

spec = r"p@ss.*+[[bizarre]]\1$"
eng.vault.add(spec, "regex-piège", "MDP")
m, u = eng.mask_messages([{"role": "user", "content": f"x {spec} y"}])
check("secret avec métacaractères regex", spec not in m[0]["content"]
      and spec in eng.unmask_text(m[0]["content"], u))

m, u = eng.mask_messages([{"role": "user", "content": "et [[IBAN_99]] alors ?"}])
check("placeholder inconnu injecté par l'utilisateur : inoffensif",
      eng.unmask_text(m[0]["content"], u) == "et [[IBAN_99]] alors ?")

m, u = eng.mask_messages([{"role": "user", "content": f"a {IBAN} et {IBAN.replace(' ', '')} b"}])
rt = eng.unmask_text(json.dumps(m, ensure_ascii=False), u)
check("IBAN espacé ET compact : deux graphies masquées → MÊME pseudonyme (canonique)",
      IBAN not in json.dumps(m) and IBAN.replace(" ", "") not in json.dumps(m)
      and len(u) == 1 and IBAN in rt and "[[" not in rt)

m, u = eng.mask_messages([{"role": "tool", "content": json.dumps({"resultat": f"RIB trouvé : {IBAN2}"})}])
check("résultat d'outil (role tool) masqué", IBAN2 not in m[0]["content"])

# purge en cours de route : le mapping de L'APPEL restaure quand même
m, u = eng.mask_messages([{"role": "user", "content": f"vire sur {IBAN2}"}])
eng.mapping.purge()
check("purge entre aller et retour : `used` restaure quand même",
      IBAN2 in eng.unmask_text(m[0]["content"], u))

check("retrait coffre par label", eng.vault.remove("regex-piège") == 1)
check("retrait coffre par valeur", eng.vault.remove(uni) == 1)

# Clé AES perdue : NE PAS requalifier en « vide » (audit 26/07) — sinon les
# secrets du coffre repartiraient en clair et [[IBAN_1]] changerait de titulaire.
from kaley_guard.mapping import MappingUnreadable
from kaley_guard.vault import VaultUnreadable
os.remove(eng.cfg.key_path)
try:
    eng.mapping.table(); ok_map = False
except MappingUnreadable:
    ok_map = True
check("clé AES perdue → table refusée (fail-closed)", ok_map)
try:
    eng.vault.items(); ok_vault = False
except VaultUnreadable:
    ok_vault = True
check("clé AES perdue → coffre refusé (fail-closed)", ok_vault)

mp = EncryptedMapping(eng.cfg.key_path, _TMP / "a" / "ttl.enc", ttl_days=1.2e-5)  # ≈1 s
mp.assign("vieille-valeur", "SECRET")
time.sleep(1.3)
check("TTL : correspondance expirée purgée au chargement", mp.table() == {})

# ═════════ B. VERSION EXTERNE — concurrence & charge ═════════
print("B — Cœur : concurrence & charge")
cfg_b = ws("b")
share = GuardEngine(cfg_b)
errs: list = []


def worker_shared(i: int) -> None:
    try:
        for j in range(5):
            share.mapping.assign(f"secret-{i}-{j}", "SECRET")
    except Exception as exc:  # noqa: BLE001
        errs.append(exc)


ths = [threading.Thread(target=worker_shared, args=(i,)) for i in range(8)]
[t.start() for t in ths]
[t.join() for t in ths]
tab = share.mapping.table()
check("8 threads / 1 instance : 40 valeurs, 0 perte, 0 doublon",
      not errs and len(tab) == 40 and len(set(tab.keys())) == 40, f"{len(tab)} entrées, errs={errs}")


def worker_multi(i: int) -> None:
    e = GuardEngine(cfg_b)   # instance SÉPARÉE (simule un autre programme)
    try:
        for j in range(5):
            e.mapping.assign(f"multi-{i}-{j}", "SECRET")
        e.mapping.assign("valeur-commune", "SECRET")
    except Exception as exc:  # noqa: BLE001
        errs.append(exc)


ths = [threading.Thread(target=worker_multi, args=(i,)) for i in range(4)]
[t.start() for t in ths]
[t.join() for t in ths]
tab = share.mapping.table()
commons = [ph for ph, v in tab.items() if v == "valeur-commune"]
check("4 instances séparées (flock) : 20+1 valeurs, 0 perte",
      not errs and len(tab) == 61, f"{len(tab)} entrées (attendu 61), errs={errs}")
check("même valeur depuis 4 instances → UN seul pseudonyme", len(commons) == 1, str(commons))

big_eng = GuardEngine(ws("bigload"))
for i in range(100):
    big_eng.vault.add(f"gros-secret-{i:03d}-{'x' * 10}", f"s{i}", "MDP")
corpus = ("Lorem ipsum kaley " * 500) + " ".join(f"gros-secret-{i:03d}-{'x' * 10}" for i in range(100)) + f" {IBAN} " + "fin " * 2000
t0 = time.monotonic()
m, u = big_eng.mask_messages([{"role": "user", "content": corpus}])
t_mask = time.monotonic() - t0
t0 = time.monotonic()
rt = big_eng.unmask_text(m[0]["content"], u)
t_unmask = time.monotonic() - t0
check(f"charge : 100 secrets + ~100 Ko masqués en {t_mask:.2f}s (<10s)", t_mask < 10 and len(u) == 101)
check(f"charge : démasquage {t_unmask:.2f}s (<2s), fidèle", t_unmask < 2 and "gros-secret-050" in rt and IBAN in rt)

hist: list[dict] = [{"role": "system", "content": "Tu es une IA."}]
stable = True
for turn in range(30):
    hist.append({"role": "user", "content": f"tour {turn} : mon IBAN est {IBAN}"})
    m, u = big_eng.mask_messages(hist)
    phs = {w for w in re.findall(r"\[\[IBAN_\d+\]\]", json.dumps(m)) }
    if phs != {"[[IBAN_1]]"} if turn == 0 else False:
        pass
    if len({p for p in phs}) != 1:
        stable = False
    hist.append({"role": "assistant", "content": f"noté ({next(iter(phs))})"})
t1 = time.monotonic() - t0
check("30 tours : pseudonyme unique et stable sur tout l'historique", stable)

# ═════════ C. VERSION EXTERNE — proxy : logique & pannes ═════════
print("C — Proxy : logique & pannes")
cfg_c = ws("c")
GuardEngine(cfg_c).vault.add(MDP, "MDP banque", "MDP")
seen_auth: list[str] = []
leaks: list[str] = []


def upstream(request: httpx.Request) -> httpx.Response:
    seen_auth.append(request.headers.get("authorization", ""))
    body = request.content.decode()
    for s in (IBAN, CARTE, MDP):
        if s in body:
            leaks.append(s)
    req = json.loads(body)
    last = req["messages"][-1]["content"]
    phs = re.findall(r"\[\[\w+_\d+\]\]", last)
    content = "OK " + " ".join(phs)
    return httpx.Response(200, json={"id": "x", "created": 1, "model": "mock",
        "object": "chat.completion",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": content}}]})


tc = TestClient(create_app(cfg_c, transport=httpx.MockTransport(upstream)))
r = tc.post("/v1/chat/completions", json={"model": "m", "messages": [
    {"role": "tool", "content": f"resultat: {MDP}"},
    {"role": "user", "content": f"paye avec {CARTE}"}]})
check("proxy : rôle tool + carte masqués, 0 fuite", not leaks and r.status_code == 200)
check("proxy : réponse démasquée", MDP in r.text or CARTE in r.text)

cfg_key = ws("c2"); cfg_key.upstream_key = "sk-OVERRIDE"
tc2 = TestClient(create_app(cfg_key, transport=httpx.MockTransport(upstream)))
tc2.post("/v1/chat/completions", json={"model": "m", "messages": [{"role": "user", "content": "hé"}]},
         headers={"Authorization": "Bearer sk-client"})
check("KG_UPSTREAM_KEY remplace la clé du client", seen_auth[-1] == "Bearer sk-OVERRIDE")

cfg_off = ws("c3"); cfg_off.enabled = False
GuardEngine(cfg_off).vault.add(MDP, "MDP banque", "MDP")
leaks.clear()
tc3 = TestClient(create_app(cfg_off, transport=httpx.MockTransport(upstream)))
tc3.post("/v1/chat/completions", json={"model": "m", "messages": [{"role": "user", "content": MDP}]})
check("KG_ENABLED=0 : relais pur assumé (le secret passe)", leaks == [MDP])

def upstream_500(_: httpx.Request) -> httpx.Response:
    return httpx.Response(500, json={"error": {"message": "boom fournisseur"}})
r = TestClient(create_app(ws("c4"), transport=httpx.MockTransport(upstream_500))).post(
    "/v1/chat/completions", json={"model": "m", "messages": [{"role": "user", "content": "x"}]})
check("fournisseur 500 : statut propagé, corps intact", r.status_code == 500 and "boom" in r.text)

def upstream_down(_: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("réseau mort")
r = TestClient(create_app(ws("c5"), transport=httpx.MockTransport(upstream_down))).post(
    "/v1/chat/completions", json={"model": "m", "messages": [{"role": "user", "content": "x"}]})
check("fournisseur injoignable : 502 propre", r.status_code == 502 and "injoignable" in r.text)

r = tc.post("/v1/chat/completions", content=b"pas du json",
            headers={"content-type": "application/json"})
check("corps invalide : 400", r.status_code == 400)

def upstream_many(request: httpx.Request) -> httpx.Response:
    req = json.loads(request.content)
    phs = re.findall(r"\[\[\w+_\d+\]\]", json.dumps(req))
    return httpx.Response(200, json={"object": "chat.completion", "choices": [{
        "index": 0, "finish_reason": "stop",
        "message": {"role": "assistant", "content": (" ".join(phs) + " ") * 50}}]})
cfg_many = ws("c6")
e_many = GuardEngine(cfg_many)
for i in range(20):
    e_many.vault.add(f"clef-api-{i:02d}-abcdef", f"k{i}", "CLE")
body_many = {"model": "m", "messages": [{"role": "user", "content":
             " ".join(f"clef-api-{i:02d}-abcdef" for i in range(20))}]}
r = TestClient(create_app(cfg_many, transport=httpx.MockTransport(upstream_many))).post(
    "/v1/chat/completions", json=body_many)
check("réponse à 1000 pseudonymes : tous démasqués",
      "[[" not in r.json()["choices"][0]["message"]["content"]
      and "clef-api-19-abcdef" in r.text)

leaks.clear()   # le scénario KG_ENABLED=0 a légitimement laissé passer MDP
t0 = time.monotonic()
for _ in range(30):
    tc.post("/v1/chat/completions", json={"model": "m",
            "messages": [{"role": "user", "content": f"paye {CARTE} et {MDP}"}]})
dt = time.monotonic() - t0
check(f"30 requêtes séquentielles en {dt:.2f}s (<15s), 0 fuite", dt < 15 and not leaks)

# ═════════ D. VERSION EXTERNE — proxy en VRAI subprocess réseau ═════════
print("D — Proxy : E2E réseau réel (subprocess, comme un programme externe)")


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


up_port, px_port = free_port(), free_port()

import uvicorn  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402
from starlette.routing import Route  # noqa: E402

up_leaks: list[str] = []


async def up_chat(request):
    body = await request.json()
    blob = json.dumps(body)
    for s in (IBAN, MDP):
        if s in blob:
            up_leaks.append(s)
    phs = re.findall(r"\[\[\w+_\d+\]\]", blob)
    return JSONResponse({"id": "up", "created": 1, "model": "mock-net", "object": "chat.completion",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {
            "role": "assistant", "content": "reçu " + " ".join(phs),
            "tool_calls": [{"id": "t", "type": "function", "function": {
                "name": "virement", "arguments": json.dumps({"vers": phs[0] if phs else "?"})}}]}}]})


up_app = Starlette(routes=[Route("/v1/chat/completions", up_chat, methods=["POST"]),
                           Route("/health", lambda r: JSONResponse({"ok": True}))])
up_server = uvicorn.Server(uvicorn.Config(up_app, host="127.0.0.1", port=up_port, log_level="critical"))
threading.Thread(target=up_server.run, daemon=True).start()

kg_ws = _TMP / "d"
env = {**os.environ, "PYTHONPATH": str(_ROOT), "KG_PORT": str(px_port),
       "KG_WORKSPACE": str(kg_ws), "KG_UPSTREAM_URL": f"http://127.0.0.1:{up_port}/v1"}
proc = subprocess.Popen([sys.executable, "-m", "kaley_guard"], env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    ok = False
    for _ in range(40):
        try:
            if httpx.get(f"http://127.0.0.1:{px_port}/health", timeout=1).json().get("ok"):
                ok = True
                break
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    check("proxy subprocess démarré (health)", ok)

    GuardEngine(GuardConfig(workspace=kg_ws)).vault.add(MDP, "MDP banque", "MDP")
    r = httpx.post(f"http://127.0.0.1:{px_port}/v1/chat/completions", timeout=15,
                   headers={"Authorization": "Bearer sk-fake"},
                   json={"model": "mock-net", "messages": [
                       {"role": "user", "content": f"Vire sur {IBAN}, mdp {MDP}"}]})
    data = r.json()
    check("E2E réseau : 0 fuite côté fournisseur", not up_leaks, str(up_leaks))
    check("E2E réseau : texte + arguments d'outil démasqués",
          IBAN in data["choices"][0]["message"]["content"]
          and IBAN in data["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"])

    r2 = httpx.post(f"http://127.0.0.1:{px_port}/v1/chat/completions", timeout=15,
                    json={"model": "mock-net", "stream": True, "messages": [
                        {"role": "user", "content": f"encore {IBAN}"}]})
    lines = [ln[6:] for ln in r2.text.splitlines() if ln.startswith("data: ")]
    parsed = all(ln == "[DONE]" or isinstance(json.loads(ln), dict) for ln in lines)
    check("E2E réseau : SSE bien formé (JSON valides + [DONE]) et démasqué",
          parsed and lines[-1] == "[DONE]" and IBAN in r2.text and not up_leaks)
finally:
    proc.terminate()
    up_server.should_exit = True

# ═════════ E. VERSION KALEYAI — adaptateur & chemin complet ═════════
print("E — KaleyAI : adaptateur, llm.chat, gmail, kill switch, panne")
try:  # repo AUTONOME (public) ou venv nu : l'adaptateur KaleyAI peut être absent
    import kaley.config as _kc  # noqa: F401, E402
    _KALEY_OK = True
except Exception:  # noqa: BLE001
    _KALEY_OK = False
if not _KALEY_OK:
    print("  ⚠️  section adaptateur KaleyAI SAUTÉE (module kaley absent — repo autonome)")
    print(f"\n{'🎉' if KO == 0 else '💥'} STRESS FULL KALEY_GUARD : {OK} OK, {KO} KO")
    sys.exit(1 if KO else 0)
from kaley.config import config as kcfg  # noqa: E402

assert str(kcfg.workspace) == os.environ["KALEY_WORKSPACE"], f"ISOLATION RATÉE : {kcfg.workspace}"
from kaley import guard  # noqa: E402

check("dormant par défaut", guard.level() == 0 and guard.mask_messages(
    [{"role": "user", "content": IBAN}])[1] == {})

guard.vault_add(MDP, "MDP banque", "MDP")
guard.set_level(1)
os.environ["KALEY_GUARD"] = "0"
check("kill switch KALEY_GUARD=0 écrase /guard on", guard.level() == 0
      and guard.mask_messages([{"role": "user", "content": MDP}])[1] == {})
os.environ["KALEY_GUARD"] = "1"
check("kill switch relâché : de nouveau actif", guard.level() == 1)

# — chemin llm.chat COMPLET (seul _chat_impl est mocké : le hook guard est réel)
from kaley.budget import BudgetGuard  # noqa: E402
from kaley.db import get_db  # noqa: E402
from kaley.llm import LLMClient, LLMResult  # noqa: E402

sent_to_cloud: list[str] = []


async def fake_chat_impl(self, messages, **kw):
    blob = json.dumps(messages, ensure_ascii=False)
    sent_to_cloud.append(blob)
    phs = re.findall(r"\[\[\w+_\d+\]\]", blob)
    return LLMResult(text=f"Je note {' '.join(phs)}", model="mock", prompt_tok=1,
                     completion_tok=1, cost=0.0,
                     tool_calls=[{"id": "t", "type": "function", "function": {
                         "name": "email", "arguments": json.dumps({"corps": phs[0] if phs else ""})}}])


LLMClient._chat_impl, _orig_impl = fake_chat_impl, LLMClient._chat_impl
client = LLMClient(kcfg, BudgetGuard(get_db(), kcfg.budget))
res = asyncio.run(client.chat([{"role": "user", "content": f"mdp {MDP}, iban {IBAN}"}]))
check("llm.chat : secrets JAMAIS dans ce qui part au cloud",
      MDP not in sent_to_cloud[0] and IBAN not in sent_to_cloud[0])
check("llm.chat : réponse démasquée (texte + arguments d'outils)",
      (MDP in res.text or IBAN in res.text)
      and (MDP in res.tool_calls[0]["function"]["arguments"]
           or IBAN in res.tool_calls[0]["function"]["arguments"]))

res2 = asyncio.run(client.chat([{"role": "user", "content": "bonjour, rien de secret"}]))
LLMClient._chat_impl = _orig_impl   # restaurer APRÈS le dernier appel (isolation)
check("llm.chat : no-op propre sans secret", res2.text.startswith("Je note"))

# — gmail_envoyer : alerte 🔐 dans la confirmation (garde-fou sortant)
from kaley import confirm  # noqa: E402
from kaley.tools_google import gmail_envoyer  # noqa: E402

asked: list[str] = []


async def fake_ask(msg: str, **kw) -> bool:
    asked.append(msg)
    return False   # Tille refuse → rien ne part

confirm.ask, _orig_ask = fake_ask, confirm.ask
out = asyncio.run(gmail_envoyer("tiers@example.com", "Infos", f"voici le mdp : {MDP}"))
out2 = asyncio.run(gmail_envoyer("tiers@example.com", "Bonjour", "rien de sensible"))
confirm.ask = _orig_ask
check("mail tiers avec valeur du coffre : alerte 🔐 + label dans la confirmation",
      "Refusé" in out and "🔐" in asked[0] and "MDP banque" in asked[0])
check("mail tiers anodin : pas d'alerte", "🔐" not in asked[1])

# — dormant : l'alerte sortante marche quand même
guard.set_level(0)
check("garde-fou sortant actif même dormant", guard.contains_vault(f"x {MDP} y") == ["MDP banque"])

# — panne du cœur : tout doit devenir no-op sans crash
guard._ENGINE, guard._ENGINE_ERR = None, True
try:
    mm, uu = guard.mask_messages([{"role": "user", "content": MDP}])
    check("cœur indisponible : fail-open total (no-op, zéro crash)",
          mm[0]["content"] == MDP and uu == {} and guard.vault_list() == []
          and guard.contains_vault(MDP) == [] and guard.vault_add("abc") is False)
except Exception as exc:  # noqa: BLE001
    check("cœur indisponible : fail-open total", False, repr(exc))
guard._ENGINE_ERR = False

# ═════════ bilan ═════════
print(f"\n{'🎉' if KO == 0 else '💥'} STRESS FULL KALEY_GUARD : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
