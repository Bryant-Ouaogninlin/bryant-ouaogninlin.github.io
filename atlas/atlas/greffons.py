"""Points d'extension.

Un greffon est un module Python qui enregistre des fonctions ; on l'active avec
ATLAS_GREFFONS="mon_module,autre_module". Trois sortes :

  extracteur(manifeste, contenu)  -> itère des affirmations (voir extraction.py)
  analyseur(base, faits)          -> itère des hypothèses (voir hypotheses.py)
  decouvreur(contenu, url)        -> itère des sources candidates (voir catalogue.py)
"""

import importlib
import os

from . import Refus

REGISTRE = {"extracteur": {}, "analyseur": {}, "decouvreur": {}}


def greffon(sorte, nom, version="1", ia=False):
    def enregistrer(f):
        f.nom, f.version, f.ia = nom, version, ia
        REGISTRE[sorte][nom] = f
        return f
    return enregistrer


def obtenir(sorte, nom):
    if nom not in REGISTRE[sorte]:
        raise Refus(f"{sorte} inconnu : {nom} (disponibles : {', '.join(REGISTRE[sorte])})")
    return REGISTRE[sorte][nom]


def charger():
    for module in filter(None, os.environ.get("ATLAS_GREFFONS", "").split(",")):
        importlib.import_module(module.strip())
