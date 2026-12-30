# ConvoyPlan — Claude Instructions

## Repos

| Repo | Zweck |
|---|---|
| **ConvoyPlan** (dieses Repo) — https://github.com/RettTechSolutions/ConvoyPlan | App (Backend, Frontend, Docker) |
| **convoyplan-website** — https://github.com/RettTechSolutions/convoyplan-website | Marketingsite (Astro) |

Weitere, nicht-öffentliche Repos und die Zuordnung lokaler Arbeitskopien stehen
in `CLAUDE.local.md` (nicht eingecheckt, siehe `.gitignore`).

## Installer-Scripts

`scripts/install.sh` (Linux) und `scripts/install.ps1` (Windows) sind die Quelle
der Wahrheit für die Installation. `https://convoyplan.de/install.sh` und
`https://convoyplan.de/install.ps1` sind Weiterleitungen auf die Raw-Dateien aus
diesem Repo — eine Änderung hier ist nach dem Push auf `main` sofort wirksam,
ein Sync in ein anderes Repo ist nicht nötig.

Die Weiterleitungen selbst liegen im Website-Repo; ihre Einrichtung ist in
`.github/repo-setup-checklist.md` beschrieben und nur für Maintainer relevant.

Der Installer selbst kommt von `main`, die Dateien, die er auf den Host legt
(`docker-compose.yml`, `caddy/entrypoint.sh`, `scripts/backup.sh`, `restore.sh`,
`updater-watchdog.sh`), kommen vom **letzten Release** (`_release_ref`, wie
`_update_stack_file` im Updater) — die Images heißen `:latest`, und eine
Compose-Datei von `main` lief ihnen voraus. Eine neue Funktion in diesen Dateien
erreicht frische Installationen deshalb erst mit dem nächsten Release; der
Installer muss bis dahin mit der alten Fassung zurechtkommen. Fünf Regeln:

- **Bibliothek und Ablauf getrennt.** `CONVOYPLAN_INSTALL_LIB=1` lädt nur die
  Funktionen; `scripts/tests/test_install.sh` prüft damit Optionen, Eingaben,
  Vorabprüfung (`_preflight_bewerten`, rein) und `.env`, und fährt danach eine
  ganze Installation gegen Attrappen für docker, curl und sudo. Neue Logik gehört
  in eine Funktion, nicht in `main`.
- **Ohne Rückfragen gleichwertig.** Jede Frage hat eine Option und eine
  `CONVOYPLAN_*`-Variable; mit `--yes` wird nie von `/dev/tty` gelesen. Wer eine
  Frage hinzufügt, zieht Option, Hilfe, Wiki-Tabelle und `install.ps1` mit.
- **Was in `.env` und `DATABASE_URL` steht, wird vorher geprüft** (`_db_passwort_gueltig`
  & Co.); das Passwort erzeugt der Installer selbst. Die Regeln stehen zweimal
  (`install.sh`, `install.ps1`).
- **Erfolg erst nach gesundem Backend** (`_warten_auf_start`). `up -d || true` war der
  Grund, warum ein kaputter Start „ConvoyPlan wurde gestartet!" meldete.
- **`CADDY_TLS_MODE=internal`** wirkt nur vor der Ersteinrichtung (`caddy/entrypoint.sh`);
  der Setup-Assistent bekommt ihn als Vorschlag (`SETUP_*` im Backend,
  `GET /api/setup/status` → `vorgabe`). Tests: `scripts/tests/test_caddy_tls_modus.sh`,
  `backend/tests/test_setup_vorgabe_aus_installer.py`, `frontend/e2e/setup-vorgabe-aus-installer.spec.ts`.
  Danach gilt `system_settings.tls_mode`, änderbar im Portal (System → HTTPS-Zertifikat,
  `services/proxy_tls.py`, `PUT /api/admin/proxy/tls`): erst übernimmt Caddy, dann wird
  gespeichert — lehnt er ab, bleibt alles, auch `cert.pem`/`key.pem`. Die Karte zeigt, was
  Caddy **ausliefert** (TLS-Handschlag mit SNI); eingestellt Let's Encrypt, ausgeliefert die
  interne CA ist der Fall vom 2026-12-07: Caddy lebte vom Zertifikat im Speicher, der neu
  erstellte Container beim Update hatte keins mehr (`NXDOMAIN`). Eine Handänderung an
  `/certs/Caddyfile` überschreibt jedes Neuschreiben; widerspricht sie `CADDY_TLS_MODE=internal`,
  warnt der Entrypoint nur — die Wahl im Portal gilt. Tests: `backend/tests/test_proxy_tls_modus.py`,
  `frontend/e2e/proxy-tls-im-admin.spec.ts`, `scripts/tests/test_caddy_tls_modus.sh`.

**Weitere Namen** (`ADDITIONAL_HOSTS`, `--additional-hosts`, `CONVOYPLAN_ADDITIONAL_HOSTS`): Caddy kannte nur
`DOMAIN`, jeder andere Name (IP, `.local`, zweiter DNS-Eintrag) scheiterte im TLS-Handshake. Jetzt je Name ein
Site-Block mit demselben Inhalt; lokale Namen (`ist_lokal`: IP, ohne Punkt, `LOKALE_ENDUNGEN`) mit `tls internal`,
öffentliche mit der TLS-Wahl der Domain. Der Block der Domain bleibt **bytegleich** wie ohne sie. Per IP schickt der
Browser kein SNI, und hinter Dockers Port-Mapping sucht Caddy dann über die Container-Adresse — deshalb `default_sni`
(erste IP); ohne scheiterte der Handshake, an einem echten Caddy nachgestellt. Die Regel steht viermal:
`caddy_config.py` (`zusatz_hosts`, `zusatz_bloecke`), `caddy/entrypoint.sh`, `install.sh`
(`_zusatz_hosts_normalisieren`) und `install.ps1` (`Get-ZusatzHosts`); wer eine ändert, zieht die anderen mit —
`tests/test_zusatz_hosts.py` vergleicht Backend und Entrypoint. Die hinterlegte `/certs/Caddyfile` trägt die Liste als
Marke (`# ADDITIONAL_HOSTS:`), `ensure_caddyfile_current` baut bei Abweichung neu. Wer aus der Datei den TLS-Modus liest
(`proxy_tls.modus_aus_caddyfile`, Warnung im Entrypoint), liest nur den Block der Domain (`caddy_config.domain_block`) —
lokale Zusatznamen tragen immer `tls internal`. CORS nimmt die Namen auf; Passkeys
und Links bleiben bei `APP_BASE_URL`. Caddy und Backend lassen ungültige Einträge mit Warnung aus, die Installer lehnen
sie ab. Tests: `scripts/tests/test_caddy_zusatz_hosts.sh` (mit `CADDY_ECHT=<caddy>` zusätzlich `caddy validate`).

**Deinstallation** (`scripts/uninstall.sh`, `uninstall.ps1`, Test `scripts/tests/test_uninstall.sh`;
`convoyplan.de/uninstall.sh` bzw. `.ps1` leiten wie beim Installer auf die Raw-Dateien von `main`)
räumt ab, was der Installer anlegt — wer dort etwas Neues auf den Host legt (Unit, Datei, Eintrag,
Container per `docker run`), zieht den Abbau mit. Standard ist zurückhaltend: Daten und `.env` bleiben,
gelöscht wird nur mit `--delete-data`, Backups nur zusätzlich mit `--delete-backups`. Welche Installation
ein Docker-Projekt ist, sagt `STACK_FILE_PATH` des Updaters, nicht das Compose-Label `working_dir`
(nach einem Update steht dort `/stack`). Liegt sie woanders, bricht das Skript ab.

Bei interner CA trägt der Installer eine Domain, die auf dem Server **nicht** auflöst, als
`127.0.0.1 <domain>` in die hosts-Datei ein (`_hosts_einrichten`, `--hosts`/`--no-hosts`,
`CONVOYPLAN_HOSTS`; in `install.ps1` `Set-HostsEintrag`) — nie über einen vorhandenen DNS-Eintrag.
Die gewählte Region geht über `OSM_DOWNLOAD_URL`/`OSM_FILENAME` auch ans **Backend**: ohne
`.region` (vor dem ersten Wechsel) nannte es sonst fest DACH, auch wenn GraphHopper Bayern baute
(`tests/test_region_ohne_wechsel.py`). Beides liegt in der Compose-Datei bzw. im Installer von
`main`; die Compose-Änderung erreicht frische Installationen erst mit dem nächsten Release.

## Deployment

Die Produktivinstanz läuft über Docker Compose (`docker-compose.yml`); der
Updater in `docker/updater/` rollt neue Images aus. Die Marketingsite wird aus
dem Website-Repo heraus als statisches Astro-Build deployt.

### Mehrere Server: vorbereitet, nicht verteilt

Geplant ist ein Verbund aus mehreren Servern (Last und Ausfallsicherheit, IONOS;
`docs/superpowers/plans/2026-12-01-skalierung-mehrere-server.md`). Heute ist die
Anwendung **ein Prozess** — Tracking-Broadcast, Belegung, Passkey-Challenges,
Rate-Limit und Anwesenheit liegen im Speicher, ein zweites Backend hinter einem
Load Balancer rechnete falsch. Umgesetzt ist nur Phase 0:

- **Migrationen laufen nacheinander**: `alembic/env.py` nimmt
  `pg_advisory_xact_lock(knoten.MIGRATIONEN)` in der Migrationstransaktion. Das hält nur,
  solange alle Migrationen in **einer** Transaktion laufen — kein `autocommit_block`,
  kein `CREATE INDEX CONCURRENTLY`; wer das braucht, baut zuerst die Sperre um.
- **`NODE_ID`** (leer = Hostname) steht in `/health` und in jeder Stichprobe der
  Systemübersicht (`system_metrics.node_id`, Migration `0081`), dazu die offenen
  Tracking-WebSockets (`live_connections`).

Wer neuen prozesslokalen Zustand anlegt, trägt ihn in die Bestandsaufnahme des Plans
ein (Phase 2, Tabellen A–C). Test: `tests/test_mehrere_knoten_vorbereitung.py`.

### Images werden nur gebaut, wenn es einen Grund gibt

`graphhopper`, `updater`, `osmium`, `medien` und `overpass` hängen nicht am Anwendungscode. Gebaut
wurden sie trotzdem bei jedem Lauf — und jeder Bau erzeugt einen neuen Digest,
weil `metadata-action` Commit-SHA und Zeitstempel als Label in die
Image-Konfiguration schreibt und die zum Digest gehört. Der Updater vergleicht
Image-IDs, sieht eine neue und tauscht den Container: bei GraphHopper mit
minutenlangem Routing-Ausfall für das erneute Laden des Graphen, im
Nightly-Kanal mehrmals täglich, ohne dass sich ein Byte geändert hätte.

`.github/actions/build-or-reuse/` entscheidet deshalb vor jedem dieser fünf
Bauten. Gebaut wird bei geändertem Quelltext (Tree-Hash des Verzeichnisses,
liegt als `de.convoyplan.source-tree` im Image), bei bewegtem Base-Image
(Digest der letzten `FROM`-Zeile, `de.convoyplan.base-digest`) oder wenn das
veröffentlichte Image älter als `max-age-days` ist — das Auffangnetz für
Paketupdates, die den Base-Digest nicht bewegen. Sonst bleibt der bewegliche
Tag (`latest`/`beta`/`nightly`) stehen, wo er steht, und genau das ist der
Punkt: nur er wird auf den Installationen gezogen.

Zwei Folgen, die man kennen muss. Ein weiterverwendetes Image bekommt in einem
Release **keine** Versionstags — es zieht sie niemand, `_apply_channel_images`
in `update-images.sh` schreibt jede Angabe auf den Kanaltag um. Und es wird
nicht erneut signiert, weil `cosign` den Digest signiert und der unverändert
ist. Die Entscheidung selbst steht in `decide.sh`, getrennt von der
Registry-Abfrage, und wird von `tests/test_image_wiederverwendung.sh` ohne
Docker und ohne Registry geprüft.

### Die `.env` trägt den Kanal-Tag

Den Kanal setzt der Updater nur in seiner eigenen Umgebung durch
(`_apply_channel_images`); die `.env` des Hosts blieb auf dem `:latest` des
Installers. Ein `docker compose pull` von Hand tauschte deshalb eine
Nightly-Instanz still auf das ältere Stable-Image — am 2026-10-09 samt erneutem
Neuaufbau des Graphen. `docker/updater/env-kanal.sh` zieht die sieben `*_IMAGE`-Zeilen
beim Start des Updaters und nach jedem Kanalwechsel nach, über einen Hilfscontainer
wie beim Zurückschreiben der Compose-Datei. Gemountet wird das **Verzeichnis**, nicht
die Datei (ein Datei-Mount legte bei fehlender `.env` ein Verzeichnis an), und
geschrieben mit `cat >`, damit die Rechte (600) bleiben. Was nicht eindeutig
`ghcr.io/retttechsolutions/convoyplan/<name>:<tag>` ist, bleibt unangetastet.
Test: `docker/updater/tests/test_env_kanal.sh` (ohne Docker). Wer eine weitere
Datei per `source` in `update-images.sh` einbindet, mountet sie in den drei
Container-Tests mit, die das Skript ausführen.

Umgekehrt **liest** der Updater die `.env` vor jedem Deploy (`_host_env_laden`, ebenfalls in
`env-kanal.sh`) und gibt sie Compose als `COMPOSE_ENV_FILES`. Vorher interpolierte er nur mit
seiner eigenen Umgebung, also mit der Liste beim Dienst `updater` in `docker-compose.yml`, und
der fehlten über vierzig Variablen. Jedes Update startete das Backend deshalb mit den Vorgaben:
`INSTANCE_MODE` stand wieder auf `selfhost`, `MFA_ENCRYPTION_KEY` war leer (2026-12-04). Die Umgebung
geht in Compose vor die Datei, deshalb gelten Kanal-Tags und Rollback weiter. Den Pfad bekommt
der Restart-Helper nicht, weil es ihn dort nicht gibt. Deshalb startet er **nur** den Updater neu
(`--no-deps`): ohne die Option erzeugte Compose auch das Backend neu, mit der Umgebung des Updaters statt der
`.env` — ohne `MFA_ENCRYPTION_KEY`, und der Instanzschlüssel entstand neu (2026-12-10, `test_restart_helper.sh`). Weil das
Update immer der **alte** Updater fährt, hilft das erst ab 2026.12.11; für den Sprung von 2026.12.10 oder älter
ersetzt `scripts/updater-ersetzen.sh` vom Host aus vorher nur den Updater (Signatur per cosign im alten Updater am
Digest, Pause durch Anhalten, `up -d --no-deps --force-recreate --pull never updater` mit `--env-file` und `env -i`,
danach Vergleich der übrigen Container-IDs; Test `scripts/tests/test_updater_ersetzen.sh`, Wiki „Auto-Updater"). Eine neue Variable braucht keinen
Eintrag beim Updater mehr.

### Der Watchdog darf den Tausch des Updaters nicht stören

`scripts/updater-watchdog.sh` (systemd-Timer, alle 2 min) räumt Reste `<hex>_<projekt>-updater-1` ab — aber erst
ab `ORPHAN_MIN_AGE` (300 s): Genau so heißt der neue Container während jedes regulären Tauschs, in `Created`, bis
der alte gestoppt ist. Jünger heißt „Tausch läuft, keine Aktion“. Am 2026-12-21 fehlte der Updater ganz (kein
Backup, kein Zeitplan, kein Update), und der Watchdog startete ihn nicht: `docker inspect --format` gibt bei
fehlendem Container eine Leerzeile aus **und** scheitert, `|| echo missing` ergab `\nmissing`. Der Restart-Helper
versucht den Tausch deshalb bis zu dreimal. Das Skript auf dem Host ersetzt nur der Installer. Tests:
`scripts/tests/test_updater_watchdog.sh`, `docker/updater/tests/test_restart_helper.sh`.

### Automatische Updates warten auf leere Sitzungen

Solange Nutzer oder Demo-Nutzer aktiv sind (Aktivitäts-Registry, `activity.py`, fünf
Minuten) oder ein Fahrer-Link verbunden ist (`anwesenheit.FahrerLinks`, verdrahtet in
`track_ws`, fünf Minuten Nachlauf nach dem Abriss; Lese-Links zählen nicht) **und sein
Konvoi läuft** (`ortungsgeraet.LAUFEND`, wie beim Tracker — gefragt wird bei jedem
Schreiben, damit ein Statuswechsel während der Verbindung gilt; nicht, wenn der Plan seiner
Organisation abgelaufen ist, `org_plan.ist_gesperrt` — die Lizenz zählt hier nicht, im
Demo-Modus funktionieren Fahrer-Links normal) oder ein Tracker für einen
laufenden Konvoi sendet (`anwesenheit.aktive_tracker`: aktiv, `zuletzt_gesehen` innerhalb
`TRACKER_FRIST_S` = `positionsquelle.VORRANG_S`, aus der Datenbank und deshalb ohne Anlauf;
nicht in einer gesperrten Organisation — `services/tracker_sperre.py`, dieselbe Regel, nach der
`geraete._schweigt` dem Gerät `schweigen` sagt),
hält der Updater ein **automatisches** Update zurück; Superadmins zählen
nicht, der manuelle Trigger fragt gar nicht. Das Backend schreibt die Zahlen alle 30 s
nach `/update_status/anwesenheit` (`services/anwesenheit.py`), der Updater entscheidet
in `docker/updater/anwesenheit.sh` (von **beiden** Varianten gesourct) und meldet seinen
Zustand in `/update_status/zurueckgehalten` zurück (`held_back` im Update-Status).
Beide Rückfälle gehen zur Installation hin: keine frische Meldung (Backend hängt) und
`UPDATE_HOLD_MAX` (24 h am Stück). Nach einem Neustart meldet das Backend fünf Minuten
lang nicht weniger als zuletzt — die Registry ist flüchtig, und sonst käme im Nightly-
Kanal der nächste Build gleich hinterher. Die Zeilen `fahrer=` und `tracker=` sind für den
Updater optional (fehlt = 0), damit ein neuer Updater mit einem alten Backend weiterläuft. Tests:
`docker/updater/tests/test_anwesenheit.sh`, `backend/tests/test_update_bei_anwesenheit.py`,
`backend/tests/test_update_bei_fahrer_links.py`, `backend/tests/test_update_bei_trackern.py`.

### Sicherung: Wiederherstellungspunkte je Organisation, Instanz-Backup im Portal

Zwei getrennte Dinge, die dieselbe Lücke schließen: Konvois und Fahrzeuge werden **hart**
gelöscht, und das Instanz-Backup lief unsichtbar auf dem Host. Spec:
`docs/superpowers/specs/2026-12-07-sicherung-design.md`, Plan daneben.

**Wiederherstellungspunkte** (`services/wiederherstellung.py` rein, `wiederherstellung_lauf.py`
Datenbank und Schleife, `api/routes/org_wiederherstellung.py`, Migration `0088`): je Organisation ein
gzip-JSON-Stand von `convoys`, `waypoints`, `routes`, `convoy_vehicles`, `vehicles` mit allen Spalten
(über `org_export.zeile`), als `bytea` in der Datenbank — also im Instanz-Backup. Nur bei geändertem
Inhalt entsteht ein neuer Punkt (Hash über das ungepackte JSON), sonst rückt `geprueft_at` vor.
Nachts ab 02:30 `Europe/Berlin`, einmal je Kalendertag (`nacht_loop`, im Cluster nur ein Knoten per
`pg_try_advisory_lock`); von Hand höchstens `MANUELL_JE_TAG` = 5 je Organisation und Tag (429). Aufbewahrung
`RETENTION_WIEDERHERSTELLUNG_DAYS` (14), der jüngste Punkt einer Organisation **nie**. Demo-Organisationen
haben keine Punkte (404), ein abgelaufener Plan antwortet 402 (die Sperre aus `get_org_context`), nur Rolle
`admin`, nicht über MCP. Kein Teil von `org_export` (`NICHT_EXPORTIERT`). Sechs Regeln:

- **Zurück kommt nur, was heute per ID fehlt**, mit seiner alten ID; nichts Bestehendes wird angefasst.
  Alles oder nichts, in einer Transaktion unter Sperre der Organisationszeile. Eine Auswahl, die es heute
  gibt oder die nicht im Punkt steht, ist 409 (`NichtMehrFehlend`); ebenso ein Ziel, das gleichzeitig
  verschwand (`InzwischenGeaendert`, FK-Verletzung) — „bitte neu laden“, nie die Schema-Meldung.
- **Fahrzeuge werden nur in heutige Konvois mit Status `planning` wieder eingeplant**, ans Ende der
  Marschfolge, und verlieren dabei ihre `sonderfunktion` (sonst zwei Spitzenführer, ein Schließender nicht
  am Ende). Beides steht als Hinweis im Ergebnis. Unterkonvois werden **nicht** wieder angehängt: fehlt der
  Elternkonvoi, kommt der Konvoi eigenständig zurück. Live-Spalten der Zuordnung bleiben, wie sie waren.
- **Besitzer weg: der Wiederherstellende übernimmt** (Hinweis). Die Route wird nicht neu berechnet, sie
  kommt, wie sie war.
- **Punkt und Schema dürfen auseinanderlaufen** (`zeile_zurueck`): fehlende Spalten bekommen den
  Standardwert, unbekannte entfallen. Ein neues Modell in diesem Stand gehört in `REIHENFOLGE`/`_MODELL`.
- **Ein neuer Lese-Link.** `convoys.share_token` ist `/share/<token>` und lässt sich sonst nicht neu
  erzeugen; wer den Konvoi gelöscht hat, hat den Link widerrufen. Ein zurückgeholter Konvoi bekommt einen
  neuen (Hinweis). `convoy_share_links` (Teilen mit Passwort) steht nicht im Punkt.
- **Kartengebiet geprüft, nicht abgewiesen** (`gebiet_hinweise`, wie `convoys._gebiet_pruefen`, nicht
  streng): Start, Ziel und Wegpunkte außerhalb stehen als Hinweis im Ergebnis — wer wiederherstellt, soll
  seine Daten bekommen; die Routenberechnung lehnt verbindlich ab.

Audit: `org.wiederhergestellt`, `org.wiederherstellungspunkt_angelegt`. Oberfläche: Reiter
„Wiederherstellung“ im Org-Admin (`Wiederherstellung.svelte`). Anwenderdoku: `wiki/Benutzerhandbuch.md`.

**Instanz-Backup im Portal** (Karte „Sicherung“ in Admin → System, `SicherungKarte.svelte`,
`GET /api/admin/sicherung`, `POST /api/admin/sicherung/jetzt`, nur Superadmin). **Kein Download und
keine Wiederherstellung der Instanz im Portal** — bewusst: ein Konto mit Portalzugang könnte sonst die
ganze Datenbank herausholen. Wiederherstellen bleibt `restore.sh` auf dem Host. Den Zeitplan führt seit
der Einrichtung im Portal (unten) der Updater, der systemd-Timer des Installers ist nur noch der Rückfall.

- **`scripts/backup.sh` schreibt seinen Stand selbst**, egal wer es startet (`BACKUP_AUSLOESER`): Sperre
  (`flock` auf `.lock`, Exit 75 bei laufender — die Unit nimmt ihn per `SuccessExitStatus=75` als Erfolg,
  `_backup_unit` im Installer), `.laeuft`, `letzter-lauf.json` (auch per `trap` bei Abbruch)
  und `sicherungen.json` an der Wurzel von `BACKUP_DIR` — die Ordner sind 700, root —, je Ordner zuletzt
  `status.json` („vollständig“). Der Index ist nach `beginn` (UTC) sortiert, nicht nach dem Ordnernamen, der
  die Ortszeit dessen trägt, der die Sicherung gemacht hat.
- **Das Backend liest `BACKUP_DIR` nicht.** Es läuft nicht als root. Der Updater (`docker/updater/sicherung.sh`,
  von **beiden** Varianten gesourct) spiegelt die Dateien nach `/update_status/sicherung.json`, nimmt den
  Auslöser `/update_status/backup-trigger` entgegen und startet die `backup.sh` des **Hosts** (Log
  `/update_status/backup.log`). Dafür sind Installationsverzeichnis (nur lesend) und Ziel unter demselben
  **absoluten** Pfad gemountet wie auf dem Host: `backup.sh` ruft per Docker-Socket `docker run -v` auf, und
  der Daemon löst Host-Pfade auf.
- **Ein Deploy wartet auf ein laufendes Backup** — automatisch wie manuell (`sicherung_haelt_deploy`, wie
  `anwesenheit.sh`; anders als dort: ein manueller Trigger bleibt liegen und greift nach dem Backup, statt
  `pg_dump` abzuschießen). Sonst tauschte ein Update den DB-Container mitten im Dump. Gemeldet wird einmal
  je Lauf, nicht je Runde (`_SICHERUNG_GEMELDET`). Gedeckelt
  durch das Alter von `.laeuft`: `BACKUP_HOLD_MAX` (7200 s). **Startmarke vor dem `&`**: `backup.sh` legt
  `.laeuft` erst nach Konfiguration und Sperre an; startet der Updater es im Hintergrund, sähe ein Deploy derselben
  Runde nichts und tauschte die Datenbank mitten im Dump. `_backup_starten` legt deshalb vorher
  `/update_status/backup-startet.*` an, die Hülle um den Lauf entfernt sie bei jedem Ende (auch Exit 75, frühem
  Fehler) — ein eigenes `.laeuft` bliebe dort liegen und hielte bis `BACKUP_HOLD_MAX`. Die Marke zählt nur
  `SICHERUNG_START_FRIST` (120 s), danach trägt `.laeuft`; eine ältere (Updater starb) wird weggeräumt. Der Updater schickt die Frist im Spiegel mit
  (`hold_max_s`), das Backend zeigt ein älteres `.laeuft` danach als „abgebrochen“; `services/sicherung.HOLD_MAX_S`
  ist nur die Vorgabe für einen Updater ohne das Feld (wie unplausible Werte, `_frist`).
- **Zustand** (`services/sicherung.py`, rein): `ok`, `warnung` (letzte erfolgreiche Sicherung älter als 48 h
  oder keine), `fehler` (letzter Lauf gescheitert oder abgebrochen), `nicht_eingebunden`, `updater_alt`
  (Spiegel älter als 600 s oder fehlt — Updater läuft nicht, ist alt oder steckt in einem langen Update bzw.
  Regionswechsel; der Text bleibt deshalb neutral: „meldet gerade keinen Sicherungsstand“). Nie „kein Backup“,
  wenn nur der Mount fehlt. Bei `nicht_eingebunden` und `updater_alt` zeigt die Karte den `grund`.
- **Veraltetes `backup.sh`**: Der Installer holt es vom letzten Release. Ein Skript von vor dem Portal schreibt
  weder `.laeuft` noch Index — eingebunden stünde das Portal für immer auf Altbestand, und die Deploy-Sperre
  griffe nie. `_sich_grund` erkennt es am Statusprotokoll (`letzter-lauf.json` im Skript) und meldet „nicht
  eingebunden“ mit „Installer erneut ausführen“. Wer das Protokoll umbenennt, zieht den Marker mit.
- **Nach „Jetzt sichern“** greift der Updater den Auftrag erst in seiner nächsten Runde auf (bis 10 s). Die
  Karte fragt nach dem 202 alle 3 s nach und hält den Knopf gesperrt, bis `laeuft` oder ein neuerer
  `letzter_lauf` erscheint, höchstens 60 s; nach einer Ablehnung (409) lädt sie neu.
- **Mount über `.env`: `SICHERUNG_INSTALLATION` und `SICHERUNG_ZIEL`**, beide absolut; Compose reicht sie
  dem Updater als `CONVOYPLAN_DIR`/`BACKUP_DIR`. Die Namen sind neu, weil `BACKUP_DIR` in `.env.example` schon
  als *relativer* Wert vorkam und ein relativer Bind-Mount jedes `docker compose up` gebrochen hätte; der
  Updater lehnt relative Pfade ab (`_sich_grund`). Ohne die Variablen mountet Compose ein leeres Volume
  (`sicherung_leer`). **Sie stehen auch unter eigenem Namen im `environment` des Updaters**: der
  Restart-Helper (`_spawn_restart_helper`) erzeugt den Updater nur aus dessen Umgebung neu, ohne `.env`, und
  ohne sie liefen die Volumes nach jedem Selbst-Update auf die Platzhalter. `test_sicherung.sh` prüft, dass
  jede `${VAR}` aus den Volumes des Updaters dort steht. Der Installer schreibt sie bei Neuinstallation, beim
  erneuten Lauf und beim Update (`_backup_pfade_bei_update`; Ziel aus vorhandener `.env`, sonst aus der
  systemd-Unit, sonst `<Installation>/backups`). Taugt ein Pfad nicht (Zeichen außerhalb
  `[A-Za-z0-9._/@+-]`, oder Ziel = Installation, was zwei Mounts auf denselben Pfad ergäbe), **warnt** er,
  schreibt nichts und macht weiter — das Backup läuft, das Portal zeigt „nicht eingebunden“.
- **Aufbewahrung**: Der Timer hat `BACKUP_RETENTION_DAYS` aus der Unit, ein Lauf aus dem Portal nicht.
  `backup.sh` liest den Wert deshalb ersatzweise aus der `.env` (Umgebung > `.env` > 30; bei
  `BACKUP_ZEITPLAN=updater` gilt für **jeden** Lauf die `.env`, auch wenn die Unit einen Wert setzt — sonst
  löschte ein Rückfall-Lauf mit 14 Tagen, was im Portal auf 60 steht), und der Installer
  schreibt ihn mit den Pfaden dorthin, falls er fehlt (`BACKUP_AUFBEWAHRUNG_TAGE`, 14, derselbe Wert wie in
  der Unit). Nicht über die Umgebung des Updaters: die `.env` liegt im gemounteten Installationsverzeichnis. Bestandsinstallationen bekommen sie mit dem nächsten Installer-Lauf oder von Hand;
  die Compose-Änderung erreicht frische Installationen erst mit dem nächsten Release (`_release_ref`, siehe
  „Installer-Scripts“) — bis dahin sagt das Portal „nicht eingebunden“ mit Verweis aufs Wiki.
- Die `.env` ist **nicht** im Backup; die Karte sagt es.

**Sicherung im Portal einrichten und verwalten** (Spec `docs/superpowers/specs/2026-12-09-sicherung-einbinden-design.md`,
Plan daneben): Einbinden, lokales Verzeichnis, Uhrzeit, Aufbewahrung und Ziele der Kopie außer Haus gehen ohne Terminal.
Der Installer-Befehl bleibt als Weg für alles, was der Updater nicht kann (die systemd-Unit erneuern). Die
Karte (`SicherungKarte.svelte`, `SicherungEinbinden`, `SicherungVerzeichnis`, `OffsiteZiele`, `OffsiteZielAssistent`,
`OffsiteZielFelder`, `OnedriveAnmeldung`, `ErneutAnmelden`), die Routen `api/routes/sicherung_verwaltung.py`, die Regeln
ohne Netz in `services/{sicherung_auftrag,sicherung_pfad,sicherung_bestaetigung,offsite_ziele,offsite_register,offsite_token,sicherung_mail,onedrive}.py`.
Das Register der Ziele hat eine eigene Spec (`docs/superpowers/specs/2026-12-09-offsite-ziel-register-design.md`, Plan
`docs/superpowers/plans/2026-12-10-offsite-ziel-register.md`).

- **Geänderte Entscheidung: Zugangsdaten eines Ziels gehen einmal durch das Portal.** Vorher galt „nur auf dem
  Server, nie im Portal“; jetzt Browser → Backend → Auftragsdatei → Updater → `offsite/ziele/<id>/rclone.conf`, **nur
  schreibend**: das Backend speichert sie nicht, loggt sie nicht, gibt sie nie zurück, Audit trägt nur Art und Name
  (`admin.sicherung.eingebunden`, `…zeitplan_geaendert`, `…verzeichnis_geaendert`, `admin.offsite.ziel_beantragt`,
  `…ziel_aktiv`, `…ziel_abgebrochen`, `…ziel_pausiert`, `…ziel_fortgesetzt`, `…ziel_entfernt`, `…ziel_geaendert` —
  die letzte für eine sofort wirksame Änderung ohne Wartezeit; `admin.sicherung.skripte_aktualisiert`; bei Zielen aus
  dem Register zusätzlich `vorlage`; Konstanten in `services/audit.py`). Ein übernommenes Superadmin-Konto
  soll die Datenbank nicht still an ein eigenes Ziel ableiten können — deshalb die Bremsen (nächster Punkt), und
  deshalb bleibt die Schutzstufe `anbieter` an der Löschprobe hängen, nicht am Wunsch. Das neu erzeugte
  crypt-Passwort geht **einmal** an den, der das Ziel anlegt (`POST …/offsite/geheimnis`; der Browser verlangt die
  letzten vier Zeichen zurück); das Backend merkt es sich nicht. Beim Ändern der Zugangsdaten übernimmt der Updater
  Passwort und Salt aus der bisherigen `rclone.conf`, der Browser sieht sie nie.
- **Bremsen** (`offsite_ziele.braucht_wartezeit`, im Updater `_ziel_braucht_wartezeit` — die Regel steht
  **zweimal**, das Backend ist mindestens so streng wie der Updater, ein unbekannter alter Stand wartet): Wer
  Zugangsdaten setzt oder ändert, das Löschen auf `server` stellt oder die Aufbewahrung senkt, muss **erneut
  anmelden** (`POST …/bestaetigen`, Passwort, bei MFA mit TOTP-Code, oder `…/bestaetigen/passkey`; JWT mit eigenem
  `typ`, `GUELTIG_S` = 300, Header `X-Sicherung-Bestaetigung`, gebunden an Konto und `token_version`) und die Änderung
  **wartet 24 h** (`WARTEZEIT`; der Updater erzwingt es selbst als `max(Auftrag, Eingang + 86400)`, `OFFSITE_WARTEZEIT_S`).
  Bis dahin gilt der alte Stand; eine wartende Änderung an einem bestehenden Ziel liegt in `ziele/<id>/neu/` und wird
  beim Aktivieren getauscht, jeder aktive Superadmin bricht sie im Portal ab (`…/abbrechen`). Sofort, weil nichts
  abfließt: Pausieren, Fortsetzen, Entfernen (am Ziel wird nichts gelöscht), Aufbewahrung erhöhen, Modus auf
  `anbieter` (erst nach bestandener Löschprobe), Uhrzeit, lokale Aufbewahrung, „Jetzt hochladen“. Pausieren und
  Entfernen gehen trotzdem als Mail an alle Superadmins. **Die Mail beim Beantragen ist der Testversand**
  (`sicherung_mail`, `pflicht=True`): ohne SMTP oder scheitert sie an auch nur einem aktiven Superadmin, gibt es
  keinen Auftrag — 409 mit `grund: "kein_mailversand"`, die Karte verweist auf die E-Mail-Einstellungen und auf
  `offsite-einrichten.sh` am Host. Die Mail nennt Art, Name und Ziel-Host (`ziel_host`, nie Bucket, Pfad, Benutzer),
  damit andere Superadmins ein fremdes Ziel erkennen. Der Antrag geht **vor** der Probe raus (die Mail sagt „sofern
  die Probe gelingt“); scheitert die Probe, wartet nichts. **Erneut anmelden geht auch per Passkey**
  (Benutzerverifikation Pflicht wie beim Login, `kein_passkey` sonst). **Nicht abgedeckt, bewusst** (Spec § 13.8): ein
  übernommener Superadmin, der in der Wartezeit andere Superadmins entfernt oder ihre Adressen ändert.
- **Aufträge** (`services/sicherung_auftrag.py`, Updater `_auftrag_*` in `docker/updater/sicherung.sh`): Das Backend
  legt `/update_status/auftraege/<uuid>.json` ab (600), **einzeilig, jeder Wert base64** — der Updater hat weder `jq`
  noch Python, und nur so übersteht ein Geheimnis mit Anführungszeichen, Backslash oder `$(…)` das Lesen per `sed`.
  Der Updater nimmt je Runde (≤ 10 s) **höchstens einen**, löscht die Datei **vor** der Ausführung, schreibt
  `<uuid>.ergebnis.json` (`ok`, `code`, `meldung` als fester Text, `aktiv_ab`, `hostkey`; eine Stunde aufbewahrt;
  die Karte fragt `GET …/auftraege/<id>`); Details nur in `auftraege.log`, ohne Werte, rclone-Ausgabe gefiltert. Nicht
  abgeholte Aufträge löscht das Backend nach `VERFALL_S` = 600 s; der Updater führt einen so alten nicht mehr aus
  (`AUFTRAG_VERFALL_S`, auch nach dem Warten auf den Stack), sondern schreibt das Ergebnis `code: verfallen`, das
  `sicherung_auftrag.ergebnis` als `status: verfallen` liest — die Karte hat sonst längst „verfallen“ gezeigt, und
  ein später doch ausgeführter Auftrag überraschte. **Fähigkeit**: der Spiegel nennt in `auftraege`, welche Arten der
  Updater kennt; fehlt eine Ziel-Art (alter Updater), antworten die Ziel-Routen 409 `updater_zu_alt` **vor** der
  Pflichtmail — sonst ginge die Mail an alle hinaus, und der Auftrag verfiele. Bei `rclone_typ` reicht das nicht: dort
  zählt, ob das **Skript auf dem Host** den Typ kennt (`offsite.typen`, `_typ_bekannt`), sonst ebenso 409
  `updater_zu_alt` vor der Mail. Arten: `einbinden`, `skripte`, `verzeichnis`, `zeitplan`,
  `ziel_anlegen`, `ziel_aendern`, `ziel_pausieren`, `ziel_fortsetzen`, `ziel_entfernen`, `ziel_abbrechen`. **Ziel-Aufträge
  warten nie** auf einen laufenden Upload (Entfernen löscht sofort, Tausch per `mv`); nur `einbinden`, `skripte` und
  `verzeichnis` (`AUFTRAEGE_STACK_ARTEN`) bleiben liegen, bis Sicherung, Upload, Regionswechsel und Update ruhen — ein
  dabei verfallener Auftrag meldet „verfallen“, und das Backend lehnt diese drei vorher mit 409 ab
  (`stack_beschaeftigt_grund`). **Geschrieben wird auf dem Host nur über Hilfscontainer** (`SICHERUNG_HELFER_IMAGE`, `docker run -v` mit demselben absoluten Pfad); das
  Installationsverzeichnis bleibt im Updater `:ro`, es gibt dafür keine Compose-Änderung. Die systemd-Unit liest der
  Updater als **Verzeichnis**-Mount (`/etc/systemd/system:ro`) im Hilfscontainer — ein Datei-Mount legte bei fehlender
  Unit ein Verzeichnis an (dieselbe Falle wie bei `env-kanal.sh`). Eine Quellbau-Variante (`update.sh`) hat keinen
  Restart-Helper und bietet Einbinden, Skripte und Verzeichnis nicht an (`moeglich: false`).
- **Einbinden** (nur bei `nicht_eingebunden` und `moeglich`, nur mit passender Compose-Datei — `SICHERUNG_INSTALLATION`
  darin, sonst Grund „erst das nächste Update“): Der Updater ermittelt Installation (Verzeichnis von `STACK_FILE_PATH`)
  und Ziel (`BACKUP_DIR` der Unit, sonst `<inst>/backups`), lädt `backup.sh`, `offsite.sh`, `offsite-einrichten.sh`,
  `restore.sh` vom Release-Ref (alle oder keines), schreibt `.env` (`SICHERUNG_INSTALLATION`, `SICHERUNG_ZIEL`,
  `BACKUP_ZEITPLAN=updater`, `BACKUP_RETENTION_DAYS` 14 und `BACKUP_UHRZEIT` 03:15, falls fehlend; `cat >`, Rechte
  bleiben) und startet sich über den Restart-Helper neu. Die Karte fragt nach dem 202 alle 3 s, höchstens 120 s.
- **Skripte aktualisieren** (Auftrag `skripte`, `POST …/skripte`, nie automatisch): Neue Ziel-Arten brauchen ein neues
  `offsite-einrichten.sh`, und das ersetzten bisher nur Installer und Einbinden. Erneut anmelden, aber **keine
  Wartezeit und keine Mail** — es fließt nichts ab, und die Dateien kommen nur vom Release, nie aus der Anfrage; Audit
  `admin.sicherung.skripte_aktualisiert`. Angeboten (`skripte.angeboten` im Status, daneben `fehlende_typen` und
  `veraltet`) nur bei `einbinden.skripte_veraltet` oder `rclone_typ`-Einträgen, die in `offsite.typen` fehlen, **und**
  nur, wenn der Updater `skripte` in `auftraege` meldet, `einbinden.moeglich` gilt und die Sicherung **eingebunden** ist
  — vorher lädt das Einbinden dieselben Skripte (Backend 409 `nicht_moeglich`; beschäftigter Stack 409 `beschaeftigt`,
  alter Updater 409 `updater_zu_alt`). Der Updater (`_auftrag_skripte`) lädt mit **derselben** Funktion wie das
  Einbinden (`_skripte_laden`: `_einbinden_skripte` vom Ref aus `_release_ref_kanal`, alle oder keines, jede Datei nicht
  leer und mit `#!`) und schreibt im Hilfscontainer (`_SKRIPTE_SCHREIBEN`): erst alle als `.<name>.neu` mit Rechten und
  Eigentümer der vorhandenen Datei (fehlt sie: 755, root), dann je Datei `mv`. Codes: `ok`, `nicht_moeglich`,
  `download`, `schreiben` (Hilfscontainer scheiterte), `intern`. Die neuen `typen` meldet der Spiegel in der nächsten
  Runde; die Karte fragt alle 3 s, höchstens 120 s, bis `angeboten` fällt.
- **Pfadregel steht dreimal**: `services/sicherung_pfad.py`, `_sich_pfad_pruefen` im Updater und
  `_sicherungsziel_grund` im Installer (absolut, nur `[A-Za-z0-9._/@+-]`, keine `.`/`..`/`//`, nicht `/`, nicht unter
  `VERBOTEN` — darunter `/tmp`, `/var/tmp`, `/var/run`, `/lib64` —, nicht `/var` selbst (Unterverzeichnisse wie
  `/var/backups/convoyplan` schon), nicht die Installation und nicht ihr Vorfahr, innerhalb nur `<inst>/backups…`);
  `tests/test_sicherung_pfad.py` vergleicht alle drei Fall für Fall. Der Installer warnt bei Verstoß und schreibt
  die Pfade nicht (das Portal zeigt „nicht eingebunden“); `install.ps1` hat keinen Backup-Timer und keine Regel. **Verzeichniswechsel kopiert, dann löscht** (einheitlich über Dateisysteme, und
  bis zum Schluss rückholbar): Ziel muss frei von `20*`-Ordnern und Statusdateien sein (`ziel_belegt`), keines der
  beiden im anderen; erst nach geschriebener `.env` werden die Originale nach Namen entfernt (ein Rest ist kein
  Fehler). Scheitert etwas vorher, geht die Kopie wieder weg und nichts wird umgestellt. **Stirbt der Updater** zwischen
  Kopieren und Schreiben der `.env`, bleiben Kopien im Ziel; ein neuer Versuch meldet `ziel_belegt`, aufgeräumt wird von
  Hand. Läufe aus dem Updater behalten ihr `BACKUP_DIR` (der Mount von `SICHERUNG_ZIEL`) — während eines Wechsels
  schriebe sonst ein alter Updater in einen nicht gemounteten Pfad.
- **Zeitplan beim Updater**: Mit `BACKUP_ZEITPLAN=updater` startet der Updater `backup.sh` täglich ab `BACKUP_UHRZEIT`
  (Zeitzone `SICHERUNG_TZ`, sonst `TZ`, sonst Europe/Berlin; `tzdata` im Image), einmal je Kalendertag (Merker
  `backup-zeitplan.tag` in `/update_status`), `BACKUP_AUSLOESER=zeitplan`, danach wie immer die Kopie außer Haus. Uhrzeit
  und Aufbewahrung liest er **je Runde aus der `.env`** statt aus seiner Umgebung — keine Compose-Änderung, wirkt ohne
  Neustart (`PUT …/zeitplan`, Aufbewahrung 1–365; vor dem Senken zeigt die Karte, wie viele Sicherungen wegfallen). Ein
  `backup.sh` ohne `BACKUP_ZEITPLAN` (altes Skript) gilt nicht als Zeitplan-fähig, sonst liefe es doppelt; der Spiegel
  meldet dann `art: timer` und `uebernehmbar: false` (Backend 409 `skript_veraltet`), mit neuem Skript
  `uebernehmbar: true` — der Knopf „Zeitplan übernehmen“ schickt denselben Auftrag, der dabei `BACKUP_ZEITPLAN=updater`
  setzt. **Das Verzeichnis ändert nur, wer den Zeitplan beim Updater hat**: sonst sicherte der Timer weiter nach dem
  `BACKUP_DIR` seiner Unit. Backend (409 `zeitplan_beim_timer`), Updater (`_auftrag_verzeichnis`, Code `zeitplan`) und
  Karte (`verzeichnis-gesperrt`) lehnen es vorher ab.
- **Der Timer ist der Rückfall**: `backup.sh` überspringt bei `BACKUP_ZEITPLAN=updater` einen Lauf **nur** mit
  `BACKUP_AUSLOESER=timer` (der Installer setzt ihn in der Unit, `_backup_unit`), wenn in `SICHERUNG_ZIEL` eine
  fertige Sicherung jünger als 26 h (93600 s) liegt; sonst sichert er — **immer nach `SICHERUNG_ZIEL` aus der `.env`**,
  nie nach dem `BACKUP_DIR` der Unit, damit es nie zwei Verzeichnisse gibt. Ein Lauf ohne Auslöser (Unit von vor dem
  Portal, von Hand, cron) sichert immer, bei `updater` ebenfalls nach `SICHERUNG_ZIEL`. Eine alte Unit sichert deshalb
  bis zum nächsten Installer-Lauf **zusätzlich** zum Updater (zweimal am Tag, in dasselbe Verzeichnis); der
  Installer-Befehl in der Karte behebt es.
- **Ablage der Ziele**: `offsite/ziele/<id>/` mit `rclone.conf` und `ziel.env` (`OFFSITE_NAME`, `OFFSITE_ART`,
  `OFFSITE_LOESCHEN`, `OFFSITE_AUFBEWAHRUNG_TAGE`, `OFFSITE_PAUSIERT`, `OFFSITE_AKTIV_AB`, `OFFSITE_ANGELEGT_VON`,
  `OFFSITE_VORLAGE`, bei `rclone_typ` `OFFSITE_RC_TYP` — beide schreibt nur das Skript),
  `<id>` = `[a-z0-9-]{1,32}`, Backend vergibt `z` + 8 Hex. **Die alte Ablage** (`offsite/rclone.conf` + `offsite.env`)
  **gilt als Ziel `standard`**, solange `ziele/standard/` fehlt — nur lesend, **ohne Umzug** läuft sie weiter. Umgezogen
  wird an **zwei** Stellen mit derselben Regel: `offsite-einrichten.sh` (`_alte_ablage_umziehen`) und der Updater
  (`_offsite_alt_umziehen`, vor jedem Auftrag an `standard`). Damit ist „ohne `offsite.env` nichts eingerichtet“
  präzisiert: **nichts eingerichtet ist, wenn weder `ziele/*/` noch die alte `offsite.env` da ist** — Exit 0, kein
  Fehler. `offsite.sh` ist ohne `OFFSITE_ZIEL_ID` der **Rahmen** (eine Schleife im selben Skript, keine fünfte Datei):
  eine Sperre, je aktivem, nicht pausiertem, fälligem Ziel (`OFFSITE_AKTIV_AB` erreicht) ein Kindprozess als Einzellauf
  mit `offsite-<id>.json`, danach `offsite.json` als Zusammenfassung (`ziele: […]`); ein scheiterndes Ziel hält die
  anderen nicht auf. Ein Ziel anlegen läuft durch `offsite-einrichten.sh --ziel <id>` im Hilfscontainer (Probe und
  Löschprobe **vor** der Wartezeit); der Host-Befehl schreibt nach `ziele/<id>` (Vorgabe `standard`), sofort aktiv — wer
  auf dem Host ist, braucht keine Bremse. Arten: `s3`, `webdav`, `sftp` (Host-Key beim ersten Kontakt gemerkt und
  angezeigt), `onedrive`, `rclone` (nur am Host), `rclone_typ` (Register, nächster Punkt); `anbieter` nur bei S3.
  Passwörter für WebDAV/SFTP dürfen Leerzeichen enthalten (`[ -~]`), keine Nicht-ASCII-Zeichen (Env-Datei,
  `rclone obscure` über stdin).
- **Register der Ziele** (`services/offsite_register.py`, rein; `VORLAGEN`, 29 Einträge in vier Gruppen): Formular,
  Prüfung, Auftrag und Mail entstehen aus **einer** Tabelle; ein weiteres Ziel ist ein Eintrag plus Test. Zwei Wege darin:
  **17 Voreinstellungen** der bestehenden Arten (`weg` `s3`/`webdav`/`sftp`/`onedrive`, die Felder des alten Schemas mit
  Vorgaben und Hilfe je Anbieter) laufen über die alten Aufträge, auch mit altem Updater und altem Skript; **12 Einträge**
  laufen über die neue Art `rclone_typ` mit einem anderen rclone-Backend (B2 nativ, GCS, Azure Blob mit Schlüssel und mit
  SAS, Drive, Dropbox, OneDrive per Token, Box, pCloud, MEGA, SMB, FTP). Ohne `ONEDRIVE_CLIENT_ID` sind 28 sichtbar.
  **Art und Vorlage getrennt**: `ziel_art`/`OFFSITE_ART` bleibt, was Updater und Skript ausführen; der Registerschlüssel
  reist als `vorlage` und steht als `OFFSITE_VORLAGE` in `ziel.env` — nur Anzeige (Name in Liste und Mail, `ziel_host`
  nimmt den Rechner aus `rechner_feld` oder den festen Namen `rechner_fest`); ohne Vorlage heißt ein Ziel wie bisher nach
  seiner Art („S3“, nicht „Amazon S3“). Schlüssel `[a-z0-9_]{1,32}`, **nie umbenennen**. `anbieter` hängt am Weg `s3`
  (jede S3-Voreinstellung darf es wählen, die Löschprobe entscheidet), B2 nativ, Azure und GCS können nur `server`.
  **Das Register steht dreimal**: im Backend (`VORLAGEN`), als **Positivliste im Skript** (Block zwischen
  `# RC-REGISTER-ANFANG` und `# RC-REGISTER-ENDE` in `scripts/offsite-einrichten.sh`, denn das Skript schreibt die
  `rclone.conf`; Zeilen `typ|backend|option|muster|verschleiern|pflicht`, feste Optionen als `=wert` nur dort, der Ordner
  als `@basis`, benannte Muster in `_RC_MUSTER`; ERE ohne POSIX-Klassen und ohne Wiederholung über 255, damit Python `re`
  und bash unter musl sie gleich lesen) und als Attrappe der E2E-Tests (`frontend/e2e/offsite-arten-attrappe.ts`, die
  Antwort von `fuer_api`). `tests/test_offsite_register.py` vergleicht alle drei: `test_positivliste_wie_im_skript`
  (Typen, Backend, Optionen, Verschleiern, Pflicht und die Muster selbst, `@druckbar` als gleichbedeutend mit
  `_DRUCKBAR`), `test_sperrliste` und `test_e2e_attrappe_wie_fuer_api`. Neu erzeugt wird die Attrappe in `backend/` mit
  `ATTRAPPE_SCHREIBEN=1 pytest tests/test_offsite_register.py -k attrappe` (ersetzt nur die Zeilen von `GRUPPEN` und
  `VORLAGEN`). Die **Sperrliste** (`offsite_register.SPERRLISTE`, 20 Optionen: `ssh`, `password_command`,
  `bearer_token_command`, `key_file`, `pubkey_file`, `known_hosts_file`, `service_account_file`, `ca_cert`,
  `client_cert`, `client_key`, `server_command`, `path_override`, `md5sum_command`, `sha1sum_command`, `env_auth`,
  `kerberos_ccache`, `auth_url`, `token_url`, `config_file`, `use_insecure_cipher`) nennt Optionen, die einen Befehl
  ausführen oder eine Datei auf dem Host lesen; sie stehen in **keiner** der beiden Listen — ein übernommenes
  Superadmin-Konto bekäme sonst Code auf dem Host. Darum ist das Dienstkonto bei GCS der Inhalt
  (`service_account_credentials`), nie die Datei, und nur `type: service_account` ohne `credential_source` (Backend
  `_dienstkonto`, Skript ebenso): ein `external_account` führte sonst einen Befehl aus, sobald rclone ihn annimmt.
  Der **Auftrag** trägt dazu `rc_typ`, `vorlage`, `rc_optionen` (Zeilen `option=<base64(wert)>`, als Ganzes noch einmal
  base64, `rc_optionen_kodieren` — so übersteht eine SAS-URL oder ein Token-JSON den Weg; am Host beide Stufen mit
  `base64 -w0`, die Hilfe des Skripts zeigt es) und `rc_basis`. Der Updater reicht sie ungedeutet als `OFFSITE_RC_TYP`,
  `OFFSITE_RC_OPTIONEN`, `OFFSITE_RC_BASIS` und `OFFSITE_VORLAGE` weiter (`_ziel_rc_pruefen` prüft nur Form, Typ bekannt
  und kein `anbieter`, sonst `eingabe`) und nimmt die entschlüsselten Werte ab 4 Zeichen (ohne `true`/`false` und reine Zahlen) in den Filter für
  `auftraege.log` auf (`_ziel_rc_geheim`; sonst stünde nur die äußere Kodierung darin). Das Backend prüft vorher gegen die Vorlage (`rc_felder_pruefen`, Fehler nennen
  nur den Feldnamen), das Skript danach noch einmal gegen seine Positivliste: unbekannte oder doppelte Option,
  Zeilenumbruch, Wagenrücklauf, NUL oder ein Wert außerhalb des Musters ist `eingabe`. JSON-Felder zieht das Backend auf
  eine Zeile. Zugang ändern (im Portal nur `rclone_typ`): der Typ wechselt nicht (422 bzw. `eingabe`), fehlende Optionen
  kommen aus der bisherigen `rclone.conf`, Passwort und Salt bleiben; `rclone`-Ziele ändert weiter nur der Host. Die
  Vorlage erbt `--neu` nur bei gleicher Art (`_vorlage_erben`): ein Wasabi-Ziel, dessen Zugang über die API auf WebDAV
  wechselt, hieße sonst in Liste und Mails weiter „Wasabi“.
  **Fähigkeit des Skripts**: `offsite-einrichten.sh --typen` nennt die Typen; der Updater führt das Skript dafür nicht
  aus, sondern liest Spalte 1 des Blocks per `sed`/`awk` (`_offsite_typen`) und spiegelt sie als `offsite.typen` (`null` =
  Skript ohne Block oder alter Updater). `fuer_api` (`GET …/offsite/arten`, ohne Prüfmuster) setzt je Eintrag
  `angeboten`/`grund`: ohne `ziel_anlegen` in `auftraege` nichts, ohne den Typ in `offsite.typen` ist ein
  `rclone_typ`-Eintrag ausgegraut („Skripte aktualisieren“) — das Skript kommt vom letzten Release, und eine neue Art darf
  nicht erst nach der Pflichtmail scheitern. Aus demselben Grund **wächst ein vorhandener Typ nie**: `offsite.typen`
  nennt nur Schlüssel, nicht ihre Optionen, und ein Host mit dem Skript des letzten Releases lehnte eine neue Option
  erst nach der Mail ab (`eingabe`). Eine weitere Option heißt ein neuer Schlüssel (Kommentar am Block im Skript).
  **Token statt App** (`services/offsite_token.py`, `lesen`): Drive, Dropbox, OneDrive, Box und pCloud nehmen die Ausgabe
  von `rclone authorize "<backend>"` (der Assistent zeigt den Befehl, `befehl` im Register), als JSON oder in der
  base64-Form neuerer rclone-Fassungen. Verlangt werden nur `access_token` und `token_type`; `refresh_token` und `expiry`
  gehen mit, wenn vorhanden (pCloud hat keins — ein ablaufendes Token ohne Refresh muss dann neu eingefügt werden); nichts
  sonst geht durch, ein Fehler ist immer `ValueError("token")` ohne Teile der Eingabe. Drive und Dropbox kennen optional
  eine eigene OAuth-App, **nur ganz** (`offsite_register.PAARE`, im Skript und im Formular `paarFehler` ebenso, auch beim
  Ändern: beide oder keins): mit nur der Client-ID käme das Token aus der gemeinsamen App von rclone, die Probe bestünde,
  und die erste Erneuerung scheiterte nach der Wartezeit. Der Befehl erscheint mit ID und Secret nur, wenn beide stehen.
  **`Feld.automatisch`** (`drive_id`/`drive_type` bei `onedrive_token`): nicht im Formular (`fuer_api` lässt sie aus), ein
  Client, der sie schickt, bekommt 422; das Backend nimmt sie aus der Ausgabe oder fragt Graph (`onedrive.laufwerk`,
  `/me/drive`) **vor** `rc_felder_pruefen`. Abgelaufen: 422 `token_abgelaufen`, ohne Mail. Das Formular „Zugang ändern“
  leert die Zugangsdaten nach jedem Ausgang, auch nach 5xx und Netzabbruch (`geheimeLeeren`).
- **Zugangsdaten eines Ziels**: Fehlercodes des Einrichtens sind fest (`ok eingabe vorhanden ziel_unlesbar ziel_belegt
  crypt_passt_nicht probe loeschprobe_keine_sperre loeschprobe_unschluessig hostkey rclone_image`) und dieselben im
  Skript und im Updater (`_ZIEL_CODES`); ein neuer Code gehört in beide und in die Texte. `rclone_typ` brachte keinen
  neuen: was die Positivliste ablehnt, ist `eingabe`.
- **OneDrive per Gerätecode** (`services/onedrive.py`): Eine Entra-App des Herstellers, Anleitung
  `docs/onedrive-entra-app.md`. **`ONEDRIVE_CLIENT_ID` steht als Konstante im Code (nie aus der Umgebung) und ist leer,
  bis der Hersteller die App registriert hat** — leer heißt: keine OneDrive-Kachel im Portal, die Endpunkte 404
  (`onedrive_verfuegbar` false); der Host-Weg (`--art rclone`) bleibt, und im Portal geht OneDrive auch ohne App per
  eingefügtem Token (Eintrag `onedrive_token`, siehe Register). Ablauf ohne Zustand im Backend (mehrere
  Knoten): `…/onedrive/start` gibt Code, URL und den **verschlüsselten** `device_code` an den Browser,
  `…/onedrive/pruefen` holt Token und Laufwerk und gibt dem Browser nur ein **verschlüsseltes Paket**, das er mit dem
  Auftrag zurückschickt — das Token selbst sieht der Browser nie. Dafür `crypto.paket_verschluesseln`/
  `paket_entschluesseln` (mit Frist, **nie** Klartext) und ausdrücklich nicht `decrypt_secret`, das einen unlesbaren
  Wert unverändert zurückgibt und ein Paket sonst als Klartext durchließe. Ein verfallenes oder ungültiges Paket wird
  verworfen, ein Aussetzer bei Microsoft nicht (die Oberfläche überbrückt ihn). Firmen-Tenants können unverifizierte
  Apps sperren; die Meldung (`MELDUNG_ZUSTIMMUNG`) kommt vor der Ablehnung, ohne Publisher-Verifizierung ist das der
  häufigste Fall.
- **Status** (`services/sicherung.py`): `einbinden` (`moeglich`, `grund`, `installation`, `ziel`, `ziel_quelle`,
  `skripte_veraltet`, `timer_gefunden`, `befehl`) über eine Positivliste; der Block `offsite` ist eine Liste, der
  Gesamtzustand der schlechteste der aktiven Ziele (alle pausiert: `warnung`), dazu `typen` (nur Registerschlüssel,
  sonst `null`) und je Ziel `vorlage`. Eine wartende Änderung steht mit `aktiv_ab` im Spiegel; wirkt sie, mailt das
  Backend „Ziel jetzt aktiv“ (mit dem Namen der Vorlage). Der Block `skripte` (`angeboten`, `fehlende_typen`,
  `veraltet`) steuert den Knopf „Skripte aktualisieren“.

**Kopie außer Haus** (Spec `docs/superpowers/specs/2026-12-07-sicherung-offsite-design.md`): jede fertige Sicherung
verschlüsselt (rclone crypt) an S3 oder ein anderes rclone-Ziel. rclone läuft als Wegwerf-Container, das Image steht
**einmal** mit Tag und Digest in `scripts/offsite.sh` (`RCLONE_IMAGE`, `offsite-einrichten.sh` liest es dort) —
Dependabot erfasst es nicht, gehoben wird von Hand, Tag und Digest zusammen.

- **Konfiguration nur auf dem Server**, nie in `BACKUP_DIR`, Datenbank, Audit oder einer API-**Antwort** (seit
  2026-12-09 gehen Zugangsdaten allerdings **einmal schreibend** durch das Portal, siehe „Sicherung im Portal
  einrichten und verwalten“): je Ziel `<Installation>/offsite/ziele/<id>/rclone.conf` (600, Verzeichnis 700;
  Ziel-Remote `convoyplan-ziel`, crypt-Remote `convoyplan-offsite`, über das allein hochgeladen wird) und `ziel.env`
  (`OFFSITE_LOESCHEN=anbieter|server`, `OFFSITE_AUFBEWAHRUNG_TAGE`, 30, dazu Name, Art, Pause, `OFFSITE_AKTIV_AB`).
  Die ursprüngliche Einzelablage `offsite/rclone.conf` + `offsite.env` gilt als Ziel `standard`. Ist keines von beiden
  da, ist nichts eingerichtet: `nicht_eingerichtet`, Exit 0 — nichts darf ohne Ziel scheitern.
  Das Konfig-Verzeichnis geht **beschreibbar** in den Container (rclone schreibt erneuerte OAuth-Token zurück,
  sonst verfiele OneDrive), `BACKUP_DIR` nur lesend.
- **`scripts/offsite-einrichten.sh`** (Bibliothek mit `OFFSITE_EINRICHTEN_LIB=1`, ohne Rückfragen gleichwertig wie
  der Installer) schreibt `rclone.conf` und `ziel.env` (Vorgabe `ziele/standard/`, `--ziel <id>`) erst nach
  Probe-Upload/-Download und bestätigtem Schlüssel, und nie über eine vorhandene Einrichtung. Liegt am Ziel schon etwas, nur mit dem alten Passwort. Die
  Probe liegt unter `<basis>/.probe/`, außerhalb des crypt-Ordners. **Löschprobe** (nur `anbieter`, nur S3): erst
  Löschmarker, dann genau die Version endgültig löschen (`--s3-versions`, sonst schickt rclone keine Version-ID) —
  bestanden nur, wenn das scheitert **und** die Version danach noch gelistet ist; alles andere bricht ab. Ein
  rclone-Ziel kann nur `server` (`--art rclone` + `anbieter` ist ein Fehler). Abbruchtexte verweisen auf das Wiki,
  „Kopie außer Haus“ — wer die Überschrift umbenennt, zieht Skript und `WIKI_OFFSITE` in der Karte mit. **Es läuft
  auch im Updater-Image** (Alpine: musl, busybox) — für jeden Auftrag aus dem Portal. Zwei Fallen, unter glibc
  unsichtbar (Commit `a0ed1a8`): musl übersetzt in einem Muster keine Wiederholung über `{…,255}`, `[[ =~ ]]` ist dann
  immer falsch (so scheiterte jedes Verschleiern); längere Grenzen deshalb als `+` und Länge per `${#…}` (unter
  `LC_ALL=C`), im Register `@druckbar` als Folge von Stücken ≤ 255. Und busybox `realpath` kennt `-m` nicht, gibt
  einen vorhandenen Pfad trotzdem aus und endet mit 1 — `_pfad_normal` nimmt die Ausgabe nur bei Erfolg.
  `test_offsite_einrichten.sh` sucht Wiederholungen über 255 im Skript und prüft die Längengrenzen an den Rändern.
- **`scripts/offsite.sh`** lädt vollständige Ordner (mit `status.json`), deren `beginn` jünger als die Aufbewahrung
  ist und die am Ziel fehlen. **Fertig-Marke am Ziel ist `<ordner>/status.json`**, zuletzt hochgeladen — ein
  abgebrochener Ordner wird so nachgeholt. `server`: danach `delete --min-age` und `rmdirs`; `anbieter`: der Server
  löscht nie. Status an der Wurzel von `BACKUP_DIR` (644): `.offsite.lock` (eigene Sperre, Exit 75),
  `.offsite-laeuft`, `offsite.json` mit `letzte_erfolgreiche` (bei Fehler aus der vorigen Datei übernommen).
  `anbieter` darin ist nur der Typ des Ziel-Remotes, `meldung` ein fester Text — nie Remote-Name, Bucket, Pfad,
  Token; die rclone-Ausgabe geht nur ins Protokoll. Läuft auf dem Host und im Updater (busybox): Optionen wie in
  `backup.sh`.
- **`backup.sh` ruft es am Ende**, nach endgültigem Status, entferntem `.laeuft` und geschlossener Sperre (fd 9),
  nur nach Erfolg; der Upload ändert `letzter-lauf.json` nie. Die Unit hat dafür `TimeoutStartSec=infinity`.
- **Updater** (`sicherung.sh` wächst, keine neue Datei): Trigger `/update_status/offsite-trigger`, Log
  `/update_status/offsite.log`, Spiegel unter `offsite` in `sicherung.json`. `offsite_haelt_deploy` hält **nur
  automatische** Deploys (beide Varianten), solange `.offsite-laeuft` jünger als `OFFSITE_HOLD_MAX` (21600 s) ist —
  nicht in `sicherung_haelt_deploy`, denn ein manuelles Update soll nicht Stunden warten; ein abgebrochener Upload
  wird nachgeholt. `OFFSITE_HOLD_MAX` steht im `environment` des Updaters (Restart-Helper) und geht als
  `offsite.hold_max_s` in den Spiegel; darüber gilt der Upload als abgebrochen (`services/sicherung.OFFSITE_HOLD_MAX_S`
  nur als Vorgabe). **Verwaist**: Liegt `.offsite-laeuft`, aber `flock -n .offsite.lock` gelingt, ist der Lauf
  gestorben (typisch: Upload aus dem Portal, dessen Updater-Container ein Update ersetzt hat) — der Spiegel meldet
  `verwaist`, das Backend „abgebrochen“, und weder Deploy noch Knopf warten. Die Marke bleibt liegen, der nächste
  Lauf ersetzt sie. Geprüft wird nur bei liegender Marke (das kurze `flock -n` schnappte sonst einem startenden Lauf
  die Sperre weg); eine Verzeichnissperre (`.offsite.lock.d`, Host ohne flock) gilt immer als belegt. Ein Trigger
  bei belegter Sperre startet nichts und lässt `offsite.log` des laufenden stehen. `modus`/`aufbewahrung_tage`
  liest der Updater je Ziel aus `ziel.env`/`offsite.env` (keine Zugangsdaten), damit die Karte sie vor dem ersten
  Lauf zeigt.
- **Backend/Portal**: `services/sicherung.py` → Block `offsite` (`nicht_eingerichtet`/`ok`/`warnung` nach 48 h ohne
  Erfolg/`fehler`), Felder aus `offsite.json` nur über die Positivliste `_OFFSITE_FELDER`.
  `POST /api/admin/sicherung/hochladen` (202, 409, 503; Audit `admin.offsite.triggered`). Die Schutzstufe steht
  wörtlich in `SCHUTZ_TEXT` (`$lib/admin/sicherung.ts`); „nicht eingerichtet“ ist ein Hinweis, nie am Reiter. Kein
  Download, kein Wiederherstellen im Portal.
- Gegen einen echten Anbieter (Object Lock, OneDrive, auch gegen echtes Microsoft) nur im Betrieb geprüft, nicht in
  der CI. `install.ps1` hat keine Kopie außer Haus (auch keinen Backup-Timer) und keine Einrichtung im Portal.

Tests: `backend/tests/test_wiederherstellung.py` (Regeln, dann durch die App), `test_wiederherstellung_api.py`,
`test_sicherung_status.py`, `scripts/tests/test_backup_status.sh`, `scripts/tests/test_install.sh`,
`scripts/tests/test_offsite.sh`, `scripts/tests/test_offsite_einrichten.sh` (rclone-Attrappe, ohne Docker),
`scripts/tests/test_offsite_busybox.sh` (`offsite.sh` in `bash:5.2`, also mit busybox-Werkzeugen wie im Updater),
`scripts/tests/test_offsite_einrichten_busybox.sh` (`rclone_typ` von `offsite-einrichten.sh` ebenso, unter musl),
`docker/updater/tests/test_sicherung.sh`, `docker/updater/tests/test_sicherung_busybox.sh` (Updater-Logik unter
busybox), `backend/tests/test_sicherung_auftraege.py`, `test_sicherung_bestaetigen.py`, `test_sicherung_pfad.py`,
`test_offsite_ziele_api.py` (auch Token, Laufwerk per gestelltem Graph, 409 vor der Mail), `test_offsite_register.py`
(Register gegen Skript, Sperrliste, Token-Leser), `test_offsite_onedrive.py` (gestelltes Microsoft),
`frontend/e2e/wiederherstellung.spec.ts`, `frontend/e2e/sicherung-im-admin.spec.ts`, `sicherung-einbinden.spec.ts`,
`sicherung-verzeichnis.spec.ts`, `sicherung-skripte.spec.ts`, `offsite-ziele.spec.ts`, `offsite-ziel-anlegen.spec.ts`
(Kacheln, Formular aus dem Register, Token), `offsite-onedrive.spec.ts`. Anwenderdoku:
`wiki/Installation-und-Setup.md`, „Backup und Wiederherstellung“ und „Kopie außer Haus“; Entra-App:
`docs/onedrive-entra-app.md`.

### Der Routing-Graph und der Deploy

Zwei Dateien entscheiden hier, und man muss sie auseinanderhalten.
`.graph_fingerprint` (Region + Encoded Values + Abbiegeverbote) schreibt `graphhopper/
entrypoint.sh` **vor** dem Import — er sagt, *wofür* ein Graph gebaut wurde, und
belegt **nicht**, dass er fertig ist. `edges` legt GraphHopper erst bei einem
vollständigen Graphen an; das ist der Vollständigkeitsbeleg, und alle drei
Stellen benutzen inzwischen ihn.

Am 2026-09-19 fehlte diese Unterscheidung und das Routing war weg: Ein
Auto-Deploy (nightly, mehrmals täglich) traf einen laufenden Import und ließ
einen Torso zurück — Bruchstücke plus den `location_index` eines anderen
Graphen, dazu einen passenden Fingerprint. Der Entrypoint sah „Fingerprint
stimmt", ließ alles liegen, GraphHopper importierte 13 Minuten neu, las den
fremden Index und starb an `location index was opened with incorrect graph`.
`restart: unless-stopped` fing von vorn an.

Drei Stellen, jede mit eigenem Test:

- **`graphhopper/entrypoint.sh`** wirft ein Verzeichnis ohne `edges` weg und baut
  neu (`tests/test_entrypoint_graph_zustand.sh`). Der Wipe ist weiter
  `rm -rf "$GRAPH_DIR"/*` und fasst damit Punktdateien **nicht** an — auf
  `.staging`/`.old` verlässt sich der Regionswechsel; wer hier auf `find -delete`
  oder `dotglob` umstellt, löscht einem laufenden Wechsel den halb gebauten
  Graphen.
- **`docker/updater/graphhopper-deploy.sh`** nimmt den Dienst aus dem Deploy,
  solange er baut, und zieht ihn danach nach. Von **beiden** Updater-Varianten
  gesourct — dieselbe Begründung wie bei `region-hook.sh`. Gedeckelt durch
  `GH_IMPORT_GRACE` (4 h), sonst schnitte ein Container, der aus einem anderen
  Grund nie fertig wird, den Dienst dauerhaft von Updates ab.
  `tests/test_graphhopper_import_deploy.sh` prüft die Entscheidung ohne Docker
  und die Verdrahtung in `update-images.sh` mit.
- **`switch-region.sh`**, Notbremse in `_on_exit`: startet GraphHopper nur gegen
  ein Verzeichnis mit Fingerprint **und** `edges` (`test_switch_region.sh`,
  Fall 12b).

Ein vierter Leser kommt ohne Schreibrecht aus: die öffentliche Statusseite nennt
einen laufenden Neuaufbau als Grund für die Routing-Pause
(`app/services/graph_aufbau.py`, lesende Mounts). Sie verlässt sich darauf, dass der
Fingerprint **unmittelbar vor** dem Import geschrieben wird — seine Änderungszeit ist
der Beginn — und deckelt mit derselben Frist wie `GH_IMPORT_GRACE`. Wer den
Fingerprint woanders schreibt, zieht `tests/test_graph_aufbau.py` mit. Dieselbe
Erkennung zeigt das Admin-Portal in der Kartenregion (`graph_build` in
`GET /api/admin/region/status`), dort zusätzlich den Import **über** der Frist als
„hängt" — öffentlich ist der nur noch eine Störung (`graph_zustand` vs.
`laufender_aufbau`; `frontend/e2e/graph-aufbau-im-admin.spec.ts`). Und noch einmal im
Updater, als Shell: `region_graph_building` in `docker/updater/region-hook.sh` hält
einen fälligen Regionswechsel zurück, solange gebaut wird — das Backend lehnt nur
den *sofortigen* ab, geplante dürfen liegen (`test_region_schedule.sh`, Fälle 9–16).
Zwei Umsetzungen derselben Regel; wer eine ändert, zieht die andere mit.

### Geofabrik-Adressen: der Pfad bleibt, die Adresse wird gehoben

Seit November 2026 legt Geofabrik jede Region in ein eigenes Verzeichnis:
`europe/germany/berlin/berlin-latest.osm.pbf` statt `europe/germany/berlin-latest.osm.pbf`
(die alte Adresse liefert 404, ohne Weiterleitung; Kontinente lagen vorher in der Wurzel).
Der **Regionspfad** (`europe/germany/berlin`) ist derselbe geblieben, und an ihm hängt alles
Bestehende: `OSM_SOURCES`, der Hash im Dateinamen einer Kombination und damit der
Graph-Fingerprint. Der Dateiname einer Einzelregion (`berlin-latest.osm.pbf`) ändert sich auch
nicht — ein Update baut deshalb keinen Graphen neu.

Adressen im alten Schema stehen auf Bestandsinstallationen in `.env`, `.region` und
geplanten Wechseln. Sie werden **gehoben**, nicht abgelehnt, an drei Stellen mit derselben Regel
(neues Schema = die letzten beiden Segmente des Dateistamms sind gleich):
`geofabrik.pfad_aus_stamm`/`pbf_url` (auch in `validate_region_url`), der Kopf von
`graphhopper/entrypoint.sh` und `_geofabrik_neu`/`_geofabrik_url` in `switch-region.sh`. Wer eine
ändert, zieht die anderen mit. Tests: `tests/test_geofabrik_neue_pfade.py`,
`test_entrypoint_region.sh` (Fälle 4–8), `test_switch_region.sh` (1g, 1h).

**Der Region-Job der CI fragt Geofabrik nicht.** Am selben Tag war Geofabrik von den
Runnern aus stundenlang nur zeitweise erreichbar, und jeder Merge hing am Glück. Seitdem
antwortet im Job `region-switch` ein Spiegel (`.github/region-spiegel/`) unter dem Namen
`download.geofabrik.de`: Netzwerk-Alias im Compose-Netz, Zertifikat einer Test-CA, der
nur der Updater dort vertraut (`CURL_CA_BUNDLE`), Berlin aus dem Tagescache, den `caches`
füllt. Der Updater bleibt unverändert, auch seine Allowlist — wer stattdessen eine
Basis-URL einführt, öffnet die Sicherheitsgrenze. Eine erneute Umstellung bei Geofabrik
bemerkt damit nur noch `caches` beim Laden, nicht mehr jeder PR. Der Spiegel liegt im
**selben** Schema wie `pbf_url`/`_geofabrik_url`; `test_geofabrik_spiegel.sh` prüft das am
Original. Der Schritt „Beleg: Berlin kam vom Geofabrik-Spiegel“ im Job verlangt HEAD,
`.md5` und Download im Protokoll des Spiegels — sonst wäre ein grüner Lauf, der am
Spiegel vorbei doch Geofabrik erreicht hat, nicht von einem echten zu unterscheiden.

### Eigene Overpass-Instanz: gefragt nur bei passender Region

Optionaler Dienst `overpass` (`docker/overpass`, Plan
`docs/superpowers/plans/2026-10-09-eigene-overpass-instanz.md`, oben die Abweichungen). Er
steht immer in `docker-compose.yml` und **ruht** ohne `OVERPASS_LOCAL=true` (`sleep infinity`
vor jedem Zugriff auf `/db`, Test 13). Mit ihm baut er aus dem PBF in `osm_data`, das
GraphHopper geladen hat, eine Overpass-Datenbank. Drei Dinge, die man kennen muss:

- **Dieselben Lehren wie beim Graphen.** `.fingerprint` (Datei, Größe, Replikationsstand,
  Overpass-Fassung) vor dem Import, `.fertig` danach — nur `.fertig` belegt eine Datenbank.
  Neu gebaut wird in `staging/`, `aktiv/` antwortet weiter, getauscht wird erst fertig; ein
  gescheiterter Import (`.import_fehler`) wird erst nach `OP_RETRY_S` wiederholt. **Kein**
  `rm -rf /db/*` (Test 12). Alle Skripte des Base-Images rechnen fest mit `/db/db`, deshalb
  ist das ein Verweis auf `aktiv`. Die Entscheidungen stehen ohne Docker in
  `docker/overpass/lib.sh` (`test_entscheidungen.sh`); `region-source.sh` ist eine Kopie der
  Datei von GraphHopper (`test_region_source_gleich.sh`) — wer eine ändert, zieht die andere mit.
- **Leer ist nicht „nichts gefunden", solange die Region nicht passt.** Das Backend liest
  `status.json` (lesend gemountet, `services/overpass_lokal.py`) und fragt die eigene Instanz
  (Host `OVERPASS_LOKAL_HOST`, Vorgabe `overpass`) nur, wenn die Region ihrer **aktiven**
  Datenbank `_read_active_region()["filename"]` ist. Sonst geht es zur nächsten URL in
  `OVERPASS_URLS`; ist keine da, `OverpassNichtBereit(grund)` → 503 mit `MELDUNG[grund]`
  (Brücken, Tankstellen; `DurchfahrtsHoehen` zeigt den Text), Probe `building`. Region und
  Stand stehen im Schlüssel des Zwischenspeichers — eine Antwort der alten Region kommt nach
  dem Wechsel nie zurück. Wer einen weiteren Overpass-Leser baut, der über die Region
  hinausfragen kann, ruft `_post_overpass(lokal_erlaubt=False)`. Der Rastplatz-Import je Land
  tut das nur, wenn das Land nicht ganz in der Region liegt (`rastplatz_osm.land_ganz_in_region`,
  `LOKAL_ANTEIL` 99 % laut Geofabrik-Index; `rastplatz_osm_lauf.lokal_erlaubt`); findet die eigene
  Instanz im ganzen Land nichts (Landesfläche fehlt), fragt er öffentlich nach — nie ein leeres Land.
- **Slots je Server**, nicht für alle zusammen: öffentlich `OEFFENTLICH_SLOTS` (2), eigene
  `OVERPASS_LOCAL_SLOTS` (= `OVERPASS_RATE_LIMIT` des Dienstes). Genommen je URL in der
  Schleife, nicht um sie herum. `last_check()["quelle"]` nennt `eigene` oder den Host.

**Ein Deploy wartet auf den Import**: `graphhopper-deploy.sh` (Abschnitt Overpass) nimmt den Dienst aus dem Deploy,
solange `/db/status.json` per `docker exec` `"zustand":"import"` meldet, und zieht ihn danach nach (`_deploy_deferred_overpass`,
`op_deploy_overpass` in **beiden** Updatern), gedeckelt durch `OP_IMPORT_GRACE` (24 h). Per `exec`, nicht per Mount — eine
Compose-Datei von vor der Regel reicht. Test: `docker/updater/tests/test_overpass_import_deploy.sh`.
Diffs holt das Base-Image (`update_overpass.sh`) stündlich, wenn der PBF-Kopf eine
Replikationsquelle nennt — nur bei einer einzelnen Geofabrik-Datei, nicht bei `OSM_SOURCES`.
Im Updater stehen **keine** `OVERPASS_*` außer dem Image: seine Umgebung geht in Compose vor
die `.env`, und ein leerer Wert schaltete die Instanz bei jedem Update ab. Installer:
`--overpass`/`--overpass-fallback` (`_overpass_waehlen`, `_overpass_env`; `install.ps1`
`Get-OverpassWahl`, `Set-OverpassEnv`), geschrieben nur, wenn die Compose-Datei vom Release
den Dienst kennt. Tests: `docker/overpass/tests/`, `tests/test_overpass_eigene_instanz.py`,
`tests/test_overpass.py`, `scripts/tests/test_install.sh`, `frontend/e2e/durchfahrtshoehen.spec.ts`.
Anwenderdoku: `wiki/Installation-und-Setup.md`, „Eigene Overpass-Instanz".

### Speicher: Import im Heap, Betrieb per MMAP

`graphhopper/entrypoint.sh` startet in **zwei Phasen**, wenn `GH_COMMAND=server`
und kein `edges` da ist: erst `import` mit `RAM_STORE` und nur `JAVA_OPTS`, dann
`server` mit `GH_DATAACCESS` (Standard `MMAP`) und zusätzlich
`GH_SERVER_JAVA_OPTS`. `-Xmx` in `JAVA_OPTS` bemisst also den **Import** — darauf
beziehen sich Installer, Wiki und der Regionswechsel (`region.py` erzeugt es aus
der RAM-Schätzung) —, im Betrieb liegt der Graph im Seitencache und die JVM
bleibt weit darunter. Das Dateiformat ist bei beiden Zugriffsarten dasselbe.
`GH_COMMAND=import` (Regionswechsel) bleibt einphasig mit `RAM_STORE`. Wer die
Server-Phase anders konfiguriert, setzt `GH_SERVER_JAVA_OPTS` komplett, nicht
ergänzend; die Vorgabe (Heap im Leerlauf zurückgeben, bei OOM beenden) steht nur
im Entrypoint.

### Abbiegeverbote: beide Profile mit `turn_costs`

Ohne `turn_costs` im Profil kennt GraphHopper **keine** OSM-Abbiegeverbote — bis
2026-10 war das bei `car` und `truck` der Fall. Gemeldet an der B 472 bei
Peißenberg (Anschluss WM 15): die Route nahm die Auffahrt regelkonform hinauf
und bog an ihrer Spitze per Haarnadel in die Gegenrichtung ab, über ein
`only_right_turn` hinweg. Sichtbar wurde es mit der Straßenpräferenz
„standard", weil die Strafe auf `TERTIARY` den Weg über die Rampen billiger
macht. `graphhopper/entrypoint.sh` setzt `turn_costs` deshalb für beide
Profile, und der Wert steht im Fingerprint: ein Graph ohne sie wird neu gebaut
(`test_entrypoint_graph_zustand.sh`, Fall 4b; die erzeugte Konfiguration prüft
`test_entrypoint_start_phasen.sh`, Fall 1b).

Das braucht **GraphHopper ≥ 10.2**. 9.1 bricht den Import mit `turn_costs` an
gültigen `no_entry`/`no_exit`-Relationen mit Via-Weg und mehreren from- oder
to-Wegen ab (`fromEdges and toEdges cannot be size > 1 at the same time`,
GraphHopper #3086/#3100). Solche gibt es in DACH; nach #594 kam auf 9.1 kein
Import mehr durch, und weil der Entrypoint den Torso danach wegräumt, drehte
der Container im Kreis. Die Fassung steht deshalb ebenfalls im Fingerprint
(`GH_VERSION` aus dem Dockerfile, Fall 4c): das Speicherformat wechselt
zwischen den Versionen, und einen fremden Graphen lädt GraphHopper nicht.
Wer `GH_VERSION` hebt, baut damit auf jeder Installation den Graphen neu.

**Kein CH.** Mit `turn_costs` wäre die Contraction Hierarchy für `car`
kantenbasiert — die teuerste Phase des Imports an Heap und Zeit, für einen
Nutzen nur bei „schnell" ohne Fahrzeughöhe (alles andere schickt ein Custom
Model und `ch.disable`). `profiles_ch` fehlt deshalb; jede Anfrage läuft
flexibel. Nicht im Fingerprint: ein fertiger Graph mit CH-Daten lädt weiter
(`test_entrypoint_start_phasen.sh`, Fall 1c).

**Stattdessen LM** (`profiles_lm`, nur `car`), seit eine Route Bayern–Albanien an der
Frist des Backends abbrach. Gemessen auf Österreich: „schnell" und „standard" 2–2,6×
schneller, Routen bitgleich; „kürzeste" wurde mit LM *langsamer* und schickt deshalb
`lm.disable` (`routing._payload`). LM verträgt das Custom Model je Anfrage nur, solange
es Gewichte **nicht senkt** — Priority ≤ 1, Geschwindigkeit nur per `limit_to`,
`distance_influence` ≥ 90 (`car.json`); sonst werden Routen falsch, nicht nur langsam.
`tests/test_routing_landmarks.py` hält das fest. Vier Dinge im Entrypoint:

- **Nicht im Fingerprint.** Einem fertigen Graphen ohne Landmarks rechnet ein eigener
  `import`-Lauf (RAM_STORE, JAVA_OPTS) sie nach — kein Neuaufbau beim Update. Getrennt
  vom eigentlichen Import, damit dessen Speicherspitze bleibt (Österreich: Import
  10,2 GB Heap, LM 4,3 GB).
- **Der Server bekommt `profiles_lm` nur, wenn `landmarks_car` fertig daliegt.** Sonst
  rechnete GraphHopper sie beim Laden selbst — per MMAP, mit `ExitOnOutOfMemoryError`.
- **`.lm_vorbereitung`** liegt, solange gerechnet wird; ein Start, der sie vorfindet,
  verwirft die halben `landmarks_*`. Dieselbe Marke lesen `graphhopper-deploy.sh`,
  `region_graph_building` und `graph_aufbau.py` (gemeldet als `import`) — `edges` liegt
  dann schon und belegt nichts. Wer die Marke umbenennt, zieht alle drei mit.
- **Scheitern ist kein Ausfall.** Der Server läuft ohne LM; `.lm_gescheitert` hält den
  Fingerprint fest, ein neuer Versuch kommt erst mit neuem Graphen oder nach Löschen der
  Datei — bewusst nicht mit anderen `JAVA_OPTS`: der Import-Container des Wechsels hat
  andere als der Server danach, und dessen Versuch fiele in die Gesundheitsfrist. `GH_COMMAND=import` (Regionswechsel) rechnet LM gleich mit, weil
  `switch-region.sh` nach dem Tausch nur `REGION_HEALTH_TIMEOUT` auf den Server wartet.

`GH_LM=false` schaltet LM ab. Tests: `test_entrypoint_start_phasen.sh` (Fälle 1, 6, 8–11, 10b),
`test_entrypoint_graph_zustand.sh` (7, 8), `test_graphhopper_import_deploy.sh` (2b),
`test_region_schedule.sh` (17, 18), `tests/test_graph_aufbau.py`.

Die Frist des Backends trägt den Rest: `GRAPHHOPPER_TIMEOUT_S` (Standard 180 s, früher
fest 30 s). Ein Abbruch danach ist `RoutingTimeoutError` → 504 mit eigener Meldung, ohne
Rückfall-Wiederholung (`tests/test_routing_frist.py`) — nicht „Routing-Dienst nicht
verfügbar", denn GraphHopper lief.

### Die Wegpunktreihenfolge gehört dem Menschen

`order_index` ist die Wahrheit, und `calculate_route` leitet ihn **nicht** aus der
fertigen Route ab. Einmal tat sie es, und dabei schloss sich ein Kreis: die Punkte
gingen nach ihrer Lage entlang der *alten* Route in die Anfrage, und danach wurde
`order_index` aus der *neuen* zurückgeschrieben. Ein Umsortieren von Hand ging
zweimal verloren — es kam nie in die Anfrage hinein und wurde nach der Antwort
überschrieben; die Route blieb, wie sie war, die Liste sprang zurück.

Die Ausnahme sind die automatisch vorgeschlagenen Halte: das Frontend hängt
Technische Halte und Tankstopps ans **Ende** der Liste, obwohl sie in der Mitte
liegen, und ohne Einordnen führe der Konvoi an ihnen vorbei und wieder zurück
(der gemeldete Umweg von mehreren hundert Kilometern). Eingeordnet werden sie
anhand ihrer Projektion auf die **vorherige** Route — und nur einmal: danach
steht so ein Halt mitten in der Liste und ist ein Wegpunkt wie jeder andere.

Wer eingeordnet wird, sagt die Spalte `pending_placement` und **nicht** die
Position in der Liste (Migration `0046`). Zuerst wurde geraten — „der
zusammenhängende Lauf von `technical_stop` am Listenende" —, und das traf den
Normalfall, verschob aber auch einen Technischen Halt, den jemand bewusst als
*letzten* Wegpunkt gesetzt hatte. Die Marke kommt von der Herkunft: gesetzt beim
Anlegen eines Vorschlags (nur die beiden Stellen im Frontend setzen sie),
gelöscht, sobald der Wegpunkt einen Platz hat — durch die Routenberechnung,
durch Ziehen in der Liste oder durch ein ausdrücklich gesetztes `order_index`.
Dass sie **verfällt**, ist kein Detail: eine Marke, die bliebe, ließe denselben
Halt bei jedem Lauf erneut wandern, auch dorthin, wo ihn gerade jemand weggezogen
hat.

Die Entscheidung steht in `app/services/waypoint_order.py`, getrennt von Datenbank
und Routing-Dienst, und wird von `tests/test_wegpunkt_reihenfolge.py` ohne beides
geprüft — samt den drei Stellen, an denen die Marke verfällt. Der Backfill der
Migration steht aus demselben Grund als Funktion daneben und nicht in einer
`WHERE`-Bedingung (`tests/test_wegpunkt_platzierung_migration.py`, wie bei
`0039`): er entscheidet über Bestandsdaten.

**Route auf der Karte ziehen** (wie bei Google Maps) legt einen Wegpunkt *zwischen*
zwei bestehende: `$lib/route/einfuegen.ts` bestimmt den Platz aus der Lage des Griffs
auf der aktuellen Route (vorgeschlagene Halte sind keine Bezugspunkte), und
`POST …/waypoints` mit **ausdrücklichem** `order_index` rückt alle ab dieser Stelle
eins weiter. Nicht über den Reorder-Weg — der platzierte jeden wartenden Vorschlag
mit. Ohne `order_index` im Körper verschiebt das Anlegen nichts. Tests:
`tests/test_wegpunkt_reihenfolge.py` (Einfügen), `frontend/e2e/route-ziehen.spec.ts`.

**Punkte auf der Karte ziehen**: Wegpunkt-, Start- und Zielmarker sind in der Planung ziehbar
(`MapView.onPunktZiehen`, ohne Angabe fest — Tracking, Fahrer- und Share-Link geben keine). Gespeichert wird
über dieselben Aufrufe wie die Adresssuche (`updateWaypoint` mit `lat`/`lon`, `update` mit
`start_point`/`end_point`), danach bei vorhandener Route `calculateRoute`; `order_index` bleibt. Gibt der
Callback `false`, springt der Marker auf die Lage beim **Drücken** zurück (`pointerdown` — `dragstart` kommt
erst nach der ersten Bewegung). Marker-Ereignisse laufen bis zur Karte durch: `aufMarker` hält das Routenziehen
davon fern, sonst legte ein Wegpunkt auf der Linie beim Verschieben einen zweiten an. Während `loading` gibt die
Planung keinen Callback, also startet keine zweite Berechnung. Test: `frontend/e2e/punkte-ziehen.spec.ts`.

Die Kilometrierung für den Zeitplan kommt weiter aus der Projektion, sortiert aber
nichts mehr um. Sie wird monoton gehalten (`cumulative_along_route`): wo die Route
ein Stück doppelt befährt, trifft die Suche nach dem nächsten Streckenpunkt sonst
die falsche Vorbeifahrt, und aus der negativen Teilstrecke wird eine rückwärts
laufende Ankunftszeit.

### Halte-Empfehlung: geplante Halte zählen mit, und der Vermerk bleibt

`fuel.halteplan` simuliert die Lenkzeit **mit** den Wegpunkten, die eine Haltedauer
haben (`routing._geplante_halte`, über die Lage projiziert, nicht über `order_index`).
Ein geplanter Halt zählt als Technischer Halt, egal wie lang — so entschieden, ein
20-min-Tankhalt darf den TH ersetzen. Ein TH bis 30 min davor oder danach geht in ihm
auf. Lenkpause und Tagesruhe ersetzt er nur ab 45 min bzw. 11 h, sonst rücken sie
an seine Stelle. Gemeldet war ein TH wenige Kilometer hinter dem Tankhalt. Die
Liste nennt seitdem nur, was **fehlt**; das Frontend zählt nicht mehr selbst ab.

Was aufgeht, steht in `zusammengelegt` und wird am Wegpunkt **vermerkt** („+ TH",
„zugleich Technischer Halt (WOLKE), empfohlen 30 min") — Information darf beim
Zusammenlegen nicht verloren gehen. Abgeleitet, nicht gespeichert, damit der Vermerk
mit dem Halt mitwandert. `routing._halteanalyse` ist die eine Stelle für Ansicht und
Ausdruck und filtert übernommene Vorschläge heraus (kein „TH, zugleich TH"). Der Text
steht zweimal: `pdf.halt_vermerk` (Roadbook, Marschbefehl) und `$lib/route/halte.ts`
(`HaltVermerk.svelte`), dazu im Zeitplan der Begleit-App (`HALT_VERMERK_LABELS` in `packages/track-api`); wer einen ändert, zieht die anderen mit. Auf der Karte steht der Vermerk in der
Wegpunkt-Blase (`$lib/route/wegpunktblase.ts`): Planung und Tracking-Ansicht reichen ihn aus `fuel_analysis` als
`haltVermerke` an `MapView`, Fahrer-, Lese-Link, App-Karte und Share-Link bekommen ihn am Wegpunkt
(`TrackWaypoint.zusammengelegt`, ebenso in `GET /api/convoys/share/{token}`; gerechnet von `_zusammengelegte_halte`
wie für den Ausdruck) — nur Art und Dauer, keine Wegpunkt-ID, kein km. Tests:
`tests/test_halte_mit_geplanten_halten.py`, `tests/test_halt_vermerk_oeffentliche_links.py`, `frontend/e2e/halt-vermerk.spec.ts`,
`frontend/e2e/wegpunktblase.spec.ts`.

**Übernommene Vorschläge veralten mit der Route.** Gemeldet: nach einer Umplanung (Höhe und
Gewicht sperrten den Brenner-Weg) lagen alle übernommenen Halte zu weit hinten, die Empfehlung
legte vor jeden einen neuen — zwei Tagesruhezeiten 45 km auseinander. Seitdem trägt ein
übernommener Halt `vorschlag_art` (Migration `0074`, Backfill über den alten Namen „Lenkpause
(km …)" als Funktion daneben), bis jemand Name, Art, Lage, Dauer, feste Abfahrt oder Grund ändert
(`halte_vorschlag.bleibt_vorschlag`, in `update_waypoint` und damit auch über MCP).
`routing._vorschlaege_abgleichen` rechnet die Empfehlung **ohne** diese Halte und gleicht ab
(gleiche Art, ±15 min Fahrzeit); was nicht passt, steht in `fuel_analysis.neu_verteilen`.
Ersetzt wird nur auf Knopfdruck (`POST …/halte/neu-verteilen`, ein Commit, neue Halte mit
`pending_placement`) — die Halteliste gehört dem Menschen wie die Reihenfolge. Kein Kilometer
mehr im Namen; er galt nur für die Route von damals. Tests: `tests/test_halte_neu_verteilen.py`,
`tests/test_wegpunkt_vorschlag_migration.py`, `frontend/e2e/halte-neu-verteilen.spec.ts`.

**Fähren sind Reisezeit, keine Lenkzeit.** Gemeldet: ein TH mitten in der Adria (Bari–Durrës),
die Tagesruhe kurz vor dem Hafen. `convoy_duration_s` rechnete die Strecke über See als
Landstraße. Jetzt fragt `routing.calculate_route` die Details `road_environment` und `time` mit
an; `services/faehre.py` macht daraus die Abschnitte (`routes.faehren`, Migration `0075`, `None` =
nicht ermittelt, `[]` = keine Fähre) mit der Dauer aus GraphHoppers Kantenzeit (OSM-Tag `duration`;
unplausibel → 25 km/h geschätzt, `geschaetzt`). `convoy_duration_s(ohne=…)` lässt die Meter auf See
aus, **`routes.duration_s` ist die Reisezeit mit den Überfahrten**; die Lenkzeit ist
`duration_s − Σ dauer_s` (`_halteanalyse`). `faehre.Zeitachse` ersetzt in `fuel.halteplan` und im
Zeitplan die lineare Umrechnung km↔Zeit: auf See keine Lenkzeit, ein dort fälliger Halt liegt am
Hafen davor. Die Überfahrt ist ein geplanter Halt, ab 9 h als Tagesruhe (reduzierte Tagesruhe,
Art. 4 g, an Bord nur mit Schlafkabine, Art. 9 — die Oberfläche sagt das dazu). Kennt der Graph
`road_environment` nicht, wird ohne Fährerkennung geroutet, wie beim Gewicht. Tests:
`tests/test_faehre.py`, `frontend/e2e/faehre.spec.ts`.

### Feste Abfahrt: die Haltezeit wird abgeleitet

Ein Halt ist über Minuten oder über `waypoints.abfahrt_fest` festgelegt (Migration `0099`, Ortszeit, `services/zeitplan.py`;
Spec `docs/superpowers/specs/2026-12-23-feste-abfahrtszeit-design.md`). Vier Dinge:

- **Gelesen wird überall nur `hold_duration_min`** (Halte-Empfehlung, PDF, Roadbook, Links); bei fester Abfahrt schreibt
  `zeitplan.setzen` es, in `calculate_route` **vor** `_halteanalyse`. Ankunft nach der Abfahrt: Haltezeit 0, erkennbar an
  `planned_departure > abfahrt_fest`.
- **Der Zeitplan zieht ohne Routing nach** (`zeitplan.nachziehen`): nach geänderter Haltezeit, Abfahrt, Abmarschzeit und nach
  dem Löschen. Wegpunkte ohne `planned_arrival` bleiben außen vor, sie lagen noch auf keiner Route. Wer einen weiteren Weg
  baut, der eins davon ändert, ruft es mit.
- **Eine neue Haltezeit ohne das Feld löst die Abfahrt** (alte Clients); das Formular schickt beides, MCP löst bei jeder
  `haltedauer_min`. Ein anderer Marschtag nimmt sie mit (`tage_verschoben`, gerundet: 22:00 → 01:00 ist kein Tag).
- **Eine Maske** für Anlegen und Bearbeiten: `HaltFestlegen.svelte`, Rechnung in `$lib/route/haltzeit.ts` (in UTC, sonst
  fehlte über die Zeitumstellung eine Stunde gegenüber dem Server).

Tests: `tests/test_wegpunkt_abfahrt_fest.py`, `frontend/e2e/wegpunkt-abfahrtszeit.spec.ts`. Anwenderdoku:
`wiki/Konvoi-Planung.md`, „Wegpunkte hinzufügen“.

### Abmarschzeit erreicht: erinnert wird immer, aktiviert nur mit Schalter

Die Startzeit allein ändert den Status nicht. `AbmarschHinweis.svelte` (Planung: **alle** Konvois der Liste, dazu die
Tracking-Ansicht; Regeln `$lib/konvoi/abmarsch.ts`) erinnert `admin`/`planer` ab der Startzeit bis zu 24 h und fragt vorher den
Stand beim Server nach. `convoys.auto_aktivieren` (Migration `0100`, Standard aus) lässt `services/auto_aktivierung.py`
den Konvoi alle 15 s fällig aktivieren. Drei Regeln:

- **Der Schalter gilt für eine Abfahrt**: Er geht aus, sobald der Konvoi die Planung verlässt (`update_convoy`, `durchlauf`).
  Sonst machte „Zurück in Planung" ihn sofort wieder aktiv. Wer eine weitere Stelle baut, die den Status setzt, zieht das mit.
- **Höchstens `NACHHOLEN` (1 h) zu spät**, verglichen in `Europe/Berlin`. Keine Lizenz oder abgelaufener Plan: keine Aktivierung.
- **`durchlauf` setzt, was `update_convoy` beim Wechsel aus der Planung setzt** (`aktiv_seit`, `fahrtaufzeichnung.vergessen`,
  Audit `convoy.automatisch_aktiviert` ohne Handelnden). Kommt dort etwas dazu, gehört es auch hierher.

Tests: `tests/test_auto_aktivierung.py`, `frontend/e2e/abmarsch-erinnerung.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`,
„Konvoi aktivieren und abschließen".

### Durchfahrtshöhen und Gewichtsgrenzen: gesperrt wird beim Routing, gezeigt wird danach

Das Custom Model in `services/routing.py` nimmt jede Kante mit `max_height` unter
dem höchsten Fahrzeug aus dem Graphen — das war schon immer so, aber still.
`services/durchfahrtshoehe.py` macht aus dem Path-Detail `max_height` die Liste
der Unterführungen, unter denen die Route trotzdem hindurchgeht, gespeichert in
`routes.durchfahrtshoehen` (Migration `0055`) wie der Kanalwechsel, gezeigt in
`DurchfahrtsHoehen.svelte` und im Marschbefehl.

Drei Dinge, die man kennen muss:

- **Gesperrt wird mit dem Größten im Verband** (`routing.verbandsgrenzen`): höchstes
  und schwerstes Fahrzeug, Fahrzeuge ohne Angabe zählen nicht. Bis 2026-10 stand dort
  `min()` — gesperrt wurde mit dem *niedrigsten* Fahrzeug, und ein Wechsellader neben
  einem MTW fuhr unter Brücken durch, die nur der MTW passiert
  (`tests/test_gewichtsgrenzen.py`, gemischter Verband).
- **GraphHopper rundet `max_height` auf 10 cm** (9.1 und 10.2, `MaxHeight.create`, Faktor
  0,1 mit `Math.round`): aus 3,85 m auf dem Schild werden 3,9 m im Graphen. Die
  Sperre `max_height < Fahrzeughöhe` kann deshalb ein Fahrzeug von 3,88 m unter
  ein 3,85-m-Schild schicken. Die Stufe `eng` (< 10 cm Spielraum) ist genau dafür
  da; die Sperre selbst ist unverändert.
- **Eine Beschränkung gilt je Kante, nicht je Schild.** `lat`/`lon` sind der erste
  Stützpunkt des Abschnitts; gemeldet war die Mautzufahrt am Karawankentunnel
  (`maxheight=4` ab dem Brückenende), deren Ring auf der Brücke lag. Jeder Eintrag
  (Höhe und Gewicht) trägt deshalb `linie` (`route_steps.abschnitt`, ausgedünnt),
  ab `ABSCHNITT_AB_M` (200 m) nennen Liste, Marschbefehl und Roadbook die Länge, und
  die Karte hebt die Teilstrecke hervor. Grenze und Text stehen zweimal:
  `route_steps.abschnitt_text` und `$lib/route/abschnitt.ts`.
- **`None` ist nicht `[]`.** `None` heißt „nicht ermittelt" (alte oder importierte
  Route), `[]` heißt „keine bekannte Beschränkung". Wer das zusammenlegt, behauptet
  bei jeder alten Route freie Fahrt.

Brücken **ohne** `maxheight` in OSM kennt GraphHopper nicht; gemieden werden sie
nicht. Gefunden werden sie nach der Berechnung in `services/bruecken.py`: Overpass
liefert alle `bridge=*`-Wege im 25-m-Korridor, gezählt wird, was die Linie
*kreuzt*. Das Frontend stößt die Suche an (`POST …/route/bruecken`), wie bei den
Tankstellen — die Berechnung soll nicht an einem fremden Dienst hängen. Ergebnis in
`routes.bruecken` (Migration `0056`), `None` = nicht gesucht; jede Neuberechnung setzt
es zurück, und ein Ergebnis zu einer inzwischen ersetzten Linie wird mit 409
verworfen. Drei Regeln, die man kennen muss:

- **Nicht exakt vergleichen.** Ob die Route über eine Brücke *fährt* oder nur an
  einem Knoten *anschließt*, wird mit Toleranzen (~2 m bzw. ~0,5 m) entschieden,
  nicht über die exakte Schnittmenge: GraphHopper und Overpass liefern dieselben
  OSM-Knoten, aber nicht zwingend bitgleich.
- **Bekannt ist bekannt.** Eine Kreuzung im Abschnitt eines Eintrags aus Stufe 1
  (über dessen `m`) steht nicht doppelt da.
- **Schnellstraßen zählen, nicht listen.** `routes.schnellstrassen` hält bei der
  Berechnung fest, wo `road_class` Autobahn oder Kraftfahrstraße ist; die Suche läuft
  später und hat das Detail nicht mehr.
- **Overpass hat zwei Slots je IP**, und die Instanz teilt sich eine. Nach der
  Berechnung laufen Sperrungen, Tankstellen und Brücken gleichzeitig los; die dritte
  bekam 429, und die Suche meldete „nicht erreichbar". `_post_overpass` lässt deshalb
  höchstens zwei zugleich laufen und fragt einen besetzten Server (429/502/503/504) nach
  einer Pause erneut, bevor es zum Spiegel geht. Ein `remark: runtime error` (Abbruch,
  HTTP 200, halbe Liste) ist ein Fehler — sonst stünde „keine Brücke gefunden" da.
- **Gleiche Abfrage, eine Anfrage.** `_post_overpass(cache_s=…)` bewahrt Antworten auf
  (Sperrungen 15 min, Tankstellen 6 h, Brücken 24 h; Schlüssel ist die Abfrage, Tankstellen
  auf ~10 m gerundet) und hängt eine gleiche, gerade laufende Abfrage an die erste an.
  Gespeichert werden Bytes, jeder Treffer ist ein neues Objekt — `traffic` schreibt in die
  Features. Fehler und Teilergebnisse nie. Den Status (`last_check`) setzt nur ein echter
  Abruf, sonst stünde ein Treffer als „ok, 0 ms" da. Tests: `tests/test_overpass.py`.
- **Lange Routen in Abschnitten, mit kurzem Timeout.** Overpass reserviert nach dem
  *angesagten* Timeout; eine Abfrage mit `timeout:90` wird unter Last zuerst abgewiesen.
  Brücken (`bruecken.abfragen`, 400 Punkte, 25 s) und Sperrungen entlang der Route
  (`overpass.abschnitte`, 50 Punkte, 20 s) gehen deshalb als einzelne Abfragen mit einem
  Punkt Überlappung, **nacheinander** (der zweite Slot bleibt frei), je Abschnitt im
  Zwischenspeicher, zusammengeführt ohne Doppelte. Scheitert einer, scheitert alles —
  eine halbe Liste sähe aus wie „nichts gefunden".

**Gewichtsgrenzen** gehen denselben Weg (`services/gewichtsgrenzen.py`,
`routes.gewichtsgrenzen`, Migration `0059`, `GewichtsGrenzen.svelte`), samt
**Achslast** (`vehicles.axle_load_kg`, Migration `0060`, `max_axle_load` im Graphen,
Einträge mit `art="achslast"`, 0,5-t-Raster, deshalb knapp schon unter 1 t), mit zwei
Unterschieden. „Anlieger frei" (`max_weight_except=destination`) sperrt nicht, sondern
wird gemieden (`_ANLIEGER_FAKTOR`) — sonst gäbe es zu einem Ziel dahinter keine Route;
führt sie doch hindurch, heißt die Stelle `ueberschritten`. Und `max_weight` kam erst
nach Stufe 1 in den Graphen: Kennt GraphHopper es nicht (Container noch nicht neu
gebaut), wiederholt `calculate_route` die Anfrage **ohne** Gewicht, statt das Routing
ganz zu verlieren; die Liste ist dann `None`. Wer weitere Encoded Values ins Backend
holt, braucht denselben Rückfall oder nimmt den Ausfall bis zum Neuaufbau in Kauf.
Findet GraphHopper mit den Sperren keine Verbindung, nennt die 422 die Werte
(`_keine_verbindung_message`).

Das **Roadbook** setzt alle drei Listen als Zeilen ohne Nummer an ihren Kilometer
(`roadbook.hinweis_rows`, `mit_hinweisen`) — auch die freien Stellen: „4,5 m, +85 cm"
sagt der Besatzung, wo sie nicht bremsen muss. Die Symbole ↕ ⚖ ⚠ ⊘ stehen in DejaVu
Sans; wer die Schrift tauscht, prüft sie (`test_das_symbol_steht_in_der_schrift`).

**Unerreichbare Punkte: Diagnose und Ausnahme** (`services/zufahrt.py` rein, `routing.diagnose`/`ausnahme_korridor`,
Migration `0094`, `KeineVerbindung.svelte`): Findet GraphHopper keine Verbindung, fragt `routing.diagnose` nach — jeder
Abschnitt einzeln (zwei Punkte, dieselben Sperren), ein Punkt mit zwei gescheiterten Abschnitten ist **nicht erreichbar**,
dann Sperrklasse für Sperrklasse weggelassen (`_payload(ohne=…)`, Klassen `zufahrt.HOEHE` … `GEBIET`). Die 422 trägt
dann `detail = {message, diagnose: {punkte, abschnitte}}` (Punkt, Ursache, Stelle, `vorschlag`, `ausnahme_moeglich`);
ohne Befund (oder nach `DIAGNOSE_FRIST_S`) bleibt es bei der alten Textmeldung. `mcp.context.translate` liest `message`.
Der **Vorschlag** ist die Außenseite der dem Punkt nächsten gebrochenen Sperre auf dem *kürzesten* Weg ohne sie, die vom
Nachbarn regulär erreichbar ist (`_zugang`, höchstens `_MAX_PRUEFUNGEN` Anfragen). Die **Ausnahme** (`waypoints.
zufahrt_ausnahme`, `convoys.start_/ziel_zufahrt_ausnahme`, Audit `waypoint.zufahrt_ausnahme` bzw. `convoy.updated`) wirkt
**nur, wenn die Route ohne sie scheitert** (`calculate_route(ausnahmen=…)`): dann gibt `ausnahme_korridor` die gebrochenen
Abschnitte der kürzesten Zufahrt frei, hinein vom vorigen und hinaus zum nächsten Punkt, als kleine Kreise um die Mitte
jedes Teilstücks (`zufahrt.korridor`, Areas `ausnahme_<i>`) — **kein Puffer um die Linie**: GraphHopper gibt eine Kante
frei, sobald sie die Fläche schneidet, und ein Puffer träfe an jeder Kreuzung die Nachbarkanten. Darin werden die harten
Regeln der **ausnahmefähigen** Klassen (`AUSNAHMEFAEHIG`: Gewicht, Achslast, Lkw, Zufahrt; nie Höhe, nie Kartengebiet)
zu Meidung (`_ANLIEGER_FAKTOR`). Ohne Ausnahme bleibt die Anfrage bytegleich. Genutzte stehen als
`routing_params.zufahrt_ausnahmen` (Namen) an der Route. Bekannte Grenze: eine Einbahnstraße als einzige gesperrte Zufahrt
— der Rückweg wird getrennt gesucht und kann eine andere Sperre brechen. Tests: `tests/test_zufahrt_diagnose.py`
(gestellter Graph mit Insel), `frontend/e2e/route-unerreichbar.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`,
„Keine Route gefunden: Punkt nicht erreichbar".

**Lkw-Verbote und Zufahrtsbeschränkungen** (`services/durchfahrtsverbote.py`,
`routes.durchfahrtsverbote`, Migration `0092`, `DurchfahrtsVerbote.svelte`): Bis 2026-12
kannte der Graph weder `hgv` noch `road_access`, ein 12-Tonner fuhr wie ein Pkw (gemeldet:
TÖL 5 und An der Osterleite, beide `hgv=no`, Altstadt Murnau über `motor_vehicle=destination`).
Beide stehen jetzt in `ENCODED_VALUES` und damit im Fingerprint (`test_entrypoint_graph_zustand.sh`,
Fall 4d). `routing._zufahrtsregeln`: `road_access` gilt für **jeden** Verband (`NO` sperrt, alles
außer `YES`/`OTHER` mit `_ANLIEGER_FAKTOR`), `hgv` nur, wenn `durchfahrtsverbote.ist_lkw` —
schwerstes Fahrzeug **über 3,5 t** (Zeichen 253; ohne Gewicht keine Lkw-Regel, die Liste sagt
`unbekannt`). `hgv == NO` sperrt, außer bei `road_class == SERVICE` (`_LKW_SERVICE_FAKTOR` 0,1): Vor Fähren sind die Spuren getrennt gemappt,
die Lkw-Spur mit `motorcar=no` (fehlt dem Profil `car`), die Pkw-Spur mit `hgv=no` — beide zu hieß 42 km um die Bucht von Kotor statt
Kamenari–Lepetane. `zufahrt.gesperrte_abschnitte` bildet die Regel nach. `DESTINATION`/`DELIVERY`/`AGRICULTURAL` wie „Anlieger frei",
`DISCOURAGED` 0,3. Die Werte sind die Enums `Hgv`/`RoadAccess` von GraphHopper 10.2 — ein
unbekannter Wert ließe **jede** Anfrage scheitern (`test_die_regeln_nennen_nur_werte_die_graphhopper_kennt`;
wer `GH_VERSION` hebt, prüft die Enums). Ohne `hgv`/`road_access` im Graphen derselbe Rückfall wie beim
Gewicht (Liste `None`). Gelistet wird nur, was die Route trotzdem befährt, Stufen `betroffen`/`unbekannt`/
`frei`; der Marschbefehl liest die Spalte über `route`, nicht über ein weiteres Argument. Die Texte
stehen zweimal: `durchfahrtsverbote.TEXTE` und `$lib/route/verbote.ts`. In der Word-Vorlage als Liste
`durchfahrtsverbote` (`marschbefehl_vorlage.kontext`, `LISTEN`, Beispiel), mit denselben Einträgen wie im PDF
(`hinweispflichtig`).

**Autobahn: Baustellen und Sperrungen** (`services/baustellen.py` rein, `POST …/route/baustellen`,
`routes.baustellen`, `vehicles.width_cm`, Migration `0098`, `Baustellen.svelte`; Spec
`docs/superpowers/specs/2026-12-22-autobahnbaustellen-design.md`): Breite, Gewicht und Zeitraum stehen nur im
**Meldungstext** der Autobahn-API. Nur Warnung, kein Umfahren. Sechs Dinge:

- **`width_cm` ist die Breite mit Spiegeln** (Zeichen 264), nicht die aus dem Fahrzeugschein. Verglichen wird mit dem
  breitesten und schwersten Fahrzeug (`verbandsgrenzen`-Regel).
- **Die Richtung entscheidet Winkel *und* Abstand.** Die Meldungen liegen auf OSM-Geometrie (gleiche Fahrbahn im
  Median 0 m, Gegenfahrbahn ab rund 9 m); an 1769 echten Meldungen: alle in Fahrtrichtung gefunden, keine in
  Gegenrichtung. Wer an `ABSTAND_M` oder der Abtastung dreht, prüft beides neu. Punktmeldungen (CLOSURE) haben keine
  Richtung → `pruefen`, nie rot.
- **Sperrungen** (`display_type` `CLOSURE`, `CLOSURE_ENTRY_EXIT`, Feld `art`) haben eine engere Lageregel
  (`SPERRUNG_ABSTAND_M`, `RAMPE_*`): Die Linie einer Rampe liegt oft teils auf der Fahrbahn; mit der Baustellenregel
  galten 46 von 168 auch dem Vorbeifahrenden, jetzt eine, und die ist gelb. Rot nur, wenn die geplante Durchfahrt
  selbst in die Sperrung fällt, sonst `zeit`. `isBlocked` ist in der API immer `false`, nicht darauf bauen.
- **Unlesbar ist nicht frei.** Eine unverstandene Zeile macht den ganzen Zeitraum `zeit_unklar`, die Stelle steht dann
  vorsorglich da. Spätere Bauphasen (`folgephasen`) und nicht abrufbare Autobahnen (`ausgefallen`) werden genannt;
  fallen alle Dienste aus, 502 und das alte Ergebnis bleibt. `None` heißt nicht geprüft.
- **Zeiten sind Ortszeit ohne Zone**, wie `convoys.start_time`. Die Durchfahrt rechnet geplante Halte mit
  (`_durchfahrtszeit`).
- **Geprüft wird von selbst** nach der Berechnung und beim Öffnen nach `ALT_NACH_MS`; „veraltet" rechnet das Frontend
  aus Breite, Gewicht und Startzeit (`$lib/route/baustellen.ts`). `grenze_text`/`zeitraum_text`/`stufe_text` stehen zweimal,
  beide gegen `backend/tests/proben/baustellen_texte.json` geprüft.

Schrift in den Hinweisblöcken der Route nimmt `--hinweis-*` aus `app.html` (je Design gemischt), nie `--text-muted` oder feste
Helltöne: auf getöntem Grund lagen die bei 1,1–2,8:1. `e2e/route-hinweise-lesbar.spec.ts` misst alle Blöcke in beiden Designs
(≥ 4,5:1); ein neuer Block kommt dort in `BLOECKE`.

Graue Schrift sonst nimmt `--text-2` oder `--text-muted`; beide halten auf jeder Fläche beider Designs 4,5:1, auch in den
Saison-Designs. Nicht zusätzlich per `opacity` abblenden (quittiert, vorbei, gesperrt → `--text-muted`) und keine festen
Weiß- oder Grauwerte auf Flächen, die mit dem Design wechseln: Die Adressfelder der Planung waren im hellen Design weiß auf
weiß. Platzhalter kommen aus `::placeholder` in `app.html`; Felder in fest weißen Dialogen setzen
`--platzhalter: var(--platzhalter-auf-weiss)`, sonst sehen Beispiele aus wie Eingaben (`e2e/platzhalter.spec.ts`). `e2e/schrift-lesbar.spec.ts` misst jeden Reiter (Messung
in `e2e/kontrast.ts`), graue wie farbige Schrift; nur weiße Schrift auf Knöpfen in Markenfarbe nicht.

Farbige Schrift (Status, Abzeichen, Fehler, Erfolg) nimmt auf Flächen, die mit dem Design wechseln, `--hinweis-rot|gelb|gruen|blau|lila`,
getönter Grund höchstens 25 % — keine festen Hexwerte. Links und aktive Reiter nehmen `--marke-schrift`, nie `--color-primary` als
Schrift; Fehler nie die Markenfarbe (bei blauem Branding waren sie blau). Fahrzeugstatus als Text: `statusSchrift()`, als Fläche
`statusColor()`. Gefüllte grüne Knöpfe und Banner nehmen `--gruen-flaeche` (weiße Schrift 5,4:1), hellere Grüntöne nur Punkte und Marker.
Feste Farben nur auf festem Grund (weiße Dialoge, `InfoPill`, Ersteinrichtung).

Fahrzeuge legt **ein** Dialog an und bearbeitet sie (`FahrzeugDialog.svelte`, Regeln `$lib/fahrzeug/formular.ts`), mit
Vorlagen (`vorlagen.ts`, eher große Werte ihrer Klasse; Tabelle auch in `wiki/Fahrzeuge.md`). Dialoge der Planung liegen
auf `z-index` 9100: über Schublade und Installationsbanner. Tests: `tests/test_baustellen.py`,
`frontend/e2e/autobahnbaustellen.spec.ts`, `fahrzeug-dialog.spec.ts`, `planung-am-telefon.spec.ts`.

**Linksabbiegen über Gegenverkehr** (`services/linksabbieger.py`, `routes.linksabbieger` und
`convoys.gemiedene_kreuzungen`, Migration `0095`, `Linksabbieger.svelte`; Spec
`docs/superpowers/specs/2026-12-15-linksabbieger-design.md`): Gemeldet an der Römerkesselstraße → B 17, die Route
war kürzer, aber ohne Abbiegespur. Kein Fehler, deshalb ein **Hinweis**, kein Meiden von Amts wegen. Vier Dinge:

- **Erkannt aus Anweisungen und Path-Details**, nicht aus dem Graphen: `sign` −2/−3, Kante ab dem Index `primary`/`trunk`
  und keine Rampe (`road_class_link`), Kante davor weder `primary`/`trunk`/`motorway` noch Rampe. Beides steht in jedem
  10.2-Graphen — **kein Fingerprint, kein Neuaufbau**. Eine Rampe ist nie ein Treffer (`kreuz_ll6_rampe` in
  `tests/proben/graphhopper_linksabbieger.json`, echte Antwort).
- **Nicht `turn_penalty`.** GraphHopper 11 kennt es, aber nur über Enum-EVs: eine Rampe von einer Einmündung
  unterscheidet es nicht. Geprüft und verworfen; wer GraphHopper hebt, liest erst die Spec.
- **Gemieden wird per Fläche im Custom Model**, wie das Kartengebiet: je Punkt ein Kreis (`RADIUS_M` 60), Regel
  `in_kreuzung_n && road_class` nicht PRIMARY/TRUNK/MOTORWAY → `FAKTOR` 0.01 (nie 0, sonst kein Weg zu einem Wegpunkt
  dahinter; ≤ 1 wegen LM). Beide schreiben `custom_model["areas"]`; `_payload` hängt an, überschreibt nicht, und die
  Gebietsregel (`!in_kartengebiet`) greift nicht auf die Kreise. Priorität gilt je Kante in beide Richtungen: gemieden
  werden die Nebenstraßen im Kreis ganz, auch geradeaus und das Abbiegen von der Hauptstraße hinein — das sagen
  Oberfläche und Wiki. Ein gemiedener Punkt, durch den die Route trotzdem führt,
  heißt `nicht_umfahrbar`.
- **`None` ist nicht `[]`**, wie bei den Lkw-Verboten. Der Text steht zweimal: `linksabbieger.text()` und
  `$lib/route/linksabbieger.ts`; `e2e/linksabbieger.spec.ts` vergleicht. `PUT` nimmt höchstens `MAX_PUNKTE` (50),
  legt Punkte ≤ 30 m zusammen, `[]` leert. Die Marke am Reiter zählt die Stellen, färbt aber nie rot.

Tests: `tests/test_linksabbieger.py` (Regel), `test_linksabbieger_routing.py` (Payload, Kartengebiet),
`test_linksabbieger_api.py` (durch die App), `test_linksabbieger_ausdruck.py` (PDF, Vorlage, Roadbook),
`frontend/e2e/linksabbieger.spec.ts`, `route-reiter.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`,
„Linksabbiegen über Gegenverkehr".

Tests: `tests/test_durchfahrtshoehen.py`, `tests/test_bruecken_ohne_hoehe.py`,
`tests/test_gewichtsgrenzen.py`, `tests/test_lkw_verbote.py`, `tests/test_roadbook.py` (Hinweise),
`frontend/e2e/durchfahrtshoehen.spec.ts`, `frontend/e2e/gewichtsgrenzen.spec.ts`,
`frontend/e2e/lkw-verbote.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`, „Durchfahrtshöhen",
„Gewichtsgrenzen" und „Lkw-Verbote und Zufahrtsbeschränkungen".

### Leitstellen: Anpassung je Organisation, Änderung per Vorschlag

Globale Leitstellen pflegt der Superadmin. Eine Organisation kann eine globale für
sich **anpassen** (`POST /api/org/leitstellen/{id}/anpassen`, optional mit
`einreichen`): eine org-eigene Zeile mit `basis_id` auf die globale (Migration `0078`,
eine je Organisation und Basis, partieller Unique-Index). Regeln in
`services/leitstellen_anpassung.py`. Drei Dinge, die man kennen muss:

- **Die Anpassung verdeckt die globale, nur für diese Organisation** — `sichtbar(org_id)`
  gilt für Liste, Karte **und** `_compute_kanalwechsel`. Sonst nennte der Kanalwechsel
  beide Anrufgruppen. Wer einen weiteren Leser von Leitstellen baut, nimmt denselben Filter.
- **Freigabe übernimmt, statt zu verdoppeln.** Ein `pending` mit Basis wird in die globale
  geschrieben (`uebernehmen`) und danach gelöscht; die Antwort ist die globale. Ohne Basis
  (neu oder Basis gelöscht, `SET NULL`) bleibt es beim alten Weg: die Zeile wird global.
  Abgelehnt bleibt die Anpassung die Fassung der Organisation.
- **`aktualisiert_at` setzt nur, wer Inhalt ändert** (`anpassung.geaendert`, in `_apply_update`
  und beim Grenzimport), nicht `onupdate`: Einreichen und Ablehnen sind keine Änderung.
  `basis_stand` gegen `aktualisiert_at` der Basis ergibt `basis_geaendert`.

Der Superadmin sieht je Vorschlag `aenderungen` (`unterschiede`, Fläche per `ST_Equals`).
Der Gebietspicker (`LeitstelleAreaPicker`) zeigt vergebene Flächen über `bestand` — das
GeoJSON der Übersicht —, nicht nur über `takenCodes`: gezeichnete und importierte Grenzen
haben keine Gebietsschlüssel. Die Maske ist **eine** Komponente für beide Portale
(`LeitstelleDialog.svelte`; die Seite liefert nur die Knöpfe als Snippet). Sie schließt nicht
per Klick daneben, stellt beim Bearbeiten die gespeicherte Auswahl wieder her
(`initialCodes` — sonst schickte ein ergänzter Kreis nur sich selbst) und schickt das Gebiet
nur mit, wenn es sich geändert hat (`areaSel` bleibt `null`). Entfernt wird ein Gebiet nur
ausdrücklich (`areaSel.entfernen` → `DELETE …/boundary`, `gebiet_entfernen`); leeren allein
heißt bei einer neuen Leitstelle nichts. Die Suche steht ohne DOM in
`$lib/geo/gebietssuche.ts`. Tests: `tests/test_leitstellen_anpassung.py`,
`frontend/e2e/leitstellen-anpassen.spec.ts`, `frontend/e2e/leitstellen-eingabe.spec.ts`. Anwenderdoku: `wiki/Benutzerhandbuch.md`,
„Globale Leitstellen für die eigene Organisation anpassen".

### Leitstellen zwischen Instanzen: Katalog holen, Vorschläge einreichen

Eine frische, selbst gehostete Instanz hat keine Leitstelle; der Hosting-Server (`CENTRAL_URL`,
derselbe wie für die Meldungen) hat den gepflegten Bestand. Beide Seiten in **einem** Code,
die Betriebsart entscheidet: `GET /api/leitstellen/katalog` und `POST /api/leitstellen/eingang`
gibt es nur bei `INSTANCE_MODE=hosting` (sonst 404), den Abgleich (`/api/leitstellen/abgleich`,
täglich und auf Knopfdruck, `abgleich_loop`) nur selbst gehostet. Router
`api/routes/leitstellen_zentrale.py` hängt **vor** `leitstellen` (sonst fängt `/{leitstelle_id}`
`/katalog` ab). Entscheidungen ohne Netz und Datenbank in `services/leitstellen_abgleich.py`,
Ausführung in `services/leitstellen_abgleich_lauf.py`, Migration `0080`. Plan:
`docs/superpowers/plans/2026-10-09-leitstellen-abgleich.md`.

- **Katalog und Einreichen nur mit Lizenz, sonst nichts** (seit 2026-12; vorher gab es Name und
  Gebiet frei). Der gepflegte Bestand ist die Arbeit des Herstellers; unter AGPL schützt nur, was
  den Server nicht ohne Lizenz verlässt. Geprüft in `services/datenbezug.py` (`pruefen`, rein):
  Signatur und `expires`, **gebunden** (ein Schlüssel ohne `instance_id` gälte überall, die Kennung im
  Kopf gibt der Client selbst an), `contract_until` + 14 Tage, nicht gesperrt, und **das Modul des
  Datensatzes** (`daten-leitstellen`, `daten-rastplaetze`; `benoetigtes_modul`, alter Name
  `leitstellen-funk` gilt als `daten-leitstellen`). Eine Basislizenz (`free`) bekommt keine gepflegten
  Daten; v1/v2 ohne Module beziehen weiter, außer mit `contract = free`. Nachlizenziert wird ohne Zutun
  des Kunden: Der Lizenzserver schickt die aufgewertete Lizenz als `lizenz_neu` mit der nächsten
  Meldung. Der Eingang (`*.eingang`) braucht kein Modul. Ein neuer Datensatz braucht sein Modul auch
  im Lizenzserver (`ausstellen.DATENMODULE`). Ablehnung ist 403 bzw.
  429 mit `detail.grund`/`detail.meldung`; die Instanz zeigt die Meldung und löscht nichts, ohne eigene
  gültige Lizenz fragt sie gar nicht erst. Jede Anfrage steht in `datenbezug_abrufe` (Migration `0083`,
  nur SHA-256 des Schlüssels, 180 Tage), je Schlüssel und Datensatz `GRENZE_JE_STUNDE`, gezählt in der
  Datenbank (hält über mehrere Backends). Sperren (Lizenz oder Instanz) und Übersicht im Superadmin-Portal
  unter Leitstellen (`/api/admin/datenbezug`, nur `hosting`, `DatenbezugUebersicht.svelte`). Ein weiterer
  Datensatz geht durch dieselbe `datenbezug.zulassen`.
- **Veröffentlichte, signierte Stände** (`services/datenstand.py`, Ablage `datenstand_ablage.py`,
  Tabelle `datenstaende`, Migration `0084`): Hinaus geht nur, was der Superadmin unter Leitstellen →
  *Datenstand* veröffentlicht hat — über `GET /api/daten/leitstellen/stand` **und** über den alten
  Katalog (bis zum ersten Veröffentlichen live). Signiert wird **je Auslieferung** über Datensatz,
  Version, SHA-256 der entpackten Bytes und die Instanzkennung des Empfängers; die Instanz prüft mit
  ihrer **eigenen** Kennung und dem öffentlichen Schlüssel im Code (`OEFFENTLICHER_SCHLUESSEL_B64`, nie
  aus der Umgebung) und übernimmt bei einem Fehler **nichts** — kein Ausweichen auf den Katalog. Nur
  404 (alter Hosting-Server, nichts veröffentlicht) führt zum Katalog. Leer ist die Konstante: dann
  gilt der Katalog wie vorher. Privater Schlüssel nur auf dem Hosting-Server
  (`DATENSTAND_SIGNATURSCHLUESSEL`), erzeugt lokal mit `scripts/datenschluessel-erzeugen.py`; wer die
  Konstante setzt, liefert damit die Prüfung aus. Einreichungen bleiben neben dem Stand, unsigniert.
- **Ein weiterer gepflegter Datensatz ist ein Eintrag** in `services/datensaetze.py` (`REGISTER`:
  Name, Bezeichnung, `eintraege(db)`, Schlüssel- und Anzeigefeld, optional `beilage`). Veröffentlichen,
  Änderungsliste, Lizenzprüfung, Signatur, Portal-Karte und das Abholen samt Prüfung auf der Instanz
  (`services/datenstand_abruf.py`) laufen dann mit; eigener Code ist nur die Übernahme auf der Instanz.
  Namen sind Teil von Adresse und Protokoll — nie umbenennen. `tests/test_datensaetze_register.py`
  schickt einen erfundenen Datensatz ganz durch. `lizenziert` und die nullbaren Funkfelder bleiben
  im Vertrag, alte Instanzen lesen sie. Plan und nächste Phasen (signierte Stände, weitere Datensätze,
  SaaS-Funktionen bei `selfhost`) stehen intern im Repo ConvoyPlan-Lizenzserver,
  `docs/architektur/2026-12-02-saas-und-onprem-trennen.md`.
- **Zwei Prüfwerte statt `lokal_geaendert`** (`zentral_hash` = `<gebiet>:<funk>`, `-` = nie
  übernommen): Lokale Änderung wird am Inhalt erkannt, kein Bearbeitungsweg muss etwas setzen.
  Getrennt, weil eine Instanz ohne Lizenz ihre Anrufgruppen selbst einträgt — ein gemeinsamer
  Wert hielte damit jede spätere Gebietsänderung der Zentrale auf. Konflikte werden gemeldet,
  nie still aufgelöst (`zentral-uebernehmen`, `zentral-behalten`); `zentral_stand` rückt nur
  ohne Konflikt vor, sonst verschwände er beim nächsten Lauf.
- **Nichts doppeln, nichts verlieren**: Ein neuer Eintrag, der sich mit einer eigenen
  unverknüpften Leitstelle überschneidet (Schlüssel oder > 5 % Fläche), wird ausgelassen und
  gemeldet. Ein leerer Katalog entfernt nichts. Zentral entfernt und lokal geändert: gelöst,
  nicht gelöscht.
- **Einreichen** ist der Vorschlagsweg der Organisationen über die Instanzgrenze: auf dem
  Hosting-Server `pending` mit `herkunft_*` statt Organisation, mit `zentral_id` als
  Änderungsvorschlag (`basis_id`, dieselbe Freigabe wie bei den Anpassungen). Rückmeldung ohne
  Rückkanal: Der Katalog nennt der Instanz den Stand ihrer Einreichungen; eine freigegebene neue
  wird beim nächsten Abgleich verknüpft (vor dem Planen, sonst kollidierte sie mit sich selbst).
  Den Vertrag `LeitstelleEingang` (`extra="forbid"`) nur erweitern — alte Instanzen schicken weiter.

Tests: `tests/test_leitstellen_abgleich.py` (Regeln), `tests/test_leitstellen_abgleich_instanzen.py`
(beide Seiten durch die App, echte Ed25519-Signaturen, gestellter Hosting-Server),
`tests/test_datenbezug.py` (Lizenzregel, Protokoll, Grenze, Sperren),
`tests/test_datenstand.py` (Signatur, Hash, Versionen, Auslieferung),
`tests/test_datensaetze_register.py` (ein Registereintrag reicht),
`frontend/e2e/leitstellen-abgleich.spec.ts`, `frontend/e2e/datenbezug-im-admin.spec.ts`,
`frontend/e2e/datenstand-im-admin.spec.ts`. Anwenderdoku: `wiki/Benutzerhandbuch.md`,
„Zentraler Leitstellen-Katalog".

### Rastplätze für Großfahrzeuge: der zweite gepflegte Datensatz

Erster Datensatz nach den Leitstellen, über dasselbe Register (`datensaetze.RASTPLAETZE`, Name
`rastplaetze`). Tabelle `rastplaetze` (Migration `0085`, `lat`/`lon` als Zahlen, kein PostGIS),
Vertrag `schemas/rastplatz.py` (`RastplatzEintrag` ist zugleich der Inhalt des Stands — Felder nur
hinzufügen, die Instanz liest mit `extra="ignore"`). Drei Regeln:

- **Gepflegt nur auf dem Hosting-Server** (`api/routes/rastplaetze.py`, Reiter *Rastplätze* samt
  Datenstand-Karte — `EIGENER_REITER` in der Admin-Seite hält sie aus dem Leitstellen-Reiter;
  GeoJSON-Import mit OSM-Tags, Duplikat < 150 m wird ausgelassen). Selbst gehostet 409 auf jedem
  Schreibweg.
- **Die Instanz spiegelt, sie gleicht nicht ab** (`services/rastplatz_abgleich.py`): jeder neue Stand
  ersetzt die Tabelle ganz, in einer Transaktion; nur signiert (`datenstand.aktiv()`, **kein**
  Katalog-Rückfall), nur mit Lizenz, ein ungültiger Eintrag verwirft alles, jeder Fehler lässt den
  Spiegel stehen. Läuft in `abgleich_loop` nach den Leitstellen, Ergebnis in `rastplaetze.abgleich`.
- **Empfohlen wird nur vor dem fälligen Punkt** (`services/rastplatz_empfehlung.py`, rein):
  `VORLAUF_KM` davor, `KORRIDOR_M` neben der Linie, `fahrtrichtung_grad` gegen den Kurs der Route,
  `max_laenge_m` gegen das längste Fahrzeug; Stellplätze nur bewertet (`reicht`). Angehängt in
  `routing._rastplaetze_anhaengen` an `DurationHalt.rastplaetze` (GET route und Berechnung, nicht
  im Ausdruck), Beiwerk: scheitert es, gibt es die Halte ohne. „Hier halten"
  (`RastplatzVorschlaege.svelte`) legt einen geplanten Halt **ohne** `vorschlag_art` an —
  „Halte neu verteilen" ersetzt ihn nie.

**Import aus OpenStreetMap** (`services/rastplatz_osm.py` rein, `rastplatz_osm_lauf.py` führt aus,
Migration `0086`, Karte *Aus OpenStreetMap übernehmen*): je Land, erst Vorschau, dann Übernehmen —
der Server rechnet den Plan dabei neu, der Client schickt nur das Land; beide über den
Zwischenspeicher von `overpass` (6 h). Nahe Objekte (< `NAH_M`) werden **ein** Eintrag (Rastanlage
vor Lkw-Parkplatz vor Parkplatz an der Autobahn). `osm_hash` ist der Inhalt, den der Import zuletzt
schrieb: weicht ein Eintrag ab, ist er **von Hand geändert** und bleibt; neben einem Eintrag der
Redaktion wird nichts angelegt; entfernt wird nur Unverändertes desselben Landes und nie bei einer
Antwort unter `MINDESTANTEIL` des Bestands. Fahrtrichtung kennt OSM nicht — von Hand nachtragen.
`quelle` geht mit dem Stand hinaus (Namensnennung), `osm_ref`/`osm_land`/`osm_hash` nicht.
**ODbL**: Einträge aus OSM dürfen die Empfänger unter derselben Lizenz weitergeben; der
Lizenzschutz des Datenstands hält für sie nur als Zugang, nicht als Ausschluss. Gegen ein echtes
Overpass ist die Abfrage nur im Betrieb geprüft, nicht in der CI. Ein ganzes Land in einer Abfrage (`timeout:120`) wies
Overpass im Betrieb ab („HTTPStatusError“): gefragt wird deshalb in Kacheln (`RAHMEN` je Land,
`KACHEL_GRAD`, je `(area.land)(bbox)`, 60 s), nacheinander, je Kachel im Zwischenspeicher, ohne
Doppelte zusammengeführt (`zusammenfuehren`); scheitert eine, scheitert alles, und die Meldung nennt
HTTP-Status, Overpass-Fehlertext und Abschnitt (`rastplatz_osm_lauf.fehlertext`). Ein Land sind über 10 000 Orte: „näher als
`NAH_M`" fragt ein Raster (`_Raster`), nicht jeder gegen jeden (bei 20 000 Orten 158 s, die Vorschau
endete in einer 502 ohne Text), und Abbilden und Planen laufen per `asyncio.to_thread`, nie in der
Event-Loop. `test_zusammenfassen_wie_jeder_gegen_jeden` hält das Ergebnis gleich.
Vorschau und Übernahme sind **Hintergrundaufträge** (`services/rastplatz_osm_auftrag.py`): `POST` antwortet
202 mit dem Auftrag, das Portal fragt `GET …/osm/auftrag` ab — als eine Anfrage gab ein Proxy davor nach
Minuten auf. Der Stand liegt in `system_settings` (jeder Knoten liest ihn, kein prozesslokaler Zustand),
einer zur Zeit (gleicher Auftrag = der laufende, anderer = 409), über `FRIST` gilt ein laufender als
abgebrochen. Das Protokoll schreibt den Start mit Adresse aus der Anfrage, das Ergebnis der Auftrag.

**Import aus dem Stellplatz-Informationsdienst** (SID, Toll Collect; `services/rastplatz_sid.py` rein,
`rastplatz_sid_lauf.py` führt aus, Migration `0087`, Karte *Aus dem Stellplatz-Informationsdienst übernehmen*):
statische Daten (DATEX II 2.3, `ParkingTablePublication`) per HTTPS von der Mobilithek, `SID_STATISCH_URL` mit
dem Zertifikat der Baustellen-Feeds (`OPENDATA_TRAFFIC_CLIENT_CERT`). Läuft durch denselben Hintergrundauftrag
wie OSM (`rastplatz_osm_auftrag`, Feld `quelle`; einer zur Zeit über beide). Die Nutzungsbedingungen von Toll
Collect verlangen Quellenangabe und bei Weitergabe die **vertragliche Bindung** der Empfänger, und Toll Collect
kann jederzeit kündigen — daher vier Regeln:
- **Eigene Ebene.** Neben einem Eintrag (< `NAH_M`, der *nächste*, nicht der erste — die Anlagen beider
  Fahrtrichtungen liegen dicht beieinander) wird die Anlage nur **angehängt** (`sid_ref`, `sid_daten`), die
  Spalten des Eintrags bleiben; sonst ein eigener Eintrag mit `sid_hash` (Handänderung wie bei `osm_hash`).
  `quelle` bleibt `redaktion`/`osm` — ein dritter Wert ließe ältere Instanzen den ganzen Stand verwerfen; die
  Herkunft trägt `quelle_sid`.
- **Wirksam nur über `rastplatz_sid.wirksam`**: SID füllt Lücken, überschreibt nie. Wer einen weiteren Leser
  der Tabelle baut (heute Datenstand und `routing._rastplaetze_anhaengen`), geht darüber.
- **Freigabe** (`rastplaetze.sid_freigegeben`, Standard aus): ohne sie geht nichts vom SID hinaus, eigene
  SID-Einträge fallen aus dem Stand. `quelle_sid` steht im Stand nur, wenn gesetzt — sonst änderte das Feld
  jeden Eintrag. Die Planung nennt Toll Collect samt Qualitätshinweis (`RastplatzVorschlaege.svelte`).
- **Zurücknehmbar**: „Alles aus dem SID entfernen" löscht eigene, löst angehängte, schaltet die Freigabe ab.
  Auf einer Instanz ohne gültige Lizenz kommt kein neuer Stand an — deshalb liest sie Einträge mit
  `quelle_sid` dann nicht mehr (`rastplatz_abgleich.sid_erlaubt`, Planung und Portal) und löscht sie in
  `abgleich_loop` (`sid_bereinigen`, auch ohne `CENTRAL_URL`), ganz, weil der Stand nicht sagt, welches Feld
  vom SID kam; der gemerkte Stand wird vergessen, eine neue Lizenz holt alles wieder. Toll Collect verlangt
  mit dem Ende der Rechte die Löschung (Ziffern 4.4, 5.4). Wer einen weiteren Leser des Spiegels baut, fragt
  `sid_erlaubt`.
Getestet gegen einen echten Auszug (`tests/proben/sid_statisch_auszug.xml`): private Autohöfe heißen `DE-PR-…`,
und `parkingOccupanyDetectionType` steht mit Tippfehler im Schema. Die dynamischen Daten (Belegung) sind nicht
angebunden. Tests: `tests/test_rastplaetze_sid.py`, `frontend/e2e/rastplaetze-sid-import.spec.ts`.

Tests: `tests/test_rastplaetze.py` (Regel, Pflege, Import, ganz durch mit echter Signatur,
manipulierter Stand), `tests/test_rastplaetze_osm.py` (Abbildung, Zusammenfassen, Abgleich,
gestelltes Overpass), `frontend/e2e/rastplaetze-in-der-planung.spec.ts`,
`frontend/e2e/rastplaetze-im-admin.spec.ts`, `frontend/e2e/rastplaetze-osm-import.spec.ts`,
`frontend/e2e/rastplaetze-sid-import.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md` und
`wiki/Benutzerhandbuch.md`, „Rastplätze für Großfahrzeuge".

### Marschbefehl nach FwDV 100, Anlage 4

`services/pdf.py` setzt den Marschbefehl nach dem *Muster für einen Marschbefehl* der FwDV 100,
Anlage 4 (Stand 1999; gleichlautend z. B. bei der LFS Sachsen, S. 59–60). Die Website
(`convoyplan.de/marschbefehl/`) verspricht genau diese Gliederung und bietet eine Vorlage in
derselben an — wer hier umsortiert oder umbenennt, bricht diese Zusage.

- **Reihenfolge und Begriffe der FwDV**: Kopf (befehlende Stelle, Abgangsort/-datum/-zeit, „Befehl
  für den Marsch in den Raum …“, Karte), 1.–5. mit ihren Unterpunkten, dann **Anlagen** und
  **Verteiler ohne Ziffer**, Unterschrift (Name, Dienststellung). Jeder Punkt wird gedruckt, ein
  leerer mit „-“ — „die Reihenfolge der Hauptziffern ist aber immer einzuhalten“. Eine Hauptziffer
  nicht wieder wegfallen lassen, wenn sie leer ist.
- **App-Ergänzungen an FwDV-Stellen**, nie als eigene Ziffer: Beflaggung, Durchlaufpunkte,
  Fahrzeugmaße, Durchfahrtshöhen, Gewichtsgrenzen unter 3. „Besondere Einzelheiten je nach Lage“,
  Kanalwechsel unter 5. „Kommunikationsverbindungen während des Marsches“.
- **Abgeleitet wird an einer Stelle** (`pdf.feld`, `schliessender`, `platz_fuehrung`,
  `aerztliche_versorgung`, `durchschnitt_kmh`, `marschpausen`, `marschraum`, die `*_STANDARD`-Texte);
  die Word-Vorlage ruft dieselben Funktionen. Geraten wird nicht: ohne Sonderfunktion
  „Führungsfahrzeug“ bleibt der Platz der Führungskraft leer.
- **Marschpausen a) / b)**: Technischer Halt sowie Tank- und Wartungshalt unter a), **jeder** andere
  Halt unter b) — damit kein Halt aus dem Befehl fällt.
- **Abgangsdatum/-zeit = Export**, nicht der Marschbeginn; der steht unter „Ablaufzeit“.
- Felder: Migration `0076`. Das alte `versorgung` bleibt als „Ergänzend“ unter 4.; ein Freitext
  lässt sich nicht verlässlich auf die vier Unterpunkte verteilen. `update_convoy` leert die Felder
  aus `MARSCHBEFEHL_FELDER` bei mitgeschicktem `null` (das Formular schickt geleerte Felder so).
- Tests: `tests/test_marschbefehl_fwdv.py` (Reihenfolge im PDF und in der Beispielvorlage,
  Ableitungen, Leeren) und `frontend/e2e/marschbefehl-formular.spec.ts` (Gliederung des
  Formulars, jedes Feld in seine Spalte, geleert = `null`, Pflichtfelder). Ein neues Feld
  gehört in `BEFEHL_FWDV` im Formular **und** in die Liste der Spec. Ändert sich die Gliederung, zieht die Website mit
  (`src/data/marschbefehl.ts`, `scripts/marschbefehl-vorlage.py` im Website-Repo).

### Marschbefehl aus der Word-Vorlage: die Vorlage ist fremder Code

Neben dem fest gesetzten PDF (`services/pdf.py`) exportiert `GET /api/convoys/{id}/export/docx`
aus einer `.docx`-Vorlage der Organisation (`docxtpl`, Jinja2 im Word-Dokument). Der Org-Admin
lädt sie unter **Org-Admin → Marschbefehl** hoch (`api/routes/marschbefehl_vorlage.py`, Tabelle
`marschbefehl_vorlagen`, Migration `0073`, `bytea` wie die Bilder der Aktionsseite); ohne eigene
gilt die Beispielvorlage. Regeln in `services/marschbefehl_vorlage.py`. Vier Dinge, die man kennen
muss:

- **Sandbox, nicht nur Autoescape.** Jinja wertet Ausdrücke aus, und auf dem Hosting-Server teilen
  sich alle Organisationen einen Prozess. `_Sandbox` nimmt `range`, alle Filter außer `_FILTER`
  und die Breiten-Formatierer an `str` weg und deckelt `*`/`**`/`%`. `str.format` geht in Jinja an
  `is_safe_attribute` vorbei (`wrap_str_format`) — gesperrt wird deshalb in `getattr`/`getitem`.
  Wer einen Filter freigibt, prüft, ob er eine Breite oder Wiederholung nimmt. Gegen Rechenzeit
  (rekursive Makros, verschachtelte Schleifen) hilft keine Sandbox: `fuellen` läuft deshalb in
  einem **Kindprozess** (`spawn`) mit Frist (`FRIST_S`) und Adressraumdeckel (`SPEICHER_BYTES`)
  und wird danach beendet — ein Thread ließe sich nicht abbrechen. Nie in-process füllen, auch
  nicht „nur zum Prüfen".
- **Geprüft wird beim Hochladen.** `StrictUndefined` und ein Probelauf gegen `beispiel_kontext()`,
  in dem jede Liste Einträge hat: Was dort durchgeht, geht bei jedem Export durch. Ein neues Feld
  gehört deshalb in `kontext()` **und** in `FELDER`/`LISTEN`; `tests/test_marschbefehl_vorlage.py`
  hält beide deckungsgleich und verlangt Einträge in jeder Beispielliste. Ein Feld umbenennen oder
  entfernen bricht hochgeladene Vorlagen (der Export antwortet dann 422) — nur hinzufügen.
- **Die Beispielvorlage wird erzeugt** (`beispielvorlage()`, python-docx), nicht als Datei
  mitgeliefert; ihre Feldübersicht steht in einem `{%p if false %}`-Block. Darin keine wörtlichen
  `{%p`/`{%tr`: docxtpl schreibt sie **vor** Jinja um, auch dort, und ein `{%tr` außerhalb einer
  Tabelle griffe in die Tabelle davor.
- **Werte sind fertige deutsche Texte, fehlende `""`** (nicht „-"), damit `{% if %}` greift.
  PDF und Vorlage bekommen dieselben Daten (`routing._marschbefehl_daten`).

Im Organisations-Export liegt die Vorlage unter `vorlagen/marschbefehl.docx`. Hochladen und
Entfernen stehen im Audit-Log. Tests: `tests/test_marschbefehl_vorlage.py`,
`frontend/e2e/marschbefehl-vorlage.spec.ts`. Anwenderdoku: `wiki/Marschbefehl-Export.md`,
„Marschbefehl als Word-Dokument".

### Fahrzeugbelegung: ein Fahrzeug, ein Gerät

Wer ein Fahrzeug wählt, belegt es — am Server, für alle drei Oberflächen zugleich:
Fahrer-Link im Browser, Begleit-App (derselbe Kanal) und angemeldetes Tracking.
Gemeldet war: KdoW in der App gewählt, im Browser noch einmal wählbar; beide
schrieben in dieselbe Positionszeile. Der alte Schutz im Web („hat eine Position
= vergeben") galt nur dort, und eine Position bleibt liegen, wenn niemand mehr
sendet — das Fahrzeug war danach für immer ausgegraut.

Die Entscheidung steht in `app/services/belegung.py` (`Belegungen`, ohne Netz und
Uhr geprüft von `tests/test_fahrzeug_belegung.py`), die Verdrahtung in beiden
WebSocket-Handlern (`track_ws`, `tracking_ws`; am echten Kanal geprüft von
`tests/test_fahrzeug_belegung_kanal.py`). Ein Gerät weist sich mit `?client=`
aus; `belegen`/`freigeben` sind eigene Frames, jeder Frame für ein Fahrzeug hält
die Belegung, nach **fünf Minuten** ohne Frame wird sie frei. Ein
Verbindungsabriss gibt **nicht** frei — das Funkloch ist der Normalfall.
„GPS-Freigabe zurücksetzen" (`DELETE …/position` mit `suppress`) gibt sofort frei.

Drei Dinge, die man kennen muss:

- **Clients ohne `client` werden nie abgewiesen** (App-Fassungen aus dem Store),
  belegen aber, was sie senden. Und sie bekommen **keinen** der neuen
  Nachrichtentypen: `broadcast_belegung` geht nur an Verbindungen mit Kennung,
  weil der Store der angemeldeten Ansicht früher jede unbekannte Nachricht als
  Position las.
- **Im Speicher, nicht in der Datenbank** — wie die Verbindungen selbst in
  `tracking_manager`. Nach einem Neustart (Nightly deployt mehrmals täglich)
  belegt jedes Gerät sein Fahrzeug mit dem `belegen` nach dem Verbindungsaufbau
  neu; die Clients schicken es auf die `belegungen`-Nachricht hin.
- Die Gegenstellen sind `frontend/src/lib/tracking/belegung.ts` und in der
  Begleit-App `packages/track-api/src/belegung.ts` — dasselbe Protokoll, zwei
  Umsetzungen. Wer eine ändert, zieht die andere mit.
  `frontend/e2e/fahrzeug-belegung.spec.ts` hält die Zusagen an der Oberfläche fest.
  Anwenderdoku: `wiki/Live-Tracking.md`, „Ein Fahrzeug, ein Gerät".
- **Zweitgerät:** bis zu zwei Geräte je Fahrzeug, das zweite ist GPS-Reserve (Protokoll: `docs/tracking-app-plan.md`,
  „Zweitgerät und Meldezeit"). `belegung` trägt `geraete`, `belegungen` trägt `voll`; das Web liest beides nur für die
  Anzeige „2 Geräte" und sendet nie `zweitgeraet`/`kann_reserve`. Die Rolle entscheidet `Belegungen.position()`:
  Halter wird, wer nach dem Belegen (oder Neustart, Freigabe) zuerst eine Position schickt, und erfährt es
  (`positionshalter eigen:true`, Ergebnis `erster`), genau wie die Reserve bei einer Übernahme (`uebernommen`,
  `UEBERNAHME_S`). Eine Lücke über `RESERVE_LUECKE_S` zwischen Reserve-Positionen startet deren Spanne neu.

**Kartenansicht für die Begleit-App** (`routes/track/[slug]/karte/+page.svelte`): Die App zeigt sie im
WebView neben ihrem eigenen Live-Kanal. Eine eigene Route, kein Modus der Track-Seite — dort steckt die
Fahrer-Logik, und ein vergessenes `if` belegte aus dem WebView das Fahrzeug, das die App gerade belegt.
Sie **liest nur**: kein `client=` am Kanal, kein gesendeter Frame, kein Passwortformular (das Token legt
die App in `sessionStorage`, Schlüssel `track_token_<slug>` wie die Track-Seite). Wer dort etwas
ergänzt, das sendet, bricht die Belegung. Test: `frontend/e2e/track-karte.spec.ts`. Anwenderdoku:
`wiki/Live-Tracking.md`, „Die Karte in der Begleit-App".

### Konvoi teilen: die Gruppe ist ein eigener Konvoi, der Fahrer-Link gilt weiter

Spec `docs/superpowers/specs/2026-12-28-konvoi-teilen-design.md`, Migration `0107`. Eine **Gruppe** ist ein Unterkonvoi mit
`geteilt_at`; Stamm und Gruppen sind die **Familie** (`services/gruppen.py`). Andere Unterkonvois gehören nie dazu — die
Bedingung `geteilt_at` hält einen Fahrer-Link aus fremden Unterkonvois heraus. Sieben Dinge:

- **Ein Fahrzeug steht in höchstens einem Konvoi der Familie.** Wer einen Weg baut, der ein `ConvoyVehicle` anlegt, sperrt mit
  `gruppen.sperren` und prüft es.
- **Jede Schreibstelle fragt `gruppen.zuordnung` (`FOR KEY SHARE`), bevor sie die Position schreibt**, und bucht und sendet nach
  `cv.convoy_id`, nie nach dem Konvoi des Links. Die Sperre vor dem Upsert ist die Reihenfolge des Teilens; umgekehrt ist es ein
  Deadlock. Der Stamm wird mit `FOR NO KEY UPDATE` gesperrt, sonst wartet der Fremdschlüssel der Position auf ihn.
- **Belegung, Quittungen, Tracker-Vorrang und „GPS zurückgesetzt“ laufen unter dem Stamm** (`gruppen.stamm`, synchron, im
  Speicher). Deshalb zieht beim Teilen davon nichts um; nur die WebSocket wechselt den Raum (`tracking_manager.umziehen`, Frame
  `gruppe`). `broadcast` geht an eine Gruppe, `broadcast_familie` an alle.
  Am angemeldeten Kanal gehen `gruppe` und `gruppen_geaendert` nur an Verbindungen mit `gruppen=1`: Ein vor dem Update
  geöffneter Tab schickt schon `client`, liest Unbekanntes aber als Position ohne Koordinaten, und seine Karte bricht.
- **Ein Link wird über seinen Slug getrennt** (`link_trennen`), nicht über den Raum: In dem der Gruppe hängen auch andere.
- **Verlauf und Fahrtaufzeichnung werden kopiert** und bleiben im Stamm: Er braucht sie für Funklöcher und gemeinsame Halte.
- **Aktionsseite: ein Halt, ein Parkplatz.** Wo ein Halt steht, hängt nur an ihm und der Familie (`Herkunft.route_fuer`,
  `ziel_am`), nie an dem Eintrag oder Fahrzeug, das ihn zeigt: `_schluessel` nimmt immer den Stamm (aus der Datenbank), die
  Route ist die des Stamms, wenn der Halt an ihr liegt (`LUECKE_NAEHE_M`), sonst die nächste unter ihr und den Gruppen, die es
  bei Beginn des Halts schon gab. `umgezogen_at` entscheidet nur, wie weit Verwandte Löcher füllen — hinge der Ort daran,
  bekäme ein Halt nach einem Umzug zurück einen zweiten Platz und wäre eingegrenzt. Wer erst nach der Ankunft teilt, hat am
  Ziel der Gruppe also die Route des Stamms; liegt der Halt über 10 km neben ihr, kürzt sie die Linie nicht (`lage`). Steht eine Gruppe **derselben Seite** noch
  an einem gemeinsamen Halt, sparen Linie und Fotos der anderen ihn aus (`_noch_besetzt`, höchstens 24 h, nicht in der
  Bilanz). Wer einen weiteren Leser von `lage` baut, reicht `herkunft` aus `rahmen` mit.
- **Neue Spalten von `Convoy` gehen beim Teilen von selbst mit** (Ausschlussliste in `services/konvoi_teilen.py`); was je Konvoi
  eindeutig sein muss, gehört auf die Liste.

**Zusammenführen** (`services/konvoi_zusammenfuehren.py`, Migration `0108`, Spec
`docs/superpowers/specs/2026-12-28-konvoi-zusammenfuehren-und-planen-design.md`, Schritt 1): `_umziehen` rückwärts. Sind alle zurück, ist die
Gruppe `completed` mit `zusammengefuehrt_at` und bleibt leer stehen. Fünf Dinge:

- **Wer wann in der Gruppe fuhr, steht nur in `gruppen_fahrten`** (gelesen über `gruppen_fahrten.laden`/`Familie.rollen`), nie in
  `convoy_vehicles`. Wer Fahrzeuge eines Konvois für Vergangenes braucht (Linie, Bilanz, Zahl), liest dort.
- **`zusammenfuehrungen` hält Ziel, Route und Zielpunkte der Seiten von davor**: Ein Halt nimmt den Stand, der bei seinem Beginn galt,
  sonst spränge er mit „zurück zum Start“. Vor der Stichzeit gilt auf der Seite alles wie vorher; danach friert die Gruppe ein
  (`_eingefroren`, `merged: true`, `status` bleibt `pause` wie bei `ferry`).
- **Der Stamm zeigt den Abstecher nicht** (`ohne_abstecher_der_gruppe`): Bis ein Rückkehrer wieder am Verband ist, gilt der Weg eines
  Gebliebenen; Halte zählen weiter am echten Verlauf (`Kandidat.echt`).
- **Fotos bleiben am Zugang gespeichert**, gezeigt werden sie nach `eintrag_des_beitrags`. Nie `convoy_id` umschreiben: Tagesgrenzen, Alben und
  „Rückgängig“ hängen daran.
- **Bilanz summiert über `lkw`/`lkw_anteil`** der Fassung (`_anteile`), nicht über `fahrzeuge`; Fassungen von davor haben beides nicht.

Tests: `tests/test_konvoi_zusammenfuehren.py`, `test_aktionsseite_zusammenfuehren.py`, `test_aktionsseite_bilanz_zusammenfuehren.py`,
`frontend/e2e/konvoi-zusammenfuehren.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`, „Gruppen wieder zusammenführen“.

**Teilungen planen** (`services/geplante_teilung.py`, Migration `0110`, Schritt 2 der Spec): Eine
**vorbereitete Gruppe** ist ein Unterkonvoi **ohne** `geteilt_at` und ohne Fahrzeuge, dazu eine Zeile `geplante_teilungen`. Sie gehört nicht zur
Familie. Zehn Dinge:

- **Gesperrt wird der Stamm** aus dem Plan (`_stamm`); `gruppen.sperren` mit der Kennung einer vorbereiteten Gruppe sperrte nur sie.
- **Start, Ende und Abfahrt der Gruppe sind abgeleitet** (`abgleichen`, `zeitplan.nachziehen`), an ihr gesetzt sind sie 409. Wer einen Weg baut, der
  Wegpunkte des Stamms ändert, ruft `_teilungen_nachfuehren`; wer einen löscht, fragt `punkt_gesperrt`.
- **`zeitplan.nachziehen` rechnet die Familie**: Stamm, je Gruppe sie und wieder der Stamm. Warten steht in `waypoints.wartezeit_min`, nie in
  `hold_duration_min`, sonst wüchse die Haltezeit bei jedem Lauf. Wer Halten zählt, zählt Warten mit.
- **Meter kommen aus den Anweisungen** (`waypoint_order.staende`), nicht aus der nächsten Stelle der Linie: Über denselben Hafen fährt man zweimal.
- **Geroutet wird nach allen, die noch zurückkommen** (`fahrzeuge_fuer_route`); `convoy_vehicles` einer vorbereiteten Gruppe ist leer, Ausdrucke nehmen
  `fahrzeuge_im_ausdruck`.
- **Eine geteilte Gruppe behält das Warten an ihren Kopien** (`zeitplan._wartet`): `fruehestens=None` heißt „nimm, was am Wegpunkt steht“, `{}` „niemand
  wartet“. `calculate_route` sperrt nach GraphHopper den Stamm und verwirft eine Strecke, zu der sich die Teilung geändert hat (`berechnung_abschliessen`).
- **Am Punkt wird nicht geroutet** (`routen_verbund.verbinden`). Eine neue Liste an `Route` gehört dort hinein, sonst fehlt sie nach der Teilung.
- **Automatik** (`teilung_punkte.automatik`, `convoys.auto_teilen`, Migration `0111`, Standard aus): eigene, strengere Regeln als der Hinweis;
  Zwischenstand (`abzweig`, `treffpunkt_alle_seit`) in der Datenbank, entschieden wird noch einmal unter der Sperre des Stamms (`_offen`). Nach jedem
  „Rückgängig“ sperrt `auto_teilung_aus`/`auto_treffpunkt_aus` denselben Punkt.
- **„Rückgängig“ einer Teilung** (`geplante_teilung.rueckgaengig`, 1 h): `vorher` hält Marschfolge, Wegpunkte und Route der Gruppe, `nachher` den Hash,
  gelesen nur dort (`OHNE_VORHER`). Neue Felder, die `ausfuehren` an der Gruppe setzt, gehören in beide. Danach ist sie keine Familie mehr: Die
  Tracking-Ansicht der Gruppe geht zum Stamm (`zurueckgenommen`).
- **Gemeldet wird immer** (`services/teilung_punkte.py`, 15 s; `TeilungHinweis.svelte`). Die Aktionsseite zeigt die Gruppe erst ab Stichzeit ≥ `geteilt_at`;
  ihr Ziel ist `ziel_wegpunkt_id`, nicht der Treffpunkt (`aktionsseite._ziel`).

Tests: `tests/test_teilungen_planen.py`, `test_teilungen_am_punkt.py`, `test_teilungen_automatik.py`, `frontend/e2e/teilungen-planen.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`,
„Teilungen schon vor der Abfahrt planen“.

Tests zum Teilen: `tests/test_gruppen.py`, `test_konvoi_teilen*.py` (`…_kanal.py` am echten Kanal, samt gleichzeitigem Teilen),
`test_aktionsseite_teilung.py`, `frontend/e2e/konvoi-teilen.spec.ts`, `fahrer-link-gruppe.spec.ts`, `tracking-gruppen.spec.ts`.
Gegenstelle in der Begleit-App: Vertrag in `docs/tracking-app-plan.md`, „Geteilter Konvoi“. Anwenderdoku:
`wiki/Konvoi-Planung.md`, „Konvoi teilen“.

### Aktionsseite: öffentlich, verzögert, vergröbert

Eine Organisation kann Konvois öffentlich zeigen (Hilfskonvois, Presse,
Bildschirm bei Veranstaltungen). Ausgeliefert wird die Seite **nicht** von
dieser Instanz, sondern von einer eigenen Anwendung im Repo
**Convoyplan-EventTracker**. Die holt `GET /api/public/aktion/{slug}` mit
ihrem Abruf-Token (`Authorization: Bearer`) einmal pro Minute ab. Damit sieht
die Einsatzinstanz den Andrang nie, und der EventTracker sieht nie eine
Echtzeitposition. Plan und Hintergrund:
`docs/superpowers/plans/2026-10-02-oeffentliche-aktionsseite.md`.

Drei Regeln, alle in `app/services/aktionsseite.py` und **nur** dort. Ein
Filter beim Empfänger ließe sich mit den Entwicklertools aushebeln:

- **Verzögert**: nur Punkte bis `jetzt − delay_minutes`; mindestens 60, auch
  als CHECK in der Datenbank.
- **Geparkt, sobald der Konvoi steht** (20 min im Umkreis von 300 m oder
  keine Daten): Er erscheint auf seiner Route 10–25 km vor oder hinter dem
  Halt, die Linie endet 10 km vor Halt und Parkplatz. Die Verzögerung schützt
  keinen parkenden Lkw — ohne diese Regel stünde der Autohof die ganze Nacht
  metergenau auf der Seite. Der Versatz ist fest je Halt (HMAC aus
  `jwt_secret`, Seite, Konvoi und Haltbeginn), weil sich ein Versatz je Abruf
  herausmitteln ließe — je Halt des **Konvois**, nicht des Fahrzeugs, das ihn
  gerade vertritt: `gemeinsamer_stand` nimmt den frühesten Stand aller
  Fahrzeuge, die gleichzeitig keine 2 km auseinander stehen. Sonst springt der
  Parkplatz beim Wechsel des Vertreters, und zwei Plätze grenzen den Halt ein.
  Den Halt erkennt `konvoi` mit den Punkten **bis jetzt**,
  nicht bis zur Stichzeit: Schon auf der Anfahrt und noch nach der Abfahrt
  (Radius 12–30 km, je Halt zufällig) gilt er als haltend. Sonst verrieten die
  letzte genaue Position davor oder die erste danach den Ort. Von dem, was
  nach der Stichzeit liegt, geht nur der Parkplatz eines Halts hinaus, der
  bis jetzt begonnen hat — nie eine Position in Fahrt. Ohne Route bleibt es
  beim Raster von etwa 10 km.
- **Lücke in der Pause** (`gap`, `luecke`): die geplante Route vom Linienende
  bis zum Parkplatz, höchstens 60 km, am Ziel nur zum genau gezeigten Punkt. Gerechnet nur aus
  öffentlichen Werten und der Route, nie aus dem Halt. Geplante Halte sind
  Wegpunkte: Der Abstecher zum Autohof stünde sonst als Zacken auf der Karte,
  deshalb `_ohne_abstecher` und 250 m Toleranz. Wer das genauer macht, zeigt
  den Rastplatz. Test: `tests/test_aktionsseite_rast.py`.
- **Wer den Konvoi vertritt** (`vertreter`): die Spitze, sonst das vorderste der
  Marschfolge, jeweils solange es frisch sendet (15 min) — aber keines, dem mehr als
  die Hälfte der anderen auf der Route über 10 km voraus ist. Dafür zählen auch
  Vorausfahrende, die bis zu 2 h schweigen; sonst führe der Konvoi auf der Seite
  rückwärts, sobald sich eine abgehängte Spitze zurückmeldet. Und keines, das abgebogen
  ist (`_nicht_abgebogen`: über 10 km neben der Route, während mindestens ebenso viele andere
  seither auf ihr weiterkamen; sonst ist es eine Umleitung, bis eines am Ende der Route ist). Dafür braucht `vertreter` den
  Verlauf, nicht nur den letzten Punkt — `verlauf_des_vertreters` lädt ihn nur dann nach. Test:
  `tests/test_aktionsseite_rast.py`.
- **Funklöcher füllen die anderen Fahrzeuge** (`auffuellen`, in `lage`): Fehlen im
  Verlauf des Vertreters über 5 km, kommen die Punkte eines Fahrzeugs hinein, das
  an beiden Enden vorbeikam — höchstens 30 min davor oder dahinter und an beiden
  Enden mit demselben Abstand (± 10 min). Wer weiterfuhr, während der Vertreter
  stand, fällt damit heraus; sonst würde aus einem Halt eine Fahrt. Die Zeiten
  werden um den Abstand verschoben, nicht gestaucht: Halte behalten ihre Dauer und
  bleiben geschützt, Fotos liegen richtig. Nur mit Punkten bis zur Stichzeit; ein
  dann noch offenes Loch bleibt offen. Test: `tests/test_aktionsseite_auffuellen.py`.
- **Funklöcher** (`holes`, `loecher`): Fehlen danach noch über 5 km,
  kommt dazu der Weg eines anderen Fahrzeugs (`_spur`), sonst die geplante
  Route zwischen den beiden Punkten, beides geglättet wie `gap`. `_spur` nimmt
  nur die Straße, keine Zeiten: Kommt die Spitze aus dem Loch zurück, war
  dahinter zur Stichzeit noch keiner dort, `auffuellen` greift nicht, und die
  Linie sprang für Minuten auf eine Gerade. Reicht der Weg erst bis zu einem
  Fahrzeug, darf das keinen Halt haben oder anfahren — das Ende zeigte ihn.
  Test: `tests/test_aktionsseite_auffuellen.py`. Für die Route gilt: Nur, wo beide an der Route liegen und sie höchstens
  2,5-mal so lang ist wie die Luftlinie; sonst bleibt es bei der Geraden.
  `trail` enthält weiter nur gemessene Punkte, auch die eines anderen Fahrzeugs — außer dem Ende eines Lochs, das erst am
  Ziel aufhört (`bis_ans_ziel`): Die Linie endet davor, das Loch hätte sonst kein hinteres Ende und fehlte. Wo es aufhört,
  hängt nur am **gezeigten** Ort (4 km vor dem genauen Ziel, 18 km vor der Mitte des Rasterfelds), nie am Halt.
- **In Planung = noch nicht losgefahren**: keine Punkte, keine Beiträge, nur die
  Zahl der Fahrzeuge. Nach dem Aktivieren zählt der Verlauf erst ab
  `convoys.aktiv_seit` (Migration `0097`, gesetzt beim Wechsel aus `planning`,
  NULL = ohne Grenze); Hof und Probefahrt gehen nie hinaus. Beides in
  `_kandidaten`, damit Karte und Beiträge dasselbe sehen. Test:
  `tests/test_aktionsseite_planung.py`.
- **Ziel**: der eigene Zielpunkt des Konvois an der Seite
  (`public_tracker_convoys.destination_lat/lon`, Migration `0069`), sonst
  `convoys.end_point`, sonst der letzte Wegpunkt (`_ziel`). Er gilt auch für
  „angekommen" (`_am_ziel`; liegt er am Start der Route, erst nachdem der Konvoi
  weg war: zwei Punkte hintereinander weiter als der halbe Weg zum fernsten Punkt
  der Route, `_weg_ab` — Anfahrt zum Hof und GPS-Ausreißer zählen nicht; ohne Route
  sagt `convoys.start_point`, ob es eine Rundfahrt ist. Der Org-Admin weist darauf
  hin, `rundfahrt-hinweis`) und geht nur mit `show_destination` und vergröbert hinaus — genau nur mit `destination_exact`
  (Migration `0106`) und nur ein eigener Zielpunkt, nie `end_point`
  (`ziel_genau`, auch für die Bilanz); dann stehen Konvoi und Fotos nach der
  Ankunft an ihm (`Lage.stern`, `coarse` bleibt), nie am echten Halt. Liegt auch der Halt am Ziel
  (`Lage.am_stern`), endet die Linie 4 km vor dem **Zielpunkt** statt 10 km vor dem Halt,
  und `gap` (`zum_stern`) führt gerade hin — nie die Route entlang, die endet oft am Lager. Test:
  `tests/test_aktionsseite_ziel.py`.
- **Eine Ankunft bleibt** (`returning`, `_war_am_ziel`): 20 min am Stück im Umkreis des Ziels (der ganze Umkreis, nicht ein
  Halt), danach weg: `returning` ist wahr, `status` sagt weiter `unterwegs`/`pause` für einen alten EventTracker. Ein neues
  Ziel zählt neu, eine zusammengeführte Gruppe hat es nie. Solange er im Schutzbereich des Ziels ist, bleibt er „angekommen“
  (`Lage.verlassen`), sonst spränge er auf einen Parkplatz neben den Übergabefotos; Fotos von danach warten
  (`beitrag_sichtbar`), und eine Fähre geht vor. Test: `tests/test_aktionsseite_rueckweg.py`.
- **Positivliste**: die Pydantic-Modelle in `api/routes/aktionsseite.py`,
  jedes mit `extra="forbid"`. Sie sind zugleich der Vertrag mit dem
  EventTracker; `tests/test_aktionsseite_felder.py` schreibt sie aus. Kein
  interner Konvoiname, keine Datenbank-Kennung, nichts aus dem Fahrzeug —
  nur ihre Zahl (`vehicles`, die eingeplanten, nicht die gerade fahrenden).

Unbekannt, abgeschaltet, abgelaufen oder falsches Token ergeben **dieselbe**
404. Das Token liegt nur als SHA-256 vor, sichtbar ist es einmal beim Anlegen
und beim Erneuern. Im Export fehlen Slug und Hash, wie beim Share-Link.

Der **Positionsverlauf** (`vehicle_position_trail`) entsteht nur für Konvois
an einer aktiven Seite (`services/positionsverlauf.py`). Ausgedünnt wird auf
einen Punkt pro Minute, bei stehendem Fahrzeug auf einen alle fünf Minuten;
die Retention löscht nach 45 Tagen. `aufzeichnen` steht an **jeder** Stelle,
die `VehiclePosition` schreibt — heute vier, daneben ruft jede auch die
Fahrtaufzeichnung (nächster Abschnitt). Wer eine fünfte baut, zieht beide Aufrufe
mit; `tests/test_positionsverlauf.py` prüft das am Quelltext und
schlägt sonst an.

Die Positionen tragen die **Serverzeit**. Puffert ein Gerät im Funkloch und
sendet später, landen die Punkte gestaucht am Ende der Linie.

**Beiträge** (Fotos aus Telegram, Plan:
`docs/superpowers/plans/2026-10-13-fotos-auf-der-aktionsseite.md`): Wo einer
liegt und ob er hinausgeht, entscheiden `beitrag_position` und
`beitrag_sichtbar` — mit derselben `lage()` wie `konvoi()`. Ein Foto ist eine
Position, auch ohne Koordinate; es darf nie mehr zeigen als die Karte daneben.
Im Schutzbereich eines Halts liegt es auf dessen Parkplatz und bleibt zurück,
bis der Konvoi den Bereich verlassen hat (außer am Ziel nach der Ankunft); hält
er gerade, geht nur hinaus, was die Linie schon zeigt. Wer an Halten, Parkplatz
oder Linie dreht, ändert die Beiträge mit. Test:
`tests/test_aktionsseite_beitraege.py`. Gespeichert (Migration `0070`) wird an
`public_tracker_convoys (tracker_id, convoy_id)`: Fällt ein Konvoi aus der
Seite, fallen Gruppe, Codes und Beiträge mit. `_konvois_setzen` ändert deshalb
bleibende Zeilen, statt sie zu ersetzen — sonst löschte schon ein neuer Titel
alles (`tests/test_aktionsseite_beitraege_daten.py`). Bilder gehen nur durch
`services/aktionsseite_bild.py` (neu kodiert, ohne EXIF/XMP/ICC, Größe vor dem
Dekodieren geprüft) und liegen als `bytea` in der Datenbank, also im Backup.
Aus Telegram kommen sie per Long Polling (`services/aktionsseite_telegram.py`,
Draht in `services/telegram.py`): eine Aufgabe je Bot, im Cluster nur eine
(`pg_try_advisory_lock`, Telegram antwortet zwei Abholern mit 409). Der Token
steht in jeder Adresse der Bot-API — Fehlermeldungen tragen deshalb nie die URL.
Freigeben darf nur, wer per Presse-Code an **dieser** Seite eingetragen ist,
geprüft bei jedem Knopfdruck; `callback_data` wird nichts geglaubt. Nach der
Freigabe ändert eine Bearbeitung in Telegram den öffentlichen Text nicht mehr.
Der Router (`api/routes/aktionsseite_telegram.py`) hängt **vor** `org_router`,
sonst fängt dessen `/{tracker_id}` den Pfad `/telegram` ab. Tests:
`tests/test_aktionsseite_telegram.py` (gestellte Bot-API),
`frontend/e2e/aktionsseite-fotos.spec.ts`. Hinaus gehen sie als `posts` je
Konvoi (Positivliste); ein Bild liefert `/api/public/aktion/{slug}/bild/…`
nur, solange es in genau dieser Antwort steht (`_oeffentlich`, gemeinsamer
Zwischenspeicher) — eine eigene Abfrage dort gäbe Bilder vor ihrer Zeit heraus.
Freigeben und Zurückziehen leeren den Zwischenspeicher der Seite
(`tests/test_aktionsseite_beitraege_oeffentlich.py`).
**Presse-Link** (Entwurf `docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md`,
Teil 1; Wiki `Presse-Link`): Freigabe ohne Konto und ohne Telegram.
`services/aktionsseite_freigabe.py` ist die **einzige Stelle für Übergänge**
von Org-Admin, Presse-Link und privater Karte (`aendern()`, ohne eigene Regeln in den Routen; auch die
Gerätesperre ist dort eine Funktion, `geraet_sperren`);
die Tabelle dahinter ist `aktionsseite_telegram.UEBERGAENGE`, dieselbe wie bei
den Telegram-Knöpfen. `reviewed_by_*` setzt nur `aendern()`: ein Prüfer, die
anderen werden geleert. **Ort ändern und Bilder löschen** (`services/aktionsseite_korrektur.py`, Spec
`docs/superpowers/specs/2026-12-26-presse-korrekturen-design.md`, Migration `0104`), nur im Browser, nicht im Bot:
Verschieben setzt `taken_at` (bei freigegebener Bilanz `bilanz_position`) auf eine Stelle der **echten Strecke bis
jetzt** (Entscheidung des Auftraggebers, Spec `2026-12-29-live-strecken-foto-und-presse-design.md`; der Presse-Link ortet
damit die Konvois, nach dem Ende der Seite nur bis zu ihrer Stichzeit). Unter gleich nahen Fahrten gilt die mit
`Stelle.genau` (Linie dort schon gezeichnet). Die Stelle steht am Beitrag (`ort_position`, Migration `0112`, gelesen nur über
`aktionsseite.gewaehlter_ort`) und gilt auch neben Halten und im Funkloch, aber erst, wenn die öffentliche Linie dort ist
(`auf_der_linie`), und nur mit demselben `gezeigt_bei`; ein gewählter **Halt** hat keine, er bleibt am Parkplatz. Wählbar ist
die ganze gezeichnete Linie: Lücken füllt `_dazwischen`, mit der Zeit des Punkts **danach**. Mit
`ort_quelle = 'presse'` zählt in **jedem** Kanal auch `created_at` (`aktionsseite.zeiten_fuer_sichtbarkeit`, die eine
Stelle dafür), sonst erschiene ein Foto vom jetzigen Halt nach dem Verschieben sofort. Zur Wahl stehen die Wege **aller**
Konvois der Seite (`strecken`): Ein Foto-Link gilt nach dem Teilen weiter, ein Foto der Gruppe kommt also über den Link des
Stamms. Umgelegt heißt `gezeigt_bei` (Migration `0109`), `convoy_id` bleibt der Zugang; dann muss `created_at` auch beim
Konvoi des Zugangs sichtbar sein (`zurueckgehalten` in `nutzlast`). Gelöschte Bilder lassen die
übrigen aufrücken (`position = len(photos)` muss frei bleiben) und lösen die privaten Karten (`post_id = NULL`): Die
zählen nur, *wie viele* Bilder jemand sah. Tests: `tests/test_aktionsseite_korrektur*.py`,
`frontend/e2e/presse-korrekturen.spec.ts`.
`services/aktionsseite_presse.py` hält die Gültigkeit: Token
`secrets.token_urlsafe(32)`, nur als SHA-256 gespeichert, geprüft **bei jedem
Aufruf** (`gueltig`), nicht beim Laden der Seite; nicht gesperrt, nicht
abgelaufen, Seite da, Modul Aktionsseiten frei. Eine abgeschaltete oder
abgelaufene **Seite** macht den Link nicht ungültig — die Presse soll nach der
Aktion zurückziehen können. Ablauf höchstens `valid_until` + 7 Tage, ohne
`valid_until` 90 Tage (`hoechster_ablauf`, gekappt, nie abgelehnt). Jede Route
lädt über die `tracker_id` des Links; fremde Kennungen geben 404, nicht 403.
Antworten tragen `no-store`, `no-referrer`, `noindex` (`_PresseRoute`, auch bei
Fehlern); Fehlversuche zählt `register_failure`. Sichtbar für die Presse:
Originaltext, den Absender nur bei `show_sender`, nie Telefonnummer oder
Telegram-Kennung. **Der Hinweis per Mail enthält nie den Link** (ein Token in
Postfächern lebt ewig): nur Titel und Zahlen je Konvoi, höchstens eine Mail je
Link und `PRESSE_HINWEIS_PAUSE` (15 min), nur wenn etwas Neues wartet; Adressen
brauchen SMTP (ohne: 422 beim Speichern), und das Log nennt keine Adressen.
**Betreiber:** Das Token steht im **Pfad** (`/presse/<token>`,
`/api/presse/<token>/…`). ConvoyPlan schwärzt es in seinen Logs
(Backend: `_TokenSchwaerzen` in `routes/aktionsseite_presse.py`; Frontend-Container:
`ohneGeheimnis` aus `lib/server/schwaerzen.ts` in `hooks.server.ts`), der Caddy
der Standardeinrichtung schreibt gar kein Zugriffslog — wer eins am Proxy oder
CDN einschaltet, hat das Token dort; das gehört in jede Betreiberanleitung, die
so etwas empfiehlt. Tests:
`tests/test_aktionsseite_presse*.py`, `frontend/e2e/presse-link.spec.ts`.
**WhatsApp** (Entwurf wie oben, Teil 2; Wiki `WhatsApp-Fotos-posten`,
`WhatsApp-einrichten`): zweiter Eingang für Beiträge, die Cloud API von Meta
direkt, ohne Zwischenanbieter. **Webhook statt Polling** — die Ausnahme zur
Telegram-Regel, weil WhatsApp nur per Webhook liefert und die Instanz dafür
(Cloudflare-Tunnel) von außen erreichbar sein muss. Eine Adresse je
Organisation, `/api/whatsapp/webhook/{webhook_schluessel}` (der Schlüssel ordnet
nur zu, er ist kein Geheimnis): So steht das App-Geheimnis fest, **bevor** der
Körper gelesen wird; `X-Hub-Signature-256` wird vor jedem Parsen geprüft (401
ohne, Logeintrag ohne Körper), unbekannter Schlüssel 404, fremde
`phone_number_id` 200 und verworfen. **Eingang über eine Tabelle**
(`public_tracker_wa_eingang`, unique `wamid`): Die Route schreibt und
quittiert, die Schleife (`whatsapp_schleife` im `_lifespan`, `pg_try_advisory_lock`
je Organisation) lädt Medien und legt Beiträge an. Fehlgeschlagenes Abholen
wird gestaffelt wiederholt (0/2/4 Minuten), dann verworfen und dem Absender
gesagt; Eingangszeilen verfallen nach 24 h. `aufraeumen` läuft **immer**, auch
mit `WHATSAPP_ENABLED=false` (nur die Verarbeitung hängt daran): 14-Tage-Frist
der Verbindungen, hängender Eingang, abgelaufene WhatsApp-Codes, Presse- und
Foto-Links 30 Tage nach Sperre/Ablauf. **Nummern nur als `kennung_hash` (Zweck
`wa-nummer`) und `encrypt_secret`** — nie im Klartext in Datenbank, Log
(höchstens `wa_hash[:8]`), Export, Presse-Ansicht oder beim EventTracker.
**Der Code `whatsapp`** (`PublicTrackerCode.art`, 24 h, mehrfach nutzbar, als
`wa.me`-Link und QR-Code) ist **getrennt von `verbinden`** (Telegram, 15 min,
einmalig): jeder gilt nur auf seinem Kanal, `_verbinden` in Telegram bleibt
unangetastet. Befehle `verbinden CODE`, `stopp`/`stop`, `hilfe` (ohne `/`, ohne
Rücksicht auf Groß und klein); die Antworten `TEXT_WA_VERBUNDEN`/`TEXT_WA_HILFE`
sind Kurzfassungen von `wiki/WhatsApp-Fotos-posten.md` — beides zusammen ändern
(Test `test_kurzfassungen_sagen_das_noetige`). **Keine Vorlagen-Nachrichten:**
ConvoyPlan schreibt Fahrern nur innerhalb von 24 h nach deren letzter Nachricht
(`WA_ANTWORTFENSTER`), sonst schweigt es. Weitergeleitetes wird verworfen, der
Zeitpunkt ist der der Nachricht, nie EXIF, Alben sind Bilder innerhalb von 30 s
(`ALBUM_FENSTER`). **`aktionsseite_beitrag` ist der einzige Weg zu neuen
Beiträgen** — alle drei Kanäle rufen es auf (Tagesgrenzen je Konvoi **und Kanal**,
`_absender`); ein weiterer Weg an
`PublicTrackerPost` vorbei umgeht Grenzen und Verzögerung. Die Benachrichtigung
der Presse-Links steckt nicht dort, sondern in `presse_hinweis_schleife`
(`services/aktionsseite_presse.py`): Sie fragt kanalunabhängig nach wartenden
Beiträgen. Beiträge aus WhatsApp und
Foto-Link bekommen **keine Karte in der Gruppe** (`_karte_senden`/`karte_aktualisieren`
bleiben unberührt; freigegeben wird im Browser oder über die private Karte, unten). Dort steht nur die
**Hinweiszeile** in der Telegram-Gruppe (`telegram_hinweis`), für WhatsApp und Foto-Link
zusammen (`HINWEIS_QUELLEN`) und auch mit `WHATSAPP_ENABLED=false`: höchstens eine je
Gruppe und `PRESSE_HINWEIS_PAUSE`, nur wenn seit der letzten etwas Neues wartet,
mit eigener Spalte `wa_hinweis_at` (nicht `ansage_at` — sonst unterdrückte sie
eine anstehende Ansage wie „Seite zu“), und **ohne Inhalt**: kein Foto, kein
Text, kein Name, keine Knöpfe, kein Link. `quelle` (`telegram`/`whatsapp`/`foto_link`)
steht in `BeitragZeile` für Admin und Presse (Abzeichen in `PresseFreigabe.svelte`),
geht aber **nie hinaus** — die Positivliste (`tests/test_aktionsseite_felder.py`)
und der EventTracker kennen es nicht. Tests: `tests/test_aktionsseite_whatsapp*.py`
(gestellte Graph API).
**Foto-Link** (Entwurf `docs/superpowers/specs/2026-12-25-foto-link-design.md`; Wiki `Foto-Link`,
Migration `0101`): dritter Eingang, Fotos im Browser über einen QR-Code, ohne Bot und ohne Meta. Regeln in
`services/aktionsseite_foto_link.py`, Ort in `aktionsseite_foto_ort.py`, Routen in
`routes/aktionsseite_foto_link.py`, Fahrerseite `routes/foto/+page.svelte` mit `$lib/foto/`. **Zwei Zeitpunkte**: Bei
`foto_link` muss `beitrag_sichtbar` für `taken_at` **und** `created_at` gelten (`aktionsseite._beitraege`, ebenso
`regelzeit`). Die Aufnahmezeit kommt vom Telefon und kann falsch sein; ohne den zweiten verriete ein am Halt
hochgeladenes, falsch datiertes Foto den Ort. `created_at` ist deshalb die Serverzeit **nach** dem Lesen des
Körpers, sonst zählte bei einem Upload im Funkloch dessen Beginn. **Ort** (`ort_bestimmen`): GPS (nächster Punkt des
Verlaufs **eines** Fahrzeugs, höchstens 2 km), dann Aufnahmezeit, dann Eingang; von Hand Gesetztes geht denselben Weg
und heißt nur dann `hand`, wenn es den Ort bestimmt hat. Gespeichert werden nur `taken_at` und `ort_quelle`, die
Koordinate nirgends, auch nicht im Log. **Die Karte zum Ort wählen zeigt die echte Strecke bis jetzt**
(`GET /api/foto/strecke`, Entscheidung des Auftraggebers, Spec `2026-12-27-foto-ort-karte-design.md`): Fotos entstehen, bevor
die öffentliche dort ankommt; dazu die Wege aller Konvois der Seite (`andere`). GPS auf einem davon setzt `gezeigt_bei`
(`anderer_weg`), auf gemeinsamer Strecke bleibt es beim eigenen. Der QR-Code ist damit eine Ortung des Konvois — nur solange der Link annimmt, nie für ein
gesperrtes Gerät, und Org-Admin und Wiki sagen es. `hier` (Konvoi zur Uhrzeit
des Fotos) und `beitrag_position` rechnen mit derselben `stelle_zur_zeit`. In `OrtWaehlen.svelte` gilt, was unter der festen
Nadel liegt; unverschoben übernommen ändert nichts. **Das Token steht im
Fragment** (`/foto#<token>`) und geht als Bearer hinaus, landet also anders als beim Presse-Link in keinem
Zugriffslog. Unbekannt, gesperrt, abgelaufen: dieselbe 404 ohne Drossel — eine 429 ließe die Seite weiter versuchen.
**`X-Foto-Upload`** (Kennung der Sendung) steht im Kopf, damit eine Wiederholung nach verlorener Antwort erkannt wird,
**bevor** Grenzen greifen und der Körper gelesen ist. **Neue Geräte** (`freigegeben_at` leer; erkannt an
`X-Foto-Geraet`, gespeichert nur als Hash): 2 wartende Beiträge je Gerät, 20 je Link, und nur solange der Kanal unter
300 Bildern am Tag liegt; bekannte zählen nur gegen Bilder bekannter — ein Störer sperrt keinen Fahrer aus.
`freigegeben_at` setzt nur `aendern()`. Gesperrt wird in der Reihenfolge Seite, Konvoi, Link (`_sperren`), sonst
Deadlock. **Gedrosselt wird je Link und Gerät**, die Adresse ist nur eine weite Obergrenze: Hinter dem Tunnel haben alle
Fahrer dieselbe. **Fristen gekoppelt**: `SENDEFRIST_MS` im Browser (11 min) liegt über `LESEN_GESAMT_S` am Server
(10 min), sonst bricht der Browser einen Versuch ab, der noch gelingt — beide zusammen ändern. Der Ablauf eines
Links steht beim Anlegen fest; eine verlängerte Seite braucht *Ersetzen*.
**Videos am Foto-Link** (`services/aktionsseite_foto_video.py`, `$lib/foto/video.ts`, Spec „Zweite Stufe“): in
Stücken (`PUT /api/foto/videos/stueck`), der Stand ist die **Länge der Datei**; ein Stück an falscher Stelle ändert nichts
und bekommt den Stand zurück. Umgewandelt wird im Hintergrund, `POST …/fertig` antwortet 202, bis der Beitrag steht —
die Aufträge sind nur im Speicher, nach einem Neustart beginnt die nächste Nachfrage neu (`upload_id` hält doppelte ab).
Originale tragen GPS und liegen deshalb unter `tile_cache/video-eingang`, **nie unter `/uploads`** (Backup, und `tar`
scheitert an wachsenden Dateien). Die Grenze von 200 MB steht dreimal: `MAX_DATEI`, `MAX_BYTES` in `docker/medien`
(muss ins tmpfs passen), `VIDEO_BYTES` im Browser. Der Medien-Container liest den Körper erst, wenn er dran ist, und
nie ganz in den Speicher. `VideoSpaeter` heißt wiederholen (503, Datei bleibt), jeder andere `VideoFehler` ist endgültig.
Tests: `tests/test_aktionsseite_foto_link_video.py`, `frontend/e2e/foto-video.spec.ts`. Tests zum Rest: `tests/test_aktionsseite_foto_link*.py`
(`…_schutz.py`: beide Zeitpunkte), `tests/test_aktionsseite_foto_ort.py`, `frontend/e2e/foto-link.spec.ts`,
`foto-angaben.spec.ts`, `foto-logik.spec.ts`, `foto-link-verwaltung.spec.ts`.
**Private Freigabekarte** (Entwurf `docs/superpowers/specs/2026-12-26-private-presse-karte-design.md`, Migration
`0102`; Wiki `Telegram-Presse-Freigabe`): Wartende Beiträge aus `HINWEIS_QUELLEN` zeigt
`services/aktionsseite_presse_karte.py` der Presse der Seite im **Privatchat** (Foto, Knöpfe), nie in einer Gruppe —
über Foto-Link und WhatsApp kann jeder mit dem Code schicken. **Kein Freigabeweg kennt die Karten**: `abgleichen`
läuft in `einmal_abholen` nach `karten_nachholen`, vergleicht je Karte den gewünschten Stand (`Inhalt.stand()`) mit
dem gezeigten und bearbeitet nur Abweichungen. Der Stand hängt deshalb **nie an der Uhr** (Zeiten immer mit Datum);
entschiedene Karten sieht der Durchgang nur an, wenn sich `updated_at` des Beitrags geändert hat (`beitrag_stand`).
Nur mit laufendem Bot: Bei gesperrtem Modul oder `TELEGRAM_ENABLED=false` bleiben Karten stehen.
- **Wo der Schalter durchgesetzt wird** (`public_trackers.presse_karten_privat`, Standard aus): neue Karten nur für
  Beiträge mit `created_at >= presse_karten_seit` und **ohne** `ohne_telegram`; `_gilt_noch` liest Schalter, Presse
  und Status unmittelbar vor jedem Senden noch einmal; vorhandene Karten verlieren Knöpfe und Bild (auch bei
  Austragen, `/karten aus`, gelöschtem Beitrag — deshalb `post_id` `SET NULL`).
- **Telegram nur, wenn der Fahrer den Hinweis sah**: `ohne_telegram` setzt der Foto-Link, außer das Formularfeld
  `pruefung_telegram` ist genau `1` (der Satz stand beim Drücken da — ältere Tabs bleiben im Browser), WhatsApp,
  wenn das letzte `verbinden` (`wa_absender.created_at`, bei jedem `verbinden` neu, aber erst, wenn die Antwort hinausging) oder die Nachricht
  vor `presse_karten_seit` liegt. Ein neuer Kanal entscheidet das beim Anlegen; ohne Angabe gilt „ohne“.
- **Wer Karten bekommt**: `public_tracker_presse.privat_seit` (ein Befehl im Privatchat oder Freigeben des Bots;
  403/„chat not found“ und `kicked` leeren es) und nicht `karten_aus` (je Person). Eingetragen wird nur privat.
- **Vor jedem Aufruf an Telegram ist die Transaktion zu Ende** (Ausnahme keine): `_senden` legt die Zeile erst danach
  an, unter Sperre des Presse-Eintrags, und löscht die Nachricht, wenn das nicht mehr geht. Entfernen oder Ersetzen
  des Bots geht über `bot_abloesen` **in derselben Transaktion**, danach `einziehen` mit dem alten Token — sonst
  bearbeitete der neue Bot fremde Nachrichtennummern. Wer einen weiteren Weg baut, der eine **Organisation löscht**
  (auch über ihren Inhaber), ruft davor `vor_dem_loeschen` und nach dem Commit `nach_dem_loeschen`: Mit Token und
  Karten ginge sonst der einzige Zugriff auf die Bilder verloren (`test_aktionsseite_presse_karte_loeschen.py`).
- **Ein Bild hängt sich nur gesperrt an einen Beitrag** (`FOR UPDATE`, Status `wartet`), in WhatsApp und im Album der
  Telegram-Gruppe; ist er entschieden, wird es ein eigener. Sonst ginge ungesehen hinaus, was im selben Moment kam.
- **Grenzen**: `KARTEN_OFFEN` 10 je Person und Seite, `KARTEN_JE_DURCHGANG` 20 und `DURCHGANG_S` 60, weil solange
  nichts abgeholt wird; Ton höchstens je `PRESSE_HINWEIS_PAUSE`. Verdeckt (`has_spoiler`), solange vom Gerät bzw.
  Absender nichts freigegeben ist. Störungen pausieren je Person (30 s bis 1 h), 429 alle.
- **Bilder** nur neu kodiert als JPEG, mit `protect_content`; bei Ablehnung oder Zurückziehen ein neutrales Bild
  (Löschen geht nur 48 h). Kein Name außer bei `show_sender`, keine Koordinate, Kennung oder Nummer.
- **Knöpfe** (`callback_data` `k:<karte>:<aktion>`, nichts davon wird geglaubt): jeder Druck prüft Presse der Seite,
  Organisation des Bots, Schalter, Karte dieser Person und privaten Chat; Übergänge nur über
  `aktionsseite_freigabe.aendern`. Ungesehene Fotos oder Video fragen vor *Freigeben* nach; Alben und Videos hält
  `album_merken` an der Karte fest, nie direkt `weitere_ids` schreiben. Eine Rückfrage setzt nur `rueckfrage_bis`
  (10 min), nie `stand`.
Tests: `tests/test_aktionsseite_presse_karte*.py` (gestellte Bot-API, nicht gegen echtes Telegram geprüft).
**Link-Beiträge** (Instagram, YouTube, Facebook, TikTok): `services/aktionsseite_link.py`
erkennt und bereinigt (https, ohne Abfrage außer YouTubes `v`/`t`, keine ähnlich
klingenden Domains), der CHECK in `0070` kennt dieselben Dienste (`LINK_DIENSTE`).
Als Antwort auf einen Beitrag übernimmt der Link dessen `taken_at` und damit dessen
Ort; der Link selbst steht nach dem Anlegen fest, eine Bearbeitung ändert nur den
Text. Tests: `tests/test_aktionsseite_links.py`.
**Vorschaubilder** für Links (`services/aktionsseite_vorschau.py`, Plan § 11.2): beim Eingang
einmal geholt — YouTube aus der Video-Kennung (`i.ytimg.com`), TikTok über oEmbed —, durch
`aktionsseite_bild` neu kodiert und als einziges Bild des Link-Beitrags gespeichert. Hinaus geht
es als `link.vorschau`, nie in `photos`: Fällt der Link (beim EventTracker), fällt das Bild mit.
Bilder nur von `_HOSTS`, https, ohne Weiterleitung — die Adresse aus oEmbed ist fremdbestimmt.
Instagram und Facebook bleiben ohne (Meta liefert seit November 2025 kein `thumbnail_url` mehr;
scrapen hinter der Anmeldesperre tun wir nicht). Jeder Fehler heißt: ohne Vorschau, nie ohne
Beitrag. Abschaltbar mit `LINK_VORSCHAU_ENABLED`; in Tests aus (`conftest.py`), Tests der
Vorschau stellen die Dienste selbst. Tests: `tests/test_aktionsseite_link_vorschau.py`.
**Videos** (§ 15, Migration `0072`): `services/aktionsseite_video.py` schickt sie an den
Medien-Container (`docker/medien`, Dienst `medien`, `MEDIEN_URL`), der sie mit ffmpeg neu
kodiert — eigener Container, weil ffmpeg mit x264 GPL ist und ConvoyPlan auch kommerziell
lizenziert wird; **nie** ffmpeg/PyAV ins Backend-Image. Höchstens 5 min, 720p, mit Ton (über 2 min sinkt die Bitrate, ab rund 3 min 540p: das Ergebnis
bleibt unter 25 MB, `bitrate_und_kante`; die 5 min stehen auch in `VIDEO_SEKUNDEN` im Browser) (die
Karte sagt der Presse „vor dem Freigeben anhören"). Die Datei liegt unter
`/uploads/aktionsseite/videos/<public_id>.mp4`; über den 20 MB von `getFile` holt
`video_fassung` eine von Telegrams kleineren Fassungen (`qualities`, nur Codecs, die der
Container dekodiert). Das Standbild ist das einzige Bild des
Beitrags und geht wie die Link-Vorschau nicht in `photos`, sondern als `video.poster` hinaus.
Gelöscht werden Dateien nicht beim Löschen der Zeile (Retention läuft ohne das Volume),
sondern von `aufraeumen` in der Telegram-Schleife: was keine Zeile hat und älter als 30 min
ist. Ein neuer Weg, der Videos anlegt, schreibt die Datei **vor** dem Commit. Der
Organisations-Export legt sie unter `beitraege/videos/` ab und baut das ZIP deshalb in einer
temporären Datei. Tests: `tests/test_aktionsseite_videos.py` (Container gestellt).
**`/ab`** setzt `not_before` (später, nie früher — eine frühere Zeit ist die Regelzeit,
kein Fehler; nicht mehr nach `public_since`), gelesen in deutscher Ortszeit
(`termin_lesen`). Tests: `tests/test_aktionsseite_termin.py`.
**Ansage und Drosselung**: Was der Bot nicht annimmt (Seite nicht aktiv, Tagesgrenze),
sagt er der Gruppe einmal je Grund und 24 h (`ansage_grund`/`ansage_at` am Chat). Karten,
die Telegram drosselt (429, Netz, 5xx), stehen mit `karte_faellig_ab` in der Datenbank;
`karten_nachholen` läuft in jedem Durchgang von `einmal_abholen` und baut aus dem Stand
von dann. Wer eine Karte sendet oder bearbeitet, geht über `_karte_senden`/
`karte_aktualisieren`, nie direkt über die API. Tests: `tests/test_aktionsseite_ansage_drossel.py`.
**Befehle im Bot** (`BEFEHLE`, `setMyCommands` je Ort): beim Eintragen und beim Start jeder
Abholschleife, Fehler nur im Log. Wer einen Befehl hinzufügt oder umbenennt, zieht die Liste
mit; `tests/test_aktionsseite_bot_befehle.py` prüft, dass der Bot jeden angebotenen versteht.
**Anleitungen**: Die Antwort auf `/verbinden` (`TEXT_VERBUNDEN`, zugleich die angeheftete Nachricht)
und die auf `/presse CODE` (`TEXT_PRESSE_EINGETRAGEN`) sind die Kurzfassungen von
`wiki/Telegram-Fotos-posten.md` bzw. `wiki/Telegram-Presse-Freigabe.md` (beide im Anwenderhandbuch).
Wer eine Regel am Bot ändert (Grenzen, Knöpfe, `/ab`), zieht Bot-Text und Wiki-Seite mit;
`tests/test_aktionsseite_gruppe_einrichten.py` hält fest, was die Kurzfassungen sagen müssen.
**Privatchat**: Ein Bot darf niemanden zuerst anschreiben (403). Deshalb Startlinks
(`startlink`, Parameter `[A-Za-z0-9_-]`, ≤ 64): der Knopf `KNOPF_ANLEITUNG` an Begrüßung und
angehefteter Nachricht führt zu `/start anleitung` → `TEXT_ANLEITUNG` (auch `/anleitung`), und
`presse_startlink` steht in der Antwort von `…/presse-code` (`link`, nur mit Bot-Benutzernamen) →
`/start presse-CODE` trägt ein wie `/presse CODE`. Wer gestartet hat, bekommt von
`absender_benachrichtigen` (aus `oeffentlich_markieren`, nach den Karten) **eine** Nachricht je
Absender und Durchgang, sobald Beiträge öffentlich werden — zitiert wird `text_public`, nie der
Rohtext, und nie bei Ablehnung. 403 ist dort der Normalfall und wird geschluckt; es hält nichts
auf. Tests: `tests/test_aktionsseite_beitraege_oeffentlich.py`, `…_gruppe_einrichten.py`.
**Gruppe einrichten** (`services/aktionsseite_gruppe.py`): nach `/verbinden` und bei `my_chat_member`
→ Admin in einer verbundenen Gruppe Beschreibung, Bild (gezeichnet aus Konvoifarbe und Kürzel —
Org-Logos sind oft SVG, das Backend rastert keine) und Anleitung anheften; **nie den Titel**, nie für
ein Thema. Fehlende Rechte sagt der Bot, andere Fehler gehen ins Log — das Verbinden scheitert nie
daran. `allowed_updates` enthält deshalb `my_chat_member`. Neue Mitglieder begrüßt `_begruessen`
höchstens einmal je `WILLKOMMEN_PAUSE` und löscht die vorige Begrüßung (Zustand im Speicher).
Der Zusatz der Organisation (`public_trackers.welcome_note`, Migration `0096`, ≤ 1000 Zeichen) kommt
über `_mit_zusatz` **unter** Begrüßung und angeheftete Anleitung, nie statt des festen Textes, und erst
nach `format` (Klammern im Freitext sind kein Platzhalter). Nur intern: nicht in die Positivliste.
Die Anleitung merkt sich der Chat (`anleitung_id`, `anleitung_stand` = SHA-256 des Textes);
`anleitungen_nachziehen` am Ende von `einmal_abholen` bearbeitet sie, sobald `_anleitung()` etwas
anderes ergäbe — mit Knopf, sonst nähme `editMessageText` ihn weg. 429/Netz/5xx: nächster Durchgang;
andere Fehler (gelöscht): vergessen. Wer eine neue Stelle baut, die die Anleitung schickt, ruft
`_anleitung_merken`.
Tests: `tests/test_aktionsseite_gruppe_einrichten.py`.
**Absender** (`public_trackers.show_sender`, Migration `0071`): aus heißt, `_absender` gibt `None` —
der Name wird gar nicht erst gespeichert —, und `aendern` löscht die vorhandenen der Seite. Ein
neuer Weg, der `sender_name` setzt, geht über `_absender`. Tests: `tests/test_aktionsseite_absender.py`.
**Export**: Beiträge und Bilder stehen in `org_export` (`beitraege`, `beitrag_bilder`, Dateien unter
`beitraege/`); Absender und alle Telegram-Kennungen in `_GEHEIM`. Presse, Gruppen, Codes, Bot bleiben
draußen (`NICHT_EXPORTIERT`).

**Bilanz nach der Rückkehr** (`services/aktionsseite_bilanz.py`, Migration `0103`, `AktionsseiteBilanz.svelte`, Spec
`docs/superpowers/specs/2026-12-26-bilanz-der-aktionsseite-design.md`): Nach der Freigabe liefert derselbe Endpunkt eine
**gespeicherte** Fassung mit `bilanz` (sonst `null`), nie aus dem Verlauf, denn der ist nach 45 Tagen weg. Strecke,
Löcher und Lkw-Zahl kommen aus `aktionsseite.konvoi` bzw. der Einplanung, nie vom Client, und bleiben beim Ändern stehen
(neu nur über Zurücknehmen und Freigeben). Ein neues Feld in `konvoi()` gehört auch in die Fassung und in
`aktionsseite_bilanz.nutzlast`. `_fahrt` nimmt beide Quellen erst
ab `aktiv_seit`, das Spitzenfahrzeug (nicht das zuletzt sendende) und rechnet Halte mit **allen** Fahrzeugen aus dem
Verlauf wie die Live-Seite: ein zweiter Parkplatz für denselben Halt grenzte ihn ein. Gesperrt, solange ein Konvoi nicht `completed` ist oder Punkte jünger als die
Verzögerung hat. Der Ort eines Fotos (`bilanz_position`) wird **grob** gespeichert, am Ziel mit `am_ziel`; genau macht
ihn erst `aktionsseite_bilanz.ort` beim Ausliefern, solange `ziel_genau` gilt — sonst überlebte der genaue Punkt das
Ausschalten. Wer `bilanz_position` liest, geht darüber. Freigegebene Seiten schreiben keinen Verlauf mehr (`aktive_konvois`); `purge_old_beitraege` behält
`in_bilanz`, ein zurückgezogener Beitrag fällt trotzdem heraus. Tests: `tests/test_aktionsseite_bilanz*.py`,
`frontend/e2e/aktionsseite-bilanz.spec.ts`.

### Fahrtaufzeichnung: die gefahrene Strecke neben dem Plan zur Fahrt

Pro Konvoi zuschaltbar (`convoys.fahrt_aufzeichnen`, Standard aus, Migration `0093`): die Strecke jedes
Fahrzeugs, als Kartenebene, GPX und PDF-Fahrtbericht, zur Nachbereitung. Spec
`docs/superpowers/specs/2026-12-14-fahrtaufzeichnung-design.md`. **Eigene Tabelle statt `vehicle_position_trail`**
(Zweckbindung, andere Auflösung, eigene Frist): `fahrt_punkte` und `fahrt_plaene`, Regeln rein in
`services/fahrtaufzeichnung.py` (`annehmen`, `noetig`), Auswertung rein in `services/fahrt_auswertung.py`,
Bericht in `services/fahrtbericht.py`, Routen in `api/routes/fahrt.py`. Der Positionsverlauf der Aktionsseite
bleibt unverändert.

- **Vier Schreibstellen, zwei Aufzeichner.** Jede Stelle, die `VehiclePosition` schreibt (`track.py`,
  `tracking.py` REST und WebSocket, `geraete.py`), ruft `positionsverlauf.aufzeichnen` **und**
  `fahrtaufzeichnung.aufzeichnen`; der Quelltext-Test in `tests/test_positionsverlauf.py` prüft beide. Eine
  fünfte Stelle zieht beide mit. Ohne Schalter oder außerhalb der Laufzeit schreibt `aufzeichnen` nichts.
- **Wann angenommen wird** (`annehmen`): Schalter an und Status in `ortungsgeraet.LAUFEND`, oder Punktzeit vor
  `abgeschlossen_at` und höchstens 24 h danach (`NACHLAUF`). Letzteres ist der Fall des Trackers, dessen Bündel
  nach „abgeschlossen" ankommt, aber Fix-Zeiten davor trägt — `geraete._nachlauf_aufzeichnen` schreibt sie, das
  Gerät bekommt trotzdem `schweigen`. Der Status zählt zur **Zeit des Punktes**, nicht zur Ankunft.
- **Gerätezeit, Ausdünnung nur nach vorn.** `MIN_ABSTAND_M` 50, `KURS_GRAD` 25 ab `KURS_AB_M` 15, im Stand
  alle `STAND_S` 300, nie unter `MIN_S` 5. Ein Punkt mit Zeit ≤ dem letzten gespeicherten (Tracker-Bündel aus dem
  Funkloch, nachdem das Telefon mit Serverzeit schrieb) wird **nie** weggedünnt. Ein **wiederholtes** Bündel
  (Antwort verloren) hält der eindeutige Index `(convoy_id, vehicle_id, recorded_at)` draußen — eingefügt wird mit
  `ON CONFLICT DO NOTHING`. Telefonpunkte tragen die
  **Eingangszeit am Server** (`quelle` `NULL`), Tracker die GNSS-Zeit (`quelle` `tracker`).
- **Der Plan zur Fahrt** (`fahrt_plaene`): beim ersten Punkt eines Konvois friert `plan_einfrieren` die geltende
  Route samt Wegpunkten ein (Kopie); `routing.calculate_route` ruft `umgeplant` **in einem SAVEPOINT** — ein
  Fehler dort darf die Routenberechnung nicht zurückrollen — und legt bei laufender Aufzeichnung eine weitere
  Fassung an, nach `completed` keine mehr. Karte, Abweichungen, GPX und PDF vergleichen mit der Fassung, die zur
  Zeit des Punktes galt. Die Kartenebene zeichnet die Fassungen (`plaene[].geojson`) als eigene Linie
  (`fahrt-plan-line`, grau gepunktet, `planFeatureCollection` in `$lib/fahrt/ebene.ts`) neben die aktuelle Route. Ohne
  Route beim ersten Punkt: kein Plan, der Bericht sagt es.
- **Fahrzeuge überleben den Pool.** `vehicle_id` ist `SET NULL`, Name und Farbe stehen in der Zeile; GET, GPX und
  PDF liefern ein später gelöschtes Fahrzeug weiter.
- **Rechte.** Lesen und Exportieren `admin`/`planer` (`get_convoy_access(…, require="write")`), Löschen
  (`DELETE …/fahrt`) nur `admin`; Beobachter, Fahrer, Fahrer-, Lese- und Share-Links sehen keine Daten (403/404),
  kein MCP-Werkzeug liest die Aufzeichnung. Den Schalter setzen `admin`/`planer` über die REST-API
  und über MCP (`konvoi_aktualisieren`, Parameter `fahrt_aufzeichnen`; `False` ist ein Wert, kein Weglassen); Audit
  `convoy.fahrt_aufzeichnen_an`/`_aus` (über MCP mit `detail.source = mcp`, erkannt an `request is None`),
  `convoy.fahrt_geloescht` (nur, wenn etwas gelöscht wurde), `org.fahrt_aufbewahrung_geaendert` (alte und neue
  Tage). Ausschalten löscht nichts.
- **Hinweis „Fahrt wird aufgezeichnet"** (`FahrtHinweis.svelte`, nicht wegklickbar) in Fahrer-Link und angemeldeter
  Tracking-Ansicht; `TrackPublic` trägt `fahrt_aufzeichnen` für **alle** Link-Arten, also sieht ihn auch ein
  Lese-Link. Beim Umschalten geht der Frame `fahrt_aufzeichnung` über `broadcast_neu` (nur Verbindungen mit
  Gerätekennung, wie die Belegung); dieselben Verbindungen bekommen ihn bei **jedem Aufbau** als Anfangsstand, frisch
  aus der Datenbank, auch `an: false` (`track._fahrt_stand_senden`) — sonst behielte ein Gerät nach einem Funkloch
  den alten Hinweis. Beide senden nur unter `fahrtaufzeichnung.schalter_sperre(convoy_id)`: Ein Anfangsstand, der
  vor dem Commit gelesen wurde, kommt vor dem Umschalt-Frame an, nie danach. Wer eine weitere Stelle baut, die den
  Schalter umlegt und den Frame schickt, nimmt die Sperre mit
  (`test_umschalten_im_aufbau_der_neuere_stand_gewinnt`). Die Begleit-App zeigt den Hinweis erst nach eigenem Update (Folge-PR im
  Companion-Repo: `packages/track-api`, Feld `fahrt_aufzeichnen`, Frame `fahrt_aufzeichnung`).
- **Zustand im Prozess.** `fahrtaufzeichnung._zustand` (Schalter, Status, Abschluss je Konvoi, 60 s) ist
  prozesslokal und steht in Tabelle B des Skalierungsplans; `vergessen()` leert ihn beim Umschalten und bei
  Statuswechseln — wer eine weitere Stelle baut, die Schalter oder Status ändert, ruft es mit.
- **Löschfrist je Organisation** (`organizations.fahrt_aufbewahrung_tage`, 7–730, Vorgabe 90; `GET/PUT
  /api/org/fahrtaufzeichnung`, nur Org-Admin, Reiter GPS-Freigaben), gezählt ab dem **letzten** Punkt des Konvois
  (`retention.purge_fahrten`) — sonst fiele der Anfang einer langen Fahrt vor ihrem Ende. Pläne ohne einen Punkt
  werden nicht gelöscht (sie hängen am Konvoi und gehen mit ihm). Im Organisations-Export (`fahrtaufzeichnung`,
  `fahrt_plaene`).
- **Auswertung** (`GET …/fahrt` rechnet beim Abruf, speichert nichts): Abweichung ab `ABWEICHUNG_M` 300 über
  `ABWEICHUNG_MIN_M` 1000, Halt ab `HALT_S` 300 in `HALT_RADIUS_M` 150 (Wegpunkt ≤ `HALT_WEGPUNKT_M` 500), Lücke
  über `LUECKE_S` 600 — Linie unterbrochen, nie überbrückt. Sie läuft per `asyncio.to_thread` (rund 4 s CPU bei 30
  Fahrzeugen × 5 000 Punkten), nie in der Event-Loop; der Abstand zur Planlinie geht über einen STRtree.
- **Sichtbarkeit der Knöpfe** (Planung und Tracking): „Gefahrene Strecke" und die Exporte erscheinen, wenn
  aufgezeichnet wird, Punkte vorliegen (`fahrt_vorhanden` am Konvoi, ein EXISTS je Konvoi in einer Abfrage für die
  ganze Liste, `convoys._fahrt_vorhanden`) oder die Ebene an ist — nicht nach Status. Nach dem Löschen setzt die
  Planung das Feld selbst auf `false`; nach dem Umschalten übernimmt sie es aus der Antwort.
- **Der PDF-Bericht** trägt den Funkloch-Hinweis (wörtlich im Code) nur, wenn Telefonpunkte darin stehen; die
  Karte entsteht über `static_map` auch ohne Kachelserver. Die Spalte „Farbe" ist ein Farbfeld (`PALETTE`), kein
  Hex-Text; „Dauer" ist erste bis letzte Position samt Lücken; „Bis" einer Abweichung trägt ein Datum, wenn der Tag
  wechselt. Im GPX heißen Planfassungen „Geplant (ab TT.MM. HH:MM)", Europe/Berlin.

Tests: `tests/test_fahrtaufzeichnung.py` (Regeln, dann durch die App an allen vier Schreibstellen),
`tests/test_fahrt_auswertung.py`, `tests/test_fahrtaufzeichnung_api.py` (Rechte, Frist, Audit, gelöschtes
Fahrzeug), `tests/test_fahrtaufzeichnung_export.py` (GPX, PDF), `tests/test_positionsverlauf.py` (Schreibstellen),
`frontend/e2e/fahrtaufzeichnung.spec.ts`. Anwenderdoku: `wiki/Konvoi-Planung.md`, „Gefahrene Strecke aufzeichnen",
`wiki/Live-Tracking.md`, `wiki/Sicherheit-und-Datenschutz.md`, „Fahrtaufzeichnung".

### Tracker: das Gerät hängt am Fahrzeug, die Position gehört dem Konvoi

Ein festes Ortungsgerät (Repo **ConvoyPlan-Tracker**: Plan, Protokoll, Simulator,
später Firmware) sendet die Position seines Fahrzeugs ohne Zutun der Besatzung.
Das Datenmodell kennt aber keine Position je Fahrzeug, nur je `(convoy_id,
vehicle_id)`. Deshalb entscheidet die **Instanz**, ob gesendet wird, und sagt es
dem Gerät in jeder Antwort (`modus`): `senden` nur, solange das gekoppelte
Fahrzeug in einem Konvoi mit Status `active` oder `running` eingeplant ist
(E7 im Tracker-Plan), sonst `schweigen`. Das ist zugleich die Antwort auf die
Datenschutzfrage — ein Tracker ist keine Ortung rund um die Uhr. Steht das
Fahrzeug in zwei laufenden Konvois, bekommen beide die Position (E8 dort).

Die Regeln stehen in `app/services/ortungsgeraet.py`, geprüft ohne Datenbank
von `tests/test_tracker_geraete.py`; die Verdrahtung in `api/routes/geraete.py`
(zwei Router: `/api/geraete/*` für das Gerät, `/api/org/geraete` für den
Org-Admin). Vier Dinge, die man kennen muss:

- **Vierte Schreibstelle für `VehiclePosition`.** `tests/test_positionsverlauf.py`
  zählt sie mit; wer eine fünfte baut, trägt sie dort ein und ruft
  `positionsverlauf.aufzeichnen` mit. Auch `is_recently_cleared` („GPS-Freigabe
  zurücksetzen") und `planned → en_route` samt `alarm_quittung.zuruecksetzen`
  gelten hier wie am Fahrer-Link.
- **Sendetakt je Organisation** (`organizations.tracker_buendel_s`, Migration `0065`).
  NULL heißt Standard aus `ortungsgeraet.TAKT`; `_anweisung` liest ihn bei jeder
  Antwort, wählbar ist nur `BUENDEL_WAHL` (nicht unter `intervall_s`, unter
  `positionsquelle.VORRANG_S`). Die Volumenschätzung (`volumen_kb_pro_stunde`)
  ist aus dem Protokoll gerechnet, nicht gemessen; kommen Zahlen aus M3 im
  Tracker-Repo, gehören sie in `VOLUMEN_*_B`.
  Der Takt gilt nur im Mobilfunk: Meldet das Gerät `netz: wlan` oder `ble` (E14),
  gibt `og.sendetakt_s` live vor (`buendel_s` = `intervall_s`). `unterbrochen_ab` und
  `gps_gestoert_ab` rechnen trotzdem mit dem Takt der Organisation — beim Verlassen
  des WLANs kommt das nächste Bündel erst nach einem gescheiterten Versuch über
  Mobilfunk. Jede Antwort mit Anweisung liest `netz` (`hallo`, `positionen`,
  `meldungen`, `firmware/ergebnis`), sonst setzte eine davon das Gerät zurück.
- **„Auf Akku seit"** (`akku_seit`, Migration `0063`) setzt `ortungsgeraet.akku_seit` aus
  dem *bisherigen* `extern` und der neuen Meldung, **bevor** die Zustandsfelder
  überschrieben werden (`_zustand_merken`). Eine Meldung ohne `extern` lässt den Wert
  stehen. Wer die Reihenfolge dort umdreht, setzt den Zeitpunkt bei jeder Meldung neu.
- **Gerätezeit, nicht Serverzeit.** Jeder Fix trägt seine GNSS-Zeit; mehr als
  120 s Zukunft oder älter als 24 h fällt weg, **je Fix**, nicht je Bündel. Die
  aktuelle Position wird nur ersetzt, wenn der Fix jünger ist
  (`on_conflict_do_update … where recorded_at < excluded.recorded_at`); der
  Verlauf bekommt jeden Fix mit seiner Zeit. Sonst wäre jede Tunnelfahrt ein
  Knäuel am Ende der Linie.
- **Code und Token nur als SHA-256**, wie beim Abruf-Token der Aktionsseite.
  Unbekannt, abgelaufen, verbraucht: dieselbe 404. Ein neuer Code macht das
  alte Token sofort ungültig; `aktiv=false` ebenso (401, das Gerät geht in
  *gesperrt*). Die Plansperre der Organisation (`org_plan.ist_gesperrt`) ergibt
  `schweigen` — der dritte Schreibweg zieht sie mit. Ebenso eine fehlende
  **Lizenz**: `hallo`, `positionen` und `firmware/ergebnis` sind deshalb in
  `license_guard._EXEMPT_PREFIXES` einzeln ausgenommen (ein 402 ließe das Gerät
  alle 30 s nachfragen), die Sperre greift in `_anweisung`. `einloesen` bleibt
  lizenzpflichtig; das Gerät meldet dann per USB `keine_lizenz`. Nicht das
  ganze Präfix `/api/geraete/` ausnehmen.
- **Die Belegung ist aufgeteilt, nicht erweitert** (E5 im Tracker-Plan,
  `services/positionsquelle.py`). Der Tracker belegt das Fahrzeug *nicht* —
  die Belegung (`belegung.py`) sagt weiter, welches Gerät der Besatzung Status,
  Stärke, Betriebsstoff und Quittung meldet. Die **Position** aber gehört dem
  Tracker, solange er sendet (ein Bündel in den letzten fünf Minuten, dieselbe
  Frist wie die Belegung): Alle drei Telefonpfade fragen vor dem Schreiben
  `positionsquelle.telefon_erlaubt`, verwerfen sonst und sagen es **nur dem
  Absender** (`position_abgelehnt`, nur mit Gerätekennung — der alte Store las
  Unbekanntes als Position). Fünf Minuten statt sofortigem Rückfall, weil ein
  Rückfall je Frame das Springen zurückbrächte, das die Belegung abgestellt hat;
  statt nie, weil ein toter Tracker das Fahrzeug nicht stumm machen darf. Die
  Führung **übersteuert** mit `PATCH …/vehicles/{id}/positionsquelle`
  (`ConvoyVehicle.tracker_uebersteuert_at`, Migration `0058`, in der Datenbank,
  weil ein Neustart die Entscheidung nicht aufheben darf): dann gilt das
  Telefon, Bündel des Trackers werden in diesem Konvoi verworfen, bis sie es
  zurücknimmt. `vehicle_positions.quelle` sagt der Karte, was vom Tracker kam;
  jede Schreibstelle setzt die Spalte ausdrücklich. Im Browser (Fahrer-Link und
  Tracking-Ansicht) ist „GPS senden" gesperrt, solange der letzte Punkt des
  Fahrzeugs vom Tracker kommt und jünger als `VORRANG_MS` ist
  (`trackerHaeltPosition`); ein laufendes Senden endet, sobald er übernimmt —
  **ohne** `DELETE …/position`, denn die gespeicherte Position ist dann seine
  (`e2e/tracker-hat-vorrang.spec.ts`). Gegenstellen:
  `frontend/src/lib/tracking/positionsquelle.ts` und `packages/track-api` in der
  Begleit-App. Tests: `tests/test_positionsquelle.py` (Entscheidung ohne Uhr,
  dann REST, Tracker und Fahrer-Link am gestellten Kanal).

**Firmware** (`services/firmware_angebot.py`, E9 im Tracker-Plan): Die Ablage ist
ein statisches HTTPS-Verzeichnis je Kanal (`TRACKER_FIRMWARE_URL`, Vorgabe
`https://firmware.convoyplan.de`; `<kanal>/manifest.json` mit `version`, `sha256`,
`groesse`, `image`, optional `hardware`). Die Instanz holt das Manifest stündlich
(bei Ausfall bleibt der letzte Stand), lädt das Image **einmal** nach
`/uploads/firmware/`, prüft SHA-256 und Größe und bietet es in der Anweisung an —
nur neuer als der gemeldete Stand, nur passende Hardware, und die Adresse zeigt auf
**diese Instanz** (`GET /api/geraete/firmware/<kanal>/<version>.bin`, Gerätetoken,
`Range`). Nicht in die Ablage, weil ein Tracker mit IoT-SIM oft nur eine
Positivliste von Hosts erreicht und seine Instanz ohnehin darauf steht. Geliefert
wird nur die Version aus dem aktuellen Manifest; eine beliebige Version im Pfad
ließe sich sonst zum Laden fremder Adressen missbrauchen. In Tests zeigt
`conftest.py` die Ablage ins Leere, sonst fragte jedes `hallo` im Netz nach.
Die Referenz-Instanz im Simulator des Tracker-Repos tut dasselbe wie dieser Code;
wer das Protokoll ändert, zieht beide. Anwenderdoku: `wiki/Tracker.md`.

**Akku und Empfang** (`TrackerZustand.svelte`, Regeln in `$lib/tracking/trackerzustand.ts`):
Batterie und vier Balken in der Tracker-Liste und am Fahrzeug der Konvoi-Ansicht
(`GET /api/convoys/{id}/tracker`, Leserecht am Konvoi, ohne Gerätekennung — abgefragt
alle 15 s, **nicht** über den Live-Kanal, weil der Store der angemeldeten Ansicht
keinen neuen Nachrichtentyp lesen soll; die Tracker-Liste im Org-Admin ebenso). Die Uhr,
gegen die `unterbrochen_ab` verglichen wird, läuft in beiden Ansichten **eigenständig** und
jeder Abruf hat eine Frist: Stand sie still bis zur nächsten gelungenen Abfrage, zeigte ein
hängender Abruf die Störung erst nach dem Neuladen. Ob der Akku warnt, entscheidet nur das Backend
(`ortungsgeraet.akku_niedrig`, `AKKU_NIEDRIG_PROZENT`); die Balken rechnet das Frontend
aus `signal_dbm` (RSRP) und dem letzten Kontakt; „auf Akku seit" kommt aus `akku_seit`
(siehe oben). Tests: `tests/test_tracker_geraete.py` (`test_akku_niedrig`,
`TestZustandInDerKonvoiAnsicht`), `frontend/e2e/tracker-zustand.spec.ts`.

**Verbindung unterbrochen, GPS gestört** (`ortungsgeraet.unterbrochen_ab`/`gps_gestoert_ab`,
Migration `0066`): Nach jedem Bündel ohne `ruhe`, auf das die Instanz `senden` antwortet,
steht in `unterbrochen_ab`, wann zwei weitere ausgeblieben sind (2 × `buendel_s` + 15 s,
mit dem `buendel_s` aus **dieser** Antwort, also dem Sendetakt der Organisation).
`_zustand_merken` löscht beide Spalten bei **jedem** Aufruf, `positionen` setzt sie danach
neu — ein `hallo` kommt nur aus der Ruhe, also wird danach nichts erwartet. `gps_gestoert_ab`
schiebt nur ein Bündel mit plausiblem Fix weiter, ein leeres lässt die Frist laufen. Das
Backend liefert Zeitpunkte statt Booleans, damit die Ansicht zwischen zwei Abfragen (15 s)
selbst umschlägt (`stoerung()` in `trackerzustand.ts`). Unplausible Fixes (0/0,
`accuracy_m` > 100, > 250 km/h, Sprünge im Bündel) verwirft `fixes_lesen` als einzelne Fixes.
Die Referenz-Instanz im Tracker-Repo tut dasselbe. Tests: `TestPlausibel`,
`TestVerbindungUnterbrochen`, `TestVerbindungDurchDieApp`.

**Wurzelzertifikate** (`services/tracker_wurzeln.py`, E13 im Tracker-Plan): Mit
`TRACKER_WURZELN` (PEM-Datei) verteilt die Instanz ein Bündel eigener Wurzeln. Das
Gerät meldet in `hallo` den Fingerabdruck seiner Wurzeln (`wurzeln_sha256`,
Migration `0064`); weicht er ab, steht das Bündel in der Antwort — **nur** in `hallo`,
nie in `positionen`, und nie an ein Gerät ohne Fingerabdruck (alte Firmware). Das
Gerät übernimmt erst nach gelungener Probeverbindung; deshalb muss die Instanz ihr
eigenes Zertifikat nicht kennen. Eine ungültige Datei verteilt **nichts**, eine leere
heißt „keine eigenen Wurzeln". Der Fingerabdruck (sortierte SHA-256 der DER-Kodierungen)
steht genauso im Protokoll und im Simulator; wer ihn ändert, zieht beide. Tests:
`tests/test_tracker_wurzeln.py`.

**Nahfunk** (`services/nahfunk.py`, E15 im Tracker-Plan): Die Begleit-App meldet ohne Netz
über den Tracker ihres Fahrzeugs (BLE), der Tracker reicht mit `POST /api/geraete/meldungen`
weiter. Den Schlüssel bekommen der Tracker in der Anweisung (`nahfunk`, nur bei `senden`) und die
App über `track_ws` (Frame `nahfunk` auf jedes `belegen`, nur mit Gerätekennung). Drei Dinge, die
man kennen muss:

- **Abgeleitet, nicht gespeichert.** HMAC über `JWT_SECRET`, Gerät, Fahrzeug, laufende Konvois und
  den **letzten** Halter der Belegung (`Belegungen.letzter_halter`). Nicht den aktuellen: Die
  Belegung läuft nach fünf Minuten ohne Frame ab, und der Schlüssel wechselte dann mitten im
  Funkloch, also genau dann, wenn der Tracker gebraucht wird. Neu wird er, wenn ein anderes Gerät
  belegt oder jemand freigibt. Ein Neustart verliert die Halter; die App holt den neuen Schlüssel
  mit dem nächsten `belegen`.
- **Dieselbe Quittung wie der Fahrer-Link.** `meldungen` ruft `track._ingest_acked` je laufendem
  Konvoi; eine `client_id` zählt deshalb über WebSocket und Tracker nur einmal. „Veraltet"
  (über 30 min) gilt nur, wenn der Kanal die Meldung noch nicht hatte
  (`tracking_manager.bekannte_quittung`). Eine Meldung erneuert die Belegung des letzten Halters.
- **Kein `_zustand_merken`.** Das setzt `unterbrochen_ab` zurück, und eine Meldung ist kein
  Bündel. `/api/geraete/meldungen` steht wie die übrigen Gerätepfade einzeln in
  `_EXEMPT_PREFIXES`.

Tests: `tests/test_nahfunk.py`. Die Referenz-Instanz im Tracker-Repo tut dasselbe; wer das
Protokoll ändert, zieht beide.

**Einrichten per USB** (`frontend/src/lib/tracker/usb.ts`, Knopf in
`TrackerVerwaltung.svelte`): Web Serial, je Zeile ein JSON-Objekt, Protokoll im
Tracker-Repo (`docs/PROTOKOLL.md`, „Einrichten per USB"), Geräteseite dort in
`simulator/tracker_sim/usb.py`. Der Browser schreibt nur Adresse (`location.origin`),
Code und optional Wurzelzertifikate, APN und Funknetz sowie WLAN aufs Gerät; eingelöst
wird **vom Gerät** über nicht vom Browser — so prüft das Einrichten Netz und TLS gleich mit, und
kein Token berührt den Browser. Kein Backend-Anteil. Echte serielle Geräte gibt es in
der CI nicht; `e2e/tracker-usb-einrichten.spec.ts` baut `navigator.serial` nach, so
wie der Simulator antwortet. Wer das Protokoll ändert, zieht beide Seiten.
APN und Funknetz schickt `TrackerUsb.einrichten` nur, wenn `info` sie nennt
(`kenntFunk`, Firmware ab 0.3.0) — ältere überginge sie still, und der Tracker käme mit
dem alten APN nicht ins Netz. Der APN wird vorher auf `A–Z a–z 0–9 . -` geprüft, weil er
im Gerät zwischen Anführungszeichen in einem AT-Befehl steht; das Gerät prüft ihn selbst
noch einmal.
WLAN geht denselben Weg (`wlan` beim Einrichten, Befehl `wlan` an „WLAN per USB"): das
Passwort geht nur aufs Gerät, der Test prüft am abgefangenen Aufruf, dass es nie an die
Instanz geht.

**Drei Wege ins Netz** (E14 im Tracker-Plan, Migration `0067`): WLAN, Mobilfunk, und als
Rückfall BLE über die Begleit-App. Für die Instanz ist WLAN nur das Feld `netz`;
`signal_dbm` gilt nur bei `mobil` oder ohne Angabe (RSRP — ein WLAN-RSSI zeigte falsche
Balken), ein unbekannter Weg wird verworfen. Für BLE gibt es den **Geräteschlüssel**
(`services/tracker_ble.py`, Prüfwerte aus `PROTOKOLL.md` wörtlich in
`tests/test_tracker_bake.py`): neu bei jedem `einloesen`, sonst nur in einem *direkten*
`hallo` mit abweichender `schluessel_kennung`, dann zusammen mit `geraet_id` (ein Gerät von
vor E14 kennt sie sonst nicht); eine **leere** Kennung (NVS verloren) bekommt immer einen
**neuen** Schlüssel und `ble_seq` fängt von vorn an — mit dem alten gälten mitgeschnittene
Rahmen wieder — nie ohne das Feld, nie in `positionen`,
**nie über BLE**, denn er sichert genau diese Leitung. Abgelegt verschlüsselt über
`services/crypto.py` (wie MFA-Geheimnisse; ein Datenbankleck allein gibt ihn nicht her);
ist er nicht mehr lesbar, gilt er als fehlend und das Gerät bekommt beim nächsten `hallo`
einen neuen. Die Weiterleitung (`POST /api/track/{slug}/tracker`, Fahrer-Link mit
`driver`, liegt unter dem Lizenz-Ausnahmepräfix `/api/track/`) ist **keine fünfte
Schreibstelle**: nach Link, Gerät der Organisation, MAC (konstante Zeit) und `seq` läuft die
Nutzlast durch `_hallo_verarbeiten`/`_positionen_verarbeiten` wie der direkte Aufruf, mit
allen Regeln oben. Ablehnungen 1–3 sind dieselbe 404, eine alte `seq` 409 — geprüft und
gesetzt in **einem** `UPDATE … WHERE ble_seq < :seq`, damit zwei Apps denselben Rahmen
nicht zweimal einspielen. Gesperrt (401) und unbrauchbar (400) gehen signiert zurück,
`firmware`/`wurzeln`/`schluessel` darin immer null — ebenso `nahfunk`: der
Nahfunk-Zugang ist Schlüsselmaterial und geht nur direkt an den Tracker.
`GET /api/track/{slug}/baken` liefert je Fahrzeug die Bake-Kennungen für drei Fenster; die App schlägt nur vor, belegt wird
weiter von Hand. Gegenstellen: Firmware und Simulator im Tracker-Repo, `packages/track-api`
der Begleit-App — wer an Ableitung, MAC-Text oder Antwortformat dreht, zieht alle drei.
Tests: `tests/test_tracker_weiterleitung.py`, `tests/test_tracker_bake.py`,
`frontend/e2e/tracker-zustand.spec.ts` (Symbol statt Balken).

### Live-Karten zeigen nur die Restroute

Tracking-Ansicht, Fahrer-/Lese-Link und die Karte der Begleit-App zeichnen nur den Rest der Route
(`$lib/tracking/restroute.ts`, `MapView.routeAnzeige`; eingepasst wird weiter auf `routeGeojson`). Ab dem
**eigenen** Fahrzeug (Fahrer-Link mit Fahrzeug, App-Karte mit `?fahrzeug=`), sonst ab dem **Schluss** des
Verbands — nie ab der Spitze. `distanceAlongRoute` nimmt die nächste Stelle der ganzen Linie und trifft auf
doppelt befahrenen Abschnitten die falsche Vorbeifahrt; `Fortschritt` merkt sich deshalb je Fahrzeug den Stand
(fast gleich nahe Stellen: die erste ab Stand − 300 m, nur vorwärts, über 500 m neben der Route ändert
nichts). Wegpunkte werden in Reihenfolge projiziert (`wegpunktStaende`). Fahrer-Link und App-Karte (nur mit eigenem Fahrzeug, die
App-Karte sendet dafür nichts): „Nur bis nächsten Wegpunkt“ (`localStorage`), Tracking-Ansicht: Schalter im Kontextmenü. Die Planungskarte bleibt unberührt.
Tests: `frontend/e2e/restroute.spec.ts` (Rechnung), `frontend/e2e/restroute-auf-der-karte.spec.ts`.

### Prognose im Zeitplan: den Plan entlang, nicht eine Abweichung für alle

`$lib/tracking/prognose.ts` (rein, nur in der Tracking-Ansicht). Vorher galt die Zeit seit Abmarsch minus reine
Fahrzeit als Verspätung für jeden Wegpunkt: Nach dem ersten Halt stand der Konvoi „hinter Plan", und ein Vorsprung lief
durch feste Abfahrten hindurch. Vier Dinge:

- **Dieselbe Rechnung wie der Plan im Backend** (`schedule.calculate_schedule`, `zeitplan.setzen`, `faehre.Zeitachse`):
  Teilstück, Halt, feste Abfahrt, Überfahrt mit eigener Dauer. Wer dort etwas ändert, zieht die Prognose mit. Eine Fähre
  legt nie vor der geplanten Zeit ab.
- **Spitze** ist das vorderste Fahrzeug, dessen Fix höchstens zehn Minuten älter ist als der **jüngste im Verband** (nicht
  als jetzt: Schweigen nachts alle, gilt der letzte Stand weiter). Lage über `Fortschritt`, also mit Gedächtnis.
- **Gerechnet wird ab der Zeit des Fixes**, frühestens aber jetzt; der 5-s-Takt (`meldungsUhr`) schiebt Überfälliges.
- **Die Ankunft am Halt** kennt nur ein Browser, der die Anfahrt sah (Lücke ≤ 10 min), sonst gilt die geplante Abfahrt —
  geraten wird nicht. Deshalb der `$effect`, der auch bei geschlossenem Reiter rechnet.

Tests: `frontend/e2e/prognose.spec.ts` (Rechnung), `frontend/e2e/prognose-im-zeitplan.spec.ts`. Anwenderdoku:
`wiki/Live-Tracking.md`, „Zeitplan und Verspätungsprognose".

### Fähre und Autozug: geschätzt nach Fahrplan, nie gespeichert

An Bord kommt kein GPS an; die Fahrzeuge standen am Hafen und lösten „Funkstille" aus. Die Regel steht einmal, rein, in
`services/ueberfahrt.py` (`stand`), aus der Datenbank geladen von `ueberfahrt_lauf.laden`; Tracking-Ansicht
(`GET /api/convoys/{id}/ueberfahrten`, alle 15 s) und Aktionsseite (`auf_der_faehre`) benutzen beide sie. Spec
`docs/superpowers/specs/2026-12-28-tracking-auf-der-faehre-design.md`, Migration `0105`. Sechs Dinge:

- **Wo Überfahrten liegen, sagt `routes.faehren`** (GraphHopper führt `route=shuttle_train` auch als `ferry`), was
  eingetragen ist, `convoys.ueberfahrten` — zugeordnet über beide Häfen (`gleich`, 5 km), weil jede Berechnung `faehren`
  neu schreibt. Uhrzeiten sind Ortszeit ohne Zone. Der Zeitplan ändert sich durch die Angaben nicht.
- **Eine Schätzung geht nie in `vehicle_positions`, Verlauf, Fahrtaufzeichnung oder den Store** `livePositions` — das
  Frontend überlagert nur die Anzeige (`$lib/tracking/ueberfahrt.ts`, `geschaetzt` an der Position).
- **Eine echte Position gewinnt**: am Hafen nach `ab` schiebt sie die Abfahrt, auf See eicht sie, an Land dahinter beendet
  sie auch „an Bord" von Hand (`convoy_vehicles.ueberfahrt`; `an_bord: false` schlägt die Automatik, NULL = automatisch).
  `stand` geht von der letzten Überfahrt zur ersten, sonst wäre man nach der Rückkehr wieder auf der Hinfahrt.
- **Die Prognose bekommt die Lage an Bord getrennt** (`anBord`), nie über `Fortschritt`: Der läuft nur vorwärts, und eine
  falsche Schätzung bliebe. Ein Wegpunkt gilt durch eine Schätzung nie als erreicht.
- **`SCHWEIGEN_S` (120) liegt unter `FUNKSTILLE_MS`** (3 min) und steht zweimal (`SCHWEIGEN_MS` in `ueberfahrt.ts`).
- **Aktionsseite**: `ferry` ist additiv, `status` bleibt `pause`, damit ein alter EventTracker weiterläuft; gerechnet nur mit
  Punkten bis zur Stichzeit, überfällig heißt wieder Pause. Name, Schiff, MMSI gehen nie hinaus.

Kein AIS: günstige Dienste empfangen meist nur küstennah, bei Zügen hilft es nicht; die MMSI ergibt nur einen Link.

**Fahrer- und Lese-Link** lesen denselben Stand (`ueberfahrt_lauf.antwort`) über `GET /api/track/{slug}/ueberfahrten`, alle
30 s und nur bei `TrackPublic.hat_ueberfahrt`; das zählt nicht als Zugriff. Was dort steht, sieht jeder mit dem Link:
`UeberfahrtImLink` und `FahrzeugAnBordImLink` sind die Positivliste (keine MMSI, nicht, ob „an Bord“ von Hand gesetzt ist).
Im Browser ist es
`link-ueberfahrten.svelte.ts` für Fahrer-Link und App-Karte, auch dort nur Anzeige: Ansagen, Restroute und Abbiegehinweis
rechnen mit echten Positionen. Weil an Bord keine Funkstille gilt, meldet der Fahrer-Link wie die Tracking-Ansicht
„Überfahrt überfällig“ (`faehre-banner`, nicht für das eigene Fahrzeug). Gegenstelle in der Begleit-App:
`packages/track-api/src/ueberfahrt.ts`; Felder nur hinzufügen.

Tests: `tests/test_ueberfahrt.py` (Regel), `test_ueberfahrt_api.py` (auch die Links), `test_aktionsseite_faehre.py`,
`frontend/e2e/ueberfahrt.spec.ts` (Rechnung), `ueberfahrt-im-tracking.spec.ts`, `ueberfahrt-im-fahrer-link.spec.ts`,
`faehre.spec.ts`, `prognose.spec.ts`. Anwenderdoku: `wiki/Live-Tracking.md`, „Auf Fähre und Autozug".

### Verbindungsprotokoll: warum keine Position kam

`services/verbindungsprotokoll.py`, Tabelle `verbindungs_ereignisse` (Migration `0113`), Spec
`docs/superpowers/specs/2026-12-30-verbindungsprotokoll-design.md`. Der Server hält je Fahrer-Link `verbunden`, `getrennt` und
`luecke` fest, die App reicht mit dem Frame `protokoll` nach, was am Telefon war. Fünf Dinge:

- **Nie Koordinaten, Tempo, Slug oder Gerätekennung** (nur ein Hash je Konvoi-Familie). Lesen nur `admin`/`planer`, kein MCP.
- **Es darf keine Position kosten**: eigene Transaktion, nach der Position, Fehler nur im Log. `letzte_position` fragt die
  Datenbank nur, wenn dieser Prozess `LUECKE_S` lang keine sah (`test_je_meldung_hoechstens_eine_abfrage_mehr`).
- **`LUECKE_S` (180) ist `FUNKSTILLE_MS`** im Frontend. Kein Eintrag, wenn nach der letzten Position ein `ende` steht.
- **Auch Unbrauchbares wird bestätigt** (`protokoll_ok`), sonst schickte die App es ewig; nur ein Fehler der Datenbank nicht.
- Eine neue Art gehört in `APP_ARTEN`, in `$lib/tracking/verbindung.ts` und in `packages/track-api` der Begleit-App.

Tests: `tests/test_verbindungsprotokoll.py`, `frontend/e2e/verbindungsprotokoll.spec.ts`. Anwenderdoku: `wiki/Live-Tracking.md`,
„Verbindungsprotokoll“, `wiki/Sicherheit-und-Datenschutz.md`.

### Update-Hinweis in der Begleit-App: die Instanz nennt die Fassung

`services/app_fassung.py`, `GET /api/version/app`, Spec `docs/superpowers/specs/2026-12-30-app-update-hinweis-design.md`. Die App
fragt nur ihre Instanz; die liest `companion.json` vom Zweig **`app-fassung`** dieses Repos (nicht löschen, nicht mergen), den
die Freigabe-Workflows im Companion-Repo schreiben. Zwei Dinge: Mit einem Store-Eintrag zählt nur noch der, auch vor seinem `ab`.
Und die Links stehen in der App, nie in der Datei. Das Format schreibt `tools/release/fassung.mjs` dort; wer es ändert, zieht
beide mit, Felder nur hinzufügen. Test: `tests/test_app_fassung.py`.

### Alarmquittung: die Führung quittiert am Server

Ein technischer Halt oder Ausfall löst `alert` aus; **quittiert** wird er seit
`0049` am Server und nicht mehr je Gerät. Die Regeln stehen in
`app/services/alarm_quittung.py`, die Prüfung in
`tests/test_alarm_quittung.py`, die Zusage an der Oberfläche in
`frontend/e2e/alarm-quittung.spec.ts`.

- **Die Quittung gehört einem Alarm**, erkannt an seinem Zeitstempel (`ts` im
  `alert` = `status_changed_at`, als Zeitpunkt verglichen, nicht als Text).
  **Jeder** Statuswechsel setzt sie zurück — wer eine neue Stelle schreibt, die
  `vehicle_status` setzt, ruft `alarm_quittung.zuruecksetzen(cv)` mit.
- `alarm_quittiert` geht über `broadcast_neu`, also **nur an Verbindungen mit
  Gerätekennung** (und an die Broadcast-Beobachter). Aus demselben Grund wie die
  Belegung: Der Store der angemeldeten Ansicht las früher jede unbekannte
  Nachricht als Position.
- Am Fahrer-Link wird `alarm_quittieren` **vor** der Belegung behandelt: Seine
  `vehicle_id` ist das alarmierende Fahrzeug, nicht das eigene. Wer quittiert
  hat, leitet der Server ab (Fahrzeug der Belegung, Name des Kontos), einem Text
  vom Client glaubt er nicht.
- Die Gegenstelle in der Begleit-App ist `packages/track-api` und
  `app/src/alerts/board.ts` im Repo Convoyplan-Companion; `hello` meldet die
  Fähigkeit als `alarm-quittung`.

**Alarme im Browser** (Spec `docs/superpowers/specs/2026-12-15-alarme-im-einsatz-design.md`): Fahrer-Link und
Tracking-Ansicht nutzen **eine** Regelstelle, `$lib/tracking/alarme.ts` (rein, `e2e/alarme-logik.spec.ts`):
gleicher Alarm = Fahrzeug + Zeitpunkt per `Date.parse`, Protokoll höchstens 50, eigener Alarm schweigt,
Signal je Gerät und Art (`ton`/`vibration`/`aus`, `localStorage` `convoyplan-alarmsignal`). Ton,
„Alarme einschalten" und Systembenachrichtigung stehen in `notify.ts` (über den Service Worker, weil
Android-Chrome `new Notification()` ablehnt; nur bei verdeckter Seite), die Bedienung in
`AlarmEinstellungen.svelte`. Das Protokoll wird beim Laden **und nach jedem Neuverbinden** aus dem
Fahrzeugzustand vorbelegt (`alarm_ts` bzw. `status_changed_at`) — **ohne** Signal, nur Frames aus dem Kanal
tönen (im Store über `beiNeuemAlarm`). Kein Web-Push. Tests: `e2e/alarme-im-fahrer-link.spec.ts`,
`e2e/alarme-in-der-tracking-ansicht.spec.ts`; Anwenderdoku `wiki/Live-Tracking.md`, „Alarme einschalten".

### Kontextmenü: eins für alle, und nur als Abkürzung

Rechtsklick, Taste *Kontextmenü*/Umschalt+F10 und langes Drücken öffnen **ein**
Menü (`$lib/kontextmenue/Kontextmenue.svelte`, eingehängt im Wurzel-Layout);
geöffnet wird es über die Action `use:kontextmenue={() => [...]}` oder `oeffnen()`
aus `menue.ts`. Auf der Karte kommt das Ereignis von MapLibre (`onKontextmenue` an
`MapView`), weil MapLibre langes Drücken auf iOS selbst erkennt und den Rechtsklick
nach dem Drehen der Karte verschluckt; Marker halten ihr eigenes fest.

Drei Regeln, die `frontend/e2e/kontextmenue.spec.ts` festhält:

- **Jeder Eintrag ruft die Funktion des Knopfes daneben.** Was es nur im Menü gäbe,
  fände am Telefon niemand. Umsortieren läuft deshalb über dieselbe Speicherfunktion
  wie das Ziehen (`speichereWegpunktReihenfolge`, `speichereMarschfolge`).
  Die Kartenlinks stehen deshalb auch als Knöpfe in der Blase (`blasenLinks`, `setzeKartenKnoepfe`
  in `MapView`): nur Koordinaten, kein Name, keine Zielführung, `<a>` statt `window.open`, weil die
  Begleit-App fremde Links ans System reicht. Test: `e2e/ort-in-karten-app.spec.ts`.
- **Das Browsermenü bleibt**, wo es gebraucht wird: Eingabefeld, Link, markierter
  Text, Umschalt gedrückt. Sonst ginge „Einfügen" verloren.
- **Ohne Aktion kein Menü.** `aufraeumen()` wirft bedingte Einträge (`false`) und
  überzählige Trenner weg; bleibt keine Aktion, öffnet der Browser seins.

Dass die Einträge in Planung, Org-Admin und Admin-Bereich wirklich dieselben Aufrufe
schicken wie die Knöpfe, prüft `frontend/e2e/kontextmenue-planung-und-admin.spec.ts`
in der echten App am Körper der abgefangenen Anfrage. Wer einen Eintrag auf eine
andere Funktion umbiegt, sieht es dort.

Die Bilder im Wiki (`wiki/bilder/kontextmenue-*`) entstehen aus derselben Lage
(`e2e/kontextmenue-attrappe.ts`) mit `npm run wiki:bilder` in `frontend/` — ein eigener
Playwright-Lauf mit echten OSM-Kacheln, deshalb mit Netz und nicht in der CI. Wer das
Menü sichtbar ändert, lässt ihn neu laufen. `sync-wiki.yml` kopiert `wiki/bilder/` mit.

### Admin-Portal am Telefon: Reiter mit Überlauf, Karten zum Zuklappen

Superadmin- und Org-Admin teilen sich `TabLeiste.svelte`: Die Leiste scrollt
seitlich, verdeckte Reiter laufen aus, auf der verdeckten Seite steht ein Pfeil, und
der aktive Reiter rollt ins Bild. Die Scrollleiste blieb ausgeblendet; ohne diese
Zeichen endete die Leiste am Telefon scheinbar nach drei Reitern.

Karten in Reitern mit mehreren Themen (System, MCP, Demo, Branding,
Systemübersicht, Leitstellenkarte; im Org-Admin Tracker, Aktionsseiten,
KI-Verbindungen; in der Planung Fahrzeuge und Konto) klappt die Action `use:klappbar={'id'}` aus
`$lib/klappbar/` zusammen. Die eine Arbeitskarte eines Reiters (Mitglieder,
GPS-Freigaben, Datenexport …) startet mit `{ id, offen: true }` auch am Telefon
offen. Steht der Titel mit einem Abzeichen in einem `<div>` (Tracker,
Aktionsseite), findet die Action ihn dort; ein Kopfzeilenknopf mit
`data-klapp-oeffnen` klappt seine Karte auf, bevor sein Ergebnis darin erscheint
(„Vorschau"). Sie fügt keine Knoten ein, der Titel
(`.section-header > strong`) wird zum Schalter. Am Telefon starten die Karten zu,
am Schreibtisch offen; die Wahl merkt sich der Browser je `id`. Eine Karte, die
sich beim Aufklappen erst messen muss (MapLibre), braucht einen ResizeObserver,
wie `LeitstellenOverviewMap`. Was zugeklappt nicht untergehen darf, steht als
Abzeichen in der Kopfzeile (`kopf-status`): Software-Update (verfügbar,
zurückgehalten, läuft) und Kartenregion (Wechsel, Graph-Aufbau). Eine Ebene
höher trägt der Reiter „System" einen Hinweis (`systemHinweis`, nur was ansteht —
kein alter Fehlschlag, kein unerreichbares GitHub), und liegt ein Reiter mit
Hinweis oder Zähler hinter einem Pfeil der `TabLeiste`, trägt der Pfeil einen
Punkt. In der Planung steht im Reiter Fahrzeuge die Marschfolge offen; der Pool startet
nur zu, wenn der Verband schon Fahrzeuge hat. Am Telefon ist der Kopf der Schublade
klein (Logo, zwei Knöpfe), damit die Reiter oben stehen. In der Tracking-Ansicht
ebenso; dort stehen die Kartenknöpfe hochkant hinter einem „⋯" über der
OSM-Nennung (`kartenKnoepfeOffen`), klappen nach einer Wahl oder einem Tipp daneben
wieder zu, und ein grüner Punkt sagt, dass die Karte gerade folgt. Ihr Name steht in
`aria-label` ohne Emoji. Quer und am Schreibtisch sind sie immer zu sehen. Der
Fahrer-Link hat nur bis zu drei Kartenknöpfe; sie stehen ohne „⋯" über der Nennung, und
sein Schubladenkopf ist ebenso klein. Der Share-Link (`/share/<token>`) ist ein
Raster aus Kopf, Zeitplan und Karte: am Schreibtisch Leiste links, am Telefon
untereinander. Die Anmelde- und Demo-Karten halten mindestens `1rem` Rand
(`max(1rem, env(safe-area-inset-*))`, nicht die Safe-Area allein), und
`routes/+error.svelte` ersetzt die ungestaltete Fehlerseite von SvelteKit. Tests:
`frontend/e2e/admin-am-telefon.spec.ts`, `frontend/e2e/org-admin-am-telefon.spec.ts`,
`frontend/e2e/planung-am-telefon.spec.ts`, `frontend/e2e/tracking-am-telefon.spec.ts`,
`frontend/e2e/fahrer-link-am-telefon.spec.ts`, `frontend/e2e/share-link-am-telefon.spec.ts`,
`frontend/e2e/seiten-am-telefon.spec.ts`.

### Saison-Designs: von selbst an, mit Blase zum Abschalten

Halloween (30.10.–1.11.), Advent (1.–26.12., am 5.12. Gruß zum Tag des Ehrenamts),
Winter (27.12.–6.1., Silvesternacht 23–1 Uhr Feuerwerk), Fasching (Weiberfastnacht bis
Faschingsdienstag), 112 (11.2.), 1. April, Ostern (Gründonnerstag bis Ostermontag) und
Wiesn. Wann was ist, rechnet `$lib/saison/kalender.ts` ohne DOM (Ortszeit des Browsers;
eintägige Anlässe gehen den langen vor). Im Fenster erscheint in der Fußzeile der
Planung, im Org-Admin und im Admin ein Knopf, und das Design ist **von selbst an**; beim ersten
Mal je Saison und Jahr sagt eine Blase (`SaisonRahmen.svelte`, `hinweisOffen`), wo es ausgeht.
Gemerkt je Saison **und Jahr** (`convoyplan-saison:<id>-<startjahr>` = `an`/`aus`, nichts heißt
automatisch; `winter-2026` gilt bis 6.1.2027; Blase unter `convoyplan-saison-hinweis:…`).
„Nie automatisch" (`convoyplan-saison:automatisch` = `aus`) bringt das alte Verhalten zurück:
an nur per Klick oder Konami-Code. **Die E2E-Suite setzt diesen Schalter global**
(`storageState` in `playwright.config.ts`), weil sie mit echter Uhr läuft — sonst lägen im
Advent Schnee und Blase über jedem Planungstest; die Saison-Specs heben ihn auf. `?saison=<id>` zeigt ein Design außerhalb seines
Fensters (für den Tab, `sessionStorage`).

Drei Regeln, die `frontend/e2e/saison-easteregg.spec.ts` festhält:

- **Nur auf erlaubten Seiten** (`erlaubt()` in `store.ts`: Planung, Org-Admin, Admin).
  Fahrer-Link, Tracking-Ansicht, Share-Link und Statusseite bleiben neutral, auch wenn
  die Saison eingeschaltet ist — dort schaut jemand im Einsatz drauf. Einzige Ausnahme:
  die Kartenansicht als Zuschauer-Bildschirm (`zuschauerSaison`), nur mit `?saison=<id>`
  oder `?saison=auto` **in der Adresse selbst** (nie aus Speicher, nie von selbst), nie mit
  `?fahrzeug=` (Begleit-App im Fahrzeug), und dort nur Tönung, Band und Partikel — keine
  Blase, kein Gruß, keine Suchspiele, kein Konami.
- **Nur Flächen werden getönt** (`--bg`, `--sidebar-bg` in `saisons.css`). Branding
  (`--color-*`), Status-, Alarm- und Routenfarben und die Karte bleiben, wie sie sind.
- **Reduzierte Bewegung heißt keine Partikel.** Die Leinwand (`Partikel.svelte`) wird
  per `import()` nachgeladen und liegt mit `pointer-events: none` über der Seite.

**Schneedecke** (`$lib/saison/schneedecke.ts`, Kopie im Website-Repo): Bei Schneefall (Advent, Winter) bleibt
Schnee auf waagrechten Oberkanten liegen — erste Schicht nach einer halben Minute, dann gut zehn Minuten weiter,
gedeckelt. Je Kante eine kleine Leinwand in einer Ebene am Ende von `<body>` (`.saison-schnee`), die **mit der Seite
scrollt** — nie auf die fixierte Partikel-Leinwand: Browser scrollen am Skript vorbei, und am iPhone ruckelte der Schnee
hinterher. In inneren Rollbereichen (Seitenleiste der Planung) blendet er deshalb beim Scrollen aus. Gesucht wird alle
600 ms und beim Scrollen; `elementFromPoint` entscheidet je Abschnitt, ob die Kante zu sehen ist. Die Karte bleibt
frei, sonst hält `data-ohne-schnee` ein Element schneefrei. Test: `e2e/schneedecke.spec.ts` (spult per Zeitstempel vor).

Deko am Logo hängt an der Klasse `saison-deko`, nicht an `AppLogo` — das Logo steht auch
auf öffentlichen Seiten. Tests: `e2e/saison-kalender.spec.ts` (Grenzen, Ostern, Wiesn),
`e2e/saison-easteregg.spec.ts`.

**Ostereiersuche** (`$lib/saison/ostereier.ts`, `Ostereier.svelte`): zu Ostern liegen zehn
Eier in der Planung, je eines an einem `data-tour`-Anker des Tutorials, dazu ein goldenes
als Bonus im Org-Admin (`data-versteck="gold"`). Die Lage am Anker würfelt das Jahr.
Gemerkt in `convoyplan-ostereier:<schluessel>`, der Stand steht am Saison-Knopf. Wer einen
`data-tour`-Anker umbenennt oder entfernt, zieht `VERSTECKE` mit —
`e2e/ostereier.spec.ts` prüft, dass jeder Anker in einem Reiter der Planung existiert.

**Geisterjagd** (`$lib/saison/geisterjagd.ts`, `Geisterjagd.svelte`): zu Halloween lugt in
Abständen ein Geist an einem gerade **sichtbaren** Oster-Anker hervor, für `SICHTBAR_MS`.
Gefangen gibt es Süßes oder Saures; Saures (Fledermausschwarm, Spinne lässt sich fallen über
`data-saures` auf `<html>`) entfällt bei reduzierter Bewegung und berührt weder Karte noch
Eingaben. Nur das Gespenst schwebt, die Trefferfläche steht still. Gemerkt in
`convoyplan-geister:<schluessel>`, ab `ZIEL` (13) Geisterjäger. Test: `e2e/geisterjagd.spec.ts`.

**Adventskalender** (`$lib/saison/adventskalender.ts`, `Adventskalender.svelte`): vom 1. bis
24.12. liegt das Türchen des Tages an einem der Oster-Anker (`versteck()`, je Jahr anders);
gefunden wird es geöffnet, danach liegt dort der Kalender, in dem frühere Tage nachzuholen
sind — einen Weg zum heutigen ohne Finden gibt es nicht. Gemerkt in
`convoyplan-advent:<schluessel>`. Platzieren, Mitverfolgen und Speichern teilen sich
Eier und Türchen in `anker.ts`. Die Texte in `TUERCHEN` sind teils Kniffe aus ConvoyPlan —
wer eine dort genannte Funktion ändert, zieht den Text mit. Türchen 24 schickt einen
Schlittenkonvoi (nicht bei reduzierter Bewegung). Test: `e2e/adventskalender.spec.ts`.

### Service Worker: angemeldet, schmal, ohne Zwang

Der Service Worker (`@vite-pwa/sveltekit` 2.x, `generateSW` in `frontend/vite.config.ts`)
trägt die Offline-Kacheln: `$lib/tracking/tileCache.ts` legt den Korridor einer Route in
den Cache `osm-tiles`, ausliefern kann ihn im Funkloch nur er. Bis 2026-11 wurde er gebaut,
aber nie angemeldet — und hätte auch nicht gestartet. Vorgeladen wird an zwei Stellen: in der
angemeldeten Tracking-Ansicht und im Fahrer-Link, dort **nur mit `scope: driver`** (ein
Lese-Link sitzt selten im Fahrzeug, und das Vorladen kostet Mobilfunkvolumen; wie viel, sagt
`/api/tiles/config`). Der Fahrer-Link lud bis 2026-11 gar nicht vor: offline blieb nur die
gerade angezeigte Übersicht, beim Hineinzoomen nichts als hochgezogene Übersichtskacheln. Der
erste Aufruf legt ohne Vorladen auch nichts ab — die Karte holt ihre ersten Kacheln, bevor der
frische Service Worker die Seite übernimmt. Vier Dinge, die man kennen muss:

- **Angemeldet wird von Hand** (`$lib/pwa/serviceWorker.ts`, aus dem Wurzel-Layout,
  `injectRegister: false`). SvelteKit hat keine `index.html`, in die das Plugin ein Skript
  setzen könnte; ohne den Aufruf läuft kein Service Worker, ohne dass es jemand merkt.
- **`navigateFallback: null`.** Sonst baut das Plugin einen Fallback auf die Basis, die
  nicht im Precache liegt (SSR, nichts vorgerendert), und Workbox wirft schon beim Laden
  (`non-precached-url`) — der Worker startet nie. Navigationen gehen immer ans Netz.
- **Precache ohne `client/logo/**` und `client/icons/**`** (rund 3 MB, mit Brotli unter 1 MB, statt 26,3 MB je Gerät; die
  Wurzel-SVGs sind seit #775 weg).
  Die Muster beginnen mit `client/`, weil ab `.svelte-kit/output` gesucht wird; ohne das
  stünde jedes Asset doppelt da, und eine Ausnahme ohne `client/` greift nie.
- **Kein erzwungenes Update** (`skipWaiting: false`, `registerType: 'prompt'` ohne Dialog):
  ein neuer Worker wartet, bis alle Tabs zu sind — Nightly deployt mehrmals täglich, und
  ein Fahrer-Link darf sich nicht im Einsatz neu laden. Dafür `clientsClaim: true`: beim
  ersten Einrichten übernimmt er die offene Seite sofort. **Abgestellte Falle:** Die Hülle aus
  `virtual:pwa-register` hängt im Modus `prompt`, sobald ein neuer Worker wartet, ein
  `location.reload()` an dessen Übernahme (`controlling`) — in **jedem** offenen Tab, auch
  im Fahrer-Link. `onNeedReload() {}` in `$lib/pwa/serviceWorker.ts` ersetzt das (seit 2.x);
  der neue Code gilt dann ab dem nächsten Aufruf. Nicht entfernen: Ein künftiger
  „Neue Version laden"-Knopf (`updateServiceWorker()`) lädt sonst jeden Tab der Instanz
  neu. Wer neu laden will, tut es selbst, auf Klick und nie in Tracking-Ansicht oder
  Fahrer-Link.

Alle übrigen E2E-Specs laufen mit `serviceWorkers: 'block'` (`playwright.config.ts`);
`frontend/e2e/service-worker.spec.ts` lässt ihn zu und prüft Anmeldung, Scope, Übernahme,
eine vorab abgelegte und eine einmal angezeigte Kachel offline (samt Gegenprobe), den
Precache ohne Logos und dass Navigationen vom Server kommen (`fromServiceWorker()`, am
Verhalten, weil `sw.js` minifizierte Namen trägt) und dass die Übernahme durch einen neuen
Worker die Seite nicht neu lädt (`onNeedReload`; der Test lädt einmal neu, weil die Hülle nur
bei einer schon gesteuerten Seite von einem Update ausgeht, und meldet den neuen Stand über
`/sw.js?stand=2` an — das Skript selbst holt der Browser an `context.route` vorbei), dass der
Fahrer-Link mit `driver` den Korridor vorlädt und eine Detailkachel offline kommt, und dass ein
Lese-Link nicht vorlädt (keine Abfrage von `/api/tiles/config`, die jedes Vorladen zuerst
stellt). Die zweite Kachel holt der Service Worker
selbst, deshalb steht ihr Mock an `context.route`, nicht an `page.route`.

### Handbücher als PDF: öffentlich ist, was im Wiki steht

`/handbuecher` (öffentlich wie `/status`, in `PUBLIC_ROUTES`) listet die PDFs aus
`frontend/static/handbuecher/`; verlinkt aus `LegalFooter`, der Seitenleiste der Planung
(`SidebarFooter`), dem Org-Admin und der Einführungstour. Die Instanz liefert sie selbst
aus, nicht GitHub — eine Instanz ohne Internet hat ihr Handbuch trotzdem.

Erzeugt werden sie mit `docs/handbuecher/build.py` aus `wiki/`, `docs/` und den Geschwister-
Repos; Seitenzahl und Größe für die Seite schreibt derselbe Lauf nach
`frontend/src/lib/handbuecher/katalog.json`, beides gehört in einen Commit. **Begleit-App,
Tracker und EventTracker sind private Repos.** Öffentlich (`ziel=OEFFENTLICH`) geht nur,
was ohnehin öffentlich ist oder für Anwender geschrieben wurde; die vollständigen Bücher
landen in `docs/handbuch/` des jeweiligen Repos. Wer ein Kapitel aus einem privaten Repo
in ein öffentliches Buch nimmt, veröffentlicht es. Bildschirmfotos (`docs/handbuecher/bilder/`)
zeigen keine echten Namen, Adressen, Slugs oder Gerätekennungen — siehe README dort.
Test: `frontend/e2e/handbuecher.spec.ts`.

### API-Docs (Swagger/OpenAPI)

`/docs`, `/redoc` und `/openapi.json` sind in Produktion **standardmäßig deaktiviert**
(404). Eine extern erreichbare Instanz sollte sie **per API-Key** absichern statt
offen zu schalten:

- **`DOCS_API_KEY=<geheim>`** (empfohlen): Docs sind erreichbar, aber geschützt.
  Der Browser-Einstieg läuft über `/docs`, das ohne gültiges Cookie ein
  Anmeldeformular zeigt; nach erfolgreicher Eingabe merkt ein HttpOnly-Cookie
  die Freigabe. Programmatischer Zugriff via Header `X-API-Key: <geheim>`.
- **`ENABLE_DOCS=true`**: Docs offen erreichbar (ohne Key) — nur für Dev/intern.

Ein `?key=…` im Query-String wird nicht akzeptiert. Siehe `backend/app/api/docs_ui.py`
(Türsteher, Formular, Cookie) und `backend/app/config.py` (`docs_api_key`, `enable_docs`).

### MCP-Server (KI-Schnittstelle)

`/mcp` stellt Konvois, Fahrzeuge, Wegpunkte, Routen und Status als
Model-Context-Protocol-Server bereit. **Standardmäßig aus** — abgeschaltet gibt
es `/mcp`, `/register` und die Protected-Resource-Metadaten nicht. `/authorize`,
`/token`, `/revoke` und die AS-Metadaten bleiben, solange der App-Client an ist
(siehe „Begleit-App" unten); MCP-Clients kommen dort trotzdem nicht weiter.

Der Schalter sitzt im Admin-Portal unter **System → KI-Schnittstelle** und wirkt
ohne Neustart; `MCP_ENABLED` ist nur noch der Ausgangswert (Datenbank schlägt
Umgebung, `app/services/mcp_config.py`). Er *entfernt* die Routen, statt sie mit
404 zu bedecken — `app/mcp/mount.py` trennt dafür Bauen (`mount`) von Anhängen
(`aktivieren`/`deaktivieren`). `tests/test_mcp_toggle.py` prüft die Routentabelle
selbst, nicht nur den Statuscode; wer daran etwas ändert, sieht zuerst dort nach.

Die Instanz ist dabei Resource Server *und* OAuth-2.1-Authorization-Server; Zugriff
entsteht erst durch die Zustimmung eines angemeldeten Benutzers auf `/oauth/consent`
und gilt für genau eine Organisation, gedeckelt durch dessen Rolle. Kein Werkzeug
löscht Daten. Jeder schreibende Aufruf landet im Audit-Log mit Quelle `mcp`.

#### Die Richtlinie je Organisation

Über dem Instanzschalter liegt eine zweite Ebene: **jede Organisation nimmt erst
teil, wenn ihr Admin sie einschaltet** (`services/org_mcp_policy.py`, Tabelle
`organization_mcp_policies`, Portal: Org-Admin → **KI-Zugriff**). Keine Zeile heißt
aus — der Standard steht damit an *einer* Stelle (`org_mcp_policy.AUS`) und nicht in
einem `server_default`. Migration `0042` schaltet nur die Organisationen ein, an denen
schon eine aktive Verbindung hängt, mit genau deren Scopes; alles andere bleibt aus.

Zwei Achsen, die als **Und** wirken: **Bereiche** (`app/mcp/areas.py` — Konvois,
Fahrzeuge, Wegpunkte, Routen, Status) sagen *worauf*, die Scopes sagen *wie weit*.
`convoy:read` ist dabei keine Wahl, sondern Voraussetzung: ohne ihn käme ein Token
nicht an `AuthSettings.required_scopes` vorbei, also ergänzt `setzen()` ihn bei jeder
eingeschalteten Richtlinie.

Die Freigabe kennt **keine Scope-Hierarchie** — das ist der Unterschied zu
`mcp/scopes.py`. Dort sagt die Hierarchie, was ein erteiltes *Recht* einschließt; hier
geht es darum, was eine Organisation *freigeben will*, und „planen ja, Positionen
nein" muss ausdrückbar bleiben. Aus demselben Grund greift `policy.zuschneiden()` im
Consent **nach** `effective()`: davor brächte `convoy:write` ein `fleet:status` mit.

Im Adminportal listet der Reiter **MCP** alle Organisationen mit ihrem Zustand
(`GET /api/admin/mcp/organizations`, LEFT JOIN auf die Richtlinien — ein Join über
`organization_mcp_policies` ließe die Mehrheit weg, denn keine Zeile ist der Normalfall).
Die Liste ist **rein lesend**: wer die Instanz betreibt, sieht *dass* eine Organisation
teilnimmt, entscheidet aber nicht über ihre Einsatzdaten. Genau dafür gibt es die zweite
Ebene.

Durchgesetzt wird an vier Stellen, und die maßgebliche ist die dritte:
Zustimmungsbildschirm, `tools/list` (`OrgPolicyToolsMiddleware`), **jeder Aufruf**
(`McpContext.require_werkzeug`, aus `mcp_context(werkzeug=…)` heraus) und die
Resources/Abos (`require_bereich`). Die Prüfung sitzt zentral in `mcp_context`, weil 23
Prüfungen in 23 Werkzeugen genau eine sind, die jemand beim 24. vergisst; der Preis ist,
dass jedes Werkzeug seinen Namen durchreicht, und genau das hält
`tests/test_org_mcp_policy.py` per AST gegen den Quelltext — zusammen mit der Regel,
dass jedes Werkzeug einen Bereich hat oder in `GRUNDWERKZEUGE` steht.

Bei den Scopes (`app/mcp/scopes.py`) sind zwei Listen auseinanderzuhalten, die einmal
eine waren: `SCOPES_SUPPORTED` weist aus, *was es gibt* (Protected Resource Metadata),
`REQUIRED_SCOPES` ist die Schwelle des Endpunkts. Steht die volle Liste versehentlich
an der zweiten Stelle, verlangt `RequireAuthMiddleware` von jedem Token sämtliche
Scopes und weist jede lesende Verbindung ab. Erteilt wird ausgeschrieben
(`effective()`), weil dieselbe Middleware ohne Hierarchie prüft — ein Token mit nur
`convoy:write` käme sonst nicht einmal an `/mcp` vorbei.

Welche Rechte eine Verbindung bekommt, entscheidet der Mensch auf dem
Zustimmungsbildschirm, nicht der Client: er kreuzt an, was seine Rolle hergibt. Das ist
kein Komfort, sondern Voraussetzung dafür, dass ChatGPT mehr als lesen kann — es fragt
einmalig beim Verbinden und fordert nie nach. Hintergrund und offene Punkte der
ChatGPT-Anbindung: `docs/superpowers/plans/2026-09-17-chatgpt-app.md`.

Für Clients mit Oberfläche (ChatGPT Apps SDK) liegen drei Ansichten in
`app/mcp/widgets.py` samt `widgets/`. Sie sind **Zugabe, nicht Voraussetzung**: kein
Werkzeug braucht sie, und ihr Inhalt ist eine leere Vorlage — die Daten kommen erst
aus dem Werkzeugaufruf. Vier Regeln hält `tests/test_mcp_widgets.py` fest: jeder
`_meta`-Verweis zeigt auf eine Resource, die es gibt, **nichts wird von außen
nachgeladen**, die Zeichenfunktion steht im HTML **vor** dem Aufruf durch den Rahmen,
und jedes Widget bringt mit, was es aufruft. Die letzten beiden sind nachgetragen, weil
beide Fälle eingetreten sind und beide dasselbe ergeben: eine leere Fläche, deren
Ausnahme der Rahmen abfängt. Was zwei Widgets brauchen, gehört deshalb in `rahmen.html`
und kommt über `w`. Damit die Ansichten Daten bekommen, geben alle Werkzeuge
`dict[str, Any]` zurück statt `dict` — nur so leitet das SDK ein Ausgabeschema ab und
liefert `structuredContent`.

Jedes Werkzeug trägt Verhaltenszusagen (`app/mcp/annotations.py`). Sie sind
unverbindlich — Rechte entscheiden Scopes und Rolle —, aber sie können still falsch
werden: Wer ein Werkzeug von lesend auf schreibend umbaut, muss die Annotation
mitziehen. `tests/test_mcp_widgets.py` hält `read_only_hint` gegen `WRITE_TOOLS` und
verbietet `destructive_hint` an jedem Werkzeug.

Der Aussteller (`oauth_tokens.issuer_url()`) ist **eine** Zeichenkette, normalisiert über
`AnyHttpUrl` — dieselbe, die Pydantic ins Metadatendokument schreibt. Wer sie dort
„vereinfacht", baut die Lücke wieder ein, an der ChatGPT einmal abgebrochen ist: RFC 9207
verlangt den `iss`-Parameter zeichengenau gleich dem Aussteller aus der Metadata, und ein
Test, der dabei `rstrip("/")` benutzt, prüft genau das Falsche.

Der CIMD-Schalter sitzt wie der Hauptschalter im Portal (`mcp_config.is_cimd_allowed`,
Datenbank schlägt Umgebung). Die AS-Metadata wird deshalb je Anfrage fertiggestellt und
nicht beim Start — stünde die Ankündigung im vorgebauten Dokument, bliebe sie bis zum
nächsten Neustart falsch.

Code in `backend/app/mcp/` (Werkzeuge, Scopes, Montage), `backend/app/services/
oauth_provider.py` und `oauth_tokens.py`. Verwaltung im Admin-Portal unter **MCP**.
Anwenderdoku: `wiki/MCP-Server.md`.

Die ASGI-Verdrahtung in `app/mcp/mount.py` hängt an internen Details des SDK —
`mcp` ist deshalb exakt gepinnt, und `tests/test_mcp_auth.py` prüft das beobachtbare
Verhalten. Bei einem SDK-Upgrade zuerst dort nachsehen.

### Begleit-App: Anmeldung über den Browser (OAuth ohne Zustimmungsschirm)

Die App (Repo Convoyplan-Companion) meldet sich per OAuth 2.1 + PKCE über den
Browser des Systems an (RFC 8252) — ein nativer Passkey bräuchte jede Instanz-Domain
im Store-Build. Der Client steht im Code (`app/services/app_client.py`), nicht in der
Datenbank: `convoyplan-companion`, ohne Secret, genau eine Redirect-URI
`de.convoyplan.companion:/oauth`. `validate_redirect_uri` bleibt für registrierte
Clients bei HTTPS/Loopback; das Schema gilt nur hier und kommt nie aus einer Anfrage.

Vier Dinge, die man kennen muss:

- **Unabhängig von MCP.** `app/mcp/mount.py` trennt die Routen: MCP-eigene
  (`/mcp`, `/register`, Protected-Resource-Metadaten) hängen am MCP-Schalter, die des
  Authorization Servers an MCP **oder** `APP_OAUTH_ENABLED`. Deshalb prüft der
  Provider beim Einlösen selbst (`_client_zulaessig`), sonst tauschte eine
  MCP-Verbindung bei abgeschaltetem MCP an `/token` weiter. `org_slug` kommt über
  eine Hülle um `/authorize` (`_OrgAusAnfrage` → `ANGEFRAGTE_ORG`), weil das SDK
  zusätzliche Parameter verwirft.
- **Kein Zustimmungsschirm, aber auch kein stiller Code.** `/oauth/app` stellt den
  Code ohne Rückfrage nur aus, wenn die Org-Sitzung *nach* der Anfrage entstand
  (`frisch_angemeldet`: `iat` der Sitzung ≥ `iat` des Tickets — deshalb trägt
  `create_token` jetzt `iat`); sonst 409 und ein Klick. Ohne das könnte jede fremde
  Seite den Browser eines Angemeldeten auf `/authorize` schicken, und der Code ginge
  an die App, die sich das Schema genommen hat. Gelesen wird nur das Cookie der
  Organisation aus dem Ticket, nicht `get_current_person`.
- **Tokens für die REST-API.** Access-Tokens der App sind `typ="access"` mit
  `aud=<instanz>/api` (15 min). `deps._decode_token` prüft die Audience ausdrücklich
  (PyJWT dort mit `verify_aud: False`, weil Login-Tokens keine tragen): ein Token mit
  fremder `aud` gilt nicht. Refresh-Tokens 90 Tage ohne Nutzung, mit Rotation; sie
  tragen die `token_version` (Migration `0054`) — gilt seither auch für MCP: ein
  Passwortwechsel beendet die Kette beim nächsten Erneuern. Die Mitgliedschaft wird
  bei jedem Tausch neu gelesen.
- **`TokenError` nie innerhalb von `get_db_session()` werfen.** Sie ist eine
  eingefrorene Dataclass, `contextlib` scheitert am Traceback, und aus `invalid_grant`
  wird ein 500. Im Token-Pfad gilt `_token_sitzung()` mit `_TokenAbbruch`.

Die App erkennt den Weg an `convoyplan_app_client_id` in `/.well-known/oauth-authorization-server` (so liest es Convoyplan-Companion#89; zusätzlich `GET /api/version` → `app_oauth`). In den MCP-Listen und
-Zählern des Admin- und Org-Portals taucht der Client nicht auf, die Aufräumroutine
lässt seine Zeile stehen. Tests: `tests/test_app_anmeldung.py` (ganzer Weg mit MCP
aus), `tests/test_mcp_toggle.py` (Routentabelle mit und ohne App-Client),
`frontend/e2e/app-anmeldung.spec.ts`. Anwenderdoku: `wiki/Sicherheit-und-Datenschutz.md`,
„Anmeldung der Begleit-App".

### Betriebsart: selbst gehostet oder Hosting-Server

Derselbe Code läuft beim Selbsthoster und auf dem Hosting-Server; `INSTANCE_MODE`
(`selfhost`, Standard, oder `hosting`) entscheidet über **Standards**, nicht über
Funktionen (`services/betriebsart.py`; das Frontend fragt `hosting` in
`/api/status/capabilities`, es liest `INSTANCE_MODE` nicht).
Unbekannte Werte gelten als `selfhost` — die zurückhaltende Seite. Heute hängen daran:
die Agenten-Auskunft (aus bei `selfhost`, solange `AGENT_DISCOVERY` leer ist) und die
Meldungen (Weiterleiten bzw. Annehmen, siehe dort) und die Module neuer
Organisationen (frei bzw. gesperrt, siehe „Module je Organisation"). Eine zweite Codebasis für
Selbsthoster ist ausdrücklich nicht gewollt: doppelte Tests, auseinanderlaufende
Migrationen. **Der Hosting-Server braucht `INSTANCE_MODE=hosting` in seiner `.env`**,
sonst fehlen dort Agenten-Auskunft und Annahme, und neue Organisationen bekommen
alle Module. Abgleich der Leitstellen zwischen
Instanzen: siehe „Leitstellen zwischen Instanzen" oben.

**Hosting nur mit Lizenz** (seit 2026-12): `INSTANCE_MODE=hosting` ist der Wunsch, die
Erlaubnis kommt aus einer Lizenz v3 mit dem Modul `hosting` (Lizenzserver,
`ausstellen.MODULE`, nur gebunden ausstellbar), gebunden an `instance_id` **und**
`instance_pub` — die Regel prüft die Bindung selbst (`erlaubnis_aus_lizenz`), weil
`_validate_v3` sie nach dem Ablauf und bei leeren Werten überspringt. Ablauf nimmt die
Erlaubnis nicht (sonst stünden Katalog und Datenstände aller Kundeninstanzen still),
Widerruf, gesperrter Aussteller und fremde Bindung schon. `aktuell()` bleibt synchron:
die Erlaubnis liegt im Speicher und wird beim Start (`_lifespan`), nach jeder
Lizenzänderung (überall, wo `reset_license_cache()` steht — wer eine weitere Stelle baut,
ruft `betriebsart.aktualisieren(db)` mit) und alle fünf Minuten (`erlaubnis_loop`) gesetzt.
Ohne Erlaubnis meldet das Portal den Grund (`hosting_hinweis` in `/api/admin/funktionen`).
Unter AGPL ein Zaun für Ehrliche; den Datenbestand schützt die Signatur der Datenstände.
Tests erlauben Hosting per Autouse-Fixture (`hosting_erlaubt` in `conftest.py`);
`tests/test_hosting_nur_mit_lizenz.py` prüft die Regel selbst.

### Auskunft für Agenten (llms.txt, Well-Known, Markdown)

Jede Instanz liefert unter ihrer eigenen Domain aus, was sie ist und wie man sie
programmatisch anspricht: `/llms.txt`, `/agents.md`, `/auth.md`, `/api.md`,
`/openapi.json`, `/sitemap.xml`, `/robots.txt`, die Well-Known-Dokumente
(`agent-card.json`, `agent-skills/index.json`, `ard.json`, `mcp/server-card.json`,
`api-catalog`), `/ask` (NLWeb) und die Seiten `/about`, `/pricing`, `/developers`,
`/docs`, `/contact`, `/privacy`, `/terms`.

Dazu `/.well-known/openai-apps-challenge`, sobald `OPENAI_APPS_CHALLENGE` gesetzt ist —
der Nachweis der Domain für eine ChatGPT-App-Einreichung. Ohne Eintrag gibt es den Pfad
nicht; Hintergrund in `docs/superpowers/plans/2026-09-17-chatgpt-app-einreichung.md`.

Alles davon **liegt im Frontend**, nicht im Backend: Caddy reicht nur `/api/*`, `/mcp`,
`/.well-known/oauth-*` und die OAuth-Endpunkte ans Backend durch, der Rest geht ans
Frontend. Verteilt wird in `frontend/src/lib/server/agent/dispatch.ts`, aufgerufen aus
`hooks.server.ts` — eine Tabelle statt je einer SvelteKit-Route, weil der
Dateisystem-Router ein Verzeichnis mit führendem Punkt (`.well-known`) übergeht.

Die Texte stehen in `lib/server/agent/documents.ts`, die Produktfakten in
`lib/agent/facts.ts`, der Seitenkatalog in `lib/agent/pages.ts`. **HTML und Markdown
entstehen aus derselben Quelle** (`render.ts` rendert dasselbe Dokument, das unter
`/<seite>.md` ausgeliefert wird) — wer eine Seite ändert, ändert beide Fassungen.

Die Startseite ist die Ausnahme von `render.ts`: sie trägt die Anmeldekarte und bleibt
deshalb eine Svelte-Seite (`routes/+page.svelte`). Deckungsgleich mit `/index.md` bleibt
sie über die Fakten statt über den Renderer — Titel aus `PAGES`, Untertitel und
Fließtext aus `PRODUCT`, Kacheln aus `FEATURES`. Dieselbe `FEATURES`-Liste füllt die
`featureList` im JSON-LD und die Aufzählung in `indexMd()`; Produktprosa gehört deshalb
nach `facts.ts` und nicht ins Markup.

Zwei Regeln, die den Aufwand erklären:

- **Nichts ankündigen, was es auf dieser Instanz nicht gibt.** Die Dokumente werden je
  Anfrage aus `GET /api/status/capabilities` gebaut (Domain, MCP an/aus, Demo an/aus).
  Ein `server-card.json`, das auf einen abgeschalteten `/mcp` zeigt, wäre schlechter als
  keines.
- **Nicht nach User-Agent unterscheiden.** Markdown gibt es über `Accept: text/markdown`,
  über `.md` und über `?mode=agent` — nicht, weil ein Crawler sich als Crawler zu
  erkennen gibt. Das wäre Cloaking.

Abschaltbar über `AGENT_DISCOVERY=false`; ohne Angabe an bei `INSTANCE_MODE=hosting`,
aus bei `selfhost`. Abgeschaltet existieren diese Pfade nicht. Anwenderdoku: `wiki/Agenten-Auskunft.md`.

`/openapi.json` ist bewusst **nicht** die vollständige Beschreibung — die bleibt hinter
`DOCS_API_KEY`. Das Frontend reicht `/api/public/openapi.json` durch; das Backend baut
dort eine kuratierte Teilmenge aus der laufenden App
(`backend/app/api/routes/public_meta.py`). Die Liste der öffentlichen Operationen steht
ausdrücklich in `PUBLIC_OPERATIONS`, mit **eigenen** Beschreibungen statt der Docstrings:
Docstrings erklären hier Entscheidungen, und die gehören nicht in ein offenes Dokument.
`tests/test_public_openapi.py` prüft die Liste in beide Richtungen — jeder Eintrag
existiert, und keiner hängt an einem Guard. Wer dort etwas ändert, sieht zuerst in diesem
Test nach.

### Meldungen aus der Anwendung (Fehler und Wünsche)

Der Melde-Knopf sitzt in der Planungsansicht (Seitenleiste, neben *Hilfe*) und
im Org-Admin. Der Dialog hängt **einmal** im Org-Layout
(`routes/o/[slug]/+layout.svelte`) und wird über `stores/feedback.ts` geöffnet —
ein Store und keine Prop-Kette, weil Auslöser und Dialog nicht beieinander
stehen.

Das Bildschirmfoto entsteht im Browser (`lib/screenshot.ts`) über
`getDisplayMedia`, Einfügen oder Dateiauswahl und geht als **Data-URL im
JSON-Körper** mit, nicht als zweiter Multipart-Aufruf: sonst stünde die Meldung
zwischen beiden Aufrufen ohne ihr Bild da, und zwar genau dann, wenn das Netz
wackelt. Kein `html2canvas` — ein Nachzeichner malt das DOM nach, und bei Karte,
Schriften und überlagerten Ebenen kommt dabei etwas anderes heraus als auf dem
Schirm stand.

Erkannt wird das Format an den **Magic Bytes** (`services/feedback.py`), nicht
am angegebenen Typ, und SVG ist ausgeschlossen — ein Bildschirmfoto ist nie
eines, und es ist das einzige Bildformat, das Skript trägt. Abgelegt wird unter
`/uploads/feedback/`, ausgeliefert nur über
`GET /api/admin/feedback/{id}/screenshot`: ein ratbarer Pfad unter `/uploads/`
wäre für die ganze Instanz lesbar, und auf einem Bild aus dem Einsatz stehen
Einsatzdaten.

Melden und Sichten liegen in **einer** Datei (`api/routes/feedback.py`, zwei
Router). Die Herkunft einer Meldung kommt aus der Sitzung, nie aus dem Körper;
`melder()` probiert dafür erst `get_org_context` und fällt auf
`get_current_person` zurück, weil der Dialog auch außerhalb einer Organisation
aufgeht. `/api/feedback` steht in `_EXEMPT_PREFIXES` des Lizenzwächters — der
Demo-Modus ist der Zustand, in dem am ehesten jemand melden will.

**Die Begleit-App meldet ohne Konto** über `POST /api/track/{slug}/feedback`
(`link_router`, dieselbe Ablage `_annehmen`). Ausweis ist der Freigabelink, die
Organisation kommt aus ihm; der Slug steht nirgends in der Meldung, er ist ein
Zugangsmittel und die Meldung geht an den Hersteller weiter. Die App vergibt `id`
und schickt sie bei einem neuen Versuch wieder mit (200 statt 201). Sie erkennt eine
zu alte Instanz am FastAPI-Standardsatz „Not Found": Der 404 für einen unbekannten
Link muss deshalb anders lauten.

Zwei Einschätzungen, die getrennt bleiben: `severity` gehört dem Melder und wird
nicht angefasst, `priority` dem Betreiber. In einem Feld verlöre man die erste
beim ersten Triage-Klick, und genau die sagt, wie schlimm es sich *im Einsatz*
angefühlt hat.

**Selbst gehostet geht jede Meldung auch an den Hersteller**
(`services/feedback_weiterleitung.py`): Programmfehler behebt, wer den Code pflegt.
Erst gespeichert (`weiterleitung="offen"`), dann zugestellt — sofort und per Schleife
alle zehn Minuten, nach 14 Tagen aufgegeben; Meldungen von vor `0061` bleiben `NULL`
und werden nie nachgeschickt, ihre Melder lasen „nur der Betreiber". Angenommen wird
nur auf dem Hosting-Server (`POST /api/feedback/eingang`, Vertrag `FeedbackEingang`
mit `extra="forbid"`, wiederholbar über `herkunft_instanz`+`herkunft_id`). Der Dialog
fragt `GET /api/feedback/empfaenger` und nennt den Hersteller, solange er es nicht
besser weiß. Wer an der Nutzlast etwas ändert, zieht den Ausklapper mit.

**Der Melder erfährt, was aus seiner Meldung wird** (`services/melder_benachrichtigung.py`,
Migration `0082`): Nur der Hosting-Server mailt, auch für weitergeleitete Meldungen. Gemailt
wird bei `MELDEN_BEI` (geplant, in_arbeit, erledigt, abgelehnt, duplikat) und bei der
**Antwort an den Melder** (`antwort`) — einem eigenen Feld, weil `admin_note` und `priority`
nie hinausgehen. `update_feedback` **merkt nur vor** (`vormerken`, `WARTEZEIT` 5 min);
`benachrichtigung_loop` sendet, was `zu_melden` **je Bestandteil** neu findet (Status aus
`MELDEN_BEI` oder Antwort, gegen `benachrichtigt_stand`) — Umklicken ergibt eine Mail, „zurück
auf gesichtet" nach einer Antwort keine. Versand über `email.send_feedback_status_email` →
`_send_html_email` (Sperrliste, Kopfzeile), vorher `einzelne_adresse` (der Eingang ist offen,
`reporter_email` ist eine Behauptung — eine Liste darin wären mehrere Empfänger) und
`email_plausibel.zustellbar`; Demo-Meldungen bekommen nichts. **Keine Zeilensperre über SMTP**:
beanspruchen (`ANSPRUCH`, `SKIP LOCKED`) und festschreiben, dann senden, dann das Ergebnis je
Mail festschreiben — sonst blockiert ein hängender Mailserver das Portal, und ein Neustart
mitten im Stapel schickt doppelt. Gesperrt/unzustellbar wird nicht wiederholt — ebenso ein
Empfänger, den der Mailserver mit 5xx ablehnt (`_dauerhaft_abgelehnt`; 4xx, Anmeldung, Verbindung
bleiben Fehler) —, SMTP-Fehler bis
`FRIST` ab `benachrichtigung_vorgemerkt_at` — der **ersten** offenen Vormerkung; ein
weiteres Speichern während einer Störung verlängert sie nicht, erst nach dem Aufgeben beginnt sie neu. Die Wahl des
Melders (`benachrichtigen`) kommt aus dem Dialog und reist in der Weiterleitung mit; fehlt sie
(alte Instanz), gilt `True`. Das Kästchen zeigt der Dialog nur, wenn
`GET /api/feedback/empfaenger` `benachrichtigt` meldet und die Sitzung keine Demo ist. Der Wortlaut ist die
Vorlage `feedback_status` im Editor (Reiter Meldungen, nur `hosting`); ihre Bausteine (`gruss`, `titel`,
`status_block`, `antwort_block` …) sind fertiges, escaptes HTML, der Betreff wird auf eine Zeile gezogen —
was der Melder schreibt, kommt so durch jede Vorlage unverändert als Text an. Im Standard kein Link. Tests:
`tests/test_melder_benachrichtigen.py`, `frontend/e2e/feedback-antwort-im-admin.spec.ts`.

**Abgeschlossene Meldungen gehen nach `RETENTION_FEEDBACK_DAYS`** (365, ab `handled_at`, 0 = nie) samt Bild
(`services/feedback_aufbewahrung.py`). Die Schleife läuft im **Backend**: Der `retention`-Container hat
`/uploads` nicht, dort bliebe das Bild liegen. Offene gehen nie von selbst. Die Datenschutzerklärung auf
convoyplan.de (Ziffer 9) nennt die zwölf Monate — wer die Vorgabe ändert, zieht sie mit. Tests:
`tests/test_feedback_aufbewahrung.py`.

`frontend/e2e/feedback-melden.spec.ts` hält die Zusage fest, die man der
Oberfläche nicht ansieht: der abgeschickte Aufruf enthält die Felder, die der
Ausklapper „Was mitgeschickt wird" nennt — und kein Feld mehr. Anwenderdoku:
`wiki/Meldungen.md`.

### E-Mail-Adressen: geprüft, bevor eine Mail bouncet

Die Nachfrage-Mail nach einer Demo ging an Adressen mit Tippfehlern, Platzhaltern und
Domains ohne Mailserver; jede kam als Bounce ins Absenderpostfach. `services/email_plausibel.py`
weist beim Demo-Start ab, was sicher nicht ankommt (Beispiel-/Wegwerfdomains, `noreply@`,
kein MX und keine A/AAAA, Null-MX), **vor** der IP-Karenzzeit — ein Tippfehler kostet nicht
die Demo des Tages. Ein vermuteter Tippfehler bei großen Anbietern ist nur eine Vermutung:
die 422 (`reason: "email"`) trägt `vorschlag`, „Nein, stimmt so" schickt `email_bestaetigt`.
Eine DNS-Störung lässt die Adresse durch. `send_due_demo_followups` prüft vor jedem Versand
erneut (`zustellbar`, ohne Tippfehler-Vermutung) und legt Unzustellbares sofort still. Ob das
Postfach existiert, prüft niemand — `RCPT TO` am fremden Server bringt einen auf Sperrlisten.
Dieselbe Prüfung gilt, wo ein Konto entsteht (`pruefen_oder_abweisen`: Superadmin
`POST /api/admin/users`, Org-Einladung `…/members/invite`, `POST /api/auth/register`); die
Ersteinrichtung bleibt außen vor, sie läuft womöglich ohne DNS nach außen. Wer einen weiteren
Weg zum Anlegen baut, ruft sie dort mit. Im Frontend zeigt `$lib/email-pruefung/EmailHinweis.svelte`
den Befund am Feld, nicht in der Fehlerleiste; eine 422 ohne Begründung (FastAPIs Feldprüfung,
`max@gmx`) heißt dort „keine vollständige Adresse". Die Demo-Absage unterscheidet Eingabe,
Server und Verbindung und bietet „Erneut versuchen", außer bei Karenzzeit und abgeschalteter Demo.
In Tests aus (`conftest.py`, `EMAIL_PLAUSIBILITY_CHECK`). Tests: `tests/test_email_plausibel.py`,
`frontend/e2e/demo-einstieg.spec.ts`, `frontend/e2e/email-pruefung-beim-anlegen.spec.ts`.

**Rückläufer per IMAP** (`services/bounces.py`, Tabelle `email_sperren`, Migration `0077`): Was
die Plausibilität nicht sieht (falsches Postfach bei einem echten Anbieter), sagt nur der
Rückläufer. Der Retention-Durchgang liest das Absenderpostfach **vor** der Demo-Nachfrage, „Jetzt
abrufen" im Admin-Portal ebenso. Vier Regeln: **nur lesen** (`EXAMINE`, `BODY.PEEK`, Stand über
UIDVALIDITY und letzte UID in `system_settings`; das Postfach gehört oft einem Menschen), **nur
RFC 3464 mit `failed` und 5.x.x** (Delayed/4.x sperrt nicht), **nur zu eigenen Mails**
(`_send_html_email` setzt `X-ConvoyPlan-Ref` = HMAC über den Empfänger aus `JWT_SECRET`; ohne
passende Kopfzeile im Originalkopf zählt nichts — sonst sperrte eine von Hand geschriebene Mail
oder ein gefälschter Rückläufer), **Fehler sind kein Ausfall** (`imap.letzter_fehler`, sichtbar im
Portal). Jeder Versand fragt `bounces.ist_gesperrt` und wirft `AdresseGesperrt`; wer sie fängt,
fängt sie **vor** `ValueError` (Admin: 409 mit Grund). Wer einen Versandweg an `_send_html_email`
vorbei baut, verliert Sperre und Kopfzeile. IMAP-Passwort verschlüsselt (`services/crypto.py`),
leer = behalten bzw. SMTP-Zugang; ein anderer Host, Benutzer oder Ordner setzt den Stand zurück.
Verfall nach `RETENTION_EMAIL_SPERREN_DAYS`. **Altbestand** (`auswerten_altbestand`,
`POST …/settings/imap/altbestand[/sperren]`): Rückläufer zu Mails von vor der Kopfzeile sperren nur
von Hand, nach Vorschau, und statt der Kopfzeile unter drei Bedingungen — Originalkopf **ohne**
Kopfzeile (eine unpassende sperrt nie), `From` = `smtp.from_email`, Adresse im `To` des Originals
**und** bekannt (`users`/`demo_leads`, `bekannte_adressen`). Das Sperren liest das Postfach neu und
nimmt nur die Schnittmenge mit der Auswahl — der Client entscheidet nichts —, den Stand des
stündlichen Abrufs fasst es nicht an. Wer eine weitere Quelle bekannter Adressen hat, trägt sie in
`bekannte_adressen` ein. Tests: `tests/test_bounces.py` (Postfix-Rückläufer,
gestelltes IMAP, Datenbank, App), `tests/test_ruecklaeufer_altbestand.py`,
`frontend/e2e/ruecklaeufer-im-admin.spec.ts`. Anwenderdoku:
`wiki/E-Mail-Versand.md`.

### Lizenz: Schlüssel je Instanz, Plan je Organisation

Verkauft wird Betrieb, Wartung und Support, nicht Funktionen — ein Schlüssel
schaltet den Demo-Modus ab und sonst nichts frei. Unter AGPL wäre jede
Funktionssperre ohnehin nur ein Zaun für Ehrliche. Zwei Ebenen, die man nicht
vermischen darf:

- **Der Schlüssel** (`services/license.py`, Payload v2 aus dem Lizenzmanager)
  gilt für die Instanz und trägt `max_orgs`. Die Grenze greift **nur beim
  Anlegen** einer Organisation (`services/org_kontingent.py`, an allen drei
  Stellen: Admin, `POST /api/organizations/`, Ersteinrichtung), nie beim
  Betrieb. Schlüssel ohne `v` sind unbegrenzt — „ausgestellte Schlüssel bleiben
  gültig" heißt: mit dem, was sie erlaubt haben. Nach `contract_until` gilt fürs
  Anlegen wieder eine Organisation, lizenziert bleibt die Instanz.
- **Der Plan** (`services/org_plan.py`, Tabelle `organization_plans`, Migration
  `0051`) gilt für eine Organisation auf einer gemeinsamen Hosting-Instanz und
  wird vom Superadmin gesetzt — signiert werden muss nichts, die Instanz gehört
  dem, der ihn setzt. Keine Zeile = keine Grenzen; das ist der Normalfall.

Gezählt werden Fahrzeuge, Planer (Rollen *admin*/*planer*) und Tracker mit
`aktiv=true` — ein gesperrtes Gerät bekommt 401 und belegt nichts. Tracker begrenzt
kein Katalogpaket (`max_tracker=None`), und `max_trackers` ist NULL für jeden Plan
von vor `0062`: ein Update darf keiner Organisation eine Überschreitung melden.

Die Grenzen eines Plans sind **weich**, und das ist Absicht: eine Absage beim
Anlegen des 26. Fahrzeugs träfe den Moment, in dem jemand während einer Lage
nachträgt. Gemeldet wird nur (`GET /api/org/plan`, Hinweis im Org-Layout,
Übersicht im Adminportal). Hart ist allein der **Ablauf**: nach `valid_until`
14 Tage Kulanz, danach nur lesend — durchgesetzt in `api/deps.get_org_context`
(schreibende Methoden) und in `mcp/context.mcp_context` (`WRITE_TOOLS`). Wer
einen dritten Weg zum Schreiben in eine Organisation baut, zieht die Sperre
dort mit.

Gespeichert werden die geltenden Werte, nicht nur der Paketname: ein Angebot
weicht vom Katalog ab, und eine Änderung an `KATALOG` darf bestehende Verträge
nicht umschreiben. **Preise gehören nirgends ins Repo** — weder hierher noch ins
Wiki; sie stehen nur im Angebot.

Den **Ablauf des Schlüssels** kündigt die Instanz selbst an
(`services/lizenz_ablauf.py`): Mail an die Superadmins 30 und 7 Tage vorher und
beim Ablauf, je Stufe einmal (Merker `license.expiry_notified` =
`<ablaufdatum>:<stufe>`, ein neuer Schlüssel fängt also von vorn an), dazu
`LizenzAblaufHinweis.svelte` für Superadmins. Die Grenze von 30 Tagen steht nur
im Backend (`WARN_TAGE`, `expiry_warning` im Status) — das Frontend rechnet
nicht selbst. Tests: `tests/test_lizenz_ablauf_warnung.py`,
`frontend/e2e/lizenz-ablauf-hinweis.spec.ts`.

Tests: `tests/test_lizenz_organisationsgrenze.py`, `tests/test_org_plan_grenzen.py`
(Rechenregeln ohne Datenbank, danach durch die App und über MCP),
`frontend/e2e/org-plan-hinweis.spec.ts` (wer den Hinweis sieht). Anwenderdoku:
`wiki/Lizenz-und-Demo-Modus.md`.

### Betreiberfunktionen nach Betriebsart: was eine eigene Instanz nicht zeigt

`services/saas_funktionen.py` ist die eine Stelle (Plan Phase 5, intern im Repo
ConvoyPlan-Lizenzserver, `docs/architektur/2026-12-02-saas-und-onprem-trennen.md`):

- **Pläne nur bei `hosting`.** `org_plans.admin_router` hängt an `nur_plaene` (sonst 404), und
  `org_plan.fuer_org` gibt selbst gehostet `None` — ein Plan aus einer eingespielten Sicherung
  sperrt dort niemanden, die API, die ihn ändern könnte, gibt es dort nicht.
- **Module und Kartengebiet je Organisation** bei `hosting` **oder ab der zweiten
  Organisation** (Demo zählt nicht; `nur_verwaltung_je_org` an beiden Admin-Routern). Mehr als
  eine gibt es selbst gehostet nur mit Lizenz (`max_orgs`) — das ist die Kopplung an die Lizenz,
  ohne zweite Funktionssperre im Code. Die Regeln (`org_module`, `kartengebiet`) bleiben
  unverändert; bei einer Organisation gilt ihr Standard.
- **Das Frontend fragt** (`GET /api/admin/funktionen`, `GET /api/org/funktionen`) statt Betriebsart
  oder Organisationszahl zu kennen; ohne Antwort zeigt es alles. Reiter „Pläne", Spalten
  „Module"/„Kartengebiet" im Portal, Reiter „Kartengebiet" im Org-Admin.
- **Der Demo-Modus bleibt** auch selbst gehostet (standardmäßig aus, als Schulungs-Sandbox nützlich).

Wer eine weitere Betreiberfunktion baut, entscheidet sie dort. Tests: `tests/test_saas_funktionen.py`,
`frontend/e2e/saas-funktionen.spec.ts`. Anwenderdoku: `wiki/Lizenz-und-Demo-Modus.md`,
„Was eine selbst betriebene Instanz nicht zeigt".

### Lizenzserver: Meldung, Instanzschlüssel, Lizenz v3

Gegenstelle ist das private Repo **ConvoyPlan-Lizenzserver** (`docs/PROTOKOLL.md` dort,
Plan `docs/PLAN.md`, Entscheidungen E1–E9). Wer an einem Format dreht, zieht beide Seiten;
`tests/lizenzserver_attrappe.py` baut die Gegenstelle mit echten Ed25519-Schlüsseln nach,
**ohne** deren Code — sonst prüften die Tests sich selbst.

- **Schlüsselkette** (`services/lizenz_kette.py`, rein): Wurzeln A/B stehen fest in `WURZELN`,
  nie aus Umgebung oder Datenbank. Sie zertifizieren Unterschlüssel mit Zweck (`lizenz`,
  `antwort`, `katalog`) und Laufzeit. Eingetragen seit 2026-12-04; seitdem muss jede Antwort
  des Servers signiert sein. **Wäre `WURZELN` leer**, gälte keine Lizenz v3 und keine Antwort
  als geprüft — gemeldet würde trotzdem, die Antwort bewirkte nur den Abstand. Eine Wurzel zu
  tauschen heißt: neue Fassung ausliefern, **bevor** der Server mit ihr signiert.
  `test_eingebaute_wurzeln` hält die Werte fest.
- **Lizenz v3** (`CPL3.<payload>.<sig>.<zertifikat>`) geht durch `lizenz_kette.v3_lesen`, Ablauf
  und Bindung danach durch dieselben Regeln wie v1/v2 (`license._validate_v3`). Gebunden an
  `instance_id` **und** `instance_pub`. v1/v2 bleiben unverändert beim Mac-Schlüssel.
- **Eine Stelle für „gilt die Lizenz"**: `instance.lizenz_pruefen` (Bindung, Sperrliste der
  Aussteller, Widerruf). `aktuelle_lizenz`, der Lizenzwächter, das Aktivieren und
  `update_check.current_license` gehen alle darüber. Wer einen weiteren Leser baut, auch.
- **Instanzschlüssel** (`services/instanz_identitaet.py`): Ed25519, privat verschlüsselt über
  `crypto.py` in `system_settings` (`lizenz.instanz_schluessel`). **Ein unlesbarer Wert wird nie
  überschrieben**: `laden` wirft `NichtLesbar` (`decrypt_secret` gibt einen unlesbaren Wert unverändert
  zurück, hier heißt das „kein PEM"). Bis 2026.12.11 entstand dann still ein neuer, und die gebundene
  Lizenz v3 war verloren — dabei fehlte fast immer nur die `.env` (Restart-Helper ohne `--no-deps`,
  2026-12-10). Wer `laden` aufruft, behandelt `NichtLesbar` oder nimmt `versuchen` (None): `lizenz_pruefen`
  erklärt eine v3 dann für ungültig mit `MELDUNG` (**vor** `validate_license` — ein leerer `instance_pub`
  hieße dort „Bindung überspringen"), `betriebsart` nimmt Hosting weg, `melden` scheitert ohne Nummer,
  `vorschau` ist `None`, `abholen` lässt eine ausgestellte Lizenz liegen statt sie zu verwerfen, und
  signierende Routen bekommen über den Handler in `main.py` 409 mit `HINWEIS`. Das Portal zeigt
  `instanzschluessel_nicht_lesbar` im Lizenzstatus. Ersetzt wird nur bewusst: `neu_erzeugen`
  (`POST /api/license/instanzschluessel/neu`, Bestätigung `NEU ERZEUGEN`, nur bei unlesbarem, Audit
  `license.instanzschluessel_neu`), der alte Wert bleibt unter `lizenz.instanz_schluessel_alt`, vermerkt in
  `lizenz.instanz_schluessel_neu` (`NEU_ERZEUGT`) bis „Verstanden" oder eine gebundene Lizenz
  (`hinweis_erledigen_wenn_gebunden`). Tests: `tests/test_instanzschluessel_unlesbar.py` (Abnahme mit echter
  Kette, falsche/richtige `.env`), `tests/test_instanzschluessel_neu.py`, `frontend/e2e/instanzschluessel-neu.spec.ts`.
- **Meldung** (`lizenz_meldung.py` Regeln, `lizenz_meldung_lauf.py` Ausführung): `seq` wird
  **vor** dem Senden gespeichert (sonst Klon-Verdacht beim Server), jeder Versuch verbraucht
  eine Nummer, auch die Meldedatei. Nur ein Prozess im Cluster meldet
  (`pg_try_advisory_lock`). Fehler und unsignierte Antworten sind ein Fehlversuch (1 h, 6 h,
  24 h), nie ein Ausfall; gesperrt wird nichts wegen Schweigens (E3). Demo-Organisationen gehen
  nur als Zahl hinaus, ihre Namen tippen Besucher. Ein neues Feld in der Nutzlast ist eine
  Zusage an den Betreiber: Wiki (`Lizenz-und-Demo-Modus.md`, „Meldung an den Hersteller")
  und die Negativliste in `test_meldung_enthaelt_zahlen_und_keine_personen` mitziehen.
- **Wirkung nur aus geprüfter Antwort**: Widerruf speichert den SHA-256 genau des gemeldeten
  Schlüssels (`lizenz.widerrufen_sha256`, E8) — ein neuer Schlüssel gilt sofort, `widerrufen:
  false` hebt auf. Gesperrte Aussteller (`lizenz.gesperrte_aussteller`) werden nur länger.
  `lizenz_neu` wird vor dem Speichern mit `lizenz_pruefen` geprüft. Jede Änderung leert den
  Cache des Lizenzwächters.
- **Aktivieren** (`lizenz_aktivierung.py` Regeln, `lizenz_aktivierung_lauf.py` Ausführung): Code
  einlösen (`POST /v1/aktivieren`), Lizenz abholen (`GET /v1/lizenz/<anfrage>`) beim Blick ins
  Portal (höchstens alle 5 s) und in `abholen_loop` (jede Minute, nur mit offener Anfrage, eine
  Woche lang). Der Code wird geprüft, bevor er hinausgeht (Länge, Alphabet wie beim Server), und
  nie gespeichert — nur seine letzten vier Zeichen. Gespeichert wird eine Lizenz nur nach
  `lizenz_pruefen`, auch wenn die Antwort signiert ist. Die Aktivierungsdatei geht per POST, damit
  der Code nicht in Adresse und Zugriffsprotokoll landet. Im Portal meldet
  `LizenzAktivierung.svelte` nur einen *beobachteten* Übergang nach „aktiviert“: Das Neuladen des
  Status hängt die Karte neu ein, und ein Melden beim Laden liefe im Kreis
  (`e2e/lizenz-aktivierung.spec.ts`).
- **Gleich melden, nicht in 24 h**: Aktivieren, Abholen, Speichern und Entfernen einer Lizenz
  rufen `lizenz_meldung_lauf.bald_melden()`; `meldung_loop` wartet über `_warten` und meldet
  `BALD_VERZUG_S` danach, statt erst nach dem Abstand. Sonst zeigte der Lizenzserver bis zum
  nächsten Tag „selfhost · Demo". Wer einen weiteren Weg baut, der die Lizenz ändert, ruft es mit.
- **Abschalten**: `LIZENZSERVER_URL=` leer meldet nie; `LIZENZ_MELDUNG=false` nur ohne gültige
  Lizenz (E9). Tests: conftest leert `lizenzserver_url`.

Portal: `$lib/lizenz/LizenzMeldung.svelte` unter Admin → System → Lizenz; der Ausklapper zeigt
`letzte_nutzlast` wörtlich. Tests: `tests/test_lizenz_v3.py`, `tests/test_lizenz_meldung.py`, `tests/test_lizenz_aktivierung.py`,
`frontend/e2e/lizenz-meldung.spec.ts`, `frontend/e2e/lizenz-aktivierung.spec.ts`. Anwenderdoku: `wiki/Lizenz-und-Demo-Modus.md`,
`wiki/Sicherheit-und-Datenschutz.md`.

### Module je Organisation: der Betreiber schaltet frei

Tracker, Aktionsseiten, Branding und KI-Zugriff schaltet der Superadmin je
Organisation frei (`services/org_module.py`, Tabelle `organization_modules`,
Migration `0068`, Portal: **Organisationen**, Spalte *Module*). Im Org-Admin bleibt
ein gesperrtes Modul als ausgegrauter Reiter mit 🔒 stehen und lädt nichts.
Mitglieder, Leitstellen, GPS-Freigaben und Datenexport sind keine Module.

- **Keine Zeile heißt Standard der Betriebsart** (`org_module.standard`): `selfhost`
  frei, `hosting` gesperrt; Demo-Organisationen immer frei. Gespeichert wird
  `freigegeben` als Wert, sonst ließe sich selbst gehostet nichts sperren. Die
  Migration schreibt **jeder bestehenden** Organisation jedes Modul frei — ein
  Update nimmt keinem Hosting-Kunden einen Reiter weg. Ein späteres neues Modul
  entscheidet in seiner eigenen Migration, was Bestandsorganisationen bekommen.
- **Durchgesetzt im Backend**, nicht am Reiter: `require_modul` hängt am Router des
  Moduls (403); Tracker bekommen `schweigen` (`geraete._schweigt`, neben Plansperre
  und Lizenz), `GET /api/convoys/{id}/tracker` liefert `[]`; die öffentliche
  Aktionsseite ist die übliche 404 und `positionsverlauf.aktive_konvois` lässt den
  Konvoi aus; die Updater-Zählung (`anwesenheit.aktive_tracker`) lässt seine Tracker weg; `branding.org_branding_response` fällt aufs Plattform-Branding zurück;
  `org_mcp_policy.fuer_org`/`fuer_orgs` geben `AUS`. Wer einem Modul einen weiteren
  Weg baut (neuer Router, neuer Leser), zieht die Prüfung dort mit.
- **Gelöscht wird nichts.** Geräte, Seiten, Logos und Richtlinie bleiben stehen und
  gelten nach der Freigabe wieder. Setzen leert die Zwischenspeicher der
  Aktionsseite, damit ein Entzug sofort wirkt.

Tests: `tests/test_org_module.py` (Regel ohne Datenbank, dann je Modul die
Wirkung), `frontend/e2e/org-module.spec.ts`. Anwenderdoku:
`wiki/Lizenz-und-Demo-Modus.md`, „Module je Organisation".

### Kartengebiet je Organisation: der Graph bleibt, gesperrt wird je Org

Der Graph umfasst die ganze geladene Region; **in welchen Ländern** eine
Organisation planen darf, entscheidet der Superadmin (`services/kartengebiet.py`,
Tabellen `organization_kartengebiete` und `kartengebiet_umrisse`, Migration `0079`,
Portal: **Organisationen**, Spalte *Kartengebiet*). Länder sind die Kinder eines
Kontinents im Geofabrik-Index ohne Zusammenfassungen wie `europe/dach` (erkannt an
den ISO-Codes); freischaltbar ist, was zu ≥ 15 % in der Region liegt.

- **Keine Zeile heißt Standard der Betriebsart**: `hosting` Deutschland, `selfhost`
  die ganze Region, Demo immer die ganze Region. `laender` NULL in einer Zeile ist
  ausdrücklich „ganze Region". Anders als bei den Modulen schreibt die Migration für
  Bestandsorganisationen **nichts** — so entschieden: auch sie sind auf dem
  Hosting-Server nach dem Update auf Deutschland beschränkt.
- **Streng, Punkte und Strecke.** `kartengebiet_routes.durchsetzen` prüft in
  `calculate_route` Start, Ziel und Wegpunkte (422 mit Namen) und gibt das Gebiet
  weiter; `routing._payload` hängt es als `areas` ins Custom Model, ein Feature je
  Polygon (MultiPolygon nimmt nicht jede GraphHopper-Fassung), und setzt außerhalb
  aller `multiply_by: 0` (hebt nur an, verträgt sich mit LM). Gegen einen echten
  GraphHopper ist das nur im Betrieb geprüft, nicht in der CI. Setzen
  von Start/Ziel/Wegpunkt (`convoys._gebiet_pruefen`, auch über MCP) prüft ebenfalls,
  aber **nicht streng**: ist das Gebiet nicht bestimmbar, lässt es durch, die
  Berechnung antwortet dann 503. Wer einen weiteren Weg baut, der Punkte setzt oder
  routet, zieht die Prüfung mit.
- **Umrisse liegen in der Datenbank**, vereinfacht (`SPEICHER_TOLERANZ`). Geprüft
  wird gegen das um `PRUEF_PUFFER` geweitete Gebiet, die Routingfläche ist um
  `ROUTING_PUFFER` geweitet — größer, sonst bestünde ein Punkt die Prüfung und
  GraphHopper fände ihn trotzdem außerhalb. Fehlt ein Umriss, wird er aus dem Index
  nachgeladen (eigene Sitzung, der Aufrufer ist mitten in einer Anfrage).
- **Adresssuche** (`/api/geocode/search`): mit `org_id` im Token fallen Treffer
  außerhalb heraus (`kartengebiet.treffer_filtern`), beim Anbieter wird dafür das
  Doppelte angefragt (bis 10), und `ausgeblendet`/`kartengebiet` gehen mit hinaus —
  `LocationSearch.svelte` nennt sie, statt „keine Treffer" zu zeigen. Nicht
  bestimmbar: ungefiltert. Eine eingegebene Koordinate ist selbst der Treffer (`geocoding.koordinate_lesen`,
  `provider: koordinate`), ohne Anbieter und HERE-Budget, aber mit Gebietsfilter; ihr `label` ist leer, sonst stünde
  sie als öffentlicher Zielname auf der Aktionsseite. Test: `tests/test_koordinaten_in_der_suche.py`.
- **Leitstellen** (`GET /api/org/leitstellen/` und `/geojson`): zusätzlich zu
  `anpassung.sichtbar` `kartengebiet.leitstellen_filter` — eigene und solche ohne Gebiet
  immer, globale ab `LEITSTELLE_MIN_ANTEIL` (20 %) ihrer Fläche im Gebiet (eine bloße
  Berührung zeigte wegen des Geofabrik-Puffers den Nachbarn jenseits der Grenze). Nicht
  bestimmbar: ungefiltert. Der Kanalwechsel braucht den Filter nicht, die Route bleibt im
  Gebiet.
- **Org-Admin**, Reiter *Kartengebiet*: nur Anzeige aus `GET /api/org/kartengebiet`
  (Länder, Standard oder Festlegung), kein Schreibweg.
- **Nur die Planungskarte** maskiert das Gebiet (`loadPlanungsUmriss` in
  `$lib/map/region.ts`); Tracking, Fahrer- und Share-Link bleiben beim Regionsumriss,
  Positionen werden nie gesperrt. Kein Export (`NICHT_EXPORTIERT`, Entscheidung des
  Betreibers wie die Module).

Tests: `tests/test_kartengebiet.py` (Regel, Länderliste, Geometrie, Payload, dann durch
die App), `frontend/e2e/kartengebiet.spec.ts`. Anwenderdoku:
`wiki/Lizenz-und-Demo-Modus.md`, „Kartengebiet je Organisation".

### Passkeys: Domain, einmalige Challenge, kein TOTP danach

Anmelden geht auch per WebAuthn. Die Regeln stehen in `app/services/passkey.py`,
die Verdrahtung in `api/routes/passkeys.py`, die Browserseite in
`frontend/src/lib/passkey.ts` (base64url ↔ ArrayBuffer, sonst nichts) und
`lib/components/PasskeyVerwaltung.svelte`. Drei Dinge, die man kennen muss:

- **Relying Party ist `APP_BASE_URL`** — Hostname als RP-ID, die Adresse selbst
  als einziger Ursprung. Bewusst keine eigene Einstellung: eine zweite, die von
  der ersten abweichen kann, ergäbe nur Passkeys, die nirgends passen. Ein
  Domainwechsel macht bestehende Passkeys ungültig; das ist WebAuthn.
- **Eine Challenge gilt einmal** und liegt im Speicher (wie `rate_limit` und
  `tracking_manager`), gedeckelt durch `MAX_OFFENE`, weil die Login-Optionen
  öffentlich sind. Ein Token, das die Challenge signiert mit sich trägt, wäre
  zustandslos, aber bis zum Ablauf beliebig oft einlösbar.
- **Benutzerverifikation ist Pflicht, deshalb folgt kein TOTP.** Wer
  `require_user_verification` lockert, macht aus dem Passkey einen reinen
  Besitzfaktor, und der Login übersprünge MFA trotzdem. Einrichten verlangt das
  Passwort erneut — ein Passkey überlebt Passwortwechsel und -reset.

**Autofill** (`starteAutofill` in `$lib/passkey.ts`) hält auf den Anmeldeseiten eine
stille Anfrage (`mediation: 'conditional'`) offen. Wer dort etwas ändert, hält drei
Dinge fest, die `e2e/passkey-autofill.spec.ts` prüft: der Knopf beendet sie, **bevor**
er seine eigene stellt (zwei offene lehnt der Browser ab); sie wird nach
`AUTOFILL_ERNEUERN_MS` mit frischer Challenge neu gestellt, weil der Server eine nach
fünf Minuten verwirft; und eine sofortige Ablehnung durch den Browser beendet sie,
statt im Kreis Challenges abzurufen. Im Test mit echtem virtuellem Authenticator ist
Autofill für den Knopf-Weg abgeschaltet — das Gerät beantwortet die stille Anfrage
sonst selbst, und wer schneller ist, entscheidet über Grün oder Rot.

Die Anmeldepfade liegen unter `/api/auth/login/passkey…`, weil der Lizenzwächter
genau `/api/auth/login` durchlässt. Wer sie verlegt, zieht `_EXEMPT_PREFIXES`
mit, sonst gibt es im Demo-Modus keine Passkey-Anmeldung.

Tests: `tests/test_passkey_anmeldung.py` mit einem Software-Authenticator (echte
P-256-Signaturen, die Bibliothek wird **nicht** gemockt) und
`frontend/e2e/passkey-anmeldung.spec.ts` mit Chromiums virtuellem Authenticator —
dort prüft der Test die Signatur über die angekommenen Bytes, weil ein Fehler in
der base64url-Umwandlung sonst nur als „Anmeldung fehlgeschlagen" sichtbar wäre.
Anwenderdoku: `wiki/Sicherheit-und-Datenschutz.md`, „Passkeys".

**Hinweis auf den zweiten Faktor** (Spec `docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md`):
Konten ohne TOTP und ohne Passkey bekommen nach dem Login den Dialog „Konto absichern“
(`ZweiterFaktorDialog.svelte`, eingehängt im Org-Layout und im Admin-Portal). Die Regel steht rein in
`services/zweiter_faktor.py`, `/api/auth/me` liefert `zweiter_faktor { vorhanden, totp, passkeys, hinweis_faellig }`,
`POST /api/auth/zweiter-faktor/spaeter` stellt sieben Tage zurück (`users.zweiter_faktor_hinweis_bis`, Migration
`0089`, am Konto, also geräteübergreifend). Drei Regeln: **nur „Später erinnern“ schreibt** — ✕ und Escape
schließen nur für die Seite; **nur wo `saison/store.erlaubt()` gilt** (Planung, Org-Admin, Admin), nie im
Einsatz; **fehlt das Feld** (älterer Server, Mocks), erscheint nichts. Demo-Konten nie; `spaeter` hängt an
`get_current_user`, nicht an `get_org_context` (gilt auch bei abgelaufenem Plan). Die TOTP-Einrichtung ist dafür
eine Komponente geworden (`TotpEinrichtung.svelte`, `nurEinrichten` im Dialog), genutzt auch von Planung und Admin.
Stufe 2, eine Pflicht je Organisation, wird dieser Dialog ohne „Später“ plus eine Sperre im Backend. Tests:
`tests/test_zweiter_faktor_hinweis.py`, `frontend/e2e/zweiter-faktor-hinweis.spec.ts`,
`frontend/e2e/totp-einrichtung.spec.ts`. Anwenderdoku: `wiki/Sicherheit-und-Datenschutz.md`,
„Hinweis auf den zweiten Faktor“.

## Test-Konventionen

Was in `.github/workflows/ci.yml` blockierend läuft, ist die verbindliche Liste:

- **Backend** — `ruff check app/` und `pytest tests/` (`backend/`). Tests sind
  `async` (`asyncio_mode = "auto"`), sprechen die App über
  `AsyncClient(transport=ASGITransport(app=app))` an und brauchen eine
  PostGIS-Datenbank (`DATABASE_URL`). Autouse-Fixtures in `tests/conftest.py`
  schalten Rate-Limiting, HIBP-Abfrage und Update-Check ab; ein Test, der genau
  das prüft, aktiviert es selbst wieder.
- **Frontend** — `npm run check` (svelte-check) und `npm run test:e2e`
  (Playwright, Job `Frontend – E2E (Playwright)`) in `frontend/`. Die Tests
  liegen in `frontend/e2e/` und starten sich ihre Server selbst: den **gebauten**
  Stand der App (`build` + `preview`, nicht `vite dev` — der übersetzt beim ersten
  Zugriff und lässt parallele Tests in den Zeitablauf laufen) und eine schlanke
  Komponentenhülle (`e2e/harness/`) für alles, was in der App hinter der Anmeldung
  sitzt. Ein Backend braucht es nicht: `mockTrack` beantwortet die Tracking-API,
  die Hülle stubbt `$lib/api`, und `blockExternal` bricht alles ab, was nicht von
  der Testinstanz kommt — ohne das hängen die Tests ohne Netz an den Kartenkacheln.
  Die Hülle ist **kein** Teil des Produktionsbaus; eine Testroute unter `src/routes/`
  wäre eine, die mit ausgeliefert wird. Ihre Vite-Konfiguration spiegelt den
  `<style>`-Block aus `src/app.html` in die Seite und setzt `__APP_VERSION__` —
  ein Test, der Geometrie misst, misst sonst gegen Farben und Schriftgrößen, die
  es in der App gar nicht gibt. Der Job läuft im **Playwright-Image**
  (`mcr.microsoft.com/playwright:v1.66.1-noble`), weil `npx playwright install` auf
  dem Runner nach dem Download beim Entpacken stehenblieb — ohne Ausgabe, ohne
  Abbruch. Dessen Marke muss zur Fassung von `@playwright/test` passen: Wer die
  Abhängigkeit hebt, hebt die Marke in `ci.yml` mit.

  **Lokal** braucht es den Browser einmalig: `npx playwright install chromium`
  in `frontend/`. Bleibt der Befehl nach dem Download ohne Ausgabe stehen, liegt
  es an der Node-Fassung — dann entweder eine ältere nehmen oder die Suite im
  selben Image fahren wie die CI:
  `docker run --rm -v "$PWD":/w -w /w/frontend mcr.microsoft.com/playwright:v1.66.1-noble
  sh -c 'npm ci && npm run test:e2e'`.
- **Shell** — die Suiten unter `docker/updater/tests/` und für den
  GraphHopper-Entrypoint; sie tragen den Regionswechsel und laufen im Job
  `Shell – Updater und Entrypoint`. Derselbe Job fährt auch die Suiten
  unter `.github/`, die **Shell in einer YAML-Datei** prüfen: die Entscheidung
  in `.github/actions/build-or-reuse/`, den Nachweisschritt des Region-Jobs,
  die Versionsnummer des automatischen Releases und den Tag-Commit eines Releases
  (`.github/workflows/tests/`). Beide **schneiden ihr Original aus der
  YAML-Datei heraus**, statt es nachzubauen — ein Nachbau prüft die Kopie. Wer
  dort einen weiteren Test anlegt, braucht nichts zu verdrahten: der Job
  sammelt `test_*.sh` aus allen sechs Verzeichnissen ein (auch `docker/overpass/tests/`) (dazu `scripts/tests/`, Installer und Caddy-Entrypoint).
- **Container** — Trivy scannt die sieben Images (`backend`, `frontend`,
  `graphhopper`, `updater`, `osmium`, `medien`, `overpass`) auf HIGH/CRITICAL mit verfügbarem Fix.
  Ausnahmen gehören mit Begründung in `.trivyignore`. Auf PR und Queue nur die, deren
  Kontext sich geändert hat (alle bei `ci.yml`, `.trivyignore`, `docker-spiegel`),
  wöchentlich alle ohne Cache; welche, entscheidet `changes` (Ausgabe `images`,
  `.github/workflows/tests/test_ci_aenderungen.sh`). Ein achtes Image kommt dort in
  `kontexte` und in `caches-images`. An welchen Stellen ein Image **überhaupt** stehen
  muss (Compose, Updater samt Signaturprüfung und `.env`, beide Installer, CI, beide
  Release-Workflows, Dependabot), prüft `.github/workflows/tests/test_image_liste.sh`
  gegen seine Soll-Liste: ein neues Image beginnt dort, und der Test nennt jede Stelle,
  an der es noch fehlt.
- **Wann CI läuft** — PR, Merge Queue, wöchentlich, täglich, von Hand; **nicht** beim
  Push auf `main`, denn die Queue hat genau diesen Stand schon geprüft. Caches sieht
  jeder PR nur, wenn sie auf `main` liegen; die füllen deshalb die Jobs `caches*` im
  täglichen Lauf — mit **denselben** Schlüsseln wie die Jobs, die sie lesen. Wer dort
  einen Schlüssel oder Pfad ändert (Extracts, pip, npm, Buildx-Scope), zieht ihn mit.
  Die E2E-Suite läuft in zwei Teilen; Pflicht-Check ist der Sammeljob
  `Frontend – E2E (Playwright)`. Das Grenzrouting (`region-merge`) läuft nur bei
  Änderungen an `graphhopper/`, `docker/osmium/`, `docker/updater/` (Ausgabe
  `grenzrouting`); der Regionswechsel bleibt bei `region`, weil er als einziger Test
  den Backend-Container startet.
- **Medien** — Job `Medien – ffmpeg und Metadaten` baut `docker/medien` und fährt
  `docker/medien/tests/test_medien.sh` gegen echte Handyvideos aus `tests/proben/`
  (GPS, Gerät, Aufnahmezeit weg; hochkant aufrecht; 720p/30 fps; zu lang abgelehnt).
  Nur, wenn sich `docker/medien/` oder `ci.yml` ändern. Wer am `configure` in der
  Dockerfile dreht, sieht hier, ob ein Filter fehlt.
- **Kein `pull_request_target`** — GitHub sperrt es in öffentlichen Repos seit dem 2026-12-02
  per Standard-Policy; `auto-merge.yml` endete daran mit `startup_failure` und null Jobs (die
  Meldung steht nur in der Annotation, nicht in der API). Er läuft deshalb auf `pull_request`,
  lässt Forks aus, und `MERGE_QUEUE_TOKEN` liegt zusätzlich als **Dependabot-Secret**
  (`.github/repo-setup-checklist.md`). Eine Actions-Policy, die nur `pull_request_target`
  erlaubt, ist eine Erlaubnisliste und sperrt dem Workflow jeden anderen Auslöser.
  Test: `.github/workflows/tests/test_auto_merge_update_typ.sh`.
- **Fork-PRs ändern keine Abhängigkeiten.** Der erste Schritt im Pflicht-Check
  *Security – Dependency Audit* lässt jeden PR aus einem Fork scheitern, der
  Manifeste, Lockfiles, Dockerfiles, Compose-Dateien, `.trivyignore`, `.github/` oder
  die Installer berührt. Verglichen wird `HEAD^1..HEAD` des Merge-Commits, deshalb
  braucht der Checkout `fetch-depth: 2`. Anlass war #880: docxtpl sollte ungefragt
  gegen einen einen Monat alten Fork des Autors getauscht werden. Wer die Liste
  ändert, zieht `CONTRIBUTING.md` und `test_fork_abhaengigkeiten.sh` mit.
- **Docker Hub über einen Spiegel** — jeder Job, der Images zieht, beginnt nach dem
  Checkout mit `./.github/actions/docker-spiegel` (Daemon auf `mirror.gcr.io`). Ohne
  Anmeldung teilen sich die Runner das Pull-Limit von Docker Hub, und am 2026-10-09
  scheiterten alle Docker-Jobs mit 429, bevor ein Schritt aus dem Repo lief. Wer einen
  neuen Job mit `docker build`/`docker run` anlegt, hängt den Schritt mit ein. Der
  Eintrag im Daemon allein hielt `docker run` nicht von Docker Hub fern; was ein Job
  sicher braucht, nennt er in `images` (Shell-Suite: `bash:5.2 docker:cli`), dann wird es
  ausdrücklich vom Spiegel gezogen. `postgis/postgis` führt der Spiegel nicht; dafür
  meldet sich die Action mit `DOCKERHUB_USERNAME`/`DOCKERHUB_TOKEN` (Read-only-Token) bei
  Docker Hub an. PostGIS im Backend-Job startet deshalb als Schritt nach der Action und
  nicht als `services:`-Container — dessen `credentials` machen bei leeren Secrets
  (Fork-PRs) die ganze Vorlage ungültig. Ein neuer Job reicht beide Secrets an die
  Action durch.

Neue Tests liegen neben den bestehenden in `backend/tests/` und werden nach dem
geprüften Verhalten benannt (`test_<thema>.py`), nicht nach der Implementierung.
Dasselbe gilt vorne: Was in `frontend/e2e/` geprüft wird, ist eine Zusage an den
Anwender — dass der QR-Code die Adresse und **kein** Sitzungstoken trägt, dass
weder Passwort noch Seiteninhalt auf dem Ausdruck landen, dass ein widerrufener
Link keinen QR-Knopf hat. Solche Zusagen sieht man einem Bildschirmfoto nicht an,
und still falsch werden sie trotzdem.
