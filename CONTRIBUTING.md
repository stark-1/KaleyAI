# Contribuer à KaleyAI

Merci de vouloir contribuer ! KaleyAI est une secrétaire IA personnelle, ouverte
(AGPL-3.0) et pensée pour rester simple, fiable et respectueuse de la vie privée.

## Avant de coder
- Ouvre une **issue** pour tout changement conséquent.
- Une nouvelle fonctionnalité vient avec ses **tests** (`scripts/stress_*.py`).
- Reste dans l'esprit du projet : **secrétaire** (mail/agenda/tâches/proactivité),
  pas un orchestrateur générique. Éviter la dispersion.
- **Aucun secret en dur.** Rien de la vie privée d'un utilisateur dans le repo.

## Style
- Python, commentaires et messages utilisateur en **français**.
- Le module de confidentialité **Kaley_Guard** est **autonome** : il est fourni ici dans
  `Kaley_Guard/` et publié aussi comme dépôt indépendant — les correctifs le concernant
  peuvent être proposés dans l'un ou l'autre.

## Accord de contribution (CLA)
En soumettant une contribution, **tu déclares et acceptes** :

1. **Paternité** : c'est ton œuvre originale (ou tu as le droit de la soumettre).
2. **Licence sortante** : elle est publiée sous **AGPL-3.0-or-later** (comme le projet).
3. **Concession au titulaire** : tu accordes à **Tille** un droit
   **perpétuel, mondial, non exclusif et irrévocable** d'utiliser, modifier et
   **re-licencier** ta contribution sous d'autres conditions (double licence possible),
   en plus de l'AGPL.

4. **Brevets** : tu accordes une licence de brevet perpétuelle, mondiale, non
   exclusive et gratuite sur les revendications que ta contribution mettrait en
   œuvre (équivalent AGPL art. 11).

⚠️ **Le point 3 n'est pas négociable.** Il est la condition de la double licence :
une seule contribution acceptée sans lui la rendrait impossible pour TOUT le
projet, définitivement. Si tu ne peux pas l'accorder, ouvre plutôt une *issue*
décrivant le correctif — il sera réécrit indépendamment, et tu seras crédité.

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
2. Vérifie que les suites passent.
3. Pull request claire (le « pourquoi » autant que le « quoi »).

Merci ! 🌙
