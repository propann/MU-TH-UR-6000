# CRYPTO-LAB — Mission cryptomonnaies

**13 décembre 2026 — expérimentation**

Le but : observer des informations publiques, apprendre une représentation du Web et tester une politique de décision avec un bot Freqtrade déjà installé. Pas de nouvelle stratégie générée. Le modèle expérimental ne constitue pas un conseiller financier.

## Deux moteurs, un dépôt

- `make run` : nouvel agent crypto et cockpit de simulation.
- `make run-web` : prototype v8 original, préservé.
- Les deux écoutent sur `127.0.0.1:8080` ; ne lancer qu'un seul moteur à la fois.
- Le modèle crypto utilise son propre checkpoint `weights/weyland_crypto_jepa.pt`. Notes et journaux restent locaux.

## Freqtrade

L'agent utilise des outils REST, sans changer la stratégie, la configuration ou le mode du bot. Préparer une instance dédiée au dry-run, sans clés d'échange réelles, avec une base de données séparée. L'API locale est configurée par les variables `FREQTRADE_API_URL` (défaut : http://127.0.0.1:8085), `FREQTRADE_API_USER` et `FREQTRADE_API_PASS` ; aucun identifiant par défaut n'est stocké dans le dépôt. Ne pas mettre les secrets dans la ligne d'historique du shell ni dans Git.

Par défaut, les ordres sont désactivés. L'option `FREQTRADE_ALLOW_SIMULATED_ORDERS=1` réautorise les demandes **simulées uniquement**. Le contrôleur doit confirmer à chaque demande que le bot répond et que `dry_run` vaut le booléen JSON `true`. Une erreur, des données non disponibles ou un état ambigu bloquent l'ordre. La vérification REST n'est pas une garantie contre un changement concurrent de configuration : l'instance dédiée sans clés réelles constitue la séparation essentielle. Aucun mode réel n'est prévu.

Les outils utilisent les routes documentées `forceenter` et `forceexit` ; l'entrée forcée doit être autorisée sur le bot de simulation. Le contrôleur n'autorise pas la liquidation de toutes les positions en une seule commande. Les chemins de configuration et les arguments CLI libres ne sont pas imposés par le modèle. Les routes réellement disponibles devront être confirmées sur la version installée.

Le budget proposé de 50 € est un **budget d'expérimentation simulé**, pas une configuration appliquée. La devise du portefeuille et les paires doivent être cohérentes avec l'instance existante. Aucun montant réel n'est engagé.

Documentation officielle : [API REST](https://www.freqtrade.io/en/stable/rest-api/) · [configuration dry-run](https://www.freqtrade.io/en/stable/configuration/).

## État scientifique

- Le navigateur explore ses pages de départ, de nouvelles URL ou un thème.
- La tête de décision produit HOLD, BUY ou SELL. Un apprentissage heuristique utilise la variation du PnL simulé après certaines actions.
- Les outils de consultation des bougies et d'analyse CLI existent, mais ne sont pas encore utilisés directement par la politique de décision.
- Le PnL global peut changer pour des raisons étrangères à l'action précédente ; ce signal n'est pas une mesure causale du mérite d'une décision. L'état actuel de l'agent ne démontre aucune capacité de prévision rentable.
- Les limites de position de la politique ne sont pas une gestion complète du risque. La paire choisie à partir du texte peut être une heuristique erronée.
- L'explorateur Web interagit avec des sites ; le lancer dans un environnement isolé, sans compte personnel connecté, sans accès à des services sensibles, et avec une séparation réseau appropriée.

## Recette à réaliser

1. Démarrer en observation sur une instance de simulation dédiée. Vérifier la lecture de la télémétrie.
2. Vérifier les routes et la version Freqtrade à l'aide d'un serveur factice ou d'une simulation isolée.
3. Comparer HOLD, politique aléatoire et politique du modèle sur des données historiques rejouables, frais et slippage simulés inclus.
4. Mesurer réussite, rendement simulé, drawdown, fréquence des ordres, coût de calcul et effets du mentor. Évaluer hors période d'entraînement.
5. Publier les échecs et les résultats réels des expériences, sans prétendre que la simulation garantit un résultat futur.

Les tests unitaires sont hors ligne ; aucun entraînement, appel à une instance Freqtrade ou passage d'ordre n'a été réalisé lors de l'import.
