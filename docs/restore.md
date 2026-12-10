# Restore-procedure (lokale restic-repository)

Repository: `/var/backups/devopsproject/restic`. Wachtwoord staat in de wachtwoordmanager
en in `/etc/devopsproject-backup.env`.

1. Snapshots bekijken en de laatste ophalen:
   sudo restic -r /var/backups/devopsproject/restic snapshots
   sudo restic -r /var/backups/devopsproject/restic restore latest --target /restore
2. Configuratie terugzetten: `.env` en `auth/.env` uit /restore naar de repository.
3. Volumes aanmaken zonder te starten: `docker compose up --no-start` (en in `auth/`).
   Kopieer de herstelde mappen naar `/var/lib/docker/volumes/devopsproject_<naam>/_data`,
   `auth/data` en `proxy/letsencrypt`.
4. Alleen de databases starten: `docker compose up -d nextcloud-db kosten-db`
   en `cd auth && docker compose up -d postgresql`.
5. Dumps terugzetten, bijvoorbeeld:
   docker exec -i kosten-db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < /restore/var/backups/devopsproject/dumps/kosten.dump
   (idem voor nextcloud-db met nextcloud.dump, en voor Authentik met authentik.dump)
6. Alles starten: `docker compose up -d` en `cd auth && docker compose up -d`.
7. Nextcloud uit onderhoudsmodus halen (de backup is erin genomen):
   docker exec -u www-data nextcloud php occ maintenance:mode --off
8. Controleren: inloggen via Authentik, kostenverdeler toont de data, bestanden in Nextcloud zijn er.

Beperking: de repository staat op dezelfde VM. Verlies van de VM betekent verlies van de backup.
Een externe kopie (`RESTIC_REPOSITORY_REMOTE`) is de volgende stap.
