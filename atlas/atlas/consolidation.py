"""Consolidation : d'affirmations (information) vers des connaissances.

Règles, appliquées à chaque triplet entité / prédicat / période :
  autorité       une source faisant autorité sur ce prédicat l'énonce ;
  corroboration  au moins deux ORIGINES indépendantes concordent, aucune ne contredit.
Sinon : « contestée » si les valeurs divergent, « information » s'il n'y a qu'une
origine. Deux copies d'une même origine comptent pour une. Une lecture faite par
une IA n'établit jamais rien seule.
"""

import json

from .base import canonique
from .catalogue import PREDICATS, sources


def _classes(predicat, affirmations):
    """Regroupe les affirmations dont les valeurs s'accordent."""
    tol = PREDICATS[predicat].get("tolerance", 0)
    if PREDICATS[predicat]["type"] != "nombre":
        groupes = {}
        for a in affirmations:
            groupes.setdefault(a["norme"], []).append(a)
        return list(groupes.values())
    classes = []
    for a in sorted(affirmations, key=lambda a: float(a["norme"])):
        v = float(a["norme"])
        if classes and abs(v - float(classes[-1][0]["norme"])) <= tol * abs(v):
            classes[-1].append(a)
        else:
            classes.append([a])
    return classes


def etat(base, entite=None, information=True):
    """État de tous les faits. Chaque fait dit son statut, sa règle et ses justifications."""
    srcs = {i: (m, statut) for i, m, _, statut in sources(base)}
    sql, args = "SELECT * FROM affirmations WHERE efface=0", []
    if entite:
        alias = base.alias(entite)
        sql += f" AND entite IN ({','.join('?' * len(alias))})"
        args = alias
    groupes = {}
    for a in base.db.execute(sql + " ORDER BY n", args):
        m, statut = srcs[a["source"]]
        if statut == "refusee" or a["predicat"] not in PREDICATS:
            continue  # une source retirée cesse aussitôt de fonder quoi que ce soit
        a = dict(a)
        if a["objet"]:
            a["objet"] = a["norme"] = base.canon(a["objet"])
        g = groupes.setdefault((base.canon(a["entite"]), a["predicat"], a["periode"]), {})
        # La publication la plus récente d'une source remplace ses précédentes.
        cle = (a["source"], a["par_ia"])
        if cle not in g or g[cle][0]["lot"] < a["lot"]:
            g[cle] = []
        g[cle].append(a)
    faits = []
    for (e, p, periode), g in groupes.items():
        classes = _classes(p, [a for liste in g.values() for a in liste])
        multiple = PREDICATS[p].get("multiple")
        qualifiees = []
        for c in classes:
            humaines = [a for a in c if not a["par_ia"]]
            qualifiees.append({
                "affirmations": c, "origines": sorted({srcs[a["source"]][0]["origine"] for a in c}),
                "autorite": [a for a in humaines if p in srcs[a["source"]][0].get("autorite_sur", [])],
                "lue": bool(humaines)})
        autorites = [q for q in qualifiees if q["autorite"]]
        for q in qualifiees:
            autres = [] if multiple else [x for x in qualifiees if x is not q]
            if q["autorite"] and (multiple or len(autorites) == 1):
                statut, regle = "etablie", "autorite"
            elif not autres and q["lue"] and len(q["origines"]) >= 2:
                statut, regle = "etablie", "corroboration"
            elif not autres:
                statut, regle = "information", "origine_unique" if q["lue"] else "lecture_ia_seule"
            elif len(autorites) == 1:
                continue  # figure comme dissidence du fait établi par autorité
            else:
                statut, regle = "contestee", "divergence"
            if statut == "information" and not information:
                continue
            a = (q["autorite"] or [a for a in q["affirmations"] if not a["par_ia"]] or q["affirmations"])[0]
            faits.append({
                "cle": "|".join([e, p, periode] + ([a["norme"]] if multiple or statut == "contestee" else [])),
                "entite": e, "predicat": p, "periode": periode, "objet": a["objet"],
                "valeur": json.loads(a["valeur"]) if a["valeur"] else None, "statut": statut, "regle": regle,
                "origines": q["origines"], "justification": sorted(x["id"] for x in q["affirmations"]),
                "dissidence": [{"valeur": json.loads(x["valeur"]) if x["valeur"] else None, "objet": x["objet"],
                                "affirmation": x["id"]} for y in autres for x in y["affirmations"]]})
    return faits


def courantes(base):
    """Dernière version de chaque connaissance, retirées comprises."""
    return {k["cle"]: k for k in base.db.execute(
        "SELECT * FROM connaissances WHERE efface=0 AND n IN "
        "(SELECT max(n) FROM connaissances WHERE efface=0 GROUP BY cle)")}


def consolider(base, acteur):
    """Enregistre uniquement ce qui a changé ; l'historique des versions est conservé."""
    voulu = {f["cle"]: f for f in etat(base, information=False)}
    avant = courantes(base)
    bilan = {"etablie": 0, "contestee": 0, "retiree": 0}

    def signature(x):
        return tuple(canonique(v) if isinstance(v, (dict, list)) else v for v in
                     (x["statut"], x["regle"], x["valeur"], x["objet"], x["justification"], x["dissidence"]))
    a_ecrire = []
    for cle, f in voulu.items():
        f = {**{k: f[k] for k in ("cle", "entite", "predicat", "periode", "objet", "statut", "regle",
                                  "justification", "dissidence")},
             "valeur": None if f["objet"] else json.dumps(f["valeur"], ensure_ascii=False)}
        if cle not in avant or signature(f) != signature(avant[cle]):
            a_ecrire.append(f)
    for cle, k in avant.items():
        if cle not in voulu and k["statut"] != "retiree":
            a_ecrire.append({**{c: k[c] for c in ("cle", "entite", "predicat", "periode", "valeur", "objet",
                                                  "justification", "dissidence")},
                             "statut": "retiree", "regle": "plus_soutenue"})
    if a_ecrire:
        with base.lot(acteur, "consolidation") as detail:
            for f in a_ecrire:
                base.inserer("connaissances", **f)
                bilan[f["statut"]] += 1
            detail.update(bilan)
    return bilan
