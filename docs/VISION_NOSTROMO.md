# NOSTROMO — Le cerveau d'un petit monde numérique

**Proposition de trajectoire R&D — 13 décembre 2026**

## Direction actuelle : CRYPTO-LAB

> 🔴 **Urgence du 14 décembre 2026** : l'agent apprend d'abord à lire des graphiques de marché réels, hors ligne, avant de retourner observer le direct. Voir le [plan d'évolution marché](PLAN_EVOLUTION_MARCHE.md).

Le premier terrain d'application métier est désormais le marché des cryptomonnaies : exploration Web, observations du marché, décision expérimentale et outils Freqtrade sans écrire une nouvelle stratégie. Le banc TSSR fictif reste une piste de recherche et de qualification du moteur général, pas la priorité produit immédiate. Les briques du schéma demeurent des objectifs, pas des fonctionnalités validées. La [mission CRYPTO-LAB](CRYPTO_LAB.md) fixe le périmètre actuel (dry-run, budget de simulation proposé de 50 €, aucun compte réel activé).

> Ambition : une IA qui n'a pas besoin de raconter qu'elle sait réparer un réseau pour être capable de retrouver le bouton « état du service ».

## Ce que je veux construire

Pas un chatbot de plus. Un **agent expérimental de perception et de décision**, spécialisé au départ dans des interfaces Web, puis dans des jumeaux numériques de systèmes et réseaux.

Son intelligence ne se mesure pas au nombre de mots qu'il produit, mais à sa capacité à prévoir, atteindre un objectif vérifiable, réutiliser une expérience, reconnaître qu'il ne sait pas et respecter un périmètre.

Ce document est une architecture cible, pas une liste de fonctions déjà disponibles.

## 1. Les organes du futur modèle

```mermaid
flowchart TD
    O["Perception : capture / DOM / état autorisé"] --> E["Encodeurs visuel + structurel"]
    E --> Z["État latent + contexte temporel"]
    Z --> W["World model : conséquences possibles"]
    T["Objectif utilisateur / évaluateur"] --> P["Planificateur court + sous-objectifs"]
    W --> P
    M["Mémoire épisodique versionnée"] <--> P
    P --> U["Incertitude / abstention"]
    U --> G["Contrôle de politique indépendant"]
    G -->|autorisé| A["Action unique dans le simulateur"]
    G -->|refus| H["Pause / intervention humaine"]
    A --> O
    O --> D["Transitions validées"]
    D --> M
    D --> L["Apprentissage hors ligne"]
    L --> B["Benchmark + validation"]
    B -->|checkpoint validé| W
```

Le schéma sépare le modèle de l'exécuteur. Le mentor Ollama est facultatif, consultatif et ne contourne jamais le contrôle de politique.

| Organe | Rôle | Première implémentation envisagée |
| --- | --- | --- |
| **Retina** | Lire ce que l'agent peut observer | CNN compact, candidats DOM avec rôle, libellé et emplacement ; option encodeur pré-entraîné gelé à comparer |
| **Cortex** | Représenter l'état du monde | Latent visuel + contexte du dernier état/action ; vecteurs structurels ; variantes dense ou creuse |
| **Oracle** | Anticiper une transition | Prédicteur conditionné par action, cible latente et têtes auxiliaires de changements DOM |
| **Navigator** | Choisir un chemin | Recherche courte, replanification après observation, sous-objectifs et capacité d'arrêt |
| **Logbook** | Mémoriser l'expérience | SQLite append-only au niveau logique, identifiant de scénario, version du modèle, action, effet et résultat |
| **Sentinel** | Limiter les conséquences | Politique déterministe, périmètre de simulation, validation des candidats et arrêt d'urgence |
| **Mentor** | Aider quand le modèle hésite | Conseil textuel optionnel, enregistrable pour évaluation hors ligne |
| **Mission Control** | Expliquer l'état du service | Cockpit : décision, historique, incertitude, RAM/CPU, résultat de mission et versions |

## 2. La difficulté : le monde est partiellement observable

Une capture seule n'identifie pas nécessairement l'état. Exemple dans un site fictif : deux onglets affichent « service indisponible » alors que l'un attend un démarrage et l'autre contient une panne persistante.

- Historiser les dernières observations et actions, y compris les attentes, erreurs et actions sans effet.
- Représenter la structure de la page indépendamment de son thème ou de la taille de fenêtre.
- Identifier les éléments actionnables de façon stable (rôle, nom accessible, identifiant dans le scénario) et revalider après chaque transition DOM.
- Autoriser l'agent à constater qu'une donnée lui manque plutôt que d'inventer le diagnostic.
- Ne pas exposer à la politique des variables cachées réservées à l'évaluateur.

### Prédiction et planification

Le prédicteur calcule une approximation de l'état futur à partir du contexte actuel et d'une action autorisée. Dans le simulateur, la comparaison de plusieurs successeurs réellement observés depuis un même état rend la supervision plus informative.

Pour sélectionner une action, comparer distance à l'objectif, succès estimé, incertitude, coût et répétition. Les poids restent des hypothèses à mesurer. Une contrainte dure de sécurité filtre d'abord les actions ; elle ne doit jamais être un simple terme que le modèle pourrait compenser.

La planification à plusieurs pas doit utiliser soit des transitions connues du graphe, soit des actions candidates prédites dans les états imaginés. Réutiliser aveuglément les coordonnées du premier écran sur les écrans suivants n'est pas valide. Tant que la prédiction de candidats futurs n'est pas suffisamment fiable, la recherche dans le graphe et les sous-objectifs sont préférables.

## 3. Ce qu'il nous manque dans la v8

| Observation issue du code | Risque ou limite | Décision proposée |
| --- | --- | --- |
| Un seul CNN global, capture 128 × 128 | Boutons ou textes minuscules perdus ; ambiguïté de contexte | Tester combinaison DOM/CNN, résolutions 128 et 256, et mémoire courte |
| Prédicteur 9D : géométrie et type, mais pas libellé/texte saisi directement | Deux actions de logique différente peuvent partager des vecteurs proches | Ajouter encodage du libellé, du type et du contexte de la requête ; pas de secrets dans les données |
| Chaîne Markov alimentée par couples de latents, sans action, recomptage lors des minibatches | Une matrice marginale n'est pas un plan d'actions ; comptage biaisé et prototypes dérivants | Graphe conditionné par action, compteurs par événement unique, index versionné par encodeur |
| Alignement texte-image avec représentation visuelle détachée | Le texte apprend à suivre le visuel ; le visuel ne reçoit pas directement ce gradient | Tester objectif bidirectionnel ou têtes distinctes avec ablation |
| InfoNCE avec autres titres du batch en négatifs | Pages similaires ou titres identiques peuvent devenir de faux négatifs | Grouper doublons, négatifs de successeurs alternatifs, évaluer le classement |
| Régularisation gaussienne + ReLU creux + pénalité L1/Jaccard | Contraintes potentiellement en tension ; faible variation non synonyme de bonne prédiction | Banc d'ablation : dense, sous-espace, creux séparés, sondes anti-effondrement |
| Rejet des transitions peu nouvelles | Le modèle peut ignorer les actions sans effet ou changements discrets importants | Conserver une part contrôlée de no-op, journaliser filtres et événements du DOM |
| Buffer de 256 transitions en RAM | Oubli des anciennes tâches et réplication difficile | Dataset persistant versionné, échantillonnage diversifié, validation sur sites distincts |
| Score WM-Trust après action et valeur initiale 100 | Rien ne garantit l'action suivante, notamment au démarrage | Renommer le score résiduel dans la future interface, calibrer un estimateur pré-action indépendant |
| Ollama remplace parfois un choix, sans perte supervisée dédiée | Ce n'est pas encore de la distillation de politique | Journaliser le conseil et son effet sur simulateur, apprendre ensuite hors ligne, avec évaluation sans mentor |
| Poids seuls dans le checkpoint | Reprise exacte de l'expérience non garantie | Versionner optimiseur, état aléatoire, configuration, index du dataset et résultats |

Ces observations sont issues de la lecture statique du code v8. Il faut les confirmer expérimentalement ; pas de changement moteur dans ce lot documentaire.

## 4. Feuille de route — pas de dates de livraison fictives

| Version cible | Mission | Passage au lot suivant |
| --- | --- | --- |
| 🔴 **V9-MARCHÉ / École des graphiques — URGENCE (14/12/2026)** | Gros jeux de données réels Binance pour l'entraînement, Hyperliquid (via Freqtrade, archivage quotidien) pour l'examen de transfert, pré-entraînement JEPA hors ligne sur graphiques, examen sur période jamais vue, décision apprise sur l'historique, navigation cantonnée aux sites de graphiques. Détail : [PLAN_EVOLUTION_MARCHE](PLAN_EVOLUTION_MARCHE.md) | Bat le hasard, la persistance et une moyenne mobile sur la période d'examen ; aucune boucle de blocage en direct. **Passe avant V9.** |
| **V9 / Banc d'essai** | Refactorisation sans régression, site local, exécution déterministe, logs durables, baseline aléatoire et heuristique | Une tâche répétable, redémarrage prouvé, métriques reproducibles et contrôle d'actions testé |
| **V10 / Perception** | Comparer encodeurs et pertes, transitions ramifiées, prédiction discriminative | Généralisation sur templates non vus, latents informatifs, amélioration reproductible face à la baseline sans world model |
| **V11 / Mémoire & décision** | Graphe action-état, mémoire temporelle, replanification, calibration | Gain sur tâches à plusieurs pas, abstention mesurée, échec géré proprement |
| **V12 / Apprentissage supervisé par mentor** | Distillation hors ligne de trajectoires validées, tests d'oubli, apprentissage par imagination | Gain maintenu lorsque le mentor est coupé ; coût et risques documentés |
| **V13 / Jumeau numérique TSSR** | Missions simulées de diagnostic et lecture seule, inventaire fictif, logs et services | Évaluateur indépendant, preuve de non-sortie du simulateur, aucun accès automatique à la production |

Le numéro de version n'est qu'un repère de recherche. Un lot peut être rejeté si les résultats ne justifient pas sa complexité.

## 5. Le laboratoire informatique, pas le réseau de production

Imagine une petite infrastructure fictive **NOSTROMO-LAB** : un tableau de bord de services, un catalogue de documentation, une interface de logs et des incidents générés par scénario. Tout est local, réinitialisable et sans données réelles.

Missions possibles :
- trouver quel service de test est indisponible à partir d'un tableau d'état ;
- retrouver la documentation DNS associée à un symptôme ;
- suivre les indices dans un journal simulé pour distinguer erreur de résolution, délai HTTP ou service arrêté ;
- expliquer le diagnostic à l'opérateur sous forme d'une fiche Markdown avec références aux observations.

L'agent ne doit pas modifier des machines réelles, lancer des commandes shell, accéder à des comptes, télécharger du contenu arbitraire ou ouvrir des destinations externes. Même dans le laboratoire, l'accès aux opérations modifiant un état doit être limité aux actions fictives explicitement prévues. Le passage éventuel à l'exécution réelle nécessiterait un projet distinct, une revue de sécurité et des permissions humaines explicites.

## 6. Homelab : mesurer avant d'acheter

- Poste GPU : entraînement de petits modèles CUDA et mesures de VRAM.
- Poste CPU : collecte de trajectoires, orchestration, benchmark et vérification de la latence.
- Machine légère (Raspberry Pi ou équivalent) : éventuellement, inférence d'un modèle exporté et quantifié après validation, pas entraînement continu par défaut.

La mutualisation avec d'autres machines et services n'est pas un prérequis. Garder un premier exécutable autonome. Les profils publics ne contiennent ni IP réelles, ni identifiants, ni informations d'accès.

**Budget d'étude indicatif, non mesuré :** 1–5 M de paramètres pour le prototype compact, batch 16 puis ajustement selon la RAM/VRAM, mesures CPU et GPU systématiques. Une variante plus grande n'entre dans le comparatif qu'avec un budget comparable ou explicitement déclaré.

## 7. Trois hypothèses un peu folles (mais testables)

1. **Mémoire de navigation topologique** : les chemins de résolution réutilisables pourraient ressembler davantage à un graphe de services qu'à une longue conversation. Tester si la mémoire réduit les actions sur une mission avec un nouveau thème visuel.
2. **Apprendre la surprise utile** : une erreur de prédiction peut être un indice de changement réel, mais aussi un simple élément graphique aléatoire. Tester une récompense de curiosité basée sur le progrès d'apprentissage et la nouveauté structurelle.
3. **Modèle du monde des services** : dans un simulateur, les événements observés (état HTTP, statut fictif DNS, chronologie de logs) pourraient être intégrés à un latent commun pour anticiper une panne fictive. Comparer avec un simple moteur de règles : s'il gagne, le garder.

Le rêve à long terme : une IA qui apprend la logique d'un système numérique et sait montrer pourquoi elle propose une hypothèse. Pour l'instant, on commence par lui apprendre à ne pas se perdre dans un menu.

Retour : [dossier scientifique](DOSSIER_RECHERCHE_2026.md) · [protocole](PROTOCOLE_EXPERIMENTAL.md).

## Première évolution implémentée : boucle marché V2

Le laboratoire crypto lit à présent les observations de l'instance de simulation et apprend une représentation prédictive des bougies à court horizon. La tête de décision reçoit les observations Web, la prévision et l'état du bot, et les demandes acceptées sont reliées au résultat monétaire de la position clôturée. Les gains renforcent la décision et les pertes la pénalisent, avec un signal borné. La mémoire de décision sauvegardée permet de reprendre les retours après redémarrage. Les essais de bout en bout et la validation des performances restent ouverts. Voir [CRYPTO-LAB](CRYPTO_LAB.md).
