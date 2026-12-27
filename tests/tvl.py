"""Reproduction de la structure de https://tvl.fr/linfo-continue relevée le 27/12/2026.

Les articles sont affichés en entier dans un carrousel ; le sommaire ne contient que des ancres et
l'adresse propre de chaque article n'apparaît que dans les boutons de partage. Textes remplacés.
"""
import re
from urllib.parse import quote

from rssgen.common import unaccent

ARTICLES = [
    ("Pouvoir d’achat, sécurité, santé : les grandes attentes des Français pour 2027, selon un sondage", "15/12/2026", "10:06"),
    ("Présidentielle 2027 : David Lisnard à égalité avec Marine Le Pen au second tour", "11/12/2026", "09:12"),
    ("Présidentielle 2027 : Marine Le Pen domine, David Lisnard talonne Jean-Luc Mélenchon, selon un sondage", "02/12/2026", "09:23"),
    ("Présidentielle 2027 : Marine Le Pen en tête, David Lisnard devance Édouard Philippe", "01/12/2026", "10:53"),
    ("Macron tombe à 13 % de confiance et fait pire que François Hollande à la fin de son mandat", "06/11/2026", "08:50"),
    ("La confiance des Français envers l’exécutif continue de se dégrader après les émeutes du 17 octobre", "05/11/2026", "09:36"),
    ("Présidentielle 2027 : Le Pen et Mélenchon au second tour dans tous les cas de figure, selon un sondage", "04/11/2026", "09:15"),
    ("54 % des Français souhaitent la fin de la mobilisation lycéenne et étudiante, selon un sondage", "29/10/2026", "08:14"),
    ("83% des Français estiment qu’Emmanuel Macron est un mauvais président", "28/10/2026", "08:48"),
    ("Blocus des lycées : 82 % des Français estiment que les parents sont responsables des actes de leurs enfants", "08/10/2026", "08:47"),
    ("Quatre jeunes sur cinq en France estiment que les responsables politiques préparent mal leur avenir", "07/10/2026", "10:04"),
    ("Blocage des lycées : Darmanin veut faire payer les réparations aux parents des mineurs", "02/10/2026", "09:47"),
    ("Blocus des lycées : la justice saisie contre le maire de Saint-Denis pour « provocation à commettre un délit »", "01/10/2026", "08:47"),
    ("Présidentielle 2027 : Marine Le Pen et Jordan Bardella toujours en tête des sondages", "29/09/2026", "09:31"),
    ("33 % des Français ont été à découvert au cours des douze derniers mois, selon un sondage", "26/09/2026", "10:25"),
]


def slug(title):
    return re.sub(r"[^a-z0-9]+", "-", unaccent(title).lower()).strip("-")


def page(articles=ARTICLES):
    slides, index = "", ""
    for title, day, hour in articles:
        url = quote(f"https://tvl.fr/actus/{slug(title)}", safe="")
        slides += f"""
        <div class="swiper-slide"><div class="row"><div class="col">
          Par Alix - {day} {hour}</div></div>
          <div class="row"><div><h2>{title}</h2></div></div>
          <div class="row"><div>
            <a href="https://www.facebook.com/sharer/sharer.php?u={url}"><i></i></a>
            <a href="https://telegram.me/share/url?url={url}"><i></i></a>
            <a href="https://twitter.com/intent/tweet?url={url}&amp;text=Infos%20du%20jour"><i></i></a>
            <button><i></i></button></div></div>
          <div><img src="/upload/media/article/0001/32/thumb_article_sliderBig.jpg" alt="{title}"></div>
          <div><p>Texte de remplacement publié le 5 novembre 2026, assez long pour représenter le contenu
          intégral de l'article tel qu'il figure dans la page. {"Phrase supplémentaire du texte complet. " * 12}
          <a href="https://www.exemple.fr/politique/source-externe-de-l-article">Ouest France</a> / Illustration</p></div>
        </div>"""
        index += f"""<div><span>{day}</span></div><div><span>{hour}</span></div>
          <div><h3><a href="#{slug(title)}">{title}</a></h3></div>"""
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Infos du jour - TVLibertés</title></head>
    <body><nav><a href="/">TVLibertés</a><a href="/categorie/politique-eco">Politique et économie</a></nav>
    <div class="container"><h1>Infos du jour</h1><div class="row">
      <div class="col"><div class="swiper"><div class="swiper-wrapper">{slides}</div></div></div>
      <div class="col"><form><input type="search"></form><div>{index}</div><a href="#">Retour en haut</a></div></div>
      <a href="https://twitter.com/tvlofficiel">Tweets by tvlofficiel</a></div>
    <footer><h5>à propos</h5><p>TVLibertés, chaîne de télévision.</p><a href="https://tvl.fr/contact">Contactez-nous</a></footer>
    </body></html>"""
