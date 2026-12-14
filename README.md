# PDF Studio — application web locale

## Installation

Prérequis : Python 3.10 ou plus récent. Dans le dossier extrait :

```bash
python -m venv .venv
```

Activation Windows : `.venv\Scripts\activate`  
Activation macOS/Linux : `source .venv/bin/activate`

```bash
python3 -m pip install -r requirements.txt
python3 app.py
```

Le navigateur s'ouvre sur **http://127.0.0.1:8765**. Pour un autre port : `python app.py --port 8080`. Arrêt : Ctrl+C. Ne pas ouvrir directement index.html (file://).

## Utilisation

- Ouvrir un PDF (jusqu'à 50 Mo), naviguer, zoomer.
- Modifier le texte horizontal existant : sélectionner un bloc encadré, puis modifier le texte, la police (Helvetica, Times, Courier), la taille (0,5–300 pt), la couleur, le gras, l’italique, l’alignement et l’interligne. Les propriétés détectées sont préremplies avec un aperçu approximatif. Le bouton « Style d’origine » rétablit les contrôles de style sans rétablir le texte. La taille choisie est appliquée sans réduction automatique. Le texte original est supprimé et le nouveau texte est inséré.
- Supprimer le texte existant : dans « Modifier / supprimer le texte », sélectionner un bloc puis cliquer sur « Supprimer le texte », ou vider le champ et cliquer sur « Appliquer ». Le texte est retiré du contenu de page ; les images et le fond vectoriel sont préservés. Annuler permet de revenir en arrière. Pour les documents complexes, des caractères voisins peuvent être affectés ; vérifier le résultat. Ce n’est pas un outil complet d’anonymisation (métadonnées, pièces jointes et autres occurrences ne sont pas traitées).
- Ajouter du texte, surligner, dessiner, ajouter des rectangles ou masquer visuellement une zone.
- Faire pivoter, ajouter ou supprimer une page.
- Annuler/rétablir les modifications (jusqu'à 15 étapes, selon la mémoire).
- Exporter le PDF modifié ; l'original n'est pas écrasé.

## Architecture

Interface HTML/CSS/JavaScript sans dépendance externe. Serveur HTTP local Python et PyMuPDF. Le PDF de travail et l'historique sont conservés en mémoire ; aucun téléversement distant. Un seul document de travail par processus, partagé entre ses onglets. Ne pas exposer ce serveur à Internet. Installation initiale de PyMuPDF requise ; fonctionnement ensuite hors ligne.

## Limites

Les scans sans couche texte ne sont pas éditables par remplacement de texte (pas d'OCR). Le remplacement s'effectue par bloc horizontal, avec approximation de police et sans recomposition du contenu voisin. Plusieurs lignes sont possibles, avec une origine et un alignement liés au bloc initial. Un texte agrandi peut chevaucher les autres éléments ; une sortie des limites de page est refusée. Les styles sont appliqués à tout le bloc, pas à une sélection de caractères. Les documents à mise en page complexe peuvent nécessiter des retouches ; vérifiez le PDF exporté. Les ajouts utilisent des polices standard et l'encodage Windows-1252. Les PDF protégés par mot de passe ne sont pas pris en charge. Le masquage blanc n'est pas une suppression sécurisée ; ne pas l'utiliser pour caviarder des informations confidentielles. Modifier un PDF signé peut invalider la signature. Pas d'enregistrement automatique : exportez avant de fermer. Les formulaires interactifs ne sont pas édités par cette interface.

PyMuPDF est distribué sous licence AGPL ou commerciale ; vérifiez les obligations applicables si vous redistribuez ou commercialisez l'application.

## Tests

Exécuter `python -m unittest -v test_formatting` pour vérifier le moteur de mise en forme, l’alignement, les limites de page, la suppression et les pages pivotées.
