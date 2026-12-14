# PLAN D'ÉVOLUTION MARCHÉ — « l'école des graphiques »

**Priorité : 🔴 URGENCE — passe avant toutes les autres pistes de la feuille de route.**
**Statut : plan validé par l'opérateur le 14 décembre 2026. Rien n'est encore implémenté.**
**Version cible : V9-MARCHÉ (s'insère avant V9 / Banc d'essai de la [vision NOSTROMO](VISION_NOSTROMO.md)).**

Ce document décrit tout ce qu'il faut faire pour que l'agent apprenne d'abord à **lire des graphiques de marché réels**, hors ligne, avant de retourner observer le marché en direct. Chaque étape a un objectif, des livrables, des tests et un critère de passage. Aucun chiffre de performance n'est annoncé : on mesure d'abord.

---

## 0. Pourquoi c'est urgent

En conditions réelles (journée du 14 décembre 2026, environ 10 h 40 d'exécution, 2 000 entrées de visite), l'agent v8 crypto apprend presque rien :

| Constat mesuré | Valeur |
| --- | --- |
| Vraies navigations (URL changée) | 180 |
| Revisites de la même page | 1 820 (91 %) |
| Pages de vérification anti-robot (Cloudflare, captcha) | 925 (46 %) |
| Plus longue boucle sur un mur de consentement d'un réseau social | 6 h 48 |
| Mises à jour du modèle de marché | 130 |
| Ordres simulés | 0 (mode observation) |

Trois causes :

1. **Le web ouvert est un mauvais professeur.** L'agent passe la moitié de son temps bloqué, et une page de captcha qu'on fait défiler n'enseigne rien sur le marché.
2. **Le signal de marché est trop rare.** Une bougie clôturée de temps en temps et un trade clôturé encore plus rarement : il faudrait des mois pour accumuler assez d'exemples.
3. **Le modèle de monde n'est jamais vérifié.** On ne sait pas s'il prédit mieux que « rien ne change ».

**La solution** : un apprentissage **hors ligne sur des données de marché réelles et historiques** (de gros jeux de données Binance, plusieurs années), où l'on connaît toujours la suite (le corrigé), puis un examen sur une période jamais vue. Le navigateur devient secondaire et il est **cantonné aux sites de graphiques**.

---

## 1. Principes non négociables

Ils s'appliquent à toutes les phases :

- **Simulation uniquement.** `dry_run: true` vérifié en continu, ordres simulés désactivés par défaut. Aucune clé d'exchange, aucun portefeuille, aucune commande financière réelle.
- **Binance = données seulement.** Aucun compte, aucune clé, aucun ordre sur Binance.
- **Données réelles, jamais inventées.** Une bougie manquante est un trou signalé, pas une valeur interpolée. Une récompense n'est attribuée qu'au résultat net d'un trade simulé identifié.
- **Pas de triche temporelle.** Le futur ne doit jamais fuir dans l'apprentissage : découpage par dates, normalisation calculée uniquement sur le passé de chaque fenêtre.
- **Battre des références simples, ou ne rien conclure.** Chaque résultat est comparé au hasard, à la persistance (« la suite ressemble à maintenant ») et à une règle de moyenne mobile.
- **Reproductible.** Graine aléatoire, configuration, version des données (empreinte SHA-256) et version du code enregistrées avec chaque checkpoint et chaque résultat.
- **Le code amont reste lisible et testable hors ligne.** Les nouveaux modules ne dépendent ni d'Internet ni d'un exchange pendant les tests (`make test`).
- **Aucune donnée privée** dans le dépôt : pas d'IP, de domaine privé, de nom de machine, de jeton. Données de marché, poids et journaux restent hors Git.

---

## 2. Vue d'ensemble

```mermaid
flowchart LR
    subgraph P1["Phase 1 — Données"]
        BN["Archives publiques Binance<br/>(plusieurs années)"] --> ARC["Archive versionnée<br/>(feather + manifeste SHA-256)"]
        HL["API publique Hyperliquid<br/>(5 000 dernières bougies)"] --> FT["freqtrade download-data"]
        FT --> ARC
    end
    subgraph P2["Phase 2 — École des graphiques (hors ligne)"]
        ARC --> RND["Rendu de chandeliers<br/>128×128 + canal numérique"]
        RND --> JEPA["JEPA marché<br/>contexte → latent du futur"]
        JEPA --> EXAM["Examen sur période jamais vue<br/>vs hasard / persistance / moyenne mobile"]
    end
    subgraph P3["Phase 3 — Décision sur l'historique"]
        EXAM --> BT["Rejeu historique<br/>frais + funding"]
        BT --> POL["Tête HOLD / BUY / SELL"]
    end
    subgraph P4["Phase 4 — Direct encadré"]
        POL --> LIVE["Agent en dry-run<br/>sites de graphiques seulement"]
        LIVE --> MON["Suivi : dérive, calibration, résultats nets"]
    end
```

| Phase | Nom | Résultat attendu | Passage à la suite si… |
| --- | --- | --- | --- |
| 1 | Données | gros jeu Binance (entraînement) + archive Hyperliquid (examen de transfert), multi-unités de temps | contrôles qualité verts, manifeste à jour |
| 2 | École des graphiques | encodeur JEPA pré-entraîné sur graphiques réels | bat les 3 références sur la période d'examen, sans effondrement |
| 3 | Décision sur l'historique | tête HOLD/BUY/SELL entraînée sur des milliers de trades simulés | résultat net après frais > références sur période jamais vue |
| 4 | Direct encadré | agent en dry-run avec poids diplômés, navigation restreinte | métriques stables, aucune boucle de blocage > 10 min |

---

## 3. Phase 1 — Les données de marché réelles

### 3.1 Deux sources, deux rôles (décision opérateur du 14/12/2026)

| Source | Rôle | Pourquoi |
| --- | --- | --- |
| **Binance** — archives publiques de marché | **jeux de données d'entraînement**, et uniquement ça | plusieurs années d'historique, gratuites, sans clé, avec fichiers d'empreinte pour vérifier l'intégrité |
| **Hyperliquid** — API publique via Freqtrade | **marché cible** + **examen de transfert** | c'est le marché retenu pour la suite (décision du 26/11/2026), mais l'API ne donne que les 5 000 dernières bougies |

Binance ne sert **qu'à fournir des données**. Aucun compte, aucune clé et aucune passation d'ordre ne sont prévus sur Binance dans ce plan.

### 3.2 Les gros jeux de données Binance

**Ce qu'on récupère**

- Paires : `BTC`, `ETH`, `SOL`, `LINK`, `AVAX` contre `USDT`, soit les mêmes actifs que la liste Hyperliquid.
- Marché : **contrats perpétuels USDT-M** en priorité (même type de produit que les perpétuels Hyperliquid, avec historique du funding), et le comptant (spot) en complément pour remonter plus loin dans le temps (BTC et ETH depuis 2017).
- Unités de temps : `1m` archivée telle quelle (la plus fine, permet de reconstruire toutes les autres), puis `15m`, `1h`, `4h`, `1d` dérivées **et** vérifiées contre les fichiers officiels de ces unités.
- Funding des perpétuels, pour la phase 3.

**Deux façons de télécharger** (même résultat, on garde la plus simple à faire tourner) :

1. **Archives publiques de Binance** (fichiers mensuels et journaliers en CSV compressé, chacun accompagné de son fichier d'empreinte SHA-256). Le script de collecte vérifie chaque empreinte avant d'accepter un fichier.
2. **Freqtrade**, qui sait remonter l'historique Binance complet :

```bash
freqtrade download-data \
  --exchange binance --trading-mode futures \
  --pairs BTC/USDT:USDT ETH/USDT:USDT SOL/USDT:USDT LINK/USDT:USDT AVAX/USDT:USDT \
  --timeframes 1m 15m 1h 4h 1d \
  --timerange 20190901- \
  --data-format-ohlcv feather
```

**Ordre de grandeur** : environ 525 000 bougies 1 min par paire et par an. Pour 5 paires sur plusieurs années, on compte des dizaines de millions de bougies, soit quelques gigaoctets en feather. Ça tient sans difficulté sur le poste d'entraînement et sur la machine de sauvegarde. La taille réelle sera relevée dans le manifeste.

**Mise à jour** : une collecte quotidienne ajoute les journées manquantes. L'historique ancien ne change jamais : un fichier déjà vérifié n'est pas retéléchargé.

### 3.3 Hyperliquid : la limite des 5 000 bougies

L'API publique d'Hyperliquid ne renvoie que **les 5 000 dernières bougies par unité de temps** :

| Unité | Profondeur disponible (environ) |
| --- | --- |
| 15 min | 52 jours |
| 1 h | 7 mois |
| 4 h | 2 ans et 3 mois |
| 1 jour | depuis le lancement de la paire |

C'est suffisant pour son rôle d'**examen de transfert**, à condition d'**archiver chaque jour dès maintenant** pour que la profondeur s'allonge au lieu de glisser :

```bash
freqtrade download-data \
  --config config.hyperliquid.research.json \
  --timeframes 15m 1h 4h 1d \
  --data-format-ohlcv feather \
  --trading-mode futures
```

**Pourquoi un examen sur Hyperliquid ?** Les prix des mêmes actifs sont très proches d'un exchange à l'autre, mais pas identiques : volumes, mèches, funding et liquidité diffèrent. Un modèle formé sur Binance doit **prouver** qu'il fonctionne aussi sur Hyperliquid avant d'y être utilisé.

**Règle d'étiquetage** : chaque échantillon porte un champ `source` (`binance` ou `hyperliquid`). On ne mélange jamais les deux en silence, et l'examen final de transfert se fait **exclusivement sur Hyperliquid**.

### 3.4 Contrôle qualité (avant toute utilisation)

Chaque fichier passe ces contrôles, sinon il est mis en quarantaine (aucune réparation automatique) :

- horodatages strictement croissants, sans doublon, alignés sur l'unité de temps ;
- trous détectés et listés (jamais comblés par interpolation) ;
- `low ≤ open, close ≤ high`, valeurs finies et positives, volume ≥ 0 ;
- dernière bougie **clôturée** uniquement (la bougie en cours est exclue) ;
- cohérence entre unités (quatre bougies 15 min reconstituent la bougie 1 h correspondante, à l'arrondi près).

### 3.5 Archive versionnée

```
data/market/
  binance/futures/BTC_USDT_USDT-1m-futures.feather        (hors Git)
  binance/spot/BTC_USDT-1m.feather                        (hors Git)
  hyperliquid/futures/BTC_USDC_USDC-15m-futures.feather   (hors Git)
  ...
  MANIFEST.json   (hors Git : fichier, période, nb bougies, trous, SHA-256, date de collecte)
```

Chaque entraînement enregistre l'empreinte du manifeste utilisé. Une sauvegarde de l'archive est conservée sur une seconde machine.

### 3.6 Livrables et tests phase 1

| Livrable | Contenu |
| --- | --- |
| `tools/market_dataset.py` | lecture des fichiers Freqtrade, contrôles qualité, manifeste, découpage par dates |
| `tools/collect_binance.py` | téléchargement des archives publiques Binance, vérification SHA-256 de chaque fichier, conversion en feather, reprise sans retélécharger |
| `tools/collect_market.sh` | collecte quotidienne idempotente Binance + Hyperliquid (journal + code retour non nul si trou nouveau) |
| `tests/test_market_dataset.py` | tests hors ligne sur données synthétiques : trous, doublons, bougie en cours, OHLC invalide, découpage sans fuite |

**Critère de passage** : jeu Binance complet (5 paires, 1m + unités dérivées, funding) avec empreintes vérifiées ; archive Hyperliquid 5 paires × 4 unités ; contrôles verts ; collecte quotidienne active et vérifiée sur 3 jours consécutifs.

---

## 4. Phase 2 — L'école des graphiques (JEPA hors ligne)

### 4.1 L'exercice

Pour chaque position dans l'historique :

- **contexte** = les `N` dernières bougies clôturées (départ : N = 64) ;
- **cible** = les `H` bougies suivantes (départ : H = 8) ;
- le modèle encode le contexte, puis **prédit l'état latent de la cible**. Il ne prédit ni le prix exact ni les pixels : il prédit l'« idée » de la suite. C'est le principe JEPA appliqué au marché.

### 4.2 Deux façons de « voir » un graphique (comparées)

| Variante | Entrée | Pourquoi |
| --- | --- | --- |
| **A — Image** | chandeliers dessinés en 128×128 (corps, mèches, volume en bas), fond neutre, sans texte | réutilise l'encodeur visuel existant ; prépare la lecture de vrais graphiques à l'écran en phase 4 |
| **B — Numérique** | séquence normalisée : rendements logarithmiques, amplitude haut-bas, position de la clôture dans la bougie, volume relatif | plus précis que l'image, moins coûteux |
| **C — Mixte** | A + B fusionnés | à tester seulement si A et B apportent chacun quelque chose |

La variante gagnante est choisie **sur la période de validation**, jamais sur l'examen final.

**Normalisation (anti-triche)** : prix divisés par la dernière clôture du contexte ; volumes divisés par la médiane du contexte. Aucune statistique calculée sur le futur ou sur l'ensemble du jeu de données. L'unité de temps et la paire sont données en entrée (plongement appris).

### 4.3 Corrections du modèle à intégrer

Issues de la relecture du code v8 (voir aussi le §3 de la [vision NOSTROMO](VISION_NOSTROMO.md)) :

1. **Encodeur cible EMA.** La cible est encodée par une copie de l'encodeur mise à jour lentement (moyenne mobile exponentielle des poids, taux de départ 0,996). Aujourd'hui la cible est le même encodeur avec arrêt de gradient, ce qui laisse un risque d'effondrement.
2. **Régularisation anti-effondrement revue.** `SubJEPALoss` : directions de projection tirées à nouveau à chaque pas (au lieu d'une base fixe) et poids à calibrer ; tester séparément la version creuse (RepReLU + L1) et la version dense, car pousser à la fois vers « gaussien » et « 80 % de zéros » est contradictoire.
3. **Masquage temporel.** En plus de « prédire le futur », masquer des blocs de bougies au milieu du contexte et prédire leur latent, ce qui multiplie les exercices par fenêtre.
4. **Taille du modèle.** Le GPU de l'agent est utilisé à 0–3 % : on peut passer à un encodeur plus large et à un latent de 256, à mesurer.

### 4.4 Ce qu'on surveille pendant l'entraînement

| Indicateur | Pourquoi | Alerte si… |
| --- | --- | --- |
| Écart-type par dimension du latent | détecter l'effondrement | médiane < 0,01 |
| Rang effectif du latent | idem, plus fin | chute brutale ou < 10 % de la dimension |
| Perte de prédiction vs prédicteur « identité » | le modèle fait-il mieux que « rien ne change » ? | pas meilleur après 1 époque |
| Perte sur la validation | surapprentissage | remonte pendant 3 évaluations |

### 4.5 L'examen

**Découpage chronologique sur Binance**, avec une marge vide entre les blocs (au moins H bougies) pour éviter les chevauchements :

```
|——— apprentissage (≈ 70 %) ———|marge|— validation (≈ 15 %) —|marge|— examen (≈ 15 %, le plus récent) —|
```

**Examen de transfert sur Hyperliquid** : les mêmes sondes sont évaluées sur les données Hyperliquid **de la même période que l'examen Binance** (jamais vue pendant l'entraînement). Les deux résultats sont publiés côte à côte ; un écart important signale que le modèle a appris des particularités de Binance plutôt que des formes de marché.

**Sondes** : on gèle l'encodeur et on entraîne une petite couche linéaire au-dessus pour répondre à 3 questions sur la suite :

| Question | Mesure |
| --- | --- |
| Direction de la clôture dans H bougies (hausse / baisse) | exactitude équilibrée |
| Volatilité à venir (amplitude réalisée) | corrélation de rang |
| Forte variation à venir (> seuil) | AUC |

**Références à battre** (sur exactement les mêmes échantillons) :

1. le hasard (et la classe majoritaire) ;
2. la persistance : « la suite ressemble à la dernière bougie » / « la volatilité reste la même » ;
3. une règle de moyenne mobile (croisement court/long) ;
4. la même sonde sur un encodeur **non entraîné** (pour prouver que l'école apporte quelque chose).

Résultats donnés avec un intervalle de confiance (bootstrap par blocs de temps). **On s'attend à de petits écarts** : à court terme, le marché est proche de l'aléatoire. Un résultat qui ne bat pas les références est un résultat valable, publié tel quel.

### 4.6 Où et comment entraîner

- Entraînement sur le **poste GPU le plus puissant** du laboratoire (16 Go de VRAM), pas sur la machine de l'agent (4 Go).
- Sortie : `weights/chart_school_vX.pt` + `results/chart_school_vX.json` (configuration, empreinte du manifeste, graine, métriques, références).
- Le checkpoint est ensuite copié sur la machine de l'agent. Aucun poids n'entre dans Git.

### 4.7 Livrables et tests phase 2

| Livrable | Contenu |
| --- | --- |
| `tools/chart_render.py` | rendu déterministe des chandeliers 128×128 (même entrée → mêmes pixels) |
| `chart_school.py` | entraînement (EMA, masquage, régularisation), évaluation, sondes, références, export |
| `tests/test_chart_render.py` | déterminisme, bornes, bougie en cours exclue, normalisation sans futur |
| `tests/test_chart_school.py` | petit entraînement synthétique CPU : la perte baisse, l'EMA évolue, aucune fuite temporelle (test d'un jeu où le futur est aléatoire : la sonde doit rester au niveau du hasard) |
| `make school` / `make exam` | commandes reproductibles |

**Critère de passage** : sur la période d'examen **Binance et sur l'examen de transfert Hyperliquid**, au moins une sonde bat **toutes** les références avec un intervalle de confiance qui ne chevauche pas la meilleure référence, et aucun indicateur d'effondrement en alerte.

---

## 5. Phase 3 — Apprendre à décider sur l'historique

### 5.1 Le rejeu

- On rejoue l'historique Binance bougie par bougie (période d'apprentissage, puis validation), puis on examine sur la période récente de Binance **et** sur Hyperliquid.
- À chaque bougie clôturée, la tête de décision propose **HOLD, BUY ou SELL** à partir de l'encodeur diplômé (gelé au départ, puis finement ajusté si utile).
- Les trades sont simulés **avec les règles du marché visé** : frais de transaction, glissement de prix, taux de financement des perpétuels, taille de position fixe, un trade à la fois par paire. Pour l'examen final, on applique **les frais et le funding d'Hyperliquid**, puisque c'est là que l'agent sera utilisé.
- La récompense reste celle du CRYPTO-LAB : **résultat net du trade clôturé**, borné entre -2 et +2.

Le rejeu peut s'appuyer sur le backtesting Freqtrade (même moteur de frais que le bot) ou sur un simulateur interne testé contre lui. Dans ce cas, la concordance des résultats sur un même échantillon est un test obligatoire.

### 5.2 Corrections de l'apprentissage de décision

- **Ajouter une valeur de référence** (critique ou moyenne glissante des récompenses) au REINFORCE actuel, pour réduire le bruit.
- **Retirer le biais codé en dur** des listes de mots haussiers et baissiers : la tête apprend seule.
- **Pénaliser l'agitation** : les frais suffisent normalement, mais on mesure le nombre de trades par jour.
- **Pouvoir s'abstenir** : HOLD reste toujours autorisé et n'est jamais puni artificiellement.

### 5.3 Examen phase 3

Sur la période d'examen (jamais vue), comparer le résultat net après frais et funding :

| Politique | Rôle |
| --- | --- |
| Agent | candidat |
| Toujours HOLD | référence zéro |
| Achat-conservation | référence de marché |
| Aléatoire (même fréquence de trades que l'agent) | référence de hasard |
| Croisement de moyennes mobiles | référence simple |

Mesures : résultat net, perte maximale (drawdown), nombre de trades, part de trades gagnants, résultat par paire et par unité de temps.

**Critère de passage** : résultat net après frais supérieur à l'aléatoire **et** à la meilleure référence simple sur l'examen, perte maximale acceptable (seuil à fixer avant l'examen), comportement stable sur au moins 3 des 5 paires.

---

## 6. Phase 4 — Retour au direct, encadré

### 6.1 Navigation cantonnée aux sites de graphiques

Le navigateur n'a plus accès qu'à une **liste blanche de domaines**, appliquée **hors du navigateur** (au niveau du proxy réseau) ; tout le reste est refusé, redirections comprises.

| Destination | Statut | Raison |
| --- | --- | --- |
| Page de graphiques **locale** (servie par l'agent à partir de l'archive et des bougies du bot) | ✅ prioritaire | aucun blocage, mêmes données que l'école, vérifiable |
| Site d'analyse graphique grand public (version française) | ✅ | fonctionnait sans blocage lors des essais |
| Interface publique de l'exchange Hyperliquid (vue des graphiques) | ✅ | même marché que les données ; aucun portefeuille n'existe dans le navigateur, donc aucune transaction possible |
| Agrégateurs protégés par vérification anti-robot | ❌ | 46 % de pages bloquées constatées |
| Réseaux sociaux, moteurs de recherche généralistes, encyclopédies | ❌ | hors sujet, murs de consentement |

En complément :

- **Sortie d'impasse** : page de connexion, de consentement ou de vérification détectée → retour à une page de départ autorisée, destination évitée pendant un délai borné, jamais de contournement.
- **Navigateur épinglé en français** (langue et `Accept-Language`).
- **Plus de recherche libre** : l'objectif n'est jamais tapé tel quel dans un moteur.
- **Plafond de revisites** : au-delà de N revisites sans changement, changement de page de départ et signalement.

### 6.2 Raccordement au bot

- Cible : le bot de simulation tourne **sur Hyperliquid** (mêmes actifs et mêmes unités de temps que l'école). Aujourd'hui, le bot de simulation existant est configuré sur Binance (paires en USDT, 15 min). C'est cohérent avec les données d'entraînement en attendant, mais Binance ne doit servir qu'aux données : **l'alignement sur Hyperliquid se fait avant d'activer les ordres simulés** (décision opérateur, tâche U8).
- Lecture seule et `dry_run` vérifiés en continu, comme aujourd'hui. Les ordres simulés restent désactivés tant que la phase 3 n'est pas validée, puis s'activent par **décision explicite de l'opérateur**.

### 6.3 Suivi en direct

| Indicateur | Alerte |
| --- | --- |
| Écart entre la distribution des données en direct et celle de l'école (dérive) | dérive forte pendant 24 h |
| Calibration : confiance affichée vs taux de réussite réel | écart > 15 points |
| Résultat net simulé cumulé vs références jouées en parallèle | sous l'aléatoire pendant 7 jours |
| Taux de pages bloquées | > 5 % |
| Plus longue boucle sur une même page | > 10 min |

### 6.4 Apprentissage continu, sans oubli

- Le direct alimente un **jeu de données persistant** (et non plus seulement le tampon de 256 en mémoire).
- Ré-entraînement périodique hors ligne (par exemple chaque semaine) sur archive + direct, puis **réexamen complet** avant de remplacer les poids en service. Le nouveau checkpoint n'est déployé que s'il fait au moins aussi bien que l'ancien.
- Les 10 derniers checkpoints restent restaurables.

---

## 7. Ordre d'exécution (mode urgence)

| # | Tâche | Phase | Dépend de | Priorité |
| --- | --- | --- | --- | --- |
| U1a | Télécharger le **gros jeu de données Binance** (perpétuels USDT-M + spot, 1m et unités dérivées, funding, empreintes vérifiées) | 1 | — | 🔴 immédiat |
| U1b | Lancer l'**archivage quotidien Hyperliquid** (15m, 1h, 4h, 1d, 5 paires) — chaque jour perdu est perdu à jamais | 1 | — | 🔴 immédiat |
| U2 | Liste blanche de domaines + sortie d'impasse + navigateur en français | 4.1 | — | 🔴 immédiat |
| U3 | Reporter ici le correctif de navigation en cours de revue côté intégration (sortie d'impasse, navigateur en français, requêtes thématiques), une fois validé, pour que les deux copies restent identiques | 4.1 | U2 | 🔴 |
| U4 | `market_dataset.py` + `collect_binance.py` + contrôles qualité + tests | 1 | U1a | 🟠 |
| U5 | `chart_render.py` + tests de déterminisme | 2 | U4 | 🟠 |
| U6 | `chart_school.py` : EMA, masquage, indicateurs d'effondrement | 2 | U5 | 🟠 |
| U7 | Examen phase 2 (sondes + 4 références) → rapport | 2 | U6 | 🟠 |
| U8 | Alignement du bot de simulation sur Hyperliquid | 4.2 | — | 🟡 (décision opérateur) |
| U9 | Rejeu historique + tête de décision corrigée | 3 | U7 | 🟡 |
| U10 | Examen phase 3 → rapport | 3 | U9 | 🟡 |
| U11 | Page de graphiques locale | 4.1 | U4 | 🟡 |
| U12 | Déploiement des poids diplômés en dry-run + suivi | 4 | U7 (lecture), U10 (décision) | 🟡 |

U1a, U1b et U2 peuvent démarrer en parallèle tout de suite.

---

## 8. Risques et parades

| Risque | Parade |
| --- | --- |
| Historique Hyperliquid trop court (limite 5 000 bougies) | entraînement sur le gros jeu Binance ; Hyperliquid réservé à l'examen de transfert ; archivage quotidien immédiat |
| Le modèle apprend des particularités de Binance | examen de transfert obligatoire sur Hyperliquid, champ `source` sur chaque échantillon, résultats publiés côte à côte |
| Fuite du futur dans l'apprentissage | découpage chronologique avec marges, normalisation par fenêtre, test automatique « futur aléatoire » |
| Effondrement de la représentation | encodeur cible EMA, régularisation revue, indicateurs d'alerte |
| Surapprentissage d'une période de marché | examen sur la période la plus récente, résultats par paire, ré-examen régulier |
| Faux espoir sur un résultat chanceux | intervalles de confiance, références obligatoires, seuils fixés avant l'examen |
| Écart entre simulation et réalité (frais, funding, glissement) | frais et funding réels d'Hyperliquid, concordance avec le backtesting Freqtrade |
| Données différentes entre école et direct | bot aligné sur Hyperliquid (U8), surveillance de dérive |
| Retour des boucles de navigation | liste blanche appliquée par le proxy, plafond de revisites, alerte > 10 min |

---

## 9. Définition de « fini » pour ce plan

- Les 4 phases ont chacune un **rapport d'examen** publié (y compris si le résultat est négatif).
- Tous les nouveaux modules ont des **tests hors ligne** qui passent avec `make test`.
- Chaque checkpoint en service est traçable : version du code, empreinte des données, graine, métriques.
- L'agent en direct n'a jamais quitté la liste blanche et n'a passé aucun ordre réel.
- Le [carnet de bord](JOURNAL.md) et la [vision NOSTROMO](VISION_NOSTROMO.md) sont à jour.

Retour : [vision NOSTROMO](VISION_NOSTROMO.md) · [CRYPTO-LAB](CRYPTO_LAB.md) · [protocole expérimental](PROTOCOLE_EXPERIMENTAL.md)
