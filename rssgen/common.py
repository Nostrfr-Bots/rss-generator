"""Outils partagés : articles, adresses, textes et dates."""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

# Fuseau appliqué aux dates que les sites affichent sans préciser de fuseau.
DEFAULT_TZ = ZoneInfo("Europe/Paris")
SUMMARY_LENGTH = 300

TRACKING = re.compile(r"^(utm_\w+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|xtor|igshid|at_\w+)$", re.I)
MONTHS = {"jan": 1, "fev": 2, "feb": 2, "mar": 3, "avr": 4, "apr": 4, "mai": 5, "may": 5, "juin": 6, "jun": 6,
          "juil": 7, "jul": 7, "aou": 8, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTH = (r"(janv(?:ier)?|jan(?:uary)?|fevr?(?:ier)?|feb(?:ruary)?|mars?|march|avr(?:il)?|apr(?:il)?|mai|may|juin|june?|"
          r"juil(?:let)?|july?|aout|aug(?:ust)?|sept?(?:embre|ember)?|oct(?:obre|ober)?|nov(?:embre|ember)?|dec(?:embre|ember)?)")
_TIME = r"(?:[^\d\n]{1,6}(\d{1,2})\s?[h:]\s?(\d{2})(?::\d{2})?\s?([ap]m\b)?)?"
RE_ISO = re.compile(r"\b(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?\s?(?:Z|[+-]\d{2}:?\d{2})?)?)(?!\d)")
RE_NUM = re.compile(r"(?<![\d/.])(\d{1,2})([/.])(\d{1,2})\2(\d{4})\b" + _TIME, re.I)
RE_DMY = re.compile(r"\b(\d{1,2})(?:er|st|nd|rd|th)?\s+" + _MONTH + r"\.?,?\s+(\d{4})\b" + _TIME, re.I)
RE_MDY = re.compile(r"\b" + _MONTH + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b" + _TIME, re.I)


@dataclass
class Article:
    title: str
    url: str
    date: str | None = None          # ISO 8601 avec fuseau, None si inconnue
    description: str = ""
    author: str = ""
    image: str = ""
    categories: list = field(default_factory=list)
    guid: str = ""                   # identifiant fourni par un flux natif

    def complete_with(self, other):
        """Complète les métadonnées absentes avec celles d'un doublon."""
        for name in ("title", "date", "description", "author", "image", "categories", "guid"):
            if not getattr(self, name):
                setattr(self, name, getattr(other, name))


def clean_text(value):
    """Texte sur une ligne, sans caractère interdit en XML 1.0."""
    value = re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", value or "")
    value = re.sub(r"[\u200b\u200e\u200f\u2060\ufeff]", "", value)
    return re.sub(r"\s+", " ", value).strip()


def shorten(text, limit=SUMMARY_LENGTH):
    text = clean_text(text)
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.–-") + "…"


def unaccent(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", unaccent(name.replace("œ", "oe").replace("æ", "ae")).lower()).strip("-")
    return slug[:60].strip("-")


def strip_tracking(url, keep_fragment=False):
    """Adresse sans paramètres publicitaires, utilisée comme identifiant stable."""
    p = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    return urlunsplit((p.scheme, p.netloc.lower(), p.path, query, p.fragment if keep_fragment else ""))


def url_key(url, page_url=""):
    """Clé de comparaison : ignore protocole, www, barre finale, suivi et ancre.

    L'ancre est conservée si elle seule distingue l'article de la page source.
    """
    def base(u):
        p = urlsplit(strip_tracking(u))
        return p.netloc.removeprefix("www.") + (p.path.rstrip("/") or "/") + (f"?{p.query}" if p.query else "")

    key, fragment = base(url), urlsplit(url).fragment
    if fragment and page_url and key == base(page_url):
        key += "#" + fragment
    return key


def site_of(url):
    labels = (urlsplit(url).hostname or "").split(".")
    size = 3 if len(labels) > 2 and labels[-2] in ("co", "com", "org", "gov", "gouv", "ac", "net") else 2
    return ".".join(labels[-size:])


def same_site(a, b):
    return site_of(a) == site_of(b)


def deduplicate(articles, page_url=""):
    seen, guids = {}, {}
    for article in articles:
        key = url_key(article.url, page_url)
        first = seen.get(key) or (guids.get(article.guid) if article.guid else None)
        if first:
            first.complete_with(article)
            continue
        seen[key] = article
        if article.guid:
            guids[article.guid] = article
    return list(seen.values())


# --- Dates -----------------------------------------------------------------

def _finish(dt):
    """ISO avec fuseau ; une date nettement future n'est pas une date de publication."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=DEFAULT_TZ)
    now = datetime.now(timezone.utc)
    if dt.year < 1990 or dt > now + timedelta(days=1):
        return None
    return dt.isoformat(timespec="seconds")


def parse_machine_date(value):
    """Dates destinées aux machines : ISO 8601 ou RFC 822."""
    value = clean_text(value)
    if not value:
        return None
    match = RE_ISO.match(value)
    try:
        if match:
            return _finish(datetime.fromisoformat(match[1]))
        return _finish(parsedate_to_datetime(value))
    except (ValueError, TypeError, OverflowError, IndexError):
        return None


def find_date(text, month_first=False):
    """Cherche une date dans un texte affiché. Renvoie (date ISO, longueur du passage) ou (None, 0)."""
    text = unaccent(clean_text(text))
    try:
        if m := RE_ISO.search(text):
            return parse_machine_date(m[1]), len(m[0])
        if m := RE_NUM.search(text):
            day, month = int(m[1]), int(m[3])
            if month > 12 or (month_first and day <= 12):
                day, month = month, day
            parts = (int(m[4]), month, day, m[5], m[6], m[7])
        elif m := RE_DMY.search(text):
            parts = (int(m[3]), _month(m[2]), int(m[1]), m[4], m[5], m[6])
        elif m := RE_MDY.search(text):
            parts = (int(m[3]), _month(m[1]), int(m[2]), m[4], m[5], m[6])
        else:
            return None, 0
        year, month, day, hour, minute, ampm = parts
        hour, minute = int(hour or 0), int(minute or 0)
        if ampm:
            hour = hour % 12 + (12 if ampm.lower() == "pm" else 0)
        return _finish(datetime(year, month, day, hour, minute)), len(m[0])
    except ValueError:
        return None, 0


def _month(name):
    name = name.lower()
    return MONTHS.get(name[:4]) or MONTHS[name[:3]]
