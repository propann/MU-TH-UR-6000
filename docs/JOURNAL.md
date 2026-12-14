# Carnet de bord

## 14 décembre 2026 — Retour au hangar : l'école des graphiques

Première journée complète en conditions réelles, en mode observation (aucun ordre). Bilan honnête : l'agent tourne, mais il apprend très peu.

- Sur environ 10 h 40 : 180 vraies navigations, 1 820 revisites de la même page, 46 % de pages de vérification anti-robot.
- Une boucle de 6 h 48 sur un mur de consentement d'un réseau social, atteint depuis un site de graphiques.
- Seulement 130 mises à jour du modèle de marché sur la journée.
- Relecture du code : risque d'effondrement de la représentation (pas d'encodeur cible EMA), choix d'action dominé par la ressemblance de texte, apprentissage de décision très bruité.

### Décision

Passage en **mode urgence** sur un nouveau plan : apprendre d'abord sur des graphiques de marché réels, hors ligne (gros jeux de données Binance pour l'entraînement, et uniquement pour ça ; Hyperliquid comme marché cible et examen de transfert), avec un examen sur une période jamais vue, puis revenir en direct en ne visitant que des sites de graphiques. Plan complet : [PLAN_EVOLUTION_MARCHE](PLAN_EVOLUTION_MARCHE.md).

### Ensuite (urgent)

- [ ] U1a — Télécharger le gros jeu de données Binance (plusieurs années, empreintes vérifiées).
- [ ] U1b — Archivage quotidien des bougies Hyperliquid (15m, 1h, 4h, 1d).
- [ ] U2 — Liste blanche de domaines, sortie d'impasse, navigateur en français.

Le voyant passe à l'orange : le vaisseau vole, mais il tourne autour de la même station. Cap sur l'école.

## 13 décembre 2026 — Première sortie du hangar

Import du dernier paquet git-ready v8. Les versions antérieures restent dans les archives de développement. Aucun historique de commits fictif n'a été créé.

- Deux blocs Python comportaient des chaînes de caractères invalides : corrigés.
- Échappement des sauts de ligne dans une expression JavaScript utilisée par Playwright : corrigé.
- Export Markdown : valeurs textuelles échappées dans le frontmatter ; suppression du plancher artificiel de 85 % sur le score.
- Lecture des poids limitée aux poids PyTorch ; cockpit limité à la boucle locale et agent initialement en pause.
- Affichage des journaux et découvertes comme texte plutôt que comme HTML.
- Environnement Python isolé par le Makefile ; dépendances conservées depuis l'archive.
- Documentation et identité visuelle reprises dans un esprit laboratoire TSSR. Recherche d'origine conservée dans les archives privées, sans import de ses métadonnées.

### Vérifications

- Compilation Python et analyse syntaxique JavaScript du cockpit : OK.
- Contrôles hors ligne de la source, génération Markdown et paramètres locaux : voir `make test`.
- Exécution avec PyTorch, apprentissage, navigation et Ollama : non qualifiés à ce stade (PyTorch absent de l'environnement de revue).

### Ensuite

- [ ] Faire un test de démarrage dans une VM Linux avec les dépendances complètes.
- [ ] Construire un site de test local pour mesurer l'agent sans naviguer au hasard sur Internet.
- [ ] Tester la sauvegarde et la restauration des checkpoints.
- [ ] Mesurer le CPU, la RAM, la VRAM et les temps de réponse.
- [ ] Découper le monolithe en modules avec des tests d'intégration.

Le voyant est vert pour la syntaxe. Il n'est pas encore vert pour le vol interstellaire.

## 13 décembre 2026 — Veille scientifique et plan de vol

- Rapprochement des recherches JEPA, modèles du monde Web et benchmarks reproductibles (sources primaires liées dans le dossier R&D).
- Clarification des noms MC-JEPA, WM-Trust, LpWM et des différences entre inspiration et reproduction.
- Analyse statique des limites de la v8 ; définition de la vision V9–V13 et d'un banc TSSR fictif isolé.
- Mise en place documentaire d'un protocole comparatif, de critères d'arrêt et de métriques de réussite, incertitude et ressources.

Ce lot ne modifie ni les fonctions du moteur ni ses dépendances, ne télécharge aucun modèle et ne lance pas d'entraînement. Les résultats restent à produire.

## 13 décembre 2026 — Import du paquet clean

- Intégration de `MU-TH-UR-6000-clean.zip` : moteur réorganisé, constantes centralisées, synchronisation différée des onglets Chromium, demande d'arrêt de l'agent à la fermeture FastAPI et Makefile de test adapté à l'environnement virtuel.
- Conservation des alias du précédent moteur v8 et du champ `impact` de l'historique API. Correction du test de boucle locale : lecture de la constante utilisée par Uvicorn au lieu d'une valeur de repli codée en dur.
- Guide d'utilisation importé ; architecture et README existants enrichis. Bannière, licence, dépendances, exclusions Git et documents de recherche préservés. Les caches `.pyc` du paquet ne sont pas versionnés.
- Vérifications : 6 contrôles hors ligne, compilation Python et syntaxe JavaScript du cockpit et de l'extraction DOM. PyTorch absent : entraînement, navigation réelle et arrêt complet non qualifiés.

## 13 décembre 2026 — Mission CRYPTO-LAB

- Import de `MU-TH-UR-6000-CRYPTO-LAB.zip` : agent crypto et contrôleur Freqtrade en complément du moteur v8. `make run` lance le nouveau moteur, `make run-web` conserve l'ancien.
- Suppression des identifiants prédéfinis ; simulation explicitement armée, contrôle `dry_run` booléen strict, authentification requise, API locale et routes REST actuelles, blocage des sorties globales. Pas de refonte de la politique d'apprentissage.
- Documentation et logs locaux, sans clé réelle. Les 14 tests hors ligne et contrôles syntaxiques passent ; aucune instance Freqtrade réelle ou simulée n'a été contactée. PyTorch et intégration de bout en bout non qualifiés.

## 13 décembre 2026 — Boucle autonome marché V2

Audit : les bougies n'alimentaient pas la décision, la paire pouvait être choisie au hasard hors whitelist et la variation du PnL global rémunérait parfois une action sans rapport. Le modèle n'avait pas non plus de mémoire durable des décisions en attente.

- Connexion effective à la whitelist, aux bougies clôturées et aux résultats de trades par identifiant. Les observations numériques rejoignent la représentation Web et une nouvelle tête prédit les caractéristiques de la bougie suivante.
- Règle de récompense : résultat absolu net de position clôturée dans la devise du bot ; signe conservé, gradient borné. Traitement des décisions acceptées et identifiées, sans attribuer un PnL d'une autre position ; le résultat d'épisode reste une attribution heuristique. HOLD et erreurs API ne donnent pas de récompense inventée.
- Contextes pré-décision, optimiseur et positions suivies enregistrés au checkpoint atomique ; import compatible des poids Web historiques sans écraser la v8 ni l'ancien checkpoint crypto.
- Cockpit et traces locales des observations/prévisions/résultats ; respect du timeframe et des paires du bot, une décision par bougie, pas d'action si les observations sont absentes.
- 24 tests hors ligne réussis, un test tenseur/serialization ignoré faute de PyTorch ; Python et scripts JS compilés. Aucune connexion Freqtrade réelle ou simulée, aucun entraînement GPU ni ordre effectués.
