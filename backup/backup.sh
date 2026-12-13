#!/usr/bin/env bash

set -Eeuo pipefail
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="${CONF:-/etc/devopsproject-backup.env}"
STAGE="/var/backups/devopsproject/dumps"

NEXTCLOUD_MAINTENANCE=false

log() {
    echo "[$(date '+%F %T')] $*"
}

# --------------------------------------------------
# Uptime Kuma notificatie
# --------------------------------------------------

notify() {
    local status="$1"
    local message="$2"
    local response
    local http_code

    if [[ -z "${PUSH_URL:-}" ]]; then
        log "FOUT: PUSH_URL ontbreekt"
        return 1
    fi

    log "Uptime Kuma heartbeat versturen: $status"

    if response=$(curl --silent --show-error \
        --max-time 15 \
        --get \
        --data-urlencode "status=$status" \
        --data-urlencode "msg=$message" \
        --write-out "\nHTTP_STATUS:%{http_code}" \
        "$PUSH_URL"); then

        http_code="${response##*HTTP_STATUS:}"

        if [[ "$http_code" =~ ^2[0-9][0-9]$ ]]; then
            log "Uptime Kuma heartbeat succesvol (HTTP $http_code)"
            return 0
        fi

        log "FOUT: Uptime Kuma antwoordde met HTTP $http_code"
        return 1
    else
        log "FOUT: Uptime Kuma heartbeat kon niet worden verzonden"
        return 1
    fi
}

# --------------------------------------------------
# Nextcloud OCC
# --------------------------------------------------

occ() {
    docker exec -u www-data nextcloud php occ "$@"
}

# --------------------------------------------------
# Cleanup
# --------------------------------------------------

cleanup() {
    local rc=$?
    trap - EXIT

    if [[ "$NEXTCLOUD_MAINTENANCE" == true ]]; then
        log "Nextcloud onderhoudsmodus uitschakelen"

        if ! occ maintenance:mode --off; then
            log "FOUT: Nextcloud kon niet uit onderhoudsmodus"
            rc=1
        fi
    fi

    rm -rf "$STAGE"

    if [[ "$rc" -eq 0 ]]; then
        log "BACKUP SUCCESVOL"
        notify up "DevOpsProject backup succesvol" || true
    else
        log "BACKUP MISLUKT (exitcode $rc)"
        notify down "DevOpsProject backup mislukt" || true
    fi

    exit "$rc"
}

# --------------------------------------------------
# Database dump
# --------------------------------------------------

dump_database() {
    local name="$1"
    shift

    log "Database dump: $name"

    "$@" > "$STAGE/$name.dump.tmp"

    if [[ ! -s "$STAGE/$name.dump.tmp" ]]; then
        log "FOUT: lege database dump: $name"
        return 1
    fi

    mv "$STAGE/$name.dump.tmp" "$STAGE/$name.dump"
}

# --------------------------------------------------
# Docker volumes
# --------------------------------------------------

get_volume() {
    local name="$1"
    local path

    path="$(docker volume inspect \
        --format '{{ .Mountpoint }}' "$name")"

    if [[ ! -d "$path" ]]; then
        log "FOUT: volume ontbreekt: $name"
        return 1
    fi

    printf '%s\n' "$path"
}

# --------------------------------------------------
# Configuratie
# --------------------------------------------------

if [[ ! -f "$CONF" ]]; then
    echo "Configuratie ontbreekt: $CONF"
    exit 1
fi

set -a
source "$CONF"
set +a

: "${RESTIC_PASSWORD:?RESTIC_PASSWORD ontbreekt}"
: "${RESTIC_REPOSITORY_LOCAL:?RESTIC_REPOSITORY_LOCAL ontbreekt}"

export RESTIC_PASSWORD

for cmd in docker restic curl; do
    command -v "$cmd" >/dev/null || {
        log "FOUT: $cmd niet geïnstalleerd"
        exit 1
    }
done

cd "$ROOT"

for file in .env auth/.env compose.yaml auth/compose.yml; do
    [[ -f "$ROOT/$file" ]] || {
        log "FOUT: bestand ontbreekt: $file"
        exit 1
    }
done

[[ -d "$ROOT/media" ]] || {
    log "FOUT: Jellyfin media-map ontbreekt"
    exit 1
}

# --------------------------------------------------
# Voorbereiding
# --------------------------------------------------

mkdir -p "$STAGE"
chmod 700 "$STAGE"
rm -f "$STAGE"/*

trap cleanup EXIT

log "BACKUP DEVOPSPROJECT START"

# --------------------------------------------------
# Nextcloud onderhoudsmodus
# --------------------------------------------------

log "Nextcloud onderhoudsmodus inschakelen"

occ maintenance:mode --on
NEXTCLOUD_MAINTENANCE=true

# --------------------------------------------------
# Database dumps
# --------------------------------------------------

dump_database nextcloud \
    docker exec nextcloud-db sh -ec \
    'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'

dump_database kosten \
    docker exec kosten-db sh -ec \
    'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'

dump_database authentik \
    docker compose -f "$ROOT/auth/compose.yml" exec -T postgresql sh -ec \
    'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc'

# --------------------------------------------------
# Docker volumes verzamelen
# --------------------------------------------------

log "Docker volumes verzamelen"

VOLUMES=(
    "$(get_volume devopsproject_nextcloud_data)"
    "$(get_volume devopsproject_jellyfin_config)"
    "$(get_volume devopsproject_uptime_kuma_data)"
)

# --------------------------------------------------
# Backupinhoud
# --------------------------------------------------

PATHS=(
    "$ROOT"
    "$STAGE"
    "${VOLUMES[@]}"
)

# --------------------------------------------------
# Restic repository
# --------------------------------------------------

REPO="$RESTIC_REPOSITORY_LOCAL"

mkdir -p "$REPO"
chmod 700 "$REPO"

if [[ ! -f "$REPO/config" ]]; then
    log "Nieuwe Restic repository initialiseren"
    restic -r "$REPO" init
fi

# --------------------------------------------------
# Backup uitvoeren
# --------------------------------------------------

log "Restic backup starten"

restic -r "$REPO" backup \
    "${PATHS[@]}" \
    --exclude "$ROOT/.git" \
    --tag nightly \
    --host devopsproject \
    --exclude-caches

# --------------------------------------------------
# Retentie
# --------------------------------------------------

log "Oude snapshots opruimen"

restic -r "$REPO" forget \
    --tag nightly \
    --keep-daily 7 \
    --keep-weekly 4 \
    --keep-monthly 6 \
    --prune

# --------------------------------------------------
# Wekelijkse integriteitscontrole
# --------------------------------------------------

if [[ "$(date +%u)" -eq 7 ]]; then
    log "Restic integriteitscontrole"
    restic -r "$REPO" check --read-data-subset=5%
fi

log "BACKUP VOLTOOID"

