# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Tille — projet KaleyAI
# Conditions additionnelles (attribution, AGPL §7(b)) : voir NOTICE.
"""httpx brut + Kaley_Guard, y compris le STREAMING SSE (démasqué à la volée).

pip install httpx ; proxy lancé (python -m kaley_guard).
"""
import httpx

BASE = "http://127.0.0.1:8790/v1"
HEADERS = {"Authorization": "Bearer ta-cle-fournisseur"}
BODY = {
    "model": "mistralai/mistral-small-3.2-24b-instruct",
    "messages": [{"role": "user",
                  "content": "Réponds en citant mon IBAN FR14 2004 1010 0505 0001 3M02 606."}],
}

# --- appel simple -----------------------------------------------------------
r = httpx.post(f"{BASE}/chat/completions", json=BODY, headers=HEADERS, timeout=120)
print("protégé :", r.headers.get("x-kaley-guard"))          # ex. masked=1
print(r.json()["choices"][0]["message"]["content"])

# --- streaming SSE : les pseudonymes sont recollés ENTRE les chunks ---------
with httpx.stream("POST", f"{BASE}/chat/completions",
                  json={**BODY, "stream": True}, headers=HEADERS, timeout=120) as r:
    for line in r.iter_lines():
        if line.startswith("data: ") and line != "data: [DONE]":
            print(line, flush=True)
