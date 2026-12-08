#!/usr/bin/env bash
# CapyFlix — installation (ou réinstallation) de la stack sur un serveur Linux.
#
#   ./scripts/install.sh
#
# 1. crée .env et vpn.env depuis les exemples s'ils n'existent pas ;
# 2. vérifie qu'il ne reste pas de valeur CHANGE_ME ;
# 3. crée l'arborescence des disques (torrents/, Medias/...) ;
# 4. compile Seerr et le dashboard, puis démarre la stack ;
# 5. configure les notifications Discord si des webhooks sont renseignés.
#
# Le script peut être relancé sans risque : il ne remplace rien d'existant.
set -euo pipefail

cd "$(dirname "$0")/.."

step() { printf '\n\033[1;36m› %s\033[0m\n' "$1"; }
fail() { printf '\033[1;31m✗ %s\033[0m\n' "$1" >&2; exit 1; }

step "Prérequis"
command -v docker >/dev/null || fail "Docker n'est pas installé (https://docs.docker.com/engine/install/)."
docker compose version >/dev/null 2>&1 || fail "Le plugin « docker compose » est requis."
[ -e /dev/net/tun ] || fail "/dev/net/tun est absent : le VPN ne pourra pas démarrer."

step "Fichiers de configuration"
created=0
for f in .env vpn.env; do
  if [ ! -f "$f" ]; then
    cp "$f.example" "$f"
    chmod 600 "$f"
    echo "  $f créé depuis $f.example"
    created=1
  fi
done
if [ "$created" = 1 ]; then
  echo
  echo "Renseigne .env et vpn.env (valeurs CHANGE_ME), puis relance ce script."
  exit 0
fi
if grep -nE '^[A-Z0-9_]+=CHANGE_ME' .env vpn.env; then
  fail "Il reste des valeurs CHANGE_ME ci-dessus."
fi

# shellcheck disable=SC1091
set -a; . ./.env; set +a
[ -n "${DATA_DIR:-}" ] || fail "DATA_DIR est vide dans .env."

step "Arborescence des disques"
for disk in "$DATA_DIR" ${DATA_DIR_2:+"$DATA_DIR_2"}; do
  [ -d "$disk" ] || fail "Le disque $disk n'existe pas (DATA_DIR / DATA_DIR_2)."
  for d in torrents Medias/Movies Medias/Series Medias/Music; do
    if [ ! -d "$disk/$d" ]; then
      mkdir -p "$disk/$d"
      chown "${PUID:-1000}:${PGID:-1000}" "$disk/$d" 2>/dev/null || true
      echo "  créé : $disk/$d"
    fi
  done
done
mkdir -p config/qbit_manage config/discord-progress

step "Compilation (Seerr, dashboard) — quelques minutes la première fois"
docker compose build

step "Démarrage"
docker compose config --quiet
docker compose up -d
docker compose ps --format 'table {{.Name}}\t{{.Status}}'

if grep -qE '^DISCORD_(SONARR|SONARR_PRIVATE|RADARR|SEERR)_WEBHOOK=.+' .env; then
  step "Notifications Discord"
  echo "  (Sonarr, Radarr et Seerr doivent avoir fini leur premier démarrage"
  echo "   et leurs clés API être dans .env ; sinon relance :"
  echo "   python3 scripts/setup-discord.py)"
  python3 scripts/setup-discord.py || true
fi

step "Terminé"
echo "  Dashboard : http://localhost:${DASHBOARD_PORT:-3000}"
echo "  Suite de la configuration : README.md, section « Premier démarrage »."
