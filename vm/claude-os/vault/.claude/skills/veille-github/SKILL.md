---
name: veille-github
description: Regarde les dépôts GitHub tendance du moment et garde ceux qui peuvent servir à Kinéo (sites web, vidéo, IA, auto-hébergement). À utiliser pour la veille GitHub ou les dépôts tendance.
---

# Veille GitHub

1. Ouvre https://github.com/trending?since=weekly et
   https://github.com/trending?since=weekly&spoken_language_code=fr si utile.
2. Garde au plus 8 dépôts liés à : création de sites, montage vidéo, outils d'IA,
   automatisation, auto-hébergement. Ignore le reste.
3. Pour chacun : nom, une phrase sur ce qu'il fait, étoiles, licence, et « utile pour Kinéo ? »
   (oui / peut-être / non, avec la raison en une ligne). Signale les outils de sécurité offensive
   en rappelant qu'ils ne s'utilisent que sur ses propres systèmes.
4. Écris le tout dans `raw/veille-github-AAAA-MM-JJ.md` (le prochain nettoyage le rangera)
   et réponds avec le tableau.
