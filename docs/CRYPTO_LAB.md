# CRYPTO-LAB — L'agent, son monde et ses outils

**13 décembre 2026 — version expérimentale, apprentissage marché V2**

Le but : une IA autonome qui observe Internet, interroge son bot Freqtrade et apprend à partir des conséquences de ses décisions. Elle ne génère pas de stratégie Freqtrade et ne modifie pas la configuration du bot. Le prototype est exclusivement conçu pour la simulation `dry_run`.

## Règle fondamentale : le résultat net

Une position bénéficiaire donne un signal positif, une position déficitaire un signal négatif, un résultat nul une récompense nulle (sans mise à jour de politique). **Le mauvais résultat est une perte d'argent simulé.** Le critère est le montant réalisé net retourné par Freqtrade dans la devise de mise, frais tels que modélisés par le bot inclus, pas la variation du PnL global du portefeuille ni le nombre de clics.

Le résultat monétaire brut est journalisé. Pour l'entraînement, la récompense est bornée entre -2 et +2 afin de limiter l'amplitude du gradient ; son signe reste celui du montant net.

Exemples (montants fictifs en unités de la devise du bot) :

| Résultat de position | Récompense |
| --- | --- |
| -0,60 | -0,60 |
| 0 | 0 |
| +0,45 | +0,45 |
| -3,00 | -2,00 (borne d'entraînement) |

Un ordre accepté n'est pas un trade clôturé. L'agent garde le contexte de décision (représentation visuelle et textuelle, bot, marché, action et masque de choix). Il attend le résultat du trade identifié par son ID, paire et horodatage d'ouverture. Un autre trade, une erreur API, un montant absent/non fini ou un identifiant réutilisé n'attribuent aucune récompense. Si les décisions d'entrée et de sortie ont été toutes deux proposées et acceptées, elles reçoivent le retour de l'épisode clôturé. Ce crédit n'isole pas causalement l'effet de chacune et la politique de rejeu reste expérimentale. HOLD et les propositions non exécutées ne reçoivent pas de PnL inventé.

## Les deux boucles connectées

```mermaid
flowchart TD
    W["Navigateur : capture, texte, DOM"] --> M["Représentation JEPA"]
    F["Freqtrade : état, portefeuille, positions, whitelist, bougies"] --> O["Observation de marché clôturée"]
    M --> P["Prédicteur du marché"]
    O --> P
    M --> D["Politique HOLD / BUY / SELL"]
    O --> D
    P --> D
    D -->|simulation autorisée| T["Outil Freqtrade"]
    D -->|observation| H["Journal de proposition"]
    T --> E["Position clôturée identifiée"]
    E --> R["Montant net et récompense"]
    R --> D
    O -->|prochaine bougie clôturée| P
    M -->|transition Web| M
```

1. Le navigateur lit la page, observe l'effet du clic, mémorise les transitions Web et adapte les représentations latentes par auto-supervision.
2. Le contrôleur consulte l'état Freqtrade, les positions, le solde, la liste réelle des paires et les bougies du timeframe du bot.
3. L'agent sélectionne une paire de la whitelist selon le sujet ou le titre, à défaut par rotation ; il lit les six dernières bougies clôturées consécutives. Cinq caractéristiques normalisées résument le rendement récent, le mouvement sur cinq pas, la volatilité, l'amplitude et le volume relatif. Le contexte du bot comprend le nombre de positions, le PnL global (information d'état seulement), le score de cohérence Web et la présence d'une position sur la paire.
4. Le prédicteur marché apprend à estimer la représentation de la bougie suivante à partir de l'observation Web, de l'état du bot et du marché. Il ne reçoit le prochain état qu'après la clôture. Il est entraîné une fois pour chaque succession de deux bougies contiguës observées sur la même paire/timeframe, même en mode observation sans ordre.
5. La politique exploite la représentation Web, les caractéristiques numériques et la prévision. Elle échantillonne HOLD/BUY/SELL ; les choix indisponibles (vente sans position sur cette paire, achat si déjà en position ou limite locale atteinte) sont masqués. Le signal lexical est encore une heuristique simple.
6. Lorsqu'une demande simulée est acceptée, l'agent garde le contexte exact de la décision, vérifie la clôture via l'outil `get_trade` et effectue une mise à jour pondérée par la récompense monétaire. Les conseils Ollama restent facultatifs, uniquement pour la navigation.

Les bougies ouvertes, périmées, incomplètes ou discontinues sont exclues. La politique ne répète pas de décision sur la même bougie pour une paire/timeframe ; si les données de marché sont indisponibles, elle attend. Les ressources mises en cache sont actualisées à intervalles courts pour éviter un appel de bougies à chaque clic. Le modèle n'a pas besoin de l'utilisateur pour choisir chaque action ou calculer chaque retour.

## Outils et cockpit

- `get_snapshot` : configuration (dry-run), état, positions, solde, PnL.
- `get_whitelist` et `get_pair_candles` : observations de marché lues réellement par la boucle.
- `force_buy` / `force_sell` : demandes d'entrée longue/sortie simulées via `forceenter` et `forceexit`.
- `get_trade` : vérification de la position précise et de son résultat réalisé.
- Les commandes CLI d'analyse restent disponibles à l'opérateur, elles ne sont pas appelées automatiquement par le texte des pages.
- Le cockpit affiche la paire/timeframe, le nombre de mises à jour du marché, la dernière erreur de prévision, le nombre de retours de trades appris et le dernier résultat monétaire/récompense. Les observations, décisions et résultats sont enregistrés localement dans `logs/freqtrade_actions.jsonl`.

Sources de contrats : [REST API Freqtrade](https://www.freqtrade.io/en/stable/rest-api/), [schéma de résultat Trade](https://github.com/freqtrade/freqtrade/blob/develop/freqtrade/persistence/trade_model.py) (champs `profit_abs`, `close_profit_abs`, `realized_profit` pour la position clôturée). La compatibilité de la version du bot installé reste à qualifier.

## Mémoire persistante

La nouvelle architecture utilise `weights/weyland_crypto_market_v2.pt`. L'ancien checkpoint `weyland_crypto_jepa.pt` est préservé : au premier lancement, les paramètres Web compatibles sont chargés, mais les têtes de marché et de décision sont initialisées de nouveau.

Le nouveau checkpoint atomique inclut le modèle, l'optimiseur, les contextes des positions suivies, les dernières bougies de décision et les compteurs d'apprentissage. Il est écrit après une demande acceptée et après l'apprentissage d'un résultat, puis tous les 100 pas et à l'arrêt normal. La reprise de suivi est limitée au même endpoint local et vérifie l'identité de la position. Le buffer Web et la dernière observation de prévision restent en mémoire vive ; une transition manquante entre deux sessions n'est pas inventée.

Une demande acceptée sans identifiant et horodatage fiables n'est pas attribuable. En cas d'arrêt brutal entre la réponse du bot et la sauvegarde, elle peut manquer dans le suivi. Les traces enregistrées ne constituent pas encore un replay intégral des tenseurs pour la reproductibilité.

## Démarrage et périmètre

- `make run` : agent crypto ; `make run-web` : moteur v8 général conservé. Un seul à la fois sur `127.0.0.1:8080`.
- Une instance Freqtrade dédiée doit être en dry-run, sans clés d'échange réelles, avec sa base séparée. Voir [configuration officielle](https://www.freqtrade.io/en/stable/configuration/).
- Variables `FREQTRADE_API_URL` (par défaut http://127.0.0.1:8085), `FREQTRADE_API_USER` et `FREQTRADE_API_PASS` ; aucun secret dans Git.
- Par défaut, le modèle observe et apprend des bougies sans émettre d'ordre. `FREQTRADE_ALLOW_SIMULATED_ORDERS=1` autorise les demandes simulées après confirmation stricte du dry-run. Le budget proposé est de 50 € ou équivalent simulé dans la devise du bot : le dépôt n'a pas changé la configuration ni engagé cette somme.
- Le navigateur doit être isolé des interfaces et données sensibles ; il clique et saisit automatiquement. Le cockpit reste local et sans authentification.

## Limites restantes

Le résultat net d'un trade est un signal utile, mais ne suffit pas à démontrer que la politique est rentable : hasard, évolution générale du marché, frais simulés et stratégie déjà présente dans le bot influencent les résultats. La récompense d'épisode est une heuristique d'attribution, pas une preuve causale ; aucun gain n'est garanti. La tête de décision est nouvelle, son apprentissage initial n'est pas une expertise financière.

Le test d'entraînement CPU avec PyTorch et la recette de bout en bout Freqtrade restent à réaliser. Aucun appel à une instance réelle ou simulée n'a été effectué lors de cette revue. [Protocole expérimental](PROTOCOLE_EXPERIMENTAL.md) pour la qualification chronologique et les comparateurs.
