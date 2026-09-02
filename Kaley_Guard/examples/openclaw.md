# OpenClaw (et tout agent OpenAI-compatible) derrière Kaley_Guard

Tout agent qui accepte un **fournisseur OpenAI-compatible personnalisé** peut
passer par Kaley_Guard : il suffit de pointer son `base_url` vers le proxy.

## Principe (identique partout)

1. Lance le proxy sur la machine de l'agent :
   ```bash
   export KG_UPSTREAM_URL="https://openrouter.ai/api/v1"
   python -m kaley_guard          # → http://127.0.0.1:8790/v1
   ```
2. Dans la config de l'agent, remplace l'URL du fournisseur par
   `http://127.0.0.1:8790/v1` (la clé API reste la tienne, relayée à l'amont).

## OpenClaw

Dans la configuration du modèle (fournisseur custom OpenAI-compatible) :

```json
{
  "models": {
    "custom-guarded": {
      "baseURL": "http://127.0.0.1:8790/v1",
      "apiKey": "ta-cle-openrouter",
      "model": "mistralai/mistral-small-3.2-24b-instruct"
    }
  }
}
```

*(La clé exacte de config peut varier selon la version d'OpenClaw — le principe
reste : son champ « URL de base OpenAI » → le proxy.)*

## Ce que ça donne

- Tout ce que l'agent envoie au LLM est **pseudonymisé localement** (IBAN,
  cartes, téléphones, emails, NIR…) avant de sortir de la machine.
- Les réponses reviennent **restituées** — l'agent ne voit aucune différence.
- Streaming SSE supporté (démasquage à la volée), embeddings masqués,
  transcription audio **locale** (`/v1/audio/transcriptions` ne relaie pas
  l'audio au cloud).
- Journal d'audit RGPD optionnel : `KG_AUDIT=on` (familles masquées et
  fournisseurs, jamais les valeurs).
