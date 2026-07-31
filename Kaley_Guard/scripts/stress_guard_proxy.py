# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress PROXY — intégration bout-en-bout (E1-E4).

Vérifie, via un fournisseur MOCKÉ (rien ne part sur Internet) :
- masquage texte de bout en bout (déjà couvert ailleurs, sanity ici) ;
- E1 images : une image avec IBAN est CAVIARDÉE avant d'atteindre l'amont ;
- E1 block : KG_IMAGE=block refuse une image sensible (403) ;
- E2 audio : transcription LOCALE, l'amont n'est JAMAIS appelé ;
- E4 failover : 1er fournisseur en panne → bascule sur le 2e.
Les vérifs image/audio se SAUTENT si OCR/STT absents (dégradation propre).
"""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile

os.environ["KG_WORKSPACE"] = tempfile.mkdtemp(prefix="kg_proxy_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from kaley_guard import ocr, stt  # noqa: E402
from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.proxy import create_app  # noqa: E402

OK = KO = 0


def ck(name, cond, detail=""):
    global OK, KO
    OK, KO = OK + bool(cond), KO + (not cond)
    print(f"  {'✅' if cond else '❌'} {name}  {'' if cond else detail}")


IBAN = "FR14 2004 1010 0505 0001 3M02 606"


def ok_upstream(captured):
    def h(request):
        captured.append(json.loads(request.content) if request.content else {})
        return httpx.Response(200, json={"id": "x", "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "vu"}}]})
    return h


print("── E0 : masquage texte de bout en bout ──")
cap = []
app = create_app(GuardConfig(), transport=httpx.MockTransport(ok_upstream(cap)))
c = TestClient(app)
r = c.post("/v1/chat/completions", json={"model": "x", "messages": [
    {"role": "user", "content": f"vire sur {IBAN}"}]})
ck("réponse 200", r.status_code == 200)
sent = json.dumps(cap[-1]) if cap else ""
ck("l'amont ne voit PAS l'IBAN (masqué)", "0505 0001" not in sent and "[[IBAN_1]]" in sent, sent[:80])

print("\n── E1 : image caviardée avant l'amont ──")
if ocr.available():
    from PIL import Image, ImageDraw, ImageFont
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 30)
    except Exception:  # noqa: BLE001
        f = ImageFont.load_default()
    img = Image.new("RGB", (1000, 100), "white")
    ImageDraw.Draw(img).text((20, 25), "IBAN " + IBAN, fill="black", font=f)
    b = io.BytesIO(); img.save(b, format="PNG")
    durl = "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
    cap = []
    app = create_app(GuardConfig(), transport=httpx.MockTransport(ok_upstream(cap)))
    c = TestClient(app)
    r = c.post("/v1/chat/completions", json={"model": "x", "messages": [{"role": "user", "content": [
        {"type": "text", "text": "analyse"}, {"type": "image_url", "image_url": {"url": durl}}]}]})
    ck("réponse 200 + en-tête images-redacted", r.status_code == 200 and "redacted" in r.headers.get("x-kaley-guard", ""))
    sent_url = ""
    for p in cap[-1]["messages"][0]["content"]:
        if p.get("type") == "image_url":
            sent_url = p["image_url"]["url"]
    after = ocr.extract_text(base64.b64decode(sent_url.split(",", 1)[1]))
    ck("l'IBAN a disparu de l'image envoyée", "0505" not in after and "2004" not in after, after[:40])

    print("\n── E1 : KG_IMAGE=block refuse une image sensible ──")
    os.environ["KG_IMAGE"] = "block"
    app = create_app(GuardConfig(), transport=httpx.MockTransport(ok_upstream([])))
    c = TestClient(app)
    r = c.post("/v1/chat/completions", json={"model": "x", "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": durl}}]}]})
    ck("image sensible bloquée (403)", r.status_code == 403, r.text[:60])
    os.environ["KG_IMAGE"] = "redact"
else:
    print("  ⚠️ OCR absent — vérifs image sautées (dégradation propre)")

print("\n── E2 : audio transcrit EN LOCAL (amont jamais appelé) ──")
if stt.available() and __import__("shutil").which("espeak-ng"):
    os.environ["KG_STT_MODEL"] = "base"
    hits = {"n": 0}

    def audio_up(request):
        hits["n"] += 1
        return httpx.Response(200, json={"text": "NE DOIT PAS ARRIVER"})
    app = create_app(GuardConfig(), transport=httpx.MockTransport(audio_up))
    c = TestClient(app)
    wav = tempfile.mktemp(suffix=".wav")
    subprocess.run(["espeak-ng", "-v", "fr", "-w", wav, "test local"], capture_output=True)
    with open(wav, "rb") as fp:
        r = c.post("/v1/audio/transcriptions", files={"file": ("t.wav", fp, "audio/wav")})
    ck("200 + en-tête stt=local", r.status_code == 200 and r.headers.get("x-kaley-guard") == "stt=local")
    ck("amont JAMAIS appelé (audio non envoyé)", hits["n"] == 0)
    os.unlink(wav)
else:
    print("  ⚠️ STT/espeak absents — vérif audio sautée (dégradation propre)")

print("\n── E4 : cascade souveraine + failover ──")
os.environ["KG_SOVEREIGN"] = "mistral,scaleway"
seen = []

def failing(request):
    host = request.url.host
    seen.append(host)
    if "mistral" in host:
        return httpx.Response(503, json={"error": "down"})
    return httpx.Response(200, json={"id": "x", "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "scaleway"}}]})
app = create_app(GuardConfig(), transport=httpx.MockTransport(failing))
c = TestClient(app)
r = c.post("/v1/chat/completions", json={"model": "x", "messages": [{"role": "user", "content": "hi"}]})
ck("failover : Mistral 503 → Scaleway 200", r.status_code == 200 and any("scaleway" in h for h in seen))
ck("ordre respecté (Mistral d'abord)", seen and "mistral" in seen[0])
del os.environ["KG_SOVEREIGN"]

print(f"\n{'🎉' if not KO else '💥'} STRESS PROXY : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
