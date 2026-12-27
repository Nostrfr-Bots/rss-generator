"""Essai réel du script d'enregistrement, avec un dépôt Git distant temporaire."""
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_branche_de_donnees(tmp_path):
    def git(*args, cwd=tmp_path / "local"):
        return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

    def data(*args, ok=True):
        done = subprocess.run(["bash", "scripts/data.sh", *args], cwd=tmp_path / "local", capture_output=True, text=True)
        assert (done.returncode == 0) == ok, done.stderr

    git("init", "-q", "--bare", "distant", cwd=tmp_path)
    git("clone", "-q", "distant", "local", cwd=tmp_path)
    local = tmp_path / "local"
    shutil.copytree(ROOT / "scripts", local / "scripts")

    data("load"); (local / ".data/feeds").mkdir(); (local / ".data/feeds/a.xml").write_text("un"); data("save")
    data("load"); assert (local / ".data/feeds/a.xml").read_text() == "un"
    (local / ".data/feeds/a.xml").unlink(); (local / ".data/feeds.json").write_text("{}"); data("save")
    data("deployed", "abc")
    assert git("ls-tree", "-r", "--name-only", "data", cwd=tmp_path / "distant").split() == ["deployed.txt", "feeds.json"]
    assert git("rev-list", "--count", "data", cwd=tmp_path / "distant") == "1"

    git("remote", "set-url", "origin", str(tmp_path / "absent"))   # panne : ne pas repartir de zéro
    data("load", ok=False)
