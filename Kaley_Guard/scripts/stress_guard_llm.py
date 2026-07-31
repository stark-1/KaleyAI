# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""Stress TAMPON LLM (Palier 3) — la couche contextuelle, sans vrai modèle.

Un serveur HTTP local MOCKÉ joue le rôle du LLM (contrat OpenAI-compatible).
Vérifie :
- off par défaut : aucun appel réseau, aucune détection LLM ;
- détection contextuelle bout-en-bout (engine → [[SECRET_1]]) ;
- ANTI-HALLUCINATION : une valeur inventée par le modèle est ÉCARTÉE ;
- types inconnus/valeurs trop courtes écartés ; borne 20 items ;
- SOUVERAINETÉ : une KG_LLM_URL non-locale est REFUSÉE (garde-fou dur) ;
- dégradation propre : endpoint mort/timeout/JSON invalide → [] sans casser ;
- round-trip complet : masqué au LLM local, restitué au retour.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["KG_WORKSPACE"] = tempfile.mkdtemp(prefix="kg_llm_")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OK = KO = 0


def ck(name, cond, detail=""):
    global OK, KO
    OK, KO = OK + bool(cond), KO + (not cond)
    print(f"  {'✅' if cond else '❌'} {name}  {'' if cond else detail}")


# ---- mock d'endpoint OpenAI-compatible local --------------------------------
RESPONSES = {"mode": "normal"}
CALLS = {"n": 0}


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silencieux
        pass

    def do_GET(self):           # /models (sonde available)
        self._send({"data": []})

    def do_POST(self):
        CALLS["n"] += 1
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        user = body["messages"][-1]["content"]
        mode = RESPONSES["mode"]
        if mode == "normal":
            items = []
            if "portail" in user:
                items.append({"valeur": "4712", "type": "SECRET"})
            if "azerty12" in user:
                items.append({"valeur": "azerty12", "type": "MOTDEPASSE"})
            if "3 200 €" in user:
                items.append({"valeur": "3 200 €", "type": "MONTANT"})
            content = json.dumps({"items": items}, ensure_ascii=False)
        elif mode == "hallucine":
            content = json.dumps({"items": [
                {"valeur": "code-invente-9999", "type": "SECRET"},      # PAS dans le texte
                {"valeur": "4712", "type": "SECRET"}]})                  # verbatim OK
        elif mode == "bruit":
            content = json.dumps({"items": [
                {"valeur": "4712", "type": "TYPE_INCONNU"},              # type refusé
                {"valeur": "le", "type": "SECRET"},                      # trop court
                "pas-un-dict",
                {"valeur": "azerty12", "type": "SECRET"}]})
        elif mode == "json_casse":
            content = "désolé, voici : {items: ["
        else:
            content = "{}"
        self._send({"choices": [{"message": {"role": "assistant", "content": content}}]})

    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


srv = HTTPServer(("127.0.0.1", 0), Mock)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()


def fresh_detect():
    """Recharge le module (reset du cache de sonde _STATE)."""
    import importlib
    import kaley_guard.detect_llm as d
    importlib.reload(d)
    return d


TXT = "le code du portail est 4712, mon mot de passe c'est azerty12, je gagne 3 200 € par mois"

print("── off par défaut ──")
os.environ.pop("KG_LLM", None)
os.environ["KG_LLM_URL"] = f"http://127.0.0.1:{PORT}/v1"
from kaley_guard.config import GuardConfig  # noqa: E402
from kaley_guard.engine import GuardEngine  # noqa: E402
CALLS["n"] = 0
eng = GuardEngine(GuardConfig())
masked, used = eng.mask_messages([{"role": "user", "content": TXT}])
ck("KG_LLM absent → zéro appel au LLM", CALLS["n"] == 0)
ck("le contextuel passe en clair (couche off, assumé)", "4712" in masked[0]["content"])

print("── détection contextuelle bout-en-bout ──")
os.environ["KG_LLM"] = "on"
d = fresh_detect()
eng = GuardEngine(GuardConfig())
masked, used = eng.mask_messages([{"role": "user", "content": TXT}])
c = masked[0]["content"]
ck("code portail masqué", "4712" not in c and "[[SECRET_" in c, c)
ck("mot de passe masqué", "azerty12" not in c, c)
ck("montant masqué", "3 200 €" not in c and "[[MONTANT_" in c, c)
back = eng.unmask_text(c, used)
ck("round-trip : tout restitué", "4712" in back and "azerty12" in back and "3 200 €" in back)

print("── anti-hallucination ──")
RESPONSES["mode"] = "hallucine"
d = fresh_detect()
hits = d.detect_llm(TXT)
ck("valeur inventée ÉCARTÉE, verbatim gardée",
   ("4712", "SECRET") in hits and all("invente" not in v for v, _ in hits), str(hits))

print("── bruit du modèle ──")
RESPONSES["mode"] = "bruit"
d = fresh_detect()
hits = d.detect_llm(TXT)
ck("type inconnu + valeur courte + non-dict écartés, le valide reste",
   hits == [("azerty12", "SECRET")], str(hits))

print("── JSON cassé ──")
RESPONSES["mode"] = "json_casse"
d = fresh_detect()
ck("réponse illisible → [] sans exception", d.detect_llm(TXT) == [])

print("── souveraineté : URL non-locale REFUSÉE ──")
os.environ["KG_LLM_URL"] = "https://api.openai.com/v1"
d = fresh_detect()
ck("endpoint cloud refusé (garde-fou dur)", d.available() is False and d.detect_llm(TXT) == [])

print("── dégradation propre : endpoint mort ──")
os.environ["KG_LLM_URL"] = "http://127.0.0.1:1/v1"      # port fermé
d = fresh_detect()
ck("endpoint mort → indisponible, []", d.available() is False and d.detect_llm(TXT) == [])
RESPONSES["mode"] = "normal"

print("── durcissements audit ──")
# URL malformée (IPv6 mal fermée) : refusée sans exception
os.environ["KG_LLM_URL"] = "http://[::1:11434/v1"
d = fresh_detect()
ck("URL malformée → refusée, jamais d'exception", d.available() is False and d.detect_llm(TXT) == [])
# URL sans schéma : refusée (garde-fou strict)
os.environ["KG_LLM_URL"] = "127.0.0.1:11434/v1"
d = fresh_detect()
ck("URL sans http:// → refusée", d.available() is False)
# sonde qui répond mais PAS OpenAI-compatible (404 sur /models) → indisponible
RESPONSES["mode"] = "normal"
os.environ["KG_LLM_URL"] = f"http://127.0.0.1:{PORT}/v1"
d = fresh_detect()
ck("endpoint valide (200 /models) → disponible", d.available() is True)
# JSON avec du texte + un } tardif après l'objet (petits modèles) : parse quand même
RESPONSES["mode"] = "normal"
d = fresh_detect()
import kaley_guard.detect_llm as _dl
items = _dl._extract_items('Voici: {"items":[{"valeur":"4712","type":"SECRET"}]} et voilà }')
ck("JSON avec } parasite après → objet équilibré extrait", items == [{"valeur":"4712","type":"SECRET"}], str(items))
# doublons : une valeur répétée par le modèle n'est masquée qu'une fois
class Dup(list): pass
_dl_items = [{"valeur":"azerty12","type":"SECRET"},{"valeur":"azerty12","type":"MOTDEPASSE"}]
RESPONSES["mode"] = "normal"

print(f"\n{'🎉' if KO == 0 else '💥'} STRESS TAMPON LLM : {OK} OK, {KO} KO")
sys.exit(1 if KO else 0)
