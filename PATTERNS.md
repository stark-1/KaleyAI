# Les patrons de KaleyAI

KaleyAI n'est pas qu'un logiciel à installer — c'est une **manière de concevoir** un agent
personnel qui vit 24/7. Voici les patrons de conception qui la font tenir, distillés pour être
**réutilisés** : installe KaleyAI et adapte-la à ta vie, ou reprends ces patrons dans ton
propre projet, quel que soit ton langage.

Chacun suit le même format : *le problème → le patron → comment KaleyAI le fait → comment le reprendre chez toi.*

---

## 1. Le fil unique multi-canaux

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

## 2. L'escalade par urgence

**Problème.** Tout notifier de la même façon = soit du bruit, soit des urgences ratées.

**Patron.** Sortie **graduée** : canal léger par défaut, canal intrusif réservé au critique.
Chaque palier a un quota.

**KaleyAI.** Telegram *toujours* → SMS *si important* → **appel téléphonique** *si critique*
(avec quotas/jour). L'intrusion est proportionnelle à l'enjeu.

**À reprendre.** Range tes notifications sur une échelle d'intrusion. Mappe la gravité sur le palier,
pas l'inverse. Mets un quota sur les paliers hauts.

---

## 3. La proactivité gardée (anti-boucle)

**Problème.** Un agent proactif qui se répète devient harcelant et coûteux.

**Patron.** Toute initiative passe par un **registre de déduplication** : « ai-je déjà signalé
*cet* item ? ». Fenêtre anti-doublon. Kill-switch par sous-système.

**KaleyAI.** Table `alerts` comme ledger, dédup par item, anti-doublon 24 h. Chaque module proactif
(briefs, relances, routines…) a sa variable d'arrêt (`KALEY_*=0`).

**À reprendre.** Avant d'émettre une alerte proactive, vérifie un journal d'émissions. Une clé stable
par « chose signalée ». Toujours un interrupteur.

---

## 4. La mémoire en couches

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

## 5. La cascade de résilience A→B→C

**Problème.** Un agent 24/7 dont le fournisseur LLM tombe est *mort*, en pleine nuit, sans témoin.

**Patron.** Plusieurs étages de repli, du meilleur au « gratuit mais debout ». Bascule
automatique, retour automatique. Le dernier étage ne coûte rien (local) — coût 0 forcé en secours.

**KaleyAI.** A = fournisseur principal + failover natif → B = API directe → C = modèle local.
Anti-crash sur le canal : une panne réseau ne tue pas le process, il réessaie et se reconnecte seul.

**À reprendre.** Conçois pour la panne du fournisseur, pas seulement pour l'erreur d'appel. Un dernier
recours qui tient sans budget ni réseau tiers.

---

## 6. La généralisation par substitution au runtime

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

## 7. Le pare-feu de vie privée par pseudonymisation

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

## 8. L'auto-évolution gardée

**Problème.** Un agent qui se modifie lui-même sans garde-fou est un risque incontrôlable.

**Patron.** L'agent **propose**, un humain **valide**, une **denylist dure** borne le possible.
La boucle est : proposition → export → revue/code par un humain (ou un assistant de code) → validation.

**KaleyAI.** `evolution.py` : l'agent suggère des outils/améliorations, jamais ne s'auto-applique ;
kill-switch global.

**À reprendre.** Sépare « proposer » de « appliquer ». L'application passe toujours par une porte humaine.

---

## 9. Défauts sains, dégradation propre, interrupteurs partout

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
