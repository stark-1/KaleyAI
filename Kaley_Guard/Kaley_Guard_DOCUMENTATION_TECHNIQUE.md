# Kaley Guard — Documentation technique

> Pare-feu de confidentialité local pour l'IA — les identifiants structurés sont pseudonymisés avant le cloud, et restitués en local. PREUVE DE CONCEPT : voir le statut et les limites connues ci-dessous.

---

## Sommaire

- [Kaley Guard](#kaley-guard)
- [Security Policy / Politique de sécurité](#security-policy--politique-de-sécurité)
- [Benchmarks — Kaley_Guard](#benchmarks--kaley_guard)
- [Exemples d'intégration](#exemples-dintégration)
- [Changelog — Kaley_Guard](#changelog--kaley_guard)
- [Politique de marque — « Kaley Guard »](#politique-de-marque---kaley-guard-)

---

## Kaley Guard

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

### Deux façons de l'utiliser

#### 1. Proxy local (zéro modification de votre app)

```bash
python -m kaley_guard        # démarre le proxy SUR TA MACHINE
# 127.0.0.1:8790 = adresse LOCALE (pas un site web) : seul TON ordinateur y accède
```

Pointez n'importe quel client OpenAI-compatible dessus :

```python
client = OpenAI(base_url="http://127.0.0.1:8790/v1", api_key="sk-…")  # clé relayée au fournisseur
```

Kaley_Guard masque → transmet au vrai fournisseur → démasque → répond.

#### 2. Bibliothèque (intégration dans un programme Python)

```python
from kaley_guard import GuardConfig, GuardEngine

engine = GuardEngine(GuardConfig())
masked, used = engine.mask_messages(messages)   # avant l'appel cloud
…                                               # appel LLM avec `masked`
text = engine.unmask_text(reponse, used)        # retour en local
```

### Configuration (variables `KG_*`)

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

### Intégrer à votre programme : la clé et l'état, c'est vous qui choisissez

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

### Ce qui est protégé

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

### Langues couvertes (honnêtement)

- **International, quelle que soit la langue du texte** : IBAN (mod-97 ; longueur validée pour 35 pays),
  cartes bancaires (Luhn), emails, téléphones **avec indicatif** (+1, +44, +49…),
  blobs base64/hex. Un texte anglais contenant un IBAN allemand est protégé.
- **Optimisé FRANÇAIS** : téléphones locaux sans indicatif (06…), NIR, adresses
  postales (profil parano), NER (modèle spaCy français), lexique des sujets RGPD.
  Un numéro local *américain* sans indicatif (`415-555-2671`) n'est PAS attrapé.
- Autres langues/pays : contributions bienvenues (l'architecture est prête —
  ajouter des règles locales dans `detect.py`).

### Garanties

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

### Chiffres & intégrations

- **Benchmarks mesurés** (masquage < 1 ms ; ¹220 vérifications au total — **202 s'exécutent dans ce dépôt autonome** avec les extras installés ; les autres testent l'adaptateur KaleyAI et se sautent proprement ici) :
  [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) — reproductibles via `scripts/bench_guard.py`.
- **Exemples prêts à coller** (OpenAI SDK, LangChain, httpx/SSE, curl, OpenClaw) :
  [`examples/`](examples/) — dans tous les cas, une seule ligne change : l'URL de base.
- **Installation** : depuis le clone, `pip install -e .` (extras `[ner] [ocr] [stt] [all]`).

### Limites connues (assumées)

- **NER = best-effort** : il attrape la plupart des noms/lieux/orgs mais peut rater un
  prénom isolé ambigu ou sur-masquer un mot rare → pour une **garantie**, mettez la valeur
  au **coffre**. Off par défaut (opt-in) pour ne jamais dégrader sans le vouloir.
- **OCR/STT dépendent de la qualité** : l'OCR peut corrompre un chiffre (d'où le mode
  tolérant) ; la transcription voix dépend du modèle et de l'audio. Un vrai secret : à
  **taper** reste le plus sûr.
- Le **tampon LLM local** (`KG_LLM=on`) est *best-effort* comme le NER : il propose, le
  code valide (verbatim) — mais un petit modèle peut rater du contextuel subtil. Le coffre
  reste la garantie.

### Licence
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

---
## Security Policy / Politique de sécurité

### Reporting a vulnerability / Signaler une faille

**EN** — Found a security issue? Please report it **privately** via the repo's
**Security → Report a vulnerability** tab
([github.com/stark-1/kaley-guard/security](https://github.com/stark-1/kaley-guard/security)),
not a public issue.

**FR** — Une faille ? Signale-la **en privé** via l'onglet **Security → Report a
vulnerability** du dépôt
([github.com/stark-1/kaley-guard/security](https://github.com/stark-1/kaley-guard/security)),
pas une issue publique.

---

### Threat model / Modèle de menace

#### What Kaley_Guard protects against / Ce contre quoi il protège

| Threat / Menace | Mitigation |
|---|---|
| Cloud LLM provider reads your PII (IBAN, cards, phones, emails, SSN…) / Le fournisseur cloud lit tes données perso | Pseudonymization **before** anything leaves the machine (`[[IBAN_1]]`) ; restored locally on the way back / Pseudonymisation **avant** toute sortie, restitution locale au retour |
| Obfuscated PII slipping through (separators, case, "(at)", base64/hex blobs) / PII maquillée | "Demoniac" detection layer: canonicalization, checksum validation (mod-97, Luhn, NIR key 97), encoded-blob probing — 59 adversarial tests in this repo (61 incl. the KaleyAI-adapter section) |
| Sensitive-topic linkage (health, politics, religion — GDPR art. 9) / Sujets sensibles RGPD | Flagged (`X-Kaley-Guard-Topics`) or blocked (`KG_TOPICS=block`) — never masked, so identity↔content link is cut, not laundered |
| PII inside **images** / PII dans les images | Local OCR screening; redact or block before upload (`KG_IMAGE`) |
| Voice audio sent to cloud STT / Audio envoyé au cloud | `/v1/audio/transcriptions` transcribes **locally** (faster-whisper); audio never relayed unless you set fail-open |
| Mapping table theft at rest / Vol de la table au repos | AES-256-GCM encrypted table & vault; local key; `KG_EPHEMERAL=1` = RAM only, zero disk |
| Masking failure / Panne du masquage | **Fail-closed** by default: on doubt, nothing is sent |
| Compliance evidence / Preuve de conformité | Optional audit log: families & counts, **never values, never pseudonyms** |

#### What it does NOT protect against / Ce qu'il ne couvre PAS

- **Free-text secrets with no structure** (a password typed in a sentence, a
  secret *fact*): use the **vault** (`kaley-guard vault add`) — the guarantee
  path. NER (optional) catches most names/places/orgs, **best-effort only**.
- **A compromised local machine** (malware, root attacker): Kaley_Guard runs on
  your machine and trusts it. It is a privacy firewall, not an endpoint antivirus.
- **Traffic analysis / metadata**: the provider still sees that a request
  happened, its size, timing, and your API key identity.
- **Model-side inference**: a model can sometimes *guess* masked context from
  surrounding text. Pseudonyms cut the identifier, not every inference.
- **Legal access to the provider's logs**: what never leaves is safe; what
  leaves (masked text) is the provider's copy. Design accordingly.

#### Trust boundary / Frontière de confiance

Everything **left** of the proxy (your app, the vault, the mapping table, OCR,
STT, the audit log) is local and trusted. Everything **right** of it (any
`KG_UPSTREAM_URL` / `KG_SOVEREIGN` provider) is untrusted by design.

#### Known limits / Limites connues (reviewed 2026-07-26)

Ces limites sont **documentées volontairement** : mieux vaut les connaître que
les découvrir. / These are documented on purpose.

- **Le coffre couvre les valeurs que TU déclares.** Correspondance exacte,
  insensible à la casse et aux séparateurs (`Mon.Secret` = `monsecret`), mais un
  secret *paraphrasé* (« mon mot de passe est le nom de mon chien ») échappe à
  toute détection par la forme.
- **La sonde des blobs encodés** couvre base64/hex, y compris multi-lignes (MIME)
  et un niveau de double encodage. Un encodage exotique ou triple lui échappe.
- **Le NER français est *best-effort*** : il rate parfois un prénom isolé. Pour
  une garantie, mets la valeur au coffre.
- **Les sujets RGPD art. 9 sont détectés par LEXIQUE, pas par compréhension.**
  Le vocabulaire courant est couvert (santé, orientation, religion, opinions
  politiques, justice) — mesuré à 14/14 sur un jeu de formulations usuelles le
  2026-07-26, contre 3/14 avant enrichissement. Mais une **périphrase** (« mon
  rendez-vous chez le spécialiste de la semaine dernière ») ou un terme absent du
  lexique **passera**. `KG_TOPICS=block` réduit fortement le risque, il ne
  constitue **pas** une conformité art. 9.
- **OCR/STT dépendent de la qualité** de l'image ou de l'audio.
- **Coffre ou table indéchiffrables → refus (fail-closed)** : rien n'est envoyé
  plutôt que d'envoyer en clair. `KG_FAIL=open` inverse ce choix, à tes risques.
- **Le proxy n'a pas d'authentification propre** : il écoute en loopback. Ne
  l'expose pas sur un réseau partagé sans mettre un reverse-proxy authentifié
  devant.
- **La machine locale est réputée saine.** Guard ne protège pas d'un malware ni
  d'un attaquant ayant déjà accès à ton compte utilisateur.

---
## Benchmarks — Kaley_Guard

> ⚠️ **À lire avec prudence.** Ces chiffres viennent d'**une** machine, d'**une**
> version, d'**un** jeu de messages : ce sont des ordres de grandeur, pas des
> garanties. Vos résultats varieront selon le CPU, la charge et vos données.
> La seule mesure qui compte est la vôtre — elle tient en une commande.

Des chiffres **mesurés, pas promis**. Tout sort de `scripts/bench_guard.py`
(zéro réseau, reproductible chez toi en une commande) :

```bash
python scripts/bench_guard.py
```

### Latences mesurées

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

### Ce qui est détecté (et résiste au contournement)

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

### Fiabilité (suites de stress)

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

### Empreinte

- Cœur (règles) : **aucune dépendance lourde** — stdlib + cryptography.
- Extras opt-in : `[ner]` ~50 Mo (spaCy + modèle), `[ocr]` Tesseract système,
  `[stt]` ~500 Mo RAM en transcription (modèle `small` int8).
- Table + coffre chiffrés AES-256-GCM ; mode `KG_EPHEMERAL=1` = zéro écriture disque.

---
## Exemples d'intégration

OpenAI SDK, LangChain, httpx (+ streaming), curl, OpenClaw — chacun tient en une ligne (l'URL de base). Snippets prêts à coller dans [`examples/`](examples/).


---
## Changelog — Kaley_Guard

Format: [Keep a Changelog](https://keepachangelog.com) ; versions [SemVer](https://semver.org).

### [0.5.2] — 2026-07-28

> **Mise à jour recommandée** — corrige une fuite de données silencieuse.

#### Fixed — sécurité
- **Un blob base64/hex coupé au format MIME repartait EN CLAIR, en silence.**
  `detect._probe_encoded()` sondait le texte aplati mais renvoyait le jeton
  APLATI : cette chaîne n'existait nulle part dans le message, donc le
  remplacement ne trouvait rien **et** le garde-fou « la valeur est-elle encore
  là ? » ne la voyait pas non plus — il testait l'endroit rassurant. Le blob
  partait intact, `KG_FAIL=closed` compris. C'est le copier-coller d'une pièce
  jointe, d'un mail ou d'un PDF : le cas d'usage le plus courant du produit.
  La sonde renvoie désormais la sous-chaîne **telle qu'écrite**, coupures
  comprises. `SECURITY.md` annonçait ce cas comme couvert : il l'est enfin.
- **`(dot)` / `[dot]` reconnus** dans les emails obscurcis. Le README anglais
  donnait `jean (at) example (dot) com` en exemple — seule la forme française
  `(point)` était implémentée, l'anglaise passait en clair.

#### Fixed — tests
- **La suite « démoniaque » sortait en plein milieu dans le dépôt autonome.**
  La section « adaptateur KaleyAI » était placée AVANT les sections suivantes et
  faisait `sys.exit()` quand `kaley` était absent : dans le dépôt publié — celui
  que les gens installent — **21 vérifications ne tournaient jamais**, dont
  précisément celles qui gardent la fuite MIME et le filet de dernier recours.
  Les tests les plus importants du produit ne s'exécutaient pas chez ses
  utilisateurs. La section adaptateur passe EN DERNIER : le dépôt autonome
  exécute désormais **202** vérifications au lieu de 183.

#### Hardened
- **Filet générique dans `engine.mask_messages()`** : toute valeur détectée sous
  une forme absente du texte d'origine est irremplaçable par nature → refus
  (`MaskingIncomplete`) en fail-closed. Un détecteur désaccordé du texte ne peut
  plus provoquer d'envoi silencieux, quelle qu'en soit la cause future.
- **`KG_TOPICS` s'applique aussi à `/v1/embeddings`.** La politique ne couvrait
  que `/chat/completions`, alors que le message de refus annonce un blocage sans
  restriction d'endpoint — embedder un texte de santé le transmet tout autant.
  L'en-tête `X-Kaley-Guard-Topics` et la trace d'audit suivent.

#### Tests
- Non-régression : blobs coupés MIME (40/64/indenté), emails `(at)(dot)` et
  `[at][dot]`, politique sujets sur `/v1/embeddings` (block, alert, banal), et
  le filet « détecteur et texte désaccordés » en fail-closed **et** fail-open.

### [0.5.1] — 2026-07-24

#### Hardened
- `detect_llm` (tampon LLM local) durci suite à un audit : garde-fou localhost
  re-vérifié à CHAQUE appel (pas seulement à la sonde), URL malformée/sans schéma
  refusée sans exception, sonde qui vérifie le code HTTP (404 ≠ ok), re-sonde
  périodique (Ollama démarré après coup), extraction JSON par objet équilibré
  (fin de `}` parasite tolérée), déduplication, `KG_LLM` validé strictement,
  intégration engine enveloppée (best-effort réel). 15 tests (dont 4 nouveaux).
- Proxy : erreur amont (4xx/5xx du fournisseur) désormais annotée
  `X-Kaley-Guard-Upstream` + note JSON — un 401 (clé invalide) ne fait plus
  croire à un bug du proxy.

### [0.5.0] — 2026-07-22

#### Added
- **Palier 3 — tampon LLM LOCAL** (`detect_llm.py`, `KG_LLM=on`) : détection
  de PII CONTEXTUELLE par petit modèle local (Ollama/llama.cpp, endpoint
  OpenAI-compatible sur localhost UNIQUEMENT — garde-fou de souveraineté codé
  en dur). Attrape ce que règles et NER ne voient pas : codes/PIN dictés,
  mots de passe, identifiants, montants personnels. ANTI-HALLUCINATION :
  chaque valeur est validée verbatim avant masquage. Off par défaut,
  dégradation propre. 11 tests dédiés (suite mockée, zéro modèle requis).

### [0.4.0] — 2026-07-21

Produit fini. / Feature-complete.

#### Added
- **Journal d'audit RGPD** (`KG_AUDIT`) : JSONL local — horodatage, fournisseur,
  familles masquées et compteurs ; jamais les valeurs ni les pseudonymes ;
  fichier 0600 ; fail-safe. 16 tests dédiés.
- **Benchmarks reproductibles** (`scripts/bench_guard.py` → `docs/BENCHMARKS.md`) :
  masquage règles 0,9 ms (message court), démasquage 0,1 ms, NER 7,2 ms.
- **Exemples d'intégration** (`examples/`) : OpenAI SDK, LangChain, httpx + SSE,
  curl, OpenClaw — prouvés de bout en bout contre le proxy réel.
- **Packaging** : classifiers/keywords/urls, sdist + wheel validés
  (`twine check` PASSED), CLI `kaley-guard`, extras `[ner] [ocr] [stt] [all]`.
- `SECURITY.md` (politique de divulgation + modèle de menace), `TRADEMARK.md`.

#### Changed
- Proxy : images caviardées avant envoi (`KG_IMAGE=redact|block`),
  `/v1/audio/transcriptions` 100 % local, cascade souveraine avec failover
  (`KG_SOVEREIGN=mistral,scaleway`), CLI `vault add/list/rm` + `rekey`.

### [0.3.0] — 2026-07-18
- Couches optionnelles à dégradation propre : **NER français** (spaCy
  `fr_core_news_md`, off par défaut), **OCR local** (Tesseract), **STT local**
  (faster-whisper), routage souverain. Venv dédié, extras pyproject.

### [0.2.0] — 2026-07-18
- Détection « démoniaque » anti-contournement : canonicalisation, IBAN mod-97,
  cartes Luhn, NIR clé 97, emails « (at)/(point) », blobs base64/hex sondés.
- Coffre ET table pseudonyme↔valeur chiffrés AES-256-GCM, pseudonymes stables
  et canoniques, profils `financier|standard|parano`, sujets RGPD art. 9,
  proxy OpenAI-compatible fail-closed avec streaming SSE démasqué à la volée,
  mode éphémère (`KG_EPHEMERAL=1`), clé injectable (`KG_KEY`), schéma versionné.

### [0.1.0] — 2026-07-17
- Noyau initial : détection par règles, pseudonymisation, coffre, proxy minimal.

---
## Politique de marque — « Kaley Guard »

Le **code** de Kaley Guard est libre (licence AGPL-3.0 — voir `LICENSE`). Le **nom**
« Kaley Guard », lui, relève de l'ombrelle de marque **KaleyAI**, déposée par
Tille à l'INPI (France) le **16 juillet 2026**, classes 9 et 42 — l'antériorité
court depuis cette date ; l'enregistrement suit son cours (d'où ™ plutôt que ®). « Kaley » étant
l'élément distinctif dominant, un usage prêtant à confusion de « Kaley Guard »
pour du logiciel PEUT relever de cette protection (appréciation au cas par cas
du risque de confusion) (stratégie de marque ombrelle —
un dépôt dédié reste possible à tout moment si le produit le justifie). Cette page explique ce que tu peux faire
avec le nom.

Ce fonctionnement est le même que pour Linux®, Python® ou Firefox® : *code libre,
nom protégé pour éviter les impostures.*

### ✅ Ce que tu PEUX faire (usage libre)
- **Parler** de Kaley Guard, écrire à son sujet, faire des tutos, des vidéos.
- Dire que ton projet **« utilise Kaley Guard »**, **« est basé sur Kaley Guard »**
  ou **« est compatible avec Kaley Guard »** (usage descriptif, honnête).
- **Forker** le code et le redistribuer sous AGPL (le code est libre) en indiquant
  clairement qu'il s'agit d'une **version modifiée / non officielle**.

### ❌ Ce que tu ne peux PAS faire (sans autorisation)
- Utiliser « Kaley Guard » / « KaleyAI » (ou un nom prêtant à confusion) comme
  **nom de TON produit**, service ou entreprise, d'une manière qui **laisse croire
  à un lien officiel**.
- Laisser entendre un **partenariat, une approbation ou une origine officielle** qui
  n'existe pas.
- Utiliser le nom d'une façon **trompeuse** ou qui nuit à la réputation du projet —
  particulièrement sensible ici : Kaley Guard est un outil de **protection de la vie
  privée**, se faire passer pour lui peut mettre des utilisateurs en danger.

### Esprit
Le but n'est pas de restreindre la communauté — c'est d'**empêcher les impostures**
(qu'on fasse passer un produit trompeur, fermé ou piégé pour « le vrai Kaley Guard »).
Si tu as un doute sur un usage, demande : l'intention est d'être ouvert et de bonne foi.

---
« Kaley Guard » / « KaleyAI » ™ — Tille. Pour tout usage commercial du
nom : ouvre une issue « Licence » sur [github.com/stark-1/kaley-guard/issues](https://github.com/stark-1/kaley-guard/issues).