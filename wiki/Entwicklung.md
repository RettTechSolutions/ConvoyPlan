# Entwicklung

Diese Seite beschreibt die Projektstruktur und den lokalen Entwicklungs-Workflow. Installation auf einem Server und alle Umgebungsvariablen stehen unter [Installation und Setup](Installation-und-Setup) dokumentiert.

---

## Projektstruktur

```text
ConvoyPlan/
├── backend/
│   ├── app/
│   │   ├── api/routes/       # REST- und WebSocket-Endpunkte
│   │   │   ├── auth.py       # Registrierung, Login, MFA, Passwort-Reset
│   │   │   ├── setup.py      # Ersteinrichtungs-Wizard (Status + Ausführen)
│   │   │   ├── admin.py      # Superadmin: Benutzer, Orgs, API-Keys, Audit-Log, DSGVO
│   │   │   ├── leitstellen.py  # Globale Leitstellen und Kanalwechsel
│   │   │   ├── org_leitstellen.py  # Org-eigene Leitstellen + Vorschlags-Workflow
│   │   │   ├── branding.py   # Branding-Konfiguration und Logo-Upload
│   │   │   ├── email_template.py  # E-Mail-Vorlagen (SMTP-Versand)
│   │   │   ├── license.py    # Lizenzstatus, Aktivierung, Instanz-UUID
│   │   │   ├── convoys.py    # Marschverbände, Waypoints, Export
│   │   │   ├── share_links.py  # Widerrufbare Freigabelinks pro Konvoi
│   │   │   ├── track.py      # Eigenständige Tracking-App (REST + WebSocket)
│   │   │   ├── vehicles.py   # Fahrzeugverwaltung
│   │   │   ├── organizations.py  # Organisationen und Mitglieder
│   │   │   ├── tracking.py   # Live-Positionen + WebSocket
│   │   │   ├── routing.py    # GraphHopper-Routing
│   │   │   ├── weather.py    # Open-Meteo-Integration
│   │   │   ├── overpass.py   # Sperrungsabfragen (Overpass, Autobahn-API, offene Feeds, DATEX-II), Punkt und Routenkorridor
│   │   │   ├── traffic.py    # Live-Verkehrslage (HERE/TomTom), Punkt und Routenkorridor
│   │   │   ├── users.py      # Eigenes Benutzerprofil
│   │   │   ├── version.py    # Versions- und Build-Informationen
│   │   │   └── status.py     # Systemstatus
│   │   ├── models/           # SQLAlchemy-Modelle
│   │   ├── schemas/          # Pydantic-Schemas
│   │   ├── services/         # Routing, Zeitplan, Export, Wetter, Overpass/Autobahn/Traffic, Tracking, Retention
│   │   ├── jobs/             # Hintergrundjobs (z. B. Retention-Purge)
│   │   ├── config.py         # Backend-Konfiguration über Umgebungsvariablen
│   │   ├── database.py       # Async-Datenbankanbindung
│   │   └── main.py           # FastAPI-App und Router-Registrierung
│   ├── alembic/              # Datenbankmigrationen (0001–0026)
│   ├── tests/                # pytest-Tests
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/lib/api/          # API-Client
│   ├── src/lib/components/   # Karte, Wetter, Leitstellen-Tabelle/-Karte, UI-Bausteine
│   ├── src/lib/stores/       # Auth-, Karten-, Konvoi-, Tracking-, Org-, Branding-Stores
│   ├── src/routes/
│   │   ├── setup/            # Ersteinrichtungs-Wizard (5 Schritte inkl. Org-Anlage)
│   │   ├── admin/            # Superadmin (self-gated): Benutzer, Orgs, API-Keys, Leitstellen, Branding, System
│   │   ├── o/[slug]/         # Org-Scope (alle org-spezifischen Routen)
│   │   │   ├── login/        # Org-spezifische Anmeldung mit eigenem Branding
│   │   │   ├── plan/         # Planungsansicht mit Karte
│   │   │   ├── tracking/     # Live-Tracking-Ansicht (Übersicht + je Konvoi)
│   │   │   └── admin/        # Org-Admin: Mitglieder, Leitstellen, Branding, System
│   │   ├── track/[slug]/     # Eigenständige Fahrer-Tracking-PWA („Convoy Tracking")
│   │   └── share/[token]/    # Öffentliche Routenansicht ohne Login
│   ├── static/geo/           # Offline-Landkreisgrenzen (GeoJSON) für Leitstellengebiete
│   ├── capacitor.config.ts
│   ├── package.json
│   └── vite.config.ts
├── docker/updater/           # Git-Polling-Container (update.sh, Dockerfile)
├── caddy/
│   └── entrypoint.sh         # Caddyfile-Generierung aus Env-Variablen
├── graphhopper/
│   ├── Dockerfile
│   ├── entrypoint.sh         # OSM-Download und GraphHopper-Start
│   └── config.yml
├── .github/
│   ├── workflows/
│   │   ├── ci.yml            # Tests + Typecheck + E2E + Docker-Build + Scans (PR, Merge Queue, zeitgesteuert)
│   │   ├── release.yml       # Docker-Images zu GHCR + GitHub Release bei Tag
│   │   └── sync-wiki.yml     # Spiegelt wiki/ ins GitHub Wiki bei Push auf main
│   └── dependabot.yml        # Dependency-Updates (pip/npm/Actions/Docker)
├── docs/                     # Backup/Restore, Retention- und ISO-Dokumentation
├── wiki/                     # Wiki-Quellen (Markdown) — Sync ins GitHub Wiki via sync-wiki.yml
├── .hooks/pre-commit         # Lokaler Pre-Commit-Hook (ruff + svelte-check)
├── scripts/
│   ├── install.sh            # Linux-Installer (+ systemd-Watchdog, Image-Aufräumer)
│   ├── install.ps1           # Windows-Installer
│   ├── backup.sh             # PostgreSQL-Dump + Volumes + Prüfsummen + Retention
│   ├── restore.sh            # Wiederherstellung aus Backup
│   ├── updater-watchdog.sh   # Räumt verwaiste Updater-Container auf, startet einen fehlenden Updater
│   ├── docker-image-prune.sh # Räumt ungenutzte Docker-Images auf (täglicher Timer)
│   ├── deploy.sh             # Einmalige Server-Migration / Notfall-Deploy
│   └── install-hooks.sh      # Installiert .hooks/ in .git/hooks/
├── logo/                     # Logo-, Favicon- und Design-Assets
├── CHANGELOG.md              # Versionshistorie
├── RELEASING.md              # Anleitung zum Schneiden eines Releases
├── SECURITY.md               # Vulnerability-Disclosure-Richtlinie
├── .env.example              # Alle Umgebungsvariablen mit Erklärungen
└── docker-compose.yml        # Compose-Datei für Entwicklung und Produktion (wird vom Installer genutzt)
```

---

## Backend lokal entwickeln (ohne Docker)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

> PostgreSQL/PostGIS und GraphHopper müssen erreichbar sein — am einfachsten weiterhin über Docker Compose.

### Tests ausführen

```bash
cd backend
pytest
```

---

## Frontend prüfen und bauen

```bash
cd frontend
npm install
npm run check
npm run build
```

---

## Datenbankmigrationen

```bash
# Aktuelle Migrationen ausführen
cd backend && alembic upgrade head

# Neue Migration erzeugen
cd backend && alembic revision --autogenerate -m "beschreibung"
```

---

## Nützliche Docker-Befehle

Die `docker-compose.yml` hat keine `build:`-Abschnitte, sondern zieht die Images
aus GHCR. `--build` hat deshalb keine Wirkung. Wer einen geänderten Stand im
Stack ausprobieren will, baut das Image selbst und zeigt in der `.env` darauf:

```bash
docker build -t convoyplan-backend:dev backend
echo "BACKEND_IMAGE=convoyplan-backend:dev" >> .env   # analog FRONTEND_IMAGE, GRAPHHOPPER_IMAGE
docker compose up -d backend
```

Die `.env` vorher aus `.env.example` anlegen und mindestens `POSTGRES_PASSWORD`
und `JWT_SECRET` setzen (oder `APP_ENV=development`).

```bash
docker compose up -d                # Stack starten
docker compose logs -f backend      # Backend-Logs anzeigen
docker compose logs -f graphhopper  # GraphHopper-Logs anzeigen
docker compose down                 # Services stoppen
docker compose down -v              # inklusive persistenter Daten
```

---

## Pre-Commit-Hook

Der lokale Pre-Commit-Hook (`ruff` + `svelte-check`) lässt sich einmalig installieren:

```bash
./scripts/install-hooks.sh
```

---

## Native App / PWA

Das Frontend ist als Progressive Web App konfiguriert und kann im Browser installiert werden. Der Service Worker (`@vite-pwa/sveltekit` 2.x) trägt die Offline-Kacheln der Tracking-Ansicht und des Fahrer-Links (vorgeladen nur mit `scope: driver`) und wird in `$lib/pwa/serviceWorker.ts` von Hand angemeldet — SvelteKit hat keine `index.html`, in die das Plugin ein Skript setzen könnte. Navigationen gehen immer ans Netz (`navigateFallback: null`), Logos und Icons liegen nicht im Precache, und ein Update wird nie erzwungen: ein neuer Worker wartet, bis alle Tabs geschlossen sind, und lädt keine offene Seite neu. Geprüft wird das in `frontend/e2e/service-worker.spec.ts`; alle übrigen E2E-Specs laufen mit blockiertem Service Worker.

Für native Apps ist Capacitor vorbereitet:

```bash
cd frontend
npm run build
npx cap add android   # einmalig, alternativ: ios
npx cap sync
npx cap open android
```

> Für iOS wird eine macOS-Umgebung mit Xcode benötigt.

---

---

## CI und Releases

CI-Checks (Backend-Tests, Frontend-Typecheck, E2E-Tests, Docker-Build, Container-Scan, Dependency-Audit) laufen auf Pull Requests gegen `main` und in der Merge Queue — **nicht** mehr beim Push auf `main`, denn die Queue hat genau diesen Stand schon geprüft. Dazu kommen ein täglicher Lauf, der die Caches auf `main` füllt, ein wöchentlicher Sicherheitslauf (alle Images ohne Cache gescannt) und der Start von Hand.

**Pull Requests aus einem Fork** dürfen keine Abhängigkeiten, Lockfiles, Dockerfiles, Compose-Dateien, `.trivyignore`, Workflows unter `.github/` oder die Installer ändern — der Pflicht-Check *Security – Dependency Audit* lässt sie scheitern. Solche Änderungen kommen aus dem Projekt selbst; Details in [`CONTRIBUTING.md`](https://github.com/RettTechSolutions/ConvoyPlan/blob/main/CONTRIBUTING.md#was-ein-pr-aus-einem-fork-nicht-ändern-kann).

- **Container-Scan nur für geänderte Images:** Auf PR und Queue scannt Trivy nur die Images, deren Build-Kontext sich geändert hat; bei Änderungen an `ci.yml`, `.trivyignore` oder der Spiegel-Action alle.
- **E2E in zwei Teilen:** Die Playwright-Suite läuft in zwei Shards. Pflicht-Check ist der Sammeljob `Frontend – E2E (Playwright)`.
- **Grenzrouting nur bei Bedarf:** Der Test `region-merge` läuft nur bei Änderungen an `graphhopper/`, `docker/osmium/` oder `docker/updater/`.
- **Regionswechsel ohne Geofabrik:** Der Job `region-switch` lädt Berlin nicht von Geofabrik, sondern von einem Spiegel (`.github/region-spiegel/`), der im Compose-Netz unter dem Namen `download.geofabrik.de` antwortet — mit einem Zertifikat einer Test-CA, der nur der Updater dort vertraut. Der Updater und seine Allowlist bleiben unverändert; ein Nachweisschritt verlangt, dass HEAD, `.md5` und Download im Protokoll des Spiegels stehen. Eine Störung bei Geofabrik trifft damit nur noch den täglichen Cache-Lauf, nicht jeden PR.

Die Versionierung folgt dem kalenderbasierten Schema **`YYYY.MASTER.FIX`** (z. B. `2026.1.1`): `YYYY` ist die Jahreszahl, `MASTER` das Master-Release (größere Feature-Veröffentlichung innerhalb des Jahres) und `FIX` das Fix-/Beta-Release (Bugfixes, Sicherheits-Patches, Dependabot-Wellen). Das Schema löst die frühere semantische Versionierung ab; das erste Release nach `1.0.2` ist `2026.1.1`.

Für ein neues Release den Tag `vYYYY.MASTER.FIX` (z. B. `v2026.1.1`) setzen — Docker-Images werden dann automatisch zu GHCR gebaut und gepusht; ein GitHub Release wird erstellt. Prerelease-Tags (`vX.Y.Z-beta.N`) bauen zusätzlich `:beta`-Images und ein GitHub-Prerelease, ohne `:latest` zu berühren; jeder Push auf `main` baut außerdem `:nightly`-Images. Vollständige Anleitung in [`RELEASING.md`](https://github.com/RettTechSolutions/ConvoyPlan/blob/main/RELEASING.md).
