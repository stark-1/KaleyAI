# Kaley Guard

> **Le pare-feu de confidentialité local, souverain et français pour l'IA.**
> Les identifiants structurés (IBAN, cartes, téléphones, emails, NIR) sont **pseudonymisés avant le cloud** et **restitués en local** — ton IA reste pleinement fonctionnelle.

![Démo : ce que tu tapes vs ce que le fournisseur reçoit](docs/demo.gif)

🇬🇧 [English version →](README.md)

> ### ⚠️ Statut : PREUVE DE CONCEPT (v0.5.2)
>
> Kaley Guard est une **démonstration fonctionnelle**, pas un produit de sécurité
> certifié. Le code tourne, il est testé (220 vérifications), et il fait ce que
> décrit ce README — mais **aucune garantie n'est donnée**, ni juridique
> (AGPL-3.0, « sans garantie d'aucune sorte ») ni technique.
>
> **Ce qu'il fait** : il élève fortement le coût d'une fuite de données
> structurées vers un LLM cloud. **Ce qu'il n'est pas** : une barrière
> infranchissable. Un attaquant motivé ayant accès à ta machine, ou une donnée
> sensible sans forme reconnaissable, restent hors de portée. Les limites
> connues sont listées dans [`SECURITY.md`](SECURITY.md) — elles sont
> documentées, pas cachées.
>
> Audite-le avant de t'en servir sur des données réelles. Les signalements de
> failles sont bienvenus (voir SECURITY.md).

> **Texte et images ne sont pas égaux.** Dès lors que le pare-feu est actif, le
> masquage du texte l'est toujours.
> Les images ne sont screenées (OCR local → caviardage ou refus) que si l'extra
> `[ocr]` est installé ; **sans lui, une image part telle quelle au cloud**, et
> les stats le disent (`ocr: false`) plutôt que de prétendre l'inverse.
> L'audio, de même, requiert `[stt]`.


Le cerveau d'une IA moderne (le LLM) est dans le cloud : **tout ce qu'on lui envoie part
chez un tiers**. Kaley Guard s'insère entre ton application et le cloud : il **pseudonymise**
les données sensibles à l'aller, garde la table de correspondance **chiffrée en local**
(AES-256-GCM, clé locale), et **restitue** les vraies valeurs au retour — *comme si de rien
n'était*. Le LLM raisonne sur `[[IBAN_1]]` ; vos actions utilisent les vraies valeurs.

**Statut : Paliers 1-2-3 COMPLETS (v0.5.2)** — texte (règles anti-contournement + **NER
français**), **images caviardées dans le flux** (OCR local), **voix transcrite en local**
(`/v1/audio/transcriptions`), **cascade souveraine + failover** (Mistral→Scaleway…),
**tampon LLM local** (PII contextuelle, `KG_LLM=on`), proxy OpenAI-compatible
(chat/embeddings/streaming/audio). **202 tests dans ce repo (220 au total¹).** Tout ce qui
est « optionnel » **dégrade proprement** (absent = le cœur tourne quand même).

```bash
# depuis le dépôt cloné (la voie officielle — pas de dépôt central tiers) :
./.venv/bin/pip install -e .            # cœur (texte, règles, proxy, chiffrement)
./.venv/bin/pip install -e ".[ner]"     # + détection intelligente noms/lieux/orgs (spaCy FR)
./.venv/bin/pip install -e ".[ocr]"     # + protection des images (Tesseract côté système)
./.venv/bin/pip install -e ".[stt]"     # + protection de la voix (faster-whisper)
./.venv/bin/pip install -e ".[all]"     # tout
```

## Deux façons de l'utiliser

### 1. Proxy local (zéro modification de votre app)

```bash
python -m kaley_guard        # démarre le proxy SUR TA MACHINE
# 127.0.0.1:8790 = adresse LOCALE (pas un site web) : seul TON ordinateur y accède
```

Pointez n'importe quel client OpenAI-compatible dessus :

```python
client = OpenAI(base_url="http://127.0.0.1:8790/v1", api_key="sk-…")  # clé relayée au fournisseur
```

Kaley_Guard masque → transmet au vrai fournisseur → démasque → répond.

### 2. Bibliothèque (intégration dans un programme Python)

```python
from kaley_guard import GuardConfig, GuardEngine

engine = GuardEngine(GuardConfig())
masked, used = engine.mask_messages(messages)   # avant l'appel cloud
…                                               # appel LLM avec `masked`
text = engine.unmask_text(reponse, used)        # retour en local
```

## Configuration (variables `KG_*`)

| Variable | Défaut | Rôle |
|---|---|---|
| `KG_UPSTREAM_URL` | `https://openrouter.ai/api/v1` | Fournisseur relayé (tout endpoint OpenAI-compatible) |
| `KG_SOVEREIGN` | *(vide)* | Preset souverain, **plusieurs = failover** : `mistral` · `mistral,scaleway` · une URL. Clé par fournisseur : `KG_UPSTREAM_KEY_<NOM>` |
| `KG_IMAGE` | `redact` | Images (`image_url`) : `redact` (caviarde) · `block` (refuse) · `off`. Nécessite `[ocr]` |
| `KG_LLM` | `off` | Palier 3 : tampon LLM LOCAL (PII contextuelle — codes, secrets dictés, montants). `KG_LLM_URL` (déf. Ollama localhost), `KG_LLM_MODEL`, `KG_LLM_TIMEOUT`. Localhost UNIQUEMENT. |
| `KG_NER` | `off` | Détection intelligente noms/lieux/orgs : `off` · `auto` (si spaCy dispo) · `on`. Optionnel |
| `KG_NER_MODEL` | `fr_core_news_md` | Modèle spaCy FR (`_sm` plus léger, moins précis) |
| `KG_OCR_LANG` | `fra+eng` | Langues Tesseract pour l'OCR d'images |
| `KG_STT_MODEL` | `small` | Modèle whisper local pour la voix (`base`/`tiny` plus légers) |
| `KG_UPSTREAM_KEY` | *(vide)* | Si définie, remplace la clé du client ; sinon l'`Authorization` du client est relayée |
| `KG_HOST` / `KG_PORT` | `127.0.0.1` / `8790` | Écoute locale uniquement par défaut |
| `KG_WORKSPACE` | `Kaley_Guard/workspace` | Coffre chiffré, clé AES, table chiffrée (jamais commités) |
| `KG_ENABLED` | `1` | `0` = relais pur sans masquage |
| `KG_FAIL` | `closed` | `closed` = masquage cassé ⇒ envoi BLOQUÉ ; `open` = laisse passer |
| `KG_PROFILE` | `standard` | `financier` (coffre+IBAN/cartes) · `standard` (+tél/email/n° sécu/base64) · `parano` (+adresses/dates de naissance) |
| `KG_TOPICS` | `alert` | Sujets vie privée (RGPD art. 9) : `off` · `alert` (en-tête `X-Kaley-Guard-Topics`) · `block` (refus 403) |
| `KG_TTL_DAYS` | `0` | Purge des correspondances plus vieilles que N jours (0 = jamais) |
| `KG_KEY` | *(vide)* | Clé AES fournie par VOUS (64 hex) — prime sur le fichier ; idéal gestionnaire de secrets |
| `KG_VAULT` | `1` | `0` = pas de coffre du tout (détection automatique seule) |
| `KG_EPHEMERAL` | `0` | `1` = TOUT en RAM (table + coffre de session) — **rien n'est écrit sur le disque** |

Service systemd prêt à l'emploi : `deploy/kaley-guard.service`. Installation en
bibliothèque : `pip install .` (commande `kaley-guard`).

## Intégrer à votre programme : la clé et l'état, c'est vous qui choisissez

```bash
kaley-guard keygen          # génère la clé locale (workspace/guard.key) — refuse d'écraser
kaley-guard keygen --hex    # imprime une clé neuve pour KG_KEY (rien sur disque)
kaley-guard rekey           # tourne la clé AES (re-chiffre coffre + table, sauvegarde l'ancienne)

kaley-guard vault add "FR76…" --label "IBAN perso" --kind IBAN   # protéger une valeur
kaley-guard vault list                                            # sans révéler les valeurs
kaley-guard vault rm "IBAN perso"                                 # retirer
```

**Endpoints du proxy** (`http://127.0.0.1:8790`) :
`GET /health` · `GET /v1/models` · `POST /v1/chat/completions` (texte + **images caviardées**,
streaming) · `POST /v1/embeddings` · `POST /v1/audio/transcriptions` (**transcription 100 %
locale** avec l'extra `[stt]` — sinon, en `KG_FAIL=open`, l'audio est relayé au fournisseur).

Trois modes d'intégration, du plus complet au plus léger :

| Mode | Réglage | Ce qui est stocké localement |
|---|---|---|
| **Complet** (défaut) | — | coffre + table chiffrés (AES-256-GCM), clé fichier ou `KG_KEY` |
| **Sans coffre** | `KG_VAULT=0` | table chiffrée seule — détection automatique uniquement |
| **Éphémère** | `KG_EPHEMERAL=1` | **rien** — table et coffre de session en RAM, perdus à l'arrêt |

La clé ne quitte jamais votre machine. Avec `KG_KEY`, elle vit où VOUS le
décidez (gestionnaire de secrets, env chiffrée…) — la même clé relue ailleurs
rouvre le même coffre/la même table (portabilité). Clé perdue = coffre et table
illisibles, par construction.

## Ce qui est protégé

- **Le coffre** : valeurs que vous déclarez sensibles (IBAN, mots de passe, codes…) —
  **chiffré au repos** (AES-256-GCM, `workspace/vault.json`, chmod 600). Un coffre v1
  en clair est migré automatiquement.
- **Détection automatique, anti-contournement** : IBAN, cartes (Luhn), téléphones FR et
  internationaux, emails, n° de sécurité sociale FR (clé 97) — même écrits en douce :
  `06.12.34.56.78`, iban en minuscules avec tirets, « jean (at) example (point) com »,
  ou **planqués dans un blob base64/hex** (sondé, décodé, et masqué en bloc).
  Profil `parano` : + adresses postales FR, dates de naissance.
- **Sujets de vie privée** (santé, orientation, religion, politique, justice — RGPD
  art. 9) : PAS masqués (le LLM en a besoin pour répondre) mais **signalés**
  (`X-Kaley-Guard-Topics`) ou **bloqués** (`KG_TOPICS=block`) — pendant que le masquage
  des identifiants STRUCTURÉS **réduit** le lien (pour les NOMS, active `[ner]`).
- Contenus **texte**, y compris les parts textuelles des messages multimodaux, le
  champ `input` des **embeddings**, et les **flux SSE** (`stream: true`) démasqués à
  la volée sans jamais couper un pseudonyme.
- **Entités (NER français, optionnel)** : personnes, lieux, organisations — la couche
  « intelligente » que les règles ne peuvent pas voir (« Marc Dupont », « Renault »).
  Découpage soigné : le verbe en tête de phrase (« Rappelle… ») n'est jamais masqué,
  la phrase reste intacte. *Best-effort* (rate parfois un prénom isolé → coffre pour la garantie).
- **Images (OCR local, optionnel)** : Tesseract extrait le texte d'une photo (RIB, écran)
  **sur la machine**, on détecte, puis on **caviarde** les zones sensibles (rectangles noirs)
  ou on bloque — l'image n'est screenée qu'en local. Mode tolérant : une forme d'IBAN mal
  lue par l'OCR est caviardée quand même.
- **Voix (STT local, optionnel)** : faster-whisper transcrit l'audio **sur la machine**
  (jamais envoyé au cloud) ; le transcript passe ensuite par la détection.

## Langues couvertes (honnêtement)

- **International, quelle que soit la langue du texte** : IBAN (mod-97 ; longueur validée pour 35 pays),
  cartes bancaires (Luhn), emails, téléphones **avec indicatif** (+1, +44, +49…),
  blobs base64/hex. Un texte anglais contenant un IBAN allemand est protégé.
- **Optimisé FRANÇAIS** : téléphones locaux sans indicatif (06…), NIR, adresses
  postales (profil parano), NER (modèle spaCy français), lexique des sujets RGPD.
  Un numéro local *américain* sans indicatif (`415-555-2671`) n'est PAS attrapé.
- Autres langues/pays : contributions bienvenues (l'architecture est prête —
  ajouter des règles locales dans `detect.py`).

## Garanties

- La table pseudonyme ↔ valeur est **chiffrée au repos** (AES-256-GCM) ; la clé (32 octets)
  est **générée localement** et ne quitte jamais la machine.
- Pseudonymes **stables** : `[[IBAN_1]]` désigne la même valeur sur toute la conversation
  (et les suivantes) — cohérence + réversibilité exacte.
- **Fail-closed** par défaut : en cas de doute, rien ne part au cloud.
- Si le LLM déforme un pseudonyme : il reste un pseudonyme — **rien de la valeur
  réelle n'y figure**, donc rien à fuir
  par ce chemin, seulement une restitution manquée.
- Aucun log en clair des valeurs réelles.
- **Journal d'audit RGPD** optionnel (`KG_AUDIT=on`) : QUAND, vers QUEL fournisseur,
  QUELLES familles masquées (`{"TEL": 2, "IBAN": 1}`) — jamais les valeurs ni les
  pseudonymes. Une TRACE utile à un audit — pas une attestation de conformité, et
  sans créer de nouvelle donnée personnelle.

## Chiffres & intégrations

- **Benchmarks mesurés** (masquage < 1 ms ; ¹220 vérifications au total — **202 s'exécutent dans ce dépôt autonome** avec les extras installés ; les autres testent l'adaptateur KaleyAI et se sautent proprement ici) :
  [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) — reproductibles via `scripts/bench_guard.py`.
- **Exemples prêts à coller** (OpenAI SDK, LangChain, httpx/SSE, curl, OpenClaw) :
  [`examples/`](examples/) — dans tous les cas, une seule ligne change : l'URL de base.
- **Installation** : depuis le clone, `pip install -e .` (extras `[ner] [ocr] [stt] [all]`).

## Limites connues (assumées)

- **NER = best-effort** : il attrape la plupart des noms/lieux/orgs mais peut rater un
  prénom isolé ambigu ou sur-masquer un mot rare → pour une **garantie**, mettez la valeur
  au **coffre**. Off par défaut (opt-in) pour ne jamais dégrader sans le vouloir.
- **OCR/STT dépendent de la qualité** : l'OCR peut corrompre un chiffre (d'où le mode
  tolérant) ; la transcription voix dépend du modèle et de l'audio. Un vrai secret : à
  **taper** reste le plus sûr.
- Le **tampon LLM local** (`KG_LLM=on`) est *best-effort* comme le NER : il propose, le
  code valide (verbatim) — mais un petit modèle peut rater du contextuel subtil. Le coffre
  reste la garantie.

## Licence
**AGPL-3.0-or-later** (voir `LICENSE` et `NOTICE`). Code libre, **ATTRIBUTION
OBLIGATOIRE** (art. 7(b) : tout dérivé crédite visiblement l'auteur — voir NOTICE),
impossible à refermer — même exploité en service réseau (proxy). L'auteur, seul
titulaire, se réserve la **double licence** (option commerciale) — voir `CONTRIBUTING.md`.
Toutes les dépendances sont sous licences permissives (MIT/BSD/Apache) → compatibles.

---
Projet de Tille, sous l'ombrelle de la marque **KaleyAI**.
Né à l'intérieur de [KaleyAI](https://github.com/stark-1/KaleyAI), la secrétaire IA
personnelle qu'il fait tourner 24/7 — Kaley Guard est la pièce qui protège sa vie privée,
publiée pour protéger la vôtre.
