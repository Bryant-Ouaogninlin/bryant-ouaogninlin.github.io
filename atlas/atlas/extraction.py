"""Extraction : d'un document brut vers des affirmations rattachées à des entités.

Une affirmation dit « la source S énonce P à propos de E, à tel endroit de tel
document ». Elle ne dit pas que P est vrai : c'est le rôle de consolidation.py.

Un extracteur produit des dictionnaires :
  {"sujet": {"type", "nom", "identifiants": {schéma: valeur}, "effectif"?},
   "predicat", "valeur" ou "objet" (même forme que sujet), "periode",
   "repere", "citation"?}
"""

import csv
import hmac
import io
import json
from datetime import date

from . import Refus
from .base import maintenant, normaliser
from .catalogue import PREDICATS
from .greffons import greffon, obtenir

SEUIL_MENAGES = 11  # en dessous, un groupe de ménages devient identifiable


# ---------- lecture déclarative CSV / JSON ----------
def lire_champ(obj, chemin):
    """« a.b.0.c » ; « @cles » donne les clés d'un objet ; les listes sont parcourues."""
    for i, seg in enumerate(parts := chemin.split(".")):
        if isinstance(obj, list):
            if seg.isdigit():
                obj = obj[int(seg)] if int(seg) < len(obj) else None
                continue
            reste = ".".join(parts[i:])
            return [v for x in obj if (v := lire_champ(x, reste)) not in (None, "")]
        if not isinstance(obj, dict):
            return None
        obj = list(obj) if seg == "@cles" else obj.get(seg)
    return obj


def _enregistrements(m, contenu):
    """Itère (repère, fonction champ -> valeur)."""
    texte = contenu.decode(m.get("encodage", "utf-8-sig"))
    if m["format"] == "csv":
        for i, r in enumerate(csv.DictReader(io.StringIO(texte), delimiter=m.get("delimiteur", ",")), 2):
            yield f"ligne {i}", r.get
    elif m["format"] == "json":
        racine = json.loads(texte)
        if m.get("enregistrements"):
            racine = lire_champ(racine, m["enregistrements"])
        if not isinstance(racine, list):
            raise Refus(f"{m['id']} : « enregistrements » ne désigne pas une liste (format changé ?)")
        for i, r in enumerate(racine):
            yield f"élément {i}", lambda champ, r=r: lire_champ(r, champ)
    else:
        raise Refus(f"format non pris en charge : {m['format']}")


def _champs(m):
    """Tous les champs que le manifeste utilise."""
    def d_une_ref(r):
        yield from [r.get("nom"), r.get("effectif")]
        yield from (i["champ"] if isinstance(i, dict) else i for i in r.get("identifiants", {}).values())
    vus = set(d_une_ref(m["entites"]))
    for a in m.get("affirmations", []):
        vus |= {a.get("valeur"), a.get("periode")} | (set(d_une_ref(a["objet"])) if "objet" in a else set())
    return sorted(c for c in vus if c)


def projeter(m, contenu):
    champs = _champs(m)
    return [[repere, {c: v for c in champs if (v := lire(c)) not in (None, "")}]
            for repere, lire in _enregistrements(m, contenu)]


def retirer_oppositions(base, m, projection):
    """Ôte d'une projection, avant archivage, les personnes déjà effacées."""
    if not m.get("donnees_personnelles"):
        return projection
    opposes = {o for x in base.lire("SELECT oppositions FROM effacements") for o in json.loads(x["oppositions"])}

    def oppose(spec, lire, rang=None):
        if spec["type"] != "personne":
            return False
        r = _reference(spec, lire, rang)
        ids = [(s, str(v).strip()) for s, v in r["identifiants"].items() if v not in (None, "")]
        ids = ids or [(f"local:{m['id']}", normaliser(r["nom"] or ""))]
        return any(cle_opposition(base, *i) in opposes for i in ids)
    propres = []
    for repere, d in projection if opposes else []:
        if oppose(m["entites"], d.get):
            continue
        for a in m.get("affirmations", []):
            if "objet" in a:
                champs = _champs({"entites": a["objet"]})
                if any(oppose(a["objet"], d.get, i)
                       for i in range(max((len(_valeurs(d.get(c))) for c in champs), default=0))):
                    d = {c: v for c, v in d.items() if c not in champs}
        propres.append([repere, d])
    return propres if opposes else projection


def _valeurs(v, separateur=None):
    if isinstance(v, str) and separateur:
        v = [x.strip() for x in v.split(separateur)]
    return [x for x in (v if isinstance(v, list) else [v]) if x not in (None, "")]


def _reference(spec, lire, rang=None):
    def prendre(champ):
        if isinstance(champ, dict):
            v = prendre(champ["champ"])
            return str(v).rsplit(champ["apres"], 1)[-1] if v not in (None, "") else None
        v = lire(champ) if champ else None
        if isinstance(v, list):
            return v[rang or 0] if (rang or 0) < len(v) else None
        return v
    return {"type": spec["type"], "nom": prendre(spec.get("nom")),
            "identifiants": {s: prendre(c) for s, c in spec.get("identifiants", {}).items()},
            "effectif": prendre(spec.get("effectif"))}


@greffon("extracteur", "tabulaire", version="1")
def tabulaire(m, contenu):
    """Correspondance champ -> prédicat décrite dans le manifeste : aucune ligne de code par source."""
    if m.get("conservation") == "projection":
        flux = ((rep, d.get) for rep, d in json.loads(contenu))
    else:
        flux = _enregistrements(m, contenu)
    for repere, lire in flux:
        sujet = _reference(m["entites"], lire)
        yield {"sujet": sujet, "predicat": None, "repere": repere}
        for a in m.get("affirmations", []):
            periode = str(lire(a["periode"]) or "") if a.get("periode") else ""
            commun = {"sujet": sujet, "predicat": a["predicat"], "periode": periode}
            if "objet" in a:
                champs = [*a["objet"].get("identifiants", {}).values(), a["objet"].get("nom")]
                champs = [c["champ"] if isinstance(c, dict) else c for c in champs if c]
                for rang in range(max((len(_valeurs(lire(c))) for c in champs), default=0)):
                    yield {**commun, "objet": _reference(a["objet"], lire, rang), "repere": f"{repere}, {champs[0]}"}
            else:
                for v in _valeurs(lire(a["valeur"]), a.get("separateur")):
                    yield {**commun, "valeur": v, "repere": f"{repere}, {a['valeur']}"}


# ---------- écriture ----------
def typer(predicat, v):
    """(valeur, forme de comparaison) ou ValueError."""
    sorte = PREDICATS[predicat]["type"]
    if sorte == "nombre":
        n = float(v)
        if n != n or n in (float("inf"), float("-inf")):
            raise ValueError("nombre non fini")
        return (int(n) if n.is_integer() else n), repr(n)
    if sorte == "date":
        return (d := date.fromisoformat(str(v)[:10]).isoformat()), d
    v = " ".join(str(v).split())
    return v, normaliser(v)


def cle_opposition(base, schema, valeur):
    """Trace non réversible d'un identifiant effacé, pour ne pas le réimporter."""
    chemin = base.dossier / "opposition.cle"
    if not chemin.exists():
        import secrets
        chemin.write_bytes(secrets.token_bytes(32))
        chemin.chmod(0o600)
    return hmac.new(chemin.read_bytes(), f"{schema}\0{valeur}".encode(), "sha256").hexdigest()


class _Ecarte(Exception):
    pass


class _Resolveur:
    """Retrouve ou crée l'entité désignée par une source.

    Le rapprochement automatique ne se fait que par identifiant commun (ISO, LEI,
    SIREN...), jamais par ressemblance de nom.
    """

    def __init__(self, base, m):
        self.base, self.m, self.cache = base, m, {}
        self.oppositions = {o for x in base.lire("SELECT oppositions FROM effacements")
                            for o in json.loads(x["oppositions"])}

    def __call__(self, ref, creer=True):
        ids = sorted((s, str(v).strip()) for s, v in ref.get("identifiants", {}).items()
                     if v not in (None, "") and str(v).strip())
        nom = " ".join(str(ref["nom"]).split()) if ref.get("nom") else None
        if not ids:
            if not nom:
                raise _Ecarte("sans_identite")
            # Sans identifiant, l'entité n'existe que dans la portée de cette source.
            ids = [(f"local:{self.m['id']}", normaliser(nom))]
        cle = (tuple(ids), ref["type"], bool(nom))
        if cle in self.cache:
            return self.cache[cle]
        if ref["type"] == "menages":
            try:
                if float(ref.get("effectif") or 0) < SEUIL_MENAGES:
                    raise _Ecarte("menages_identifiables")
            except ValueError:
                raise _Ecarte("menages_identifiables") from None
        if ref["type"] == "personne":
            if not self.m.get("donnees_personnelles"):
                raise _Ecarte("personne_non_autorisee")
            if any(cle_opposition(self.base, *i) in self.oppositions for i in ids):
                raise _Ecarte("opposition")
        connus = {}
        for s, v in ids:
            if l := self.base.un("SELECT entite FROM identifiants WHERE schema=? AND valeur=?", s, v):
                connus[(s, v)] = l["entite"]
        trouvees = sorted(set(connus.values()))
        if not trouvees:
            if not creer:
                raise _Ecarte("entite_inconnue")
            affiche = nom or ids[0][1]
            trouvees = [self.base.inserer("entites", type=ref["type"], nom=affiche,
                                          norme=normaliser(affiche), provisoire=int(not nom))]
        for s, v in ids:
            if (s, v) not in connus:
                self.base.inserer("identifiants", entite=trouvees[0], schema=s, valeur=v)
        if len(trouvees) > 1:
            deja = self.base.liens_courants()
            for autre in trouvees[1:]:
                # Un lien déjà tranché (même révoqué par une personne) n'est pas refait.
                if tuple(sorted((trouvees[0], autre))) not in deja:
                    self.base.inserer("liens_identite", a=trouvees[0], b=autre, statut="confirme",
                                      motif=f"identifiants réunis par {self.m['id']}", par="atlas")
        self.cache[cle] = trouvees[0]
        return trouvees[0]


def extraire(base, m, document, contenu):
    """À appeler dans un lot. Renvoie le décompte, y compris de ce qui est écarté."""
    ex = obtenir("extracteur", m.get("extracteur", "tabulaire"))
    bilan, ecartes, resoudre, vues = {"affirmations": 0}, {}, _Resolveur(base, m), set()
    faits = list(ex(m, contenu))
    creer = not m.get("entites", {}).get("seulement_connues")
    perso = (m.get("donnees_personnelles") or {}).get("predicats", [])
    texte = contenu.decode("utf-8", "replace") if ex.ia else None
    # Les sujets d'abord, pour que les objets cités par identifiant trouvent leur nom.
    for f in [f for f in faits if not f["predicat"]] + [f for f in faits if f["predicat"]]:
        try:
            e = resoudre(f["sujet"], creer)
            p = f["predicat"]
            if not p:
                if not f["sujet"].get("nom"):
                    continue
                p, f = "nom", {**f, "valeur": f["sujet"]["nom"]}
            elif p not in PREDICATS:
                raise _Ecarte("predicat_inconnu")
            touche_personne = "personne" in (f["sujet"]["type"], (f.get("objet") or {}).get("type"))
            if touche_personne and p != "nom" and p not in perso:
                raise _Ecarte("personne_non_autorisee")
            if ex.ia and not (f.get("citation") and f["citation"] in texte):
                raise _Ecarte("citation_introuvable")  # une IA doit montrer le passage exact
            if (PREDICATS[p]["type"] == "entite") != bool(f.get("objet")):
                raise _Ecarte("valeur_invalide")
            if f.get("objet"):
                valeur, objet = None, resoudre(f["objet"])
                norme = objet
            else:
                try:
                    (valeur, norme), objet = typer(p, f["valeur"]), None
                except (ValueError, TypeError):
                    raise _Ecarte("valeur_invalide") from None
            periode = f.get("periode", "")
            if (e, p, periode, norme) in vues:
                continue
            vues.add((e, p, periode, norme))
            base.inserer("affirmations", entite=e, predicat=p, norme=norme, objet=objet, periode=periode,
                         valeur=None if objet else json.dumps(valeur, ensure_ascii=False),
                         source=m["id"], document=document, repere=f["repere"], citation=f.get("citation"),
                         methode=f"{ex.nom}/{ex.version}", par_ia=int(ex.ia))
            bilan["affirmations"] += 1
        except _Ecarte as x:
            ecartes[str(x)] = ecartes.get(str(x), 0) + 1
    return {**bilan, "ecartes": ecartes}


# ---------- identité : décisions humaines ----------
def lier(base, a, b, par, motif, statut="confirme"):
    for x in (a, b):
        if base.objet(x)[0] != "entites":
            raise Refus(f"{x} n'est pas une entité")
    if a == b or not motif:
        raise Refus("deux entités distinctes et un motif sont nécessaires")
    if statut == "revoque" and base.liens_courants().get(tuple(sorted((a, b)))) != "confirme":
        raise Refus("aucun lien direct entre ces deux entités")
    with base.lot(par, f"identite.{statut}", a=a, b=b):
        base.inserer("liens_identite", a=a, b=b, statut=statut, motif=motif, par=par)


# ---------- effacement ----------
def oublier(base, entite, par, motif):
    """Droit à l'effacement d'une personne : contenus, documents bruts et réimport."""
    base.canon(entite)
    if base.objet(entite)[1]["type"] != "personne":
        raise Refus("l'effacement ne concerne que les personnes")
    if not motif:
        raise Refus("un motif est nécessaire")
    ids = base.alias(entite)
    trous = ",".join("?" * len(ids))
    cibles, blobs = [("entites", i) for i in ids], []
    aff = base.lire(f"SELECT id, document FROM affirmations WHERE efface=0 AND (entite IN ({trous}) "
                    f"OR objet IN ({trous}))", *ids, *ids)
    cibles += [("affirmations", a["id"]) for a in aff]
    cibles += [("connaissances", k["id"]) for k in base.lire(
        f"SELECT id FROM connaissances WHERE efface=0 AND (entite IN ({trous}) OR objet IN ({trous}) "
        f"OR {' OR '.join(['instr(dissidence, ?)'] * len(ids))})", *ids, *ids, *ids)]
    for h in base.lire("SELECT id, test, preuves FROM hypotheses WHERE efface=0"):
        if any(i in h["test"] + h["preuves"] for i in ids):
            cibles.append(("hypotheses", h["id"]))
            cibles += [("evaluations", v["id"]) for v in
                       base.lire("SELECT id FROM evaluations WHERE efface=0 AND hypothese=?", h["id"])]
    # Un même contenu brut peut être rattaché à plusieurs lignes de documents.
    for empreinte in {base.un("SELECT sha256 FROM documents WHERE id=?", a["document"])[0] for a in aff}:
        cibles += [("documents", d["id"]) for d in
                   base.lire("SELECT id FROM documents WHERE sha256=? AND efface=0", empreinte)]
        blobs.append(empreinte)
    idents = base.lire(f"SELECT * FROM identifiants WHERE efface=0 AND entite IN ({trous})", *ids)
    cibles += [("identifiants", i["id"]) for i in idents]
    cibles += [("liens_identite", l["id"]) for l in base.lire(
        f"SELECT id FROM liens_identite WHERE efface=0 AND (a IN ({trous}) OR b IN ({trous}))", *ids, *ids)]
    with base.lot(par, "personne.effacement", lignes_effacees=len(cibles)):
        base.inserer("effacements", lignes=[i for _, i in cibles], motif=motif, par=par,
                     oppositions=[cle_opposition(base, i["schema"], i["valeur"]) for i in idents])
        for table, i in cibles:
            base.effacer(table, i)
    for empreinte in blobs:
        base.chemin_blob(empreinte).unlink(missing_ok=True)
    base.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    a_revoir = [d["id"] for d in base.lire("SELECT * FROM decisions")
                if any(i in d["fondements"] + (d["attendu"] or "") for _, i in cibles)]
    return {"lignes": len(cibles), "documents_bruts": len(blobs), "decisions_a_relire": a_revoir}


def purger(base, par):
    """Efface les personnes dont la durée de conservation est dépassée."""
    from datetime import datetime, timedelta
    ici, expirees = datetime.fromisoformat(maintenant()), []
    for e in base.lire("SELECT id FROM entites WHERE type='personne' AND efface=0"):
        fin = None
        for a in base.lire("SELECT DISTINCT d.acquis_le, s.manifeste FROM affirmations a "
                           "JOIN documents d ON d.id=a.document "
                           "JOIN sources s ON s.n=(SELECT max(n) FROM sources WHERE source=a.source) "
                           "WHERE a.efface=0 AND (a.entite=? OR a.objet=?)", e["id"], e["id"]):
            dp = json.loads(a["manifeste"]).get("donnees_personnelles") or {}
            limite = datetime.fromisoformat(a["acquis_le"]) + timedelta(days=float(dp.get("conservation_jours", 0)))
            fin = max(fin or limite, limite)
        if fin is None or fin <= ici:
            expirees.append(e["id"])
    for e in expirees:
        if not base.objet(e)[1]["efface"]:
            oublier(base, e, par, "durée de conservation dépassée")
    return len(expirees)
