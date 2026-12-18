---
name: proposition-client
description: Transforme le brief d'un client en proposition claire (besoin, solution, étapes, délais, prix à compléter). À utiliser pour une proposition commerciale, un devis à rédiger ou la réponse à une demande client.
---

# Proposition client

Entrées : le projet qui répond (`Projet : <nom>`) et le brief du client (copié dans la demande
ou un fichier de `raw/`). Sans projet, arrête-toi et demande lequel. Lis sa fiche d'abord.

1. Relis le brief et liste ce qui manque pour chiffrer (pages, durée de vidéo, délais, contenus
   fournis…). Mets ces questions dans une section « À demander au client ».
2. Écris `outputs/brouillons/AAAA-MM-JJ-proposition-<client>.md` :
   - **Ce que vous voulez** : le besoin reformulé en 3 lignes ;
   - **Ce qu'on propose** : la solution, à partir de ce que fait le projet, en langage simple ;
   - **Les étapes** : 3 à 6 étapes avec ce que le client reçoit à chacune ;
   - **Délais** : estimation en semaines, avec ce qui la fait varier ;
   - **Prix** : laisse `[À COMPLÉTER]` sauf si les tarifs figurent dans la fiche du projet ou `wiki/` ;
   - **À demander au client**.
3. N'invente ni tarif ni référence client. Ajoute `projet: <nom>` et `statut: à relire` en haut.
4. Réponds avec la proposition.
