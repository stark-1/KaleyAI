# Benchmarks — Kaley_Guard

> ⚠️ **À lire avec prudence.** Ces chiffres viennent d'**une** machine, d'**une**
> version, d'**un** jeu de messages : ce sont des ordres de grandeur, pas des
> garanties. Vos résultats varieront selon le CPU, la charge et vos données.
> La seule mesure qui compte est la vôtre — elle tient en une commande.

Des chiffres **mesurés, pas promis**. Tout sort de `scripts/bench_guard.py`
(zéro réseau, reproductible chez toi en une commande) :

```bash
python scripts/bench_guard.py
```

## Latences mesurées

Machine de référence : **petite VM 4 vCPU sans GPU** — volontairement
modeste : tes chiffres seront probablement meilleurs. Médiane sur 200 itérations
(p95 entre parenthèses). Mesuré le 2026-07-21 (v0.4 ; inchangé en v0.5 — le tampon LLM est opt-in, hors du chemin par défaut).

| Opération | Latence |
|---|---|
| **Masquage règles** — message court (~230 o, 5 données sensibles) | **0,9 ms** (p95 0,9) |
| Masquage règles — 2 Ko | 2,7 ms (p95 2,8) |
| Masquage règles — 10 Ko | 10,6 ms (p95 10,8) |
| **Démasquage** — réponse type | **0,1 ms** (p95 0,1) |
| NER français (spaCy `fr_core_news_md`, optionnel) — message court | 7,2 ms (p95 7,9) |
| OCR local (Tesseract, optionnel) — image 1400×300 | ~344 ms (p95 418) |
| STT local (faster-whisper `small`, optionnel) — phrase ~3 s | ~27 s sur ce CPU¹ |

¹ Le STT est le seul poste coûteux sans GPU — c'est le prix de « l'audio ne quitte
jamais la machine ». Sur un CPU desktop moderne, comptez 3-8× plus rapide ; avec
GPU (`KG_STT_DEVICE=cuda`), quasi temps réel.

**Lecture** : le cœur du produit (masquage + démasquage par règles) coûte **moins
d'une milliseconde** sur un message normal — invisible devant les 500-3000 ms d'un
appel LLM. Le pare-feu ne se paie pas.

## Ce qui est détecté (et résiste au contournement)

| Famille | Validation | Anti-contournement |
|---|---|---|
| IBAN | mod-97 + longueur par pays (35 pays) | séparateurs/casse quelconques |
| Cartes bancaires | Luhn | espaces, points, tirets |
| Téléphones FR + intl. | formats | `06.12.34.56.78` = `0612345678` = même pseudonyme |
| Emails | syntaxe | même écrits « jean (at) exemple (point) com » |
| NIR (sécu FR) | clé 97 | séparateurs |
| Blobs base64/hex | décodés puis re-sondés | un IBAN encodé en base64 est vu |
| Personnes/lieux/orgs | NER français (optionnel) | — |
| Sujets RGPD art. 9 (santé, opinions…) | lexical | signalés ou bloqués, jamais masqués |

Profils : `KG_PROFILE=financier | standard | parano` (parano : + adresses FR,
dates de naissance).

## Fiabilité (suites de stress)

**220 vérifications automatisées, 0 échec** (v0.5.2, mesuré le 2026-07-28). Dans ce dépôt autonome, les sections liées à l'adaptateur KaleyAI se sautent proprement : **202 vérifications s'exécutent ici** (extras `[all]` installés), 0 échec :

| Suite | Vérifs |
|---|---|
| Cœur (masquage, coffre, table chiffrée) | 33 |
| Full (bout-en-bout, streaming SSE) | 44 |
| Démoniaque (contournements volontaires) | 61 |
| NER / OCR / STT | 24 / 11 / 7 |
| Proxy (E1-E4, failover) | 9 |
| Audit RGPD (zéro fuite dans le journal) | 16 |
| Tampon LLM local (Palier 3, anti-hallucination + durcissements) | 15 |

```bash
for s in scripts/stress_guard*.py; do python "$s"; done
```

## Empreinte

- Cœur (règles) : **aucune dépendance lourde** — stdlib + cryptography.
- Extras opt-in : `[ner]` ~50 Mo (spaCy + modèle), `[ocr]` Tesseract système,
  `[stt]` ~500 Mo RAM en transcription (modèle `small` int8).
- Table + coffre chiffrés AES-256-GCM ; mode `KG_EPHEMERAL=1` = zéro écriture disque.
