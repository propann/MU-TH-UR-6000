# Guide d'utilisation et vérifications

## Commandes `Makefile`

```bash
make install   # crée .venv, installe requirements.txt et Chromium Playwright
make run       # lance weyland_jepa.py avec le Python de .venv
make test      # exécute les tests unitaires hors ligne
make clean     # supprime caches et fichiers .log locaux
```

## Commandes du cockpit

- **Texte libre** (ex. `architecture réseau IPv6`) : définit l'objectif courant.
- **URL `http://` ou `https://`** : charge directement la page indiquée.
- **`/libre`** (ou bouton `LIBRE`) : efface l'objectif et repasse en exploration libre.
- **Bouton `REPRENDRE` / `PAUSE`** : démarre ou suspend la boucle d'exploration.
- **Bouton `OLLAMA: OFF/ON`** : active ou coupe l'appel ponctuel au mentor local.

## Précautions

Le chargement de la page initiale se produit même en pause. Utiliser un environnement de test autorisé et isolé, sans comptes connectés ni données sensibles. Le cockpit sans authentification doit rester sur la boucle locale ; Ollama est désactivé par défaut. La demande d'arrêt du serveur déclenche l'arrêt de l'agent, mais la sauvegarde en cas de blocage n'est pas garantie : le processus attend le thread pendant cinq secondes au maximum.

## Ce qu'il reste à qualifier

1. Lancer le programme dans un environnement disposant de PyTorch et Chromium et vérifier le cycle complet (pause/reprise, sauvegarde d'un checkpoint tous les 100 pas, arrêt propre).
2. Tester sur un petit site de test local pour comparer le comportement avec et sans objectif, et relever la consommation CPU/RAM/VRAM.
3. Découper `weyland_jepa.py` en modules distincts si le projet évolue au-delà de l'expérimentation.
