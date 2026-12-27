#!/usr/bin/env bash
# Lit ou enregistre la branche « data ». Elle ne contient qu'un seul commit, remplacé à chaque
# fois : le dépôt ne grossit donc pas malgré des actualisations fréquentes.
#   scripts/data.sh load               récupère les données dans .data/
#   scripts/data.sh save               enregistre .data/
#   scripts/data.sh deployed <version> note la version mise en ligne
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

load() {
  rm -rf .data && mkdir .data
  local status=0
  git ls-remote --exit-code --heads origin refs/heads/data >/dev/null || status=$?
  if [ "$status" -eq 2 ]; then
    echo "Première exécution : la branche data sera créée."
    : > .git/data-base
    return
  fi
  # Toute autre erreur arrête l'exécution, pour ne jamais écraser des données existantes.
  [ "$status" -eq 0 ] || exit "$status"
  git fetch --quiet --depth=1 origin refs/heads/data
  git rev-parse FETCH_HEAD > .git/data-base
  git archive FETCH_HEAD | tar -x -C .data
}

save() {
  local base tree commit
  base=$(cat .git/data-base)
  export GIT_INDEX_FILE="$PWD/.git/data-index"
  rm -f "$GIT_INDEX_FILE"
  (cd .data && git --git-dir=../.git --work-tree=. add --all --force .)
  tree=$(git write-tree)
  if [ -n "$base" ] && [ "$tree" = "$(git rev-parse "$base^{tree}")" ]; then
    echo "Aucune donnée modifiée."
    return
  fi
  commit=$(GIT_AUTHOR_NAME=rss-generator GIT_AUTHOR_EMAIL=actions@users.noreply.github.com \
    GIT_COMMITTER_NAME=rss-generator GIT_COMMITTER_EMAIL=actions@users.noreply.github.com \
    git commit-tree "$tree" -m "Données des flux")
  git push --quiet --force-with-lease="refs/heads/data:$base" origin "$commit:refs/heads/data"
  echo "$commit" > .git/data-base
}

case "${1:-}" in
  load) load ;;
  save) save ;;
  deployed) load; printf '%s\n' "$2" > .data/deployed.txt; save ;;
  *) echo "Usage : data.sh load|save|deployed <version>" >&2; exit 64 ;;
esac
