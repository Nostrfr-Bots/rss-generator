"""Détection automatique des articles présentés par une page web.

Trois lectures complémentaires, sans réglage propre à un site :
  1. articles affichés en entier dans la page, avec un sommaire d'ancres (cas de TV Libertés) ;
  2. listes d'articles classiques : titres ou liens répétés ;
  3. données structurées JSON-LD, en complément ou en dernier recours.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import parse_qsl, urljoin, urlsplit

from bs4 import BeautifulSoup

from .common import (Article, clean_text, deduplicate, find_date, parse_machine_date, same_site, shorten,
                     unaccent, url_key)
from .fetch import SourceError
from .native import looks_like_feed, parse_feed

HEADINGS = ["h1", "h2", "h3", "h4", "h5", "h6"]
CHROME = re.compile(r"^(sidebar|widget|related|popular|trending|most-?(read|viewed|popular)|plus-?lus|menu|navbar|nav|"
                    r"breadcrumbs?|newsletter|cookies?|footer|comments?)([-_].*)?$", re.I)
SECTION_PATH = re.compile(r"/(category|categorie|categories|rubrique|tag|tags|theme|themes|author|auteur|page|"
                          r"login|connexion|contact|recherche|search)(/|$)", re.I)
CATEGORY_CLASS = re.compile(r"^(cat|category|categorie|rubrique|tag|kicker)(ies|s|-links?|-name)?$", re.I)
EMPTY = re.compile(r"\b(aucune? (nouvel(le)? )?(article|resultat|actualite|publication|contenu|video)s?|"
                   r"(no|0) (posts?|articles?|results?|entries)( (found|yet|available))?|nothing found|"
                   r"il n'y a (pas|aucun))\b", re.I)
CHALLENGE = re.compile(r"just a moment|attention required|un instant|access denied|are you a robot|captcha", re.I)
ARTICLE_TYPES = re.compile(r"(Article|BlogPosting|Report|VideoObject|PodcastEpisode)$")


@dataclass
class Extraction:
    kind: str                 # « natif » ou « page »
    articles: list
    native_url: str = ""


def load_source(fetcher, url, native_url=""):
    """Récupère les articles d'une source. Un flux natif équivalent à la page est préféré."""
    if native_url:
        try:
            page = fetcher.get(native_url)
            return Extraction("natif", deduplicate(parse_feed(page)[1]), native_url)
        except SourceError as exc:
            if exc.status not in (404, 410):    # panne passagère : on garde la même source
                raise
    page = fetcher.get(url)
    if looks_like_feed(page):
        return Extraction("natif", deduplicate(parse_feed(page)[1]), url)
    if page.content_type and not re.search(r"html|xml|text/plain", page.content_type):
        raise SourceError("Cette adresse ne mène pas à une page web.")

    soup = parse_html(page)
    articles = extract_articles(soup, page.url)
    for candidate in alternate_feeds(soup, page.url)[:5]:
        try:
            site_url, entries = parse_feed(fetcher.get(candidate))
        except SourceError:
            continue
        if feed_matches_page(page.url, articles, site_url, entries):
            return Extraction("natif", deduplicate(entries), candidate)

    if not articles:
        explain_absence(soup)
    return Extraction("page", articles)


def parse_html(page):
    charset = re.search(r"charset=[\"']?([\w-]+)", page.content_type)
    return BeautifulSoup(page.content, "lxml", from_encoding=charset[1] if charset else None)


def explain_absence(soup):
    """Une page qui annonce elle-même être vide est acceptée ; sinon c'est un échec d'extraction."""
    title = clean_text(soup.title.get_text()) if soup.title else ""
    if CHALLENGE.search(title):
        raise SourceError("Le site protège cette page contre les lectures automatisées.")
    scripts = len(soup.find_all("script"))
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = clean_text(soup.get_text(" "))
    if EMPTY.search(unaccent(text)):
        return
    if len(text) < 400 and scripts:
        raise SourceError("Aucun article détecté : le contenu de cette page semble chargé par JavaScript.")
    raise SourceError("Aucun article détecté : la structure de la page n'a pas été reconnue.")


# --- Flux natifs ------------------------------------------------------------

def alternate_feeds(soup, base):
    urls = []
    for link in soup.find_all("link", href=True):
        rel = [r.lower() for r in link.get("rel") or []]
        if "alternate" in rel and re.search(r"(rss|atom)\+xml", link.get("type", ""), re.I):
            urls.append(urljoin(base, link["href"].strip()))
    return list(dict.fromkeys(urls))


def feed_matches_page(page_url, articles, site_url, entries):
    """Vrai seulement si le flux correspond à cette page, et non au site entier ou aux commentaires."""
    if not entries or sum("#comment" in e.url for e in entries) * 2 > len(entries):
        return False
    on_page = {url_key(a.url, page_url) for a in articles}
    common = sum(url_key(e.url, page_url) in on_page for e in entries)
    if site_url and url_key(site_url) == url_key(page_url):
        return common > 0 or not on_page
    return common >= 0.8 * len(entries)


# --- Articles de la page ----------------------------------------------------

def extract_articles(soup, page_url):
    structured = jsonld_articles(soup, page_url)
    month_first = (soup.html.get("lang", "") if soup.html else "").lower().startswith("en-us")
    articles = inline_articles(soup, page_url, month_first) or listed_articles(soup, page_url, month_first)
    if not articles:
        return deduplicate(structured, page_url)
    extra = {url_key(a.url, page_url): a for a in structured}
    for article in articles:
        if found := extra.get(url_key(article.url, page_url)):
            if found.date:                       # plus précise que la date affichée
                article.date = found.date
            article.complete_with(found)
    return deduplicate(articles, page_url)


def same_text(value):
    return re.sub(r"\W+", "", unaccent(value).lower())


def inline_articles(soup, page_url, month_first):
    """Articles affichés en entier, retrouvés grâce aux liens « #ancre » du sommaire."""
    links = {}
    for a in soup.find_all("a", href=True):
        url = urljoin(page_url, a["href"])
        text = clean_text(a.get_text(" "))
        fragment = urlsplit(url).fragment
        if fragment and len(text) >= 8 and url_key(url) == url_key(page_url):
            links.setdefault(same_text(text), (fragment, a))
    if not links:
        return []

    found = {}
    for heading in soup.find_all(HEADINGS):
        key = same_text(heading.get_text(" "))
        if key in links and key not in found and not heading.find("a", href=re.compile("#")) and not heading.find_parent("a"):
            found[key] = heading
    anchors = {id(p) for _, a in links.values() for p in a.parents}
    blocks = blocks_of(found, anchors)

    articles, reliable = [], 0
    for key, heading in found.items():
        block, fragment = blocks[key], links[key][0]
        permalink = shared_permalink(block, page_url)
        article = read_block(block, heading, permalink or urljoin(page_url, "#" + fragment), page_url,
                             month_first, inline=True)
        reliable += bool(permalink or article.date)
        articles.append(article)
    # Sans date ni adresse propre, il s'agit du sommaire d'un texte unique et non d'une liste d'articles.
    return articles if reliable * 2 > len(articles) else []


def shared_permalink(block, page_url):
    """Adresse propre de l'article, lue dans ses boutons de partage."""
    urls = Counter()
    for a in block.find_all("a", href=True):
        for _, value in parse_qsl(urlsplit(a["href"]).query):
            if value.startswith(("http://", "https://")) and same_site(value, page_url) \
                    and url_key(value) != url_key(page_url):
                urls[value] += 1
    return urls.most_common(1)[0][0] if urls else ""


def listed_articles(soup, page_url, month_first):
    """Liste classique : titres cliquables d'abord, puis liens dont le texte ressemble à un titre."""
    by_heading, by_text = {}, {}
    for a in soup.find_all("a", href=True):
        url = urljoin(page_url, a["href"].strip())
        if not url.startswith(("http://", "https://")) or url_key(url) == url_key(page_url):
            continue
        path = urlsplit(url).path
        if path.strip("/") == "" or SECTION_PATH.search(path) or is_chrome(a):
            continue
        heading = a.find(HEADINGS) or a.find_parent(HEADINGS)
        if heading:
            by_heading.setdefault(url, heading)
        elif len(clean_text(a.get_text(" "))) >= 25:
            by_text.setdefault(url, a)

    for candidates, minimum in ((by_heading, 1), (by_text, 3)):
        own = {u: n for u, n in candidates.items() if same_site(u, page_url)}
        for group in (own, candidates):
            blocks = blocks_of(group)
            articles = []
            for url, node in group.items():
                article = read_block(blocks[url], node, url, page_url, month_first)
                slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
                if article.title and (article.date or (len(article.title) >= 15 and re.search(r"[-_\d]", slug))):
                    articles.append(article)
            if len(articles) >= minimum:
                return articles
    return []


def is_chrome(node):
    """Vrai si l'élément appartient à l'habillage du site (menu, pied de page, colonne latérale)."""
    for parent in node.parents:
        if parent.name in ("article", "main"):
            return False
        if parent.name in ("nav", "footer", "aside"):
            return True
        if parent.name not in ("body", "html", "[document]") and not parent.find("main") \
                and any(CHROME.match(c) for c in parent.get("class", []) + [parent.get("id") or ""]):
            return True
    return False


def blocks_of(nodes, forbidden=frozenset()):
    """Associe à chaque titre le plus grand élément qui ne contient aucun autre article."""
    counts = Counter()
    for node in nodes.values():
        counts.update({id(p) for p in node.parents})
    blocks = {}
    for key, node in nodes.items():
        block = node
        for depth, parent in enumerate(node.parents):
            if parent.name in ("main", "body", "html", "[document]") or counts[id(parent)] > 1 or id(parent) in forbidden:
                break
            if len(nodes) == 1 and depth > 4:
                break
            block = parent
            if parent.name == "article":
                break
        blocks[key] = block
    return blocks


def read_block(block, title_node, url, page_url, month_first, inline=False):
    title = clean_text(title_node.get_text(" "))
    date, date_text = block_date(block, title_node, month_first)
    if not date and (m := re.search(r"/(20\d\d)/(\d{1,2})/(\d{1,2})/", url)):
        date = find_date("{}-{:0>2}-{:0>2}".format(*m.groups()))[0]
    return Article(title=title, url=url, date=date, description=block_summary(block, title_node, title, inline),
                   author=block_author(block, date_text), image=block_image(block, page_url),
                   categories=block_categories(block))


def contains(node, other):
    return any(parent is node for parent in other.parents)


def block_date(block, title_node, month_first):
    """Renvoie (date, texte de la ligne où elle figure)."""
    for node in block.find_all(["time", "meta", "span", "div"], attrs={"datetime": True}) + \
            block.find_all(attrs={"itemprop": "datePublished"}):
        value = node.get("datetime") or node.get("content") or ""
        if date := parse_machine_date(value):
            return date, clean_text(node.get_text(" "))
    for node in [block, *block.find_all(True)]:
        if node.name in ("script", "style", "a") or node is title_node or contains(node, title_node):
            continue
        text = clean_text(node.get_text(" "))
        if 6 <= len(text) <= 120:
            date, length = find_date(text, month_first)
            if date and (len(text) <= 60 or length >= 0.3 * len(text)):
                return date, text
    return None, ""


def block_author(block, date_text):
    node = block.find(attrs={"rel": "author"}) or block.find(attrs={"itemprop": "author"}) or block.find(
        class_=re.compile(r"^(author|auteur|byline)([-_]name)?$", re.I))
    text = (node.get("content") or clean_text(node.get_text(" "))) if node else ""
    if not text and (m := re.match(r"(?:par|by)\s+(.+?)(?:\s+(?:[-–—|•·,]|le|on)\s|,|$)", date_text, re.I)):
        text = m[1]
    text = clean_text(re.sub(r"^(par|by)\s+", "", text, flags=re.I))
    return text if len(text) <= 80 and not re.search(r"\d{4}", text) else ""


def block_image(block, page_url):
    for img in block.find_all("img"):
        srcset = (img.get("data-srcset") or img.get("srcset") or "").split(",")[0].split()
        for value in (img.get("data-src"), img.get("data-lazy-src"), img.get("data-original"), img.get("src"),
                      srcset[0] if srcset else None):
            if not value or value.strip().startswith("data:"):
                continue
            url = urljoin(page_url, value.strip())
            if url.startswith(("http://", "https://")) and not re.search(
                    r"\.svg(\?|$)|gravatar|avatar|/(pixel|spacer|blank)\.", url, re.I):
                return url
    return ""


def block_summary(block, title_node, title, inline):
    candidates = []
    for node in block.find_all(["p", "div", "span"]):
        marked = any(re.match(r"(excerpt|summary|chapo|description|standfirst|teaser|intro)", c, re.I)
                     for c in node.get("class", []))
        if (node.name == "p" or marked) and node is not title_node and not contains(node, title_node):
            text = clean_text(node.get_text(" "))
            if len(text) >= 40 and same_text(text) != same_text(title):
                candidates.append(text)
    if not candidates:
        return ""
    text = candidates[0]
    # Article présent en entier dans la page : n'en citer qu'un extrait.
    return shorten(text, min(300, max(80, len(text) // 2))) if inline else shorten(text)


def block_categories(block):
    names = []
    for node in block.find_all(["a", "span", "div", "li"]):
        rel = node.get("rel") or []
        by_link = node.name == "a" and re.search(r"/(category|categorie|rubrique|tag|theme)s?/", node.get("href", ""), re.I)
        if "tag" in rel or by_link or any(CATEGORY_CLASS.match(c) for c in node.get("class", [])):
            text = clean_text(node.get_text(" "))
            if 2 <= len(text) <= 40:
                names.append(text)
    return list(dict.fromkeys(names))[:5]


# --- JSON-LD ----------------------------------------------------------------

def jsonld_articles(soup, page_url):
    found = []

    def first(value):
        return first(value[0]) if isinstance(value, list) and value else value

    def text_of(value, key):
        value = first(value)
        value = value.get(key) if isinstance(value, dict) else value
        return clean_text(value) if isinstance(value, str) else ""

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            kinds = node.get("@type") or ""
            kinds = kinds if isinstance(kinds, list) else [kinds]
            url = text_of(node.get("url") or node.get("mainEntityOfPage") or "", "@id")
            title = clean_text(BeautifulSoup(text_of(node.get("headline") or node.get("name") or "", "@value"), "lxml").get_text())
            listed = "ListItem" in kinds
            if url and title and (listed or any(ARTICLE_TYPES.search(str(k)) for k in kinds)):
                url = urljoin(page_url, url)
                if url.startswith(("http://", "https://")) and url_key(url) != url_key(page_url):
                    section = first(node.get("articleSection"))
                    image = text_of(node.get("image") or "", "url")
                    found.append(Article(
                        title=title, url=url, date=parse_machine_date(text_of(node.get("datePublished") or "", "@value")),
                        description=shorten(text_of(node.get("description") or "", "@value")),
                        author=text_of(node.get("author") or "", "name"),
                        image=urljoin(page_url, image) if image else "",
                        categories=[clean_text(section)] if isinstance(section, str) else []))
            for key, child in node.items():
                if key not in ("breadcrumb", "publisher", "author") and "BreadcrumbList" not in kinds:
                    walk(child)

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(script.string or "", strict=False))
        except (ValueError, RecursionError):
            continue
    return found
