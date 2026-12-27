"""Point d'entrée appelé par GitHub Actions : une commande de l'interface, ou l'actualisation planifiée."""

import json
import os
import re
import sys

from .engine import Engine
from .site import build_site


def main():
    owner, repo = os.environ["GITHUB_REPOSITORY"].split("/", 1)
    engine = Engine(".data", f"https://{owner.lower()}.github.io/{repo}")
    action, request_id = os.environ.get("ACTION", ""), os.environ.get("REQUEST_ID", "")

    if action:
        if not re.fullmatch(r"[a-z0-9]{8,40}", request_id):
            sys.exit("Identifiant de demande invalide.")
        try:
            payload = json.loads(os.environ.get("PAYLOAD") or "{}")
        except ValueError:
            payload = None
        result = engine.execute(action, payload, request_id)
        print(f"{action} : {'réussi' if result['ok'] else result['message']}")
    else:
        for feed in engine.run_scheduled():
            print(f"{feed['name']} : {feed['state']['error'] or feed['state']['last_result']}, "
                  f"{feed['state']['count']} article(s)")
    engine.purge_results()
    engine.save()

    changed = build_site("site", ".data", "public", f"{owner}/{repo}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as file:
            file.write(f"deploy={str(changed).lower()}\n")


if __name__ == "__main__":
    main()
