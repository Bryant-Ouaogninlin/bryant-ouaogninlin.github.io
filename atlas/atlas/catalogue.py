"""Catalogue : vocabulaire, licences, sources, ressources et capacités."""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from . import Refus
from .base import canonique, sha
from .greffons import greffon, obtenir

DOSSIER = Path(os.environ.get("ATLAS_CATALOGUE", Path(__file__).parent.parent / "catalogue"))


def _json(nom):
    return json.loads((DOSSIER / nom).read_text(encoding="utf-8"))


VOCABULAIRE = _json("vocabulaire.json")
PREDICATS, TYPES = VOCABULAIRE["predicats"], VOCABULAIRE["types"]
LICENCES = _json("licences.json")


# ---------- sources ----------
def hotes(manifeste):
    return {urlsplit(manifeste["url"]).hostname, *manifeste.get("acces", {}).get("hotes", [])}


def verifier_manifeste(m):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", str(m.get("id", ""))):
        raise Refus("manifeste : « id » en minuscules, chiffres et tirets")
    for champ in ("nom", "url", "origine", "licence"):
        if not m.get(champ):
            raise Refus(f"{m['id']} : champ « {champ} » manquant")
    if not m["url"].startswith("https://"):
        raise Refus(f"{m['id']} : seules les adresses https sont acceptées")
    if m.get("candidate"):
        return m
    for a in m.get("affirmations", []):
        if a["predicat"] not in PREDICATS:
            raise Refus(f"{m['id']} : prédicat hors vocabulaire « {a['predicat']} »")
        if (PREDICATS[a["predicat"]]["type"] == "entite") != ("objet" in a):
            raise Refus(f"{m['id']} : « {a['predicat']} » : « objet » attendu si et seulement si c'est une relation")
    refs = [m["entites"]] if "entites" in m else []
    refs += [a["objet"] for a in m.get("affirmations", []) if "objet" in a]
    for r in refs:
        if r["type"] not in TYPES:
            raise Refus(f"{m['id']} : type d'entité inconnu « {r['type']} »")
        if r["type"] == "menages" and not r.get("effectif"):
            raise Refus(f"{m['id']} : les ménages ne sont admis qu'en groupes, avec un champ « effectif »")
    if any(r["type"] == "personne" for r in refs):
        dp = m.get("donnees_personnelles") or {}
        manque = [c for c in ("base_legale", "finalite", "conservation_jours", "predicats") if not dp.get(c)]
        if manque:
            raise Refus(f"{m['id']} : données personnelles sans {', '.join(manque)}")
        if m.get("conservation") != "projection":
            raise Refus(f"{m['id']} : données personnelles : « conservation » doit valoir « projection »")
    return m


def enregistrer_source(base, m, acteur):
    """Ajoute une source, ou une nouvelle version si le manifeste a changé."""
    verifier_manifeste(m)
    actuelle = base.un("SELECT * FROM sources WHERE source=? ORDER BY n DESC LIMIT 1", m["id"])
    if actuelle and actuelle["manifeste"] == canonique(m):
        return False
    with base.lot(acteur, "source.enregistrer", source=m["id"]):
        base.inserer("sources", source=m["id"], manifeste=m)
    return True


def charger_sources(base, acteur, dossier=None):
    return [m["id"] for f in sorted(Path(dossier or DOSSIER / "sources").glob("*.json"))
            if enregistrer_source(base, m := json.loads(f.read_text(encoding="utf-8")), acteur)]


def source(base, id_):
    """(manifeste, version, statut). Une autorisation ne vaut que pour la version examinée."""
    s = base.un("SELECT * FROM sources WHERE source=? ORDER BY n DESC LIMIT 1", id_)
    if not s:
        raise Refus(f"source inconnue : {id_}")
    m, version = json.loads(s["manifeste"]), sha(s["manifeste"])[:12]
    a = base.un("SELECT * FROM autorisations WHERE source=? ORDER BY n DESC LIMIT 1", id_)
    if not a:
        statut = "candidate" if m.get("candidate") else "a_examiner"
    elif a["statut"] == "refusee":
        statut = "refusee"
    else:
        statut = "autorisee" if a["version"] == version else "a_reexaminer"
    return m, version, statut


def sources(base):
    ids = [r[0] for r in base.lire("SELECT source FROM sources GROUP BY source ORDER BY source")]
    return [(i, *source(base, i)) for i in ids]


def statuer(base, id_, statut, par, motif, usage="interne"):
    """Décision humaine d'utiliser ou non une source."""
    m, version, _ = source(base, id_)
    if not par or not motif:
        raise Refus("une autorisation exige une personne et un motif")
    if statut == "autorisee":
        if m.get("candidate"):
            raise Refus(f"{id_} : candidate, complétez son manifeste avant de l'autoriser")
        lic = LICENCES.get(m["licence"].get("id"))
        if not lic:
            raise Refus(f"{id_} : licence inconnue « {m['licence'].get('id')} » ; accès public ne veut pas dire libre")
        if lic.get("preuve_requise") and not m["licence"].get("preuve"):
            raise Refus(f"{id_} : cette licence exige une « preuve » (contrat, accord écrit)")
        if usage == "commercial" and not lic["commercial"]:
            raise Refus(f"{id_} : {m['licence']['id']} interdit l'usage commercial")
    with base.lot(par, f"source.{statut}", source=id_, usage=usage):
        base.inserer("autorisations", source=id_, version=version, statut=statut,
                     usage=usage, motif=motif, par=par)


# ---------- découverte ----------
def _identifiant(texte):
    return re.sub(r"[^a-z0-9]+", "-", texte.lower()).strip("-")[:60] or "sans-nom"


@greffon("decouvreur", "frictionless")
def _frictionless(contenu, url):
    d = json.loads(contenu)
    lic = (d.get("licenses") or [{}])[0]
    origine = ", ".join(s.get("title") or s.get("name", "") for s in d.get("sources", []))
    for r in d.get("resources", []):
        chemin = r.get("path")
        if isinstance(chemin, str):
            yield {"nom": f"{d.get('title') or d.get('name')} : {chemin}",
                   "id": _identifiant(f"{d.get('name', '')}-{chemin}"),
                   "url": chemin if "://" in chemin else url.rsplit("/", 1)[0] + "/" + chemin,
                   "origine": origine or "inconnue",
                   "licence": {"id": lic.get("name") or "inconnue", "url": lic.get("path")},
                   "champs": [f["name"] for f in r.get("schema", {}).get("fields", [])]}


@greffon("decouvreur", "ckan")
def _ckan(contenu, url):
    """Réponse de /api/3/action/package_search (data.gouv et de nombreux portails publics)."""
    for p in json.loads(contenu)["result"]["results"]:
        for r in p.get("resources", []):
            if (r.get("format") or "").lower() in ("csv", "json") and r.get("url"):
                yield {"nom": f"{p.get('title')} : {r.get('name') or r['id']}",
                       "id": _identifiant(f"{p['name'][:40]}-{r['id'][:8]}"), "url": r["url"],
                       "origine": (p.get("organization") or {}).get("title") or "inconnue",
                       "licence": {"id": p.get("license_id") or "inconnue", "url": p.get("license_url")}}


def decouvrir(base, sorte, url, acteur, telecharger):
    """Lit un catalogue public et enregistre ses jeux de données comme candidats."""
    trouvees, ignorees = [], 0
    for c in obtenir("decouvreur", sorte)(telecharger(url), url):
        c.update(candidate=True, decouverte_via=url)
        existe = base.un("SELECT manifeste FROM sources WHERE source=? ORDER BY n DESC LIMIT 1", c["id"])
        if existe and not json.loads(existe[0]).get("candidate"):
            ignorees += 1  # jamais écraser un manifeste déjà travaillé
            continue
        try:
            if enregistrer_source(base, c, acteur):
                trouvees.append(c["id"])
        except Refus:
            ignorees += 1
    return trouvees, ignorees


# ---------- ressources et capacités ----------
def ressources(base):
    """Ressources déclarées + chaque source, qui est une ressource de données."""
    liste = []
    for r in _json("ressources.json"):
        cle = r.get("cle_env")
        liste.append({**r, "active": r.get("active", False) or bool(cle and os.environ.get(cle))})
    for id_, m, _, statut in sources(base):
        lic = LICENCES.get(m["licence"].get("id"), {})
        liste.append({"id": id_, "nom": m["nom"], "type": "donnees", "active": statut == "autorisee",
                      "refusee": statut == "refusee", "statut": statut,
                      "fournit": sorted({"donnees:" + a["predicat"] for a in m.get("affirmations", [])}),
                      "conditions": {"licence": m["licence"].get("id"), "acces": m.get("acces", {}).get("type", "ouvert"),
                                     "usage_commercial": lic.get("commercial"), "attribution": lic.get("attribution"),
                                     "partage_identique": lic.get("partage_identique")}})
    return liste


def capacites(base):
    """Ce que les ressources rendent possible : disponible, activable (et comment) ou bloqué."""
    res, bilan = [r for r in ressources(base) if not r.get("refusee")], []
    for c in _json("capacites.json"):
        acquis, options, manque = [], {}, []
        for besoin in c["exige"]:
            qui = [r for r in res if besoin in r["fournit"]]
            if any(r["active"] for r in qui):
                acquis.append(besoin)
            elif qui:
                options[besoin] = [{"ressource": r["id"], "conditions": r["conditions"]} for r in qui]
            else:
                manque.append(besoin)
        bilan.append({"id": c["id"], "nom": c["nom"], "acquis": acquis, "a_activer": options, "manque": manque,
                      "statut": "bloquee" if manque else "activable" if options else "disponible"})
    return bilan
