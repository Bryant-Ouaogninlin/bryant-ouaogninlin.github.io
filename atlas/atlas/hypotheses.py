"""Hypothèses, décisions et résultats.

Une hypothèse est un énoncé assorti d'un test que la base peut évaluer. Elle peut
être corroborée, jamais « prouvée », et ne devient pas une connaissance. Une
décision est prise par une personne ; un résultat est ce qu'on observe ensuite.
"""

import json
import operator

from . import Refus
from .base import canonique
from .catalogue import PREDICATS, VOCABULAIRE
from .consolidation import etat
from .greffons import REGISTRE, greffon

OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt,
       "=": operator.eq, "!=": operator.ne}
# forme de test -> champs obligatoires
TESTS = {"valeur": ("entite", "predicat", "op", "valeur"), "nombre_max": ("entite", "predicat", "valeur"),
         "lien": ("entite", "predicat", "objet"), "coupure": ("predicat", "a", "b", "sans"),
         "meme_entite": ("a", "b")}


def verifier_test(base, t):
    if not isinstance(t, dict) or t.get("type") not in TESTS:
        raise Refus(f"test exigé, de forme {', '.join(TESTS)} : sans test, ce n'est pas une hypothèse")
    if manque := [c for c in TESTS[t["type"]] if t.get(c) in (None, "")]:
        raise Refus(f"test incomplet : {', '.join(manque)}")
    if "predicat" in t:
        if t["predicat"] not in PREDICATS:
            raise Refus(f"prédicat inconnu : {t['predicat']}")
        relation = PREDICATS[t["predicat"]]["type"] == "entite"
        if (t["type"] in ("lien", "coupure") and not relation) or (t["type"] == "valeur" and relation):
            raise Refus(f"« {t['predicat']} » ne convient pas à un test « {t['type']} »")
    if t["type"] == "valeur":
        if t["op"] not in OPS:
            raise Refus(f"opérateur inconnu : {t['op']}")
        nombre = PREDICATS[t["predicat"]]["type"] == "nombre"
        if nombre and (isinstance(t["valeur"], bool) or not isinstance(t["valeur"], (int, float))):
            raise Refus("ce prédicat attend un nombre")
        if not nombre and t["op"] not in ("=", "!="):
            raise Refus("seuls = et != conviennent à un texte")
    if t["type"] == "nombre_max" and not isinstance(t["valeur"], int):
        raise Refus("« valeur » doit être un entier")
    for c in ("entite", "objet", "a", "b", "sans"):
        if t.get(c) and base.objet(t[c])[0] != "entites":
            raise Refus(f"{t[c]} n'est pas une entité")


def graphe(faits, predicat):
    g = {}
    for f in faits:
        if f["predicat"] == predicat and f["objet"] and f["objet"] != f["entite"]:
            g.setdefault(f["entite"], set()).add(f["objet"])
            g.setdefault(f["objet"], set()).add(f["entite"])
    return g


def _relies(g, a, b, sans):
    vus, pile = {a, sans}, [a]
    while pile:
        for v in g.get(pile.pop(), ()):
            if v == b:
                return True
            if v not in vus:
                vus.add(v)
                pile.append(v)
    return False


def juger(base, t, faits, preuves=()):
    """(verdict, explication, faits utilisés). Seules les connaissances établies comptent."""
    def pertinents(statut):
        e = base.canon(t["entite"])
        return [f for f in faits if f["entite"] == e and f["predicat"] == t["predicat"] and f["statut"] == statut
                and (t["type"] != "valeur" or f["periode"] == t.get("periode", ""))]
    if t["type"] == "meme_entite":
        a, b = base.canon(t["a"]), base.canon(t["b"])
        if a == b:
            return "corroboree", "rapprochement confirmé", []
        ids = [{i["schema"]: i["valeur"] for x in base.alias(e) for i in
                base.lire("SELECT * FROM identifiants WHERE entite=? AND efface=0", x)
                if not i["schema"].startswith("local:")} for e in (a, b)]
        conflit = [s for s in ids[0] if s in ids[1] and ids[0][s] != ids[1][s]]
        if set(conflit) & set(VOCABULAIRE["identifiants_uniques"]):
            return "refutee", f"identifiants différents : {', '.join(conflit)}", []
        if conflit:  # codes d'usage variable (ex. Kosovo : UNK ou XKX) : un écart ne prouve rien
            return "indeterminee", f"codes différents, à trancher par une personne : {', '.join(conflit)}", []
        return "indeterminee", "aucun identifiant commun", []
    if t["type"] == "coupure":
        g = graphe([f for f in faits if f["statut"] == "etablie"], t["predicat"])
        if _relies(g, base.canon(t["a"]), base.canon(t["b"]), base.canon(t["sans"])):
            return "refutee", "un autre chemin est établi", []
        return "indeterminee", "aucun autre chemin connu ; ne pas en connaître n'est pas prouver qu'il n'existe pas", []
    ok = pertinents("etablie")
    if t["type"] == "nombre_max":
        if len(ok) > t["valeur"]:
            return "refutee", f"{len(ok)} valeurs établies", [f["cle"] for f in ok]
        return "indeterminee", "limite non dépassée ; d'autres valeurs peuvent rester inconnues", [f["cle"] for f in ok]
    if t["type"] == "lien":
        trouve = [f for f in ok if f["objet"] == base.canon(t["objet"])]
        if not trouve:
            return "indeterminee", "relation non établie à ce jour", []
        verdict, f = True, trouve[0]
    elif not ok:
        motif = "valeur contestée" if pertinents("contestee") else "pas encore de connaissance établie"
        return "indeterminee", motif, []
    else:
        f = ok[0]
        cible = t["valeur"]
        valeur = f["valeur"]
        if PREDICATS[t["predicat"]]["type"] != "nombre":
            from .extraction import typer
            valeur, cible = typer(t["predicat"], valeur)[1], typer(t["predicat"], cible)[1]
        verdict = OPS[t["op"]](valeur, cible)
    detail = f"valeur établie : {base.nom(f['objet']) if f['objet'] else f['valeur']}"
    # Un fait dont est née l'hypothèse ne peut pas la confirmer.
    if verdict and set(f["justification"]) <= set(preuves):
        return "indeterminee", "circulaire : l'hypothèse provient de ces mêmes données", [f["cle"]]
    return ("corroboree" if verdict else "refutee"), detail, [f["cle"]]


def proposer(base, enonce, test, auteur, mecanisme=None, preuves=()):
    """Enregistre une hypothèse (dans un lot). Renvoie None si son test existe déjà."""
    verifier_test(base, test)
    if not enonce:
        raise Refus("énoncé manquant")
    if base.un("SELECT 1 FROM hypotheses WHERE test=? AND efface=0", canonique(test)):
        return None
    return base.inserer("hypotheses", enonce=enonce, mecanisme=mecanisme, test=test,
                        preuves=sorted(preuves), auteur=auteur)


def evaluer(base, acteur):
    """Réévalue tout ; n'enregistre que les verdicts qui changent."""
    faits, bilan, nouveaux = etat(base, information=False), {}, []
    index = {}
    for f in faits:
        index.setdefault((f["entite"], f["predicat"]), []).append(f)
    derniers = {v["hypothese"]: (v["verdict"], v["detail"]) for v in base.lire("SELECT * FROM evaluations ORDER BY n")}
    for h in base.lire("SELECT * FROM hypotheses WHERE efface=0"):
        t = json.loads(h["test"])
        utiles = index.get((base.canon(t["entite"]), t["predicat"]), []) if "entite" in t else faits
        verdict, detail, utilises = juger(base, t, utiles, json.loads(h["preuves"]))
        bilan[verdict] = bilan.get(verdict, 0) + 1
        if derniers.get(h["id"]) != (verdict, detail):
            nouveaux.append(dict(hypothese=h["id"], verdict=verdict, detail=detail, faits=utilises))
    if nouveaux:
        with base.lot(acteur, "evaluation", **bilan):
            for v in nouveaux:
                base.inserer("evaluations", **v)
    return {**bilan, "changements": len(nouveaux)}


# ---------- analyseurs ----------
@greffon("analyseur", "dependance_unique")
def _dependance(base, faits):
    """Une seule voie connue pour une relation vitale : fournisseur, frontière terrestre..."""
    par = {}
    for f in faits:
        if PREDICATS[f["predicat"]].get("dependance") and f["statut"] != "contestee":
            par.setdefault((f["entite"], f["predicat"]), []).append(f)
    for (e, p), fs in par.items():
        if len(fs) == 1:
            yield {"enonce": f"{base.nom(e)} dépend d'un seul lien « {PREDICATS[p]['libelle']} » : {base.nom(fs[0]['objet'])}",
                   "mecanisme": "dépendance unique : aucune autre voie connue si ce lien se rompt",
                   "test": {"type": "nombre_max", "entite": e, "predicat": p, "valeur": 1},
                   "preuves": fs[0]["justification"]}


def _articulations(g):
    """Points d'articulation (Tarjan, itératif) -> [(nœud, voisin isolé)]."""
    rang, bas, resultat = {}, {}, {}
    for depart in sorted(g):
        if depart in rang:
            continue
        rang[depart] = bas[depart] = len(rang)
        enfants, pile = [], [(depart, None, iter(sorted(g[depart])))]
        while pile:
            n, pere, it = pile[-1]
            for v in it:
                if v not in rang:
                    rang[v] = bas[v] = len(rang)
                    pile.append((v, n, iter(sorted(g[v]))))
                    break
                if v != pere:
                    bas[n] = min(bas[n], rang[v])
            else:
                pile.pop()
                if pere is not None:
                    bas[pere] = min(bas[pere], bas[n])
                    if pere == depart:
                        enfants.append(n)
                    elif bas[n] >= rang[pere]:
                        resultat.setdefault(pere, n)
        if len(enfants) > 1:
            resultat[depart] = enfants[0]
    return sorted(resultat.items())


@greffon("analyseur", "point_de_passage")
def _passage(base, faits):
    """Une entité dont le retrait coupe un réseau en morceaux."""
    for p, d in PREDICATS.items():
        if not d.get("reseau"):
            continue
        fs = [f for f in faits if f["predicat"] == p and f["statut"] != "contestee"]
        g = graphe(fs, p)
        for n, isole in _articulations(g):
            autre = next((v for v in sorted(g[n]) if v != isole and not _relies(g, isole, v, n)), None)
            if autre:
                yield {"enonce": f"Sans {base.nom(n)}, {base.nom(isole)} et {base.nom(autre)} "
                                 f"ne sont plus reliés par « {d['libelle']} »",
                       "mecanisme": "point de passage obligé : sa défaillance fragmente le réseau",
                       "test": {"type": "coupure", "predicat": p, "a": isole, "b": autre, "sans": n},
                       "preuves": [a for f in fs if n in (f["entite"], f["objet"]) for a in f["justification"]]}


@greffon("analyseur", "tendance")
def _tendance(base, faits):
    """Prévision simple et réfutable, énoncée avec sa fréquence passée."""
    series = {}
    for f in faits:
        if PREDICATS[f["predicat"]]["type"] == "nombre" and f["periode"].isdigit() and f["statut"] != "contestee":
            series.setdefault((f["entite"], f["predicat"]), {})[int(f["periode"])] = f
    for (e, p), s in series.items():
        annees = sorted(s)
        paires = [(a, b) for a, b in zip(annees, annees[1:]) if b == a + 1]
        if len(paires) < 10:
            continue
        hausses = sum(s[b]["valeur"] > s[a]["valeur"] for a, b in paires)
        if hausses / len(paires) < 0.8:
            continue
        fin = annees[-1]
        yield {"enonce": f"{base.nom(e)} : « {PREDICATS[p]['libelle']} » en {fin + 1} dépassera sa valeur de {fin}",
               "mecanisme": f"persistance : en hausse {hausses} années sur {len(paires)} observées",
               "test": {"type": "valeur", "entite": e, "predicat": p, "periode": str(fin + 1),
                        "op": ">", "valeur": s[fin]["valeur"]},
               "preuves": [i for f in s.values() for i in f["justification"]]}


@greffon("analyseur", "homonymes")
def _homonymes(base, faits):
    """Même nom, même type, sources différentes : peut-être la même entité. À une personne de trancher."""
    noms = {}
    for e in base.lire("SELECT id, type, norme FROM entites WHERE efface=0 AND type!='personne'"):
        noms.setdefault((e["type"], e["norme"]), set()).add(base.canon(e["id"]))
    for (_, _), ids in noms.items():
        a, *autres = sorted(ids)
        for b in autres:
            yield {"enonce": f"{base.nom(a)} ({a}) et {base.nom(b)} ({b}) désignent la même entité",
                   "mecanisme": "homonymie", "test": {"type": "meme_entite", "a": a, "b": b}, "preuves": []}


def analyser(base, acteur, noms=None):
    """Lance les analyseurs, y compris sur l'information non établie : une hypothèse sert à cela."""
    faits, bilan = etat(base), {}
    choix = noms or list(REGISTRE["analyseur"])
    with base.lot(acteur, "analyse", analyseurs=choix) as detail:
        for nom in choix:
            if nom not in REGISTRE["analyseur"]:
                raise Refus(f"analyseur inconnu : {nom}")
            f = REGISTRE["analyseur"][nom]
            bilan[nom] = sum(proposer(base, auteur=f"{nom}/{f.version}", **h) is not None for h in f(base, faits))
        detail["nouvelles"] = bilan
    return bilan


# ---------- décisions et résultats ----------
def decider(base, enonce, par, fondements, attendu=None, alternatives=None):
    """Enregistre la décision d'une personne et signale ce que valent ses fondements."""
    if not enonce or not par or not fondements:
        raise Refus("une décision exige un énoncé, une personne et au moins un fondement")
    if attendu:
        verifier_test(base, attendu)
    alertes = []
    for f in fondements:
        table, l = base.objet(f)
        if table == "connaissances":
            der = base.un("SELECT id, statut FROM connaissances WHERE cle=? ORDER BY n DESC LIMIT 1", l["cle"])
            if der is None or der["id"] != f or der["statut"] != "etablie":
                alertes.append(f"{f} : connaissance {'périmée' if der is None or der['id'] != f else der['statut']}")
        elif table == "hypotheses":
            v = base.un("SELECT verdict FROM evaluations WHERE hypothese=? ORDER BY n DESC LIMIT 1", f)
            alertes.append(f"{f} : hypothèse ({v['verdict'] if v else 'non évaluée'}), pas une connaissance")
        elif table == "affirmations":
            alertes.append(f"{f} : simple information d'une source")
        else:
            raise Refus(f"{f} : un fondement est une connaissance (K), une hypothèse (H) ou une affirmation (A)")
    with base.lot(par, "decision"):
        id_ = base.inserer("decisions", enonce=enonce, par=par, fondements=fondements,
                           attendu=canonique(attendu) if attendu else None, alternatives=alternatives)
    return id_, alertes


def constater(base, decision, constat, par):
    """Enregistre un résultat et le compare à ce qui était attendu."""
    table, d = base.objet(decision)
    if table != "decisions" or not constat or not par:
        raise Refus("un résultat se rattache à une décision, avec un constat et une personne")
    verdict, detail, faits = "non_mesurable", "aucun résultat attendu n'avait été fixé", []
    if d["attendu"]:
        v, detail, faits = juger(base, json.loads(d["attendu"]), etat(base, information=False))
        verdict = {"corroboree": "atteint", "refutee": "non_atteint"}.get(v, "indetermine")
    with base.lot(par, "resultat"):
        id_ = base.inserer("resultats", decision=decision, constat=constat, par=par,
                           verdict=verdict, detail=detail, faits=faits)
    return id_, verdict, detail
