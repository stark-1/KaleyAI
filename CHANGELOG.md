# Changelog — KaleyAI

Jalons majeurs (CalVer : AAAA.MM). Historique COMPLET du produit — les détails
d'exploitation de l'instance de l'auteur n'ont pas leur place ici.


> **Note sur l'historique git** — ce dépôt public part d'un commit unique : le
> développement s'est fait dans un dépôt privé (données personnelles), et seule une
> version nettoyée est publiée. Les jalons ci-dessous retracent l'histoire réelle du
> produit, pas celle de ce dépôt.

## [2026.08]
- **Revue croisée 2e passe (16/08, 5 agents adversariaux) — ~20 correctifs** :
  anti-DOUBLE-envoi des SMS/appels programmés (réclamation atomique + récupération
  des envois interrompus) ; budget épuisé = vraie erreur (les étapes de projet ne
  sont plus marquées « fait » à vide) ; confirmations INTER-PROCESS (le double
  contrôle marche désormais pendant un appel — pont par la base) ; médias des
  tâches de fond livrés (un PDF d'étape n'est plus perdu) ; étapes figées
  auto-réconciliées ; état de crise atomique (plus d'auto-dissolution) ; garde
  nuit/DND directement dans les outils SMS/appel (fini le réveil à 3 h) ;
  échappement XML complet du flux d'appel classique ; plus de re-tentative
  temps réel dans un appel en panne ; bannière bornée, verrouillée inter-process,
  ré-épinglée après une crise ; budget jour/mois calé sur MINUIT LOCAL ;
  horodatages montrés au modèle en heure locale ; recherche de projet durcie
  (% échappé, nom exact prioritaire) ; étapes fournies en texte découpées
  proprement ; carnet insensible aux accents/tirets ; sessions verrouillées
  inter-process ; débit par session et vraies erreurs sur le temps réel.
- **Revue de code multi-angles (16/08) — 10 correctifs** : un envoi programmé qui
  échoue est ABANDONNÉ et signalé (avant : re-tenté chaque jour, décalé de +1 j, à
  l'infini) ; fuseau horaire fiable dans TOUS les process (avant : un rappel/envoi
  dicté par SMS pouvait partir avec plusieurs heures de décalage) ; déblocage d'étape réservé aux étapes
  réellement bloquées (avant : double exécution possible) ; attributs XML des appels
  temps réel correctement échappés (quoteattr) ; garde de config temps réel (jeton/
  URL manquants → flux classique direct, plus de boucle d'échec) ; bannière projets
  verrouillée + écriture atomique + priorité à l'épingle de crise ; WebSockets
  protégés (rate-limit + plafond de tours /relay, jeton aussi sur /media) ;
  kill-switch projets étanche à l'import ; messages honnêtes quand zéro projet
  actif ; index sur project_steps(task_id) + dédoublonnage (audit, dates).
- **Appels entrants en TEMPS RÉEL** (`KALEY_CALL_REALTIME=1`, Twilio
  ConversationRelay) : conversation téléphonique fluide et naturelle — Kaley est
  INTERRUPTIBLE (on peut lui couper la parole), reconnaissance vocale en continu ; le cerveau (OpenRouter) reste inchangé, il reçoit du texte.
  WebSocket protégé par jeton (`TELEPHONY_WS_TOKEN`) ; si la session temps réel
  échoue, REPLI automatique sur le flux classique tour-par-tour (l'appel ne tombe
  jamais). Voix (classique ET temps réel) : Google Chirp3-HD « Aoede », féminine
  et naturelle (⚠️ Polly.Lea-Neural, testée d'abord, retombait sur une voix
  d'homme sur ce compte).
- **Visibilité des projets partout (info pure, zéro changement de comportement)** :
  commande `/projets` au menu Telegram (état direct), BANNIÈRE ÉPINGLÉE auto-mise à
  jour en haut du chat (tous les projets : avancement, étape en cours, blocages,
  pauses — disparaît quand tout est clôturé), et annonce d'état à l'accueil
  téléphonique (« Deux projets en cours, un bloqué. Je t'écoute. »).
- **Mode PROJET** : Kaley travaille activement sur des projets à étapes — elle exécute
  chaque étape en fond et ENCHAÎNE seule sur la suivante. Elle ne s'arrête que si elle
  est bloquée (elle pose sa question), si l'action a des conséquences (tiers, argent,
  engagement — elle demande), ou après N étapes d'affilée (pause anti-emballement,
  `KALEY_PROJET_MAX_CHAINE`). Outils `projet_creer` / `projet_avancer` / `projet_etat` /
  `projet_maj` ; reprise après redémarrage ; clôture uniquement validée par le
  propriétaire. Kill-switch `KALEY_PROJETS=0`.
- **Recherche dans l'historique fiabilisée** : `search_messages` cherche désormais par
  MOTS classés par pertinence (nombre de mots présents + récence) au lieu d'un `LIKE`
  sur la phrase entière — une requête comme « liste pdf mail » retrouve les bons
  messages au lieu de « rien trouvé ».
- **Contacts Google en repli** : un destinataire nommé (« appelle Marc ») absent du carnet
  local est cherché automatiquement dans les Contacts Google du propriétaire (People API,
  scope déjà accordé) ; le double contrôle et l'affichage du numéro résolu restent
  identiques. Le carnet local garde la priorité.
- **Carnet + audit téléphonie sauvegardés offsite** : `workspace/contacts.json` et le
  journal `telephony_tiers.log` (gitignorés) sont désormais inclus dans le bundle
  chiffré `secrets.bundle.enc` et déclenchent son rafraîchissement quand ils changent.
- **Téléphonie vers un tiers, sur dérogation + double contrôle** : capacité
  optionnelle (`KALEY_TELEPHONY_TIERS=1`, absente par défaut) permettant à Kaley
  d'envoyer un SMS ou d'appeler quelqu'un d'autre que le propriétaire — chaque
  envoi exige un DOUBLE CONTRÔLE (deux validations Telegram : la 1re autorise
  l'intention, la 2de fait relire le NUMÉRO avant l'envoi définitif). Carnet de
  contacts (`contact_ajouter`/`contact_lister`), normalisation E.164, journal
  d'audit, fail-closed (aucun envoi sans les deux OUI). L'annonce « IA » légale
  précède déjà tout appel sortant.
- **SMS/appels programmés** (`planifier_appel_sms` / `planifier_lister` /
  `planifier_annuler`) : envois différés déterministes (pas d'appel LLM à l'heure
  dite), ponctuels ou récurrents (cron). Vers un tiers, la pré-autorisation par
  double contrôle est demandée AU MOMENT DE LA PROGRAMMATION — l'envoi part ensuite
  seul à l'heure dite (fail-closed re-vérifié : rien ne part si non autorisé ou
  capacité coupée entre-temps). Survit aux redémarrages (table `scheduled_sends`
  + réconciliation minute). Compléte les rappels/tâches existants (`set_reminder`).
- **Cellule de crise (« mode militaire »)** : `/crise` active une cellule COD-like —
  gate d'activation par modèle puissant (peut refuser ou exiger des précisions), débat
  multi-agents à rôles (renseignement, opérations, logistique, anticipation,
  communication) sur un panel des meilleurs modèles + contradicteur + synthèse en plan
  d'action numéroté ; Telegram passe au rouge (🔴 + bannière épinglée), escalade
  SMS/appel selon le niveau, dossier documenté (brief, débats, plan, main courante,
  RETEX), points de situation automatiques jusqu'à la clôture. Kill-switch
  `KALEY_CRISE=0`, panel `KALEY_CRISE_MODELS`, cadence `KALEY_CRISE_SUIVI_MIN`.
- **Note vocale à la demande** : nouvel outil `envoyer_vocal` — Kaley lit une réponse à
  voix haute et l'envoie comme note vocale Telegram (gratuit, sans sonnerie), au lieu de
  passer un appel. `appeler` est désormais explicitement réservé aux urgences.
- **Plus aucun message perdu en silence** : un audio envoyé « en fichier » (mp3/m4a en
  document) n'avait aucun handler Telegram — reçu puis jeté sans trace. Il part
  désormais en transcription comme une note vocale ; un filet attrape TOUT type non
  géré (document, sticker, position…) et répond honnêtement ; une erreur réseau pendant
  le traitement d'un message est signalée (« renvoie-le ») au lieu d'être avalée.
- **Mails fiabilisés** : plus jamais de mail SANS OBJET (objet auto-dérivé du corps —
  un mail sans objet + pièce jointe part droit en spam) ; si le compte Gmail de
  l'assistante EST la boîte du propriétaire, l'auto-envoi est rétiqueté INBOX+UNREAD
  (sinon Gmail le range dans « Envoyés » sans jamais le livrer) ; les outils de
  création de documents disent explicitement « envoyé SUR TELEGRAM, pas par mail »
  pour que le modèle n'affirme plus le mauvais canal.
- **Annonce IA téléphonique sélective** : l'annonce complète « vous parlez à une
  intelligence artificielle » (AI Act art. 50, non désactivable) n'est jouée qu'aux
  TIERS. Le propriétaire — qui a déployé l'assistante et le sait (exemption
  « évidence », art. 50(1)) — entend une intro courte (« Ici Kaley. »,
  personnalisable via `TELEPHONY_OWNER_INTRO`), en sortant comme en entrant :
  plusieurs secondes facturées économisées par appel.
- **Réseau Telegram durci de bout en bout** : timeouts globaux élargis (les défauts
  ~5 s de la lib faisaient échouer un vocal au moindre hoquet) + RETRY automatique
  (3 essais) sur le téléchargement de tout média entrant (vocal, photo, vidéo), avec
  message clair si ça échoue quand même — plus d'audio perdu sur un « Timed out ».
- **Voix féminine + envoi vocal fiabilisé** : voix TTS configurable (`KALEY_TTS_VOICE`,
  défaut « coral », féminine chaleureuse — avant : alloy). L'upload des réponses
  vocales a des timeouts adaptés (l'ancien défaut ~5 s faisait échouer l'envoi après
  synthèse) et son échec ne déclenche plus de fausse alerte « message perdu »
  (alerte réseau limitée à une par 10 min).

## [2026.07]
- **Généralisation** : instance renommable sans toucher au code (`KALEY_OWNER_NAME`,
  `KALEY_ASSISTANT_NAME`), assistant interactif `python -m kaley setup`.
- **Allègement** : surface d'outils réduite aux capacités utiles (~121 actives : 108 natifs + 13 MCP),
  serveurs MCP par défaut réduits aux non-doublons, fin de la dépendance Node.
- **Sens locaux** : notes vocales transcriptibles EN LOCAL (faster-whisper, venv dédié optionnel — repli cloud sinon), photos
  enrichies d'OCR local (Tesseract) — la voix et l'image ne partent plus au cloud.
- **Exploitation** : auto-test au démarrage (rapport Telegram), commande `/maj`
  (mise à jour + redémarrage propre), engagements visibles au dashboard,
  arrêt propre des serveurs MCP, cache dashboard sans latence.
- **Cœur secrétaire** : suivi d'engagements, brief du soir actionnable, routines
  mail déterministes, préparation de rendez-vous, rapport hebdomadaire.
- **Suivi d'engagements plus fiable** : un engagement trop vague n'est plus noté à
  l'aveugle — l'assistante **demande de préciser** ; ceux captés automatiquement la nuit
  restent en brouillon silencieux (pas de relance) jusqu'à clarification
  (`engagement_preciser`). Les relances sans destinataire réel (mails à soi-même,
  fils sans objet) ne sont plus proposées.
- **Menu Telegram natif** : la liste des commandes s'affiche en tapant « / » —
  plus rien à retenir de tête.
- **Journaux lisibles** : le bruit des serveurs MCP est coupé et les bibliothèques
  bavardes sont tues (elles écrivaient des URL contenant des jetons).
- **Kaley_Guard v0.5.2** : pare-feu de confidentialité complet (voir son changelog).
- Docs, sécurité (SECURITY.md, threat model), CI, licence AGPL-3.0.

## [2026.06]
- Téléphonie (SMS + appels entrants/sortants), mode live web (caméra/écran/voix),
  monitoring temps réel, cascade de résilience LLM à 3 étages, fil unique
  multi-canaux, consolidation nocturne de la mémoire, auto-évolution gardée.

## [2026.05 et avant]
- Noyau : cerveau function-calling, Telegram, mémoire longue + personnalité
  (SOUL/IDENTITY), rappels, intégration Google complète, navigateur agentique,
  génération de documents, briefs proactifs.
