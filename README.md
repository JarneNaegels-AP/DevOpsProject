# DevOps Project – Self-hosted omgeving

Voor dit schoolproject heb ik een self-hosted omgeving op Ubuntu Server 24.04 LTS gebouwd met Docker Compose en Git. Alle diensten draaien achter Traefik met automatische HTTPS-certificaten en worden waar nodig afgeschermd met Authentik.

## 1. Architectuur en diensten

De omgeving bestaat uit **13 containers** verdeeld over twee Docker Compose-bestanden (`compose.yaml` met 10 containers en `auth/compose.yml` met 3 containers):

- **Reverse proxy & TLS:** **Traefik** stuurt verkeer (HTTP -> HTTPS) naar de juiste diensten en gebruikt een **socket-proxy** zodat het niet rechtstreeks aan de Docker-socket hangt.
- **Authenticatie:** **Authentik** regelt de toegangscontrole voor de afgeschermde diensten.
- **Eigen applicatie:** **Kostenverdeler** (Python + PostgreSQL) om gezamenlijke uitgaven met vrienden te verdelen, inclusief unit-tests (`pytest`).
- **Overige diensten:** **Nextcloud** (met PostgreSQL en Redis) voor bestanden, **Jellyfin** voor films, **Uptime Kuma** voor monitoring en **Nginx** voor de statische informatiepagina.
- **Back-ups:** **Restic** maakt dagelijks versleutelde back-ups van database-dumps, belangrijke volumes en configuratie.

### Subdomeinen (`74.152.67.116.nip.io`)

- `info.74.152.67.116.nip.io` – Statische informatiepagina (Nginx)
- `cloud.74.152.67.116.nip.io` – Nextcloud
- `films.74.152.67.116.nip.io` – Jellyfin
- `kosten.74.152.67.116.nip.io` – Kostenverdeler
- `status.74.152.67.116.nip.io` – Uptime Kuma
- `auth.74.152.67.116.nip.io` – Authentik
- `traefik.74.152.67.116.nip.io` – Traefik-dashboard

## 2. Netwerken

- `proxy`: verbindt Traefik met de publiek bereikbare diensten.
- `socket`: verbindt Traefik met de Docker-socket-proxy.
- `nextcloud-backend`: intern netwerk tussen Nextcloud, zijn database en Redis.
- `kosten-backend`: intern netwerk tussen de Kostenverdeler en zijn database.

Interne backendnetwerken zijn niet rechtstreeks van buitenaf bereikbaar.

## 3. Beveiliging

- **HTTPS:** automatische certificaten via Traefik en Let's Encrypt, met geforceerde doorverwijzing van HTTP naar HTTPS.
- **Geheimen in `.env`:** wachtwoorden, keys en gevoelige configuratie staan in `.env`-bestanden (buiten Git) en worden via omgevingsvariabelen ingeladen.
- **Toegang en netwerkisolatie:** authenticatie via Authentik, aparte interne netwerken voor databases/Redis en toegang tot de Docker-socket via een socket-proxy.
- **Container-hardening:** de `kostenverdeler`-container draait met een read-only bestandssysteem, `/tmp` op `tmpfs`, verwijderde Linux-capabilities en beperkte rechten.

## 4. Back-ups en herstel

Een systemd-timer start elke nacht om **03:00** een Restic-back-up (`backup/backup.sh`):

- **Inhoud:** `pg_dump`-bestanden van Nextcloud, Kosten en Authentik, belangrijke Docker-volumes en `.env`-bestanden.
- **Bewaarbeleid:** 7 dagelijkse, 4 wekelijkse en 6 maandelijkse snapshots, met wekelijkse integriteitscontrole.
- **Monitoring & herstel:** de back-upstatus wordt naar Uptime Kuma gestuurd. Het terugzetten van een database-dump en een bestand is getest en beschreven in `docs/restore.md`.

## 5. Gebruik met Docker en Git

Code en configuratie worden beheerd in Git en GitHub; gevoelige bestanden (zoals `.env` en `acme.json`) en caches staan in `.gitignore`. Deployments gebeuren handmatig via Git en Docker Compose (zonder CI/CD-pipeline).

Hoofdstapel starten:

```bash
docker compose up -d