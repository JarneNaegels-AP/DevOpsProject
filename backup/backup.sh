#!/usr/bin/env bash
# Nachtelijke backup van DevOpsProject:
# databasedumps + volumes -> restic (lokaal, en optioneel extern), versleuteld.
set -euo pipefail

ROOT="${ROOT:-/home/azureuser/DevOpsProject}"
CONF="${CONF:-/etc/devopsproject-backup.env}"
STAGE=/var/backups/devopsproject/dumps
VOL=/var/lib/docker/volumes

set -a
# shellcheck disable=SC1090
source "$CONF"
set +a

log() { echo "[$(date '+%F %T')] $*"; }

notify() {  # meldt aan Uptime Kuma (push-monitor) via het interne Docker-netwerk
  [ -n "${PUSH_URL:-}" ] || return 0
  docker exec traefik wget -qO- "${PUSH_URL}?status=$1&msg=$2" >/dev/null 2>&1 || true
}

occ() { docker exec -u www-data nextcloud php occ "$@"; }

on_exit() {
  rc=$?
  occ maintenance:mode --off >/dev/null 2>&1 || true
  if [ "$rc" -ne 0 ]; then
    log "MISLUKT (exitcode $rc)"
    notify down FAILED
  fi
}
trap on_exit EXIT

mkdir -p "$STAGE"
chmod 700 "$STAGE"

dump() {  # dump <naam> <commando...>
  local name="$1"; shift
  log "dump $name"
  "$@" > "$STAGE/$name.dump.tmp"
  [ -s "$STAGE/$name.dump.tmp" ]          # een lege dump is een fout
  mv "$STAGE/$name.dump.tmp" "$STAGE/$name.dump"
}

PGDUMP='pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'

log "Nextcloud in onderhoudsmodus"
occ maintenance:mode --on >/dev/null

dump nextcloud docker exec nextcloud-db sh -c "$PGDUMP"
dump kosten    docker exec kosten-db sh -c "$PGDUMP"
dump authentik docker compose -f "$ROOT/auth/compose.yml" exec -T postgresql sh -c "$PGDUMP"

PATHS=()
for p in \
  "$STAGE" \
  "$VOL/devopsproject_nextcloud_data/_data" \
  "$VOL/devopsproject_jellyfin_config/_data" \
  "$VOL/devopsproject_uptime_kuma_data/_data" \
  "$ROOT/auth/data" "$ROOT/auth/certs" "$ROOT/proxy/letsencrypt" \
  "$ROOT/.env" "$ROOT/auth/.env"; do
  if [ -e "$p" ]; then PATHS+=("$p"); else log "waarschuwing: $p bestaat niet"; fi
done

REPOS=("$RESTIC_REPOSITORY_LOCAL")
if [ -n "${RESTIC_REPOSITORY_REMOTE:-}" ]; then
  REPOS+=("$RESTIC_REPOSITORY_REMOTE")
else
  log "waarschuwing: geen externe bestemming ingesteld, alleen lokale backup"
fi

for REPO in "${REPOS[@]}"; do
  log "restic backup -> $REPO"
  restic -r "$REPO" backup "${PATHS[@]}" --tag nightly --host devopsproject --exclude-caches
  restic -r "$REPO" forget --tag nightly --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
  if [ "$(date +%u)" = 7 ]; then
    log "wekelijkse integriteitscontrole -> $REPO"
    restic -r "$REPO" check --read-data-subset=5%
  fi
done

occ maintenance:mode --off >/dev/null
log "Backup geslaagd"
notify up OK
