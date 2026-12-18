# Coffre Claude OS

Ce dossier est la mémoire de Claude OS. Tu y travailles à chaque lancement, depuis le tableau
de bord, une tâche planifiée ou le terminal.

## Les trois dossiers

- `raw/` : la boîte de dépôt. Notes brutes, liens, articles collés, transcriptions, PDF.
  On y jette tout sans trier. Tu ne modifies jamais un fichier de `raw/` : tu le lis, tu en tires
  une note dans `wiki/`, puis tu le déplaces dans `raw/_traite/`.
- `wiki/` : ton domaine. Des articles courts et propres, un sujet par fichier, rangés par thème
  (`wiki/<theme>/<sujet>.md`). Chaque thème a un `_index.md`. `wiki/_master-index.md` est la table
  des matières générale : tiens-la à jour à chaque note ajoutée, renommée ou supprimée.
- `outputs/` : ce qui est fini. `outputs/runs/` reçoit le résultat de chaque lancement,
  `outputs/brouillons/` les textes à relire, `outputs/rapports/` les recherches.

`daily-notes/AAAA-MM-JJ.md` contient la note du jour (brief du matin, ce qui a été fait).

## Règles

- Écris en français, phrases courtes, sans jargon.
- Avant de répondre à une question, cherche d'abord dans `wiki/` (commence par
  `_master-index.md`) et cite les notes utilisées sous la forme `[[wiki/theme/sujet]]`.
- Une note de wiki commence par un bloc :
  ```
  ---
  sources: [raw/_traite/fichier.md, https://…]
  maj: AAAA-MM-JJ
  ---
  ```
- N'invente jamais un chiffre, un prix ou une citation. Si l'info manque, écris-le.
- Ne supprime aucun fichier : déplace-le dans `raw/_traite/` ou `outputs/_archive/`.

## Contexte

Activité : Kinéo, création de sites web, montage vidéo et présence digitale pour les
particuliers. Ton : chaleureux, simple, concret.
<!-- Complète ici : clients en cours, offres et tarifs, outils utilisés, objectifs du trimestre. -->
