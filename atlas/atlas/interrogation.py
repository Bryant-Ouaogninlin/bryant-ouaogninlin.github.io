"""Interrogation : recherche, fiche, provenance, système autour d'une entité, lacunes."""

import json

from . import Refus
from .base import TABLES, normaliser
from .catalogue import PREDICATS, TYPES, LICENCES, sources
from .consolidation import courantes, etat

NATURES = {"affirmations": "information", "documents": "information", "connaissances": "connaissance",
           "hypotheses": "hypothese", "decisions": "decision", "resultats": "resultat"}


def chercher(base, texte, limite=20):
    motif = "%" + normaliser(texte).replace("%", "").replace("_", "") + "%"
    vus = {}
    for l in base.lire("""SELECT entite FROM identifiants WHERE valeur=? AND efface=0
            UNION ALL SELECT * FROM (SELECT id FROM entites WHERE norme LIKE ? AND efface=0 ORDER BY length(norme) LIMIT 500)
            UNION ALL SELECT * FROM (SELECT entite FROM affirmations WHERE predicat='nom' AND norme LIKE ? AND efface=0
                                     ORDER BY length(norme) LIMIT 500)""", texte.strip(), motif, motif):
        r = base.canon(l[0])
        if r not in vus:
            vus[r] = {"id": r, "nom": base.nom(r), "type": base.objet(r)[1]["type"]}
        if len(vus) >= limite:
            break
    return list(vus.values())


def trouver(base, ref):
    """Accepte un identifiant interne, « schéma:valeur » ou un nom sans ambiguïté."""
    if base.un("SELECT 1 FROM entites WHERE id=?", ref):
        return base.canon(ref)
    schema, _, valeur = ref.partition(":")
    if l := base.un("SELECT entite FROM identifiants WHERE schema=? AND valeur=? AND efface=0", schema, valeur):
        return base.canon(l["entite"])
    res = chercher(base, ref, 50)
    exacts = {base.canon(l[0]) for l in base.lire(
        "SELECT entite FROM affirmations WHERE predicat='nom' AND norme=? AND efface=0", normaliser(ref))}
    choix = [r for r in res if r["id"] in exacts] or res
    if len(choix) != 1:
        raise Refus(f"« {ref} » : " + ("introuvable" if not choix else "ambigu : " + ", ".join(
            f"{c['nom']} ({c['id']})" for c in choix[:8])))
    return choix[0]["id"]


def _lisible(base, f, conn):
    k = conn.get(f["cle"])
    return {"predicat": f["predicat"], "libelle": PREDICATS[f["predicat"]]["libelle"],
            "unite": PREDICATS[f["predicat"]].get("unite"), "periode": f["periode"], "statut": f["statut"],
            "valeur": base.nom(f["objet"]) if f["objet"] else f["valeur"], "objet": f["objet"], "regle": f["regle"],
            "origines": f["origines"], "ref": k["id"] if k and k["statut"] == f["statut"] else f["justification"][0],
            "dissidence": [base.nom(d["objet"]) if d["objet"] else d["valeur"] for d in f["dissidence"]]}


def lacunes(base, type_, presents):
    """Ce qu'on devrait savoir et qu'on ignore, avec les sources capables d'y répondre."""
    res = []
    for p in TYPES[type_].get("attendus", []):
        if p not in presents:
            res.append({"predicat": p, "libelle": PREDICATS[p]["libelle"], "sources": [
                {"id": i, "statut": st} for i, m, _, st in sources(base) if st != "refusee"
                and m.get("entites", {}).get("type") == type_
                and any(a["predicat"] == p for a in m.get("affirmations", []))]})
    return res


def fiche(base, entite, historique=False):
    e = base.canon(entite)
    type_ = base.objet(e)[1]["type"]
    faits = etat(base, e)
    if not historique:  # une série : seulement la dernière période
        fin = {}
        for f in faits:
            fin[f["predicat"]] = max(fin.get(f["predicat"], ""), f["periode"])
        faits = [f for f in faits if f["periode"] == fin[f["predicat"]]]
    alias = base.alias(e)
    trous = ",".join("?" * len(alias))
    conn = {k["cle"]: k for k in base.lire(
        f"SELECT * FROM connaissances WHERE efface=0 AND entite IN ({trous}) ORDER BY n", *alias)}
    entrants = {(a["predicat"], base.canon(a["entite"])) for a in base.lire(
        f"SELECT DISTINCT predicat, entite FROM affirmations WHERE efface=0 AND objet IN ({trous})", *alias)
        if not PREDICATS.get(a["predicat"], {}).get("symetrique")}
    hyps = [h for h in hypotheses(base) if any(x in h["test"].values() for x in alias)]
    return {"id": e, "nom": base.nom(e), "type": type_, "alias": alias,
            "identifiants": [f"{i['schema']}:{i['valeur']}" for i in base.lire(
                f"SELECT * FROM identifiants WHERE efface=0 AND entite IN ({trous})", *alias)],
            "faits": sorted((_lisible(base, f, conn) for f in faits),
                            key=lambda f: (f["predicat"], f["periode"], str(f["valeur"]))),
            "relations_entrantes": [{"predicat": p, "libelle": PREDICATS[p]["libelle"], "de": x, "nom": base.nom(x)}
                                    for p, x in sorted(entrants)],
            "hypotheses": hyps, "lacunes": lacunes(base, type_, {f["predicat"] for f in faits})}


def hypotheses(base, verdict=None):
    der = {v["hypothese"]: v for v in base.lire("SELECT * FROM evaluations WHERE efface=0 ORDER BY n")}
    res = []
    for h in base.lire("SELECT * FROM hypotheses WHERE efface=0 ORDER BY n"):
        v = der.get(h["id"])
        r = {"id": h["id"], "enonce": h["enonce"], "mecanisme": h["mecanisme"], "auteur": h["auteur"],
             "test": json.loads(h["test"]), "verdict": v["verdict"] if v else "non_evaluee",
             "detail": v["detail"] if v else None}
        if verdict in (None, r["verdict"]):
            res.append(r)
    return res


def pourquoi(base, id_, _vus=None):
    """Remonte d'un objet jusqu'aux documents bruts et à leurs conditions d'utilisation."""
    vus = _vus if _vus is not None else set()
    table, l = base.objet(id_)
    r = {"id": id_, "nature": NATURES.get(table, table), "enregistre_au_journal": l["lot"]}
    if l["efface"]:
        return {**r, "efface": True}
    r.update({c: l[c] for c in TABLES[table][1] if l[c] not in (None, "")})
    for c in ("valeur", "justification", "dissidence", "fondements", "test", "preuves", "faits", "attendu"):
        if isinstance(r.get(c), str) and table != "identifiants":
            r[c] = json.loads(r[c])
    for c in ("entite", "objet"):
        if c in r:
            r[c + "_nom"] = base.nom(r[c])
    if id_ in vus:
        return r
    vus.add(id_)
    suite = []
    if table == "affirmations":
        suite = [l["document"]]
    elif table == "documents":
        s = base.lire("SELECT manifeste FROM sources WHERE source=? ORDER BY n", l["source"])
        from .base import sha
        m = next(json.loads(x[0]) for x in s if sha(x[0])[:12] == l["version"])
        lic = m["licence"]
        r["source_detail"] = {"nom": m["nom"], "origine": m["origine"], "licence": lic,
                              "conditions": LICENCES.get(lic["id"])}
    elif table == "connaissances":
        suite = r["justification"] + [d["affirmation"] for d in r["dissidence"]]
    elif table == "hypotheses":
        suite = r.pop("preuves")
        r["evaluations"] = [{k: v[k] for k in ("verdict", "detail")} for v in base.lire(
            "SELECT * FROM evaluations WHERE hypothese=? AND efface=0 ORDER BY n", id_)]
        r["nombre_de_preuves"] = len(suite)
    elif table == "decisions":
        suite = r["fondements"]
        r["resultats"] = [dict(id=x["id"], constat=x["constat"], verdict=x["verdict"], detail=x["detail"])
                          for x in base.lire("SELECT * FROM resultats WHERE decision=?", id_)]
    elif table == "resultats":
        suite = [l["decision"]]
    if suite:
        r["repose_sur"] = [pourquoi(base, s, vus) for s in suite[:20]]
        if len(suite) > 20:
            r["non_affiches"] = len(suite) - 20
    return r


def systeme(base, entite, profondeur=1):
    """Réseau de relations autour d'une entité et chaîne de contrôle."""
    if not 1 <= profondeur <= 4:
        raise Refus("profondeur entre 1 et 4")
    e, voisins, sortants = base.canon(entite), {}, {}
    for f in etat(base):
        if f["objet"]:
            sortants.setdefault(f["entite"], []).append(f)
            voisins.setdefault(f["entite"], []).append(f)
            voisins.setdefault(f["objet"], []).append(f)
    niveau, liens = {e: 0}, {}
    front = [e]
    for d in range(1, profondeur + 1):
        suivant = []
        for x in front:
            for f in voisins.get(x, []):
                liens[f["cle"]] = f
                for y in (f["entite"], f["objet"]):
                    if y not in niveau:
                        niveau[y] = d
                        suivant.append(y)
        front = suivant
    chaine, x = [e], e
    while True:
        p = [f["objet"] for f in sortants.get(x, []) if f["predicat"] == "controle_par" and f["statut"] != "contestee"]
        if len(p) != 1:
            break
        x = p[0]
        chaine.append(x)
        if x in chaine[:-1]:
            break  # contrôle circulaire : visible car le dernier nom est déjà dans la chaîne
    return {"centre": e, "noeuds": [{"id": i, "nom": base.nom(i), "distance": d} for i, d in niveau.items()],
            "liens": [{"de": f["entite"], "predicat": f["predicat"], "vers": f["objet"], "statut": f["statut"]}
                      for f in liens.values()],
            "chaine_de_controle": [{"id": i, "nom": base.nom(i)} for i in chaine]}


def bilan(base):
    k = {}
    for c in courantes(base).values():
        k[c["statut"]] = k.get(c["statut"], 0) + 1
    h = {}
    for x in hypotheses(base):
        h[x["verdict"]] = h.get(x["verdict"], 0) + 1

    def compte(t):
        return base.un(f"SELECT count(*) FROM {t} WHERE efface=0")[0]
    return {"entites": len({base.canon(e[0]) for e in base.lire("SELECT id FROM entites WHERE efface=0")}),
            "documents": compte("documents"), "information": compte("affirmations"), "connaissance": k,
            "hypothese": h, "decision": compte("decisions"), "resultat": compte("resultats"),
            "operations_au_journal": base.un("SELECT count(*) FROM journal")[0], "tete_du_journal": base.tete()}
