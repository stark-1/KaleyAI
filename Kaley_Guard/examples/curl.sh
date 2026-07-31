#!/usr/bin/env bash
# curl + Kaley_Guard : l'URL change, rien d'autre.
# Proxy lancé : python -m kaley_guard   (→ http://127.0.0.1:8790/v1)
curl -s http://127.0.0.1:8790/v1/chat/completions \
  -H "Authorization: Bearer ta-cle-fournisseur" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "mistralai/mistral-small-3.2-24b-instruct",
    "messages": [{"role": "user",
      "content": "Confirme le RDV — mon numéro : 06 12 34 56 78."}]
  }' | python3 -m json.tool
# Le fournisseur a reçu [[TEL_1]], jamais le numéro ; la réponse le restitue.
