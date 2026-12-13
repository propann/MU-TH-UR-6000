# Sous le capot — v8

Le prototype regroupe encore le moteur, le navigateur et le cockpit dans un seul fichier Python. C'est pratique pour expérimenter, moins pour maintenir : la séparation en modules est une piste de travail.

## La boucle principale

1. Chromium (Playwright) charge et observe la page : image redimensionnée à 128 × 128, titre, URL et candidats interactifs. Un nouvel onglet est mémorisé par le callback puis synchronisé lors de la prochaine observation.
2. L'encodeur visuel produit un vecteur latent de 192 dimensions. Le DOM fournit jusqu'à 22 éléments visibles plus deux défilements (24 candidats au total). La classe principale est désormais `WeylandJEPA` ; l'ancien nom `WeylandJEPAv8` reste disponible.
3. Le prédicteur estime l'état latent suivant pour les actions candidates. Le choix est probabiliste : curiosité, similarité textuelle, utilité et atteignabilité Markov.
4. L'agent effectue l'action et observe le nouvel état. Les transitions dont le changement dépasse le seuil de nouveauté alimentent un buffer de 256 entrées.
5. À partir de 16 transitions, une mise à jour AdamW combine prédiction, alignement texte-image, tête de décision, régularisation orthogonale, parcimonie et prototypes.
6. FastAPI sert le cockpit sur `127.0.0.1:8080`. L'interface interroge périodiquement `/api/state`.

## Briques expérimentales

| Élément | Implémentation |
| --- | --- |
| Représentation creuse | `SparseVisualEncoder`, `RepReLU` |
| Texte | `FastTextEncoder`, projection dans le latent |
| Prédiction | `CandidateActionPredictor`, `AdaLNZeroBlock` |
| Décision | `DecisionAlignedHead` |
| Transitions | `MarkovLatentChain` : 32 prototypes appris, horizon 3 utilisé comme score d'atteignabilité |
| Régularisation | `SubJEPALoss` : base orthogonale QR, fonctions caractéristiques |
| Assistance | `ask_ollama_mentor` : indice conseillé si l'option est active et WM-Trust inférieur à 55 % |

**Précision de nomenclature :** le MC-JEPA publié par Bardes et al. concerne le mouvement et le contenu. La chaîne de Markov de la v8 est une conception interne non conditionnée par l'action ; voir [la veille scientifique](DOSSIER_RECHERCHE_2026.md#4-planification-et-mémoire).

Il s'agit de briques inspirées de travaux JEPA, pas de reproductions certifiées de leurs architectures. L'horizon Markov ne constitue pas une garantie de planification de trois clics. Le conseil Ollama remplace ponctuellement le choix d'action ; il n'y a pas de perte de distillation supervisée dédiée dans cette version.

## Indicateurs et données

- WM-Trust combine erreur de prédiction et différence d'amplitude des changements latents. Ce n'est ni une probabilité calibrée ni une preuve de causalité.
- La parcimonie est calculée à partir des activations inférieures ou égales à 0,0001. Le cockpit montre les 64 premières composantes, pas nécessairement les 64 plus actives.
- Une découverte est enregistrée lorsqu'un mot de l'objectif correspond au titre et qu'un extrait suffisamment long est disponible. Son score est heuristique.
- `weights/` contient les checkpoints locaux (sauvegarde tous les 100 pas et en fin de boucle normale). `discoveries/` contient les notes Markdown locales. Aucun de ces résultats n'est fourni ou versionné.

## Exploitation

| Méthode | Route | Usage |
| --- | --- | --- |
| GET | `/` | cockpit |
| GET | `/api/state` | télémétrie |
| POST | `/api/pause` | pause/reprise |
| POST | `/api/ollama` | assistance facultative |
| POST | `/api/command` | objectif, URL ou mode libre, JSON avec champ `text` |

Lors de l'arrêt de FastAPI, le drapeau de la boucle d'agent est désactivé ; le programme principal attend le thread au maximum cinq secondes. L'arrêt et la sauvegarde complète restent à qualifier en exécution réelle.

Le service n'est pas authentifié ; conserver l'écoute locale. Le navigateur part d'une session vierge et peut interagir avec des sites, donc utiliser une VM ou un environnement de test et éviter les comptes ou données sensibles. Même en pause, le chargement initial accède au réseau. Ne charger que des checkpoints de confiance.

## Ce qu'il faut encore mesurer

Mémoire RSS, VRAM, nombre de paramètres et taille réelle des checkpoints, latence p50/p95, taux de réussite sur scénarios reproductibles, robustesse de l'apprentissage, comparaison avec une politique aléatoire. Pas de chiffre annoncé tant qu'il n'a pas été mesuré.


## Vers les prochaines versions

La [vision NOSTROMO](VISION_NOSTROMO.md) précise les limites observées par lecture statique de la v8 et les pistes d'évolution. Le [protocole expérimental](PROTOCOLE_EXPERIMENTAL.md) fixe les comparateurs et les mesures à préparer. Aucune de ces nouvelles briques n'est encore implémentée.

Voir aussi le [guide d'utilisation](GUIDE.md).

## Nouvelle mission crypto

Cette page décrit le moteur de navigation générale conservé (`make run-web`). Le moteur crypto distinct (`make run`) ajoute une tête de décision et un contrôleur Freqtrade en simulation, décrits dans [CRYPTO-LAB](CRYPTO_LAB.md). Les checkpoints sont distincts.
