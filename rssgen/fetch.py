"""Téléchargement prudent des sources : URL validée, robots.txt respecté, taille et durée bornées."""

import ipaddress
import os
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
TIMEOUT = (10, 20)      # connexion, lecture (secondes)
MAX_DURATION = 40       # durée totale d'un téléchargement
ROBOT_NAME = "rss-generator"


class SourceError(Exception):
    """Échec de récupération ou d'extraction, avec un message destiné à l'interface."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


@dataclass
class Page:
    url: str            # adresse finale, après redirections
    content: bytes
    content_type: str


def user_agent():
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    return f"{ROBOT_NAME}/1.0" + (f" (+https://github.com/{repo})" if repo else "")


def normalize_url(raw):
    """Valide la forme d'une URL source et la renvoie normalisée."""
    raw = (raw or "").strip()
    if not raw:
        raise SourceError("L'adresse de la page est obligatoire.")
    if "://" not in raw:
        raw = "https://" + raw
    if len(raw) > 2000 or re.search(r"[\s\x00-\x1f\\]", raw):
        raise SourceError("Adresse de page invalide.")
    try:
        parts = urlsplit(raw)
        port = parts.port
        host = (parts.hostname or "").encode("idna").decode()
    except (ValueError, UnicodeError):
        raise SourceError("Adresse de page invalide.") from None
    if parts.scheme not in ("http", "https"):
        raise SourceError("Seules les adresses http et https sont acceptées.")
    if parts.username is not None or parts.password is not None:
        raise SourceError("L'adresse ne doit pas contenir d'identifiants.")
    if port not in (None, 80, 443):
        raise SourceError("Seuls les ports web standards sont acceptés.")
    if "." not in host and ":" not in host:
        raise SourceError("Adresse de page invalide.")
    netloc = f"[{host}]" if ":" in host else host
    if port and port != {"http": 80, "https": 443}[parts.scheme]:
        netloc += f":{port}"
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
    query = quote(parts.query, safe="/%:@!$&'()*+,;=~-._?")
    return urlunsplit((parts.scheme, netloc, path, query, ""))


def check_public_host(host):
    """Refuse toute adresse interne (réseau privé, machine locale, métadonnées cloud)."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise SourceError(f"Site introuvable : {host}.") from None
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise SourceError("Cette adresse désigne un réseau privé : elle est refusée.")


class Fetcher:
    """Client HTTP d'une exécution. Les règles robots.txt sont mémorisées par site."""

    def __init__(self):
        self._robots = {}

    def get(self, url):
        url = normalize_url(url)
        for _ in range(MAX_REDIRECTS + 1):
            self._check_robots(url)
            page, redirect = self._request(url)
            if page:
                return page
            url = redirect
        raise SourceError("Trop de redirections.")

    def _request(self, url):
        """Une seule requête : renvoie (page, None) ou (None, adresse de redirection)."""
        check_public_host(urlsplit(url).hostname)
        headers = {
            "User-Agent": user_agent(),
            "Accept": "text/html,application/xhtml+xml,application/rss+xml,application/atom+xml,application/xml;q=0.9,*/*;q=0.5",
            "Accept-Language": "fr,en;q=0.5",
        }
        start = time.monotonic()
        try:
            with requests.get(url, headers=headers, timeout=TIMEOUT, stream=True, allow_redirects=False) as r:
                if r.is_redirect:
                    return None, normalize_url(urljoin(url, r.headers["Location"]))
                if r.status_code != 200:
                    raise SourceError(_http_message(r.status_code), r.status_code)
                chunks, size = [], 0
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise SourceError("La page dépasse la taille maximale autorisée (5 Mo).")
                    if time.monotonic() - start > MAX_DURATION:
                        raise SourceError("Le site met trop de temps à répondre.")
                    chunks.append(chunk)
                return Page(url, b"".join(chunks), r.headers.get("Content-Type", "").lower()), None
        except requests.exceptions.SSLError:
            raise SourceError("Le certificat de sécurité du site est invalide.") from None
        except requests.exceptions.Timeout:
            raise SourceError("Le site met trop de temps à répondre.") from None
        except requests.exceptions.RequestException as exc:
            raise SourceError(f"Connexion au site impossible ({type(exc).__name__}).") from None

    def _check_robots(self, url):
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        if not robots_allows(self._robots[origin], target):
            raise SourceError("Le site interdit la lecture automatisée de cette page (robots.txt).")

    def _load_robots(self, origin):
        url = origin + "/robots.txt"
        try:
            for _ in range(MAX_REDIRECTS + 1):
                page, redirect = self._request(url)
                if page:
                    return parse_robots(page.content.decode("utf-8", "replace"))
                url = redirect
            return []
        except SourceError as exc:
            # Absence de robots.txt (4xx) : accès libre. Toute autre panne : on s'abstient.
            if exc.status and 400 <= exc.status < 500 and exc.status != 429:
                return []
            raise


def _http_message(status):
    known = {
        401: "Le site exige une connexion (HTTP 401).",
        403: "Le site refuse l'accès au programme (HTTP 403).",
        404: "Page introuvable (HTTP 404).",
        410: "Page supprimée (HTTP 410).",
        429: "Le site demande de ralentir les requêtes (HTTP 429).",
    }
    if status in known:
        return known[status]
    if status >= 500:
        return f"Le site est momentanément en panne (HTTP {status})."
    return f"Réponse inattendue du site (HTTP {status})."


def parse_robots(text):
    """Renvoie les règles [(autorisé, motif)] applicables au programme (RFC 9309)."""
    groups, agents, in_rules = {}, [], False
    for line in text.lstrip("\ufeff").splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            continue
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif key in ("allow", "disallow"):
            in_rules = True
            if value:
                for agent in agents:
                    groups[agent].append((key == "allow", value))
    return groups.get(ROBOT_NAME, groups.get("*", []))


def robots_allows(rules, target):
    """La règle la plus longue l'emporte ; à égalité, l'autorisation prime."""
    best = (-1, True)
    for allowed, pattern in rules:
        end = pattern.endswith("$")
        regex = ".*".join(re.escape(p) for p in pattern.rstrip("$").split("*")) + ("$" if end else "")
        if re.match(regex, target):
            best = max(best, (len(pattern), allowed))
    return best[1]
