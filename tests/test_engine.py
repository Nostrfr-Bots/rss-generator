from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import pytest
from lxml import etree

from rssgen.engine import Engine, next_slot, slot
from rssgen.fetch import SourceError
from rssgen.rss import InvalidFeed, validate
from rssgen.site import build_site

from . import tvl
from .conftest import BASE, listing

URL = "https://site.fr/actus"
A = ("Premier article du jour", "/actu/premier-article", "2026-12-26T10:00:00+01:00")
B = ("Deuxième article du jour", "/actu/deuxieme-article", "2026-12-26T12:00:00+01:00")
C = ("Article sans aucune date", "/actu/article-sans-date", None)


def make(engine, web, now, name="Mon flux", page=None, **settings):
    """Crée un flux par le parcours réel : prévisualisation puis validation."""
    web[URL] = page or listing(A, B)
    e = engine(now)
    assert e.execute("preview", {"name": name, "url": URL}, "apercu01")["ok"]
    result = e.execute("create", {"name": name, "preview_id": "apercu01", **settings}, "creation")
    assert result["ok"], result["message"]
    e.save()
    return e.feeds[-1]["id"]


def items(root, slug="mon-flux"):
    return etree.parse(root / f"feeds/{slug}.xml").findall("channel/item")


def links(root, slug="mon-flux"):
    return [i.findtext("link").rsplit("/", 1)[-1] for i in items(root, slug)]


# --- Planification ---

@pytest.mark.parametrize("interval, expected", [
    (5, "7:03 7:08 7:13 7:18"), (10, "7:03 7:13 7:23 7:33"), (15, "7:03 7:18 7:33 7:48"),
    (30, "7:03 7:33 8:03 8:33"), (60, "7:03 8:03 9:03 10:03")])
def test_grille_des_echeances(at, interval, expected):
    feed = {"auto": True, "interval": interval, "state": {"last_slot": at(6, 58).isoformat()}}
    seen = []
    for minute in range(24 * 60):                      # une exécution chaque minute, dès 7h00
        now = at(7, 0) + timedelta(minutes=minute)
        last = datetime.fromisoformat(feed["state"]["last_slot"])
        if slot(now, interval) > last:
            seen.append(f"{now.hour}:{now.minute:02}")
            feed["state"]["last_slot"] = slot(now, interval).isoformat()
    assert " ".join(seen[:4]) == expected


def test_retard_sans_derive(at):
    assert slot(at(7, 17), 10) == at(7, 13)
    feed = {"auto": True, "interval": 10, "state": {"last_slot": at(7, 13).isoformat()}}
    assert next_slot(feed, at(7, 17)) == at(7, 23).isoformat()


def test_seuls_les_flux_a_echeance_sont_actualises(engine, web, at):
    make(engine, web, at(7, 3), "Rapide")
    make(engine, web, at(7, 3), "Lent", interval=60)
    e = engine(at(7, 9))
    assert [f["name"] for f in e.run_scheduled()] == ["Rapide"]
    e.save()
    assert engine(at(7, 12)).run_scheduled() == []     # déjà traité pour 7h08
    assert len(engine(at(8, 4)).run_scheduled()) == 2


def test_actualisation_manuelle_ne_decale_rien(engine, web, at):
    feed_id = make(engine, web, at(7, 3), interval=30)
    e = engine(at(7, 20))
    before = e.feeds[0]["state"]["last_slot"]
    assert e.execute("refresh", {"id": feed_id}, "manuelle")["ok"]
    e.save()
    assert e.feeds[0]["state"]["last_slot"] == before
    assert e.feeds[0]["state"]["next"] == at(7, 33).isoformat()
    assert e.feeds[0]["state"]["last_success"] == at(7, 20).isoformat()


# --- Contenu ---

def test_flux_conforme(engine, web, at, tmp_path):
    make(engine, web, at(7, 3), page=listing(A, B, C))
    raw = (tmp_path / "feeds/mon-flux.xml").read_bytes()
    assert raw.startswith(b"<?xml version='1.0' encoding='UTF-8'?>") and "Deuxième".encode() in raw
    assert validate(raw) == 3
    assert links(tmp_path) == ["article-sans-date", "deuxieme-article", "premier-article"]
    assert items(tmp_path)[2].findtext("pubDate") == "Sat, 26 Dec 2026 10:00:00 +0100"
    assert parsedate_to_datetime(items(tmp_path)[0].findtext("pubDate")) == at(7, 3)
    assert items(tmp_path)[2].find("author") is None    # aucune métadonnée inventée


def test_date_de_premiere_detection_definitive(engine, web, at, tmp_path):
    make(engine, web, at(7, 3), page=listing(A, C))
    first = [(i.findtext("guid"), i.findtext("pubDate")) for i in items(tmp_path) if "sans-date" in i.findtext("link")]
    for now, page in [(at(8, 3), listing(A)), (at(9, 3), listing(A, C))]:
        web[URL] = page
        e = engine(now); e.run_scheduled(); e.save()
        assert len(items(tmp_path)) == page.count("<article>")
    assert [(i.findtext("guid"), i.findtext("pubDate")) for i in items(tmp_path) if "sans-date" in i.findtext("link")] == first


def test_maximum_garde_les_plus_recents(engine, web, at, tmp_path):
    feed_id = make(engine, web, at(7, 3), max_items=1)
    assert links(tmp_path) == ["deuxieme-article"]
    assert engine(at(7, 5)).execute("update", {"id": feed_id, "max_items": 50}, "reglage1")["ok"]
    assert links(tmp_path) == ["deuxieme-article", "premier-article"]


def test_fichier_inchange_si_contenu_inchange(engine, web, at, tmp_path):
    make(engine, web, at(7, 3), page=listing(A, B, C))
    before = (tmp_path / "feeds/mon-flux.xml").read_bytes()
    e = engine(at(7, 8)); e.run_scheduled(); e.save()
    assert (tmp_path / "feeds/mon-flux.xml").read_bytes() == before
    assert e.feeds[0]["state"]["last_success"] == at(7, 8).isoformat()


def test_contenu_hostile_neutralise(engine, web, at, tmp_path):
    title = "Titre &lt;script&gt;alert(1)&lt;/script&gt; ]]&gt; &#x1F600; piégé"
    make(engine, web, at(7, 3), page=listing((title, "/actu/article-piege?a=1&amp;b=2", None)).replace("Résumé", "\x07Résumé"))
    raw = (tmp_path / "feeds/mon-flux.xml").read_bytes()
    assert b"<script" not in raw and b"\x07" not in raw
    assert items(tmp_path)[0].findtext("title") == "Titre <script>alert(1)</script> ]]> 😀 piégé"


# --- Erreurs ---

def test_panne_conserve_le_flux_et_n_arrete_pas_les_autres(engine, web, at, tmp_path):
    make(engine, web, at(7, 3))
    web["https://autre.fr/"] = listing(A)
    e = engine(at(7, 4))
    e.execute("preview", {"name": "Autre", "url": "https://autre.fr"}, "apercu02")
    e.execute("create", {"name": "Autre", "preview_id": "apercu02"}, "creation2")
    e.save()
    before = (tmp_path / "feeds/mon-flux.xml").read_bytes()
    for failure in (SourceError("Le site est momentanément en panne (HTTP 503).", 503), RuntimeError("bogue"),
                    "<html><body>" + "maintenance " * 100 + "</body></html>"):
        web[URL] = failure
        web["https://autre.fr/"] = listing(A, B)
        e = engine(at(7, 8)); e.feeds[0]["state"]["last_slot"] = e.feeds[1]["state"]["last_slot"] = at(7, 3).isoformat()
        e.run_scheduled(); e.save()
        assert (tmp_path / "feeds/mon-flux.xml").read_bytes() == before
        assert e.feeds[0]["state"]["last_result"] == "erreur" and e.feeds[0]["state"]["error"]
        assert e.feeds[1]["state"]["last_result"] == "succès" and len(items(tmp_path, "autre")) == 2
    web[URL] = listing(A, B)
    e = engine(at(7, 13)); e.run_scheduled()
    assert e.feeds[0]["state"]["error"] is None


def test_source_reellement_vide(engine, web, at, tmp_path):
    make(engine, web, at(7, 3))
    web[URL] = "<html><body><main><p>Aucun article disponible.</p></main></body></html>"
    e = engine(at(7, 8)); e.run_scheduled()
    assert e.feeds[0]["state"]["last_result"] == "source vide" and items(tmp_path) == []


def test_xml_invalide_jamais_publie(engine, web, at, tmp_path, monkeypatch):
    make(engine, web, at(7, 3))
    before = (tmp_path / "feeds/mon-flux.xml").read_bytes()
    monkeypatch.setattr("rssgen.engine.render", lambda *a: b"<rss version='2.0'><channel></rss>")
    e = engine(at(7, 8)); e.run_scheduled()
    assert "XML mal formé" in e.feeds[0]["state"]["error"]
    assert (tmp_path / "feeds/mon-flux.xml").read_bytes() == before


@pytest.mark.parametrize("broken", [
    b"<rss version='0.91'><channel><title>t</title><link>l</link><description>d</description></channel></rss>",
    b"<rss version='2.0'><channel><title>t</title><link>l</link></channel></rss>",
    b"<rss version='2.0'><channel><title>t</title><link>l</link><description>d</description>"
    + b"<item><title>a</title><link>https://a.fr</link><guid>x</guid><pubDate>Sat, 26 Dec 2026 10:00:00 +0100</pubDate></item>" * 2
    + b"</channel></rss>"])
def test_validation_refuse(broken):
    with pytest.raises(InvalidFeed):
        validate(broken)


# --- Administration ---

def test_pas_de_publication_sans_previsualisation(engine, web, at, tmp_path):
    e = engine(at(7, 3))
    web[URL] = listing(A)
    e.execute("preview", {"name": "Mon flux", "url": URL}, "apercu01")
    assert e.feeds == [] and not (tmp_path / "feeds").exists()
    for preview_id in ("", "inconnu99", "../feeds"):
        assert not e.execute("create", {"name": "Mon flux", "preview_id": preview_id}, "creation")["ok"]
    assert e.feeds == []


def test_suspension_et_reactivation(engine, web, at, tmp_path):
    feed_id = make(engine, web, at(7, 3))
    e = engine(at(7, 4)); assert e.execute("update", {"id": feed_id, "auto": False}, "suspendre")["ok"]; e.save()
    e = engine(at(9, 0))
    assert e.run_scheduled() == [] and len(items(tmp_path)) == 2 and e.feeds[0]["state"]["next"] is None
    assert e.execute("update", {"id": feed_id, "auto": True}, "reactiver")["ok"]; e.save()
    assert e.feeds[0]["state"]["next"] == at(9, 3).isoformat()
    assert len(engine(at(9, 3)).run_scheduled()) == 1


def test_renommage_et_conflits(engine, web, at, tmp_path):
    feed_id = make(engine, web, at(7, 3), "Élan & Cœur")
    assert (tmp_path / "feeds/elan-coeur.xml").exists()
    make(engine, web, at(7, 3), "Second")
    e = engine(at(7, 4))
    refused = e.execute("update", {"id": feed_id, "name": "SECOND !"}, "renommer1")
    assert not refused["ok"] and "déjà" in refused["message"]
    assert e.execute("update", {"id": feed_id, "name": "Nouveau nom"}, "renommer2")["data"]["public_url"] == f"{BASE}/feeds/nouveau-nom.xml"
    assert sorted(p.name for p in (tmp_path / "feeds").iterdir()) == ["nouveau-nom.xml", "second.xml"]
    assert b"feeds/nouveau-nom.xml" in (tmp_path / "feeds/nouveau-nom.xml").read_bytes()


def test_changement_de_source_exige_une_previsualisation(engine, web, at, tmp_path):
    feed_id = make(engine, web, at(7, 3))
    web["https://autre.fr/"] = listing(C)
    e = engine(at(7, 4))
    assert not e.execute("update", {"id": feed_id, "url": "https://autre.fr"}, "source01")["ok"]
    assert e.execute("preview", {"id": feed_id, "name": "Mon flux", "url": "https://autre.fr"}, "apercu02")["ok"]
    assert e.execute("update", {"id": feed_id, "url": "https://autre.fr", "preview_id": "apercu02"}, "source02")["ok"]
    assert links(tmp_path) == ["article-sans-date"]


def test_suppression(engine, web, at, tmp_path):
    feed_id = make(engine, web, at(7, 3))
    e = engine(at(7, 4)); assert e.execute("delete", {"id": feed_id}, "supprimer")["ok"]
    assert e.feeds == [] and not list((tmp_path / "feeds").iterdir())
    assert not e.execute("refresh", {"id": feed_id}, "fantome1")["ok"]


@pytest.mark.parametrize("settings", [{"interval": 7}, {"interval": 0}, {"interval": "5"}, {"max_items": 0},
                                      {"max_items": 5000}, {"auto": "oui"}, {"interval": True}])
def test_reglages_invalides(engine, web, at, settings):
    feed_id = make(engine, web, at(7, 3))
    assert not engine(at(7, 4)).execute("update", {"id": feed_id, **settings}, "reglage1")["ok"]


# --- Démarrage et mise en ligne ---

def test_demarrage_sans_flux(tmp_path, web, at):
    e = Engine(tmp_path, BASE, now=at(7, 3), fetcher=web)
    assert e.run_scheduled() == []
    e.save()
    (tmp_path / "interface").mkdir()
    assert build_site(tmp_path / "interface", tmp_path, tmp_path / "public", "moi/rss-generator")
    assert Engine(tmp_path, BASE, now=at(7, 8), fetcher=web).feeds == []


def test_articles_affiches_dans_la_page(engine, web, at, tmp_path):
    web["https://tvl.fr/linfo-continue"] = tvl.page()
    e = engine(at(7, 3))
    assert e.execute("preview", {"name": "Carrousel", "url": "https://tvl.fr/linfo-continue"}, "apercu01")["ok"]
    assert e.execute("create", {"name": "Carrousel", "preview_id": "apercu01"}, "creation")["ok"]
    feed = e.feeds[0]
    assert (feed["interval"], feed["max_items"], feed["auto"]) == (5, 100, True)
    assert validate((tmp_path / "feeds/carrousel.xml").read_bytes()) == 15 == feed["state"]["count"]


def test_mise_en_ligne_seulement_si_necessaire(engine, web, at, tmp_path):
    make(engine, web, at(7, 3))
    (tmp_path / "interface").mkdir(); (tmp_path / "interface/index.html").write_text("x")
    build = lambda: build_site(tmp_path / "interface", tmp_path, tmp_path / "public", "moi/rss-generator")
    assert build() and build()                         # tant que la mise en ligne n'est pas confirmée
    (tmp_path / "deployed.txt").write_text((tmp_path / "public/version.txt").read_text())
    assert not build()
    web[URL] = listing(A); e = engine(at(7, 8)); e.run_scheduled(); e.save()
    assert build()
    assert not (tmp_path / "public/items").exists()


def test_resultats_temporaires_effaces(engine, web, at, tmp_path):
    make(engine, web, at(7, 3))
    engine(at(8, 0)).purge_results()
    assert len(list((tmp_path / "results").iterdir())) == 2
    engine(at(8, 0, day=28)).purge_results()
    assert not list((tmp_path / "results").iterdir())
