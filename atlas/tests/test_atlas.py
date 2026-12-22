import json
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from atlas import Refus, acquisition, catalogue, cli, consolidation, extraction, hypotheses as hyp, interrogation as q  # noqa: E402
from atlas.base import Base  # noqa: E402
from atlas.greffons import REGISTRE, greffon  # noqa: E402

PAYS = {"type": "pays", "nom": "nom", "identifiants": {"iso3": "iso"}}


@pytest.fixture
def base(tmp_path):
    return Base(tmp_path / "d")


def manifeste(id_, origine=None, **k):
    return {"id": id_, "nom": id_, "origine": origine or id_, "url": f"https://exemple.org/{id_}.csv", "format": "csv",
            "licence": {"id": "CC0-1.0"}, "entites": PAYS,
            "affirmations": [{"predicat": "capitale", "valeur": "cap"}], **k}


def verser(base, tmp_path, m, contenu):
    catalogue.enregistrer_source(base, m, "t")
    if catalogue.source(base, m["id"])[2] != "autorisee":
        catalogue.statuer(base, m["id"], "autorisee", "t", "test")
    f = tmp_path / "entree"
    f.write_text(contenu if isinstance(contenu, str) else json.dumps(contenu), encoding="utf-8")
    return acquisition.acquerir(base, m["id"], "t", fichier=f)


def faits(base, predicat="capitale"):
    return {(f["valeur"], f["statut"]) for f in consolidation.etat(base) if f["predicat"] == predicat}


# ---------- droit d'accès ----------
def test_rien_sans_autorisation(base):
    catalogue.enregistrer_source(base, manifeste("a"), "t")
    with pytest.raises(Refus, match="autoriser"):
        acquisition.acquerir(base, "a", "t")
    assert base.un("SELECT action FROM journal ORDER BY seq DESC")["action"] == "acquisition.refusee"


def test_licences(base):
    for lic, usage, ok in [("inconnue", "interne", False), ("CC-BY-NC-4.0", "commercial", False),
                           ("CC-BY-NC-4.0", "interne", True), ("accord-ecrit", "interne", False)]:
        catalogue.enregistrer_source(base, manifeste("a", licence={"id": lic}), "t")
        if ok:
            catalogue.statuer(base, "a", "autorisee", "t", "m", usage)
        else:
            with pytest.raises(Refus):
                catalogue.statuer(base, "a", "autorisee", "t", "m", usage)


def test_manifeste_modifie_doit_etre_reexamine(base, tmp_path):
    verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    catalogue.enregistrer_source(base, manifeste("a", licence={"id": "CC-BY-4.0"}), "t")
    assert catalogue.source(base, "a")[2] == "a_reexaminer"
    with pytest.raises(Refus):
        acquisition.acquerir(base, "a", "t")


@pytest.mark.parametrize("url", ["http://exemple.org/x", "https://127.0.0.1/x", "https://localhost/x", "https://[::1]/x",
                                 "https://a:b@exemple.org/", "https://x.internal/", "https://exemple.org:8080/"])
def test_adresses_refusees(url):
    with pytest.raises(Refus):
        acquisition._verifier_url(url, None)


def test_redirection_vers_un_autre_hote_refusee():
    r = acquisition._Redirections({"exemple.org"})
    with pytest.raises(Refus):
        r.redirect_request(urllib.request.Request("https://exemple.org/"), None, 302, "", {}, "https://ailleurs.org/")


def test_robots(monkeypatch):
    monkeypatch.setattr(acquisition, "_robots", {})
    reponses = {"https://exemple.org/robots.txt": b"User-agent: *\nDisallow: /prive"}
    monkeypatch.setattr(acquisition, "_get", lambda url, *a, **k: reponses.get(url, b"ok"))
    assert acquisition.telecharger("https://exemple.org/public") == b"ok"
    with pytest.raises(Refus, match="robots"):
        acquisition.telecharger("https://exemple.org/prive/x")


def test_robots_en_panne_on_s_abstient(monkeypatch):
    monkeypatch.setattr(acquisition, "_robots", {})

    def panne(url, *a, **k):
        raise urllib.error.HTTPError(url, 503, "", {}, None)
    monkeypatch.setattr(acquisition, "_get", panne)
    with pytest.raises(Refus, match="robots"):
        acquisition.telecharger("https://exemple.org/x")


def test_projection_n_archive_que_les_champs_declares(base, tmp_path):
    r = verser(base, tmp_path, manifeste("a", conservation="projection"),
               "iso,nom,cap,restreint\nBEN,Benin,Porto-Novo,SECRET\n")
    brut = base.chemin_blob(base.objet(r["document"])[1]["sha256"]).read_text()
    assert "Porto-Novo" in brut and "SECRET" not in brut and "restreint" not in brut


# ---------- information, connaissance ----------
def test_origines_independantes(base, tmp_path):
    csv = "iso,nom,cap\nBEN,Benin,Porto-Novo\n"
    verser(base, tmp_path, manifeste("a", "x"), csv)
    verser(base, tmp_path, manifeste("copie", "x"), csv)
    assert faits(base) == {("Porto-Novo", "information")}  # deux copies = une seule voix
    verser(base, tmp_path, manifeste("b"), "iso,nom,cap\nBEN,Bénin,PORTO NOVO\n")
    assert faits(base) == {("Porto-Novo", "etablie")}
    assert len(q.chercher(base, "bénin")) == 1


def test_divergence_autorite_et_retrait(base, tmp_path):
    verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    verser(base, tmp_path, manifeste("b"), "iso,nom,cap\nBEN,Benin,Cotonou\n")
    assert {s for _, s in faits(base)} == {"contestee"}
    verser(base, tmp_path, manifeste("off", autorite_sur=["capitale"]), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    f, = [f for f in consolidation.etat(base) if f["predicat"] == "capitale"]
    assert (f["statut"], f["regle"], [d["valeur"] for d in f["dissidence"]]) == ("etablie", "autorite", ["Cotonou"])
    consolidation.consolider(base, "t")
    assert consolidation.consolider(base, "t") == {"etablie": 0, "contestee": 0, "retiree": 0}
    for s in ("off", "a"):
        catalogue.statuer(base, s, "refusee", "t", "retrait")
    assert faits(base) == {("Cotonou", "information")}
    assert consolidation.consolider(base, "t")["retiree"] >= 1
    assert base.auditer() == []


def test_nouvelle_publication_remplace_l_ancienne(base, tmp_path):
    verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Cotonou\n")
    verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    assert faits(base) == {("Porto-Novo", "information")}
    assert base.un("SELECT count(*) FROM affirmations WHERE predicat='capitale'")[0] == 2  # rien n'est perdu
    assert verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")["nouveau"] is False


def test_valeurs_ecartees_sont_comptees(base, tmp_path):
    m = manifeste("a", affirmations=[{"predicat": "population", "valeur": "pop"}])
    r = verser(base, tmp_path, m, "iso,nom,pop\nBEN,Benin,beaucoup\nTGO,Togo,9\nNER,Niger,nan\n")
    assert r["ecartes"] == {"valeur_invalide": 2}


def test_tolerance_numerique(base, tmp_path):
    for s, v in (("a", 1000), ("b", 1004)):
        verser(base, tmp_path, manifeste(s, affirmations=[{"predicat": "population", "valeur": "p"}]),
               f"iso,nom,p\nBEN,Benin,{v}\n")
    assert {s for _, s in faits(base, "population")} == {"etablie"}


# ---------- identité ----------
def test_noms_identiques_ne_fusionnent_pas_seuls(base, tmp_path):
    ent = {"type": "entreprise", "nom": "nom"}
    aff = [{"predicat": "siege", "valeur": "v"}]
    for s in "ab":
        verser(base, tmp_path, manifeste(s, entites=ent, affirmations=aff), "nom,v\nSonar,Cotonou\n")
    assert len(q.chercher(base, "sonar")) == 2
    with pytest.raises(Refus, match="ambigu"):
        q.trouver(base, "sonar")
    assert hyp.analyser(base, "t")["homonymes"] == 1
    a, b = [r["id"] for r in q.chercher(base, "sonar")]
    extraction.lier(base, a, b, "t", "même registre")
    assert faits(base, "siege") == {("Cotonou", "etablie")}
    assert hyp.evaluer(base, "t")["corroboree"] == 1
    extraction.lier(base, a, b, "t", "erreur", "revoque")
    assert faits(base, "siege") == {("Cotonou", "information")}


def test_identifiants_reunis_par_une_source(base, tmp_path):
    def m(s, ids):
        return manifeste(s, entites={"type": "entreprise", "nom": "nom", "identifiants": ids}, affirmations=[])
    verser(base, tmp_path, m("a", {"lei": "lei"}), "nom,lei\nX,L1\n")
    verser(base, tmp_path, m("b", {"siren": "siren"}), "nom,siren\nX SA,S1\n")
    assert len(q.chercher(base, "x")) == 2
    verser(base, tmp_path, m("c", {"lei": "lei", "siren": "siren"}), "nom,lei,siren\nX,L1,S1\n")
    assert len(q.chercher(base, "x")) == 1


@pytest.mark.parametrize("schema,verdict", [("siren", "refutee"), ("iso3", "indeterminee")])
def test_seul_un_identifiant_unique_refute(base, tmp_path, schema, verdict):
    m = manifeste("a", entites={"type": "entreprise", "nom": "nom", "identifiants": {schema: "c"}}, affirmations=[])
    verser(base, tmp_path, m, "nom,c\nKosovo,UNK\nKosovo,XKX\n")
    hyp.analyser(base, "t")
    assert hyp.evaluer(base, "t")[verdict] == 1


# ---------- hypothèses, décisions, résultats ----------
def pib(base, tmp_path, fin, source="wb", derniere=None):
    lignes = [f"BEN,Benin,{a},{derniere if derniere and a == fin else a}" for a in range(2000, fin + 1)]
    m = manifeste(source, autorite_sur=["pib_usd"], affirmations=[{"predicat": "pib_usd", "valeur": "v", "periode": "an"}])
    return verser(base, tmp_path, m, "iso,nom,an,v\n" + "\n".join(lignes))


@pytest.mark.parametrize("derniere,verdict", [(None, "corroboree"), (5, "refutee")])
def test_prevision_de_bout_en_bout(base, tmp_path, derniere, verdict):
    pib(base, tmp_path, 2020)
    consolidation.consolider(base, "t")
    assert hyp.analyser(base, "t")["tendance"] == 1
    assert hyp.analyser(base, "t")["tendance"] == 0
    assert hyp.evaluer(base, "t")["indeterminee"] == 1
    h = q.hypotheses(base)[0]
    k = base.un("SELECT id FROM connaissances WHERE predicat='pib_usd' ORDER BY n DESC")["id"]
    c, alertes = hyp.decider(base, "Ouvrir une agence", "Awa", [k, h["id"]], h["test"])
    assert len(alertes) == 1 and "pas une connaissance" in alertes[0]
    assert hyp.constater(base, c, "trop tôt", "Awa")[1] == "indetermine"
    pib(base, tmp_path, 2021, derniere=derniere)
    consolidation.consolider(base, "t")
    assert hyp.evaluer(base, "t")[verdict] == 1
    assert hyp.constater(base, c, "agence ouverte", "Awa")[1] == ("atteint" if verdict == "corroboree" else "non_atteint")
    # Une hypothèse, même corroborée, n'entre pas dans les connaissances.
    assert not base.un("SELECT 1 FROM connaissances WHERE justification LIKE ?", f"%{h['id']}%")
    assert len(q.pourquoi(base, c)["repose_sur"]) == 2
    assert base.auditer() == []


def test_circularite(base, tmp_path):
    verser(base, tmp_path, manifeste("a", autorite_sur=["capitale"]), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    f, = [f for f in consolidation.etat(base) if f["predicat"] == "capitale"]
    t = {"type": "valeur", "entite": f["entite"], "predicat": "capitale", "op": "=", "valeur": "porto novo"}
    assert hyp.juger(base, t, [f], f["justification"])[0] == "indeterminee"
    assert hyp.juger(base, t, [f])[0] == "corroboree"


@pytest.mark.parametrize("test", [None, {}, {"type": "valeur"}, {"type": "valeur", "entite": "E0", "predicat": "capitale",
                                                               "op": "=", "valeur": "x"}])
def test_pas_d_hypothese_sans_test_valide(base, test):
    with pytest.raises(Refus):
        hyp.verifier_test(base, test)


def reseau(base, tmp_path, source, liens):
    m = manifeste(source, format="json", affirmations=[
        {"predicat": "frontiere_avec", "objet": {"type": "pays", "identifiants": {"iso3": "v"}}}])
    return verser(base, tmp_path, m, [{"iso": a, "nom": a, "v": v} for a, v in liens.items()])


def test_point_de_passage_puis_refutation(base, tmp_path):
    reseau(base, tmp_path, "a", {"A": ["B"], "B": ["A", "C"], "C": ["B"]})
    n = hyp.analyser(base, "t")
    assert (n["point_de_passage"], n["dependance_unique"]) == (1, 2)
    assert "Sans B" in [h for h in q.hypotheses(base) if h["test"]["type"] == "coupure"][0]["enonce"]
    for s in ("b", "c"):
        reseau(base, tmp_path, s, {"A": ["B", "C"], "B": ["A", "C"], "C": ["A", "B"]})
    assert hyp.evaluer(base, "t") == {"refutee": 3, "changements": 3}


def test_articulations_contre_force_brute():
    import random
    for graine in range(200):
        r = random.Random(graine)
        g = {i: set() for i in range(8)}
        for _ in range(r.randint(3, 12)):
            a, b = r.sample(range(8), 2)
            g[a].add(b), g[b].add(a)
        attendu = {n for n in g if any(not hyp._relies(g, a, b, n) for a in g[n] for b in g[n] if a < b)}
        assert {n for n, _ in hyp._articulations(g)} == attendu


# ---------- personnes et ménages ----------
DP = {"base_legale": "consentement", "finalite": "annuaire", "conservation_jours": 365, "predicats": ["dirigeant"]}


def societe(**k):
    return {**manifeste("rcs"), "format": "json", "entites": {"type": "entreprise", "nom": "nom", "identifiants": {"siren": "s"}},
            "affirmations": [{"predicat": "dirigeant", "objet": {"type": "personne", "nom": "chefs.n", "identifiants": {"pid": "chefs.id"}}}],
            "conservation": "projection", "donnees_personnelles": DP, **k}


def test_personne_exige_un_cadre(base):
    for k in ({"donnees_personnelles": None}, {"conservation": "integrale"}, {"donnees_personnelles": {**DP, "finalite": ""}}):
        with pytest.raises(Refus):
            catalogue.verifier_manifeste(societe(**k))


def test_effacement_complet_et_sans_retour(base, tmp_path):
    donnees = [{"s": "1", "nom": "ACME", "chefs": [{"n": "Zoé Quidam", "id": "P77"}, {"n": "Ali Autre", "id": "P78"}]}]
    verser(base, tmp_path, societe(), donnees)
    consolidation.consolider(base, "t")
    p, = q.chercher(base, "quidam")
    assert extraction.oublier(base, p["id"], "t", "demande")["lignes"] >= 4

    def traces():
        return [f for f in base.dossier.rglob("*") if f.is_file()
                and any(x in f.read_bytes() for x in ("Zoé Quidam".encode(), b"zoe quidam", b"P77"))]
    assert traces() == []
    assert base.auditer() == []
    r = verser(base, tmp_path, societe(), donnees)
    assert r["nouveau"] and q.chercher(base, "quidam") == [] and traces() == []
    assert q.pourquoi(base, p["id"])["efface"]


def test_purge_a_expiration(base, tmp_path):
    donnees = [{"s": "1", "nom": "ACME", "chefs": [{"n": "Zoé", "id": "P7"}]}]
    verser(base, tmp_path, societe(), donnees)
    assert extraction.purger(base, "t") == 0
    verser(base, tmp_path, societe(donnees_personnelles={**DP, "conservation_jours": 1e-12}), donnees)
    # Manifeste modifié : nouvelle autorisation, et la durée raccourcie s'applique à tout ce qui vient de la source.
    assert extraction.purger(base, "t") == 1


def test_menages_seulement_en_groupes(base, tmp_path):
    ent = {"type": "menages", "nom": "zone", "identifiants": {"zone": "zone"}, "effectif": "n"}
    m = manifeste("m", entites=ent, affirmations=[{"predicat": "revenu_median", "valeur": "r"}])
    r = verser(base, tmp_path, m, "zone,n,r\nCotonou,5000,100\nIsolé,2,90\n")
    assert (r["affirmations"], r["ecartes"]) == (2, {"menages_identifiables": 2})
    with pytest.raises(Refus, match="effectif"):
        catalogue.verifier_manifeste({**m, "entites": {**ent, "effectif": None}})


# ---------- greffon d'IA ----------
def test_une_ia_doit_citer_et_n_etablit_rien_seule(base, tmp_path):
    @greffon("extracteur", "ia-test", ia=True)
    def lire(m, contenu):
        s = {"type": "pays", "nom": "Benin", "identifiants": {"iso3": "BEN"}}
        yield {"sujet": s, "predicat": "capitale", "valeur": "Porto-Novo", "repere": "§1", "citation": "sa capitale est Porto-Novo"}
        yield {"sujet": s, "predicat": "monnaie", "valeur": "EUR", "repere": "§1", "citation": "phrase inventée"}
    try:
        for s in "ab":
            r = verser(base, tmp_path, manifeste(s, extracteur="ia-test", autorite_sur=["capitale"]), "Au Bénin, sa capitale est Porto-Novo.")
            assert r["ecartes"] == {"citation_introuvable": 1}
        assert faits(base) == {("Porto-Novo", "information")}
        verser(base, tmp_path, manifeste("c"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
        assert faits(base) == {("Porto-Novo", "etablie")}
    finally:
        del REGISTRE["extracteur"]["ia-test"]


# ---------- audit ----------
def test_ajout_seul_et_falsification(base, tmp_path):
    verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    for ordre in ("UPDATE affirmations SET valeur='x'", "DELETE FROM affirmations", "DELETE FROM journal",
                  "UPDATE journal SET acteur='x'"):
        with pytest.raises(sqlite3.IntegrityError):
            base.db.execute(ordre)
    tete = base.tete()
    assert base.auditer(tete) == []
    assert base.auditer("f" * 64)
    base.db.execute("DROP TRIGGER affirmations_maj")
    base.db.execute("DROP TRIGGER affirmations_sup")
    base.db.execute("UPDATE affirmations SET valeur='\"Cotonou\"' WHERE predicat='capitale'")
    assert any("modifié" in a for a in base.auditer())
    base.db.execute("DELETE FROM affirmations WHERE predicat='capitale'")
    assert any("supprimées" in a for a in base.auditer())


def test_document_brut_altere(base, tmp_path):
    r = verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    base.chemin_blob(base.objet(r["document"])[1]["sha256"]).write_text("faux")
    assert any("altéré" in a for a in base.auditer())


def test_lot_annule_en_cas_d_erreur(base):
    with pytest.raises(ValueError):
        with base.lot("t", "x"):
            base.inserer("entites", type="pays", nom="X", norme="x", provisoire=0)
            raise ValueError
    assert base.un("SELECT count(*) FROM entites")[0] == 0 and base.tete() == "0" * 64


# ---------- découverte, capacités, interfaces ----------
def test_decouverte(base):
    paquet = {"name": "p", "licenses": [{"name": "CC-BY-4.0"}], "sources": [{"title": "Banque"}],
              "resources": [{"path": "data/x.csv", "schema": {"fields": [{"name": "a"}]}}, {"path": "http://non.org/y.csv"}]}
    ckan = {"result": {"results": [{"name": "jeu", "title": "Jeu", "license_id": "etalab-2.0", "resources": [
        {"id": "12345678", "format": "CSV", "url": "https://exemple.org/z.csv"}, {"id": "9", "format": "PDF", "url": "https://x.org"}]}]}}
    assert catalogue.decouvrir(base, "frictionless", "https://exemple.org/p/datapackage.json", "t",
                               lambda u: json.dumps(paquet).encode()) == (["p-data-x-csv"], 1)
    assert catalogue.decouvrir(base, "ckan", "https://exemple.org/api", "t",
                               lambda u: json.dumps(ckan).encode())[0] == ["jeu-12345678"]
    m, _, statut = catalogue.source(base, "p-data-x-csv")
    assert (m["url"], statut) == ("https://exemple.org/p/data/x.csv", "candidate")
    with pytest.raises(Refus, match="candidate"):
        catalogue.statuer(base, "p-data-x-csv", "autorisee", "t", "m")


def test_capacites_suivent_les_ressources(base, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    catalogue.charger_sources(base, "t")

    def statut(c):
        return next(x["statut"] for x in catalogue.capacites(base) if x["id"] == c)
    assert (statut("prevision-pib"), statut("risque-fournisseur"), statut("lire-textes")) == ("activable", "bloquee", "activable")
    catalogue.statuer(base, "pib-datahub", "autorisee", "t", "m")
    assert statut("prevision-pib") == "disponible"


def test_catalogue_livre_est_valide():
    for f in (catalogue.DOSSIER / "sources").glob("*.json"):
        m = catalogue.verifier_manifeste(json.loads(f.read_text(encoding="utf-8")))
        assert m["id"] == f.stem and m["licence"]["id"] in catalogue.LICENCES
        assert set(m.get("autorite_sur", [])) <= set(catalogue.PREDICATS)


def test_sirene_ecarte_les_dirigeants(base, tmp_path):
    m = json.loads((catalogue.DOSSIER / "sources/entreprises-france.json").read_text(encoding="utf-8"))
    m["url"] = m["url"].replace("{q}", "x")
    r = verser(base, tmp_path, m, {"results": [{"siren": "1", "nom_raison_sociale": "ACME", "etat_administratif": "A",
                                               "siege": {"libelle_commune": "PARIS"}, "dirigeants": [{"nom": "QUIDAM"}]}]})
    assert "QUIDAM" not in base.chemin_blob(base.objet(r["document"])[1]["sha256"]).read_text()
    assert faits(base, "siege") == {("PARIS", "information")} and faits(base, "statut") == {("A", "etablie")}


def test_serveur(base, tmp_path):
    from atlas.serveur import fabriquer
    verser(base, tmp_path, manifeste("a"), "iso,nom,cap\nBEN,Benin,Porto-Novo\n")
    s = fabriquer(base, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    ouvrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    racine = f"http://127.0.0.1:{s.server_port}"
    try:
        assert b"Atlas" in ouvrir(racine).read()
        f = json.load(ouvrir(racine + "/api/fiche?id=iso3:BEN"))
        assert f["nom"] == "Benin" and f["lacunes"]
        for chemin, hote, code in (("/api/fiche", None, 400), ("/api/fiche?id=zzz", None, 400), ("/etc/passwd", None, 404),
                                   ("/api/bilan", "pirate.example", 403)):
            with pytest.raises(urllib.error.HTTPError) as e:
                ouvrir(urllib.request.Request(racine + chemin, headers={"Host": hote} if hote else {}))
            assert e.value.code == code
    finally:
        s.shutdown()


def test_ligne_de_commande(tmp_path, capsys):
    d = ["--donnees", str(tmp_path / "d"), "--acteur", "Awa"]
    assert cli.main([*d, "autoriser", "pays-geonames", "--motif", "lu"]) == 0
    f = tmp_path / "x.csv"
    f.write_text("ISO3166-1-Alpha-3,CLDR display name,Capital\nBEN,Benin,Porto-Novo\n")
    assert cli.main([*d, "acquerir", "pays-geonames", "--fichier", str(f)]) == 0
    assert cli.main([*d, "cycle"]) == 0
    assert cli.main([*d, "supposer", "La capitale est Porto-Novo", "--test", json.dumps(
        {"type": "valeur", "entite": "Benin", "predicat": "capitale", "op": "=", "valeur": "Porto-Novo"})]) == 0
    assert cli.main([*d, "fiche", "inconnu"]) == 1
    assert cli.main([*d, "audit"]) == 0
    assert "intègre" in capsys.readouterr().out
