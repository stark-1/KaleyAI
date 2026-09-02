# Integration examples — Kaley Guard

> **EN**: Kaley Guard is an OpenAI-compatible proxy — integration is ONE line
> (change the base URL). Snippets below are commented in French; the code
> itself is self-explanatory. See [README.md](../README.md) for English docs.


Kaley_Guard est un **proxy OpenAI-compatible** : tout client qui sait parler à
l'API OpenAI sait lui parler. L'intégration tient en UNE ligne — changer
l'URL de base.

Démarrer le proxy (terminal 1) :

```bash
export KG_UPSTREAM_URL="https://openrouter.ai/api/v1"   # ton fournisseur habituel
python -m kaley_guard                                    # → http://127.0.0.1:8790/v1
```

Puis, au choix :

| Fichier | Client | La ligne qui change |
|---|---|---|
| `openai_sdk.py` | SDK OpenAI officiel | `base_url="http://127.0.0.1:8790/v1"` |
| `langchain_chat.py` | LangChain | `openai_api_base="http://127.0.0.1:8790/v1"` |
| `httpx_stream.py` | httpx brut (+ streaming SSE) | l'URL du POST |
| `curl.sh` | curl | l'URL du POST |
| `openclaw.md` | OpenClaw / autres agents | l'URL du fournisseur dans leur config |

Dans tous les cas : tes données sensibles (IBAN, cartes, téléphones, emails,
NIR…) sont **pseudonymisées avant** de partir au cloud, et **restituées** dans
la réponse. L'en-tête `X-Kaley-Guard: masked=N` te dit ce qui a été protégé.
