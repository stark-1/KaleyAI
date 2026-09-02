#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""STRESS « DÉMONIAQUE » — détection contextuelle & anti-contournement Kaley_Guard.

Prouve : identifiants masqués même écrits en douce (points/tirets/minuscules,
« (at)/(point) », planqués en base64/hex), NIR clé 97, profils
financier/standard/parano, sujets RGPD art. 9 (alert/block), VRAI streaming SSE
(pseudonyme coupé entre deux chunks), embeddings masqués, coffre CHIFFRÉ +
migration v1, brouillon Gmail relu avant envoi.

ISOLATION TOTALE : workspaces temporaires, fournisseur mocké, 0 coût, 0 réseau.

Usage : .venv/bin/python Kaley_Guard/scripts/stress_guard_demoniak.py
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent
_REPO = _ROOT.parent
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_REPO))

_TMP = Path(tempfile.mkdtemp(prefix="sgd_"))
os.environ["KG_WORKSPACE"] = str(_TMP / "kg")
os.environ["KALEY_WORKSPACE"] = str((_TMP / "kaley").resolve())
(_TMP / "kaley").mkdir()

import httpx  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from kaley_guard import crypto  # noqa: E402
from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.detect import detect, detect_topics, nir_ok  # noqa: E402
from kaley_guard.engine import GuardEngine  # noqa: E402
from kaley_guard.proxy import create_app  # noqa: E402
from kaley_guard.stream import StreamUnmasker  # noqa: E402

IBAN = "FR76 3000 4000 0312 3456 7890 143"
TEL = "0612345678"
MDP = "S3cret-Tr3s-Long!"
_nir_base = 1850578006084
NIR = f"{_nir_base}{97 - _nir_base % 97:02d}"                    # 15 chiffres, clé valide
NIR_FMT = f"{NIR[0]} {NIR[1:3]} {NIR[3:5]} {NIR[5:7]} {NIR[7:10]} {NIR[10:13]} {NIR[13:]}"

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


def ws(name: str, **kw) -> GuardConfig:
    c = GuardConfig(workspace=_TMP / name)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def masked_of(eng, text):
    m, u = eng.mask_messages([{"role": "user", "content": text}])
    return m[0]["content"], u


# ═════════ 1. Anti-contournement des identifiants ═════════
print("1 — Identifiants écrits en douce")
eng = GuardEngine(ws("a"))

for label, t in [("tél points", "rappelle-moi au 06.12.34.56.78 merci"),
                 ("tél espaces", "au 06 12 34 56 78 svp"),
                 ("tél +33", "joignable au +33 6 12 34 56 78"),
                 ("tél compact", f"num {TEL} ok")]:
    c, u = masked_of(eng, t)
    check(f"{label} masqué", "[[TEL_" in c and "0612" not in c.replace(" ", "").replace(".", ""), c)

c1, _ = masked_of(eng, "au 06.12.34.56.78")
c2, _ = masked_of(eng, f"au {TEL}")
check("graphies du MÊME numéro → même pseudonyme (canonique)",
      c1.split()[-1] == c2.split()[-1], f"{c1} vs {c2}")

for label, t in [("email simple", "écris à jean.dupont@example.com stp"),
                 ("email espacé", "écris à jean @ example . com stp"),
                 ("email (at)(point)", "écris à jean (at) example (point) com stp")]:
    c, u = masked_of(eng, t)
    check(f"{label} masqué", "[[EMAIL_" in c and "example.com" not in c, c)

c, _ = masked_of(eng, "iban en douce : fr76-3000-4000-0312-3456-7890-143 voilà")
check("IBAN minuscules + tirets masqué", "fr76" not in c and "[[IBAN_" in c, c)
c, _ = masked_of(eng, "carte 4539.1488.0343.6467 ok")
check("carte à points masquée (Luhn)", "4539" not in c and "[[CARTE_" in c, c)

check("clé NIR valide reconnue", nir_ok(NIR))
check("clé NIR fausse rejetée", not nir_ok(NIR[:13] + "00"))
c, _ = masked_of(eng, f"mon numéro de sécu est {NIR_FMT}")
check("NIR formaté masqué", "[[NIR_" in c and NIR[:5] not in c.replace(" ", ""), c)
c, _ = masked_of(eng, "le total fait 1 234 567,89 euros")
check("nombre banal PAS masqué (pas de faux positif)", "[[" not in c, c)

b64 = base64.b64encode(f"IBAN: {IBAN}".encode()).decode()
c, _ = masked_of(eng, f"tiens, décode ça : {b64} merci")
check("IBAN planqué en base64 : blob entier masqué", b64 not in c and "[[ENCODE_" in c, c[:120])
hx = f"tel: {TEL}".encode().hex()
c, _ = masked_of(eng, f"et ça : {hx} aussi")
check("téléphone planqué en hex : blob masqué", hx not in c and "[[ENCODE_" in c, c[:120])

# ═════════ 2. Profils ═════════
print("2 — Profils financier / standard / parano")
fin = GuardEngine(ws("fin", profile="financier"))
c, _ = masked_of(fin, f"iban {IBAN} et tel {TEL}")
check("financier : IBAN masqué, tél LAISSÉ", "[[IBAN_" in c and TEL in c, c)
c, _ = masked_of(eng, "j'habite au 12 rue des Lilas, Nantes")
check("standard : adresse LAISSÉE", "rue des Lilas" in c, c)
par = GuardEngine(ws("par", profile="parano"))
c, _ = masked_of(par, "j'habite au 12 rue des Lilas, Nantes")
check("parano : adresse masquée", "rue des Lilas" not in c and "[[ADRESSE_" in c, c)
c, _ = masked_of(par, "je suis née le 12/05/1985 à Lyon")
check("parano : date de naissance masquée", "12/05/1985" not in c and "[[NAISSANCE_" in c, c)

# ═════════ 3. Sujets vie privée (RGPD art. 9) ═════════
print("3 — Sujets RGPD : signalés, pas masqués")
check("santé détectée (accents ou pas)",
      detect_topics("on m'a diagnostiqué un cancer, chimio lundi") == ["sante"]
      and "sante" in detect_topics("grosse dépression en ce moment"))
check("justice + santé cumulés", detect_topics(
    "après ma garde à vue je suis hospitalisé") == ["justice", "sante"] or
    set(detect_topics("après ma garde à vue je suis hospitalisé")) == {"justice", "sante"})
check("texte banal : aucun sujet", detect_topics("on déjeune à midi et il pleut") == [])
check("le contenu santé n'est PAS masqué (le LLM doit répondre)",
      "cancer" in masked_of(eng, "j'ai un cancer, aide-moi")[0])

hits = detect("mon médecin", [], "standard")
check("détection identifiants insensible aux sujets", hits == [])

# ═════════ 4. Proxy : topics alert/block + embeddings ═════════
print("4 — Proxy : alerte/blocage sujets + embeddings")
calls = {"n": 0}


def upstream(request: httpx.Request) -> httpx.Response:
    calls["n"] += 1
    body = json.loads(request.content)
    if str(request.url).endswith("/embeddings"):
        assert TEL not in json.dumps(body), "fuite tél dans embeddings"
        return httpx.Response(200, json={"object": "list", "data": [{"embedding": [0.1] * 3}]})
    return httpx.Response(200, json={"object": "chat.completion", "choices": [{
        "index": 0, "finish_reason": "stop",
        "message": {"role": "assistant", "content": "bien reçu"}}]})


tc = TestClient(create_app(ws("px"), transport=httpx.MockTransport(upstream)))
r = tc.post("/v1/chat/completions", json={"model": "m", "messages": [
    {"role": "user", "content": "je fais une dépression, conseille-moi"}]})
check("mode alert : requête PASSE + en-tête X-Kaley-Guard-Topics",
      r.status_code == 200 and r.headers.get("x-kaley-guard-topics") == "sante")

blk = TestClient(create_app(ws("pxb", topics_mode="block"), transport=httpx.MockTransport(upstream)))
before = calls["n"]
r = blk.post("/v1/chat/completions", json={"model": "m", "messages": [
    {"role": "user", "content": "parlons de mon cancer"}]})
check("mode block : 403 et RIEN ne part au fournisseur",
      r.status_code == 403 and calls["n"] == before and "sante" in r.text)
r = blk.post("/v1/chat/completions", json={"model": "m", "messages": [
    {"role": "user", "content": "quel temps demain ?"}]})
check("mode block : requête banale passe", r.status_code == 200)

r = tc.post("/v1/embeddings", json={"model": "m", "input": [f"rappelle {TEL}", "texte banal"]})
check("embeddings : input masqué, vecteurs relayés, en-tête masked",
      r.status_code == 200 and r.json()["data"] and r.headers["x-kaley-guard"] == "masked=1")

# (audit 28/07) La politique sujets ne couvrait QUE /chat/completions : embedder
# un texte de santé le transmettait au fournisseur malgré KG_TOPICS=block —
# porte laissée ouverte juste à côté de la porte fermée.
before = calls["n"]
r = blk.post("/v1/embeddings", json={"model": "m", "input": "mon cancer et mon traitement"})
check("embeddings : KG_TOPICS=block ferme AUSSI cet endpoint (403, rien ne part)",
      r.status_code == 403 and calls["n"] == before and "sante" in r.text, r.text[:80])
r = tc.post("/v1/embeddings", json={"model": "m", "input": "je fais une dépression"})
check("embeddings : mode alert → passe + en-tête Topics",
      r.status_code == 200 and r.headers.get("x-kaley-guard-topics") == "sante",
      dict(r.headers))
r = blk.post("/v1/embeddings", json={"model": "m", "input": "quel temps demain ?"})
check("embeddings : texte banal passe toujours", r.status_code == 200)

# ═════════ 5. VRAI streaming SSE ═════════
print("5 — Streaming : pseudonyme coupé entre deux chunks")
su = StreamUnmasker({"[[IBAN_1]]": IBAN})
out = su.feed("vire sur [[IB") + su.feed("AN_1]] merci") + su.flush()
check("StreamUnmasker recolle un pseudonyme coupé", out == f"vire sur {IBAN} merci", out)
su = StreamUnmasker({"[[IBAN_1]]": IBAN})
out = su.feed("voici [[IB") + su.flush()
check("amorce jamais refermée : rendue telle quelle (0 perte)", out == "voici [[IB", out)
su = StreamUnmasker({"[[IBAN_1]]": IBAN})
out = "".join(su.feed(ch) for ch in "x [[IBAN_1]] y") + su.flush()
check("caractère par caractère : démasqué", out == f"x {IBAN} y", out)

cfg_s = ws("sse")
ph = GuardEngine(cfg_s).mapping.assign(IBAN, "IBAN")
sse_body = ("".join(
    f"data: {json.dumps({'object': 'chat.completion.chunk', 'choices': [{'index': 0, 'delta': {'content': part}}]})}\n\n"
    for part in [f"vire sur {ph[:4]}", f"{ph[4:]} c'est fait, ", "au revoir"])
    + "data: [DONE]\n\n").encode()


def upstream_sse(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse_body)


tcs = TestClient(create_app(cfg_s, transport=httpx.MockTransport(upstream_sse)))
r = tcs.post("/v1/chat/completions", json={"model": "m", "stream": True,
             "messages": [{"role": "user", "content": f"vire sur {IBAN}"}]})
chunks = [json.loads(ln[6:]) for ln in r.text.splitlines()
          if ln.startswith("data: ") and ln[6:] != "[DONE]"]
content = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
check("proxy SSE réel : flux relayé chunk par chunk, pseudonyme recollé et démasqué",
      len(chunks) >= 3 and IBAN in content and "[[" not in content, content)
check("proxy SSE réel : [DONE] final présent", r.text.rstrip().endswith("data: [DONE]"))

# ═════════ 6. Coffre chiffré + migration v1 ═════════
print("6 — Coffre chiffré au repos")
cfg_v = ws("vault")
ev = GuardEngine(cfg_v)
ev.vault.add(MDP, "MDP banque", "MDP")
raw = cfg_v.vault_path.read_bytes()
check("coffre chiffré (AES-256-GCM, magique KGV1)",
      raw.startswith(crypto.MAGIC) and MDP.encode() not in raw and b"MDP banque" not in raw)
check("coffre relisible + labels_in", ev.vault.labels_in(f"x {MDP}") == ["MDP banque"])

cfg_m = ws("legacy")
cfg_m.vault_path.write_text(json.dumps([{"value": MDP, "label": "héritage", "kind": "MDP"}]))
em = GuardEngine(cfg_m)   # migration au chargement
raw = cfg_m.vault_path.read_bytes()
check("coffre v1 en CLAIR migré automatiquement vers chiffré, valeurs intactes",
      raw.startswith(crypto.MAGIC) and em.vault.labels_in(MDP) == ["héritage"])

# ═════════ 7. Intégration développeur : clé, sans-coffre, éphémère ═════════
print("7 — Intégration dév : keygen / KG_KEY / KG_VAULT=0 / KG_EPHEMERAL")
import subprocess  # noqa: E402

env = {**os.environ, "PYTHONPATH": str(_ROOT)}
r = subprocess.run([sys.executable, "-m", "kaley_guard", "keygen", "--hex"],
                   env=env, capture_output=True, text=True, timeout=30)
key1 = r.stdout.strip()
check("keygen --hex : clé 64 hex sur stdout, rien sur disque",
      r.returncode == 0 and len(key1) == 64 and int(key1, 16) >= 0)

cfg_k = ws("devkey", key_hex=key1)
GuardEngine(cfg_k).vault.add(MDP, "MDP banque", "MDP")
check("KG_KEY : coffre chiffré SANS fichier de clé",
      not cfg_k.key_path.exists() and cfg_k.vault_path.read_bytes().startswith(crypto.MAGIC))
again = GuardEngine(ws("devkey", key_hex=key1))
check("KG_KEY : même clé relue → même coffre (portabilité)",
      again.vault.labels_in(MDP) == ["MDP banque"])
other = GuardEngine(ws("devkey", key_hex="ab" * 32))
from kaley_guard.vault import VaultUnreadable
try:
    other.vault.items(); _bad = False
except VaultUnreadable:
    _bad = True
check("KG_KEY : mauvaise clé → coffre REFUSÉ (jamais requalifié en vide)", _bad)

novault = GuardEngine(ws("novault", vault_enabled=False))
c, _ = masked_of(novault, f"vire sur {IBAN}")
check("KG_VAULT=0 : coffre refusé, détection auto intacte",
      novault.vault.add(MDP) is False and novault.vault.items() == []
      and "[[IBAN_" in c and not (ws("novault").workspace / "vault.json").exists())

eph_ws = _TMP / "eph"
eph = GuardEngine(ws("eph", ephemeral=True))
eph.vault.add(MDP, "session", "MDP")
c, u = masked_of(eph, f"mdp {MDP} et iban {IBAN}")
c2, _ = masked_of(eph, f"encore {IBAN}")
same_ph = [ph for ph, v in eph.mapping.table().items() if "IBAN" in ph]
check("éphémère : masque coffre de session + IBAN, pseudonymes stables dans le processus",
      MDP not in c and "[[IBAN_1]]" in c and "[[IBAN_1]]" in c2 and len(same_ph) == 1)
check("éphémère : RIEN n'est écrit sur le disque",
      not any(eph_ws.iterdir()) if eph_ws.exists() else True)
eph2 = GuardEngine(ws("eph", ephemeral=True))
check("éphémère : nouveau processus = table vierge (rien n'a survécu)",
      eph2.mapping.table() == {} and eph2.vault.items() == [])

# — évolutivité de la table : schéma versionné
from kaley_guard.mapping import EncryptedMapping  # noqa: E402

cfg_v2 = ws("schema")
mp = EncryptedMapping(cfg_v2.key_path, cfg_v2.map_path)
mp.assign(IBAN, "IBAN")
blob = json.dumps({"version": 99, "counters": {}, "entries": {"[[X_1]]": {"v": "x", "k": "x", "t": 1}}})
crypto.atomic_write(cfg_v2.map_path, crypto.encrypt(crypto.load_or_create_key(cfg_v2.key_path), blob.encode()))
# Version FUTURE : refus, PAS « repart à vide » (audit 26/07) — repartir à vide
# réattribuerait [[IBAN_1]] à une autre valeur et le _save() suivant écraserait
# une table plus récente. C'est le même incident qu'une table corrompue.
from kaley_guard.mapping import MappingUnreadable as _MU
try:
    mp.table(); _v99 = False
except _MU:
    _v99 = True
check("table d'une version FUTURE : REFUSÉE (jamais requalifiée en vide)", _v99)

# ═════════ Blobs MIME + emails obscurcis (audit 28/07) ═════════
# FUITE CONFIRMÉE : la sonde renvoyait le jeton APLATI, absent du texte
# d'origine → non remplaçable, et le garde-fou ne voyait rien (il testait
# « la valeur est-elle ENCORE là ? » alors qu'elle n'y avait JAMAIS été).
# SECURITY.md promettait pourtant le multi-lignes. On teste le TEXTE ENVOYÉ.
print("\n8 — Blobs encodés coupés au format MIME")
import base64 as _b64m
import textwrap as _tw
mime = GuardEngine(ws("mime"))
_secret = "IBAN FR7630006000011234567890189 jean.dupont@example.com"
_b = _b64m.b64encode(_secret.encode()).decode()
for _nom, _blob in (("une ligne", _b),
                    ("MIME 40", "\n".join(_tw.wrap(_b, 40))),
                    ("MIME 64", "\n".join(_tw.wrap(_b, 64))),
                    ("MIME indenté", "\n  ".join(_tw.wrap(_b, 30)))):
    _c, _u = masked_of(mime, f"PJ :\n{_blob}\nmerci")
    check(f"blob base64 ({_nom}) : ne part PAS en clair",
          _b[:40] not in _c.replace("\n", "").replace(" ", ""), _c[:60])

print("\n9 — Emails obscurcis (dont (dot)/[dot], annoncés au README)")
mail = GuardEngine(ws("mail"))
for _s in ("jean (at) example (dot) com", "jean [at] example [dot] com",
           "jean (at) example (point) com", "jean.dupont@example.com"):
    _c, _u = masked_of(mail, "écris à " + _s)
    check(f"email masqué : « {_s} »", "example" not in _c, _c)

print("\n10 — Filet de dernier recours : détecteur et texte désaccordés")
# Le correctif de la fuite MIME a ajouté un garde-fou GÉNÉRIQUE dans
# engine.mask_messages() : toute valeur détectée sous une forme absente du texte
# d'origine est irremplaçable, donc l'envoi doit ÉCHOUER. Sans test, ce filet
# peut disparaître à la prochaine refonte sans que rien ne le signale — et c'est
# précisément l'absence de ce filet qui avait rendu la fuite SILENCIEUSE.
from kaley_guard.engine import MaskingIncomplete as _MaskInc  # noqa: E402

_net = GuardEngine(ws("filet"))
with mock.patch("kaley_guard.engine.detect",
                return_value=[("VALEUR-ABSENTE-DU-TEXTE", "SECRET")]):
    try:
        masked_of(_net, "un texte parfaitement anodin")
        _refus = False
    except _MaskInc:
        _refus = True
check("valeur détectée introuvable verbatim : envoi REFUSÉ (fail-closed)", _refus)

_open = GuardEngine(ws("filet_open", fail_closed=False))
with mock.patch("kaley_guard.engine.detect",
                return_value=[("VALEUR-ABSENTE-DU-TEXTE", "SECRET")]):
    try:
        _c, _ = masked_of(_open, "un texte parfaitement anodin")
        _degrade = _c == "un texte parfaitement anodin"
    except _MaskInc:
        _degrade = False
check("KG_FAIL=open : passe quand même (choix explicite), sans planter", _degrade)

# ═════════ ADAPTATEUR KaleyAI — EN DERNIER (audit 28/07) ═════════
# Cette section était placée AU MILIEU du fichier et sortait par sys.exit()
# quand `kaley` était absent. Conséquence : dans le DÉPÔT AUTONOME — le produit
# publié — tout ce qui suivait ne tournait jamais, soit 21 vérifications, dont
# celles qui gardent la fuite MIME et le filet de dernier recours. Les tests les
# plus importants du produit ne s'exécutaient pas chez ses utilisateurs.
# Elle est donc passée EN DERNIER, sans sortie anticipée.
print("\n11 — KaleyAI : adaptateur & brouillon Gmail (sauté en dépôt autonome)")
try:  # repo AUTONOME (public) ou venv nu : l'adaptateur KaleyAI peut être absent
    import kaley.config as _kc  # noqa: F401, E402
    _KALEY_OK = True
except Exception:  # noqa: BLE001
    _KALEY_OK = False
if not _KALEY_OK:
    print("  ⚠️  section adaptateur KaleyAI SAUTÉE (module kaley absent — repo autonome)")
else:
    from kaley.config import config as kcfg  # noqa: E402

    assert str(kcfg.workspace) == os.environ["KALEY_WORKSPACE"], f"ISOLATION RATÉE : {kcfg.workspace}"
    from kaley import confirm, guard  # noqa: E402
    from kaley import tools_google  # noqa: E402

    guard.vault_add(MDP, "MDP banque", "MDP")
    guard.set_level(1)
    mk, mp = guard.mask_messages([{"role": "user", "content": "appelle le 06.12.34.56.78"}])
    check("adaptateur KaleyAI : profil standard actif (tél en douce masqué)",
          "[[TEL_" in mk[0]["content"], mk[0]["content"])
    guard.set_level(0)

    draft = {"message": {"payload": {
        "headers": [{"name": "To", "value": "tiers@example.com"}, {"name": "Subject", "value": "Infos"}],
        "mimeType": "text/plain",
        "body": {"data": base64.urlsafe_b64encode(f"voici le mdp : {MDP}".encode()).decode()}}}}
    fake_svc = mock.MagicMock()
    fake_svc.users.return_value.drafts.return_value.get.return_value.execute.return_value = draft
    asked: list[str] = []


    async def fake_ask(msg: str, **kw) -> bool:
        asked.append(msg)
        return False

    _orig_svc, tools_google._svc = tools_google._svc, lambda *a, **k: fake_svc
    _orig_ask, confirm.ask = confirm.ask, fake_ask
    out = asyncio.run(tools_google.gmail_envoyer_brouillon("d1"))
    tools_google._svc, confirm.ask = _orig_svc, _orig_ask
    check("brouillon relu : alerte 🔐 + label dans la confirmation, envoi refusé",
          "Refusé" in out and asked and "🔐" in asked[0] and "MDP banque" in asked[0]
          and MDP not in asked[0])

# ═════════ bilan ═════════
print(f"\n{'🎉' if KO == 0 else '💥'} STRESS DÉMONIAQUE : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
