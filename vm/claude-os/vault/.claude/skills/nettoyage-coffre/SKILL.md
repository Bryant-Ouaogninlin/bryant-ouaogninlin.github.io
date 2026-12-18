---
name: nettoyage-coffre
description: Range le coffre. Transforme les fichiers déposés dans raw/ en notes de wiki propres, met à jour les index et signale les doublons. À utiliser quand on demande de ranger, trier ou nettoyer le coffre ou raw/.
---

# Nettoyage du coffre

1. Liste les fichiers de `raw/` (sauf `LISEZMOI.md` et le dossier `raw/_traite/`). S'il n'y en a
   aucun, passe directement à l'étape 5.
2. Pour chaque fichier :
   - lis-le et repère le ou les sujets qu'il traite ;
   - cherche dans `wiki/_master-index.md` si une note existe déjà sur ce sujet :
     si oui, complète-la (n'écrase rien d'utile) ; sinon, crée `wiki/<theme>/<sujet>.md` ;
   - chaque note suit le format de `CLAUDE.md` (bloc `sources` + `maj`), 300 mots maximum,
     avec une section « À retenir » de 3 points.
3. Mets à jour le `_index.md` de chaque thème touché et `wiki/_master-index.md`.
4. Déplace chaque fichier traité dans `raw/_traite/` (`mkdir -p raw/_traite` puis `mv`).
5. Parcours `wiki/` : signale les notes en double, les liens `[[…]]` cassés et les notes sans
   source. Corrige les liens cassés évidents, liste le reste sans le modifier.
6. Termine par un compte rendu court : fichiers traités, notes créées, notes complétées,
   problèmes restants.
