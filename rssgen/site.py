"""Assemble le site public (interface et flux) et indique s'il diffère de la version en ligne."""

import hashlib
import json
import shutil
from pathlib import Path


def build_site(source, data, target, repository):
    source, data, target = Path(source), Path(data), Path(target)
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(source, target)
    (target / "feeds").mkdir()
    for feed in json.loads((data / "feeds.json").read_text("utf-8"))["feeds"]:
        path = data / "feeds" / f"{feed['slug']}.xml"
        if path.exists():
            shutil.copy(path, target / "feeds")
    (target / "repo.json").write_text(json.dumps({"repository": repository}), "utf-8")

    digest = hashlib.sha256()
    for path in sorted(p for p in target.rglob("*") if p.is_file()):
        content = path.read_bytes()
        digest.update(f"{path.relative_to(target)}:{len(content)}:".encode() + content)
    (target / "version.txt").write_text(digest.hexdigest(), "utf-8")
    deployed = data / "deployed.txt"      # écrit seulement après une mise en ligne réussie
    return not deployed.exists() or deployed.read_text("utf-8").strip() != digest.hexdigest()
