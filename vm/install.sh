#!/usr/bin/env bash
# Installe Claude OS et les outils choisis sur Ubuntu 22.04/24.04, Debian 12 ou Kali Linux.
#
#   ./install.sh                  menu : liste les modules
#   ./install.sh claude-os        un module
#   ./install.sh docker arcane    plusieurs modules
#   ./install.sh tout             base + docker + claude + claude-os + arcane + mailflare + artex
#
# Lance-le avec ton utilisateur normal (pas root) : il demande sudo quand il en a besoin.
# On peut le relancer sans risque : chaque module saute ce qui est déjà fait.
set -euo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS_HOME="${CLAUDE_OS_HOME:-$HOME/claude-os}"
STACKS=/opt/stacks
DASH_PORT="${CLAUDE_OS_PORT:-7777}"

bleu()  { printf '\n\033[1;38;5;173m==> %s\033[0m\n' "$*"; }
info()  { printf '    %s\n' "$*"; }
alerte(){ printf '\033[1;33m    ! %s\033[0m\n' "$*"; }
stop()  { printf '\033[1;31mErreur : %s\033[0m\n' "$*" >&2; exit 1; }
a()     { command -v "$1" >/dev/null 2>&1; }
secret(){ openssl rand -hex "${1:-32}"; }

[ "$(id -u)" -ne 0 ] || stop "lance ce script avec ton utilisateur normal, pas en root (il utilise sudo)."
a apt-get || stop "ce script vise Ubuntu, Debian ou Kali (apt-get introuvable)."
DISTRO="$(. /etc/os-release 2>/dev/null && echo "${ID:-}")"
kali() { [ "$DISTRO" = kali ]; }
bureau() { [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; }

docker_cmd() { if docker info >/dev/null 2>&1; then docker "$@"; else sudo docker "$@"; fi; }
pile()       { a docker || stop "installe d'abord le module docker."
               sudo mkdir -p "$STACKS/$1" && sudo chown "$USER": "$STACKS" "$STACKS/$1"; }

# ---------------------------------------------------------------- base
m_base() {
  bleu "Base : paquets, pare-feu, mises à jour automatiques"
  sudo apt-get update -qq
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
    ca-certificates curl git openssl ufw unattended-upgrades python3 python3-venv python3-pip jq >/dev/null
  sudo dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true
  if kali; then
    info "Kali : pare-feu laissé tel quel (ufw bloquerait tes écoutes de tests). Les interfaces du kit"
    info "n'écoutent que sur 127.0.0.1 : elles ne sont pas joignables depuis le réseau."
  elif ! sudo ufw status | grep -q "Status: active"; then
    sudo ufw default deny incoming >/dev/null
    sudo ufw default allow outgoing >/dev/null
    sudo ufw allow OpenSSH >/dev/null
    sudo ufw --force enable >/dev/null
    info "Pare-feu actif : seul SSH est ouvert. Les tableaux de bord passent par un tunnel SSH."
  else
    info "Pare-feu déjà actif."
  fi
  alerte "Docker contourne ufw pour les ports publiés : ce kit publie ses interfaces sur 127.0.0.1 seulement."
}

# ---------------------------------------------------------------- docker
m_docker() {
  bleu "Docker Engine + Compose"
  if a docker && docker compose version >/dev/null 2>&1; then
    info "Déjà installé : $(docker --version)"
  elif kali; then
    # get.docker.com refuse Kali : on prend le dépôt Docker pour Debian (méthode de la doc Kali).
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gnupg >/dev/null
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/debian/gpg | sudo gpg --dearmor --yes -o /etc/apt/keyrings/docker.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian bookworm stable" \
      | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update -qq
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin >/dev/null
    sudo systemctl enable --now docker >/dev/null 2>&1
  else
    curl -fsSL https://get.docker.com -o /tmp/get-docker.sh
    sudo sh /tmp/get-docker.sh
    rm -f /tmp/get-docker.sh
  fi
  sudo usermod -aG docker "$USER"
  sudo mkdir -p "$STACKS" && sudo chown "$USER": "$STACKS"
  info "Tu es dans le groupe docker : reconnecte-toi (ou « newgrp docker ») pour l'utiliser sans sudo."
}

# ---------------------------------------------------------------- claude
m_claude() {
  bleu "Claude Code"
  if a claude || [ -x "$HOME/.local/bin/claude" ]; then
    info "Déjà installé."
  else
    curl -fsSL https://claude.ai/install.sh | bash
  fi
  grep -q '.local/bin' "$HOME/.bashrc" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
  export PATH="$HOME/.local/bin:$PATH"
  info "Connexion : lance « claude » une fois dans un terminal et suis /login (abonnement Pro/Max)."
  info "Ou, avec une clé d'API : ajoute ANTHROPIC_API_KEY dans $OS_HOME/data/env (voir README)."
}

# ---------------------------------------------------------------- claude-os
m_claude_os() {
  bleu "Claude OS : coffre, skills, tableau de bord, tâches planifiées"
  mkdir -p "$OS_HOME/data"
  if [ -d "$OS_HOME/vault" ]; then
    info "Coffre existant gardé : seules les skills et fichiers absents sont ajoutés."
    cp -rn "$KIT/claude-os/vault/." "$OS_HOME/vault/"
  else
    cp -r "$KIT/claude-os/vault" "$OS_HOME/vault"
  fi
  rm -rf "$OS_HOME/dashboard" && cp -r "$KIT/claude-os/dashboard" "$OS_HOME/dashboard"
  ( cd "$OS_HOME/vault" && { [ -d .git ] || { git init -q && git add -A && git -c user.name=claude-os -c user.email=claude-os@localhost commit -qm "Coffre initial"; }; } )

  [ -f "$OS_HOME/data/config.json" ] || echo '{"cap_h5": null, "cap_d7": null}' > "$OS_HOME/data/config.json"
  [ -f "$OS_HOME/data/env" ] || cat > "$OS_HOME/data/env" <<EOF
# Variables du tableau de bord Claude OS (lu par systemd et par cron).
CLAUDE_OS_VAULT=$OS_HOME/vault
CLAUDE_OS_DATA=$OS_HOME/data
CLAUDE_OS_HOST=127.0.0.1
CLAUDE_OS_PORT=$DASH_PORT
CLAUDE_OS_TOKEN=$(secret 16)
# ANTHROPIC_API_KEY=   (seulement si tu n'utilises pas /login)
EOF
  chmod 600 "$OS_HOME/data/env"

  sudo tee /etc/systemd/system/claude-os.service >/dev/null <<EOF
[Unit]
Description=Tableau de bord Claude OS
After=network-online.target

[Service]
User=$USER
WorkingDirectory=$OS_HOME/dashboard
EnvironmentFile=$OS_HOME/data/env
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/usr/bin/python3 $OS_HOME/dashboard/server.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
  sudo systemctl daemon-reload
  sudo systemctl enable --now claude-os >/dev/null 2>&1
  sudo systemctl restart claude-os

  # Tâches planifiées (cron) : brief du matin et nettoyage hebdomadaire.
  local run="set -a; . $OS_HOME/data/env; set +a; PATH=$HOME/.local/bin:\$PATH /usr/bin/python3 $OS_HOME/dashboard/server.py --run"
  ( crontab -l 2>/dev/null | grep -v '# claude-os' || true
    echo "30 7 * * * $run brief-du-matin >/dev/null 2>&1 # claude-os"
    echo "0 22 * * 0 $run nettoyage-coffre >/dev/null 2>&1 # claude-os"
  ) | crontab -
  info "Coffre : $OS_HOME/vault  ·  tâches cron : brief 07:30 chaque jour, nettoyage dimanche 22:00"
}

# ---------------------------------------------------------------- arcane
m_arcane() {
  bleu "Arcane (gestion Docker)"
  pile arcane
  cp "$KIT/stacks/arcane/compose.yaml" "$STACKS/arcane/compose.yaml"
  [ -f "$STACKS/arcane/.env" ] || printf 'ARCANE_ENCRYPTION_KEY=%s\nTZ=Europe/Paris\n' "$(secret 16)" > "$STACKS/arcane/.env"
  chmod 600 "$STACKS/arcane/.env"
  ( cd "$STACKS/arcane" && docker_cmd compose up -d )
}

# ---------------------------------------------------------------- mailflare
m_mailflare() {
  bleu "Mailflare (mail, agenda, drive)"
  pile mailflare
  cp "$KIT/stacks/mailflare/compose.yaml" "$STACKS/mailflare/compose.yaml"
  if [ ! -f "$STACKS/mailflare/.env.docker" ]; then
    curl -fsSL https://raw.githubusercontent.com/coworkinc/mailflare/main/.env.docker.example \
      -o "$STACKS/mailflare/.env.docker"
    chmod 600 "$STACKS/mailflare/.env.docker"
    alerte "Mailflare a besoin de TON domaine : complète $STACKS/mailflare/.env.docker"
    alerte "(APP_URL, MAIL_HOSTNAME, SMTP_URL pour l'envoi) puis : cd $STACKS/mailflare && docker compose up -d"
    alerte "Port 25 : à ouvrir (sudo ufw allow 25/tcp) et souvent à débloquer chez l'hébergeur."
    return
  fi
  ( cd "$STACKS/mailflare" && docker_cmd compose up -d )
}

# ---------------------------------------------------------------- artex
m_artex() {
  bleu "ARTEX (tests d'intrusion par IA)"
  alerte "ARTEX attaque vraiment les cibles qu'on lui donne : uniquement tes propres systèmes,"
  alerte "ou ceux pour lesquels tu as une autorisation écrite. Le reste est illégal."
  pile artex
  ( cd "$STACKS/artex"
  curl -fsSLO https://raw.githubusercontent.com/BaaRai/ARTEX/main/docker-compose.ghcr.yml
  if [ ! -f .env ]; then
    curl -fsSL https://raw.githubusercontent.com/BaaRai/ARTEX/main/.env.example -o .env
    sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(secret 24)|; s|^ARTEX_RUNNER_TOKEN=.*|ARTEX_RUNNER_TOKEN=$(secret 32)|" .env
    chmod 600 .env
  fi
  docker_cmd compose -f docker-compose.ghcr.yml --profile build-only pull
  docker_cmd compose -f docker-compose.ghcr.yml up -d
  )
  info "Jeton de première connexion : cd $STACKS/artex && docker compose -f docker-compose.ghcr.yml logs artex | grep 'Setup token'"
}

# ---------------------------------------------------------------- minimind
m_minimind() {
  bleu "MiniMind (petit modèle de langue)"
  local dir="$HOME/minimind"
  [ -d "$dir" ] || git clone --depth 1 https://github.com/jingyaogong/minimind "$dir"
  python3 -m venv "$dir/.venv"
  "$dir/.venv/bin/pip" install -q --upgrade pip
  if a nvidia-smi; then
    info "GPU NVIDIA détecté : PyTorch avec CUDA."
    "$dir/.venv/bin/pip" install -q torch
  else
    alerte "Pas de GPU : PyTorch version CPU. Discuter avec le modèle marche, l'entraîner sera très lent."
    "$dir/.venv/bin/pip" install -q torch --index-url https://download.pytorch.org/whl/cpu
  fi
  "$dir/.venv/bin/pip" install -q -r "$dir/requirements.txt"
  if [ ! -d "$dir/minimind-3" ]; then
    ( cd "$dir" && .venv/bin/modelscope download --model gongjy/minimind-3 --local_dir ./minimind-3 ) \
      || alerte "Téléchargement du modèle raté : réessaie avec la commande du README de MiniMind."
  fi
  info "Tester : cd $dir && .venv/bin/python eval_llm.py --load_from ./minimind-3"
}

# ---------------------------------------------------------------- ignorés
m_localsend() {
  bleu "LocalSend"
  if kali && bureau; then
    local arch url
    case "$(dpkg --print-architecture)" in amd64) arch=x86-64 ;; arm64) arch=arm-64 ;; *) arch=none ;; esac
    url="$(curl -fsSL https://api.github.com/repos/localsend/localsend/releases/latest \
      | jq -r --arg a "linux-$arch.deb" '.assets[] | select(.name | endswith($a)) | .browser_download_url' | head -1)"
    [ -n "$url" ] || { alerte "Paquet LocalSend introuvable pour ton processeur : voir localsend.org"; return; }
    curl -fsSL "$url" -o /tmp/localsend.deb
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq /tmp/localsend.deb >/dev/null
    rm -f /tmp/localsend.deb
    info "LocalSend installé (menu des applications). Il doit être ouvert sur les deux appareils."
    return
  fi
  alerte "LocalSend est une appli de bureau (envoi de fichiers sur le réseau local) : elle n'a pas"
  alerte "d'intérêt sur une VM sans écran. Installe-la sur ton ordinateur et ton téléphone : localsend.org"
}
m_scrcpy() {
  bleu "scrcpy"
  if kali && bureau; then
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq scrcpy adb >/dev/null
    info "Active le débogage USB sur le téléphone, branche-le, puis tape « scrcpy »."
    info "Kali en VM : passe le téléphone USB à la VM (menu Périphériques > USB de VirtualBox/VMware)."
    return
  fi
  alerte "scrcpy affiche et pilote un téléphone Android branché en USB : il lui faut un écran et le"
  alerte "téléphone. Installe-le sur ton ordinateur (Windows : winget install Genymobile.scrcpy)."
}

# ---------------------------------------------------------------- récap
recap() {
  local ip; ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  if kali; then
    bleu "Terminé."
    info "Sur cette machine même : ouvre directement les adresses ci-dessous."
    info "Depuis un autre ordinateur, ouvre d'abord un tunnel SSH :"
  else
    bleu "Terminé. Accès depuis TON ordinateur (tunnel SSH) :"
  fi
  info "ssh -L $DASH_PORT:127.0.0.1:$DASH_PORT -L 3552:127.0.0.1:3552 -L 3000:127.0.0.1:3000 -L 8787:127.0.0.1:8787 $USER@${ip:-IP_DE_LA_VM}"
  info "puis ouvre :"
  [ -f "$OS_HOME/data/env" ] && info "  Claude OS   http://localhost:$DASH_PORT/?token=$(grep ^CLAUDE_OS_TOKEN= "$OS_HOME/data/env" | cut -d= -f2)"
  [ -d "$STACKS/arcane" ]    && info "  Arcane      http://localhost:3552"
  [ -d "$STACKS/mailflare" ] && info "  Mailflare   http://localhost:3000/setup"
  [ -d "$STACKS/artex" ]     && info "  ARTEX       http://localhost:8787"
}

usage() {
  cat <<EOF
Modules : base docker claude claude-os arcane mailflare artex minimind localsend scrcpy
          tout = base docker claude claude-os arcane mailflare artex
          kali = tout + localsend + scrcpy (Kali avec bureau)
Exemple : ./install.sh tout   puis, si tu veux : ./install.sh minimind
EOF
}

[ $# -gt 0 ] || { usage; exit 0; }
mods=()
for m in "$@"; do
  case "$m" in
    tout|all) mods+=(base docker claude claude-os arcane mailflare artex) ;;
    kali) mods+=(base docker claude claude-os arcane mailflare artex localsend scrcpy) ;;
    base|docker|claude|claude-os|arcane|mailflare|artex|minimind|localsend|scrcpy) mods+=("$m") ;;
    *) usage; stop "module inconnu : $m" ;;
  esac
done
for m in "${mods[@]}"; do "m_${m//-/_}"; done
recap
