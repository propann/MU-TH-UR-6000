<div align="center">
  <img src="assets/banniere.svg" alt="MU-TH-UR 6000 — une petite IA qui apprend à naviguer toute seule" width="100%">

  **Un navigateur qui apprend à naviguer. Maintenant, il étudie aussi les cryptos.**

  ![Version](https://img.shields.io/badge/version-8-59C99A)
  ![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
  ![Licence](https://img.shields.io/badge/licence-MIT-777777)
  ![Statut](https://img.shields.io/badge/statut-prototype-E3A94D)

  [Démarrage](#mise-en-route) · [Sous le capot](docs/ARCHITECTURE_V8.md) · [Carnet de bord](docs/JOURNAL.md) · [Vision R&D](docs/VISION_NOSTROMO.md)
</div>

## Pourquoi ce projet ?

Je suis azoth, en formation de technicien supérieur systèmes et réseaux (TSSR). J'aime comprendre ce qui se passe sous le capot : les machines, les réseaux, les services, et maintenant les IA qui s'en servent.

L'idée de MU-TH-UR-6000 est simple : donner à une petite IA un navigateur, lui laisser observer les conséquences de ses actions, et voir si elle peut apprendre autre chose que cliquer au hasard. Le tout sans réclamer un datacenter à la NASA.

C'est un laboratoire personnel, pas un produit fini. Je travaille avec des assistants IA, notamment pour écrire et revoir du code. Mon but est de comprendre, mettre en place, tester et documenter ce que je construis. Si je ne sais pas expliquer un truc, c'est que j'ai encore du boulot.

> Le navigateur a le droit de se tromper. Le technicien, lui, doit au moins savoir où sont les logs.

## Nouvelle mission : CRYPTO-LAB

NOSTROMO explore les informations publiques sur les cryptomonnaies et expérimente une tête de décision HOLD / BUY / SELL reliée à une instance Freqtrade de simulation. Pas de stratégie Freqtrade générée : on utilise l'instance existante, avec des outils dédiés. La v8 de navigation générale reste disponible.

L'agent observe réellement le navigateur et les bougies, la whitelist et les positions du bot. Il apprend à prévoir la prochaine bougie clôturée, puis utilise les résultats nets des positions simulées identifiées pour renforcer ou pénaliser les choix. Gain net : retour positif. Perte nette : retour négatif. Les poids et le suivi des décisions sont sauvegardés localement.

> 🔴 **Priorité du moment — l'école des graphiques.** Sur le web ouvert, l'agent passait la moitié de son temps bloqué par des captchas et n'apprenait presque rien du marché. Il va d'abord s'entraîner hors ligne sur plusieurs années de vraies bougies (gros jeux de données publics Binance), passer un examen sur une période qu'il n'a jamais vue et sur Hyperliquid, son marché cible, puis revenir en direct en ne visitant que des sites de graphiques. Tout est détaillé dans le [plan d'évolution marché](docs/PLAN_EVOLUTION_MARCHE.md).

Le mode par défaut observe, apprend les bougies et propose ; les ordres simulés exigent un armement explicite et une API locale qui confirme réellement `dry_run: true`. Les résultats du modèle ne sont pas encore validés. Voir le [guide CRYPTO-LAB](docs/CRYPTO_LAB.md).

## Ce que fait le programme

- Observe une page web via une capture Chromium et les éléments interactifs de son DOM.
- Représente la page par un vecteur latent et tente de prédire ce qui changera après une action.
- Choisit des actions selon un objectif ou un mode exploration, avec un apprentissage en ligne.
- Affiche les captures, actions, erreurs de prédiction et indicateurs du modèle dans un cockpit web local.
- Enregistre des fiches Markdown de découvertes et des checkpoints PyTorch.
- Peut demander conseil à Ollama, si on active cette option. Aucun modèle Ollama n'est nécessaire pour le mode normal.

```mermaid
flowchart LR
    A[Chromium] -->|image + DOM| B[Encodeur et candidats]
    B --> C[Prédiction latente]
    C --> D[Choix d'action]
    D --> A
    A -->|nouvel état| E[Apprentissage]
    E --> C
    C --> F[Cockpit FastAPI]
    A --> G[Fiches Markdown]
```

Les indicateurs du cockpit sont des heuristiques internes, pas des garanties de fiabilité. Les performances et la consommation réelles restent à mesurer.

## Mise en route

Sur Linux, avec Python 3.10+, Git et Internet pour installer les dépendances :

```bash
git clone https://github.com/propann/MU-TH-UR-6000.git
cd MU-TH-UR-6000
make install
make run
```

`make run` lance CRYPTO-LAB ; `make run-web` lance le moteur de navigation v8 original. Les deux utilisent le même port : ne pas les lancer simultanément.

Ouvrir [http://127.0.0.1:8080](http://127.0.0.1:8080). L'agent démarre en pause après avoir chargé sa page initiale : choisir un objectif, puis cliquer sur **REPRENDRE**.

Exemple de mission : `architecture réseau IPv6`. Pour effacer l'objectif, envoyer `/libre`. Une URL HTTP(S) permet aussi de charger directement une page.

Sous Linux, Chromium peut réclamer des bibliothèques système. Utiliser au besoin `.venv/bin/python -m playwright install --with-deps chromium`.

**Ollama (facultatif).** Le bouton OLLAMA doit être activé dans le cockpit. Le serveur et le modèle doivent déjà être installés. Par défaut, le programme vise `http://localhost:11434/api/generate` et `llama3.2` ; les variables `OLLAMA_URL` et `OLLAMA_MODEL` permettent de les modifier.

## Ce que j'y travaille côté TSSR

| Domaine | Application dans ce projet |
| --- | --- |
| Linux | environnement Python isolé, dépendances, processus |
| Réseau | HTTP, services locaux, navigation, API Ollama |
| Exploitation | logs, état du service, checkpoints, diagnostic |
| Sécurité | écoute locale, séparation des données privées et du code |
| Documentation | procédure reproductible, limites et revue des changements |

## Attention, laboratoire en service

- L'agent peut cliquer et saisir du texte automatiquement. Utiliser un environnement isolé, des sites de test autorisés et sans comptes connectés. Ne pas lui fournir de secrets.
- Le cockpit est prévu pour une utilisation locale, sans authentification. Ne pas l'exposer sur Internet ou un réseau partagé. Il ne constitue pas une sandbox de sécurité.
- Les poids et découvertes restent locaux et sont exclus de Git. Avec Ollama activé, l'objectif, le titre et les libellés d'actions sont transmis au serveur configuré.
- La v8 a été importée et corrigée pour permettre les contrôles statiques. L'entraînement complet et la navigation réelle restent à qualifier.

## Le prochain voyage

Je veux explorer les modèles du monde numériques : apprendre la conséquence d'une action, mémoriser une navigation et reconnaître un incident dans un laboratoire systèmes et réseaux fictif. Avant de parler d'intelligence, il faudra battre une politique simple sur les mêmes missions.

[Le plan d'évolution marché](docs/PLAN_EVOLUTION_MARCHE.md) est l'étape urgente en cours, [la vision NOSTROMO](docs/VISION_NOSTROMO.md) pose l'architecture future, [la veille scientifique](docs/DOSSIER_RECHERCHE_2026.md) donne les sources, et [le protocole expérimental](docs/PROTOCOLE_EXPERIMENTAL.md) définit les preuves attendues. Rien de tout cela n'est annoncé comme déjà implémenté.

## Où chercher ?

| Fichier | Contenu |
| --- | --- |
| [weyland_crypto_agent.py](weyland_crypto_agent.py) | nouvelle mission crypto, agent et cockpit |
| [tools/freqtrade_controller.py](tools/freqtrade_controller.py) | outils Freqtrade, simulation uniquement |
| [tools/market_observation.py](tools/market_observation.py) | bougies clôturées, état du bot et récompense monétaire |
| [docs/CRYPTO_LAB.md](docs/CRYPTO_LAB.md) | fonctionnement et limites du laboratoire crypto |
| [weyland_jepa.py](weyland_jepa.py) | moteur v8 de navigation générale, conservé |
| [docs/ARCHITECTURE_V8.md](docs/ARCHITECTURE_V8.md) | fonctionnement, métriques et limites |
| [docs/GUIDE.md](docs/GUIDE.md) | commandes du cockpit et vérifications |
| [docs/DOSSIER_RECHERCHE_2026.md](docs/DOSSIER_RECHERCHE_2026.md) | veille scientifique sourcée |
| [docs/VISION_NOSTROMO.md](docs/VISION_NOSTROMO.md) | architecture cible et feuille de route V9–V13 |
| [docs/PROTOCOLE_EXPERIMENTAL.md](docs/PROTOCOLE_EXPERIMENTAL.md) | hypothèses, benchmarks et critères de validation |
| [docs/JOURNAL.md](docs/JOURNAL.md) | historique et état des vérifications |
| [tests/](tests/) | premiers contrôles hors ligne |

Licence [MIT](LICENSE). Projet indépendant, clin d'œil à la science-fiction, sans affiliation à une franchise.

<div align="center">

`azoth@nostromo:~$ journalctl -f`

Si ça marche du premier coup, regarder quand même les logs.

</div>
