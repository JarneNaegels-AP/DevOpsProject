 
# DevOps Project – Self-hosted omgeving

## 1. Projectoverzicht

Voor dit project heb ik een eigen server opgezet waarop 13 Docker-containers draaien. De server gebruikt Ubuntu Server 24.04 LTS.

De verschillende diensten zijn bereikbaar via een domeinnaam met aparte subdomeinen. Traefik verzorgt de reverse proxy en de HTTPS-verbindingen. Authentik wordt gebruikt voor authenticatie bij de afgeschermde diensten.

Mijn omgeving bevat onder andere:
- Een persoonlijke cloudomgeving met Nextcloud.
- Een mediaserver met Jellyfin.
- Een eigen applicatie om gezamenlijke kosten te verdelen.
- Een informatiepagina over het project.
- Een monitoringdienst om de beschikbaarheid van diensten te controleren.
- Automatische en versleutelde back-ups met Restic.

## 2. Gebruikte diensten

| Dienst | Functie |
|---|---|
| Traefik | Reverse proxy en beheer van HTTPS-certificaten. |
| Authentik | Authenticatie en toegangscontrole. |
| Nextcloud | Persoonlijke cloud voor bestanden. |
| PostgreSQL | Database voor Nextcloud, Kosten en Authentik. |
| Redis | Ondersteunt Nextcloud bij het verwerken van gegevens. |
| Jellyfin | Mediaserver voor mijn eigen filmcollectie. |
| Uptime Kuma | Controleert de beschikbaarheid van mijn diensten. |
| Kostenverdeler | Eigen applicatie om gezamenlijke uitgaven te verdelen. |
| Nginx | Biedt de statische informatiepagina aan. |
| Socket-proxy | Beperkt de toegang tot de Docker-socket voor Traefik. |
| Restic | Maakt versleutelde back-ups. |

De omgeving bestaat uit 10 containers in de hoofdconfiguratie en 3 containers voor Authentik.

## 3. Server en netwerk

- **Besturingssysteem:** Ubuntu Server 24.04 LTS
- **Server-IP:** `74.152.67.116`
- **Domeinnaam:** `74.152.67.116.nip.io`
- **Containerbeheer:** Docker Compose
- **Reverse proxy:** Traefik
- **Authenticatie:** Authentik
- **Aantal containers:** 13

### 3.1 Bereikbaarheid

De diensten zijn bereikbaar via verschillende subdomeinen:

| Dienst | Adres |
|---|---|
| Informatiewebsite | `https://info.74.152.67.116.nip.io` |
| Nextcloud | `https://cloud.74.152.67.116.nip.io` |
| Jellyfin | `https://films.74.152.67.116.nip.io` |
| Kostenverdeler | `https://kosten.74.152.67.116.nip.io` |
| Uptime Kuma | `https://status.74.152.67.116.nip.io` |
| Authentik | `https://auth.74.152.67.116.nip.io` |
| Traefik-dashboard | `https://traefik.74.152.67.116.nip.io` |

Traefik ontvangt het inkomende verkeer en stuurt het door naar de juiste container. HTTP-verkeer wordt doorgestuurd naar HTTPS.

### 3.2 Netwerkstructuur

De containers zijn verdeeld over verschillende Docker-netwerken.

- Het `proxy`-netwerk verbindt Traefik met de diensten die via het internet bereikbaar moeten zijn.
- Het `nextcloud-backend`-netwerk verbindt Nextcloud met zijn database en Redis.
- Het `kosten-backend`-netwerk verbindt de Kostenverdeler met zijn database.
- Het `socket`-netwerk wordt gebruikt voor de communicatie tussen Traefik en de Docker-socket-proxy.

De backendnetwerken zijn intern en niet rechtstreeks toegankelijk van buitenaf.

## 4. Eigen applicatie: Kostenverdeler

De Kostenverdeler is mijn zelfgeschreven applicatie. Hiermee kunnen vrienden gezamenlijke uitgaven bijhouden en verdelen.

De applicatie houdt bij wie een uitgave betaald heeft en hoeveel de andere deelnemers nog moeten terugbetalen.

De applicatie is gebouwd met Python en gebruikt PostgreSQL om gegevens op te slaan.

De broncode staat in `apps/kostenverdeler`.

De container heeft verschillende beveiligingsinstellingen:
- Het bestandssysteem is alleen-lezen.
- Tijdelijke bestanden worden in `/tmp` opgeslagen.
- Onnodige Linux-capabilities worden verwijderd.
- Het verkrijgen van extra rechten wordt beperkt.

## 5. Beveiliging

Voor de beveiliging van mijn omgeving gebruik ik verschillende maatregelen:

- HTTPS via Traefik en Let's Encrypt.
- Authentik voor authenticatie bij afgeschermde diensten.
- Interne Docker-netwerken voor databases en Redis.
- Wachtwoorden en geheime configuratiegegevens worden buiten Git opgeslagen.
- De Docker-socket wordt benaderd via een socket-proxy.
- De Kostenverdeler gebruikt een read-only bestandssysteem en beperkte containerrechten.

## 6. Back-ups

Ik gebruik Restic om automatisch back-ups te maken. Dit gebeurt elke nacht om 03:00 uur via een systemd timer.

### 6.1 Wat wordt opgeslagen?

De back-ups bevatten:
- Database-dumps van Nextcloud, Kosten en Authentik.
- Bestanden uit belangrijke Docker-volumes.
- `.env`-bestanden met configuratiegegevens.

Databases worden eerst geëxporteerd naar een dump. Ze worden dus niet rechtstreeks gekopieerd terwijl ze actief zijn.

### 6.2 Hoe worden de back-ups gemaakt?

Restic maakt versleutelde en incrementele back-ups. Alleen gewijzigde gegevens moeten opnieuw worden opgeslagen.

Het bewaarbeleid is:
- 7 dagelijkse back-ups.
- 4 wekelijkse back-ups.
- 6 maandelijkse back-ups.

Elke week controleert Restic een deel van de opgeslagen gegevens op fouten.

### 6.3 Controle en herstel

Een script stuurt het resultaat van de back-up naar Uptime Kuma. Wanneer een back-up mislukt of wanneer er een dag geen melding binnenkomt, wordt de monitor rood.

Ik heb ook getest of gegevens hersteld kunnen worden. Een database-dump werd teruggezet in een tijdelijke database en gecontroleerd. Daarnaast werd een bestand hersteld en vergeleken met het origineel.

De herstelprocedure staat in `docs/restore.md`.

## 7. Installatie en beheer

De hoofdconfiguratie van de omgeving staat in `compose.yaml`. Authentik heeft een aparte configuratie in `auth/compose.yml`.

De hoofdconfiguratie starten:

```bash
docker compose up -d
```

Authentik starten:

```bash
docker compose -f auth/compose.yml up -d
```

De status van de containers bekijken:

```bash
docker compose ps
docker compose -f auth/compose.yml ps
```

De hoofdconfiguratie stoppen:

```bash
docker compose down
```

Authentik stoppen:

```bash
docker compose -f auth/compose.yml down
```

De configuratiebestanden gebruiken omgevingsvariabelen uit `.env`-bestanden. Deze bestanden bevatten gevoelige gegevens en worden niet in Git opgeslagen.

## 8. Bestandsstructuur

```text
DevOpsProject/
│
├── README.md
│
├── apps/
│   ├── info/
│   │   └── index.html
│   │
│   └── kostenverdeler/
│       ├── Dockerfile
│       ├── app/
│       │   ├── logic.py
│       │   ├── main.py
│       │   ├── static/
│       │   │   ├── invite.js
│       │   │   └── style.css
│       │   └── templates/
│       │       ├── base.html
│       │       ├── group.html
│       │       └── groups.html
│       ├── pytest.ini
│       ├── requirements.txt
│       └── tests/
│           └── test_logic.py
│
├── auth/
│   ├── compose.yml
│   ├── data/
│   ├── certs/
│   └── custom-templates/
│
├── backup/
│   ├── backup.env.example
│   ├── backup.sh
│   ├── devopsproject-backup.service
│   └── devopsproject-backup.timer
│
├── compose.yaml
│
├── docs/
│   └── restore.md
│
├── media/
│
└── proxy/
    └── letsencrypt/
        └── acme.json
```

### Belangrijkste mappen

- `apps/`: bevat de eigen applicaties.
- `apps/info/`: bevat de informatiepagina.
- `apps/kostenverdeler/`: bevat de broncode van de Kostenverdeler.
- `auth/`: bevat de configuratie van Authentik. - `backup/`: bevat de scripts en systemd-bestanden voor back-ups.
- `docs/`: bevat aanvullende documentatie.
- `media/`: bevat de mediabestanden voor Jellyfin.
- `proxy/`: bevat de certificaatopslag van Traefik.

Gevoelige bestanden, zoals `.env` en `acme.json`, en gegenereerde Python-cachebestanden worden uitgesloten via `.gitignore`.

## 9. Versiebeheer

Ik gebruik Git en GitHub om mijn configuratiebestanden en eigen applicatie bij te houden.

Hierdoor kan ik wijzigingen opvolgen, eerdere versies bekijken en mijn project verder ontwikkelen.

De deployment gebeurt met Docker Compose. Ik gebruik momenteel geen automatische CI/CD-pipeline.

## 10. Onderhoud en controle

Met Uptime Kuma controleer ik of mijn verschillende diensten bereikbaar zijn.

Daarnaast controleer ik regelmatig:
- Of alle containers actief zijn.
- Of de diensten correct werken.
- Of er fouten in de logbestanden staan.
- Of de back-ups correct worden uitgevoerd.
- Of updates beschikbaar zijn.
