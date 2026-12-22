"""Ligne de commande : python -m atlas <commande>"""

import argparse
import getpass
import json
import sys

from . import Refus, acquisition, catalogue, consolidation, extraction, greffons, hypotheses, interrogation
from .base import Base


def _montrer(x):
    print(json.dumps(x, ensure_ascii=False, indent=2))


def _params(liste):
    if mauvais := [p for p in liste or [] if "=" not in p]:
        raise Refus(f"paramètre attendu sous la forme nom=valeur : {mauvais[0]}")
    return dict(p.split("=", 1) for p in liste or [])


def _json(texte):
    try:
        return json.loads(texte) if texte else None
    except ValueError as e:
        raise Refus(f"JSON invalide : {e}") from None


def _analyseur():
    ap = argparse.ArgumentParser(prog="atlas", description="Infrastructure cumulative de connaissance")
    ap.add_argument("--donnees", help="dossier des données (défaut : ./donnees)")
    ap.add_argument("--acteur", default=None, help="qui agit, inscrit au journal")
    sp = ap.add_subparsers(dest="cmd", required=True, metavar="commande")

    def cmd(nom, aide, *args):
        p = sp.add_parser(nom, help=aide)
        for a in args:
            noms, options = a if isinstance(a, tuple) else (a, {})
            p.add_argument(*([noms] if isinstance(noms, str) else noms), **options)
    oblig, motif = {"required": True}, ("--motif", {"required": True})
    cmd("sources", "liste les sources et leur statut")
    cmd("decouvrir", "cherche des sources dans un catalogue public",
        ("sorte", {"choices": list(greffons.REGISTRE["decouvreur"])}), "url")
    cmd("autoriser", "autorise une source après lecture de ses conditions", "source", motif,
        ("--usage", {"choices": ["interne", "commercial"], "default": "interne"}))
    cmd("refuser", "refuse ou retire une source", "source", motif)
    cmd("acquerir", "télécharge, archive et extrait", ("sources", {"nargs": "+"}),
        ("--param", {"action": "append", "metavar": "nom=valeur"}), ("--fichier", {}))
    cmd("cycle", "consolide, analyse et évalue")
    cmd("chercher", "cherche une entité", "texte")
    cmd("fiche", "tout ce qu'on sait d'une entité", "entite", ("--historique", {"action": "store_true"}))
    cmd("systeme", "réseau autour d'une entité", "entite", ("--profondeur", {"type": int, "default": 1}))
    cmd("pourquoi", "remonte la provenance d'un identifiant", "id")
    cmd("hypotheses", "liste les hypothèses", ("--verdict", {}))
    cmd("supposer", "propose une hypothèse", "enonce", ("--test", oblig), ("--mecanisme", {}))
    cmd("decider", "enregistre une décision", "enonce", ("--fondements", {"nargs": "+", "required": True}),
        ("--attendu", {}), ("--alternatives", {}))
    cmd("constater", "enregistre un résultat", "decision", "constat")
    cmd("ressources", "ressources connues et leurs conditions")
    cmd("capacites", "ce que les ressources rendent possible")
    cmd("lier", "confirme que deux entités n'en font qu'une", "a", "b", motif)
    cmd("delier", "révoque un rapprochement", "a", "b", motif)
    cmd("oublier", "efface une personne", "entite", motif)
    cmd("purger", "efface les personnes dont la conservation a expiré")
    cmd("audit", "vérifie l'intégrité de la base", ("--tete", {"help": "hash relevé auparavant"}))
    cmd("bilan", "état de la base")
    cmd("serveur", "interface web locale", ("--port", {"type": int, "default": 8420}))
    return ap


def _executer(base, a, acteur):
    c = a.cmd
    if c == "sources":
        for i, m, _, st in catalogue.sources(base):
            print(f"{st:14} {i:32} {m['licence'].get('id', '?'):14} {m['nom']}")
    elif c == "decouvrir":
        trouvees, ignorees = catalogue.decouvrir(base, a.sorte, a.url, acteur, acquisition.telecharger)
        print("\n".join(trouvees) or "rien de nouveau", f"\n{ignorees} ignorée(s)" if ignorees else "")
    elif c in ("autoriser", "refuser"):
        statut = "autorisee" if c == "autoriser" else "refusee"
        catalogue.statuer(base, a.source, statut, acteur, a.motif, getattr(a, "usage", "interne"))
        print(f"{a.source} : {statut}")
    elif c == "acquerir":
        if len(a.sources) > 1 and (a.param or a.fichier):
            raise Refus("--param et --fichier s'emploient avec une seule source")
        echecs = 0
        for s in a.sources:
            try:
                r = acquisition.acquerir(base, s, acteur, _params(a.param), a.fichier)
                print(f"{s} : {r}")
            except Refus as e:
                echecs += 1
                print(f"{s} : REFUS : {e}", file=sys.stderr)
        return int(bool(echecs))
    elif c == "cycle":
        _montrer({"consolidation": consolidation.consolider(base, acteur),
                  "nouvelles_hypotheses": hypotheses.analyser(base, acteur),
                  "evaluation": hypotheses.evaluer(base, acteur)})
    elif c == "chercher":
        for r in interrogation.chercher(base, a.texte):
            print(f"{r['id']}  {r['type']:14} {r['nom']}")
    elif c == "fiche":
        _montrer(interrogation.fiche(base, interrogation.trouver(base, a.entite), a.historique))
    elif c == "systeme":
        _montrer(interrogation.systeme(base, interrogation.trouver(base, a.entite), a.profondeur))
    elif c == "pourquoi":
        _montrer(interrogation.pourquoi(base, a.id))
    elif c == "hypotheses":
        for h in interrogation.hypotheses(base, a.verdict):
            print(f"{h['id']}  {h['verdict']:13} {h['enonce']}\n{'':19}{h['mecanisme'] or ''} | {h['detail'] or ''}")
    elif c == "supposer":
        test = _json(a.test)
        for k in ("entite", "objet", "a", "b", "sans"):
            if isinstance(test, dict) and test.get(k):
                test[k] = interrogation.trouver(base, test[k])
        with base.lot(acteur, "hypothese"):
            id_ = hypotheses.proposer(base, a.enonce, test, acteur, a.mecanisme)
        print(id_ or "une hypothèse avec ce test existe déjà")
    elif c == "decider":
        attendu = _json(a.attendu)
        if isinstance(attendu, dict) and attendu.get("entite"):
            attendu["entite"] = interrogation.trouver(base, attendu["entite"])
        id_, alertes = hypotheses.decider(base, a.enonce, acteur, a.fondements, attendu, a.alternatives)
        print("\n".join([id_] + ["ATTENTION " + x for x in alertes]))
    elif c == "constater":
        print(*hypotheses.constater(base, a.decision, a.constat, acteur), sep=" | ")
    elif c == "ressources":
        _montrer(catalogue.ressources(base))
    elif c == "capacites":
        _montrer(catalogue.capacites(base))
    elif c in ("lier", "delier"):
        extraction.lier(base, a.a, a.b, acteur, a.motif, "confirme" if c == "lier" else "revoque")
        print("fait ; lancez « cycle » pour recalculer les connaissances")
    elif c == "oublier":
        _montrer(extraction.oublier(base, interrogation.trouver(base, a.entite), acteur, a.motif))
    elif c == "purger":
        print(extraction.purger(base, acteur), "personne(s) effacée(s)")
    elif c == "audit":
        anomalies = base.auditer(a.tete)
        print("\n".join(anomalies) or "intègre", "\ntête du journal :", base.tete())
        return int(bool(anomalies))
    elif c == "bilan":
        _montrer(interrogation.bilan(base))
    elif c == "serveur":
        from .serveur import servir
        servir(base, a.port)
    return 0


def main(argv=None):
    try:
        greffons.charger()
        a = _analyseur().parse_args(argv)
        acteur = a.acteur or getpass.getuser()
        base = Base(a.donnees)
        catalogue.charger_sources(base, "catalogue")
        return _executer(base, a, acteur)
    except Refus as e:
        print(f"REFUS : {e}", file=sys.stderr)
        return 1
