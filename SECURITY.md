# Security Policy / Politique de sécurité

**EN** — Found a security issue in KaleyAI? Report it **privately** via the repo's
**Security → Report a vulnerability** tab
([github.com/stark-1/KaleyAI/security](https://github.com/stark-1/KaleyAI/security)),
not a public issue. Include repro, impact, version. Acknowledgement within 72 h;
coordinated disclosure (90 days).

**FR** — Une faille dans KaleyAI ? Signale-la **en privé** via l'onglet **Security
→ Report a vulnerability** du dépôt
([github.com/stark-1/KaleyAI/security](https://github.com/stark-1/KaleyAI/security)),
pas une issue publique. Précise reproduction, impact, version. Accusé sous 72 h ;
divulgation coordonnée (90 jours).

## Security model / Modèle de sécurité (résumé)

- **BYOK** : tu apportes tes clés ; aucune donnée ne transite par un tiers
  imposé. Rien de secret n'est commité (`.env`, tokens, coffres → gitignorés).
- **Confirmation humaine** avant toute action irréversible ou envoi à un tiers.
- **Bac à sable** pour l'exécution de code (bwrap : FS lecture seule, réseau
  off, limites mémoire/CPU).
- **Surface réseau minimale** : dashboard privé tailnet ; seul le webhook
  téléphonie est public (signature Twilio vérifiée, fail-closed 403).
- **Pare-feu vie privée optionnel** : [Kaley_Guard](Kaley_Guard/) — voir son
  propre `SECURITY.md` (threat model détaillé).
- L'assistante **propose** ses évolutions, un humain **valide** (denylist dure,
  kill-switch) — jamais d'auto-modification.



## ⚖️ Cadre RGPD — à lire avant d'installer

**Tu es le responsable de traitement.** En hébergeant KaleyAI, tu traites des
données personnelles — les tiennes, mais aussi celles de **tiers qui n'ont rien
demandé** : expéditeurs de tes mails, participants de tes rendez-vous,
correspondants SMS et téléphone, personnes visibles à la caméra. Au sens du
RGPD, c'est **toi** le responsable de ce traitement, pas l'auteur du logiciel.

- **L'auteur n'est ni responsable de traitement, ni sous-traitant** : il ne reçoit
  aucune donnée, n'opère aucun service, ne dispose d'aucun accès. Il publie un
  logiciel que tu exécutes chez toi, avec tes propres clés.
- **Tes fournisseurs (LLM, téléphonie, cloud) sont TES sous-traitants.** C'est à
  toi de vérifier leurs garanties, leurs transferts hors UE et leurs durées de
  conservation.
- **Usage strictement personnel et domestique** : le RGPD prévoit une exemption
  (art. 2(2)(c)). Dès que l'usage devient professionnel, ou que tu traites des
  données de tiers au-delà du cadre domestique, **tes obligations complètes
  s'appliquent** (base légale, information des personnes, droits d'accès et
  d'effacement, registre).

### ⚠️ Reconnaissance faciale (`kaley/tools_faces.py`) — donnée sensible

Cette fonctionnalité stocke des **photos et des noms de personnes** et les
identifie automatiquement. Les gabarits faciaux sont des **données biométriques
au sens de l'article 9 du RGPD** — leur traitement est **interdit par principe**,
sauf exception (consentement explicite, cadre domestique strict…).

- Elle est **optionnelle** : sans photos enrôlées, aucun traitement biométrique.
- **N'enrôle que des personnes qui l'ont explicitement accepté.**
- ⚠️ Les images analysées **partent vers ton fournisseur LLM** : tu lui transmets
  alors des données biométriques de tiers. Hors cadre domestique, c'est un
  traitement à haut risque (analyse d'impact requise).
- Si tu as le moindre doute, **n'active pas cette fonctionnalité** — tout le
  reste de KaleyAI fonctionne sans.

### ⚖️ AI Act (règlement européen sur l'IA)

Les appels téléphoniques annoncent **automatiquement** que l'interlocuteur parle
à une IA (article 50, applicable depuis le 2 août 2026). Cette annonce n'est pas
désactivable ; son texte est personnalisable via `TELEPHONY_AI_DISCLOSURE`.

## Known limits / Limites connues (revue de code approfondie du 2026-07-26)

Documentées volontairement — mieux vaut les lire que les découvrir.

- **Guard actif + coffre/table illisibles = requête LLM refusée.** C'est le
  comportement `fail-closed` par défaut : mieux vaut une erreur visible qu'un
  envoi non masqué. Si tu préfères la disponibilité, `KG_FAIL=open` fait passer
  la requête (le masquage par règles continue ; le coffre et les pseudonymes
  stables sont perdus pour la session). Guard **dormant** n'a aucun effet ici.
- **Le bac à sable est une denylist, pas une allowlist.** Avec bubblewrap, le
  disque est monté en lecture seule, le réseau coupé, et une liste explicite de
  secrets est masquée (`.env`, tokens Google, clés SSH/AWS/GnuPG, `.netrc`,
  `.git-credentials`, coffre et clé Kaley_Guard, base SQLite, mémoire). Un
  secret rangé **ailleurs** resterait lisible par le code exécuté.
- **Sans bubblewrap, il n'y a pas d'isolation** — seulement un dossier de travail,
  une denylist de commandes et des limites de ressources. `KALEY_SANDBOX=bwrap`
  refuse désormais de démarrer si bwrap est absent (plutôt que de dégrader en
  silence) ; `auto` dégrade et le signale dans le diagnostic.
- **La denylist de commandes est heuristique.** Elle attrape les catastrophes
  classiques (`rm -rf /`, fork bomb, `mkfs`, `shutil.rmtree('/')`…), pas tout.
- **Injection de prompt** : un mail ou une page web que l'assistante lit peut
  tenter de la manipuler. Les actions irréversibles passent par une confirmation
  humaine, mais la lecture reste un vecteur — ne lui donne pas d'accès à ce que
  tu ne veux pas voir partir vers ton fournisseur LLM.
- **Le dashboard écoute en loopback par défaut.** L'exposer sur un réseau (même
  privé) est un choix : `/live/frame.jpg` exige un jeton, `/api/status` ne
  l'exige que si `KALEY_DASHBOARD_AUTH=1`.
- **Telegram** : si `TELEGRAM_OWNER_CHAT_ID` n'est pas renseigné, le **premier**
  interlocuteur devient propriétaire. Renseigne-le avant d'exposer le bot.
- **Mise à jour (`/maj`)** : `git pull --ff-only` + `pip install` sans
  vérification de signature. Une compromission du dépôt amont serait exécutée.

Out of scope / hors périmètre : machine hôte compromise ; sécurité des
fournisseurs cloud que TU choisis.
