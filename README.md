<div align="center">

# KaleyAI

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

## Le pitch en une ligne

> Les outils d'automatisation (n8n, Zapier…) exécutent des *workflows* ; les frameworks
> d'agents fournissent des *briques*. **KaleyAI assemble le tout en une *secrétaire* complète** — joignable par appel et SMS, dotée de mémoire,
> proactive, avec un pare-feu de vie privée local. Le tout en 2 commandes, à ton nom.

Une secrétaire, c'est plus qu'une pipeline — et toute cette richesse est **encaissée pour
toi** : un script d'installation, un assistant de configuration, des défauts sains.
**Lourde à construire, légère à adopter.**

---

## ✨ Nouveau — version 2026.08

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

## 📸 En vrai

Captures de la **vraie instance en production** (zones personnelles masquées) — pas de
maquette, c'est elle au quotidien :

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/captures/telegram_relances.jpg" alt="Relances d'un engagement dans Telegram" width="380"><br>
      <sub><b>La saga des relances</b> — elle promet, insiste, escalade… puis clôt
      d'elle-même l'engagement une fois tenu.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/captures/sms_ecran_verrouille.jpg" alt="Rappels SMS sur écran verrouillé" width="380"><br>
      <sub><b>L'escalade SMS</b> — les rappels importants sortent de Telegram et
      te rattrapent jusque sur l'écran verrouillé.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/captures/telegram_brief.jpg" alt="Bannière projets épinglée et brief du matin" width="380"><br>
      <sub><b>La bannière épinglée + le brief</b> — état des projets auto-mis à jour
      en tête de conversation, engagements suivis, brief du matin.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/captures/live_interface.jpg" alt="Page du mode live sur téléphone" width="380"><br>
      <sub><b>Le mode live</b> — caméra, position, conversation vocale
      bidirectionnelle, depuis le navigateur du téléphone.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="docs/captures/poste_de_controle.jpg" alt="Poste de contrôle web en temps réel" width="760"><br>
      <sub><b>Le poste de contrôle</b> — flux « salle de contrôle », santé des
      connecteurs, coûts et activité, rafraîchi toutes les 3 s.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="docs/captures/live_direct.jpg" alt="Conversation vocale en direct, caméra active" width="380"><br>
      <sub><b>En pleine conversation</b> — caméra active (floutée ici),
      « Kaley parle… » : elle voit et répond de vive voix.</sub>
    </td>
  </tr>
</table>

---

## Pourquoi elle est différente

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

## À qui s'adresse KaleyAI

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

## Ce qu'elle sait faire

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

### Comment fonctionnent ses outils (important à comprendre)

Chaque capacité est une **fonction codée en dur** (Python, testée, bornée) — l'IA ne
peut PAS inventer de nouveaux pouvoirs en cours de route. Ce qui est *adaptatif*, c'est
son **choix** : à chaque message, le LLM voit le catalogue d'outils et décide lesquels
appeler, dans quel ordre, avec quels paramètres (« function calling »). Autrement dit :
**la boîte à outils est fixe et sûre ; l'intelligence est dans l'usage.** Ajouter une
capacité = écrire une fonction (voir `kaley/tools_*.py`) ; l'auto-évolution gardée lui
permet seulement de *proposer* de telles fonctions, jamais de les appliquer seule.

---

## Démarrage rapide

### Prérequis
- **Python 3.11+** (testé sous 3.11 et 3.14 — plancher et cible ; 3.14 recommandé), Linux (Ubuntu 26.04 LTS visé). macOS OK pour le dev.
- **1 clé** : [OpenRouter](https://openrouter.ai/keys) (son cerveau). Un bot Telegram (via
  [@BotFather](https://t.me/BotFather)) est chaudement recommandé. **Google, Twilio, etc. sont optionnels.**

### 2 commandes — un seul script guidé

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

## À ton nom (généralisation)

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

## Architecture (repère)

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

## Poste de contrôle & mode live (les pages web incluses)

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

## Un projet utilisé au quotidien

Une instance de KaleyAI tourne en continu chez son auteur — c'est son usage quotidien
réel (Telegram, téléphone, mails, rappels), pas une maquette. Le code publié ici est
celui de cette instance : chaque fonctionnalité décrite a servi en conditions réelles.

---

## Vie privée & sécurité

- **Aucun secret dans le dépôt** — `.env`, tokens Google, coffres : tout est gitignoré. Tu apportes
  tes propres clés (BYOK). Aucune donnée ne transite par un tiers non choisi par toi.
- **[Kaley_Guard](Kaley_Guard/README.fr.md)** — pare-feu local qui pseudonymise IBAN, cartes,
  téléphones, emails, NIR… *avant* tout appel cloud, et démasque à la volée. Module autonome,
  **optionnel et DÉSACTIVÉ par défaut** — tu l'actives explicitement si tu en veux.
- **Confirmation** avant toute action irréversible ou tout envoi à un tiers.

---

## Fait avec l'IA — en toute transparence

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

## Licence & marque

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
