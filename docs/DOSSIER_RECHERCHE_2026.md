# Carnet de recherche — World models

Ce fichier est une synthèse de travail des pistes présentes dans l'archive de départ, pas une revue scientifique validée. Le document d'origine du Drive contenait des caractères de contrôle et des métadonnées d'export ; il reste archivé à sa source, hors du Git public. Aucun résultat de publication ou chiffre de performance n'est repris sans vérification.

## Questions à creuser

- **JEPA (Joint-Embedding Predictive Architecture)** : peut-on prédire une représentation d'une page plutôt que son image complète ?
- **GUI-JEPA** : comment utiliser conjointement l'image et les candidats DOM pour guider les actions ?
- **Sub-JEPA et régularisation** : comment éviter que l'espace latent perde de l'information utile ?
- **LpWorldModel** : les représentations creuses améliorent-elles réellement la prédiction sur ce prototype ?
- **MCJEPA / transitions Markov** : les prototypes appris rendent-ils les trajectoires plus utiles que la simple similarité d'un titre ?
- **VL-JEPA** : le filtre de nouveauté évite-t-il des mises à jour inutiles sans perdre de transitions importantes ?
- **WM-Trust** : comment mesurer et calibrer un indicateur de confiance qui reste honnête ?

Ces noms sont des pistes bibliographiques reprises de mes notes. Les publications, auteurs, liens, licences et résultats devront être vérifiés avant de les citer comme références. Les classes présentes dans le code constituent des expérimentations, pas des validations de ces travaux.

## Protocole que je veux mettre en place

1. Préparer un petit site de test local avec des tâches connues et reproductibles.
2. Comparer une politique aléatoire, une navigation guidée par texte et la politique latente.
3. Mesurer réussite, nombre d'actions, durée, RSS et, si disponible, VRAM.
4. Répéter avec des graines fixes et des checkpoints identiques.
5. Publier les résultats bruts et un résumé des échecs, y compris si l'IA fait moins bien qu'une recherche classique.

Le moteur doit gagner sa place dans le rack. Un nom de science-fiction ne suffit pas.
