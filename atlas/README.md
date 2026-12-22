# Atlas

Une machine à absorber de l'information et à en tirer de la connaissance vérifiable. Elle découvre des sources,
acquiert ce qu'elle a le droit d'acquérir, identifie les entités, recoupe, propose des hypothèses testables, et sait
toujours dire **d'où vient** ce qu'elle affirme.

Python 3.11 ou plus, aucune dépendance. Indépendant du site Kinéo.

## Démarrer

```bash
cd atlas
python3 -m atlas sources                                   # ce qui est connu
python3 -m atlas autoriser pays-mledoze --motif "licence ODbL lue"
python3 -m atlas autoriser pays-geonames --motif "CC BY, GeoNames cité"
python3 -m atlas acquerir pays-mledoze pays-geonames
python3 -m atlas cycle                                     # consolide, analyse, évalue
python3 -m atlas fiche Bénin
python3 -m atlas serveur                                   # http://localhost:8420
```

Sources à paramètre : `acquerir entreprises-france --param q=danone`, `acquerir gleif --param nom=DANONE`.
`python3 -m atlas --help` liste tout. `--acteur NOM` inscrit qui agit.

## Cinq natures, jamais confondues

| Nature | Ce que c'est | Comment on y arrive |
|---|---|---|
| **Information** (A, D) | « telle source dit que… » | extraite d'un document archivé |
| **Connaissance** (K) | fait établi ou contesté | une source fait autorité, ou deux origines indépendantes concordent |
| **Hypothèse** (H) | énoncé **avec un test** | un analyseur ou une personne ; devient corroborée, réfutée ou indéterminée |
| **Décision** (C) | choix d'une **personne** | cite ses fondements ; le système signale les fondements fragiles |
| **Résultat** (R) | ce qu'on a observé ensuite | comparé à ce que la décision attendait |

- Deux copies d'une même origine comptent pour une seule voix.
- Une hypothèse corroborée ne devient pas une connaissance, et les données dont elle est née ne peuvent pas la confirmer.
- Un résultat « atteint » ne prouve pas que la décision en est la cause.
- Rien n'est écrasé. Une source refusée après coup cesse de fonder les connaissances au `cycle` suivant.

`python3 -m atlas pourquoi <identifiant>` remonte jusqu'au document brut, à la ligne et à la licence.

## Ajouter une source : un fichier, pas de code

Copiez un fichier de `catalogue/sources/` et adaptez-le. Champs qui comptent :

- `origine` : qui a **produit** la donnée, pas qui la rediffuse. Une erreur ici fausse la corroboration.
- `licence.id` : doit figurer dans `catalogue/licences.json`. « Accessible en ligne » ne veut pas dire « libre ».
- `autorite_sur` : prédicats sur lesquels la source fait foi à elle seule. À accorder avec parcimonie.
- `conservation: "projection"` : n'archive que les champs utilisés.
- `affirmations` : champ de la source → prédicat de `catalogue/vocabulaire.json`.

Changer un manifeste annule son autorisation : il faut le réexaminer. `decouvrir ckan|frictionless URL` lit un
catalogue public et ajoute ses jeux de données comme candidats.

## Ajouter une capacité ou une IA

Un module Python suffit, activé par `ATLAS_GREFFONS="mon_module"` :

```python
from atlas.greffons import greffon

@greffon("extracteur", "lecteur-ia", version="1", ia=True)
def lire(manifeste, contenu):
    yield {"sujet": {"type": "entreprise", "nom": "…", "identifiants": {"siren": "…"}},
           "predicat": "siege", "valeur": "…", "repere": "§3", "citation": "passage exact du document"}
```

Trois sortes : `extracteur`, `analyseur`, `decouvreur`. Une lecture par IA est rejetée si sa citation n'est pas
dans le document, et n'établit jamais rien sans une lecture classique concordante. Aucun lecteur IA n'est livré.

`ressources` liste ce qui est mobilisable et à quelles conditions ; `capacites` dit ce que cela rend possible,
ce qu'il faudrait activer, et ce qui manque.

## Droit et personnes

- Aucun téléchargement sans autorisation humaine, licence connue, https, et respect de `robots.txt` (hors API documentées).
- **Personnes** : exigent base légale, finalité, durée de conservation et liste de champs. `oublier` efface partout, y compris
  le document brut, et empêche le réimport. `purger` applique les durées. Aucune source livrée n'importe de personnes.
- **Ménages** : seulement en groupes d'au moins 11, jamais un foyer isolé.
- Ces garde-fous ne remplacent pas l'avis d'un juriste avant de traiter des données personnelles.
- La base contient des données sous licences diverses : vérifiez-les avant toute **rediffusion** (ODbL et CC BY-SA
  imposent le partage à l'identique).

## Données et audit

Tout est dans `donnees/` (ou `ATLAS_DONNEES`), exclu de Git car ce dépôt est public. **Sauvegardez ce dossier** ;
un effacement de personne ne s'étend pas à vos sauvegardes.

Chaque opération est scellée dans un journal chaîné. `audit` recalcule tout. Notez de temps en temps ailleurs la
« tête du journal » et repassez-la avec `audit --tete` : c'est la seule défense contre une réécriture complète.

## Limites connues

- Une machine, un fichier SQLite : essayé à environ 44 000 affirmations, pas à des millions. Chaque `cycle` relit tout.
- Une réponse d'API = une page : pas encore de pagination ni de planification automatique.
- Formats CSV et JSON. Pas de PDF, de pages web ni de textes libres sans greffon.
- Deux orthographes d'une même valeur (« Sana'a », « Sanaa ») apparaissent comme contestées.
- Le serveur web n'a pas de connexion : il n'écoute que sur votre machine, à ne pas exposer.
- Contrôle des groupes et fournisseurs : le modèle et l'analyse existent, mais aucune source livrée ne les alimente.

## Organisation

`base` stockage et audit · `catalogue` sources, licences, capacités · `acquisition` accès réseau · `extraction`
affirmations, identité, effacement · `consolidation` connaissances · `hypotheses` analyse, décisions, résultats ·
`interrogation` lecture · `cli`, `serveur` interfaces · `greffons` extensions. Tests : `python3 -m pytest tests`.
