import os
from datetime import datetime, timezone

import pytest

from rssgen.engine import Engine
from rssgen.fetch import Page, SourceError

BASE = "https://moi.github.io/rss-generator"


class FakeWeb:
    """Remplace le réseau : adresse → contenu, ou exception."""

    def __init__(self):
        self.pages, self.calls = {}, []

    def __setitem__(self, url, content):
        self.pages[url] = content

    def get(self, url):
        self.calls.append(url)
        content = self.pages.get(url, SourceError("Page introuvable (HTTP 404).", 404))
        if isinstance(content, Exception):
            raise content
        kind = "application/xml" if content.lstrip().startswith("<?xml") else "text/html; charset=utf-8"
        return Page(url, content.encode(), kind)


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
def at():
    def moment(hour, minute, day=27):
        return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)
    return moment


@pytest.fixture
def engine(tmp_path, web):
    """Ouvre le moteur à un instant donné, comme le fait chaque exécution planifiée."""
    def open_at(now, empty=True):
        created = Engine(tmp_path, BASE, now=now, fetcher=web)
        if empty and not (tmp_path / "feeds.json").exists():
            created.feeds = []
        return created
    return open_at


def listing(*articles, extra=""):
    """Page de liste classique. Chaque article : (titre, chemin, date ou None)."""
    cards = "".join(
        f'<article><h2><a href="{path}">{title}</a></h2>'
        + (f'<time datetime="{date}">date</time>' if date else "")
        + f"<p>Résumé assez long de l'article intitulé « {title} », pour la description.</p></article>"
        for title, path, date in articles)
    return f"<!doctype html><html lang='fr'><head><title>Actu</title>{extra}</head><body><nav><a href='/menu-principal-du-site'>Menu principal du site complet</a></nav><main>{cards}</main></body></html>"
