"""Production et validation des fichiers RSS 2.0."""

from datetime import datetime
from email.utils import format_datetime, parsedate_to_datetime

from lxml import etree

from .common import clean_text

ATOM = "http://www.w3.org/2005/Atom"
DC = "http://purl.org/dc/elements/1.1/"
MEDIA = "http://search.yahoo.com/mrss/"


class InvalidFeed(Exception):
    pass


def rfc822(iso):
    return format_datetime(datetime.fromisoformat(iso))


def render(name, source_url, public_url, interval, items, build_date):
    """Construit le XML. À contenu et date égaux, le résultat est identique octet pour octet."""
    rss = etree.Element("rss", version="2.0", nsmap={"atom": ATOM, "dc": DC, "media": MEDIA})
    channel = etree.SubElement(rss, "channel")

    def add(parent, tag, text, **attributes):
        node = etree.SubElement(parent, tag, **attributes)
        node.text = clean_text(text)
        return node

    add(channel, "title", name)
    add(channel, "link", source_url)
    add(channel, "description", f"Flux RSS de la page {source_url}")
    add(channel, "lastBuildDate", rfc822(build_date))
    add(channel, "generator", "rss-generator")
    add(channel, "ttl", str(interval))
    etree.SubElement(channel, f"{{{ATOM}}}link", href=public_url, rel="self", type="application/rss+xml")

    for item in items:
        node = etree.SubElement(channel, "item")
        add(node, "title", item["title"])
        add(node, "link", item["url"])
        add(node, "guid", item["guid"], isPermaLink="true" if item["guid"] == item["url"] else "false")
        add(node, "pubDate", rfc822(item["date"]))
        if item["description"]:
            add(node, "description", item["description"])
        if item["author"]:
            add(node, f"{{{DC}}}creator", item["author"])
        for category in item["categories"]:
            add(node, "category", category)
        if item["image"]:
            etree.SubElement(node, f"{{{MEDIA}}}content", url=clean_text(item["image"]), medium="image")
    return etree.tostring(rss, encoding="UTF-8", xml_declaration=True, pretty_print=True)


def validate(xml):
    """Relit le fichier produit et vérifie les exigences de RSS 2.0. Renvoie le nombre d'articles."""
    try:
        xml.decode("utf-8")
        root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
    except (UnicodeDecodeError, etree.XMLSyntaxError) as exc:
        raise InvalidFeed(f"XML mal formé : {exc}") from None

    def require(condition, message):
        if not condition:
            raise InvalidFeed(message)

    require(root.tag == "rss" and root.get("version") == "2.0", "La racine RSS 2.0 est absente.")
    require(len(root.findall("channel")) == 1, "Le flux doit contenir un seul canal.")
    channel = root.find("channel")
    for tag in ("title", "link", "description"):
        require(channel.findtext(tag), f"Le canal n'a pas de balise {tag}.")
    guids = set()
    for item in channel.findall("item"):
        require(item.findtext("title"), "Un article n'a pas de titre.")
        require((item.findtext("link") or "").startswith(("http://", "https://")), "Un article a un lien invalide.")
        guid = item.findtext("guid")
        require(guid and guid not in guids, "Un identifiant d'article est absent ou en double.")
        guids.add(guid)
        try:
            parsedate_to_datetime(item.findtext("pubDate"))
        except (TypeError, ValueError):
            raise InvalidFeed("Un article a une date invalide.") from None
    return len(guids)
