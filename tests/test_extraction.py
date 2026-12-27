from datetime import datetime

import pytest

from rssgen.extract import load_source
from rssgen.fetch import SourceError

from . import tvl
from .conftest import listing

URL = "https://site.fr/actus"


def rss(link, *urls, guid="{}"):
    items = "".join(f"<item><title>Titre {i}</title><link>{u}</link><guid isPermaLink='false'>{guid.format(i)}</guid>"
                    "<pubDate>Sat, 26 Dec 2026 10:00:00 +0100</pubDate><description>&lt;p&gt;Bonjour &lt;b&gt;à tous&lt;/b&gt;"
                    "&lt;/p&gt;&lt;script&gt;alert(1)&lt;/script&gt;</description></item>" for i, u in enumerate(urls))
    return f"<?xml version='1.0'?><rss version='2.0'><channel><title>T</title><link>{link}</link><description>D</description>{items}</channel></rss>"


ALTERNATE = '<link rel="alternate" type="application/rss+xml" href="/feed">'
THREE = [("Premier article du jour", "/actu/premier-article", "2026-12-26T10:00:00+01:00"),
         ("Deuxième article du jour", "/actu/deuxieme-article", None),
         ("Troisième article du jour", "/actu/troisieme-article", None)]


def test_tvlibertes(web):
    web["https://tvl.fr/linfo-continue"] = tvl.page()
    result = load_source(web, "https://tvl.fr/linfo-continue")
    assert result.kind == "page"
    assert [a.title for a in result.articles] == [t for t, _, _ in tvl.ARTICLES]
    assert [a.url for a in result.articles] == [f"https://tvl.fr/actus/{tvl.slug(t)}" for t, _, _ in tvl.ARTICLES]
    for article, (_, day, hour) in zip(result.articles, tvl.ARTICLES):
        assert datetime.fromisoformat(article.date).strftime("%d/%m/%Y %H:%M") == f"{day} {hour}"
        assert article.author == "Alix"
        assert article.image.startswith("https://tvl.fr/upload/media/")
        assert article.description.endswith("…") and len(article.description) <= 301
    assert result.articles[0].date == "2026-12-15T10:06:00+01:00"      # heure d'hiver
    assert result.articles[-1].date == "2026-09-26T10:25:00+02:00"     # heure d'été


def test_liste_classique_sans_menu(web):
    web[URL] = listing(*THREE)
    articles = load_source(web, URL).articles
    assert [a.url for a in articles] == ["https://site.fr" + p for _, p, _ in THREE]
    assert articles[0].date == "2026-12-26T10:00:00+01:00" and articles[1].date is None
    assert articles[0].description.startswith("Résumé assez long")


def test_liens_simples_et_doublons(web):
    links = "".join(f'<li><a href="/2026/12/2{i}/un-titre-d-article-numero-{i}?utm_source=x">Un titre d\'article assez long numéro {i}</a></li>' for i in range(4))
    web[URL] = f"<html><body><ul>{links}{links.replace('utm_source=x', '')}</ul></body></html>"
    articles = load_source(web, URL).articles
    assert len(articles) == 4
    assert articles[3].date == "2026-12-23T00:00:00+01:00"


@pytest.mark.parametrize("text, expected", [
    ("Publié le 15 décembre 2026 à 10h06", "2026-12-15T10:06:00+01:00"),
    ("1er août 2026", "2026-08-01T00:00:00+02:00"),
    ("Le 03.02.2026", "2026-02-03T00:00:00+01:00"),
    ("Dec. 5, 2026, 3:07 PM", "2026-12-05T15:07:00+01:00"),
    ("Il y a 3 heures", None),
    ("31/02/2026", None),
    ("Rendez-vous le 12 juin 2031", None),
])
def test_dates_affichees(web, text, expected):
    web[URL] = f"<main><article><h2><a href='/a/un-article-en-ligne'>Un article en ligne</a></h2><span>{text}</span></article></main>"
    assert load_source(web, URL).articles[0].date == expected


def test_json_ld_seul(web):
    web[URL] = """<html><body><div id="app"></div><script type="application/ld+json">
      {"@graph":[{"@type":"NewsArticle","headline":"Titre &amp; suite","url":"/a/1","datePublished":"2026-12-20T08:00:00Z",
      "author":[{"name":"Jeanne"}],"image":{"url":"/i.jpg"},"articleSection":"Monde"}]}</script></body></html>"""
    article, = load_source(web, URL).articles
    assert (article.title, article.url, article.author, article.categories) == ("Titre & suite", "https://site.fr/a/1", "Jeanne", ["Monde"])


def test_sommaire_d_un_texte_unique_n_est_pas_une_liste(web):
    parts = "".join(f"<h2 id='p{i}'>Grande partie numéro {i}</h2><p>Texte.</p>" for i in range(4))
    web[URL] = "<main>" + "".join(f"<a href='#p{i}'>Grande partie numéro {i}</a>" for i in range(4)) + parts + "</main>"
    with pytest.raises(SourceError):
        load_source(web, URL)


def test_flux_natif_equivalent(web):
    web[URL] = listing(*THREE, extra=ALTERNATE)
    web["https://site.fr/feed"] = rss("https://site.fr/", *("https://site.fr" + p for _, p, _ in THREE), guid="id-{}")
    result = load_source(web, URL)
    assert (result.kind, result.native_url) == ("natif", "https://site.fr/feed")
    assert result.articles[0].guid == "id-0"
    assert result.articles[0].description == "Bonjour à tous"


def test_flux_natif_du_site_entier_ignore(web):
    web[URL] = listing(*THREE, extra=ALTERNATE)
    web["https://site.fr/feed"] = rss("https://site.fr/", "https://site.fr/actu/premier-article",
                                      *(f"https://site.fr/sport/{i}" for i in range(9)))
    assert load_source(web, URL).kind == "page"


def test_flux_de_commentaires_ignore(web):
    web[URL] = listing(*THREE, extra=ALTERNATE)
    web["https://site.fr/feed"] = rss(URL, *(f"https://site.fr/actu/premier-article#comment-{i}" for i in range(5)))
    assert load_source(web, URL).kind == "page"


def test_adresse_de_flux_saisie_directement(web):
    web["https://site.fr/feed"] = rss("https://site.fr/", "https://site.fr/a/1")
    assert load_source(web, "https://site.fr/feed").kind == "natif"


def test_atom(web):
    web["https://site.fr/atom"] = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>T</title>
      <link rel="self" href="/atom"/><link href="/"/><entry><title>Un</title><id>tag:1</id><link href="/a/1"/>
      <published>2026-12-20T08:00:00Z</published><author><name>Paul</name></author><category term="Monde"/></entry></feed>"""
    article, = load_source(web, "https://site.fr/atom").articles
    assert (article.url, article.guid, article.author, article.categories) == ("https://site.fr/a/1", "tag:1", "Paul", ["Monde"])


def test_panne_du_flux_natif_ne_change_pas_de_source(web):
    web[URL] = listing(*THREE)
    web["https://site.fr/feed"] = SourceError("Le site est momentanément en panne (HTTP 503).", 503)
    with pytest.raises(SourceError):
        load_source(web, URL, "https://site.fr/feed")
    web["https://site.fr/feed"] = SourceError("Page supprimée (HTTP 410).", 410)
    assert load_source(web, URL, "https://site.fr/feed").kind == "page"


def test_source_vide_et_echec_d_extraction(web):
    web[URL] = "<html><body><main><h1>Actus</h1><p>Aucun article pour le moment.</p></main></body></html>"
    assert load_source(web, URL).articles == []
    for html, message in [("<html><body><h1>Bonjour</h1>" + "texte " * 200 + "</body></html>", "structure"),
                          ("<html><body><div id=root></div><script src=a.js></script></body></html>", "JavaScript"),
                          ("<html><head><title>Just a moment...</title></head><body></body></html>", "protège")]:
        web[URL] = html
        with pytest.raises(SourceError, match=message):
            load_source(web, URL)


def test_entites_xml_externes_ignorees(web):
    web["https://site.fr/feed"] = ("<?xml version='1.0'?><!DOCTYPE r [<!ENTITY x SYSTEM 'file:///etc/passwd'>]><rss version='2.0'><channel>"
                                   "<item><title>Titre &x;</title><link>https://site.fr/a/1</link></item></channel></rss>")
    assert "root:" not in load_source(web, "https://site.fr/feed").articles[0].title
