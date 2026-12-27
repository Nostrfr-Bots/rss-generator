import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from rssgen import fetch
from rssgen.fetch import Fetcher, SourceError, check_public_host, normalize_url, parse_robots, robots_allows


@pytest.mark.parametrize("raw, expected", [
    ("exemple.fr/actus", "https://exemple.fr/actus"),
    (" https://Exemple.fr ", "https://exemple.fr/"),
    ("https://exemple.fr:443/a#haut", "https://exemple.fr/a"),
    ("https://été.fr/é?q=à b".replace(" ", "+"), "https://xn--t-9fab.fr/%C3%A9?q=%C3%A0+b"),
])
def test_adresse_normalisee(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "ftp://exemple.fr/", "file:///etc/passwd", "javascript://x.fr/%0aalert(1)", "https://u:p@exemple.fr/",
                                 "https://exemple.fr:8080/", "http://localhost/", "https://exemple.fr/a b", "https://[::1"])
def test_adresse_refusee(raw):
    with pytest.raises(SourceError):
        normalize_url(raw)


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.8", "192.168.1.1", "169.254.169.254", "::1", "::ffff:10.0.0.1"])
def test_reseau_prive_refuse(host):
    with pytest.raises(SourceError, match="privé"):
        check_public_host(host)


def test_robots():
    rules = parse_robots("User-agent: *\nDisallow: /prive\nAllow: /prive/ouvert\nDisallow: /*.pdf$\n\n"
                         "User-agent: autre\nDisallow: /\n")
    assert robots_allows(rules, "/actus") and not robots_allows(rules, "/prive/x")
    assert robots_allows(rules, "/prive/ouvert/1") and not robots_allows(rules, "/doc.pdf")
    assert robots_allows(rules, "/doc.pdf?x=1")
    assert not robots_allows(parse_robots("User-agent: rss-generator\nUser-agent: b\nDisallow: /"), "/x")
    assert robots_allows(parse_robots("User-agent: *\nDisallow:"), "/x")


@pytest.fixture
def server(monkeypatch):
    """Vrai serveur HTTP local, pour éprouver le téléchargement lui-même."""
    routes = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status, headers, body = routes.get(self.path, (404, {}, b""))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{http.server_port}"
    monkeypatch.setattr(fetch, "check_public_host", lambda host: None)
    monkeypatch.setattr(fetch, "normalize_url", lambda url: url)
    yield base, routes
    http.shutdown()


def test_telechargement(server):
    base, routes = server
    routes["/a"] = (302, {"Location": "/b"}, b"")
    routes["/b"] = (200, {"Content-Type": "text/html"}, "été".encode())
    page = Fetcher().get(base + "/a")
    assert (page.url, page.content.decode()) == (base + "/b", "été")


def test_erreurs_http(server):
    base, routes = server
    routes["/boucle"] = (302, {"Location": "/boucle"}, b"")
    routes["/gros"] = (200, {}, b"x" * (fetch.MAX_BYTES + 1))
    routes["/403"] = (403, {}, b"")
    for path, message in [("/boucle", "redirections"), ("/gros", "5 Mo"), ("/403", "403"), ("/rien", "404")]:
        with pytest.raises(SourceError, match=message):
            Fetcher().get(base + path)


def test_robots_respecte_avant_lecture(server):
    base, routes = server
    routes["/robots.txt"] = (200, {}, b"User-agent: *\nDisallow: /a")
    routes["/a"] = (200, {}, b"secret")
    with pytest.raises(SourceError, match="robots.txt"):
        Fetcher().get(base + "/a")
    routes["/robots.txt"] = (503, {}, b"")
    with pytest.raises(SourceError, match="503"):
        Fetcher().get(base + "/b")


def test_redirection_vers_le_reseau_interne_refusee(server, monkeypatch):
    base, routes = server
    routes["/a"] = (302, {"Location": "http://169.254.169.254/latest"}, b"")
    monkeypatch.setattr(fetch, "check_public_host", lambda host: None if host == "127.0.0.1" else check_public_host(host))
    with pytest.raises(SourceError, match="privé"):
        Fetcher().get(base + "/a")
