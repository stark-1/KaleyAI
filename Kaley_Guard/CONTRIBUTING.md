# Contribuer à Kaley_Guard

Merci de l'intérêt porté à Kaley_Guard ! Quelques règles pour que le projet reste
sain, ouvert **et** protégé.

## Avant de coder
- Ouvre une **issue** pour discuter d'un changement conséquent.
- Garde le module **autonome** : aucune dépendance à un autre projet, cœur lean.
- Toute nouvelle fonctionnalité vient avec ses **tests** (`scripts/stress_guard*.py`).
- Les couches optionnelles (NER/OCR/STT) doivent **dégrader proprement** si absentes.

## Style
- Python, français pour les commentaires/messages utilisateur.
- Pas de secret en dur, jamais de log de valeurs réelles.

## Accord de contribution (CLA — important)
En proposant une contribution (pull request, patch, correctif…), **tu déclares et
acceptes** :

1. **Paternité** : ta contribution est ton œuvre originale (ou tu as le droit de la
   soumettre), et tu la fournis volontairement.
2. **Licence sortante** : ta contribution est publiée sous la licence du projet,
   **AGPL-3.0-or-later** (comme le reste du code).
3. **Concession au titulaire** : tu accordes à **Tille**, titulaire du
   projet, un droit **perpétuel, mondial, non exclusif et irrévocable** d'utiliser,
   reproduire, modifier et **RE-LICENCIER** ta contribution **sous d'autres
   conditions** (y compris une licence commerciale), en plus de l'AGPL.

> Pourquoi ? Cette concession permet de maintenir la possibilité d'une **double
> licence** (AGPL pour la communauté + licence commerciale optionnelle) tout en
> gardant Kaley_Guard **libre et crédité**. Sans elle, un seul contributeur pourrait
> bloquer cette option pour tout le monde.

4. **Brevets** : tu accordes une licence de brevet perpétuelle, mondiale, non
   exclusive et gratuite sur les revendications que ta contribution mettrait en
   œuvre (équivalent AGPL art. 11).

⚠️ **Le point 3 n'est pas négociable.** Une seule contribution acceptée sans lui
rendrait la double licence impossible pour TOUT le projet, définitivement. Si tu
ne peux pas l'accorder, ouvre plutôt une *issue* décrivant le correctif — il sera
réécrit indépendamment, et tu seras crédité.

**Deux choses distinctes, ne pas confondre :**

1. **DCO** (origine du code) — `git commit -s` ajoute `Signed-off-by:`. C'est le
   *Developer Certificate of Origin* : il certifie que tu as le droit de soumettre
   ce code. Il ne concède AUCUN droit de re-licenciement.
2. **Acceptation du CLA** (points 1 à 4 ci-dessus, dont la concession de
   re-licenciement) — ajoute dans la description de ta PR la phrase EXACTE :

   > J'accepte le CLA de ce projet (points 1 à 4 de CONTRIBUTING.md), y compris
   > la concession de re-licenciement au titulaire.

Une PR doit porter **les deux** pour être fusionnée. (Un CLA-assistant automatisé
sera branché sur le dépôt ; d'ici là, la phrase ci-dessus fait foi.)

## Comment proposer
1. Fork → branche → code + tests.
2. Vérifie que **toutes** les suites passent (`scripts/stress_guard*.py`).
3. Pull request claire (le « pourquoi » autant que le « quoi »).

Merci ! 🛡️
