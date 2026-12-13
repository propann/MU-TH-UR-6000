# Carnet de recherche — World models, JEPA et agents Web

**Veille du 13 décembre 2026 · NOSTROMO-6000 · azoth**

Ce document relie des travaux publics au prototype v8. Il ne prétend ni reproduire leurs résultats, ni avoir lu intégralement chaque article : cette édition s'appuie sur les résumés scientifiques et pages officielles consultés. Les prépublications demandent une lecture critique. Les mesures de notre matériel sont à réaliser. L'archive Drive d'origine, dont l'export contenait des caractères de contrôle et des métadonnées, reste en dehors du dépôt public.

## 1. La question qui m'intéresse

Est-ce qu'un agent modeste peut comprendre suffisamment bien un environnement numérique pour prévoir les effets de ses actions, apprendre de ses expériences et résoudre des tâches inconnues, sans demander à un LLM de choisir chaque clic ?

Un monde numérique n'est pas un monde physique : deux pages visuellement proches peuvent avoir des états internes différents (session, formulaire, requête en cours). L'agent doit apprendre ce qui change, mais aussi ce qui reste caché. Je vise d'abord des sites et services fictifs, dans un laboratoire reproductible.

```text
observation(t) → encodeur → état latent z(t)
                           + action candidate a(t)
                           ↓
                prédiction ẑ(t+1) → décision → action réelle
                           ↓                    ↓
                    comparaison ← observation(t+1)
```

Le modèle prédictif n'est que l'une des briques. Une architecture complète doit aussi posséder un objectif, une politique, des contraintes d'exécution, une mémoire et un évaluateur indépendant.

## 2. Les fondations scientifiques

| Travail (source primaire) | Idée utile | Transfert proposé à NOSTROMO |
| --- | --- | --- |
| [I-JEPA, Assran et al. (2023), CVPR](https://arxiv.org/abs/2301.08243) | Prédiction de représentations de régions masquées d'une image. | Apprendre une représentation de capture qui retient la structure utile plutôt que chaque pixel. Ne pas confondre pré-entraînement d'images et navigation. |
| [V-JEPA 2, Meta (2025)](https://ai.meta.com/research/publications/v-jepa-2-self-supervised-video-models-enable-understanding-prediction-and-planning/) | Apprentissage sur vidéo, puis adaptation aux interactions et à la planification. | Séparer représentation visuelle et apprentissage des conséquences d'actions ; pas question de reproduire leur pré-entraînement à grande échelle. |
| [LeJEPA, Balestriero et LeCun (2025)](https://arxiv.org/abs/2511.08544) | Régularisation SIGReg pour combattre l'effondrement des représentations. | Point de départ simple à comparer empiriquement. |
| [LeWorldModel, Maes et al. (2026)](https://arxiv.org/abs/2603.19312) · [projet](https://le-wm.github.io/) | Prédiction latente et régularisation gaussienne avec un objectif d'entraînement épuré ; les auteurs étudient notamment un réseau d'environ 15 M de paramètres en contrôle visuel. | Créer une variante dense minimale avant de cumuler les autres pertes. Les résultats de contrôle physique ne sont pas des résultats Web. |
| [Sub-JEPA, Zhao et al. (2026)](https://kaizhao.net/sub-jepa) · [code des auteurs](https://github.com/intcomp/Sub-JEPA) | Contraintes gaussiennes dans des sous-espaces orthogonaux aléatoires. | Comparer la régularisation de la v8 à une référence conforme à la méthode publiée ; ablation indépendante. |
| [LpWM, Kuang et al. (2026)](https://arxiv.org/abs/2608.22764) | Représentations non négatives creuses, régularisation RDMReg et dynamique conditionnée par l'action. | Comparer un latent dense et un latent creux sur la même tâche, à budget identique. La perte L1/Jaccard de la v8 n'est pas RDMReg. |
| [DINO-WM, Zhou et al. (ICML 2025)](https://proceedings.mlr.press/v267/zhou25t.html) | Apprendre la dynamique avec des caractéristiques visuelles pré-entraînées à partir de trajectoires enregistrées. | Tester un encodeur gelé léger, face à un petit CNN entraîné localement. |
| [VL-JEPA, Chen et al. (2025)](https://arxiv.org/abs/2512.10942) | Prédire les représentations sémantiques du texte, avec décodage à la demande. | Garder le langage hors du chemin critique quand c'est possible ; le filtre de nouveauté actuel n'est pas le décodeur de VL-JEPA. |
| [DreamerV3, Hafner et al. (Nature, 2025)](https://www.nature.com/articles/s41586-025-08744-2) | Entraîner une politique et une fonction de valeur sur des trajectoires imaginées. | À terme, apprendre à atteindre un objectif évalué par le simulateur, pas seulement minimiser une erreur de prédiction. |

### Pourquoi ne pas tout empiler ?

Une recherche ultérieure sur le SIGReg [temporellement centré (2026)](https://arxiv.org/abs/2607.26924) décrit des difficultés de séparation des états en apprentissage multi-tâches. Un autre préprint, [LeJEPA Features Are Not Isotropic, and Should Not Be (2026)](https://arxiv.org/abs/2611.31216), remet en question certains aspects du prior isotrope et propose PolarReg. Ces travaux contredisent l'idée qu'une seule géométrie latente serait déjà une solution universelle.

**Décision :** tester les variantes dense, sous-espace et creuse séparément. Si un mélange est étudié ensuite, utiliser deux branches de représentation ou des pertes compatibles, et mesurer l'effondrement, la dimension effective, les performances et les changements d'état significatifs. Une représentation très creuse ne prouve pas qu'elle contient l'information importante.

## 3. Les travaux particulièrement proches du Web

| Travail | Apport | Expérience envisagée |
| --- | --- | --- |
| [GUI-JEPA, Wang et al. (2026)](https://arxiv.org/abs/2610.36877) · [code](https://github.com/bcwang-sjtu/GUI-JEPA) | Évaluation groupée de candidats d'action sous forme latente, pour agent mobile. Les auteurs observent que l'apprentissage orienté décision peut être distinct de la prédiction visuelle. | Comparer notre prédicteur à une tête directe DOM/objectif seule. Si le world model ne fait pas mieux, il faut comprendre pourquoi. |
| [WebDreamer, Gu et al. (2024)](https://arxiv.org/abs/2411.06559) | Simuler les conséquences d'actions avec un LLM avant de choisir laquelle exécuter. | Utiliser éventuellement un mentor textuel comme comparateur ; ne jamais explorer des branches hypothétiques sur un site réel. |
| [Discriminative World Models for Web Agents, Li et al. (Findings EMNLP 2026)](https://aclanthology.org/2026.findings-emnlp.2401/) | Distinguer les différents successeurs possibles d'un même état à partir de données ramifiées. | Expérience centrale : prédire le vrai successeur d'un clic parmi d'autres actions depuis la même page réinitialisée. |
| [WebWorld, Xiao et al. (2026)](https://arxiv.org/abs/2602.14721) | Simulateur Web entraîné sur de grandes quantités d'interactions pour produire et évaluer des trajectoires. | Appliquer l'idée à petite échelle avec notre propre site synthétique. Ne pas aspirer le Web pour imiter leur volume de données. |
| [Qwen-AgentWorld (2026), équipe Qwen](https://qwen.ai/blog?id=qwen-agentworld) · [dépôt officiel](https://github.com/QwenLM/Qwen-AgentWorld) | Modèle textuel de simulation multi-domaines (Web, terminal, OS, etc.) et AgentWorldBench. | Inspirer le format des transitions entre actions et observations. Le modèle publié 35B-A3B est trop ambitieux comme dépendance de base : ses 3 B actifs ne dispensent pas de stocker les 35 B totaux. Pas d'installation prévue. |
| [WAC, Shen et al. (2026)](https://arxiv.org/abs/2602.15384) | Correction d'actions à partir des conséquences simulées et d'un retour critique. | Introduire une vérification après action et une abstention. Le contrôle de sécurité restera indépendant du modèle. |

Une intuition prometteuse : au lieu d'apprendre seulement que « la page a changé », apprendre **quelle action provoque quelle différence sémantique**. Deux liens identiques en apparence peuvent conduire à des états complètement différents. Le benchmark doit nous obliger à les distinguer.

## 4. Planification et mémoire

- [WARP-JEPA (2026)](https://arxiv.org/abs/2611.10806) : un proposeur appris remplace une partie du calcul de planification à l'inférence dans des modèles hiérarchiques gelés. Pour nous, d'abord comparer une recherche dans un graphe et des sous-objectifs courts ; proposer des trajectoires avec un réseau seulement quand le coût de recherche devient mesurable.
- [The Planning Limits of Latent World Models (2026)](https://arxiv.org/abs/2609.39235) : les auteurs montrent des limites d'horizon en manipulation physique, même lorsque la simulation est exacte. L'agent Web doit donc replanifier après chaque action et décomposer ses objectifs, plutôt que prétendre imaginer vingt clics parfaitement.
- La mémoire épisodique durable (états, transitions, résultats, dates, contexte) est une conception propre au projet. Un graphe est plus facile à inspecter qu'une prédiction opaque ; son utilité et sa robustesse restent à tester.

### Une correction d'attribution importante

Le véritable [MC-JEPA, Bardes, Ponce et LeCun (2023)](https://arxiv.org/abs/2307.12698) concerne les représentations de mouvement et de contenu, pas une chaîne de Markov. Notre classe `MarkovLatentChain` (et le libellé historique MCJEPA/HMM-JEPA) est une heuristique interne. Elle devrait évoluer vers un nom explicite : **Action-Conditioned Prototype Graph** (ACPG), si l'expérience est concluante. Aucune confusion de paternité scientifique.

## 5. Contrôle, robustesse et confiance

[WM-TRUST, Akbaş et al. (2026)](https://arxiv.org/abs/2612.00270) étudie la fiabilité des modèles du monde suivant plusieurs axes, dont causalité, propagation des erreurs, confidentialité et robustesse. Notre score WM-Trust v8 n'en est pas une implémentation. Il est calculé après une action, ne représente pas une probabilité de réussite et ne suffit pas à autoriser l'action suivante.

[AgentDojo, Debenedetti et al. (NeurIPS 2024)](https://arxiv.org/abs/2406.13352) montre pourquoi les données dont se nourrit un agent à outils doivent être considérées comme non fiables. Une page Web ne devient pas une consigne parce qu'elle contient du texte impératif. Les actions doivent respecter des permissions indépendantes des prédictions du modèle et des suggestions Ollama.

**Plan pour NOSTROMO :**
- enregistrer une prédiction avant action, puis le résultat réel ;
- distinguer succès objectif, divergence visuelle et erreur structurelle ;
- estimer et calibrer le risque sur des exemples tenus à l'écart ;
- savoir s'abstenir avant une action et revenir à une politique simple ;
- isoler navigation, apprentissage et exécution ; limiter pouvoir d'action et trafic au laboratoire de test.

## 6. Un benchmark plutôt qu'une démo

- [WebArena, Zhou et al. (2023)](https://arxiv.org/abs/2307.13854) : tâches Web avec évaluation d'état final reproductible.
- [BrowserGym, Le Sellier de Chezelles et al. (2024)](https://arxiv.org/abs/2412.05467) : interface commune et standardisation des expériences pour agents Web.
- Commencer avec un site de test local plus petit, inspiré de ces méthodes. Les tâches TSSR fictives fourniront des critères objectifs ; passer ensuite à BrowserGym dans un environnement isolé si les premiers résultats sont convaincants.

Voir [PROTOCOLE_EXPERIMENTAL.md](PROTOCOLE_EXPERIMENTAL.md) pour le plan de mesure et [VISION_NOSTROMO.md](VISION_NOSTROMO.md) pour l'architecture future.

## 7. Priorités de lecture

1. LeWorldModel et Sub-JEPA : comprendre la stabilité des représentations.
2. GUI-JEPA et Discriminative World Models : comprendre le lien entre représentation et décision.
3. WebArena, BrowserGym : comprendre la mesure avant l'optimisation.
4. WARP-JEPA et Planning Limits : comprendre quand la planification devient utile.
5. WM-TRUST et AgentDojo : comprendre quand notre agent devrait refuser d'agir.

Les articles, dépôts et poids ont leurs propres conditions d'utilisation. Le MIT de NOSTROMO ne couvre pas automatiquement leurs ressources. Vérifier chaque licence et version avant toute intégration. Aucun modèle, poids ni code tiers de ces projets n'a été importé pour cette veille.

> Les papiers donnent des idées. Les tests rendent leur verdict. Le moteur doit gagner sa place dans le rack.

## Addendum — orientation CRYPTO-LAB

Les modèles du monde Web étudiés ici restent les fondations de la perception et de la navigation. Le terrain métier devient l'apprentissage du marché crypto avec Freqtrade en simulation. Relier les observations web aux événements de marché exige des données datées, une évaluation chronologique sans fuite temporelle et des comparateurs simples. Aucun article de cette veille ne démontre la rentabilité du prototype. Voir [la nouvelle mission](CRYPTO_LAB.md) et [son protocole](PROTOCOLE_EXPERIMENTAL.md#extension-prioritaire--crypto-lab).
