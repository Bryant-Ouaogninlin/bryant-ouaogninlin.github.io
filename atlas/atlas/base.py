"""Stockage en ajout seul.

Toute écriture passe par un « lot » : une transaction qui produit une ligne de
journal chaînée à la précédente. Chaque ligne de donnée porte une empreinte
salée ; le journal scelle l'ensemble des empreintes du lot. On peut donc
prouver qu'aucune ligne n'a été modifiée, ajoutée hors journal ou supprimée,
tout en pouvant effacer un contenu personnel (le sel disparaît avec lui).
"""

import hashlib
import json
import os
import re
import secrets
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import Refus

# table -> (préfixe d'identifiant, colonnes de contenu, colonnes effaçables)
TABLES = {
    "sources": ("S", ["source", "manifeste"], []),
    "autorisations": ("P", ["source", "version", "statut", "usage", "motif", "par"], []),
    "documents": ("D", ["source", "version", "url", "sha256", "taille", "acquis_le"], ["url"]),
    "entites": ("E", ["type", "nom", "norme", "provisoire"], ["nom", "norme"]),
    "identifiants": ("I", ["entite", "schema", "valeur"], ["valeur"]),
    "liens_identite": ("L", ["a", "b", "statut", "motif", "par"], ["motif"]),
    "affirmations": ("A", ["entite", "predicat", "valeur", "norme", "objet", "periode", "source",
                           "document", "repere", "citation", "methode", "par_ia"],
                     ["valeur", "norme", "objet", "repere", "citation"]),
    "connaissances": ("K", ["cle", "entite", "predicat", "periode", "valeur", "objet", "statut",
                            "regle", "justification", "dissidence"],
                      ["cle", "valeur", "objet", "justification", "dissidence"]),
    "hypotheses": ("H", ["enonce", "mecanisme", "test", "preuves", "auteur"], ["enonce", "test", "preuves"]),
    "evaluations": ("V", ["hypothese", "verdict", "detail", "faits"], ["detail", "faits"]),
    "decisions": ("C", ["enonce", "par", "fondements", "attendu", "alternatives"], []),
    "resultats": ("R", ["decision", "constat", "par", "verdict", "detail", "faits"], []),
    "effacements": ("X", ["lignes", "oppositions", "motif", "par"], []),
}
PREFIXES = {p: t for t, (p, _, _) in TABLES.items()}


def maintenant():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonique(objet):
    return json.dumps(objet, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha(texte):
    return hashlib.sha256(texte if isinstance(texte, bytes) else texte.encode()).hexdigest()


def normaliser(texte):
    """Forme de comparaison : sans accents, casse ni ponctuation."""
    t = unicodedata.normalize("NFKD", str(texte)).casefold()
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", t).strip() or str(texte).strip()


def _schema():
    sql = ["""CREATE TABLE IF NOT EXISTS journal(
        seq INTEGER PRIMARY KEY, quand TEXT, acteur TEXT, action TEXT, detail TEXT,
        lignes INTEGER, empreinte TEXT, precedent TEXT, hash TEXT)"""]
    for t, (_, cols, effacables) in TABLES.items():
        sql.append(f"""CREATE TABLE IF NOT EXISTS {t}(n INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
            lot INTEGER NOT NULL, sel TEXT, empreinte TEXT NOT NULL, efface INTEGER NOT NULL DEFAULT 0,
            {", ".join(cols)})""")
        sql.append(f"CREATE INDEX IF NOT EXISTS {t}_lot ON {t}(lot)")
        # La seule modification possible est l'effacement : contenu mis à NULL, reste intact.
        fixes = ["n", "id", "lot", "empreinte"] + [c for c in cols if c not in effacables]
        ok = " AND ".join([f"NEW.{c} IS OLD.{c}" for c in fixes]
                          + [f"NEW.{c} IS NULL" for c in effacables + ["sel"]]
                          + ["OLD.efface=0", "NEW.efface=1"]) if effacables else "0"
        sql.append(f"""CREATE TRIGGER IF NOT EXISTS {t}_maj BEFORE UPDATE ON {t} WHEN NOT ({ok})
            BEGIN SELECT RAISE(ABORT, 'ajout seul : {t}'); END""")
    for t in ["journal", *TABLES]:
        sql.append(f"""CREATE TRIGGER IF NOT EXISTS {t}_sup BEFORE DELETE ON {t}
            BEGIN SELECT RAISE(ABORT, 'ajout seul : {t}'); END""")
    sql.append("""CREATE TRIGGER IF NOT EXISTS journal_maj BEFORE UPDATE ON journal
        BEGIN SELECT RAISE(ABORT, 'ajout seul : journal'); END""")
    sql += ["CREATE UNIQUE INDEX IF NOT EXISTS ident_u ON identifiants(schema, valeur)",
            "CREATE INDEX IF NOT EXISTS ident_e ON identifiants(entite)",
            "CREATE INDEX IF NOT EXISTS aff_e ON affirmations(entite, predicat)",
            "CREATE INDEX IF NOT EXISTS aff_o ON affirmations(objet)",
            "CREATE INDEX IF NOT EXISTS con_c ON connaissances(cle)",
            "CREATE INDEX IF NOT EXISTS con_e ON connaissances(entite)",
            "CREATE INDEX IF NOT EXISTS eva_h ON evaluations(hypothese)"]
    return sql


class Base:
    def __init__(self, dossier=None):
        self.dossier = Path(dossier or os.environ.get("ATLAS_DONNEES", "donnees"))
        (self.dossier / "blobs").mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.dossier / "atlas.db", isolation_level=None,
                                  timeout=30, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA secure_delete=ON")
        for ordre in _schema():
            self.db.execute(ordre)
        self._lot = None
        self._canon = None

    # ---------- lecture ----------
    def lire(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def un(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def objet(self, id_):
        table = PREFIXES.get(str(id_)[:1])
        ligne = table and self.un(f"SELECT * FROM {table} WHERE id=?", id_)
        if not ligne:
            raise Refus(f"identifiant inconnu : {id_}")
        return table, ligne

    # ---------- écriture ----------
    @contextmanager
    def lot(self, acteur, action, **detail):
        """Transaction journalisée. `detail` ne doit contenir aucune donnée personnelle."""
        if self._lot is not None:
            raise RuntimeError("un lot est déjà ouvert")
        self.db.execute("BEGIN IMMEDIATE")
        self._canon = None
        try:
            der = self.un("SELECT seq, hash FROM journal ORDER BY seq DESC LIMIT 1")
            self._lot, precedent = (der["seq"] + 1, der["hash"]) if der else (1, "0" * 64)
            self._empreintes = []
            yield detail
            e = sha("\n".join(sorted(self._empreintes)))
            corps = [self._lot, maintenant(), acteur, action, canonique(detail),
                     len(self._empreintes), e, precedent]
            self.db.execute("INSERT INTO journal VALUES(?,?,?,?,?,?,?,?,?)", corps + [sha(canonique(corps))])
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        finally:
            self._lot = self._canon = None

    def inserer(self, table, **valeurs):
        if self._lot is None:
            raise RuntimeError("écriture hors lot")
        prefixe, cols, _ = TABLES[table]
        if inconnues := set(valeurs) - set(cols):
            raise ValueError(f"{table} : colonnes inconnues {inconnues}")
        id_, sel = prefixe + secrets.token_hex(8), secrets.token_hex(16)
        contenu = [canonique(v) if isinstance(v, (dict, list)) else v for v in map(valeurs.get, cols)]
        empreinte = sha(canonique([table, id_, sel, contenu]))
        self.db.execute(f"INSERT INTO {table}(id,lot,sel,empreinte,{','.join(cols)}) "
                        f"VALUES({','.join('?' * (4 + len(cols)))})", [id_, self._lot, sel, empreinte, *contenu])
        self._empreintes.append(f"{table}:{id_}:{empreinte}")
        if table == "liens_identite":
            self._canon = None
        return id_

    def effacer(self, table, id_):
        """Efface le contenu ; l'appelant enregistre l'effacement dans le même lot."""
        effacables = TABLES[table][2]
        self.db.execute(f"UPDATE {table} SET sel=NULL, efface=1, "
                        + ", ".join(f"{c}=NULL" for c in effacables) + " WHERE id=? AND efface=0", [id_])

    # ---------- documents bruts ----------
    def chemin_blob(self, empreinte):
        return self.dossier / "blobs" / empreinte[:2] / empreinte

    def ecrire_blob(self, contenu):
        empreinte = sha(contenu)
        chemin = self.chemin_blob(empreinte)
        if not chemin.exists():
            chemin.parent.mkdir(exist_ok=True)
            provisoire = chemin.with_suffix(".tmp")
            provisoire.write_bytes(contenu)
            provisoire.replace(chemin)
        return empreinte

    # ---------- identité ----------
    def liens_courants(self):
        liens = {}
        for l in self.lire("SELECT * FROM liens_identite ORDER BY n"):
            liens[tuple(sorted((l["a"], l["b"])))] = l["statut"]
        return liens

    def canon(self, id_):
        """Représentant d'une entité après rapprochements confirmés (réversibles)."""
        if self._canon is None:
            pere = {}

            def racine(x):
                while pere.get(x, x) != x:
                    x = pere[x]
                return x
            for (a, b), statut in self.liens_courants().items():
                if statut == "confirme":
                    ra, rb = sorted((racine(a), racine(b)))
                    pere[rb] = ra
            self._canon = {x: racine(x) for x in pere}
        return self._canon.get(id_, id_)

    def alias(self, id_):
        r = self.canon(id_)
        return [r] + [x for x, c in self._canon.items() if c == r and x != r]

    def nom(self, id_):
        for provisoire in (0, 1):
            for x in self.alias(id_):
                e = self.un("SELECT nom, provisoire FROM entites WHERE id=? AND efface=0", x)
                if e and (provisoire or not e["provisoire"]):
                    return e["nom"]
                n = e and self.un("SELECT valeur FROM affirmations WHERE entite=? AND predicat='nom' "
                                  "AND efface=0 ORDER BY n LIMIT 1", x)
                if n:
                    return json.loads(n["valeur"])
        return "(effacé)"

    # ---------- audit ----------
    def tete(self):
        d = self.un("SELECT hash FROM journal ORDER BY seq DESC LIMIT 1")
        return d["hash"] if d else "0" * 64

    def auditer(self, tete_connue=None):
        """Recalcule tout. Renvoie la liste des anomalies (vide = intègre).

        `tete_connue` : hash relevé auparavant et gardé ailleurs ; sans lui, une
        réécriture complète et cohérente de la base ne serait pas détectable.
        """
        anomalies, par_lot, effaces = [], {}, set()
        for x in self.lire("SELECT lignes FROM effacements"):
            effaces.update(json.loads(x["lignes"]))
        for table, (_, cols, _) in TABLES.items():
            for l in self.db.execute(f"SELECT * FROM {table}"):
                par_lot.setdefault(l["lot"], []).append(f"{table}:{l['id']}:{l['empreinte']}")
                if l["efface"]:
                    if l["id"] not in effaces:
                        anomalies.append(f"{l['id']} : effacé sans trace d'effacement")
                elif sha(canonique([table, l["id"], l["sel"], [l[c] for c in cols]])) != l["empreinte"]:
                    anomalies.append(f"{l['id']} : contenu modifié")
        precedent, attendu, hashes = "0" * 64, 1, set()
        for j in self.lire("SELECT * FROM journal ORDER BY seq"):
            corps = [j[c] for c in ("seq", "quand", "acteur", "action", "detail",
                                    "lignes", "empreinte", "precedent")]
            if j["seq"] != attendu or j["precedent"] != precedent or sha(canonique(corps)) != j["hash"]:
                anomalies.append(f"journal {j['seq']} : chaîne rompue")
            lignes = sorted(par_lot.pop(j["seq"], []))
            if len(lignes) != j["lignes"] or sha("\n".join(lignes)) != j["empreinte"]:
                anomalies.append(f"journal {j['seq']} : lignes ajoutées, modifiées ou supprimées")
            precedent, attendu = j["hash"], j["seq"] + 1
            hashes.add(j["hash"])
        anomalies += [f"lot {n} : lignes hors journal" for n in par_lot]
        if tete_connue and tete_connue not in hashes:
            anomalies.append("la tête connue est absente du journal : historique réécrit ou tronqué")
        for d in self.lire("SELECT id, sha256 FROM documents WHERE efface=0"):
            chemin = self.chemin_blob(d["sha256"])
            if not chemin.exists():
                anomalies.append(f"{d['id']} : document brut manquant")
            elif sha(chemin.read_bytes()) != d["sha256"]:
                anomalies.append(f"{d['id']} : document brut altéré")
        return anomalies
