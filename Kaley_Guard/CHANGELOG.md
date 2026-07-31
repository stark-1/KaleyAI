# Changelog — Kaley_Guard

Format: [Keep a Changelog](https://keepachangelog.com) ; versions [SemVer](https://semver.org).

## [0.5.2] — 2026-07-28

> **Mise à jour recommandée** — corrige une fuite de données silencieuse.

### Fixed — sécurité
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

### Fixed — tests
- **La suite « démoniaque » sortait en plein milieu dans le dépôt autonome.**
  La section « adaptateur KaleyAI » était placée AVANT les sections suivantes et
  faisait `sys.exit()` quand `kaley` était absent : dans le dépôt publié — celui
  que les gens installent — **21 vérifications ne tournaient jamais**, dont
  précisément celles qui gardent la fuite MIME et le filet de dernier recours.
  Les tests les plus importants du produit ne s'exécutaient pas chez ses
  utilisateurs. La section adaptateur passe EN DERNIER : le dépôt autonome
  exécute désormais **202** vérifications au lieu de 183.

### Hardened
- **Filet générique dans `engine.mask_messages()`** : toute valeur détectée sous
  une forme absente du texte d'origine est irremplaçable par nature → refus
  (`MaskingIncomplete`) en fail-closed. Un détecteur désaccordé du texte ne peut
  plus provoquer d'envoi silencieux, quelle qu'en soit la cause future.
- **`KG_TOPICS` s'applique aussi à `/v1/embeddings`.** La politique ne couvrait
  que `/chat/completions`, alors que le message de refus annonce un blocage sans
  restriction d'endpoint — embedder un texte de santé le transmet tout autant.
  L'en-tête `X-Kaley-Guard-Topics` et la trace d'audit suivent.

### Tests
- Non-régression : blobs coupés MIME (40/64/indenté), emails `(at)(dot)` et
  `[at][dot]`, politique sujets sur `/v1/embeddings` (block, alert, banal), et
  le filet « détecteur et texte désaccordés » en fail-closed **et** fail-open.

## [0.5.1] — 2026-07-24

### Hardened
- `detect_llm` (tampon LLM local) durci suite à un audit : garde-fou localhost
  re-vérifié à CHAQUE appel (pas seulement à la sonde), URL malformée/sans schéma
  refusée sans exception, sonde qui vérifie le code HTTP (404 ≠ ok), re-sonde
  périodique (Ollama démarré après coup), extraction JSON par objet équilibré
  (fin de `}` parasite tolérée), déduplication, `KG_LLM` validé strictement,
  intégration engine enveloppée (best-effort réel). 15 tests (dont 4 nouveaux).
- Proxy : erreur amont (4xx/5xx du fournisseur) désormais annotée
  `X-Kaley-Guard-Upstream` + note JSON — un 401 (clé invalide) ne fait plus
  croire à un bug du proxy.

## [0.5.0] — 2026-07-22

### Added
- **Palier 3 — tampon LLM LOCAL** (`detect_llm.py`, `KG_LLM=on`) : détection
  de PII CONTEXTUELLE par petit modèle local (Ollama/llama.cpp, endpoint
  OpenAI-compatible sur localhost UNIQUEMENT — garde-fou de souveraineté codé
  en dur). Attrape ce que règles et NER ne voient pas : codes/PIN dictés,
  mots de passe, identifiants, montants personnels. ANTI-HALLUCINATION :
  chaque valeur est validée verbatim avant masquage. Off par défaut,
  dégradation propre. 11 tests dédiés (suite mockée, zéro modèle requis).

## [0.4.0] — 2026-07-21

Produit fini. / Feature-complete.

### Added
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

### Changed
- Proxy : images caviardées avant envoi (`KG_IMAGE=redact|block`),
  `/v1/audio/transcriptions` 100 % local, cascade souveraine avec failover
  (`KG_SOVEREIGN=mistral,scaleway`), CLI `vault add/list/rm` + `rekey`.

## [0.3.0] — 2026-07-18
- Couches optionnelles à dégradation propre : **NER français** (spaCy
  `fr_core_news_md`, off par défaut), **OCR local** (Tesseract), **STT local**
  (faster-whisper), routage souverain. Venv dédié, extras pyproject.

## [0.2.0] — 2026-07-18
- Détection « démoniaque » anti-contournement : canonicalisation, IBAN mod-97,
  cartes Luhn, NIR clé 97, emails « (at)/(point) », blobs base64/hex sondés.
- Coffre ET table pseudonyme↔valeur chiffrés AES-256-GCM, pseudonymes stables
  et canoniques, profils `financier|standard|parano`, sujets RGPD art. 9,
  proxy OpenAI-compatible fail-closed avec streaming SSE démasqué à la volée,
  mode éphémère (`KG_EPHEMERAL=1`), clé injectable (`KG_KEY`), schéma versionné.

## [0.1.0] — 2026-07-17
- Noyau initial : détection par règles, pseudonymisation, coffre, proxy minimal.
