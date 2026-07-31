#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS Kaley_Guard (Palier 1) — cœur, chiffrement, proxy, adaptateur KaleyAI.

ISOLATION TOTALE : workspaces temporaires (KG_WORKSPACE + KALEY_WORKSPACE),
fournisseur LLM mocké (httpx.MockTransport, 0 coût, 0 réseau). Ne touche NI au
coffre réel NI à l'état /guard de la Kaley qui tourne.

Usage : .venv/bin/python Kaley_Guard/scripts/stress_guard.py
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent          # Kaley_Guard/
_REPO = _ROOT.parent                                     # le monorepo/
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_REPO))

_TMP = tempfile.mkdtemp(prefix="stress_guard_")
os.environ["KG_WORKSPACE"] = _TMP
os.environ["KALEY_WORKSPACE"] = tempfile.mkdtemp(prefix="stress_guard_kaley_")

import httpx  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.engine import GuardEngine  # noqa: E402
from kaley_guard.proxy import create_app  # noqa: E402

IBAN = "FR76 3000 4000 0312 3456 7890 143"
CARTE = "4539 1488 0343 6467"          # Luhn OK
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


# ---------- 1. coffre --------------------------------------------------------
print("— Coffre")
cfg = GuardConfig()
eng = GuardEngine(cfg)
check("ajout", eng.vault.add(MDP, "MDP banque", "MDP"))
check("idempotent", eng.vault.add(MDP, "MDP banque", "MDP") and len(eng.vault.items()) == 1)
check("trop court refusé", not eng.vault.add("ab"))
lm = eng.vault.list_masked()
check("liste masquée (valeur jamais révélée)", lm and MDP not in json.dumps(lm))
mode = stat.S_IMODE(os.stat(cfg.vault_path).st_mode)
check("coffre chmod 600", mode == 0o600, oct(mode))

# ---------- 2. round-trip masque/démasque -----------------------------------
print("— Round-trip")
msgs = [{"role": "system", "content": "Tu es Kaley."},
        {"role": "user", "content": f"Vire 500€ sur {IBAN}, carte {CARTE}, mdp {MDP}."}]
masked, used = eng.mask_messages(msgs)
blob = json.dumps(masked, ensure_ascii=False)
check("IBAN masqué", IBAN not in blob and "[[IBAN_1]]" in blob)
check("carte masquée", CARTE not in blob)
check("coffre masqué", MDP not in blob)
check("original non muté", IBAN in msgs[1]["content"])
rt = eng.unmask_text(blob, used)
check("démasquage exact", IBAN in rt and CARTE in rt and MDP in rt)

# ---------- 3. stabilité inter-processus ------------------------------------
print("— Stabilité des pseudonymes")
eng2 = GuardEngine(GuardConfig())     # simule un autre processus (mêmes fichiers)
m2, u2 = eng2.mask_messages([{"role": "user", "content": f"Rappelle-moi mon IBAN {IBAN}"}])
check("même valeur → même pseudonyme", "[[IBAN_1]]" in m2[0]["content"], str(m2))

# ---------- 4. dedup (valeur incluse dans une plus longue) -------------------
print("— Dédup")
m3, u3 = eng.mask_messages([{"role": "user", "content": f"IBAN: {IBAN} fin"}])
check("pas de masque imbriqué", "[[" in m3[0]["content"] and "]]" in m3[0]["content"]
      and m3[0]["content"].count("[[") == 1, m3[0]["content"])

# ---------- 5. chiffrement au repos -----------------------------------------
print("— Chiffrement")
raw = cfg.map_path.read_bytes()
check("table illisible en clair", IBAN.encode() not in raw and MDP.encode() not in raw
      and b"IBAN_1" not in raw)
check("clé locale 32 octets chmod 600", len(cfg.key_path.read_bytes()) == 32
      and stat.S_IMODE(os.stat(cfg.key_path).st_mode) == 0o600)
# Corruption de la table : elle NE DOIT PAS être requalifiée en « table vide »
# (audit 26/07 : repartir à zéro réattribue [[IBAN_1]] à quelqu'un d'autre, et
# fait repartir des secrets EN CLAIR vers le cloud). Comportement attendu :
# fail-closed — on lève, rien ne part.
from kaley_guard.mapping import MappingUnreadable
cfg.map_path.write_bytes(b"corrompu!")
try:
    eng.mapping.table()
    check("table corrompue → refus (fail-closed)", False, "aucune exception levée")
except MappingUnreadable:
    check("table corrompue → refus (fail-closed)", True)
try:
    eng.mask_messages([{"role": "user", "content": f"encore {IBAN}"}])
    check("masquage refusé tant que la table est illisible", False, "a masqué quand même")
except MappingUnreadable:
    check("masquage refusé tant que la table est illisible", True)
# Retour à un état sain : la table se reconstruit une fois le fichier retiré.
cfg.map_path.unlink()
m4, u4 = eng.mask_messages([{"role": "user", "content": f"encore {IBAN}"}])
check("re-masquage après remise à zéro explicite", IBAN not in m4[0]["content"])

# ---------- 6. multimodal ----------------------------------------------------
print("— Multimodal")
mm = [{"role": "user", "content": [
    {"type": "text", "text": f"Lis ce RIB : {IBAN}"},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,xxx"}}]}]
m5, u5 = eng.mask_messages(mm)
check("part texte masquée", IBAN not in json.dumps(m5))
check("part image intacte", m5[0]["content"][1]["image_url"]["url"].endswith("xxx"))

# ---------- 7. purge ---------------------------------------------------------
print("— Purge")
n = eng.mapping.purge()
check("purge efface la table", n >= 1 and eng.mapping.table() == {})

# ---------- 8. proxy E2E (fournisseur mocké) --------------------------------
print("— Proxy OpenAI-compatible")
LEAKS: list[str] = []


def upstream(request: httpx.Request) -> httpx.Response:
    body = request.content.decode()
    for secret in (IBAN, CARTE, MDP):
        if secret in body:
            LEAKS.append(secret)
    req = json.loads(body)
    ph = next((w for w in req["messages"][-1]["content"].split() if w.startswith("[[")), "[[?]]")
    return httpx.Response(200, json={
        "id": "cmpl-1", "created": 1, "model": "mock", "object": "chat.completion",
        "choices": [{"index": 0, "finish_reason": "tool_calls",
                     "message": {"role": "assistant",
                                 "content": f"Je vire sur {ph}.",
                                 "tool_calls": [{"id": "t1", "type": "function", "function": {
                                     "name": "virement", "arguments": json.dumps({"iban": ph})}}]}}]})


app = create_app(cfg, transport=httpx.MockTransport(upstream))
tc = TestClient(app)
check("health", tc.get("/health").json().get("ok") is True)
r = tc.post("/v1/chat/completions", json={
    "model": "mock", "messages": [{"role": "user", "content": f"Vire 500€ sur {IBAN}"}]})
check("aucune vraie valeur envoyée au fournisseur", not LEAKS, str(LEAKS))
data = r.json()
check("réponse démasquée (texte)", IBAN in data["choices"][0]["message"]["content"], str(data)[:200])
args = data["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
check("réponse démasquée (arguments d'outil)", IBAN in args, args)
check("header X-Kaley-Guard", r.headers.get("x-kaley-guard", "").startswith("masked="))

r2 = tc.post("/v1/chat/completions", json={
    "model": "mock", "stream": True,
    "messages": [{"role": "user", "content": f"Vire sur {IBAN}"}]})
check("stream SSE démasqué + [DONE]",
      "text/event-stream" in r2.headers["content-type"] and IBAN in r2.text and "data: [DONE]" in r2.text)

# fail-closed : masquage cassé → envoi BLOQUÉ
import kaley_guard.engine as engine_mod  # noqa: E402
_orig = engine_mod.GuardEngine.mask_messages
engine_mod.GuardEngine.mask_messages = lambda self, m: (_ for _ in ()).throw(RuntimeError("boom"))
app_fc = create_app(GuardConfig(), transport=httpx.MockTransport(upstream))
r3 = TestClient(app_fc).post("/v1/chat/completions", json={"model": "mock", "messages": [{"role": "user", "content": "x"}]})
check("fail-closed : masquage cassé → 502, rien ne part", r3.status_code == 502)
engine_mod.GuardEngine.mask_messages = _orig

# ---------- 9. adaptateur KaleyAI -------------------------------------------
print("— Adaptateur KaleyAI (kaley/guard.py)")
try:  # repo AUTONOME (public) ou venv nu : l'adaptateur KaleyAI peut être absent
    import kaley.config as _kc  # noqa: F401, E402
    _KALEY_OK = True
except Exception:  # noqa: BLE001
    _KALEY_OK = False
if not _KALEY_OK:
    print("  ⚠️  section adaptateur KaleyAI SAUTÉE (module kaley absent — repo autonome)")
    print(f"\n{'🎉' if KO == 0 else '💥'} STRESS KALEY_GUARD : {OK} OK, {KO} KO")
    sys.exit(1 if KO else 0)
from kaley.config import config as kcfg  # noqa: E402

assert str(kcfg.workspace) == os.environ["KALEY_WORKSPACE"], f"ISOLATION RATÉE : {kcfg.workspace}"
from kaley import guard  # noqa: E402

check("dormant par défaut", guard.level() == 0)
mk, mp = guard.mask_messages([{"role": "user", "content": IBAN}])
check("dormant = no-op", mk[0]["content"] == IBAN and mp == {})
guard.vault_add(MDP, "MDP banque", "MDP")
check("coffre actif même dormant (garde-fou sortant)", guard.contains_vault(f"le mdp est {MDP}") == ["MDP banque"])
guard.set_level(1)
mk, mp = guard.mask_messages([{"role": "user", "content": f"IBAN {IBAN} mdp {MDP}"}])
check("/guard on → masque", IBAN not in mk[0]["content"] and MDP not in mk[0]["content"] and mp)


class Res:
    text = ""
    tool_calls = None


res = Res()
res.text = "Ton IBAN est " + next(iter(mp))
res.tool_calls = [{"function": {"arguments": json.dumps({"v": next(iter(mp))})}}]
guard.unmask_result(res, mp)
check("unmask_result (texte + outils)", next(iter(mp.values())) in res.text
      and next(iter(mp.values())) in res.tool_calls[0]["function"]["arguments"])
guard.set_level(0)
check("retour dormant", not guard.enabled())

# ---------- bilan ------------------------------------------------------------
print(f"\n{'🎉' if KO == 0 else '💥'} STRESS KALEY_GUARD : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
