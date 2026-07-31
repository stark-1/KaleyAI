# Changelog — KaleyAI

Jalons majeurs (CalVer : AAAA.MM). Historique COMPLET du produit — les détails
d'exploitation de l'instance de l'auteur n'ont pas leur place ici.


> **Note sur l'historique git** — ce dépôt public part d'un commit unique : le
> développement s'est fait dans un dépôt privé (données personnelles), et seule une
> version nettoyée est publiée. Les jalons ci-dessous retracent l'histoire réelle du
> produit, pas celle de ce dépôt.

## [2026.07]
- **Généralisation** : instance renommable sans toucher au code (`KALEY_OWNER_NAME`,
  `KALEY_ASSISTANT_NAME`), assistant interactif `python -m kaley setup`.
- **Allègement** : surface d'outils réduite aux capacités utiles (~120 actives : 107 natifs + 13 MCP),
  serveurs MCP par défaut réduits aux non-doublons, fin de la dépendance Node.
- **Sens locaux** : notes vocales transcriptibles EN LOCAL (faster-whisper, venv dédié optionnel — repli cloud sinon), photos
  enrichies d'OCR local (Tesseract) — la voix et l'image ne partent plus au cloud.
- **Exploitation** : auto-test au démarrage (rapport Telegram), commande `/maj`
  (mise à jour + redémarrage propre), engagements visibles au dashboard,
  arrêt propre des serveurs MCP, cache dashboard sans latence.
- **Cœur secrétaire** : suivi d'engagements, brief du soir actionnable, routines
  mail déterministes, préparation de rendez-vous, rapport hebdomadaire.
- **Kaley_Guard v0.5** : pare-feu de confidentialité complet (voir son changelog).
- Docs, sécurité (SECURITY.md, threat model), CI, licence AGPL-3.0.

## [2026.06]
- Téléphonie (SMS + appels entrants/sortants), mode live web (caméra/écran/voix),
  monitoring temps réel, cascade de résilience LLM à 3 étages, fil unique
  multi-canaux, consolidation nocturne de la mémoire, auto-évolution gardée.

## [2026.05 et avant]
- Noyau : cerveau function-calling, Telegram, mémoire longue + personnalité
  (SOUL/IDENTITY), rappels, intégration Google complète, navigateur agentique,
  génération de documents, briefs proactifs.
