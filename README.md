# Mon projet

Site statique de tableaux de bord personnels publié avec GitHub Pages : météo et marées à Brest, presse crypto, presse navale et presse défense. TB EMAIL et les données privées ne sont pas publiés.

## Automatisation toutes les 4 heures

Le workflow `.github/workflows/tb-dashboards.yml` utilise le cron `0 */4 * * *` : six exécutions par jour à 00:00, 04:00, 08:00, 12:00, 16:00 et 20:00 UTC. Les horaires locaux à Paris varient selon l’heure d’hiver ou d’été.

À chaque exécution, les scripts :

1. lisent en priorité les API JSON Open-Meteo et api-maree.fr, avec Météo-France et cabaigne.net en secours ;
2. lisent les flux RSS francophones configurés dans `config/dashboards.json` ;
3. valident les données, les dates et les liens HTTPS ;
4. régénèrent uniquement les zones de contenu des pages, en conservant le CSS et la navigation ;
5. conservent la dernière version valide si une source échoue ;
6. ne commitent que les données réellement modifiées.

Les API JSON documentées sont prioritaires pour éviter de dépendre du JavaScript des pages. Si une API échoue, le parseur HTML correspondant prend le relais. La vigilance officielle indisponible est signalée avec un lien vers Météo-France, sans valeur inventée. Les coefficients fournis par api-maree.fr sont présentés comme estimés, avec attribution IFREMER / PREVIMER / REFMAR et licence CC BY 4.0.

L’état de `.tb-dashboards-state.json` évite les commits lorsque les données n’ont pas changé. Les résumés d’actualité sont extractifs : aucune IA, aucune clé API Mistral et aucune traduction automatique ne sont utilisées.

## Prérequis

Le secret de dépôt GitHub Actions `TB_GITHUB_TOKEN` doit contenir un PAT à permissions fines limité à `Germ1M/mon-projet`, avec la permission **Contents: Read and write**. Ne jamais committer cette valeur.

## Tests locaux

Les tests utilisent des fixtures et ne nécessitent aucun accès réseau :

```bash
python3 -m venv /tmp/tb-venv
. /tmp/tb-venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Pour simuler une exécution avec les sources réelles, sans écrire ni committer :

```bash
python scripts/update_dashboards.py
```

Cette commande affiche les statuts et les diffs. Elle échoue si toutes les sources sont indisponibles.

## Test manuel dans GitHub Actions

La PR exécute automatiquement les tests et un dry-run avec les sources réelles, sans publication.

Après revue et fusion de la PR :

1. Ouvrir **Actions → TB Dashboards → Run workflow**.
2. Choisir `master` et laisser `publish` à `false` pour un dry-run.
3. Vérifier les logs, les sources et les diffs.
4. Uniquement après approbation, relancer avec `publish` à `true` pour effectuer une publication réelle unique sur `master`.

Le script refuse de publier depuis une autre branche, depuis une copie de travail sale ou sans `TB_GITHUB_TOKEN`. Il n’utilise jamais de force-push.

## Activer ou désactiver le schedule

Par défaut, les exécutions planifiées sont ignorées. Après un test réel validé, créer la variable de dépôt Actions :

- **Name** : `TB_PUBLISH_ENABLED`
- **Value** : `true`

Elle se trouve dans **Settings → Secrets and variables → Actions → Variables**. Le schedule devient alors actif. Pour le suspendre, mettre la variable à `false` ou la supprimer. Les tests manuels en dry-run restent possibles dans tous les cas.

## Structure

- `scripts/tb_dashboards/sources.py` : HTTP, parsing météo/marées/RSS et filtrage.
- `scripts/tb_dashboards/render.py` : rendu HTML échappé et conservation du gabarit.
- `scripts/tb_dashboards/updater.py` : état, détection des changements et publication Git.
- `scripts/update_dashboards.py` : interface en ligne de commande.
- `config/dashboards.json` : sources, mots-clés, rubriques et limites.
- `tests/` : tests unitaires et d’intégration hors ligne.
