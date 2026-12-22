"""Acquisition : aucun octet n'entre sans autorisation, licence connue et accès permis."""

import ipaddress
import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit
from urllib.robotparser import RobotFileParser

from . import Refus, __version__
from .base import canonique, maintenant
from .catalogue import hotes, source
from .extraction import extraire, projeter, retirer_oppositions

AGENT = f"atlas-savoir/{__version__}"
TAILLE_MAX = 50 * 1024 * 1024
_robots, _dernier = {}, {}


def _verifier_url(url, permis):
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.port not in (None, 443):
        raise Refus(f"adresse refusée : {url}")
    if permis is not None and p.hostname not in permis:
        raise Refus(f"hôte non prévu par le manifeste : {p.hostname}")
    try:
        ipaddress.ip_address(p.hostname)
    except ValueError:
        if "." in p.hostname and not p.hostname.endswith((".local", ".internal", ".localhost")):
            return p
    raise Refus(f"hôte interne refusé : {p.hostname}")


class _Redirections(urllib.request.HTTPRedirectHandler):
    def __init__(self, permis):
        self.permis = permis

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _verifier_url(newurl, self.permis)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url, permis, entetes=None, delai=1.0):
    hote = _verifier_url(url, permis).hostname
    attente = _dernier.get(hote, 0) + delai - time.monotonic()
    if attente > 0:
        time.sleep(attente)
    _dernier[hote] = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, **(entetes or {})})
    with urllib.request.build_opener(_Redirections(permis)).open(req, timeout=60) as r:
        contenu = r.read(TAILLE_MAX + 1)
    if len(contenu) > TAILLE_MAX:
        raise Refus(f"document de plus de {TAILLE_MAX >> 20} Mo")
    return contenu


def _robots_permet(url, permis, delai):
    p = urlsplit(url)
    if p.hostname not in _robots:
        regles = RobotFileParser()
        try:
            regles.parse(_get(f"https://{p.hostname}/robots.txt", permis, delai=delai)
                         .decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            # Absent : tout est permis. Interdit ou en panne : on s'abstient.
            if e.code in (404, 410):
                regles.allow_all = True
            else:
                regles.disallow_all = True
        _robots[p.hostname] = regles
    return _robots[p.hostname].can_fetch(AGENT, url)


def telecharger(url, permis=None, acces=None):
    """Point de passage unique vers le réseau."""
    acces = acces or {}
    permis = permis or {urlsplit(url).hostname}
    delai = float(acces.get("delai_s", 1))
    entetes = {}
    if cle := acces.get("cle_env"):
        if not os.environ.get(cle):
            raise Refus(f"clé d'accès absente : définissez la variable {cle}")
        entetes[acces.get("entete", "Authorization")] = acces.get("prefixe", "") + os.environ[cle]
    try:
        # robots.txt vise l'exploration ; une API documentée a ses propres conditions.
        if acces.get("type") != "api" and not _robots_permet(url, permis, delai):
            raise Refus(f"robots.txt interdit cet accès : {url}")
        return _get(url, permis, entetes, delai)
    except urllib.error.HTTPError as e:
        raise Refus(f"le serveur a répondu {e.code}") from e
    except OSError as e:
        raise Refus(f"accès impossible : {e}") from e


def acquerir(base, id_, acteur, params=None, fichier=None):
    """Télécharge (ou lit un fichier obtenu légalement), archive, puis extrait."""
    try:
        m, version, statut = source(base, id_)
        if statut != "autorisee":
            raise Refus(f"{id_} : source « {statut} », une personne doit l'autoriser d'abord")
        url = m["url"]
        for k, v in (params or {}).items():
            if "{" + k + "}" not in url:
                raise Refus(f"{id_} : paramètre inconnu « {k} »")
            url = url.replace("{" + k + "}", quote(str(v), safe=""))
        if "{" in url:
            raise Refus(f"{id_} : paramètre manquant dans {url}")
        if fichier:
            with open(fichier, "rb") as f:
                contenu = f.read(TAILLE_MAX + 1)
            if len(contenu) > TAILLE_MAX:
                raise Refus("fichier trop volumineux")
        else:
            contenu = telecharger(url, hotes(m), m.get("acces"))
        if m.get("conservation") == "projection":
            # Seuls les champs déclarés sont archivés : ni donnée personnelle
            # superflue, ni colonne dont la licence ne permet pas la reprise.
            contenu = canonique(retirer_oppositions(base, m, projeter(m, contenu))).encode()
    except Refus as e:
        with base.lot(acteur, "acquisition.refusee", source=id_, motif=str(e).split(" : ")[0][:80]):
            pass
        raise
    empreinte = base.ecrire_blob(contenu)
    deja = base.un("SELECT * FROM documents WHERE source=? AND sha256=? AND efface=0 ORDER BY n DESC LIMIT 1",
                   id_, empreinte)
    if deja and deja["version"] == version and deja["url"] == url:
        with base.lot(acteur, "acquisition.inchangee", source=id_, document=deja["id"]):
            pass
        return {"document": deja["id"], "nouveau": False, "affirmations": 0}
    with base.lot(acteur, "acquisition", source=id_, version=version) as detail:
        doc = base.inserer("documents", source=id_, version=version, url=url, sha256=empreinte,
                           taille=len(contenu), acquis_le=maintenant())
        bilan = extraire(base, m, doc, contenu)
        detail.update(document=doc, **bilan)
    return {"document": doc, "nouveau": True, **bilan}
