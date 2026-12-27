# RSS Generator

Convertit des pages web en flux RSS publics, actualisés automatiquement. Tout fonctionne sur GitHub : aucun serveur, aucune base de données, aucun service payant.

- Interface d'administration : `https://UTILISATEUR.github.io/rss-generator/`
- Flux RSS : `https://UTILISATEUR.github.io/rss-generator/feeds/NOM.xml`

## Installation

### 1. Créer le dépôt

Sur GitHub, créez un dépôt **public** nommé `rss-generator`, sans README ni autre fichier. Un dépôt public donne accès gratuitement à GitHub Pages et aux exécutions illimitées de GitHub Actions.

### 2. Envoyer les fichiers

Depuis un ordinateur, dans le dossier décompressé :

```bash
git init -b main
git add -A
git commit -m "Installation"
git remote add origin https://github.com/UTILISATEUR/rss-generator.git
git push -u origin main
```

Depuis un iPhone, sans ordinateur (dans Safari) :

1. Cochez « Add a README file » en créant le dépôt.
2. **Add file › Upload files** : envoyez `rss-generator.zip` à la racine, sans changer son nom.
3. **Add file › Create new file** : nommez le fichier `.github/workflows/rss.yml`, collez le texte ci-dessous et validez avec **Commit changes**.

```yaml
name: Installation
on: push
permissions:
  contents: write
jobs:
  installer:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - run: |
          unzip -qo rss-generator.zip -x ".github/*"
          rm rss-generator.zip
          git config user.name rss-generator
          git config user.email actions@users.noreply.github.com
          git add -A
          git commit -m "Installation"
          git push
```

4. Attendez la fin de l'exécution dans l'onglet **Actions** : les fichiers sont décompressés dans le dépôt.
5. Modifiez `.github/workflows/rss.yml` : remplacez tout son contenu par celui du fichier `rss.yml` définitif, et validez.

GitHub interdit à un workflow d'en installer un autre, d'où cette dernière étape manuelle. Le fichier `tests.yml` est facultatif.

### 3. Activer GitHub Pages

Dans le dépôt : **Settings › Pages › Build and deployment › Source : GitHub Actions**.

Ouvrez ensuite **Actions › Flux RSS › Run workflow** et lancez-le sans rien remplir. Si l'étape `publier` a échoué avant l'activation de Pages, c'est normal : la mise en ligne est retentée à chaque exécution.

### 4. Créer le jeton d'administration

Ouvrez l'interface et suivez le lien « Créer un jeton sur GitHub ». Le formulaire est prérempli ; il reste à choisir :

- **Repository access** : *Only select repositories*, puis `rss-generator` ;
- **Permissions** : *Actions : Read and write* seulement (*Metadata : Read-only* est ajouté par GitHub).

Enregistrez le jeton dans un gestionnaire de mots de passe, par exemple celui de l'iPhone : il pourra le remplir à chaque connexion. L'interface ne le conserve jamais.

## Utilisation

**Créer un flux** se fait en trois étapes : adresse et nom, vérification des articles détectés, publication. Rien n'est publié avant la validation.

Chaque commande lance une exécution GitHub Actions. Comptez environ une minute, puis une autre pour la mise en ligne.

| Action | Effet |
| --- | --- |
| Actualiser | Relit la source maintenant, sans décaler la planification |
| Modifier | Nom, source, fréquence, nombre d'articles, actualisations automatiques |
| Suspendre | Arrête les actualisations ; le dernier flux valide reste en ligne |
| Supprimer | Retire le flux et son adresse, après confirmation |

Renommer un flux change son adresse publique : mettez-la à jour dans vos bots Nostr. Changer sa page source demande une nouvelle prévisualisation.

## Fonctionnement

- **Source** : si la page annonce un flux RSS ou Atom présentant les mêmes articles, il est utilisé. Sinon, les articles sont détectés dans la page.
- **Contenu** : le flux reflète la source. Un article retiré de la source quitte le flux après une lecture réussie. Aucun filtre éditorial n'est appliqué.
- **Descriptions** : limitées à 300 caractères, pour ne pas reproduire les articles.
- **Dates** : une date affichée sans fuseau est lue à l'heure de Paris (`DEFAULT_TZ` dans `rssgen/common.py`). Sans date, ou avec une durée relative du type « il y a 2 heures », la date de première détection est utilisée et conservée.
- **Auteur et image** : publiés dans `dc:creator` et `media:content`, les extensions usuelles de RSS 2.0.
- **Erreurs** : le dernier flux valide est conservé et une nouvelle tentative a lieu à l'échéance suivante. Une page n'est jugée vide que si elle l'indique elle-même ; sinon, l'absence d'article est une erreur.

### Planification

Le programme vérifie les flux aux minutes 03, 08, 13… et n'actualise que ceux arrivés à échéance. Les échéances suivent une grille fixe : un retard ne les décale pas.

**GitHub ne garantit pas la ponctualité.** Les exécutions planifiées peuvent être retardées, voire ignorées, quand sa plateforme est chargée. L'échéance manquée est alors rattrapée à l'exécution suivante. L'interface indique « en attente de GitHub » dans ce cas.

GitHub suspend aussi les planifications des dépôts publics inactifs depuis 60 jours. Le programme réactive la sienne à chaque exécution planifiée ; si GitHub vous annonce malgré tout une suspension, relancez-la dans **Actions › Flux RSS › Enable workflow**.

### Données

Les données sont dans la branche `data`, créée automatiquement et réduite à un seul commit pour que le dépôt ne grossisse pas. Ne la supprimez pas : elle contient la configuration des flux et les dates de première détection.

### Sécurité

- L'interface ne peut que déclencher le workflow, qui refuse toute commande ne venant pas du propriétaire du dépôt.
- Le jeton ne donne pas le droit de modifier le code. Il reste en mémoire le temps de la session.
- Le dépôt étant public, la configuration des flux et les prévisualisations récentes sont lisibles par tous.
- Les adresses internes sont refusées, `robots.txt` est respecté et aucun code des pages lues n'est exécuté. Les pages construites uniquement par JavaScript ne sont donc pas prises en charge.

## Développement

```bash
pip install -r requirements-dev.txt
python -m pytest
```

| Chemin | Rôle |
| --- | --- |
| `rssgen/fetch.py` | Téléchargement et contrôles d'accès |
| `rssgen/extract.py`, `rssgen/native.py` | Détection des articles, lecture des flux natifs |
| `rssgen/rss.py` | Production et validation RSS 2.0 |
| `rssgen/engine.py` | Planification, actualisation, commandes |
| `rssgen/site.py`, `scripts/data.sh` | Site public et branche de données |
| `site/` | Interface d'administration |
| `.github/workflows/` | Exécutions automatiques et tests |
