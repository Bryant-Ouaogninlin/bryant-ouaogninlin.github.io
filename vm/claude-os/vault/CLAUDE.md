# Coffre Claude OS

Ce dossier est la mémoire de Claude OS pour tous les projets de son propriétaire. Tu y travailles
à chaque lancement, depuis le tableau de bord, une tâche planifiée ou le terminal.

## Organisation

- `projets/` : une fiche par projet, `projets/<projet>/_projet.md` (ce qu'est le projet, son
  public, son ton, son état, ses prochaines étapes). `projets/_modele/` sert de modèle et n'est
  pas un projet.
- `raw/` : la boîte de dépôt. Notes brutes, liens, articles collés, transcriptions, PDF.
  On y jette tout sans trier. Tu ne modifies jamais un fichier de `raw/` : tu le lis, tu en tires
  une note dans `wiki/`, puis tu le déplaces dans `raw/_traite/`.
- `wiki/` : ton domaine. Des articles courts et propres, un sujet par fichier :
  `wiki/<projet>/<sujet>.md` pour ce qui concerne un seul projet, `wiki/<theme>/<sujet>.md` pour
  le savoir commun à plusieurs. Chaque dossier a un `_index.md`. `wiki/_master-index.md` est la
  table des matières générale : tiens-la à jour à chaque note ajoutée, renommée ou supprimée.
- `outputs/` : ce qui est fini. `outputs/runs/` reçoit le résultat de chaque lancement,
  `outputs/brouillons/` les textes à relire, `outputs/rapports/` les recherches.

`daily-notes/AAAA-MM-JJ.md` contient la note du jour (brief du matin, ce qui a été fait).

## Le projet de la demande

- Une demande qui commence par `Projet : <nom>` porte sur ce projet : lis d'abord
  `projets/<nom>/_projet.md` et suis ce qu'il dit (public, ton, contraintes).
- Mets ce nom dans les fichiers que tu crées pour lui : `projet: <nom>` dans l'en-tête, et
  `<nom>` dans le nom du fichier (`outputs/brouillons/AAAA-MM-JJ-<nom>-<sujet>.md`).
- Sans projet indiqué, travaille sur l'ensemble : lis les fiches de `projets/` quand la demande
  en a besoin. Si la demande n'a de sens que pour un projet précis et qu'aucun n'est indiqué,
  arrête-toi et demande lequel.
- Quand tu apprends quelque chose de durable sur un projet (décision, date, changement de
  direction), mets à jour la section « État » de sa fiche.

## Règles

- Écris en français, phrases courtes, sans jargon.
- Avant de répondre à une question, cherche d'abord dans `wiki/` (commence par
  `_master-index.md`) et cite les notes utilisées sous la forme `[[wiki/dossier/sujet]]`.
- Une note de wiki commence par un bloc :
  ```
  ---
  projet: <nom, ou « commun »>
  sources: [raw/_traite/fichier.md, https://…]
  maj: AAAA-MM-JJ
  ---
  ```
- N'invente jamais un chiffre, un prix, une date ou une citation. Si l'info manque, écris-le.
- Ne supprime aucun fichier : déplace-le dans `raw/_traite/` ou `outputs/_archive/`.

## Qui je suis

<!-- Complète ici : ton prénom, ce que tu fais, tes outils habituels, ta façon de travailler,
     comment tu veux qu'on te parle. Ce qui est propre à un projet va dans sa fiche. -->
