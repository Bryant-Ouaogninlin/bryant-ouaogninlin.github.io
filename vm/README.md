# Kit Claude OS : Windows, Kali et VM Linux

Trois façons d'installer, selon la machine :

| Machine | Comment | Section |
| --- | --- | --- |
| **PC Windows 10/11** | double-clic sur `windows\Installer-Claude-OS.cmd` → appli « Claude OS » | [Windows](#windows) |
| **Kali Linux** | `./install.sh kali` | [Kali](#kali) |
| **VM Ubuntu / Debian** | `./install.sh tout` | sections 1 à 5 |

Le kit installe :

| Module | Ce que c'est | Accès |
| --- | --- | --- |
| `claude-os` | Claude Code + un coffre mémoire (`raw/`, `wiki/`, `outputs/`) + des fiches projet + 7 skills + un tableau de bord pour les lancer en un clic | `http://localhost:7777` |
| `arcane` | Tableau de bord pour gérer les conteneurs Docker | `http://localhost:3552` |
| `mailflare` | Mail sur ton domaine, agenda, drive | `http://localhost:3000/setup` |
| `artex` | IA qui teste la sécurité de **tes propres** applis | `http://localhost:8787` |
| `minimind` | Petit modèle de langue à faire tourner ou entraîner | terminal |

LocalSend et scrcpy sont des applis de bureau (écran, USB, réseau local) : elles s'installent
sous Windows et sur Kali avec bureau, pas sur une VM serveur.

## Windows

1. Télécharge le kit : sur GitHub, branche `claude/nice-pascal-mlsjh3`, bouton **Code →
   Download ZIP**, puis extrais le ZIP.
2. Ouvre `vm\windows` et double-clique sur **`Installer-Claude-OS.cmd`**. Si Windows affiche
   « Windows a protégé votre ordinateur », clique sur « Informations complémentaires » puis
   « Exécuter quand même ».
3. Choisis dans le menu (par exemple `1 2 3` pour Claude OS, LocalSend et scrcpy). Windows te
   demandera d'autoriser chaque installation.
4. Ouvre un terminal, tape `claude`, puis `/login` (une seule fois).
5. Ouvre l'appli **Claude OS** depuis le bureau ou le menu Démarrer : le tableau de bord s'ouvre
   dans sa propre fenêtre.

Ce que fait l'installateur : il installe Git, Python et Claude Code avec winget, copie le coffre
dans `C:\Users\<toi>\claude-os\vault`, crée le raccourci et trois tâches planifiées
(serveur à l'ouverture de session, brief à 7 h 30, nettoyage le dimanche à 22 h, si le PC est
allumé). Rien n'est ouvert sur le réseau : le serveur n'écoute que sur ton PC.

Modules Docker (Arcane, Mailflare, ARTEX) : installe d'abord `4` (Docker Desktop), redémarre si
demandé, ouvre Docker Desktop une fois, puis relance l'installateur avec `5`, `6` ou `7`.
ARTEX utilise le fichier `docker-compose.desktop.yml` de son dépôt, nécessaire sous Docker Desktop.
Mailflare sur un PC à la maison sert à essayer : les fournisseurs d'accès bloquent la réception
de courrier.

Pour retirer l'appli : relance l'installateur et choisis `D` (ton coffre est gardé).

## Kali

```bash
git clone -b claude/nice-pascal-mlsjh3 https://github.com/Bryant-Ouaogninlin/bryant-ouaogninlin.github.io.git claude-os-kit
cd claude-os-kit/vm
./install.sh kali
```

Différences avec Ubuntu :
- Docker vient du dépôt officiel Docker pour Debian (l'installateur automatique de Docker
  refuse Kali), comme le recommande la documentation de Kali.
- Le pare-feu n'est pas activé : il bloquerait les écoutes dont tu as besoin pour tes tests.
  Les interfaces du kit n'écoutent de toute façon que sur 127.0.0.1.
- Avec un bureau, LocalSend et scrcpy sont installés. Si Kali tourne dans une VM, passe le
  téléphone USB à la VM pour scrcpy.
- Si tu es directement sur Kali, pas besoin de tunnel : ouvre `http://localhost:7777/?token=…`.

## 1. La VM (Ubuntu / Debian)

- Ubuntu 24.04 ou 22.04 (Debian 12 marche aussi), accès SSH avec un utilisateur qui a `sudo`.
- Pour `claude-os` + `arcane` + `mailflare` : 2 vCPU, 4 Go de RAM, 40 Go de disque.
- Avec `artex` : 4 vCPU, 8 Go de RAM, 60 Go.
- `minimind` : pour discuter avec le modèle, un CPU suffit. Pour l'entraîner, il faut un GPU
  NVIDIA (environ 2 h sur une RTX 3090).

## 2. Installer

Sur la VM :

```bash
git clone -b claude/nice-pascal-mlsjh3 https://github.com/Bryant-Ouaogninlin/bryant-ouaogninlin.github.io.git claude-os-kit
cd claude-os-kit/vm
./install.sh tout          # base, docker, claude, claude-os, arcane, mailflare, artex
./install.sh minimind      # en option
```

Tu peux aussi installer module par module : `./install.sh base docker claude claude-os`.
Le script peut être relancé : il ne refait pas ce qui est déjà en place et ne touche pas à
ton coffre existant.

Ensuite, une seule fois, connecte Claude Code à ton compte :

```bash
claude            # puis /login, et quitte avec /exit
```

Sans abonnement Pro ou Max, mets plutôt une clé d'API dans `~/claude-os/data/env`
(`ANTHROPIC_API_KEY=…`) puis `sudo systemctl restart claude-os`.

## 3. Ouvrir les tableaux de bord

Rien n'est ouvert sur internet : le pare-feu ne laisse passer que SSH, et chaque interface
n'écoute que sur la VM. Depuis **ton ordinateur**, ouvre un tunnel SSH (la commande exacte,
avec l'adresse de ta VM, s'affiche à la fin de l'installation) :

```bash
ssh -L 7777:127.0.0.1:7777 -L 3552:127.0.0.1:3552 -L 3000:127.0.0.1:3000 -L 8787:127.0.0.1:8787 toi@IP_DE_LA_VM
```

Garde ce terminal ouvert, puis va sur `http://localhost:7777/?token=…` (le jeton est dans
`~/claude-os/data/env`, ligne `CLAUDE_OS_TOKEN`, et la fin de l'installation l'affiche).

## 4. Utiliser Claude OS

- **Déposer** : mets tes notes, articles, comptes rendus dans `~/claude-os/vault/raw/`
  (par `scp`, ou en les collant dans un fichier).
- **Ranger** : bouton « Nettoyage du coffre ». Claude en fait des notes propres dans `wiki/`,
  tient l'index à jour et range les fichiers traités dans `raw/_traite/`.
- **Produire** : les skills écrivent dans `outputs/` (rapports, brouillons, proposition client).
  Chaque lancement est aussi gardé dans `outputs/runs/`.
- **Automatique** : le brief du matin tourne chaque jour à 7 h 30, le nettoyage le dimanche à
  22 h (`crontab -l` pour voir, `crontab -e` pour changer).
- **Lire le coffre dans Obsidian** : le coffre est un dossier Markdown. Synchronise-le avec ton
  ordinateur (Syncthing, ou `git` : il est déjà initialisé) et ouvre-le comme coffre Obsidian.

**Vue en direct** : pendant un lancement, l'appli montre chaque action de Claude au fil de l'eau
(fichiers lus et écrits, recherches web, commandes), sur une frise et dans une liste, puis le
résultat mis en forme. Sous le résultat, « Continuer la conversation » envoie une réponse à
Claude dans la même session. Clique sur un lancement passé pour le revoir. Le bouton
**explorer** ouvre les fichiers du coffre pour les lire et les modifier ; **Fiche** ouvre la fiche
du projet choisi, **+ Projet** en crée un à partir du modèle. Le panneau **Activité** compte les
actions de Claude par type et les lancements par projet sur 30 jours.

**Tes projets** : chaque projet a sa fiche, `~/claude-os/vault/projets/<nom>/_projet.md`
(ce que c'est, pour qui, le ton, où il en est, les prochaines étapes). Pour en ajouter un,
copie le dossier `projets/_modele/` sous un nom court (`projets/mon-jeu/`) et remplis la fiche.
Il apparaît aussitôt dans le sélecteur **Projet** du tableau de bord (recharge la page). Une
fiche d'exemple `projets/kineo/` est fournie : complète-la.

Quand un projet est choisi, Claude lit sa fiche avant de travailler, et les fichiers produits
portent son nom. Avec « Tous les projets », Claude travaille sur l'ensemble. En ligne de
commande : `server.py --run <skill> <projet>`.

Les skills de départ :

| Domaine | Skill | Rôle |
| --- | --- | --- |
| Mémoire | Nettoyage du coffre | `raw/` → `wiki/`, index, liens cassés |
| Mémoire | État du wiki | Ce que le wiki sait, ce qui manque |
| Productivité | Brief du matin | Note du jour : prochaine étape de chaque projet, 3 priorités |
| Productivité | Point projet | Où en est un projet, ce qui bloque ; met sa fiche à jour |
| Recherche | Recherche approfondie | Rapport sourcé + note de wiki |
| Recherche | Veille GitHub | Dépôts tendance utiles à tes projets |
| Recherche | Question au wiki | Réponse appuyée sur tes notes |
| Contenu | Brouillon de post | Instagram, TikTok ou LinkedIn, au ton du projet |
| Clients | Proposition client | Brief → proposition à compléter |

**Ajouter une skill** : crée `~/claude-os/vault/.claude/skills/<nom>/SKILL.md` (copie une
skill existante pour le format), puis ajoute une entrée dans
`~/claude-os/dashboard/skills.json` et `sudo systemctl restart claude-os`. Complète aussi la
section « Qui je suis » de `~/claude-os/vault/CLAUDE.md` et les fiches de tes projets : plus
elles sont précises, meilleurs sont les résultats.

**Compteurs de jetons** : ils additionnent ce que Claude Code a consommé sur la VM (lu dans
`~/.claude/projects`). Anthropic ne publie pas les plafonds exacts des abonnements : pour
afficher une jauge, mets tes propres repères dans `~/claude-os/data/config.json`, par exemple
`{"cap_h5": 5000000, "cap_d7": 60000000}`.

**Ce que Claude peut faire lors d'un lancement en un clic** : lire et écrire dans le coffre,
chercher sur le web, et seulement `mkdir`, `mv` et `ls` dans le terminal. Toute autre commande
est refusée. Pour aller plus loin, utilise `claude` directement dans un terminal.

## 5. Notes par outil

**Arcane** : à la première visite, crée le compte administrateur. Le dossier `/opt/stacks`
(où sont les autres outils) apparaît dans Arcane, tu peux les gérer de là.

**Mailflare** : il lui faut ton domaine. Le premier passage télécharge
`/opt/stacks/mailflare/.env.docker` et s'arrête. Remplis au minimum `APP_URL`,
`MAIL_HOSTNAME` et `SMTP_URL` (ou une autre méthode d'envoi), puis :

```bash
cd /opt/stacks/mailflare && docker compose up -d
```

Pour recevoir du courrier : ouvre le port 25 (`sudo ufw allow 25/tcp`), vérifie que ton
hébergeur ne le bloque pas, et crée les enregistrements MX, SPF et DMARC indiqués dans
l'appli. Pour l'utiliser hors de la VM, mets un reverse proxy HTTPS devant (Caddy, par exemple)
et `TRUST_PROXY=1`. Guide complet : `docs/deploy-docker.md` du dépôt coworkinc/mailflare.

**ARTEX** : premier accès avec le jeton affiché par
`cd /opt/stacks/artex && docker compose -f docker-compose.ghcr.yml logs artex | grep "Setup token"`.
Ajoute ensuite une clé de modèle (Anthropic ou autre) dans ses réglages. **Ne le pointe que sur
des systèmes qui t'appartiennent ou pour lesquels tu as une autorisation écrite.** Tester le
site ou le serveur de quelqu'un d'autre sans accord est illégal.

**MiniMind** : `cd ~/minimind && .venv/bin/python eval_llm.py --load_from ./minimind-3` pour
discuter avec le modèle téléchargé. L'entraînement (`trainer/`) est décrit dans le README du
dépôt jingyaogong/minimind ; prévois une VM avec GPU.

## Mettre à jour

```bash
cd ~/claude-os-kit && git pull && cd vm && ./install.sh claude-os     # tableau de bord et nouvelles skills
cd /opt/stacks/arcane && docker compose pull && docker compose up -d
```

Pour Mailflare et ARTEX, suis la section « mise à jour » de leur README : ARTEX demande parfois
de fusionner son fichier compose avant de mettre l'image à jour.
