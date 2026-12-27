"""Lecture des flux RSS et Atom natifs."""

from urllib.parse import urljoin

from bs4 import BeautifulSoup
from lxml import etree

from .common import Article, clean_text, parse_machine_date, shorten
from .fetch import SourceError


def looks_like_feed(page):
    head = page.content[:2000].lower()
    return any(tag in head for tag in (b"<rss", b"<feed", b"<rdf:rdf")) and b"<html" not in head


def _name(node):
    return etree.QName(node).localname.lower() if isinstance(node.tag, str) else ""


def _children(node, *names):
    return [c for c in node if _name(c) in names]


def _text(node, *names):
    for name in names:
        for child in _children(node, name):
            value = "".join(child.itertext()).strip()
            if value:
                return value
    return ""


def html_to_text(value):
    if "<" not in value and "&" not in value:
        return clean_text(value)
    soup = BeautifulSoup(value, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return clean_text(soup.get_text(" "))


def _link(node, base):
    links = _children(node, "link")
    for link in links:                                         # Atom
        if link.get("href") and link.get("rel", "alternate") == "alternate":
            return urljoin(base, link.get("href").strip())
    for link in links:                                         # RSS
        if (link.text or "").strip():
            return urljoin(base, link.text.strip())
    for guid in _children(node, "guid"):
        value = (guid.text or "").strip()
        if guid.get("isPermaLink", "true").lower() == "true" and value.startswith(("http://", "https://")):
            return value
    return ""


def _image(node, base):
    for child in node.iter():
        name, kind = _name(child), (child.get("type") or "") if isinstance(child.tag, str) else ""
        url = child.get("url") or child.get("href") if name in ("enclosure", "content", "thumbnail", "link") else None
        if not url:
            continue
        if kind.startswith("image/") or child.get("medium") == "image" or name == "thumbnail":
            return urljoin(base, url)
    return ""


def parse_feed(page):
    """Renvoie (adresse du site annoncée, articles)."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, recover=True)
    try:
        root = etree.fromstring(page.content.lstrip(), parser)
    except (etree.XMLSyntaxError, ValueError):
        root = None
    if root is None or _name(root) not in ("rss", "feed", "rdf"):
        raise SourceError("Le flux RSS de la source est illisible.")
    channel = root if _name(root) == "feed" else next(iter(_children(root, "channel")), None)
    if channel is None:
        raise SourceError("Le flux RSS de la source est illisible.")

    entries = _children(channel, "item", "entry") or _children(root, "item")
    articles = []
    for entry in entries:
        url = _link(entry, page.url)
        summary = html_to_text(_text(entry, "description", "summary"))
        title = html_to_text(_text(entry, "title")) or shorten(summary, 100)
        if not url.startswith(("http://", "https://")) or not title:
            continue
        author = _text(entry, "creator")
        if not author:
            for node in _children(entry, "author"):
                author = _text(node, "name") or (node.text or "")
        categories = [clean_text(c.get("term") or c.text or "") for c in _children(entry, "category")]
        articles.append(Article(
            title=title, url=url,
            date=parse_machine_date(_text(entry, "pubdate", "published", "date", "updated")),
            description=shorten(summary), author=clean_text(author), image=_image(entry, page.url),
            categories=list(dict.fromkeys(c for c in categories if c)),
            guid=clean_text(_text(entry, "guid", "id")),
        ))
    if entries and not articles:
        raise SourceError("Le flux RSS de la source ne contient aucun article exploitable.")
    return _link(channel, page.url), articles
