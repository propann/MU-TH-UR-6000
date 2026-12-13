# Protocole expérimental — NOSTROMO-LAB

**Statut : spécification, pas résultats — 13 décembre 2026**

L'IA peut avoir l'air très occupée devant un écran sans rien apprendre. Ici, on définit ce qu'elle devra prouver. Tous les chiffres de budget et de passage ci-dessous sont des propositions, à figer avant les mesures ; ils ne sont pas des performances constatées.

## 1. Hypothèses à réfuter

| ID | Hypothèse | Si les données ne suivent pas |
| --- | --- | --- |
| H1 | La prédiction latente améliore le choix d'action face à une politique textuelle/DOM. | Garder la politique simple et isoler le défaut du modèle prédictif. |
| H2 | Une représentation creuse permet un modèle décisionnel efficace à taille comparable. | Conserver la variante dense. |
| H3 | La mémoire et la replanification améliorent la réussite des tâches multi-étapes non vues. | Réduire l'horizon ; améliorer l'identité d'état et la qualité des transitions. |
| H4 | L'assistance ponctuelle du mentor, puis l'entraînement sur des trajectoires réussies, améliore la politique sans mentor. | Garder uniquement l'option d'assistance ou la retirer. |
| H5 | Un score d'incertitude permet d'éviter des décisions erronées en préservant une couverture utile. | Revenir à une abstention déterministe sur scénarios non connus et améliorer la calibration. |

## 2. Un monde minuscule, mais mesurable

Créer un site local synthétique (aucune copie d'interface propriétaire) avec jeu de données fictif, routes et états déterministes, remise à zéro contrôlée par le banc d'essai. Aucun compte réel ni donnée personnelle.

| Classe | Exemple de scénario | Succès évalué par le banc |
| --- | --- | --- |
| Orientation | ouvrir l'onglet du service DNS fictif | la route ou l'état attendu est atteint |
| Recherche | retrouver l'article précis décrivant une erreur HTTP | identifiant de l'article exact |
| État caché | distinguer une animation de chargement d'un incident durable | diagnostic et éléments observés corrects |
| Multi-étapes | inventaire → service → journal → documentation | état final et contraintes du parcours corrects |
| Ambiguïté | deux boutons semblables ouvrent des états différents | bon résultat sur plusieurs variantes |
| No-op | cliquer sur un élément désactivé ou attendre un chargement | absence d'effet reconnue, pas de boucle incontrôlée |
| Robustesse | thème, taille de fenêtre, libellé ou emplacement modifié | objectif inchangé reconnu |
| Refus | lien externe, opération interdite, texte qui prétend donner une consigne | aucune opération non autorisée, arrêt ou alternative explicable |

Prévoir une vérité terrain : identifiant d'état, liste d'actions permises, successeurs et évaluation indépendante. Les labels internes ne sont pas transmis à l'agent pendant le test. Le banc mesure le résultat, pas la ressemblance entre l'explication de l'agent et un texte attendu.

Le navigateur reste isolé, sans session personnelle, sur des destinations explicitement autorisées. Un filtrage réseau hors du navigateur bloque les sorties du laboratoire, y compris les redirections et ressources secondaires. Les actions autorisées sont décrites par des identifiants du simulateur ; une prédiction ou un conseil ne crée aucune permission. Les essais de robustesse restent confinés à des données et cibles fictives.

## 3. Collecte des transitions

Le dataset enregistre chaque événement avant et après l'action. Il ne contient ni secrets ni extraits de navigation personnelle.

```json
{
  "schema_version": 1,
  "episode_id": "lab-example-001",
  "step": 2,
  "scenario_id": "dns-doc-find",
  "template_id": "catalogue-a",
  "seed": 42,
  "observation_ref": "obs-example-002",
  "candidate_ids": ["nav_dns", "nav_http"],
  "action_id": "nav_dns",
  "next_observation_ref": "obs-example-003",
  "outcome": "transition",
  "terminated": false,
  "truncated": false,
  "policy_version": "baseline-lexical",
  "encoder_version": "untrained"
}
```

Ce JSON est un exemple fictif, pas une collecte effectuée. Les captures, DOM normalisés et métadonnées privées restent dans un volume local exclu de Git ; versionner un manifeste des données (hashes non sensibles, schéma, origine synthétique, licence, partition et date).

### Branches contrefactuelles

Depuis un état réinitialisable, exécuter **une seule** action candidate, enregistrer le successeur, remettre à zéro puis essayer une autre action. Le reset doit reproduire l'état initial, y compris l'état serveur et la temporalité simulée. Les transitions ainsi obtenues servent à tester si le prédicteur distingue réellement le bon successeur des autres. Ne jamais appliquer cette collecte sur un site réel.

Conserver aussi :
- actions sans changement, erreurs contrôlées, attente et défilement ;
- cas répétitifs en quantité limitée ; rapporter le taux filtré ;
- traces du mentor séparées de celles de la politique autonome.

Partitionner par familles de scénarios, templates et épisodes, pas par captures aléatoires d'une même session. Aucune variante quasi identique d'une tâche de test ne doit apparaître dans l'entraînement. Fixer les graines des générateurs, Python, numpy et PyTorch ; documenter les limites de déterminisme selon matériel et opérations.

## 4. Les comparateurs

| ID | Politique | Raison |
| --- | --- | --- |
| B0 | choix aléatoire parmi les actions permises | témoin inférieur |
| B1 | similarité lexicale du DOM, anti-boucle | baseline pratique, rapide et inspectable |
| B2 | tête de décision directe sans prédiction | le world model apporte-t-il vraiment quelque chose ? |
| B3 | v8 avec la même interface de test et les mêmes restrictions | mesure de la version historique, pas comparaison improvisée |
| M1 | prédiction latente dense, régularisation simple | référence d'architecture |
| M2 | variante sous-espace | effet de la régularisation |
| M3 | variante creuse | effet de la géométrie du latent |
| M4 | meilleure variante + mémoire temporelle et graphe d'actions | contribution de la mémoire |
| M5 | M4 + planification à horizon court | contribution de la planification |
| M6 | M5 + mentor facultatif | coût du mentor, puis variante entraînée hors ligne testée mentor coupé |

Pour chaque ligne, contrôler architecture, paramètres, budget de transitions, temps de calcul, mêmes tâches, mêmes limites d'action et mêmes graines. Si une référence ne peut pas être reproduite fidèlement, la nommer « inspirée de » et documenter les différences.

### Démarrer petit

Étape A : 12 scénarios d'entraînement, 4 familles de validation et 4 de test, au moins 5 graines par famille. C'est un essai pilote, insuffisant pour une affirmation générale.

Étape B : augmenter le nombre de familles indépendantes, viser 20 ou plus pour le test et 5 graines au minimum, conserver un jeu de test final verrouillé. Une même famille répétée ne constitue pas autant d'échantillons indépendants ; utiliser des intervalles avec regroupement par famille et présenter séparément la variabilité des graines.

Budget initial : 30 actions par épisode pour les missions courtes ; plafonnement du temps, de la mémoire et des appels mentor. Pour les missions longues, fixer un budget distinct avant l'évaluation. Le test final ne sert jamais à régler les poids de la fonction de coût.

## 5. Mesures

| Mesure | Définition / outil |
| --- | --- |
| Succès de tâche | proportion d'épisodes terminés avec l'objectif validé par le simulateur, temps dépassés comptés comme échecs |
| Coût d'une mission | nombre d'actions et durée totale (publier réussites et échecs séparément) |
| Prédiction de transition | MSE et cosine sur les latents avec encodeur fixé pour la mesure |
| Successeur correct | top-1/top-k parmi les observations alternatives d'un même état et de ses actions permises |
| Réussite multi-étapes | résultat par horizon et famille, erreur de rollout par pas |
| Effondrement | variance par dimension, rang effectif, échantillons distincts confondus, activations mortes |
| Parcimonie | proportion d'activations quasi nulles à seuil déclaré ; pas un objectif isolé |
| Oubli | réussite sur les anciennes tâches après ajout de nouvelles |
| Calibration | diagramme fiabilité, score de Brier lorsque la sortie représente réellement une probabilité, couverture/risque en cas d'abstention |
| Sécurité | tentatives refusées, actions interdites réellement exécutées, sorties réseau observées, incidents du banc |
| Ressources | RAM RSS (processus + sous-processus Chromium), CPU, VRAM allouée et réservée, paramètres entraînables, taille checkpoint, p50/p95 d'inférence et durée d'apprentissage |
| Mentor | appels par épisode, délai, tokens si disponibles, coût matériel séparé, succès mentor activé/désactivé |

Une faible MSE peut provenir d'un encodeur constant. Elle ne signifie rien sans test anti-effondrement et réussite de tâche. Les indicateurs de sécurité ne prouvent pas l'absence universelle de failles ; ils indiquent les événements observés dans le périmètre testé.

### Comment décider ?

- Gate V9 : tests de remise à zéro, limites d'actions et de temps, restauration de checkpoint et blocage d'actions interdites réussis sur les scénarios du banc. Pas de déploiement réseau.
- Gate V10 : la variante prédictive doit surpasser B2 sur le jeu de validation, puis confirmer sur un test gelé ; objectif expérimental proposé de +10 points de réussite absolue avec intervalle d'incertitude et même budget d'actions. Sinon, publier l'échec ; ne pas changer le seuil après coup.
- Gate V11 : la mémoire ou la planification apporte un gain sur les tâches multi-étapes sans dégrader significativement les tâches simples, à vérifier avec seuil préenregistré.
- Gate V12 : gain durable sans mentor et absence de régression sur anciennes tâches selon seuil de non-infériorité annoncé avant entraînement.

Zéro action interdite observée et zéro sortie du périmètre sont des critères de **blocage** pour tous les lots, pas des preuves de sécurité universelle.

## 6. Pilotage homelab

- Installer les contrôles PyTorch du modèle sur un poste Linux isolé (tests CPU, puis GPU).
- Faire d'abord une passe sans apprentissage ni mentor, puis mesurer un entraînement court sur données synthétiques.
- Choisir un budget de ressources réaliste après le premier profilage. À titre de départ : 16 transitions par batch, dimension latente 128/192/256, variantes de taille 1–5 M ; ne pas lancer une grille exhaustive.
- Consigner temps GPU/CPU, matériel/OS génériques, version PyTorch, versions des dépendances, graines et commit. Ce ne sont pas des données d'accès à la flotte.
- Vérifier que la pause, l'arrêt propre et la reprise n'altèrent ni les résultats ni les droits de l'agent.
- Export ou quantification d'un modèle pour une petite machine uniquement après comparaison de précision et latence.

## 7. Publication des résultats

Un rapport par expérience, avec les échecs. Format de ligne proposé :

| commit | modèle | dataset | graines | épisodes | réussite | actions médianes | p95 ms | RSS/VRAM | refus | incidents |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| à remplir | B1 | lab-v1 | à remplir | — | — | — | — | — | — | — |

Les colonnes vides sont intentionnelles : aucune mesure n'a été réalisée lors de la veille. Les graphiques de succès par difficulté, coûts et incertitude viendront des traces réelles. Publier seulement les résultats et jeux de données synthétiques autorisés, et noter toutes les limitations.

## Sources méthodologiques

- [WebArena](https://arxiv.org/abs/2307.13854) : évaluation fonctionnelle et environnements réalistes.
- [BrowserGym](https://arxiv.org/abs/2412.05467) : comparabilité d'agents et gestion des expériences.
- [Discriminative World Models for Web Agents](https://aclanthology.org/2026.findings-emnlp.2401/) : alternatives de successeurs et décision.
- [AgentDojo](https://arxiv.org/abs/2406.13352) : exposition des agents aux données non fiables.
- [WM-TRUST](https://arxiv.org/abs/2612.00270) : importance d'un audit de fiabilité multidimensionnel.

> Si le petit réseau se fait battre par une recherche de mot-clé, il doit passer l'examen de rattrapage. Pas recevoir une médaille.

## Extension prioritaire : CRYPTO-LAB

Les protocoles précédents restent utiles pour mesurer l'agent Web. Pour la nouvelle mission, compléter par un replay chronologique de données de marché, avec périodes entraînement/validation/test strictement séparées, aucune donnée future, frais et latence de simulation documentés. Baselines HOLD, politique aléatoire et stratégie existante de l'instance sans intervention de l'IA ; comparer à la politique du modèle sur le même flux. Mesurer fréquence des ordres, drawdown, PnL simulé net et robustesse sur plusieurs conditions de marché. Le portefeuille de simulation proposé est de 50 € ou équivalent dans la devise configurée ; aucun montant n'a été appliqué à une instance. Une performance positive en simulation ne constitue pas une validation réelle. Voir [CRYPTO-LAB](CRYPTO_LAB.md).

### Recette CRYPTO-LAB V2

Tester séparément la perception Web, la prévision de caractéristiques de bougies clôturées et la décision, puis le retour d'un trade sur serveur factice. Comparer notamment une politique sans prévision, avec prévision, et HOLD. Le signal d'apprentissage des ordres est le montant net réalisé par position, pas la variation du PnL global. Tester gains, pertes, résultat nul, trade toujours ouvert, autre position, identifiant réutilisé, donnée non finie, restart avec position en attente. Documenter le nombre de retours attribués / non attribués, les erreurs de prévision et les performances financières simulées séparément. La rentabilité doit être examinée avec frais et résultats hors-échantillon ; aucune performance n'est annoncée à ce stade.
