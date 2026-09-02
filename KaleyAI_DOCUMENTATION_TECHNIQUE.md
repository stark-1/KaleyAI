# KaleyAI — Documentation technique

> Secrétaire IA personnelle et autonome — 24/7, téléphone, mémoire, initiative, vie privée.

---

## Sommaire

- [KaleyAI](#kaleyai)
- [Les patrons de KaleyAI](#les-patrons-de-kaleyai)
- [Installation & déploiement](#installation--déploiement)
- [Security Policy / Politique de sécurité](#security-policy--politique-de-sécurité)
- [Changelog — KaleyAI](#changelog--kaleyai)
- [Annexe A — Inventaire complet des outils natifs (116)](#annexe-a--inventaire-complet-des-outils-natifs-116)
- [Annexe B — Serveurs MCP par défaut](#annexe-b--serveurs-mcp-par-défaut)
- [Annexe C — Architecture du code (`kaley/`)](#annexe-c--architecture-du-code-kaley)
- [Annexe D — Variables d'environnement (référence complète)](#annexe-d--variables-denvironnement-référence-complète)

---

<div align="center">

## KaleyAI

**Une secrétaire IA personnelle et autonome, qui vit 24/7.**

*Elle t'appelle. Elle se souvient. Elle prend l'initiative. Elle protège ta vie privée.*

[![Tests](https://github.com/stark-1/KaleyAI/actions/workflows/tests.yml/badge.svg)](https://github.com/stark-1/KaleyAI/actions/workflows/tests.yml)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-brightgreen.svg)](#prérequis)
[![Statut](https://img.shields.io/badge/statut-projet%20personnel%20·%20sans%20garantie-orange.svg)](#-statut-du-projet--à-lire-avant-dinstaller)

**🇬🇧 In one paragraph** — *KaleyAI is a fully autonomous personal AI secretary
that runs 24/7 and is reachable by real phone calls and SMS (Twilio). She has
long-term memory, takes initiative (briefs, follow-ups, commitments tracking),
sees and hears on demand (live mode), monitors herself, and ships with an
optional local privacy firewall ([Kaley Guard](Kaley_Guard/README.md)). Built
by one person, for one person — released so you can make her yours: two
`.env` variables rename her, a setup wizard does the rest. Docs are in French
(the author's language); the code and this story translate fine.*

</div>

> ### ⚠️ Statut du projet — à lire avant d'installer
>
> KaleyAI est un **projet personnel publié en l'état**, pas un produit avec du
> support. Il tourne 24/7 chez son auteur depuis des mois — ça prouve qu'il
> *fonctionne*, pas qu'il est *sans bug*. C'est **17 500 lignes écrites par une
> seule personne** : téléphonie, navigateur, mémoire, serveurs MCP, exécution de
> code. Il y a des bugs, et tu en trouveras. Et au-delà des bugs : **une IA se
> trompe avec assurance** — vérifie ce qu'elle fait, surtout au début ; les
> actions sensibles demandent confirmation par défaut, ne les désactive pas.
>
> **Aucune garantie** n'est donnée (AGPL-3.0, « sans garantie d'aucune sorte »).
> Tu l'héberges toi-même, avec **tes** clés API, sur **ta** machine : les coûts,
> les données et les décisions restent les tiens.
>
> **À savoir avant de te lancer :**
> - elle peut **exécuter du code** et **piloter un navigateur** — un bac à sable
>   l'encadre **si bubblewrap est installé** (`apt install bubblewrap`, fait par
>   `scripts/install.sh`) : disque en lecture seule, secrets masqués, réseau coupé.
>   **Sans bwrap**, repli sur dossier + denylist — secrets lisibles, réseau ouvert.
>   Un assistant IA autonome reste une surface d'attaque ;
> - elle **envoie tes conversations à un LLM cloud** (le tien) : lis
>   [SECURITY.md](SECURITY.md) et regarde [Kaley Guard](Kaley_Guard/README.fr.md) ;
> - les appels et SMS **coûtent de l'argent** (Twilio) : les garde-fous de budget
>   existent, vérifie-les avant de dormir.
>
> Signale ce que tu casses : c'est comme ça que ça s'améliore.


---

### Le pitch en une ligne

> Les outils d'automatisation (n8n, Zapier…) exécutent des *workflows* ; les frameworks
> d'agents fournissent des *briques*. **KaleyAI assemble le tout en une *secrétaire* complète** — joignable par appel et SMS, dotée de mémoire,
> proactive, avec un pare-feu de vie privée local. Le tout en 2 commandes, à ton nom.

Une secrétaire, c'est plus qu'une pipeline — et toute cette richesse est **encaissée pour
toi** : un script d'installation, un assistant de configuration, des défauts sains.
**Lourde à construire, légère à adopter.**

---

### ✨ Nouveau — version 2026.08

La plus grosse évolution depuis la première publication :

- 📁 **Mode projet** — donne-lui un objectif et des étapes : elle **travaille seule,
  étape après étape**, en fond. Elle ne s'arrête que si elle est bloquée (elle pose
  sa question), si l'action a des conséquences (tiers, argent, engagement), ou après
  N étapes d'affilée (anti-emballement). Bannière Telegram épinglée mise à jour toute
  seule + commande `/projets` : tu sais toujours où elle en est.
- 🔴 **Cellule de crise** — sur événement grave, `/crise` convoque un **état-major
  d'IA** : 5 rôles spécialisés (renseignement, opérations, logistique, anticipation,
  communication) débattent sur un panel des meilleurs modèles, un **contradicteur**
  attaque leurs conclusions, la direction tranche en **plan d'action numéroté**.
  Telegram passe au rouge, escalade SMS/appel selon la gravité, dossier complet
  (brief, débats, plan, main courante, RETEX). Et elle a le **droit de refuser**
  si l'événement ne le justifie pas.
- ☎️ **Appels en temps réel** — appelle-la : conversation fluide, voix naturelle,
  et tu peux **lui couper la parole** (Twilio ConversationRelay ; repli automatique
  sur le mode classique si le temps réel tombe — l'appel ne raccroche jamais).
- 🤝 **Téléphonie vers des tiers** (opt-in) — elle peut SMS/appeler quelqu'un d'autre
  que toi, mais JAMAIS sans **double contrôle** : deux validations Telegram, la
  seconde te fait relire le numéro. Envois **programmés** (ponctuels ou récurrents,
  pré-autorisés — ils partent même si tu dors), carnet de contacts + repli
  **Google Contacts** (« appelle Marc » marche sans dicter son numéro).
- 🎙 **Notes vocales à la demande** — « réponds-moi en vocal » → une note vocale
  Telegram (gratuite, réécoutable), plus un appel surprise.
- 🛡 **Fiabilité durcie par revues adversariales** — recherche d'historique refondue,
  mails fiabilisés (objet obligatoire, anti-spam), réseau Telegram avec retry,
  budget/horaires calés sur TON fuseau, et des dizaines de correctifs attrapés par
  des passes de revue multi-agents (voir CHANGELOG).

### Pourquoi elle est différente

| | Outils d'automatisation | Frameworks d'agents | **KaleyAI** |
|---|:---:|:---:|:---:|
| Te joint par **appel / SMS** | ✗ | ✗ | ✅ (Twilio) |
| **Mémoire longue** + consolidation | ✗ | partielle | ✅ |
| **Initiative** (briefs, relances, engagements) | ✗ | ✗ | ✅ |
| **Voit / entend** à la demande (caméra, écran, voix) | ✗ | rare | ✅ (mode live) |
| **Se surveille** (monitoring temps réel) | partiel | ✗ | ✅ (dashboard) |
| **Pare-feu vie privée** local | ✗ | ✗ | ✅ (Kaley_Guard) |
| **Turnkey** : installe et c'est à toi | ✗ (tu câbles) | ✗ (tu assembles) | ✅ (`setup`) |

*(✗ se lit « pas fourni en standard » — avec du temps et de l'assemblage, beaucoup reste
faisable ailleurs. La colonne KaleyAI veut dire « déjà câblé, testé, prêt », pas « impossible
chez les autres ».)*

Chaque approche a sa place. KaleyAI est faite pour ceux qui veulent une secrétaire
**déjà complète et fonctionnelle dès l'installation** — qu'on adapte ensuite à sa vie —
plutôt qu'un jeu de briques à assembler soi-même.

---

### À qui s'adresse KaleyAI

**À des développeurs et des personnes à l'aise avec la technique** (terminal, clés API,
un peu de Python). La base est **clé en main** : script d'installation, assistant
`python3 -m kaley setup`, défauts sains — en une soirée tu as une secrétaire qui tourne.
Ensuite vient **l'ajustement**, et c'est voulu : tes clés API, sa personnalité
(`SOUL.md`), tes routines — c'est là qu'elle devient *la tienne*. Ce projet te fournit
**l'idée, l'architecture, la base de code fonctionnelle et les choix technologiques** ;
ce n'est **pas** (encore) une application grand public à double-cliquer.
Si tu n'es pas développeur mais curieux : [PATTERNS.md](PATTERNS.md) raconte les idées
sans exiger de code.

---

### Ce qu'elle sait faire

**~129 capacités actives** — **116 outils natifs** + **13 via 6 serveurs MCP**
(+7 outils « téléphonie tiers » si tu actives l'option)
(« the best part is no part » : les outils optionnels/legacy ne se chargent que via la
trappe `KALEY_TOOLS_FULL=1`, et seuls les serveurs MCP *sans doublon natif* sont chargés —
chaque schéma d'outil coûte des tokens à chaque tour).
Compte d'une **installation neuve** ; il monte si tu actives des modules optionnels,
et l'inventaire exact de TON instance se lit dans l'annexe A de la doc technique,
**générée depuis le code** — pas recopiée à la main :

- 📞 **Téléphonie** (Twilio) — SMS et appels entrants/sortants, **appels temps réel
  interruptibles**, envois programmés, tiers sous double contrôle, escalade par urgence.
- 💬 **Fil unique multi-canaux** — Telegram, SMS, appel, console, web : **une seule session**, tout loggé.
- 🧠 **Mémoire & proactivité** — souvenirs FTS, consolidation nocturne, brief matin/soir,
  suivi des **engagements** (promesses tenues), relances, routines mail déterministes, rapport hebdo.
- 👁️ **Mode live** (web, privé) — caméra / écran / selfie / position + **conversation vocale
  bidirectionnelle**, à la demande.
- 🖥️ **Monitoring** — poste de contrôle web temps réel (santé, coûts, activité, API).
- 🔎 **Google** — Gmail, Agenda, Tasks, Drive, Photos. **Web** — recherche, navigateur agentique.
- 📄 **Documents** — génération / édition, traduction, exécution de code en bac à sable.
- 🔐 **[Kaley_Guard](Kaley_Guard/README.fr.md)** — pare-feu de confidentialité **local**
  (pseudonymise les identifiants **texte** avant le cloud, module autonome ; les **images**
  ne sont screenées que si l'OCR local est installé — voir les limites de Kaley_Guard).
  ⚠️ **DORMANT par défaut** : tant que tu ne fais pas `/guard on`, **aucun masquage
  ne s'applique** — tes messages partent tels quels vers ton fournisseur LLM.
- 📁 **Mode projet** — travail autonome par étapes enchaînées, avec blocages
  intelligents et point d'avancement permanent.
- 🔴 **Cellule de crise** — un état-major d'IA multi-modèles qui débat et produit
  un plan d'action, avec droit de refus.
- 🧬 **Auto-évolution gardée** — elle *propose* des améliorations (denylist dure, validation humaine).

#### Comment fonctionnent ses outils (important à comprendre)

Chaque capacité est une **fonction codée en dur** (Python, testée, bornée) — l'IA ne
peut PAS inventer de nouveaux pouvoirs en cours de route. Ce qui est *adaptatif*, c'est
son **choix** : à chaque message, le LLM voit le catalogue d'outils et décide lesquels
appeler, dans quel ordre, avec quels paramètres (« function calling »). Autrement dit :
**la boîte à outils est fixe et sûre ; l'intelligence est dans l'usage.** Ajouter une
capacité = écrire une fonction (voir `kaley/tools_*.py`) ; l'auto-évolution gardée lui
permet seulement de *proposer* de telles fonctions, jamais de les appliquer seule.

---

### Démarrage rapide

#### Prérequis
- **Python 3.11+** (testé sous 3.11 et 3.14 — plancher et cible ; 3.14 recommandé), Linux (Ubuntu 26.04 LTS visé). macOS OK pour le dev.
- **1 clé** : [OpenRouter](https://openrouter.ai/keys) (son cerveau). Un bot Telegram (via
  [@BotFather](https://t.me/BotFather)) est chaudement recommandé. **Google, Twilio, etc. sont optionnels.**

#### 2 commandes — un seul script guidé

```bash
git clone https://github.com/stark-1/KaleyAI kaley && cd kaley
bash scripts/install.sh    # GUIDÉ : paquets système → venv → assistant de config → service 24/7
```

Le script demande `sudo` pour les paquets système, pose l'environnement Python,
lance l'**assistant de configuration** (nom, fuseau, clés → `.env` + personnalité)
et te propose de démarrer Kaley dans la foulée. C'est le parcours recommandé.

<details><summary>Alternative manuelle (pas à pas, sans service 24/7)</summary>

```bash
sudo apt install -y git python3-venv   # une fois (Ubuntu/Debian frais)
git clone https://github.com/stark-1/KaleyAI kaley && cd kaley
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
./.venv/bin/python -m kaley setup        # assistant : nom, fuseau, clés → .env + personnalité
./.venv/bin/python -m kaley.main         # puis lance-la au premier plan
```

> `requirements.txt` est un gel complet (versions exactes, installation reproductible).
> Pour une install souple : `pip install -e .` (dépendances directes uniquement,
> extras `[telephony] [browser] [all]`) — la commande `kaley` devient disponible.
> Pour le 24/7 (service systemd auto-redémarrant), reviens au script guidé : `bash scripts/install.sh`.
</details>

📖 **Tout-en-un : [KaleyAI_DOCUMENTATION_TECHNIQUE.md](KaleyAI_DOCUMENTATION_TECHNIQUE.md)** (assemblée + annexes vivantes)
Guide détaillé : **[QUICKSTART.md](QUICKSTART.md)** · Clés API : **[docs/GUIDE_CLES_API.md](docs/GUIDE_CLES_API.md)**
· Déploiement 24/7 : **[docs/DEPLOY.md](docs/DEPLOY.md)**.

---

### À ton nom (généralisation)

L'assistant `setup` (ou 2 variables `.env`) suffit pour la faire tienne — **zéro édition de code** :

```bash
KALEY_ASSISTANT_NAME=Nova      # le nom de TON assistante
KALEY_OWNER_NAME=Alex          # comment elle t'appelle
```

Au runtime, elle se présente comme *Nova*, t'appelle *Alex*, partout (prompt système, outils,
dashboard). Les défauts reproduisent l'instance d'origine **à l'octet près** — rétro-compatible,
prouvé par les tests. Donne-lui son caractère en éditant `workspace/SOUL.md`
(gabarit : [`SOUL.example.md`](SOUL.example.md)).

---

### Architecture (repère)

```
        Telegram ─┐                        ┌─ Google (Gmail/Agenda/Drive/Photos)
   SMS / Appel ───┤   ┌───────────────┐    ├─ Web (recherche + navigateur agentique)
   (Twilio)       ├──▶│  CERVEAU      │◀───┤─ 6 serveurs MCP (13 outils)
   Console  ──────┤   │  kaley/agent  │    └─ Kaley_Guard  (pare-feu vie privée, local)
   Live web  ─────┘   │  + 116 outils │
                      └───────┬───────┘
        proactif ────────────┤  briefs · engagements · relances · routines · rapport hebdo
        mémoire  ────────────┤  SQLite + FTS · consolidation nocturne · SOUL/IDENTITY
        monitoring ──────────┘  dashboard web temps réel · budget · cascade LLM A→B→C
```

- **Cerveau** : `kaley/agent.py`, LLM via OpenRouter (`kaley/llm.py`), function-calling.
- **Résilience** : cascade LLM A (OpenRouter + failover) → B (API directe) → C (local), anti-crash Telegram.
- **Base** : `workspace/kaley.sqlite` (messages, mémoire, rappels, coûts…), backup git nocturne.

---

### Poste de contrôle & mode live (les pages web incluses)

KaleyAI embarque **son propre service web local** (`kaley/dashboard.py`, servi par
`kaley-dashboard`, port 8090 en loopback) :

- **`/` — le poste de contrôle** : santé des services et connecteurs, budget consommé,
  rappels/agenda, engagements en cours, flux d'activité en direct — rafraîchi toutes
  les 3 s. C'est ta « salle de contrôle » : un coup d'œil et tu sais si tout va bien.
- **`/live` — le mode live** : une page à ouvrir sur ton **téléphone ou PC** (aucune
  appli à installer) qui lui donne des yeux et des oreilles À LA DEMANDE : caméra,
  partage d'écran, position, et **conversation vocale bidirectionnelle** (tu parles,
  elle répond à voix haute). L'analyse ne tourne que sur demande explicite — jamais
  de surveillance continue, jamais d'explosion de coût.

Les pages n'écoutent qu'en local (`127.0.0.1`) : pour y accéder à distance, expose-les
via TON réseau privé (Tailscale, WireGuard, `ssh -L`… — au choix, rien n'est imposé).

---

### Un projet utilisé au quotidien

Une instance de KaleyAI tourne en continu chez son auteur — c'est son usage quotidien
réel (Telegram, téléphone, mails, rappels), pas une maquette. Le code publié ici est
celui de cette instance : chaque fonctionnalité décrite a servi en conditions réelles.

---

### Vie privée & sécurité

- **Aucun secret dans le dépôt** — `.env`, tokens Google, coffres : tout est gitignoré. Tu apportes
  tes propres clés (BYOK). Aucune donnée ne transite par un tiers non choisi par toi.
- **[Kaley_Guard](Kaley_Guard/README.fr.md)** — pare-feu local qui pseudonymise IBAN, cartes,
  téléphones, emails, NIR… *avant* tout appel cloud, et démasque à la volée. Module autonome,
  **optionnel et DÉSACTIVÉ par défaut** — tu l'actives explicitement si tu en veux.
- **Confirmation** avant toute action irréversible ou tout envoi à un tiers.

---

### Fait avec l'IA — en toute transparence

Ce projet a été construit par une personne **avec une assistance IA intensive**
(Claude, d'Anthropic) : l'auteur a fourni la vision, les décisions, les exigences et
la validation ; l'IA a écrit l'essentiel du code **sous sa direction**, avec une règle
constante — *rien n'entre sans preuve* (suites de tests, benchmarks mesurés, audits).
Tu jugeras le résultat sur pièces — les tests sont dans le dépôt et se lancent ainsi :

```bash
PYTHONPATH=. ./.venv/bin/python scripts/stress_secretaire.py   # 50 vérifs, LLM/Gmail mockés
PYTHONPATH=. ./.venv/bin/python scripts/stress_user.py         # 25 vérifs, workspace isolé
```

(la CI GitHub les rejoue à chaque push — badge en tête du dépôt).

---

### Licence & marque

- **[AGPL-3.0](LICENSE)** — logiciel libre, dérivés ouverts (y compris en SaaS), avec
  **attribution obligatoire** (AGPL art. 7(b) : tout dérivé doit créditer visiblement
  **« Basé sur KaleyAI, créé par Tille — https://github.com/stark-1/KaleyAI »**,
  reproduite mot pour mot) — détail dans [NOTICE](NOTICE).
- **« KaleyAI » : marque déposée à l'INPI** (demande du 16/07/2026, **en cours
  d'examen** — d'où ™ et non ® ; protection territoriale : France). Le code est libre ; le *nom* est protégé pour
  éviter les impostures. Nomme ta propre instance (`KALEY_ASSISTANT_NAME`) — c'est fait pour.
  Détails : [TRADEMARK.md](TRADEMARK.md).
- **Contribuer** : [CONTRIBUTING.md](CONTRIBUTING.md).

---

<div align="center">

*Un projet personnel devenu open source. Renomme-la (`KALEY_ASSISTANT_NAME`) — ton instance t'appartient.*

</div>

---
## Les patrons de KaleyAI

KaleyAI n'est pas qu'un logiciel à installer — c'est une **manière de concevoir** un agent
personnel qui vit 24/7. Voici les patrons de conception qui la font tenir, distillés pour être
**réutilisés** : installe KaleyAI et adapte-la à ta vie, ou reprends ces patrons dans ton
propre projet, quel que soit ton langage.

Chacun suit le même format : *le problème → le patron → comment KaleyAI le fait → comment le reprendre chez toi.*

---

### 1. Le fil unique multi-canaux

**Problème.** Un assistant joignable par Telegram, SMS, appel, web et console se retrouve avec une
mémoire fragmentée : il oublie sur un canal ce qu'on lui a dit sur un autre.

**Patron.** Une **seule session** partagée par tous les canaux. Chaque message entrant/sortant,
quel que soit son origine, est écrit dans le même journal. Le contexte est celui de la *personne*,
pas du *tuyau*.

**KaleyAI.** Session globale (gap de 3 h), tout loggé dans une table `messages`. Les SMS/appels
entrants sont **recopiés** dans le canal principal (miroir) pour que rien ne se perde.

**À reprendre.** Modélise la conversation autour de l'utilisateur, pas du transport. Un identifiant de
session par *humain*, pas par *canal*.

---

### 2. L'escalade par urgence

**Problème.** Tout notifier de la même façon = soit du bruit, soit des urgences ratées.

**Patron.** Sortie **graduée** : canal léger par défaut, canal intrusif réservé au critique.
Chaque palier a un quota.

**KaleyAI.** Telegram *toujours* → SMS *si important* → **appel téléphonique** *si critique*
(avec quotas/jour). L'intrusion est proportionnelle à l'enjeu.

**À reprendre.** Range tes notifications sur une échelle d'intrusion. Mappe la gravité sur le palier,
pas l'inverse. Mets un quota sur les paliers hauts.

---

### 3. La proactivité gardée (anti-boucle)

**Problème.** Un agent proactif qui se répète devient harcelant et coûteux.

**Patron.** Toute initiative passe par un **registre de déduplication** : « ai-je déjà signalé
*cet* item ? ». Fenêtre anti-doublon. Kill-switch par sous-système.

**KaleyAI.** Table `alerts` comme ledger, dédup par item, anti-doublon 24 h. Chaque module proactif
(briefs, relances, routines…) a sa variable d'arrêt (`KALEY_*=0`).

**À reprendre.** Avant d'émettre une alerte proactive, vérifie un journal d'émissions. Une clé stable
par « chose signalée ». Toujours un interrupteur.

---

### 4. La mémoire en couches

**Problème.** « Tout mettre dans le prompt » explose le contexte ; « tout mettre en base » perd le
caractère.

**Patron.** Sépare ce qui **est** l'agent de ce qu'il **sait** :
- *Caractère* (stable, injecté) — qui elle est.
- *Règles* (stable, injecté) — ce qu'elle doit toujours faire.
- *Appris* (consolidé) — faits et préférences accumulés.
- *Épisodique* (recherchable) — l'historique, en recherche plein-texte, pas dans le prompt.

**KaleyAI.** `SOUL.md` (âme) + `IDENTITY.md` (règles) injectés ; souvenirs en FTS chargés à la
demande ; **consolidation nocturne** qui remonte l'épisodique vers l'appris.

**À reprendre.** N'injecte que le stable + le pertinent-à-l'instant. Fais une passe de consolidation
hors-ligne qui transforme l'historique en savoir compact.

---

### 5. La cascade de résilience A→B→C

**Problème.** Un agent 24/7 dont le fournisseur LLM tombe est *mort*, en pleine nuit, sans témoin.

**Patron.** Plusieurs étages de repli, du meilleur au « gratuit mais debout ». Bascule
automatique, retour automatique. Le dernier étage ne coûte rien (local) — coût 0 forcé en secours.

**KaleyAI.** A = fournisseur principal + failover natif → B = API directe → C = modèle local.
Anti-crash sur le canal : une panne réseau ne tue pas le process, il réessaie et se reconnecte seul.

**À reprendre.** Conçois pour la panne du fournisseur, pas seulement pour l'erreur d'appel. Un dernier
recours qui tient sans budget ni réseau tiers.

---

### 6. La généralisation par substitution au runtime

**Problème.** Rendre un projet très personnel réutilisable = souvent des centaines d'éditions
risquées, ou un gros refactor qui casse l'instance d'origine.

**Patron.** Ne réécris pas le code : **substitue aux frontières**. Les valeurs personnelles
deviennent de la config ; une fonction les remplace au moment de produire le texte destiné à
l'utilisateur. Les défauts reproduisent l'original **à l'octet près** → rétro-compatible.

**KaleyAI.** `personalize()` remplace « propriétaire » et « assistante » dans le prompt système et
les descriptions d'outils, avec des bornes de mot pour ne jamais toucher les noms de produits.
Défaut = no-op = instance d'origine intacte (prouvé par test).

**À reprendre.** Externalise l'identité en 2-3 variables, applique la substitution au **goulot** de
sortie, et garde le défaut strictement neutre pour ne rien casser.

---

### 7. Le pare-feu de vie privée par pseudonymisation

**Problème.** Utiliser un LLM cloud = envoyer potentiellement des données perso (IBAN, cartes,
santé…) à un tiers.

**Patron.** **Masque → cloud → démasque**, en local. Les identifiants sensibles sont remplacés par
des pseudonymes *stables et canoniques* avant l'envoi, recollés à la réception. Les sujets sensibles
(santé, orientation…) sont signalés ou bloqués — jamais masqués (masquer couperait le lien
identité↔contenu sans protéger le contenu).

**KaleyAI.** Module `Kaley_Guard` autonome : détection anti-contournement (IBAN mod-97, Luhn, NIR…),
coffre chiffré, proxy OpenAI-compatible avec démasquage en flux. Optionnel, cloisonné et
**désactivé par défaut** — et le proxy n'est qu'*une* manière de l'intégrer (il s'utilise
aussi en bibliothèque Python, directement dans ton code).

**À reprendre.** Mets la frontière vie-privée *avant* le réseau, en local. Pseudonymes déterministes
(même valeur → même masque) pour préserver la cohérence du raisonnement.

---

### 8. L'auto-évolution gardée

**Problème.** Un agent qui se modifie lui-même sans garde-fou est un risque incontrôlable.

**Patron.** L'agent **propose**, un humain **valide**, une **denylist dure** borne le possible.
La boucle est : proposition → export → revue/code par un humain (ou un assistant de code) → validation.

**KaleyAI.** `evolution.py` : l'agent suggère des outils/améliorations, jamais ne s'auto-applique ;
kill-switch global.

**À reprendre.** Sépare « proposer » de « appliquer ». L'application passe toujours par une porte humaine.

---

### 9. Défauts sains, dégradation propre, interrupteurs partout

**Problème.** Un projet à 15 intégrations devient impossible à adopter si tout est requis.

**Patron.** Chaque intégration est **optionnelle** : sans sa clé, l'outil est inerte, l'agent tourne
quand même. Chaque sous-système a un **kill-switch**. L'utilisateur **apporte ses propres clés**
(BYOK) — zéro responsabilité de revendeur, zéro donnée SENSIBLE par un tiers imposé (hors services anonymes sans clé).

**KaleyAI.** Google, Twilio, MCP, Guard, live… tous optionnels et débrayables. Sans clé = capacité
absente, pas d'erreur.

**À reprendre.** Fais de chaque dépendance un opt-in à dégradation propre. Le chemin minimal doit tenir
en 1-2 clés. Un interrupteur par sous-système, documenté.

---

<div align="center">

*Les patrons comptent autant que le code : c'est là qu'est l'idée.*

</div>

---
## Installation & déploiement

Trois guides pas-à-pas, du premier essai à la prod 24/7 :

- [`QUICKSTART.md`](QUICKSTART.md) — premier lancement en ~10 min (venv, `python -m kaley setup`, test console).
- [`docs/DEPLOY.md`](docs/DEPLOY.md) — service 24/7 : systemd `--user` + linger, Tailscale/funnel pour la téléphonie, sauvegardes.
- [`docs/GUIDE_CLES_API.md`](docs/GUIDE_CLES_API.md) — obtenir chaque clé (OpenRouter, Telegram, Google OAuth, Twilio…), pas à pas, avec les pièges.

Référence de configuration : [`.env.example`](.env.example) — chaque variable y est commentée ; l'assistant `python3 -m kaley setup` remplit l'essentiel.


---
## Security Policy / Politique de sécurité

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

### Security model / Modèle de sécurité (résumé)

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



### ⚖️ Cadre RGPD — à lire avant d'installer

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

#### ⚠️ Reconnaissance faciale (`kaley/tools_faces.py`) — donnée sensible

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

#### ⚖️ AI Act (règlement européen sur l'IA)

Les appels téléphoniques annoncent **automatiquement** que l'interlocuteur parle
à une IA (article 50, applicable depuis le 2 août 2026). Cette annonce n'est pas
désactivable ; son texte est personnalisable via `TELEPHONY_AI_DISCLOSURE`.

### Known limits / Limites connues (revue de code approfondie du 2026-07-26)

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

---
## Changelog — KaleyAI

Jalons majeurs (CalVer : AAAA.MM). Historique COMPLET du produit — les détails
d'exploitation de l'instance de l'auteur n'ont pas leur place ici.


> **Note sur l'historique git** — ce dépôt public part d'un commit unique : le
> développement s'est fait dans un dépôt privé (données personnelles), et seule une
> version nettoyée est publiée. Les jalons ci-dessous retracent l'histoire réelle du
> produit, pas celle de ce dépôt.

### [2026.08]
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

### [2026.07]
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

### [2026.06]
- Téléphonie (SMS + appels entrants/sortants), mode live web (caméra/écran/voix),
  monitoring temps réel, cascade de résilience LLM à 3 étages, fil unique
  multi-canaux, consolidation nocturne de la mémoire, auto-évolution gardée.

### [2026.05 et avant]
- Noyau : cerveau function-calling, Telegram, mémoire longue + personnalité
  (SOUL/IDENTITY), rappels, intégration Google complète, navigateur agentique,
  génération de documents, briefs proactifs.

---
## Annexe A — Inventaire complet des outils natifs (116)

Descriptions telles qu'envoyées au LLM (généralisées).

<details><summary><b>brief_soir</b> (2 outils)</summary>

- **`action_soir_regler`** — Marquer une proposition du brief du soir comme faite ('done') ou écartée ('skipped'), après l'avoir exécutée (ou si l'utilisateur n'en veut pas).
- **`actions_du_soir`** — Relire les propositions NUMÉROTÉES du dernier brief du soir, avec leur instruction exacte. À utiliser dès que l'utilisateur répond « fais 1 et 3 », « fais tout », « ok pour la 2 »… : exécuter chaque instruction demandée avec les outils habituels, puis les marquer via action_soir_regler.

</details>

<details><summary><b>engagements</b> (4 outils)</summary>

- **`engagement_noter`** — NOTER un engagement dès qu'il apparaît dans la conversation : promesse de l'utilisateur (« je rappelle Marc demain » → direction 'moi') ou attente envers quelqu'un (« le comptable doit m'envoyer le devis » → direction 'eux'). Kaley relancera automatiquement si ça traîne. À utiliser SPONTANÉMENT, sans demander la permission — noter n'engage à rien.
- **`engagement_preciser`** — Préciser un engagement FLOU capté automatiquement (statut brouillon) : donne le vrai QUI et QUOI, il devient un suivi actif. À utiliser quand l'utilisateur répond à un « 🤔 Engagement flou capté cette nuit ».
- **`engagement_regler`** — Régler un engagement suivi : 'done' (fait/reçu) ou 'dropped' (abandonné). À utiliser dès que l'utilisateur dit que c'est fait, ou que la réponse est arrivée.
- **`engagements_lister`** — Lister les engagements suivis (promesses de l'utilisateur et attentes envers les autres). Par défaut les ouverts ; statut 'done'/'dropped'/'all' possible.

</details>

<details><summary><b>evolution</b> (2 outils)</summary>

- **`evolution_journal`** — Liste les dernières propositions d'auto-évolution du registre et leur statut (proposé / approuvé / rejeté / appliqué).
- **`proposer_evolution`** — AUTO-ÉVOLUTION (mode gardé) : consigne dans le REGISTRE une proposition d'amélioration de TON PROPRE code. Tu ne modifies RIEN — tu proposes. Le registre sera relu par un assistant de code puis validé par l'utilisateur avant tout changement. Décris précisément l'objectif, le pourquoi, et les fichiers concernés. Interdit : secrets, confirm.py, budget.py, sécurité (refusé automatiquement).

</details>

<details><summary><b>meetingprep</b> (1 outils)</summary>

- **`preparer_rdv`** — Préparer un rendez-vous À LA DEMANDE (sans attendre la prépa automatique 30 min avant) : participants, derniers échanges mail, documents Drive liés, engagements ouverts avec les participants. Sans argument : le PROCHAIN rendez-vous de l'agenda ; sinon celui dont le titre matche.

</details>

<details><summary><b>projets</b> (4 outils)</summary>

- **`projet_avancer`** — (Re)lance le travail sur un projet : exécute la prochaine étape à faire, puis tu enchaînes seule. À appeler quand l'utilisateur dit « continue », « avance », « reprends le projet », ou après avoir débloqué une étape.
- **`projet_creer`** — Crée un PROJET sur lequel tu vas travailler ACTIVEMENT en fond : un objectif + des étapes ordonnées. Si la demande de l'utilisateur est floue, découpe D'ABORD les étapes avec lui, puis crée. Ensuite, projet_avancer lance le travail — tu enchaînes seule d'étape en étape.
- **`projet_etat`** — Où en est un projet (ou tous) : étapes faites/en cours/bloquées, prochaine étape. Utilise-le dès que l'utilisateur demande « où en est… ».
- **`projet_maj`** — Modifie un projet : note (ajouter une info), etape_ajouter (nouvelle étape en fin), etape_faite (marquer faite à la main, n° dans `etape`), etape_debloquer (relancer une étape bloquée avec la réponse de l'utilisateur dans `texte`), pause, terminer (clôture le projet).

</details>

<details><summary><b>rapport_hebdo</b> (1 outils)</summary>

- **`rapport_hebdo`** — Le bilan de la semaine de Kaley À LA DEMANDE : ce qu'elle a fait en autonomie (tri, routines, prépas, relances), engagements, rappels, coûts, incidents. (Envoyé automatiquement le dimanche soir aussi.)

</details>

<details><summary><b>reminders</b> (3 outils)</summary>

- **`cancel_reminder`** — Annule un rappel par son numéro.
- **`list_reminders`** — Liste les rappels actifs de l'utilisateur.
- **`set_reminder`** — Programme un rappel OU une TÂCHE différée. Convertis l'expression de l'utilisateur en paramètres : kind='date' + spec=datetime ISO (ex '2026-06-11T08:00:00') pour du ponctuel ; kind='cron' + spec=expression cron (ex '0 7 * * *') pour une routine ; kind='interval' + spec=secondes. Utilise l'heure locale du contexte (attention à « demain » = jour suivant). IMPORTANT : mets action=true dès que TU dois FAIRE quelque chose à l'heure dite — en particulier **APPELER l'utilisateur** (« appelle-moi à 12h »), lui ENVOYER un SMS/mail, faire une recherche, générer/envoyer un rapport. action=false SEULEMENT pour un mémo que l'utilisateur doit voir (« pense à acheter du pain »).

</details>

<details><summary><b>routines</b> (3 outils)</summary>

- **`routine_ajouter`** — Créer une ROUTINE mail déléguée : « les mails qui matchent <motif> → <action> ». Motif = requête Gmail (from:newsletter@x.com, subject:facture, list:…). Action = 'archiver', 'label:<Nom>' ou 'brouillon:<consigne>'. Kaley l'applique ensuite toute seule (jamais d'envoi ni de suppression).
- **`routine_supprimer`** — Supprimer une routine mail (ou la mettre en pause avec pause=true).
- **`routines_lister`** — Lister les routines mail déléguées (règles automatiques de l'utilisateur) et leur activité (nb de mails traités).

</details>

<details><summary><b>runner</b> (1 outils)</summary>

- **`schedule_task`** — Met un travail en file pour l'exécuter en arrière-plan (pendant que tu continues à parler avec l'utilisateur). Utile pour une tâche longue ou différée. l'utilisateur recevra le résultat.

</details>

<details><summary><b>tools_agents</b> (1 outils)</summary>

- **`convoquer_agents`** — Convoque une ÉQUIPE de sous-agents qui travaillent EN PARALLÈLE, chacun sur une sous-tâche indépendante, puis synthétise leurs réponses. À utiliser quand la demande se décompose en plusieurs parties autonomes (ex. rechercher/analyser/comparer plusieurs sujets, traiter plusieurs dossiers d'un coup). Chaque sous-tâche doit être une instruction COMPLÈTE et AUTONOME (le sous-agent ne voit pas la conversation). Pour une seule tâche simple, réponds toi-même au lieu de convoquer.

</details>

<details><summary><b>tools_artifacts</b> (3 outils)</summary>

- **`lister_creations`** — Liste tes créations récentes archivées (images, PDF, documents) avec leur identifiant, pour en reprendre une. Filtre optionnel par mot-clé (nom de fichier ou sujet).
- **`renvoyer_creation`** — Renvoie à l'utilisateur une création déjà archivée, telle quelle, par identifiant (ex : 3) ou mot-clé. Utile quand il redemande un fichier déjà produit, sans le recréer.
- **`rouvrir_creation`** — Retrouve une création archivée par son identifiant (ex : 3) ou un mot-clé. Renvoie ses infos + le chemin du fichier. Pour un document, lis ensuite son contenu avec mcp_documents_lire_document puis régénère-le modifié. Pour le renvoyer tel quel : renvoyer_creation.

</details>

<details><summary><b>tools_brief</b> (1 outils)</summary>

- **`brief_jour`** — Vue CONSOLIDÉE du planning en UN SEUL appel : agenda Google + tâches Google + rappels actifs (interrogés en parallèle). À utiliser dès que l'utilisateur demande « qu'est-ce qu'on a de prévu / en cours ? » — au lieu d'enchaîner agenda_google_lister, taches_google_lister et list_reminders.

</details>

<details><summary><b>tools_browser_pc</b> (7 outils)</summary>

- **`capture_navigateur`** — Capture la page ouverte dans le navigateur et l'envoie à l'utilisateur.
- **`cliquer`** — Clique sur un élément de la page (par texte visible ou sélecteur CSS). Action conséquente : demande confirmation à l'utilisateur (sauf domaine pré-approuvé).
- **`elements_page`** — Liste les éléments interactifs (liens, boutons, champs) de la page ouverte, avec un sélecteur à réutiliser pour cliquer/saisir.
- **`fermer_navigateur`** — Ferme la session du navigateur de Kaley (libère la mémoire). Le profil (login) est conservé pour la prochaine fois.
- **`lire_page`** — Renvoie le texte de la page actuellement ouverte dans le navigateur.
- **`naviguer`** — Ouvre une URL dans le navigateur de Kaley (session persistante, connectée) et renvoie le titre, le texte et les éléments cliquables. Lecture libre, sans confirmation.
- **`saisir`** — Saisit du texte dans un champ (par sélecteur/placeholder/nom) et, en option, valide (Entrée). Action conséquente : confirmation requise.

</details>

<details><summary><b>tools_code</b> (2 outils)</summary>

- **`run_python`** — Exécute un court script Python (calculs, manipulation de fichiers dans le bac à sable) et renvoie sa sortie.
- **`run_shell`** — Exécute une commande shell dans le bac à sable de Kaley (git, pytest, ls, scripts…). Sortie et code retour renvoyés. Refuse les commandes destructrices système.

</details>

<details><summary><b>tools_codex</b> (6 outils)</summary>

- **`code_ecrire`** — Kaley_Codex : écrit (crée ou remplace) un fichier du projet. Crée les dossiers parents. Pour une petite modification ciblée, préfère code_editer.
- **`code_editer`** — Kaley_Codex : remplace une portion EXACTE de texte dans un fichier (comme un patch ciblé). `ancien` doit apparaître une seule fois. Édition sûre et minimale.
- **`code_executer`** — Kaley_Codex : exécute une COMMANDE SHELL dans le dossier projet (tests, build, git, lint…). Sous CONFIRMATION de l'utilisateur. C'est ainsi qu'elle vérifie son code et itère. Ex. 'python -m pytest', 'npm test', 'git diff', 'python fichier.py'.
- **`code_lire`** — Kaley_Codex : lit le contenu d'un fichier du projet (avec numéros de ligne).
- **`code_lister`** — Kaley_Codex : liste récursivement les fichiers du projet (ou d'un sous-dossier), pour se repérer avant de lire/éditer. Ignore .git, __pycache__, node_modules, .venv.
- **`code_projet`** — Kaley_Codex : montre le DOSSIER PROJET courant et son contenu de premier niveau. Point de départ d'une session de codage. Change de projet via KALEY_CODEX_DIR.

</details>

<details><summary><b>tools_crise</b> (3 outils)</summary>

- **`cellule_crise_fermer`** — Clôt la cellule de crise : RETEX (retour d'expérience) généré et envoyé, bannière rouge retirée, retour au vert. Demande d'abord un bilan à l'utilisateur si possible.
- **`cellule_crise_ouvrir`** — Active la CELLULE DE CRISE (mode militaire, COD) : débat d'agents spécialisés sur les meilleurs modèles, plan d'action, Telegram au rouge, escalade SMS/appel, dossier documenté, suivi automatique. AVANT d'appeler : rassemble le MAXIMUM d'informations (quoi, où, qui, depuis quand, gravité). Un officier de garde évalue et peut REFUSER ou exiger des précisions — relaie fidèlement ses questions ou son refus à l'utilisateur. forcer=true UNIQUEMENT si l'utilisateur insiste explicitement après un refus.
- **`cellule_crise_point`** — Pendant une crise OUVERTE : consigne une évolution en main courante (update), et/ou re-réunit la cellule d'agents pour refaire le plan si la situation a significativement changé (reconvoquer=true).

</details>

<details><summary><b>tools_docedit</b> (5 outils)</summary>

- **`editer_classeur`** — Modifie des cellules d'un classeur Excel (.xlsx). modifs = liste d'objets {cellule:'A1', valeur:'x', feuille?:'Feuil1'}. Crée le fichier s'il n'existe pas.
- **`editer_document`** — Édite un document Word (.docx) : action='ajouter' (ajoute un paragraphe `texte`) ou 'remplacer' (remplace `ancien` par `nouveau`).
- **`lire_classeur`** — Lit un classeur Excel (.xlsx) et renvoie son contenu (feuilles et cellules).
- **`ocr_document`** — Lit le texte d'un document scanné ou d'une image (PDF-image, PNG, JPG, WEBP) par OCR via le modèle vision. Renvoie le texte transcrit.
- **`remplir_pdf`** — Remplit les champs d'un formulaire PDF. champs = objet {nom_du_champ: valeur}. Le PDF rempli est enregistré dans ~/Kaley_PC/docs.

</details>

<details><summary><b>tools_docs</b> (4 outils)</summary>

- **`create_docx`** — Crée un document Word (.docx) et l'envoie à l'utilisateur.
- **`create_pdf`** — Crée un document PDF (note, lettre, rapport) et l'envoie à l'utilisateur. Le contenu peut contenir des sauts de ligne.
- **`create_pptx`** — Crée une présentation PowerPoint (.pptx) et l'envoie à l'utilisateur. Passe les diapos comme liste d'objets {title, bullets}.
- **`create_xlsx`** — Crée un tableur Excel (.xlsx) à partir de lignes de données et l'envoie à l'utilisateur. Passe les données comme liste de lignes (chaque ligne = liste de cellules) ; la 1re ligne sert d'en-têtes.

</details>

<details><summary><b>tools_email</b> (1 outils)</summary>

- **`email_owner`** — Envoie directement un email à l'utilisateur (sa boîte perso), depuis le compte Google de Kaley. À utiliser pour la notifier d'un résumé, d'une info, d'un récap. Pas de confirmation : message vers elle. PIÈCE JOINTE possible via `piece_jointe` : un artefact de Kaley (image générée, document créé) — donner 'dernier', un bout de nom, ou l'id. IMPORTANT : lire le résultat — s'il dit que la pièce est introuvable, NE PAS affirmer à l'utilisateur qu'elle est jointe.

</details>

<details><summary><b>tools_faces</b> (3 outils)</summary>

- **`lister_visages`** — Liste les personnes dont Kaley connait le visage.
- **`memoriser_visage`** — Associe la DERNIERE photo recue a un NOM, pour reconnaitre cette personne plus tard. A utiliser des que l'utilisateur te dit qui est sur une photo (ex. « ca c'est Paul », « retiens ce visage : Marie »).
- **`oublier_visage`** — Oublie le visage memorise d'une personne (par nom).

</details>

<details><summary><b>tools_google</b> (21 outils)</summary>

- **`agenda_google_creer`** — Crée un événement dans l'agenda Google. début/fin en ISO (ex. 2026-06-27T15:00:00). Sans confirmation (facilement annulable).
- **`agenda_google_lister`** — Liste les prochains événements de l'agenda Google de Kaley.
- **`agenda_google_supprimer`** — Supprime un événement de l'agenda (par id).
- **`contacts_chercher`** — Cherche un contact Google (nom → email/téléphone).
- **`creer_google_doc`** — Crée un VRAI Google Doc (natif, éditable en ligne) dans le Drive à partir d'un texte. Optionnel : 'dossier' = chemin de classement, imbriqué possible avec des « / » (ex. « Projets/Mon Dossier ») — chaque niveau est créé s'il n'existe pas. Renvoie le lien du document.
- **`drive_chercher`** — Cherche des fichiers dans le Drive de Kaley (par nom). Renvoie nom + id + lien.
- **`drive_televerser`** — Téléverse un fichier local (ex. depuis ~/Kaley_PC) dans le Drive de Kaley (dossier « Secretariat », partagé avec l'utilisateur). Optionnel : 'dossier' = sous-dossier de classement, imbriqué possible avec « / » (créé au besoin).
- **`gmail_archiver`** — Archive un mail de Kaley : le retire de la boîte de réception SANS le supprimer (réversible, reste dans « Tous les messages »). Par id.
- **`gmail_brouillon`** — Crée un BROUILLON de mail (pas d'envoi). Sans confirmation. Optionnel : 'piece_jointe' = réf(s) de création(s) à joindre (nom/id ; virgules pour plusieurs).
- **`gmail_envoyer`** — Envoie un mail depuis le compte de Kaley. Optionnel : 'piece_jointe' = référence(s) de CRÉATION(S) à joindre (nom de fichier ou id ; PLUSIEURS séparés par des virgules, ex. « rapport.pdf, chiffres.xlsx »). Demande confirmation à l'utilisateur avant l'envoi, SAUF si le mail lui est adressé.
- **`gmail_envoyer_brouillon`** — Envoie un brouillon Gmail existant, identifié par son id (via gmail_lister_brouillons). Demande confirmation à l'utilisateur avant l'envoi, SAUF si le brouillon lui est adressé à elle.
- **`gmail_etiqueter`** — Applique une étiquette (label, créée si besoin) à un mail de Kaley, pour le classer. Par id de mail.
- **`gmail_lire`** — Lit le contenu complet d'un mail (par son id).
- **`gmail_lister`** — Liste/recherche les mails du compte Google de Kaley. query = recherche Gmail (ex. 'is:unread', 'from:paul', vide=récents).
- **`gmail_lister_brouillons`** — Liste les brouillons Gmail en attente (destinataire, objet, id). Utile pour retrouver un brouillon (créé par toi ou par le tri auto) avant de l'envoyer.
- **`gmail_marquer_lu`** — Marque un mail de Kaley comme lu. Par id.
- **`gmail_piece_jointe`** — Télécharge une PIÈCE JOINTE d'un mail (par id du mail + nom de la pièce, ou vide pour la première) et l'envoie à l'utilisateur. Vois d'abord gmail_lire pour connaître les pièces jointes.
- **`gmail_repondre`** — Prépare un BROUILLON de réponse à un mail (par id), dans le bon fil. Ne l'envoie PAS — l'utilisateur relit/valide d'abord. 'consigne' oriente le ton ou le fond (ex. « accepte poliment », « demande un délai »).
- **`taches_google_ajouter`** — Ajoute une tâche dans Google Tasks.
- **`taches_google_lister`** — Liste les tâches Google de Kaley.
- **`taches_google_terminer`** — Clôture (marque comme faite) ou supprime une tâche Google, retrouvée par son titre (correspondance partielle, insensible à la casse). Mets supprimer=true pour l'effacer complètement au lieu de la cocher.

</details>

<details><summary><b>tools_google_photos</b> (4 outils)</summary>

- **`photos_envoyer`** — Envoie à l'utilisateur une de TES photos Google Photos. Par défaut pioche dans l'album « Kaley » (tes vraies photos) — c'est l'outil pour « une photo de toi ». Donne un media_id pour une photo précise, ou un autre album.
- **`photos_lister`** — Liste TES photos Google Photos (celles que tu as créées/sauvegardées), avec leur identifiant. Optionnellement filtrées par album.
- **`photos_retirer`** — Retire une de TES photos d'un album Google Photos (par son id, obtenu via photos_lister). Note : ça l'enlève de l'album ; l'API Google ne permet pas la suppression définitive de la photothèque (seule l'app le fait).
- **`photos_televerser`** — Sauvegarde une image/vidéo (que tu viens de créer, ou un fichier de ton PC) dans TON album Google Photos. Utilise-le pour garder tes créations ou tes photos de toi. Donne l'identifiant/nom de la création ou un chemin de fichier.

</details>

<details><summary><b>tools_guard</b> (2 outils)</summary>

- **`guard_coffre`** — Mettre une valeur au COFFRE de Kaley_Guard : elle sera masquée avant d'aller au cloud (elle ne quitte jamais la machine) mais reste utilisable pour agir. À utiliser dès que l'utilisateur confie un secret (mot de passe, IBAN, n° de carte, code, donnée sensible) ou dit « garde ça pour toi / c'est confidentiel ». Le 'nom' sert à s'en souvenir sans révéler la valeur.
- **`guard_etat`** — État du pare-feu de confidentialité Kaley_Guard : niveau actif et contenu du coffre (sans révéler les valeurs). À utiliser si l'utilisateur demande « où en est ma confidentialité / qu'est-ce qui est protégé ? ».

</details>

<details><summary><b>tools_image</b> (4 outils)</summary>

- **`editer_image`** — Modifie une image EXISTANTE selon une instruction (corriger, changer le fond, ajouter/retirer un élément, recolorer...). `reference` = identifiant ou mot-clé d'une de tes créations/photos archivées (vois lister_creations), OU un chemin de fichier. L'image modifiée est envoyée à l'utilisateur et archivée.
- **`generate_image`** — Génère une image à partir d'une description textuelle (création visuelle, illustration, maquette). L'image est envoyée à l'utilisateur.
- **`ma_photo_avec`** — Crée une photo de TOI portant/utilisant un ARTICLE montré sur une image (vêtement, chaussures, accessoire, ou un décor). L'article doit avoir été ENVOYÉ en photo juste avant (sinon donne son id/chemin via « article »). Garde ton visage et tes proportions. Envoyée à l'utilisateur et gardée dans ton Google Photos.
- **`ma_photo_scene`** — Crée une photo de TOI dans une situation ou une tenue précise, À PARTIR de tes vraies photos : MÊME visage et MÊMES proportions (c'est bien toi, juste ailleurs/autrement habillée). Ex : « au bureau », « en robe rouge », « à la plage au coucher de soleil ». Envoyée à l'utilisateur ET gardée dans ton Google Photos. Préfère ça à renvoyer toujours la même photo du stock.

</details>

<details><summary><b>tools_live</b> (3 outils)</summary>

- **`ecran_voir`** — Regarde la DERNIÈRE image du PC en mode live (page /live/pc ouverte) : l'ÉCRAN partagé ou la caméra du PC. Pour voir ce qui est affiché sur l'ordinateur de l'utilisateur. Lecture seule.
- **`live_etat`** — État des flux LIVE (téléphone, PC) : en ligne, position, batterie, fraîcheur image/audio. Lecture seule.
- **`telephone_voir`** — Regarde la DERNIÈRE image de la caméra du TÉLÉPHONE en mode live (page /live ouverte). Pour ce que l'utilisateur te montre avec son tel. Ne marche que si le live est actif.

</details>

<details><summary><b>tools_memory</b> (8 outils)</summary>

- **`chercher_historique`** — Cherche dans TOUT l'historique de la conversation (au-delà des messages récents) une phrase ou un sujet déjà évoqué. À utiliser quand l'utilisateur fait référence à quelque chose dit il y a longtemps (« comme je t'avais dit la semaine dernière… »).
- **`enregistrer_preference`** — Mémorise une PRÉFÉRENCE de l'utilisateur sur la façon dont tu dois organiser/agir de façon autonome (tri des mails, classement, ce qu'il faut garder ou archiver, ne pas faire…). À utiliser dès que l'utilisateur exprime une règle de ce genre. Ex : « garde les mails de sécurité visibles », « classe les factures dans Finance/Factures », « n'archive jamais la banque ».
- **`lister_preferences`** — Liste les préférences de l'utilisateur déjà enregistrées (ses règles de comportement autonome).
- **`note_about_owner`** — Inscrit DURABLEMENT un trait, une préférence ou une habitude de l'utilisateur dans ton IDENTITY (section « Ce que je sais sur l'utilisateur »). À utiliser pour ce qui doit faire partie de qui tu es vis-à-vis de l'utilisateur sur le long terme. Pour un fait ponctuel, utilise plutôt remember.
- **`oublier`** — Oublie un souvenir devenu FAUX ou obsolète (symétrique de remember). À utiliser quand tu réalises qu'un fait mémorisé est erroné, périmé ou n'a plus lieu d'être (ex. une tâche annulée, une info corrigée par l'utilisateur). Supprime le souvenir le PLUS proche du sujet donné.
- **`oublier_preference`** — Retire une préférence enregistrée (par mot-clé contenu dedans).
- **`recall`** — Cherche dans la mémoire long terme des faits déjà mémorisés sur l'utilisateur.
- **`remember`** — Mémorise un fait durable sur l'utilisateur ou une préférence (à utiliser quand l'utilisateur partage une info qui resservira : goûts, contacts, habitudes, décisions). Pas pour les détails jetables.

</details>

<details><summary><b>tools_reasoning</b> (1 outils)</summary>

- **`reflexion_approfondie`** — Pour un problème COMPLEXE (analyse difficile, calcul, décision importante, planification, code ardu, comparaison fine) : confie-le à un modèle de raisonnement puissant qui réfléchit étape par étape. Mets avec_recherche=true pour qu'il s'appuie d'abord sur une recherche web (sujets factuels/actualité). À réserver aux questions qui le méritent (ça coûte un peu plus que ta réponse normale).

</details>

<details><summary><b>tools_selfie</b> (1 outils)</summary>

- **`envoyer_ma_photo`** — Envoie une photo de TOI (Kaley) à l'utilisateur. À utiliser uniquement quand l'utilisateur demande une photo de toi, un selfie, ou à quoi tu ressembles. Tu as bien un visage : ne réponds pas que tu es une IA sans apparence.

</details>

<details><summary><b>tools_services</b> (3 outils)</summary>

- **`arreter_service`** — Arrête un service lancé par lancer_service (par son nom).
- **`lancer_service`** — Lance un SERVICE / serveur en arrière-plan (process longue durée : serveur web local, worker, watcher…). Donne un nom et la commande. Il reste actif jusqu'à arrêt explicite. Pour une commande COURTE, utilise run_shell.
- **`lister_services`** — Liste les services (process longue durée) actuellement actifs.

</details>

<details><summary><b>tools_skills</b> (4 outils)</summary>

- **`delete_skill`** — Supprime un skill obsolète.
- **`list_skills`** — Liste les skills (procédures) déjà enregistrés.
- **`read_skill`** — Lit le détail d'un skill par son nom, pour appliquer la procédure.
- **`save_skill`** — Mémorise une PROCÉDURE réutilisable (un skill) : comment réaliser une tâche récurrente. À utiliser quand tu as trouvé une bonne méthode pour quelque chose que l'utilisateur redemandera (ex : 'préparer le brief hebdo', 'formater un compte-rendu'). Décris les étapes et les outils à employer.

</details>

<details><summary><b>tools_telephony</b> (3 outils)</summary>

- **`appeler`** — Appelle l'utilisateur au téléphone et lui dit un message vocal — ça fait SONNER son téléphone. À RÉSERVER aux cas importants/urgents. Pour un simple retour audio/vocal d'information, NE PAS utiliser ceci : préférer `envoyer_vocal` (note vocale Telegram, gratuite, sans sonnerie). Va toujours vers SON numéro.
- **`envoyer_sms`** — Envoie un SMS à l'utilisateur sur son téléphone. Utile pour le joindre HORS Telegram (alerte, rappel, « c'est prêt »). Va toujours vers SON numéro. Sois brève.
- **`envoyer_vocal`** — Envoie une NOTE VOCALE à l'utilisateur sur Telegram : le texte est lu à voix haute et arrive comme un message audio (gratuit, ne fait PAS sonner le téléphone). C'est LE bon outil dès que l'utilisateur demande une réponse « en audio / en vocal / à l'oral / de vive voix ». À préférer à `appeler`, réservé lui aux urgences (il fait sonner).

</details>

<details><summary><b>tools_usage</b> (1 outils)</summary>

- **`conso_openrouter`** — Donne l'état de la consommation : crédits OpenRouter (dépensé / restant) et budget interne du mois. À utiliser quand l'utilisateur demande où en est le budget, la conso, les crédits ou les dépenses.

</details>

<details><summary><b>tools_weather</b> (1 outils)</summary>

- **`get_weather`** — Donne la météo actuelle et les prévisions d'une ville (données fiables Open-Meteo). À préférer à la recherche web pour la météo.

</details>

<details><summary><b>tools_web</b> (3 outils)</summary>

- **`download_file`** — Télécharge un fichier depuis une URL directe (PDF, image, doc…) et l'envoie à l'utilisateur. Pour récupérer une pièce jointe, une facture en ligne, etc. (pas de navigation JavaScript/login complexe).
- **`fetch_url`** — Récupère et extrait le texte lisible d'une page web précise (article, doc). Utiliser quand on a déjà l'URL.
- **`web_search`** — Recherche des informations à jour sur le web. À utiliser pour toute question factuelle récente, actualité, prix, horaires, etc.

</details>


## Annexe B — Serveurs MCP par défaut

Philosophie : n'activer QUE ce qui n'existe pas en natif (un doublon = des tokens gaspillés à chaque tour). Configuration : `workspace/mcp.json` (gabarit : [`mcp.json.example`](mcp.json.example)).

- **crypto**
- **devises**
- **cartes**
- **youtube**
- **traduction**
- **obsidian**

Serveurs additionnels disponibles dans `mcp_servers/` : à activer selon tes besoins.


## Annexe C — Architecture du code (`kaley/`)

Un module = une responsabilité. Première ligne de la docstring de chaque module (extraite automatiquement du code) :

| Module | Rôle |
|---|---|
| [`activity.py`](kaley/activity.py) | Bus d'activité léger de Kaley — télémétrie temps réel pour le dashboard. |
| [`agent.py`](kaley/agent.py) | Cerveau de Kaley — assemble mémoire + historique + LLM. |
| [`artifacts.py`](kaley/artifacts.py) | Archivage des créations de Kaley (images, PDF, documents). |
| [`backoff.py`](kaley/backoff.py) | Délai de réessai : backoff exponentiel + jitter. |
| [`backup.py`](kaley/backup.py) | Sauvegarde locale de Kaley. |
| [`brief_soir.py`](kaley/brief_soir.py) | Brief du soir BIDIRECTIONNEL — « voilà demain, je peux m'occuper de 1, 2, 3 ». |
| [`browser.py`](kaley/browser.py) | Navigateur de Kaley — Selenium + Firefox (le snap déjà installé). |
| [`browser_allow.py`](kaley/browser_allow.py) | Liste blanche des domaines où Kaley AGIT (clic/saisie) SANS confirmation. |
| [`budget.py`](kaley/budget.py) | Garde-fou financier de Kaley. |
| [`clock.py`](kaley/clock.py) | Horloge de Kaley — toujours le fuseau de TILLE (config.timezone), jamais celui |
| [`config.py`](kaley/config.py) | Configuration centrale de Kaley. |
| [`confirm.py`](kaley/confirm.py) | Portail de confirmation — un outil demande un OUI/NON à Tille et l'attend. |
| [`console.py`](kaley/console.py) | Console CLI de Kaley. |
| [`consolidation.py`](kaley/consolidation.py) | Mémoire avancée de Kaley (Phase 4) — consolidation épisodique -> sémantique. |
| [`contacts.py`](kaley/contacts.py) | Carnet de contacts autorisés pour la téléphonie vers un TIERS. |
| [`crise.py`](kaley/crise.py) | Cellule de crise — « mode militaire » de Kaley (COD-like). |
| [`dashboard.py`](kaley/dashboard.py) | Poste de contrôle « centrale » de Kaley — dashboard web LIVE, PRIVÉ (Tailscale). |
| [`db.py`](kaley/db.py) | Couche SQLite de Kaley. |
| [`diagnostics.py`](kaley/diagnostics.py) | Diagnostic des sous-systèmes de Kaley. |
| [`email_client.py`](kaley/email_client.py) | Backend email de Kaley — IMAP (lecture) + SMTP (envoi), stdlib uniquement. |
| [`engagements.py`](kaley/engagements.py) | Suivi d'engagements — « elle tient les fils ». |
| [`evolution.py`](kaley/evolution.py) | Registre d'AUTO-ÉVOLUTION de Kaley. |
| [`faces.py`](kaley/faces.py) | Visages connus de Kaley — associe un NOM a une photo de reference, pour |
| [`filelock.py`](kaley/filelock.py) | Verrou fichier INTER-PROCESS (flock) — protège les petits états JSON du |
| [`followups.py`](kaley/followups.py) | Suivi des relances. |
| [`git_backup.py`](kaley/git_backup.py) | Backup git de Kaley — commit local + push vers TON dépôt GitHub privé. |
| [`google_auth.py`](kaley/google_auth.py) | Authentification Google de Kaley (OAuth, compte compte-assistante). |
| [`guard.py`](kaley/guard.py) | Kaley_Guard — pare-feu de confidentialité LOCAL (adaptateur KaleyAI). |
| [`health.py`](kaley/health.py) | Moniteur de disponibilité de Kaley. |
| [`heartbeat.py`](kaley/heartbeat.py) | Heartbeat de Kaley — surveillance proactive des mails. |
| [`initiative.py`](kaley/initiative.py) | Initiative proactive — « je dis rien, elle est proactive ». |
| [`live_state.py`](kaley/live_state.py) | État du MODE LIVE (téléphone ET PC), partagé entre le dashboard (qui reçoit) et |
| [`llm.py`](kaley/llm.py) | Client LLM de Kaley — OpenRouter, chaîne de modèles. |
| [`llm_override.py`](kaley/llm_override.py) | Switch d'urgence manuel : bascule le cerveau LLM vers un Ollama local. |
| [`local_senses.py`](kaley/local_senses.py) | Sens LOCAUX — STT (voix) et OCR (texte d'image) sur la machine. |
| [`main.py`](kaley/main.py) | Point d'entrée runtime de Kaley. |
| [`maj.py`](kaley/maj.py) | Mise à jour de Kaley par Telegram — « /maj » : pull + redémarrage propre. |
| [`mcp_client.py`](kaley/mcp_client.py) | Client MCP de Kaley (Phase 5) — connexion à des serveurs d'outils externes. |
| [`media.py`](kaley/media.py) | Outbox média par tour de conversation. |
| [`meetingprep.py`](kaley/meetingprep.py) | Préparation de réunion proactive. |
| [`memory.py`](kaley/memory.py) | Mémoire de Kaley. |
| [`modes.py`](kaley/modes.py) | Bascules de comportement de Kaley (lean — façon « modes » Claude Code). |
| [`notify.py`](kaley/notify.py) | Envoi proactif AVEC trace. |
| [`pc.py`](kaley/pc.py) | « Le PC de Kaley » — espace de travail unifié et isolé. |
| [`planning.py`](kaley/planning.py) | Envois téléphoniques PROGRAMMÉS — SMS/appel différés (Tille ou un tiers). |
| [`preferences.py`](kaley/preferences.py) | Préférences de Tille pour le comportement AUTONOME de Kaley. |
| [`projets.py`](kaley/projets.py) | MODE PROJET — Kaley travaille activement sur un projet et ENCHAÎNE les étapes. |
| [`rapport_hebdo.py`](kaley/rapport_hebdo.py) | Rapport hebdomadaire — Kaley rend compte de SA semaine. |
| [`reminders.py`](kaley/reminders.py) | Rappels et routines de Kaley (langage naturel -> planifié). |
| [`router.py`](kaley/router.py) | Routeur de modèle — décide si une requête mérite le modèle PUISSANT. |
| [`routines.py`](kaley/routines.py) | Routines déléguées — « fais-le sans moi » (mail, autonomie BORNÉE). |
| [`runner.py`](kaley/runner.py) | Exécuteur de tâches autonome de Kaley. |
| [`sandbox.py`](kaley/sandbox.py) | Isolation d'exécution pour run_shell / run_python. |
| [`scheduler.py`](kaley/scheduler.py) | Planificateur de Kaley — APScheduler + SQLAlchemyJobStore (persistant). |
| [`selftest.py`](kaley/selftest.py) | Auto-test au démarrage — « je me vérifie et je te dis si je vais bien ». |
| [`sessions.py`](kaley/sessions.py) | Sessions de conversation de Kaley — un fil Telegram unique, multi-sessions. |
| [`setup_wizard.py`](kaley/setup_wizard.py) | Assistant de configuration interactif — `python -m kaley setup`. |
| [`telegram_bot.py`](kaley/telegram_bot.py) | Bot Telegram de Kaley — canal principal. |
| [`tools.py`](kaley/tools.py) | Framework d'outils de Kaley. |
| [`tools_agents.py`](kaley/tools_agents.py) | Kaley convoque une ÉQUIPE de sous-agents (multi-agent, façon Claude Code). |
| [`tools_artifacts.py`](kaley/tools_artifacts.py) | Outils « créations » : retrouver et réutiliser les artefacts archivés. |
| [`tools_brief.py`](kaley/tools_brief.py) | Brief consolidé du jour — née du REGISTRE D'AUTO-ÉVOLUTION (proposition #3 de Kaley). |
| [`tools_browser.py`](kaley/tools_browser.py) | Outils navigateur de Kaley (Selenium + Firefox). |
| [`tools_browser_pc.py`](kaley/tools_browser_pc.py) | Outils « computer-use » navigateur de Kaley (le PC à elle). |
| [`tools_code.py`](kaley/tools_code.py) | Outils d'exécution de Kaley : shell et Python (équivalent Claude Code léger). |
| [`tools_codex.py`](kaley/tools_codex.py) | Kaley_Codex — assistance codage façon Claude Code. |
| [`tools_crise.py`](kaley/tools_crise.py) | Outils cellule de crise (mode militaire) — voir kaley/crise.py. |
| [`tools_docedit.py`](kaley/tools_docedit.py) | Outils d'édition de documents pour le PC de Kaley. |
| [`tools_docs.py`](kaley/tools_docs.py) | Outils de génération de documents de Kaley. |
| [`tools_email.py`](kaley/tools_email.py) | Outil email de Kaley — notifier Tille. |
| [`tools_faces.py`](kaley/tools_faces.py) | Outils de reconnaissance de visages : memoriser / lister / oublier. |
| [`tools_google.py`](kaley/tools_google.py) | Outils Google de Kaley (compte configuré) — Gmail, Agenda, Drive, Contacts, Tâches. |
| [`tools_google_photos.py`](kaley/tools_google_photos.py) | Outils Google Photos de Kaley — SON album à elle. |
| [`tools_guard.py`](kaley/tools_guard.py) | Outils Kaley_Guard — Kaley met des valeurs au coffre et rend compte du pare-feu. |
| [`tools_image.py`](kaley/tools_image.py) | Outil de génération d'image de Kaley (via OpenRouter). |
| [`tools_live.py`](kaley/tools_live.py) | Outils MODE LIVE (téléphone ET PC, pages web tailnet). Kaley LIT ces flux ; elle |
| [`tools_memory.py`](kaley/tools_memory.py) | Outils mémoire de Kaley : mémoriser et retrouver des faits durables. |
| [`tools_reasoning.py`](kaley/tools_reasoning.py) | Outil de raisonnement approfondi — modèle « thinking » à la demande. |
| [`tools_selfie.py`](kaley/tools_selfie.py) | Outil « photo de Kaley » — son visage/avatar. |
| [`tools_services.py`](kaley/tools_services.py) | Services longue durée lancés par Kaley (serveurs, workers, watchers). |
| [`tools_skills.py`](kaley/tools_skills.py) | Skills de Kaley — procédures réutilisables qu'elle s'écrit à elle-même. |
| [`tools_telephony.py`](kaley/tools_telephony.py) | Outils téléphonie : Kaley peut ENVOYER un SMS ou APPELER Tille. |
| [`tools_telephony_tiers.py`](kaley/tools_telephony_tiers.py) | Téléphonie vers un TIERS — SMS/appel à quelqu'un d'AUTRE que Tille. |
| [`tools_usage.py`](kaley/tools_usage.py) | Outil de suivi de consommation — crédits OpenRouter + budget interne du mois. |
| [`tools_weather.py`](kaley/tools_weather.py) | Outil météo de Kaley — Open-Meteo (gratuit, sans clé). |
| [`tools_web.py`](kaley/tools_web.py) | Outils web de Kaley : recherche (Tavily) et lecture de page (httpx + BS4). |
| [`toolset.py`](kaley/toolset.py) | Chargement des outils : importer ce module enregistre tous les outils. |
| [`triage.py`](kaley/triage.py) | Tri AUTONOME de la boîte Gmail de Kaley + digest + tâches. |
| [`video.py`](kaley/video.py) | Traitement vidéo de Kaley. |
| [`voice.py`](kaley/voice.py) | Vocal de Kaley — STT + TTS via OpenRouter (un seul fournisseur payant). |
| [`webagent.py`](kaley/webagent.py) | Navigateur agentique de Kaley — Selenium + Firefox, session PERSISTANTE. |


## Annexe D — Variables d'environnement (référence complète)

**107 variables** lues par le code, extraites automatiquement à la génération de cette doc. Les essentielles sont dans [`.env.example`](.env.example) ; celles-ci sont les réglages fins (tous optionnels — un défaut sain s'applique si la variable est absente).

| Variable | Défaut | Module |
|---|---|---|
| `KALEY_NODE_TOKEN` | `—` | `config` |
| `KALEY_NODE_URL` | `—` | `config` |
| `KALEY_ARTIFACTS_DIR` | `—` | `config` |
| `KALEY_ASSISTANT_NAME` | `Kaley` | `config` |
| `KALEY_AUTO_ROUTING` | `on` | `router` |
| `KALEY_BRIEF_HOUR` | `7` | `config` |
| `KALEY_BRIEF_SOIR` | `19:30` | `brief_soir` |
| `KALEY_BROWSER_ALLOWLIST` | `—` | `browser_allow` |
| `KALEY_BUDGET_PER_DAY` | `5.00` | `config` |
| `KALEY_BUDGET_PER_MONTH` | `20.00` | `config` |
| `KALEY_BUDGET_PER_TASK` | `1.00` | `config` |
| `KALEY_CALL_HOURS_END` | `22` | `notify` |
| `KALEY_CALL_HOURS_START` | `7` | `notify` |
| `KALEY_CALL_REALTIME` | `0` | `settings` |
| `KALEY_CODEX_CONFIRM` | `1` | `tools_codex` |
| `KALEY_CODEX_DIR` | `—` | `tools_codex` |
| `KALEY_CRISE` | `1` | `crise` |
| `KALEY_CRISE_MODELS` | `—` | `crise` |
| `KALEY_CRISE_SUIVI_MIN` | `60` | `crise` |
| `KALEY_DASHBOARD_AUTH` | `0` | `dashboard` |
| `KALEY_DASHBOARD_HOST` | `—` | `dashboard` |
| `KALEY_DASHBOARD_PORT` | `8090` | `dashboard` |
| `KALEY_DASH_ACTIVE_WINDOW` | `15` | `dashboard` |
| `KALEY_DOC_PASSWORD` | `—` | `generate_manuel` |
| `KALEY_DRIVE_FOLDER` | `Secretariat` | `tools_google` |
| `KALEY_EMAIL_ADDRESS` | `—` | `config` |
| `KALEY_EMAIL_PASSWORD` | `—` | `config` |
| `KALEY_EMERGENCY_API_KEY` | `—` | `config` |
| `KALEY_EMERGENCY_API_MODEL` | `—` | `config` |
| `KALEY_EMERGENCY_API_URL` | `—` | `config` |
| `KALEY_EMERGENCY_LOCAL_URL` | `—` | `config` |
| `KALEY_EMERGENCY_MODEL` | `—` | `config` |
| `KALEY_ENGAGEMENTS` | `1` | `engagements` |
| `KALEY_ENGAGEMENT_DAYS` | `3` | `engagements` |
| `KALEY_ENGAGEMENT_EXTRACT` | `1` | `engagements` |
| `KALEY_ESC_CALL_MAX` | `3` | `notify` |
| `KALEY_ESC_SMS_MAX` | `5` | `notify` |
| `KALEY_EVENT_LOOKAHEAD_MIN` | `45` | `heartbeat` |
| `KALEY_EVOLUTION` | `1` | `evolution` |
| `KALEY_FOLLOWUP` | `1` | `followups` |
| `KALEY_FOLLOWUP_DAYS` | `3` | `followups` |
| `KALEY_GECKODRIVER` | `—` | `browser` |
| `KALEY_GUARD` | `1` | `guard` |
| `KALEY_HEALTH_CHECK_MIN` | `15` | `main` |
| `KALEY_HEARTBEAT_MIN` | `15` | `config` |
| `KALEY_HUMAN_TYPING` | `1` | `config` |
| `KALEY_IMAP_HOST` | `imap.zoho.com` | `config` |
| `KALEY_IMAP_PORT` | `993` | `config` |
| `KALEY_INITIATIVE` | `1` | `initiative` |
| `KALEY_INITIATIVE_DEDUP_HOURS` | `20` | `initiative` |
| `KALEY_INITIATIVE_GAP_MIN` | `150` | `initiative` |
| `KALEY_INITIATIVE_GAP_URGENT` | `30` | `initiative` |
| `KALEY_INITIATIVE_HOURS` | `8-22` | `initiative` |
| `KALEY_INITIATIVE_MAX` | `5` | `initiative` |
| `KALEY_LOCAL_SENSES` | `1` | `local_senses` |
| `KALEY_MAJ` | `1` | `maj` |
| `KALEY_MARQUE_VEILLE` | `0` | `main` |
| `KALEY_MAX_ITERATIONS` | `16` | `config` |
| `KALEY_MAX_SERVICES` | `5` | `tools_services` |
| `KALEY_MAX_TOKENS` | `8192` | `agent` |
| `KALEY_MCP_TIMEOUT` | `30` | `mcp_client` |
| `KALEY_MODEL_DEFAULT` | `mistralai/mistral-small-3.2…` | `config` |
| `KALEY_MODEL_FALLBACK` | `deepseek/deepseek-chat-v3.1` | `config` |
| `KALEY_MODEL_IMAGE` | `google/gemini-2.5-flash-image` | `config` |
| `KALEY_MODEL_POWERFUL` | `deepseek/deepseek-chat-v3.1` | `config` |
| `KALEY_MODEL_REASONING` | `qwen/qwen3-235b-a22b-thinki…` | `config` |
| `KALEY_MODEL_STT` | `google/gemini-2.5-flash` | `config` |
| `KALEY_MODEL_TTS` | `openai/gpt-audio-mini` | `config` |
| `KALEY_MODEL_VISION` | `mistralai/mistral-small-3.2…` | `config` |
| `KALEY_OBSIDIAN_DIR` | `str(Path.home(` | `git_backup` |
| `KALEY_OLLAMA_URL` | `http://localhost:11434/v1/c…` | `llm_override` |
| `KALEY_OWNER_EMAIL` | `—` | `config` |
| `KALEY_OWNER_NAME` | `Tille` | `config` |
| `KALEY_PC_DIR` | `str(Path.home(` | `pc` |
| `KALEY_PHOTOS_DIR` | `default` | `tools_selfie` |
| `KALEY_PHOTO_2PASS` | `1` | `tools_image` |
| `KALEY_PREP` | `1` | `meetingprep` |
| `KALEY_PREP_LOOKAHEAD_MIN` | `30` | `meetingprep` |
| `KALEY_PROJETS` | `1` | `projets` |
| `KALEY_PROJET_MAX_CHAINE` | `5` | `projets` |
| `KALEY_PUSH_TOKEN` | `—` | `config` |
| `KALEY_RAPPORT_HEBDO` | `1` | `rapport_hebdo` |
| `KALEY_RAPPORT_HEBDO_HOUR` | `18` | `rapport_hebdo` |
| `KALEY_RELAY_TG` | `1` | `notify` |
| `KALEY_RESEARCH_CAP` | `6` | `agent` |
| `KALEY_ROUTINES` | `1` | `routines` |
| `KALEY_ROUTINES_MAX` | `15` | `routines` |
| `KALEY_SANDBOX` | `auto` | `sandbox` |
| `KALEY_SANDBOX_NET` | `0` | `sandbox` |
| `KALEY_SELFTEST` | `1` | `selftest` |
| `KALEY_SELFTEST_DELAY` | `90` | `selftest` |
| `KALEY_SESSION_GAP_H` | `3` | `sessions` |
| `KALEY_SMTP_HOST` | `smtp.zoho.com` | `config` |
| `KALEY_SMTP_PORT` | `465` | `config` |
| `KALEY_TELEGRAM_CLAIM` | `0` | `telegram_bot` |
| `KALEY_TELEPHONY_TIERS` | `0` | `planning` |
| `KALEY_TOOLS_FULL` | `0` | `toolset` |
| `KALEY_TOOL_RESULT_CHARS` | `16000` | `agent` |
| `KALEY_TRIAGE` | `1` | `triage` |
| `KALEY_TRIAGE_DRAFTS` | `1` | `triage` |
| `KALEY_TRIAGE_HOURS` | `6` | `main` |
| `KALEY_TRIAGE_MAX` | `25` | `triage` |
| `KALEY_TRIAGE_TASKS` | `1` | `triage` |
| `KALEY_TTS_VOICE` | `—` | `voice` |
| `KALEY_TZ` | `Europe/Paris` | `config` |
| `KALEY_VAULT_PASSPHRASE` | `—` | `generate_doc` |
| `KALEY_WORKSPACE` | `—` | `config` |
