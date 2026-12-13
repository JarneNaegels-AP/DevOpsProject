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

notify() {
    local status="$1"
    local message="$2"
    local response
    local http_code

    if [[ -z "${PUSH_URL:-}" ]]; then
        log "INFO: PUSH_URL niet ingesteld, heartbeat overgeslagen"
        return 0
    fi

    if response=$(curl --silent --show-error \
        --max-time 15 \
        --get \
        --data-urlencode "status=$status" \
        --data-urlencode "msg=$message" \
        --write-out "\nHTTP_STATUS:%{http_code}" \
        "$PUSH_URL" 2>/dev/null); then

        http_code="${response##*HTTP_STATUS:}"

        if [[ "$http_code" =~ ^2[0-9][0-9]$ ]]; then
            log "Uptime Kuma heartbeat succesvol (HTTP $http_code)"
            return 0
        fi

        log "WAARSCHUWING: Uptime Kuma antwoordde met HTTP $http_code"
        return 1
    else
        log "WAARSCHUWING: Uptime Kuma heartbeat kon niet worden verzonden"
        return 1
    fi
}

occ() {
    docker exec -u www-data nextcloud php occ "$@"
}

cleanup() {
    local rc=$?
    trap - EXIT
    set +e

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
        notify down "DevOpsProject backup mislukt (exit $rc)" || true
    fi

    exit "$rc"
}

dump_pg_container() {
    local dump_name="$1"
    local container="$2"
    local db_user="$3"
    local db_name="$4"
    local tmp_file="$STAGE/$dump_name.dump.tmp"
    local final_file="$STAGE/$dump_name.dump"

    log "Database dump: $dump_name ($container)"

    docker exec -i "$container" pg_dump -U "$db_user" -d "$db_name" -Fc > "$tmp_file"

    if [[ ! -s "$tmp_file" ]]; then
        log "FOUT: lege database dump: $dump_name"
        rm -f "$tmp_file"
        return 1
    fi

    mv "$tmp_file" "$final_file"
}

get_volume() {
    local name="$1"
    local path

    path="$(docker volume inspect --format '{{ .Mountpoint }}' "$name")"

    if [[ ! -d "$path" ]]; then
        log "FOUT: volume ontbreekt: $name"
        return 1
    fi

    printf '%s\n' "$path"
}

for cmd in docker restic curl; do
    command -v "$cmd" >/dev/null || {
        echo "FOUT: $cmd niet geïnstalleerd" >&2
        exit 1
    }
done

if [[ ! -f "$CONF" ]]; then
    echo "Configuratie ontbreekt: $CONF" >&2
    exit 1
fi

set -a
source "$CONF"
set +a

: "${RESTIC_PASSWORD:?RESTIC_PASSWORD ontbreekt}"
: "${RESTIC_REPOSITORY_LOCAL:?RESTIC_REPOSITORY_LOCAL ontbreekt}"

export RESTIC_PASSWORD

cd "$ROOT"

for file in .env auth/.env compose.yaml auth/compose.yml; do
    [[ -f "$ROOT/$file" ]] || {
        echo "FOUT: bestand ontbreekt: $file" >&2
        exit 1
    }
done

[[ -d "$ROOT/media" ]] || {
    echo "FOUT: Jellyfin media-map ontbreekt" >&2
    exit 1
}

# Laad project- en auth-env variabelen voor expliciete DB-parameters
set -a
source "$ROOT/.env"
source "$ROOT/auth/.env"
set +a

mkdir -p "$STAGE"
chmod 700 "$STAGE"
rm -f "$STAGE"/*

trap cleanup EXIT

log "BACKUP DEVOPSPROJECT START"

log "Nextcloud onderhoudsmodus inschakelen"
occ maintenance:mode --on
NEXTCLOUD_MAINTENANCE=true

dump_pg_container nextcloud nextcloud-db nextcloud nextcloud
dump_pg_container kosten kosten-db kosten kosten

AUTH_PG_CONTAINER="$(docker compose -f "$ROOT/auth/compose.yml" ps -q postgresql)"
[[ -n "$AUTH_PG_CONTAINER" ]] || {
    log "FOUT: Authentik postgresql container draait niet"
    exit 1
}

dump_pg_container authentik \
    "$AUTH_PG_CONTAINER" \
    "${PG_USER:-authentik}" \
    "${PG_DB:-authentik}"

log "Docker volumes verzamelen"
VOLUMES=(
    "$(get_volume devopsproject_nextcloud_data)"
    "$(get_volume devopsproject_jellyfin_config)"
    "$(get_volume devopsproject_uptime_kuma_data)"
)

PATHS=(
    "$ROOT"
    "$STAGE"
    "${VOLUMES[@]}"
)

REPO="$RESTIC_REPOSITORY_LOCAL"
mkdir -p "$REPO"
chmod 700 "$REPO"

if [[ ! -f "$REPO/config" ]]; then
    log "Nieuwe Restic repository initialiseren"
    restic -r "$REPO" init
fi

log "Restic backup starten"
restic -r "$REPO" backup \
    "${PATHS[@]}" \
    --exclude "$ROOT/.git" \
    --tag nightly \
    --host devopsproject \
    --exclude-caches

log "Oude snapshots opruimen"
restic -r "$REPO" forget \
    --tag nightly \
    --keep-daily 7 \
    --keep-weekly 4 \
    --keep-monthly 6 \
    --prune

if [[ "$(date +%u)" -eq 7 ]]; then
    log "Restic integriteitscontrole"
    restic -r "$REPO" check --read-data-subset=5%
fi

log "BACKUP VOLTOOID"
