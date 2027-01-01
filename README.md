# RSS Generator

Convertit des pages web en flux RSS publics, actualisés automatiquement. Gratuit et hébergé entièrement sur GitHub, sans serveur.

## Installation

Un compte GitHub suffit. Tout peut se faire depuis un téléphone.

1. **Copier l'application** : sur cette page, touchez **Use this template › Create a new repository**. Nommez le dépôt `rss-generator` et choisissez **Public**.
2. **Activer le site** : dans votre dépôt, **Settings › Pages › Source : GitHub Actions**.
3. **Démarrer** : **Actions › Flux RSS › Run workflow**, sans rien remplir.
4. **Se connecter** : après une à deux minutes, ouvrez `https://UTILISATEUR.github.io/rss-generator/` et suivez le lien pour créer votre jeton. Limitez-le au dépôt `rss-generator`, avec la seule permission **Actions : Read and write**.

Gardez le jeton dans votre gestionnaire de mots de passe : l'application ne l'enregistre pas.

## Utilisation

Touchez **Créer un flux**, indiquez l'adresse de la page et un nom, vérifiez les articles détectés, puis publiez. Chaque action prend environ une minute.

Adresse d'un flux : `https://UTILISATEUR.github.io/rss-generator/feeds/NOM.xml`

Renommer un flux change son adresse.

## À savoir

- **Fréquence** : c'est un minimum, pas une garantie. GitHub espace souvent les actualisations de 30 à 60 minutes ; un réglage plus court n'accélère rien, un réglage plus long les espace davantage. Le bouton **Actualiser** permet de ne pas attendre.
- **Pages non prises en charge** : celles qui exigent une connexion, bloquent les robots ou chargent leurs articles uniquement en JavaScript.
- **Dates** : sans date sur la page, celle de la première détection est utilisée.
- **Erreurs** : le dernier flux valide reste en ligne.
- **Confidentialité** : le dépôt étant public, la liste de vos flux l'est aussi.
- **Données** : ne supprimez pas la branche `data`, elle contient vos flux.

## Développement

```bash
pip install -r requirements-dev.txt
python -m pytest
```
