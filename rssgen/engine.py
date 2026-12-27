"""Cœur du programme : configuration, planification, actualisation et commandes d'administration.

Contenu du dossier de données (branche « data » du dépôt) :
  feeds.json            configuration et état de chaque flux
  feeds/<nom>.xml       flux RSS publics
  items/<id>.json       derniers articles valides
  history/<id>.json     première détection de chaque article, conservée définitivement
  results/<id>.json     réponses temporaires aux commandes de l'interface
"""

import hashlib
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .common import slugify, strip_tracking, url_key
from .extract import load_source
from .fetch import Fetcher, SourceError, normalize_url
from .rss import InvalidFeed, render, validate

OFFSET = 3 * 60                    # les échéances tombent aux minutes 03, 08, 13…
DEFAULTS = {"interval": 5, "max_items": 100, "auto": True}
MAX_INTERVAL = 1440
MAX_ITEMS = 1000
RESULT_LIFETIME = timedelta(hours=24)
FIRST_FEED = {"name": "tvlibertes", "url": "https://tvl.fr/linfo-continue"}


class CommandError(Exception):
    """Demande refusée, avec un message destiné à l'interface."""


# --- Planification ----------------------------------------------------------

def slot(moment, interval):
    """Dernière échéance théorique atteinte. La grille est fixe : un retard ne la décale jamais."""
    step = interval * 60
    seconds = int(moment.timestamp())
    return datetime.fromtimestamp((seconds - OFFSET) // step * step + OFFSET, timezone.utc)


def is_due(feed, now):
    last = feed["state"]["last_slot"]
    return feed["auto"] and (not last or slot(now, feed["interval"]) > datetime.fromisoformat(last))


def next_slot(feed, now):
    """Prochaine échéance théorique ; une échéance déjà passée mais non traitée reste affichée."""
    if not feed["auto"]:
        return None
    current = slot(now, feed["interval"])
    return iso(current if is_due(feed, now) else current + timedelta(minutes=feed["interval"]))


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


# --- Données ----------------------------------------------------------------

class Store:
    def __init__(self, root):
        self.root = Path(root)

    def read(self, name, default):
        path = self.root / name
        return json.loads(path.read_text("utf-8")) if path.exists() else default

    def write(self, name, value, compact=False):
        layout = {"separators": (",", ":")} if compact else {"indent": 1}
        self.write_bytes(name, json.dumps(value, ensure_ascii=False, **layout).encode())

    def write_bytes(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(content)
        os.replace(temporary, path)

    def delete(self, name):
        (self.root / name).unlink(missing_ok=True)


class Engine:
    def __init__(self, root, public_base, now=None, fetcher=None):
        self.store = Store(root)
        self.public_base = public_base.rstrip("/")
        self.now = now or datetime.now(timezone.utc)
        self.fetcher = fetcher or Fetcher()
        config = self.store.read("feeds.json", None)
        self.feeds = config["feeds"] if config else [self._new_feed(**FIRST_FEED, **DEFAULTS)]
        for feed in self.feeds:                        # suit un éventuel renommage du dépôt
            feed["public_url"] = self.public_url(feed["slug"])

    def save(self):
        for feed in self.feeds:
            feed["state"]["next"] = next_slot(feed, self.now)
        self.store.write("feeds.json", {"feeds": self.feeds})

    def _new_feed(self, name, url, interval, max_items, auto):
        slug = slugify(name)
        return {"id": uuid.uuid4().hex[:12], "name": name, "slug": slug, "url": url, "interval": interval,
                "max_items": max_items, "auto": auto, "public_url": self.public_url(slug),
                "state": {"source": "", "native_url": "", "count": 0, "last_slot": None, "next": None,
                          "last_success": None, "last_run": None, "last_result": None, "error": None,
                          "changed_at": None}}

    def public_url(self, slug):
        return f"{self.public_base}/feeds/{slug}.xml"

    # --- Actualisation ---

    def run_scheduled(self):
        """Actualise les seuls flux arrivés à échéance. Une erreur n'affecte que son propre flux."""
        due = [feed for feed in self.feeds if is_due(feed, self.now)]
        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes = list(pool.map(self._load, due))
        for feed, outcome in zip(due, outcomes):
            feed["state"]["last_slot"] = iso(slot(self.now, feed["interval"]))
            self._apply(feed, outcome)
        return due

    def _load(self, feed):
        """Renvoie l'extraction ou l'erreur rencontrée."""
        try:
            return load_source(self.fetcher, feed["url"], feed["state"]["native_url"])
        except SourceError as exc:
            return str(exc)
        except Exception as exc:                       # imprévu : signalé sans bloquer les autres flux
            return f"Erreur inattendue pendant l'analyse ({type(exc).__name__})."

    def _apply(self, feed, outcome):
        """Publie le résultat d'une récupération, ou consigne l'erreur en gardant le dernier flux valide."""
        state = feed["state"]
        state["last_run"] = iso(self.now)
        try:
            if isinstance(outcome, str):
                raise SourceError(outcome)
            items = self._to_items(feed, [asdict(a) for a in outcome.articles])
            self._publish(feed, items)
        except (SourceError, InvalidFeed) as exc:
            state["last_result"], state["error"] = "erreur", str(exc)
            return False
        except Exception as exc:
            state["last_result"], state["error"] = "erreur", f"Erreur inattendue pendant la publication ({type(exc).__name__})."
            return False
        state.update(source=outcome.kind, native_url=outcome.native_url, last_success=iso(self.now),
                     last_result="succès" if items else "source vide", error=None)
        return True

    def _to_items(self, feed, articles):
        """Fixe identifiants et dates de première détection, puis trie du plus récent au plus ancien."""
        name = f"history/{feed['id']}.json"
        history = self.store.read(name, {})
        items, guids = [], set()
        for article in articles:
            key = hashlib.sha256(url_key(article["url"], feed["url"]).encode()).hexdigest()[:16]
            known = history.setdefault(key, {"d": iso(self.now)})
            if article["guid"] and "g" not in known:
                known["g"] = article["guid"]
            guid = known.get("g") or strip_tracking(article["url"], keep_fragment="#" in url_key(article["url"], feed["url"]))
            if guid in guids:
                continue
            guids.add(guid)
            items.append({**article, "guid": guid, "date": article["date"] or known["d"]})
        self.store.write(name, history, compact=True)
        return sorted(items, key=lambda i: datetime.fromisoformat(i["date"]), reverse=True)

    def _publish(self, feed, items):
        """Écrit le flux après validation. Le fichier ne change que si son contenu change."""
        state, path = feed["state"], f"feeds/{feed['slug']}.xml"
        visible = items[:feed["max_items"]]

        def build(date):
            return render(feed["name"], feed["url"], feed["public_url"], feed["interval"], visible, date)

        current = self.store.root / path
        previous = current.read_bytes() if current.exists() else None
        if previous is None or not state["changed_at"] or build(state["changed_at"]) != previous:
            xml = build(iso(self.now))
            if validate(xml) != len(visible):
                raise InvalidFeed("Le fichier RSS produit est incomplet.")
            self.store.write_bytes(path, xml)
            state["changed_at"] = iso(self.now)
        state["count"] = len(visible)
        self.store.write(f"items/{feed['id']}.json", items)

    # --- Commandes de l'interface ---

    def execute(self, action, payload, request_id):
        """Exécute une commande et enregistre sa réponse pour l'interface."""
        commands = {"preview": self.preview, "create": self.create, "update": self.update,
                    "refresh": self.refresh, "delete": self.delete}
        try:
            if action not in commands or not isinstance(payload, dict):
                raise CommandError("Commande inconnue.")
            data = commands[action](payload)
            result = {"ok": True, "message": "", "data": data}
        except (CommandError, SourceError, InvalidFeed) as exc:
            result = {"ok": False, "message": str(exc), "data": None}
        except Exception as exc:
            result = {"ok": False, "message": f"Erreur inattendue ({type(exc).__name__}).", "data": None}
        self.store.write(f"results/{request_id}.json", {"at": iso(self.now), "action": action, **result})
        return result

    def purge_results(self):
        for path in (self.store.root / "results").glob("*.json"):
            if self.now - datetime.fromisoformat(json.loads(path.read_text("utf-8"))["at"]) > RESULT_LIFETIME:
                path.unlink()

    def preview(self, payload):
        """Analyse une page sans rien publier."""
        feed_id = payload.get("id")
        self._valid_name(payload.get("name"), feed_id)
        url = normalize_url(payload.get("url"))
        found = load_source(self.fetcher, url)
        articles = [asdict(a) for a in found.articles]
        return {"url": url, "source": found.kind, "native_url": found.native_url, "articles": articles}

    def create(self, payload):
        """Publie le flux à partir de la prévisualisation validée."""
        name = self._valid_name(payload.get("name"))
        preview = self._validated_preview(payload)
        feed = self._new_feed(name=name, url=preview["url"], **self._valid_settings(payload, DEFAULTS))
        feed["state"]["last_slot"] = iso(slot(self.now, feed["interval"]))
        self._use_preview(feed, preview)
        self.feeds.append(feed)
        return {"id": feed["id"], "public_url": feed["public_url"]}

    def update(self, payload):
        feed = self._find(payload)
        name = self._valid_name(payload.get("name", feed["name"]), feed["id"])
        settings = self._valid_settings(payload, feed)
        url = normalize_url(payload.get("url", feed["url"]))
        preview = self._validated_preview(payload) if url != feed["url"] else None
        if preview and preview["url"] != url:
            raise CommandError("La prévisualisation ne correspond pas à cette adresse. Relancez-la.")

        resumed, old_slug = settings["auto"] and not feed["auto"], feed["slug"]
        items = self.store.read(f"items/{feed['id']}.json", None)
        updated = {**feed, **settings, "name": name, "slug": slugify(name), "url": url, "state": dict(feed["state"])}
        updated["public_url"] = self.public_url(updated["slug"])
        if resumed:
            updated["state"]["last_slot"] = iso(slot(self.now, updated["interval"]))
        if preview:
            self._use_preview(updated, preview)
        elif items is not None:
            self._publish(updated, items)
        self.feeds[self.feeds.index(feed)] = updated
        if updated["slug"] != old_slug:
            self.store.delete(f"feeds/{old_slug}.xml")
        return {"id": updated["id"], "public_url": updated["public_url"]}

    def refresh(self, payload):
        """Actualisation manuelle : l'échéance automatique n'est pas modifiée."""
        feed = self._find(payload)
        if not self._apply(feed, self._load(feed)):
            raise CommandError(feed["state"]["error"])
        return {"count": feed["state"]["count"]}

    def delete(self, payload):
        feed = self._find(payload)
        self.feeds.remove(feed)
        for name in (f"feeds/{feed['slug']}.xml", f"items/{feed['id']}.json", f"history/{feed['id']}.json"):
            self.store.delete(name)
        return {}

    def _use_preview(self, feed, preview):
        self._publish(feed, self._to_items(feed, preview["articles"]))
        feed["state"].update(source=preview["source"], native_url=preview["native_url"], last_run=iso(self.now),
                             last_success=iso(self.now), error=None,
                             last_result="succès" if preview["articles"] else "source vide")

    def _validated_preview(self, payload):
        preview_id = str(payload.get("preview_id") or "")
        result = self.store.read(f"results/{preview_id}.json", None) if preview_id.isalnum() else None
        if not result or result["action"] != "preview" or not result["ok"]:
            raise CommandError("Prévisualisez les articles avant de publier le flux.")
        return result["data"]

    def _find(self, payload):
        for feed in self.feeds:
            if feed["id"] == payload.get("id"):
                return feed
        raise CommandError("Ce flux n'existe plus.")

    def _valid_name(self, name, own_id=None):
        name = " ".join(str(name or "").split())
        if not name or len(name) > 80 or not slugify(name):
            raise CommandError("Le nom du flux doit contenir entre 1 et 80 caractères, dont une lettre ou un chiffre.")
        for feed in self.feeds:
            if feed["id"] != own_id and feed["slug"] == slugify(name):
                raise CommandError(f"Le flux « {feed['name']} » utilise déjà cette adresse. Choisissez un autre nom.")
        return name

    @staticmethod
    def _valid_settings(payload, current):
        interval = payload.get("interval", current["interval"])
        max_items = payload.get("max_items", current["max_items"])
        auto = payload.get("auto", current["auto"])
        if type(interval) is not int or not 5 <= interval <= MAX_INTERVAL or interval % 5:
            raise CommandError("La fréquence doit être un multiple de 5 minutes, entre 5 et 1440.")
        if type(max_items) is not int or not 1 <= max_items <= MAX_ITEMS:
            raise CommandError(f"Le nombre maximal d'articles doit être compris entre 1 et {MAX_ITEMS}.")
        if type(auto) is not bool:
            raise CommandError("Le réglage des actualisations automatiques est invalide.")
        return {"interval": interval, "max_items": max_items, "auto": auto}
