# Installation und Setup

Diese Seite beschreibt die Installation von ConvoyPlan auf einem Server. Für die
Arbeit am Code (Backend/Frontend lokal, Tests, Migrationen) siehe
**[Entwicklung](Entwicklung)**.

> **Kurz gesagt:** Den Installer benutzen. Für den Betrieb ist **kein**
> `git clone` nötig. Die `docker-compose.yml` zieht fertige Images aus der GitHub
> Container Registry und baut nichts selbst, ein `--build` hat also keine
> Wirkung. Wer im Repository-Klon `docker compose up` aufruft, scheitert an der
> fehlenden `.env` (`required variable POSTGRES_PASSWORD is missing a value`).

---

## Voraussetzungen

| Komponente | Zweck |
|---|---|
| Docker Engine + Docker Compose Plugin | Alle Dienste laufen als Container |
| `curl`, `openssl`, `sudo` (Linux; als root ohne `sudo`) | Werden vom Installer benutzt |
| Ports `80` und `443` | Caddy. Für Let's Encrypt von außen erreichbar |
| DNS-Eintrag der Domain | Für Let's Encrypt öffentlich, für die interne CA im eigenen Netz |
| Arbeitsspeicher je nach Kartenregion | Für den Import des Routing-Graphen, siehe Tabelle |
| x86_64 (amd64) | Die Images gibt es nur für diese Architektur |

| Region | Download | RAM für den Import (`-Xmx`) | Plattenplatz ca. | Erster Import ca. |
|---|---|---|---|---|
| DACH (Standard) | ~6 GB | 8 GB | 30 GB | 60–120 Min. |
| Deutschland | ~4,5 GB | 6 GB | 25 GB | 45–90 Min. |
| Bayern | ~0,8 GB | 3 GB | 12 GB | 10–20 Min. |
| Berlin (zum Testen) | ~0,1 GB | 1 GB | 8 GB | wenige Minuten |

Dazu kommen rund 2 GB für Datenbank, Backend und Proxy. Im laufenden Betrieb
braucht GraphHopper deutlich weniger, siehe `GH_DATAACCESS` unter [GraphHopper](#graphhopper).

---

## Installation mit dem Installer (empfohlen)

**Linux:**

```bash
curl -sSL https://convoyplan.de/install.sh | bash
```

**Windows (PowerShell als Administrator):**

```powershell
irm https://convoyplan.de/install.ps1 | iex
```

Unter Windows läuft ConvoyPlan in Docker Desktop. Das ist für Test und
Erprobung gedacht, für den Betrieb einen Linux-Server nehmen. Backup-Timer und
Watchdog richtet der Windows-Installer nicht ein.

Der Installer fragt interaktiv nach:

1. **Installationsverzeichnis**: Standard `~/convoyplan`, unter Windows `%USERPROFILE%\convoyplan`
2. **Domain** (FQDN, z. B. `convoy.example.com`)
3. **HTTPS-Zertifikat**: Let's Encrypt oder interne CA, siehe [unten](#https-im-internen-netz)
4. **E-Mail** für Let's Encrypt und Benachrichtigungen
5. **OSM-Region**: DACH, Deutschland, Bayern, Berlin oder eine eigene Geofabrik-URL
6. **Lizenzschlüssel** (optional): Enter = Demo-Modus, später im Admin-Bereich nachtragbar
7. **Tägliches Backup** (Linux mit systemd): Standard ja

Das **Datenbankpasswort** fragt er nicht mehr ab, sondern erzeugt es zufällig
(48 Hex-Zeichen, steht in der `.env`). Ein eigenes geht über
`CONVOYPLAN_DB_PASSWORD`. Erlaubt sind dort nur `A–Z a–z 0–9 . _ ~ -` und
mindestens 12 Zeichen: Das Passwort steht in der Datenbank-URL und ungequotet in
der `.env`. Ein `@`, `#` oder `$` brach früher eine der beiden, und das Backend
fand die Datenbank nicht.

Einen GitHub-Token fragt der Installer nicht ab. Das Repository ist öffentlich,
der Auto-Updater kommt ohne aus (siehe [Auto-Updater](Auto-Updater#github-token-optional)).

Vor dem Herunterladen prüft er den Rechner (**Vorabprüfung**):

| Prüfung | Fehler (Abbruch) | Warnung (Rückfrage) |
|---|---|---|
| RAM (bei Docker Desktop: der VM) | weniger als der Heap des Imports | weniger als Heap + 2 GB |
| Freier Platz (Installationsverzeichnis und Docker) | weniger als die Hälfte der Tabelle | weniger als die Tabelle |
| Port 80/443 | belegt (außer von ConvoyPlan selbst) | – |
| DNS der Domain (nur Let's Encrypt) | – | löst nicht auf |
| Architektur | – | nicht x86_64 |

Wer es trotzdem versuchen will: `--skip-preflight`.

Danach:

- Er lädt `docker-compose.yml`, `caddy/entrypoint.sh`, `scripts/backup.sh` und
  `scripts/restore.sh` vom **letzten Release** ins Installationsverzeichnis, nicht
  von `main`. Die Images heißen `:latest` (stabiles Release), die Compose-Datei
  passt also zu ihnen. Bis 2026-12 kam sie von `main` und lief den Images voraus,
  bis der Updater sie zurückdrehte. Ist GitHub nicht erreichbar, nimmt er `main` und warnt.
- Er schreibt die `.env` (Rechte `600`) mit DB-Zugang, Domain, Region und einem
  frisch erzeugten `JWT_SECRET`. Dazu kommen die Image-Adressen und die Pfade, die der
  [Auto-Updater](Auto-Updater) braucht (`STACK_FILE_PATH`, `CADDY_ENTRYPOINT_PATH`,
  `COMPOSE_PROJECT_NAME=convoyplan`).
- Er führt `docker compose pull` und `docker compose up -d` aus und **wartet, bis
  das Backend gesund ist** (beim ersten Start mit allen Migrationen, höchstens 7 Minuten).
  Startet der Stack nicht, bricht er mit den letzten Logzeilen ab. Früher meldete er
  „ConvoyPlan wurde gestartet!“ auch dann. GraphHopper wartet er nicht ab, der
  Import dauert bis zu zwei Stunden.
- Im Terminal fährt dabei ein Konvoi als Fortschrittsanzeige über den Bildschirm.
  Die Docker-Ausgabe erscheint nur bei einem Fehler. Wer sie vollständig sehen
  will, startet mit `CONVOYPLAN_PLAIN=1`.
- Unter Linux mit systemd richtet er einen Watchdog-Timer ein
  (`convoyplan-updater-watchdog.timer`, alle 2 Minuten), der einen
  hängengebliebenen Updater zurückholt, einen täglichen Timer, der alte
  Docker-Images aufräumt (`convoyplan-image-prune.timer`, behält die letzten 7 Tage,
  siehe [Auto-Updater](Auto-Updater#alte-images-aufräumen)), und auf Wunsch den
  [Backup-Timer](#backup-und-wiederherstellung).

Am Ende nennt der Installer die Adresse des Setup-Wizards:
`https://<DOMAIN>/setup`. GraphHopper baut den Routing-Graphen im Hintergrund,
und bis dahin gibt es keine Routenberechnung. Fortschritt anzeigen:

```bash
cd ~/convoyplan
docker compose logs -f graphhopper
docker compose ps        # Zustand und Healthchecks aller Dienste
```

> ⚠️ **Die `docker-compose.yml` im Installationsverzeichnis nicht von Hand
> ändern.** Der Installer ersetzt sie bei jedem Lauf und der Auto-Updater bei
> Updates. Eigene Einstellungen gehören in die `.env`. Dort ist praktisch jeder
> Wert der Compose-Datei als Variable herausgeführt (siehe [Konfiguration](#konfiguration)).

### Ohne Rückfragen (Ansible, Cloud-Init, mehrere Instanzen)

```bash
curl -sSL https://convoyplan.de/install.sh | bash -s -- --yes \
  --domain convoy.example.org --email it@example.org \
  --region bayern --tls letsencrypt --backup
```

Mit `--yes` fragt der Installer nichts. Was fehlt, nimmt er vom Standard bzw.
aus der bestehenden `.env`. Fehlt ein Pflichtwert (`--domain`, `--email`), bricht er
mit Exit-Code 2 ab. Ohne Terminal und ohne `--yes` bricht er ebenfalls ab, statt
an einer Rückfrage hängenzubleiben. Liegt im Verzeichnis schon eine Installation,
aktualisiert `--yes` sie (wie [J]).

| Option | Umgebungsvariable | Bedeutung |
|---|---|---|
| `-y`, `--yes` | `CONVOYPLAN_YES=1` | keine Rückfragen |
| `--dir PFAD` | `CONVOYPLAN_DIR` | Installationsverzeichnis |
| `--domain NAME` | `CONVOYPLAN_DOMAIN` | Domain |
| `--email ADRESSE` | `CONVOYPLAN_EMAIL` | E-Mail für Let's Encrypt |
| `--region R` | `CONVOYPLAN_REGION` | `dach`, `germany`, `bayern`, `berlin` oder `https://…osm.pbf` |
| `--tls MODUS` | `CONVOYPLAN_TLS` | `letsencrypt` oder `internal` |
| `--license KEY` | `CONVOYPLAN_LICENSE` | Lizenzschlüssel |
| `--http-port`, `--https-port` | `CONVOYPLAN_HTTP_PORT`, `…_HTTPS_PORT` | Ports von Caddy |
| `--backup`, `--no-backup` | `CONVOYPLAN_BACKUP=1\|0` | täglicher Backup-Timer |
| `--backup-dir PFAD` | `CONVOYPLAN_BACKUP_DIR` | Ziel der Backups |
| `--additional-hosts LISTE` | `CONVOYPLAN_ADDITIONAL_HOSTS` | weitere Namen der Instanz (IP, `.local`, zweiter DNS-Eintrag), siehe [Unter weiteren Namen erreichbar](#unter-weiteren-namen-erreichbar); `""` oder `-` entfernt sie, wirkt auch mit `--update` |
| `--hosts`, `--no-hosts` | `CONVOYPLAN_HOSTS=1\|0` | nur bei interner CA: Domain, die nicht auflöst, auf dem Server in die hosts-Datei (`127.0.0.1`); Standard: eintragen |
| `--overpass`, `--no-overpass` | `CONVOYPLAN_OVERPASS=1\|0` | eigene OpenStreetMap-Abfrage-Instanz, siehe [Eigene Overpass-Instanz](#eigene-overpass-instanz); Standard: nein bzw. wie bisher, wirkt auch mit `--update` |
| `--overpass-fallback`, `--no-overpass-fallback` | `CONVOYPLAN_OVERPASS_FALLBACK=1\|0` | mit eigener Instanz: solange sie baut, overpass-api.de fragen; Standard: nein |
| `--update`, `--reconfigure` | – | bestehende Installation aktualisieren bzw. neu konfigurieren |
| `--skip-preflight` | – | Vorabprüfung überspringen |
| `--ref REF` | `CONVOYPLAN_REF` | Stand der Stack-Dateien (Standard: letztes Release) |
| – | `CONVOYPLAN_DB_PASSWORD` | eigenes Datenbankpasswort (bewusst keine Option: sie stünde in der Prozessliste) |
| – | `CONVOYPLAN_NO_SYSTEMD=1` | keine systemd-Units anlegen |

Unter Windows gelten dieselben Umgebungsvariablen (`irm … | iex` nimmt keine
Parameter): `$env:CONVOYPLAN_YES='1'; $env:CONVOYPLAN_DOMAIN='…'; irm https://convoyplan.de/install.ps1 | iex`.

### Eigene Overpass-Instanz

Brücken ohne Höhenangabe, Tankstellen und Baustellen fragt ConvoyPlan bei einem
Overpass-Server ab, standardmäßig bei `overpass-api.de`. Der ist frei, aber geteilt:
zwei Abfragen zugleich je IP, unter Last Absagen (429, 502), und jede Abfrage
enthält die geplante Route. Mit `--overpass` (bzw. der Rückfrage im Installer)
betreibt die Installation einen eigenen:

- **Aus derselben Kartenregion wie das Routing.** Der Dienst `overpass` liest die
  PBF-Datei, die GraphHopper schon geladen hat, und baut daraus seine Datenbank
  (Volume `overpass_db`). Das dauert — bei Bayern Minuten, bei DACH Stunden — und
  braucht zusätzlich Platte, ein Mehrfaches der PBF-Datei.
- **Nach einem Regionswechsel baut er neu**, die alte Datenbank antwortet bis
  dahin weiter. Gefragt wird sie in der Zeit aber nicht: Für die neue Region gäbe
  sie leere Listen, und „keine Brücke gefunden" wäre gelogen. Die Planung sagt
  stattdessen „Die eigene OpenStreetMap-Instanz baut gerade neu auf", die
  Statusseite zeigt eine Pause, nicht einen Ausfall.
- **Aktuell per Diffs**, wenn die Region eine einzelne Geofabrik-Datei ist: der
  Dienst holt stündlich die Änderungen. Eine zusammengesetzte oder eigene Region
  bekommt keine; sie wird mit dem nächsten Download der Region neu gebaut.
- **Speicher beim Import**: Der Import sammelt Elemente im RAM, bevor er schreibt.
  Scheitert er auf einem kleinen Server am Speicher (`dmesg` meldet „Killed process“),
  in der `.env` `OVERPASS_FLUSH_SIZE=8` (oder kleiner) setzen und
  `docker compose up -d overpass`; der Import beginnt dann von vorn. `docker stats`
  zählt den Seitencache mit — maßgeblich ist „available“ in `free -h`.
- **Updates unterbrechen den Import nicht**: Solange er läuft, lässt der Updater den
  Dienst `overpass` aus und tauscht ihn danach (höchstens 24 Stunden lang); alle
  anderen Dienste werden wie gewohnt aktualisiert.
- **Rückfall** (`--overpass-fallback`): solange die eigene baut, fragt ConvoyPlan
  `overpass-api.de`. Standard ist nein — wer die eigene Instanz wegen der Route
  betreibt, will sie gerade dann nicht hinausschicken.

Der Rastplatz-Import im Admin-Portal fragt ganze Länder. Die eigene Instanz nimmt er
nur, wenn das Land ganz in der Kartenregion liegt (etwa Deutschland bei der Region
Deutschland oder DACH); für jedes andere Land braucht er einen öffentlichen Server in
`OVERPASS_URLS`, also `--overpass-fallback`. Findet die eigene Instanz für ein ganzes
Land nichts, fragt er ebenfalls den öffentlichen Server.

Die eigene Instanz braucht eine Fassung der Stack-Dateien, die den Dienst kennt
(ab dem Release nach 2026-12-16). Ist die heruntergeladene älter, warnt der
Installer und schreibt nichts; ein späteres `--update --overpass` holt es nach.

### HTTPS im internen Netz

Ohne HTTPS fehlt Wesentliches: Browser geben GPS (Fahrer-Link), Passkeys und
den Service Worker (Offline-Karten) nur in einem sicheren Kontext frei. Mit einer
IP-Adresse als Domain läuft ConvoyPlan nur über HTTP. Der Installer warnt davor.

| Lage | Wahl |
|---|---|
| Server aus dem Internet auf 80/443 erreichbar | **Let's Encrypt** (Standard) |
| Nur im internen Netz, eigene PKI der Organisation | Installer: **Interne CA**, im Setup-Wizard dann **Eigenes Zertifikat** hochladen |
| Nur im internen Netz, keine eigene PKI | **Interne CA** |

Bei der **internen CA** (`--tls internal`, in der `.env` `CADDY_TLS_MODE=internal`)
stellt Caddy das Zertifikat mit seiner eigenen Zertifizierungsstelle aus. Die
Verbindung ist verschlüsselt, aber jeder Browser warnt, bis er der Wurzel vertraut:

```bash
cd ~/convoyplan
docker compose exec caddy cat /data/caddy/pki/authorities/local/root.crt > convoyplan-root.crt
```

`convoyplan-root.crt` auf den Geräten (Fahrzeugtablets, Leitstellen-PCs, Telefone
der Fahrer) als vertrauenswürdige Stammzertifizierungsstelle installieren, am
besten per MDM bzw. Gruppenrichtlinie. Die Wurzel liegt im Volume `caddy_data`
und ist im [Backup](#backup-und-wiederherstellung) enthalten. Ohne sie erzeugt
Caddy nach einer Wiederherstellung eine neue, und alle Geräte warnen wieder.

**Domain ohne DNS-Eintrag:** Löst die Domain auf dem Server nicht auf (z. B.
`convoyplan.intern` ohne Eintrag im internen DNS), trägt der Installer sie nach
Rückfrage als `127.0.0.1 <domain>` in `/etc/hosts` ein (Windows:
`C:\Windows\System32\drivers\etc\hosts`, dafür PowerShell als Administrator).
Ein vorhandener DNS-Eintrag wird nie übersteuert, mit `--no-hosts` unterbleibt der
Eintrag. Das hilft nur dem Server selbst: Arbeitsplätze, Tablets und Telefone
brauchen weiter einen DNS-Eintrag im internen Netz (oder einen eigenen
hosts-Eintrag mit der **LAN-IP** des Servers, nicht `127.0.0.1`).

Der Setup-Wizard übernimmt Domain, E-Mail und TLS-Modus aus dem Installer als
Vorschlag. Wer dort etwas anderes wählt, überschreibt die Wahl des Installers.

**Nachträglich ändern:** Admin-Bereich → **System → HTTPS-Zertifikat**. Dort
stehen der eingestellte Modus und das Zertifikat, das Caddy gerade ausliefert.
Ein Wechsel wird sofort geladen; übernimmt Caddy die neue Konfiguration nicht,
bleibt alles beim Alten. Eine Änderung von Hand an `/certs/Caddyfile` hält
dagegen nicht: Die Proxy-Reparatur und die Nachrüstung beim Start erzeugen die
Datei aus dem eingestellten Modus neu.

Steht dort „Eingestellt: Let's Encrypt“, ausgeliefert wird aber ein Zertifikat
der *Caddy Local Authority*, dann bekommt Caddy keins von Let's Encrypt und lebt
von einem alten Zertifikat im Speicher. Nach dem nächsten Neustart des Proxy
(etwa bei einem Update) gäbe es keins mehr, und das Portal wäre nicht
erreichbar. Der Reiter „System“ trägt dann ein **!**. Ist die Domain nur intern
erreichbar: auf **Interne Zertifizierungsstelle** umstellen.

Ist das Portal schon nicht mehr erreichbar (kein Zertifikat), geht es ohne
Portal. Voraussetzung: In der `.env` steht `CADDY_TLS_MODE=internal`.

```bash
cd ~/convoyplan
docker compose exec db psql -U convoyplan -d convoyplan \
  -c "UPDATE system_settings SET value='internal' WHERE key='tls_mode';"
docker compose exec caddy rm /certs/Caddyfile
docker compose restart caddy
```

Ohne die hinterlegte Datei erzeugt Caddy seine Konfiguration beim Start aus der
`.env`, mit `tls internal`. Durch die geänderte Einstellung erzeugt auch das
Backend bei jedem späteren Neuschreiben wieder `tls internal`.

### Unter weiteren Namen erreichbar

Caddy antwortet nur auf die Namen, die er kennt. Ohne weitere Angabe ist das allein
die Domain: Wer die Instanz per IP-Adresse, über einen `.local`-Namen oder einen
zweiten DNS-Eintrag aufruft, bekommt einen TLS-Fehler (`ERR_SSL_PROTOCOL_ERROR` o. ä.)
und keine Seite. Weitere Namen trägt man in `ADDITIONAL_HOSTS` ein, Komma oder
Leerzeichen getrennt:

```bash
# beim Installieren oder nachträglich mit --update
./install.sh --update --additional-hosts "192.168.1.10, convoyplan.local"
# oder von Hand in der .env, danach: docker compose up -d
ADDITIONAL_HOSTS="192.168.1.10, convoyplan.local"
```

| Name | Zertifikat |
|---|---|
| IP-Adresse, Name ohne Punkt, Endung `.local`, `.lan`, `.internal`, `.intranet`, `.home`, `.home.arpa`, `.localhost`, `.corp`, `.private` | immer Caddys **interne CA** — dafür stellt keine öffentliche CA aus. Die Geräte müssen der Wurzel vertrauen (siehe oben). |
| jeder andere Name (z. B. `planung.example.org`) | wie die Domain: Let's Encrypt, interne CA oder das hochgeladene Zertifikat — das muss den Namen dann mit abdecken |

Unter jedem Namen gibt es dieselben Seiten, Schnittstellen und Sicherheitsköpfe wie
unter der Domain. Drei Dinge bleiben bei der Domain (`APP_BASE_URL`):

- **Passkeys** gehören zur Domain, das legt WebAuthn fest. Unter einem weiteren
  Namen meldet man sich mit Passwort an.
- **Links** in QR-Codes, Fahrer- und Share-Links und E-Mails zeigen auf die Domain.
  Wer sie im internen Netz öffnen will, braucht dort einen DNS-Eintrag für die
  Domain — oft ist das ohnehin der einfachere Weg als ein weiterer Name.
- **Anmeldungen** gelten je Name: Das Sitzungscookie gehört zu dem Namen, unter dem
  man sich angemeldet hat.

Ungültige Einträge (kein Hostname, keine IPv4-Adresse) lehnt der Installer ab;
von Hand eingetragen lässt Caddy sie mit einer Warnung im Log aus, die Domain
bleibt erreichbar. IPv6-Adressen werden nicht unterstützt. Nach dem Setup schreibt
das Backend die Proxy-Konfiguration beim nächsten Start selbst nach, sobald sich
`ADDITIONAL_HOSTS` geändert hat.

### Erneut ausführen: Aktualisieren oder neu konfigurieren

Updates spielt normalerweise der [Auto-Updater](Auto-Updater) ein. Der Installer
lässt sich trotzdem jederzeit erneut starten. Findet er im gewählten Verzeichnis
eine vollständige `.env`, bietet er zwei Wege an:

- **[J] Nur aktualisieren** (Standard, `--update`): Die Einstellungen bleiben,
  fehlende Einträge werden ergänzt, Compose-Datei, Backup-Skripte und Images
  erneuert, der Stack wird neu gestartet. Ist noch kein Backup-Timer
  eingerichtet, fragt er danach.
- **[n] Neu konfigurieren** (`--reconfigure`): Alle Fragen kommen erneut, die
  bisherigen Werte sind vorausgewählt. Region und Lizenzschlüssel bleiben mit
  Enter erhalten. Datenbankpasswort, `JWT_SECRET` und ein vorhandener
  `GITHUB_TOKEN` bleiben immer, damit Datenbank, Anmeldungen und MFA-Secrets
  gültig bleiben.

### Backup und Wiederherstellung

Der Installer legt `scripts/backup.sh` und `scripts/restore.sh` ins
Installationsverzeichnis. Mit systemd richtet er auf Wunsch einen Timer ein:
täglich gegen 03:15 nach `<Installationsverzeichnis>/backups` (oder
`--backup-dir`), 14 Tage aufbewahrt. Ohne systemd nennt er die passende Zeile
für die crontab.

Ein Backup enthält den Datenbank-Dump, die Uploads (`logo_uploads`), die
hochgeladenen Zertifikate (`cert_uploads`) und Caddys Zustand (`caddy_data`,
mit der Wurzel der internen CA). Den Routing-Graphen und den OSM-Extrakt enthält
es nicht, die entstehen nach einer Wiederherstellung neu.

```bash
systemctl list-timers convoyplan-backup.timer     # wann das nächste läuft
sudo systemctl start convoyplan-backup.service    # jetzt eins anlegen
~/convoyplan/scripts/restore.sh ~/convoyplan/backups/20261202-031500
```

> ⚠️ **Die `.env` ist nicht im Backup.** Sie enthält `JWT_SECRET`, aus dem der
> Schlüssel für die MFA-Secrets abgeleitet wird. Ohne sie lässt sich die
> Datenbank zwar wiederherstellen, aber keine Zwei-Faktor-Anmeldung mehr nutzen.
> Getrennt und sicher aufbewahren.

> ⚠️ **Ein Backup auf derselben Platte schützt nicht vor deren Ausfall.** Das
> Ziel auf ein anderes Laufwerk oder ein NAS legen (`--backup-dir`), den
> Ordner regelmäßig abholen oder eine [Kopie außer Haus](#kopie-außer-haus) einrichten.

#### Sicherung im Admin-Portal

Unter **Admin → System → Sicherung** zeigt ConvoyPlan, ob das Backup läuft, wie es beim letzten Mal ausging,
wie viel Platz die Sicherungen belegen und was aufbewahrt wird. „Jetzt sichern“ startet ein Backup sofort (dasselbe
`backup.sh` wie der Timer; es läuft immer nur eines). Das Portal warnt, wenn das letzte Backup scheiterte
oder die letzte erfolgreiche Sicherung älter als 48 Stunden ist. Wann gesichert wird, stellen Sie im Portal ein
(siehe „Sicherung im Portal einrichten“ unten); ist das noch nicht eingerichtet, bleibt es beim systemd-Timer.

Bewusst **nicht** im Portal: Herunterladen und Wiederherstellen. Die Sicherung enthält die ganze Datenbank,
und ein Konto mit Portalzugang soll sie nicht herausholen können. Wiederherstellen geht auf dem Server mit
`scripts/restore.sh`. Einzelne gelöschte Konvois und Fahrzeuge holen Org-Admins selbst zurück, siehe
[Benutzerhandbuch](Benutzerhandbuch#gelöschte-konvois-und-fahrzeuge-wiederherstellen-org-admin).

Damit der Updater die Sicherung sehen und starten kann, stehen zwei Zeilen in der `.env`, beide mit
**absolutem** Pfad:

```
SICHERUNG_INSTALLATION=/opt/convoyplan
SICHERUNG_ZIEL=/opt/convoyplan/backups
```

Der Installer schreibt sie bei der Installation, beim erneuten Lauf und beim Aktualisieren (das Ziel nimmt er aus
einer vorhandenen `.env`, sonst aus der Backup-Unit, sonst `<Installationsverzeichnis>/backups`), dazu
`BACKUP_RETENTION_DAYS=14`, falls die Zeile fehlt — ein Backup aus dem Portal bewahrt dann genauso lange auf wie
das des Timers. Enthält ein Pfad Leerzeichen, Umlaute oder andere Zeichen außer `A–Z a–z 0–9 . _ / @ + -`, oder
ist das Backup-Ziel das Installationsverzeichnis selbst, warnt der Installer und lässt die beiden Zeilen weg; das
Backup läuft trotzdem, nur das Portal zeigt es nicht an. Eine
bestehende Installation bekommt sie also mit dem nächsten Lauf des Installers; man kann sie auch von Hand
eintragen und den Stack neu starten. Die Namen heißen nicht `CONVOYPLAN_DIR` oder `BACKUP_DIR`, weil ein
relativer Wert dort das Starten des ganzen Stacks bräche; relative Pfade lehnt der Updater ab. Die zugehörige
Compose-Änderung kommt bei frischen Installationen erst mit dem nächsten Release an. Bis dahin zeigt das Portal
„nicht eingebunden“ oder „Der Updater meldet gerade keinen Sicherungsstand“. Das heißt nicht, dass kein Backup
existiert. Dasselbe gilt für ein `scripts/backup.sh` von vor dem Backup-Portal: das Portal meldet es als veraltet;
der Installer bringt ein neues mit. Den genauen Grund nennt die Karte.

**Updates warten auf ein laufendes Backup**, damit die Datenbank nicht mitten im Dump neu gestartet wird — die
automatischen ebenso wie ein von Hand ausgelöstes, höchstens zwei Stunden. Das von Hand ausgelöste bleibt
angefordert und startet, sobald das Backup fertig ist.

Startet der Timer, während schon ein Backup läuft (etwa eines aus dem Portal), beendet sich `backup.sh` mit
Exit-Code 75 und legt keine zweite Sicherung an. Die Unit wertet das als Erfolg (`SuccessExitStatus=75`), sie
steht also nicht in `systemctl --failed`. Installationen von vor dieser Änderung bekommen die Zeile mit dem
nächsten Lauf des Installers.

> **Bestehende Installation, Karte zeigt „nicht eingebunden“?** Entweder im Portal einbinden (nächster Abschnitt)
> oder den Installer einmal erneut ausführen (Aktualisieren genügt). Er trägt `SICHERUNG_INSTALLATION`,
> `SICHERUNG_ZIEL` und `BACKUP_RETENTION_DAYS` in die `.env` ein, bringt das aktuelle `backup.sh` mit und schreibt
> die Backup-Unit neu. Ohne beides bleibt das tägliche Backup unverändert in Betrieb — nur das Portal sieht es nicht,
> und Updates warten nicht darauf.

#### Sicherung im Portal einrichten

Alles in diesem Abschnitt gilt für Superadmins unter **Admin → System → Sicherung** und braucht keinen Zugang zum
Server per Terminal.

**Einbinden.** Zeigt die Karte „nicht eingebunden“ und ist Einbinden möglich, führt ein Assistent in zwei Schritten
durch: Er zeigt die Pfade (Installationsverzeichnis, Sicherungsverzeichnis — vorbelegt aus der vorhandenen
Backup-Unit oder `<Installation>/backups`, änderbar), was er tut (aktuelle Skripte laden, ein paar Zeilen in die
`.env` schreiben, den Updater neu starten) und fragt nach Bestätigung. Danach prüft die Karte alle paar Sekunden,
ob es geklappt hat. Der Updater schreibt dabei nur über Hilfscontainer auf den Host. Wer lieber auf dem Server
arbeitet, findet in der Karte denselben Weg als kopierbaren Installer-Befehl:

```bash
curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir /opt/convoyplan
```

Nur der Installer erneuert auch die systemd-Unit. Das Einbinden im Portal geht nur, wenn die Compose-Datei der
Installation schon `SICHERUNG_INSTALLATION` kennt; sonst steht in der Karte „erst das nächste Update“, und der
Installer-Befehl ist der Weg. Die Quellbau-Variante (`update.sh`) bietet es nicht an.

**Uhrzeit und Aufbewahrung.** Nach dem Einbinden führt der **Updater** den Zeitplan: täglich ab der eingestellten
Uhrzeit (Vorgabe 03:15, Zeitzone `SICHERUNG_TZ`, sonst die des Updaters, sonst Europe/Berlin), einmal je Kalendertag.
Die Aufbewahrung (1–365 Tage) gilt für jeden Lauf. Vor dem Senken zeigt die Karte, wie viele Sicherungen beim
nächsten Lauf wegfallen. Beides wirkt ohne Neustart und ohne Wartezeit — es bleibt auf dem Server.

Steht in der Karte „Der Zeitplan liegt noch im systemd-Timer des Hosts“, führt ihn noch der Timer (Installation von
vor dem Portal). **„Zeitplan übernehmen“** gibt ihn mit der angezeigten Uhrzeit und Aufbewahrung an den Updater ab.
Sagt die Karte stattdessen, das `backup.sh` auf dem Host sei zu alt, führen Sie zuerst den Installer erneut aus.

**Der systemd-Timer bleibt als Rückfall.** Er beendet sich, wenn in den letzten 26 Stunden eine Sicherung gelungen
ist, und sichert sonst — immer in dasselbe Verzeichnis wie der Updater. So kostet ein ausgefallener Updater höchstens
einen Tag, und es gibt nie zwei Sicherungsorte.

> ⚠️ **Alte Unit.** Installationen, deren systemd-Unit noch vom alten Installer stammt, sichern bis zum nächsten
> Lauf des Installers **zweimal am Tag**: einmal durch den Timer, einmal nach dem Zeitplan des Updaters (beide in
> dasselbe Verzeichnis). Das schadet nicht, kostet aber Platz. Der Installer-Befehl aus der Karte (`--update`)
> erneuert die Unit und beendet das.

**Verzeichnis ändern.** Das geht erst, wenn der Updater den Zeitplan führt (siehe oben) — solange der Timer ihn hat,
sicherte er weiter ins alte Verzeichnis; die Karte sperrt den Knopf und sagt es. Ein neues Sicherungsverzeichnis
verlangt erneutes Anmelden (Passwort, bei MFA mit Code, oder Passkey). Es muss ein absoluter Pfad aus
`A–Z a–z 0–9 . _ / @ + -` sein, nicht die Installation selbst oder eines ihrer Elternverzeichnisse, nicht `/var`
selbst und nicht unter `/proc`, `/sys`, `/dev`, `/etc`, `/usr`, `/bin`, `/sbin`, `/lib`, `/lib64`, `/boot`, `/run`,
`/tmp`, `/var/tmp`, `/var/run` oder `/var/lib/docker` (unter `/tmp` überlebt eine Sicherung oft keinen Neustart).
`/var/backups/convoyplan` ist erlaubt. Dieselbe Regel prüft der Installer bei `--backup-dir`: Er warnt dann, sichert
trotzdem, trägt das Verzeichnis aber nicht fürs Portal ein. Auf Wunsch (Standard an) nimmt der Updater die vorhandenen Sicherungen mit: Er
**kopiert** sie ins neue Verzeichnis, stellt erst dann um und löscht danach die Originale. Das neue Verzeichnis muss
frei von Sicherungen sein. Läuft gerade eine Sicherung, ein Upload, ein Regionswechsel oder ein Update, lehnt das
Portal ab; dann später erneut versuchen. Kommt der Updater zehn Minuten lang nicht dazu, verwirft er den Auftrag
(„verfallen“) statt ihn später überraschend auszuführen.

> **Der Updater starb mitten im Wechsel?** Dann können Kopien im neuen Verzeichnis liegen, ohne dass umgestellt wurde.
> Ein neuer Versuch meldet „Im neuen Verzeichnis liegen schon Sicherungen“ (intern `ziel_belegt`). Die Originale sind
> unberührt; die halbe Kopie im neuen Verzeichnis (die Ordner `20…` samt Statusdateien) entfernen Sie von Hand,
> danach geht der Wechsel erneut.
>
> **Nach dem Umstellen liegen im alten Verzeichnis noch Sicherungen?** Mit „mitnehmen“ löscht der Updater die
> Originale erst, nachdem die `.env` auf das neue Verzeichnis zeigt. Starb er genau dazwischen (oder ließ sich ein
> Ordner nicht löschen), ist der Wechsel trotzdem vollständig — die Karte zeigt das neue Verzeichnis mit allen
> Sicherungen. Was im alten liegen blieb, sind Doppel: Prüfen Sie, dass jeder Ordner `20…` auch im neuen Verzeichnis
> liegt (`ls`), und entfernen Sie die Reste dann als root (`rm -rf /altes/verzeichnis/20*` samt `sicherungen.json`,
> `letzter-lauf.json` und `offsite*.json`; die leeren Sperrdateien `.lock` und `.offsite.lock` bleiben ohnehin
> zurück und dürfen mit weg). Der Updater fasst das alte Verzeichnis danach nicht mehr an. Ohne „mitnehmen“ bleiben
> die alten Sicherungen absichtlich stehen.

#### Kopie außer Haus

Die Sicherungen liegen auf demselben Server wie die Instanz. Fällt der Server aus, kündigt der Hoster oder
verschlüsselt Schadsoftware die Platte, sind sie mit weg. Die **Kopie außer Haus** lädt jede fertige Sicherung
verschlüsselt an ein Ziel außerhalb des Servers: einen S3-kompatiblen Speicher (etwa IONOS, Hetzner, Backblaze B2,
Wasabi), ein Cloud-Laufwerk (Google Drive, Dropbox, OneDrive …), ein NAS oder ein anderes Ziel, das
[rclone](https://rclone.org) kennt. Das Portal kennt 29 Ziele (Tabelle unten). Verschlüsselt
wird auf dem Server mit rclone crypt, Datei- und Ordnernamen eingeschlossen; der Anbieter sieht nur Zeichensalat.

Ohne Einrichtung passiert nichts, und es scheitert auch nichts: Das Portal sagt dann nur „Keine Kopie außer Haus
eingerichtet“. Es lassen sich **mehrere Ziele** einrichten (etwa S3 und ein NAS per SFTP); jede Sicherung geht an
alle aktiven, ein scheiterndes Ziel hält die anderen nicht auf.

**Wer löscht alte Kopien?** Das legt die Einrichtung fest, und davon hängt ab, wovor die Kopie schützt. Das Portal
nennt die Stufe wörtlich:

| Stufe | Ziel | Was das Portal sagt |
|---|---|---|
| `anbieter` (empfohlen) | nur S3 mit Object Lock | „Löschen nur durch den Anbieter nach Ablauf der Sperrfrist — schützt auch, wenn der Server übernommen wird.“ |
| `server` | jedes Ziel | „Der Server räumt selbst auf. Schützt gegen Ausfall und Hoster, nicht gegen einen übernommenen Server.“ |

Bei `anbieter` löscht der Server nie. Jede Datei ist am Bucket für die Sperrfrist gesperrt; selbst wer den Server
samt seinen Zugangsdaten übernimmt, kann sie vorher nicht löschen. Danach räumt eine Lifecycle-Regel des Buckets auf.
Bei `server` löscht der Server auf dem Ziel, was älter als die Aufbewahrung ist — dasselbe könnte ein Angreifer mit
seinen Zugangsdaten tun. Ob der Anbieter dann noch einen Papierkorb oder alte Versionen hat, ist seine Sache.

##### Bucket mit Object Lock anlegen (für `anbieter`)

Die Begriffe heißen in der Konsole jedes Anbieters etwas anders; gemeint ist überall dasselbe S3-Merkmal.

1. **Bucket mit Object Lock anlegen.** Bei den meisten Anbietern lässt sich Object Lock nur beim Anlegen
   einschalten. **Versionierung** gehört dazu und muss an sein.
2. **Standard-Sperrfrist** (Default Retention) setzen: Modus **COMPLIANCE**, Dauer in Tagen = die Aufbewahrung, die
   Sie bei der Einrichtung angeben (Vorgabe 30). **Nicht GOVERNANCE**: Dort darf ein Zugang mit dem Recht
   `BypassGovernanceRetention` die Sperre umgehen und löschen — hätte der Schlüssel auf dem Server dieses Recht,
   schützte die Sperrfrist nicht vor dem Server. COMPLIANCE kann vor Fristablauf niemand aufheben, auch nicht der
   Kontoinhaber.
3. **Lifecycle-Regel** zum Löschen: Objekte nach Ablauf der Sperrfrist ablaufen lassen (etwa Tage + 1), ältere
   Versionen und übrig gebliebene Löschmarker danach endgültig entfernen. Ohne die Regel wächst der Bucket — der
   Server löscht in dieser Stufe nie.
4. **Zugangsschlüssel** nur für diesen Bucket anlegen: auflisten (auch Versionen), lesen, schreiben, löschen. Das
   Löschen schadet nicht — es setzt nur einen Löschmarker, die gesperrte Version bleibt —, und die Löschprobe
   braucht es. Bucket-Verwaltung braucht er nicht, und erst recht kein Recht, die Sperre zu umgehen.

Ob die Sperre greift, prüft die Einrichtung selbst (Löschprobe, siehe unten). Das Skript setzt die Sperrfrist nicht,
es prüft sie nur.

##### Ziele im Portal anlegen und verwalten

Unter **Admin → System → Sicherung → Kopie außer Haus** legt „Ziel hinzufügen“ ein Ziel an. Der Assistent zeigt die
Ziele als Kacheln in vier Gruppen, die gebräuchlichen zuerst, mit Suche. Nach der Wahl fragt er genau die Felder dieses
Ziels ab (bei vielen S3-Anbietern ist der Endpunkt vorbelegt; bei SFTP geht Passwort oder privater Schlüssel, und den
Host-Key merkt sich ConvoyPlan beim ersten Kontakt und zeigt ihn an), danach:

1. **Schlüssel sichern.** ConvoyPlan erzeugt Passwort und Salt der Verschlüsselung und zeigt sie **einmal** an. Sie
   gehören in einen Passwortmanager, getrennt vom Server; zur Bestätigung geben Sie die letzten vier Zeichen des
   Passworts ein. ConvoyPlan speichert sie nicht. Liegt am Ziel schon eine Kopie, geben Sie stattdessen Passwort und
   Salt der alten Einrichtung ein.
2. **Erneut anmelden** (Passwort, bei MFA mit Code, oder Passkey; gilt fünf Minuten).
3. **Probe.** Der Updater lädt eine kleine Datei hoch und wieder herunter, bei S3 mit `anbieter` zusätzlich die
   Löschprobe (siehe unten). Scheitert etwas, steht der Grund in der Karte und nichts wird gespeichert.

Die Zugangsdaten gehen dabei einmal durch das Portal zum Updater und werden **nur geschrieben**: ConvoyPlan speichert
sie nicht in der Datenbank, schreibt sie nicht ins Protokoll und gibt sie nie zurück; sie liegen danach nur in
`<Installation>/offsite/ziele/<id>/rclone.conf` (Rechte 600).

**Welche Ziele es gibt.** Der Schlüssel steht in der Konfiguration des Ziels (`OFFSITE_VORLAGE`) und ist bei den
Zielen der Art `rclone_typ` zugleich der Typ für den Host-Befehl (`--rc-typ`). Zu jedem Ziel kommt ein Ordner am Ziel
(Bucket, Container oder Freigabe, optional mit Unterordner).

| Eintrag | Schlüssel | Gruppe | Art (rclone-Backend) | Anmeldung |
|---|---|---|---|---|
| Amazon S3 | `s3` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Cloudflare R2 | `cloudflare_r2` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Backblaze B2 (S3) | `backblaze_b2_s3` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Wasabi | `wasabi` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| DigitalOcean Spaces | `digitalocean_spaces` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| IDrive e2 | `idrive_e2` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Scaleway Object Storage | `scaleway` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Storj | `storj` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Hetzner Object Storage | `hetzner_os` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| IONOS S3 Object Storage | `ionos_s3` | Objektspeicher (S3 & Co.) | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Backblaze B2 | `b2` | Objektspeicher (S3 & Co.) | `rclone_typ` (`b2`) | Key-ID (keyID), Application Key |
| Google Cloud Storage | `gcs` | Objektspeicher (S3 & Co.) | `rclone_typ` (`gcs`) | Schlüssel des Dienstkontos (JSON) |
| Azure Blob Storage (Schlüssel) | `azureblob_key` | Objektspeicher (S3 & Co.) | `rclone_typ` (`azureblob`) | Speicherkonto, Zugriffsschlüssel |
| Azure Blob Storage (SAS) | `azureblob_sas` | Objektspeicher (S3 & Co.) | `rclone_typ` (`azureblob`) | SAS-URL |
| Google Drive | `gdrive` | Cloud-Laufwerke | `rclone_typ` (`drive`) | Token aus `rclone authorize "drive"` |
| Dropbox | `dropbox` | Cloud-Laufwerke | `rclone_typ` (`dropbox`) | Token aus `rclone authorize "dropbox"` |
| Microsoft OneDrive (Anmeldung) | `onedrive` | Cloud-Laufwerke | `onedrive` | Gerätecode bei Microsoft (erst mit der App des Herstellers) |
| Microsoft OneDrive / SharePoint (Token) | `onedrive_token` | Cloud-Laufwerke | `rclone_typ` (`onedrive`) | Token aus `rclone authorize "onedrive"` |
| Box | `box` | Cloud-Laufwerke | `rclone_typ` (`box`) | Token aus `rclone authorize "box"` |
| pCloud | `pcloud` | Cloud-Laufwerke | `rclone_typ` (`pcloud`) | Token aus `rclone authorize "pcloud"`, Region |
| MEGA | `mega` | Cloud-Laufwerke | `rclone_typ` (`mega`) | E-Mail-Adresse, Passwort |
| MinIO | `minio` | Eigener Server & NAS | `s3` | Endpunkt, Bucket, Zugangsschlüssel |
| Nextcloud | `nextcloud` | Eigener Server & NAS | `webdav` | Adresse, Benutzer, Passwort |
| ownCloud | `owncloud` | Eigener Server & NAS | `webdav` | Adresse, Benutzer, Passwort |
| SMB / NAS (Synology, QNAP, TrueNAS) | `smb` | Eigener Server & NAS | `rclone_typ` (`smb`) | Rechner, Benutzer, Passwort |
| WebDAV | `webdav` | Server-Protokolle | `webdav` | Adresse, Benutzer, Passwort |
| Hetzner Storage Box | `hetzner_storagebox` | Server-Protokolle | `sftp` | Rechner, Benutzer, Passwort oder privater Schlüssel |
| SFTP | `sftp` | Server-Protokolle | `sftp` | Rechner, Benutzer, Passwort oder privater Schlüssel |
| FTP / FTPS | `ftp` | Server-Protokolle | `rclone_typ` (`ftp`) | Rechner, Benutzer, Passwort |

Die Einträge der Art `s3`, `webdav`, `sftp` und `onedrive` sind Voreinstellungen der Arten, die es schon vorher gab;
sie funktionieren auch, wenn die Skripte auf dem Server älter sind. Die zwölf Einträge der Art `rclone_typ` brauchen ein
aktuelles `scripts/offsite-einrichten.sh` auf dem Server — fehlt es, steht der Eintrag ausgegraut da mit „Kommt mit dem
nächsten Update — „Skripte aktualisieren“ in der Karte.“ (siehe unten). „Anbieter löscht“ (Object Lock) gibt es nur
bei den S3-Einträgen; ob es gilt, entscheidet die Löschprobe. Backblaze B2 über die eigene Schnittstelle, Google Cloud
Storage und Azure löschen immer selbst („Server löscht“). „Microsoft OneDrive (Anmeldung)“ erscheint erst, wenn der
Hersteller die App bei Microsoft registriert hat; bis dahin sind 28 Einträge zu sehen.

Zugangsdaten werden nur angenommen, wenn sie keinen Befehl ausführen und keine Datei auf dem Server lesen können: Bei
Google Cloud Storage fügen Sie den **Inhalt** der JSON-Schlüsseldatei des Dienstkontos ein, nie einen Pfad.

**24 Stunden Wartezeit.** Ein neues Ziel, geänderte Zugangsdaten, das Umstellen auf „Server löscht“ und das Senken der
Aufbewahrung am Ziel werden erst nach 24 Stunden wirksam; bis dahin gilt der alte Stand, und die Karte zeigt „Wartet bis …“ (bei einem bestehenden Ziel „Änderung wartet bis …“). Sofort nach dem Beantragen geht eine E-Mail an **alle** aktiven Superadmins (wer, was, ab wann, an welchen
Rechner — keine Zugangsdaten); jeder von ihnen kann die Änderung in der Karte mit „Abbrechen“ stoppen. Die Wartezeit
soll verhindern, dass ein übernommenes Konto die Sicherungen unbemerkt an ein fremdes Ziel umleitet.

Sofort und ohne Wartezeit gehen: Pausieren und Fortsetzen, Entfernen (am Ziel wird dabei nichts gelöscht), die
Aufbewahrung erhöhen, der Modus „Anbieter löscht“ (nach bestandener Löschprobe), die Uhrzeit und „Jetzt hochladen“
(lädt an alle aktiven Ziele). Pausieren und Entfernen gehen trotzdem als Mail an alle Superadmins.

> **Ohne Mailversand geht das nicht.** Kann ConvoyPlan keine Mail an alle Superadmins schicken (SMTP nicht
> eingerichtet, oder eine Zustellung scheitert), lehnt das Portal alles mit Wartezeit ab („kein Mailversand“); die
> Karte verweist auf die E-Mail-Einstellungen. Dann bleibt der Weg über den Host-Befehl im nächsten Abschnitt — wer
> auf dem Server ist, braucht keine Bremse.

**Cloud-Laufwerke per `rclone authorize`.** Google Drive, Dropbox, OneDrive / SharePoint (Token), Box und pCloud
melden Sie ohne eigene App an: Der Assistent zeigt einen Befehl wie `rclone authorize "drive"` zum Kopieren und einen
Link zur [Installation von rclone](https://rclone.org/downloads/). Führen Sie ihn auf einem Rechner **mit Browser** aus
(nicht auf dem Server), melden Sie sich beim Anbieter an und fügen Sie die **ganze Ausgabe** in das Textfeld ein — den
Rahmentext („Paste the following …“) schneidet ConvoyPlan selbst ab. Übernommen werden nur `access_token`,
`token_type` und, falls vorhanden, `refresh_token` und `expiry`; das Token gilt wie jedes andere Geheimnis
(erneut anmelden, 24 Stunden Wartezeit, Mail an alle Superadmins). Bei OneDrive ermittelt ConvoyPlan das Laufwerk
selbst bei Microsoft; meldet der Assistent „Das Token ist abgelaufen“, führen Sie den Befehl erneut aus und fügen die
neue Ausgabe ein. Grenzen: Die gemeinsame App von rclone wird bei Google stark gedrosselt — für große Sicherungen bei
Google Drive oder Dropbox eine eigene OAuth-App anlegen und „Eigene Client-ID“ und „Eigenes Client-Secret“ ausfüllen;
der Assistent zeigt den Befehl dann mit beiden (`rclone authorize "drive" <ID> <Secret>`), damit Token und App
zusammenpassen. Firmen-Tenants können die App von rclone sperren. Ein pCloud-Token läuft nicht ab und hat deshalb kein
`refresh_token`.

**OneDrive per Gerätecode** („Microsoft OneDrive (Anmeldung)“): Die Karte zeigt einen Code und eine Adresse von
Microsoft, Sie melden sich dort an und bestätigen. Das Anmelde-Token sieht Ihr Browser dabei nie. Zwei Einschränkungen:
Bis der Hersteller die dafür nötige App bei Microsoft registriert hat (`docs/onedrive-entra-app.md`), bietet das Portal
diesen Weg nicht an; dann geht OneDrive im Portal per Token (oben) oder am Host mit `--art onedrive` (Client-ID,
Laufwerks-ID, Laufwerkstyp und Token, siehe Optionstabelle) oder `--art rclone` (unten). Und Firmenkonten können Apps
ohne verifizierten Herausgeber sperren — die Karte nennt es, wenn Microsoft die Zustimmung verweigert; dann den
Administrator des Mandanten bitten oder ein anderes Ziel wählen.

**Zugang ändern.** Bei Zielen der Art `rclone_typ` gibt es unter „Ändern“ den Knopf „Zugang ändern“ mit den Feldern des
Ziels; leer gelassene Felder bleiben, wie sie sind, Passwort und Salt der Verschlüsselung ebenso. Neue Zugangsdaten
verlangen erneutes Anmelden und warten 24 Stunden. Die Art eines Ziels wechselt dabei nicht — dafür ein neues Ziel
anlegen.

**Skripte aktualisieren.** Die neuen Ziele brauchen ein aktuelles `scripts/offsite-einrichten.sh` auf dem Server.
Ist die Sicherung eingebunden und sind die Skripte veraltet oder fehlen ihnen Ziele, zeigt die Karte „Skripte
aktualisieren“ und nennt, welche Ziele danach dazukommen. Nach erneutem Anmelden lädt der Updater `backup.sh`,
`offsite.sh`, `offsite-einrichten.sh` und `restore.sh` vom aktuellen Release seines Kanals — alle oder keines — und
legt sie mit den bisherigen Rechten ins Installationsverzeichnis; keine Wartezeit und keine Mail, denn es fließen keine
Daten ab, und die Dateien kommen nur vom offiziellen Release. Läuft gerade eine Sicherung, ein Upload, ein
Regionswechsel oder ein Update, lehnt das Portal ab; dann später erneut versuchen. Die Karte prüft danach alle paar
Sekunden, bis die neuen Ziele angeboten werden. Ist die Sicherung noch nicht eingebunden, lädt das Einbinden dieselben
Skripte; ohne den Knopf (älterer Updater, Quellbau-Variante) ist der Installer-Befehl aus der Karte der Weg.

##### Einrichten auf dem Server

Der Installer legt `scripts/offsite-einrichten.sh` und `scripts/offsite.sh` ins Installationsverzeichnis und nennt
das Einrichten am Ende. Wer kein Portal nutzen kann oder will (kein Mailversand, rclone-Ziel wie OneDrive ohne Portal-App), richtet auf dem
Server ein, mit Zugriff auf Docker (rclone läuft als Wegwerf-Container, auf dem Host wird nichts installiert). Das
Skript schreibt nach `offsite/ziele/<id>/` (Vorgabe `standard`, mit `--ziel <id>` ein anderes) und das Ziel gilt
**sofort**, ohne Wartezeit:

```bash
/opt/convoyplan/scripts/offsite-einrichten.sh
```

Ohne Optionen fragt es nach dem, was fehlt. Jede Frage gibt es als Option und als Umgebungsvariable (die Option
gewinnt); `--help` zeigt alle:

| Option | Umgebung | Bedeutung |
|---|---|---|
| `-y`, `--yes` | `OFFSITE_YES=1` | keine Rückfragen; fehlt ein Pflichtwert, bricht es ab |
| `--dir PFAD` | `CONVOYPLAN_DIR` | Installationsverzeichnis (Standard: das über dem Skript) |
| `--art s3\|rclone\|webdav\|sftp\|onedrive\|rclone_typ` | `OFFSITE_ART` | `s3` = S3-kompatibel (Standard), `rclone` = anderes rclone-Ziel (fertige Konfiguration oder `rclone config`), `webdav`, `sftp`, `onedrive` wie benannt, `rclone_typ` = ein Ziel der Tabelle oben mit der Art `rclone_typ` (nur über die Umgebung, siehe unten) |
| `--vorlage NAME` | `OFFSITE_VORLAGE` | Schlüssel aus der Tabelle oben, nur für die Anzeige im Portal (bei `rclone_typ` Standard: der Typ) |
| `--typen` | – | nennt die Typen von `rclone_typ`, die dieses Skript kennt, und endet |
| `--rc-typ TYP` | `OFFSITE_RC_TYP` | `rclone_typ`: Schlüssel des Ziels, z. B. `b2`, `gdrive`, `smb` |
| – | `OFFSITE_RC_OPTIONEN` | `rclone_typ`: base64 von Zeilen `option=<base64(wert)>`, **nur** über die Umgebung; nur die Optionen des Typs aus der Positivliste im Skript, ohne Zeilenumbruch im Wert |
| – | `OFFSITE_RC_BASIS` | `rclone_typ`: Ordner am Ziel, z. B. `bucket/convoyplan` (ohne `.` und `..`) |
| `--loeschen anbieter\|server` | `OFFSITE_LOESCHEN` | wer alte Kopien löscht; `anbieter` nur mit S3 (Standard dort) |
| `--ziel ID` | `OFFSITE_ZIEL` | Kennung des Ziels (`a–z`, `0–9`, `-`, höchstens 32 Zeichen; Standard `standard`) |
| `--tage N` | `OFFSITE_AUFBEWAHRUNG_TAGE` | Aufbewahrung in Tagen, bei `anbieter` = Sperrfrist des Buckets (Standard 30) |
| `--s3-endpoint URL` | `OFFSITE_S3_ENDPOINT` | Endpoint des Anbieters (leer = AWS) |
| `--s3-bucket NAME` | `OFFSITE_S3_BUCKET` | Bucket, optional mit Präfix: `bucket/präfix` |
| `--s3-region REGION` | `OFFSITE_S3_REGION` | optional |
| – | `OFFSITE_S3_ACCESS_KEY`, `OFFSITE_S3_SECRET_KEY` | Zugangsschlüssel, **nur** über die Umgebung (eine Option stünde in der Prozessliste) |
| `--remote-konfig DATEI` | `OFFSITE_REMOTE_KONFIG` | fertige rclone-Konfiguration mit genau einem Remote (für `--art rclone`) |
| `--webdav-url URL` | `OFFSITE_WEBDAV_URL` | WebDAV: Adresse (`https://…`) |
| `--webdav-vendor ART` | `OFFSITE_WEBDAV_VENDOR` | WebDAV: `nextcloud`, `owncloud` oder `other` (Standard) |
| `--webdav-user NAME` | `OFFSITE_WEBDAV_USER` | WebDAV: Benutzer |
| – | `OFFSITE_WEBDAV_PASS` | WebDAV: Passwort, **nur** über die Umgebung oder die Abfrage (ohne Anzeige) |
| `--sftp-host NAME` | `OFFSITE_SFTP_HOST` | SFTP: Rechnername |
| `--sftp-port N` | `OFFSITE_SFTP_PORT` | SFTP: Port (Standard 22) |
| `--sftp-user NAME` | `OFFSITE_SFTP_USER` | SFTP: Benutzer |
| `--sftp-pfad PFAD` | `OFFSITE_SFTP_PFAD` | SFTP: Ordner am Server (Standard `convoyplan`) |
| – | `OFFSITE_SFTP_PASS` **oder** `OFFSITE_SFTP_KEY_B64` | SFTP: Passwort oder base64 eines unverschlüsselten privaten Schlüssels (PEM); genau eines von beiden, **nur** über die Umgebung — interaktiv fragt das Skript nur das Passwort ab. Den Host-Key holt es mit `ssh-keyscan` und zeigt den Fingerabdruck (SHA256) zum Vergleich mit dem Server |
| `--onedrive-client-id ID` | `OFFSITE_ONEDRIVE_CLIENT_ID` | OneDrive: Client-ID der App |
| `--onedrive-drive-id ID` | `OFFSITE_ONEDRIVE_DRIVE_ID` | OneDrive: Laufwerks-ID |
| `--onedrive-drive-type TYP` | `OFFSITE_ONEDRIVE_DRIVE_TYPE` | OneDrive: `personal`, `business` oder `documentLibrary` |
| – | `OFFSITE_ONEDRIVE_TOKEN` | OneDrive: Token als einzeiliges JSON (`access_token`, `refresh_token`, `expiry`), **nur** über die Umgebung oder die Abfrage (ohne Anzeige) |
| – | `OFFSITE_CRYPT_PASSWORT`, `OFFSITE_CRYPT_SALT` | Passwort und Salt wiederverwenden (mindestens 16 Zeichen, ohne Leerzeichen); liegt am Ziel schon eine Kopie, sind beide Pflicht |

Jede Art außer S3 zusammen mit `--loeschen anbieter` lehnt das Skript ab: Object Lock gibt es nur bei S3. Mit `--yes` müssen die Pflichtwerte der gewählten Art als Option oder Umgebung vorliegen; ohne `--yes` fragt das Skript fehlende Werte ab.

Ohne Rückfragen, etwa für S3 mit Object Lock:

```bash
read -rs OFFSITE_S3_SECRET_KEY && export OFFSITE_S3_SECRET_KEY
export OFFSITE_S3_ACCESS_KEY=…
/opt/convoyplan/scripts/offsite-einrichten.sh --yes \
  --s3-endpoint https://s3.example.com --s3-bucket convoyplan-kopie --tage 30
```

Ein Ziel der Art `rclone_typ`, etwa Backblaze B2 über die eigene Schnittstelle: Die Optionen tragen die rclone-Namen
(bei B2 `account` und `key`), jede einzeln base64-kodiert, die ganze Liste noch einmal. Welche Optionen ein Typ kennt,
steht in der Positivliste oben im Skript (Block `RC-REGISTER`); alles andere lehnt es ab.

```bash
b64() { printf '%s' "$1" | base64 -w0; }
read -rs B2_KEY
export OFFSITE_RC_OPTIONEN="$(printf 'account=%s\nkey=%s\n' "$(b64 'IhreKeyID')" "$(b64 "$B2_KEY")" | base64 -w0)"
export OFFSITE_RC_BASIS=mein-bucket/convoyplan
/opt/convoyplan/scripts/offsite-einrichten.sh --yes --art rclone_typ --rc-typ b2 --ziel b2
```

Was das Skript tut, in dieser Reihenfolge:

1. Es erzeugt **Passwort und Salt** für die Verschlüsselung (32 Zeichen), wenn keine mitgegeben wurden.
2. Es prüft das Ziel: Liegt unter `<bucket[/präfix]>/sicherungen` schon etwas (frühere Einrichtung), bricht es ab — mit neuen
   Schlüsseln wäre die alte Kopie nicht mehr lesbar. Dann einen anderen Bucket oder Präfix wählen, oder **Passwort und
   Salt** der alten Einrichtung über `OFFSITE_CRYPT_PASSWORT` und `OFFSITE_CRYPT_SALT` mitgeben — beide, denn mit nur
   einem würde der andere neu erzeugt. Das Skript prüft außerdem, dass sich die vorhandenen Namen damit entschlüsseln
   lassen; ein Tippfehler in einem der Werte bricht ab, bevor etwas gespeichert wird.
3. **Probe**: Eine kleine Datei geht hoch und wieder herunter, der Inhalt muss gleich sein. Sie liegt unter
   `<bucket[/präfix]>/.probe/`, neben den Sicherungen, nicht darin.
4. Bei `anbieter` die **Löschprobe**: Es versucht, genau die hochgeladene Version der Probe endgültig zu löschen. Das
   muss der Anbieter ablehnen, und die Version muss danach noch da sein. Lässt sie sich löschen, fehlt am Bucket die
   Standard-Sperrfrist — dann bricht das Skript ab und speichert nichts („Sperrfrist am Bucket einstellen … oder mit
   `--loeschen server` einrichten“). Ist das Ergebnis nicht eindeutig (etwa ein Bucket ohne Versionierung, oder der
   Löschversuch scheiterte an einem Netz- oder Serverfehler statt an der Sperre), ebenso — dann später erneut versuchen.
   Die Probe bleibt bis zum Ende der Sperrfrist liegen; die Lifecycle-Regel räumt sie danach mit ab. Bei `server`
   wird sie gleich wieder gelöscht.
5. Es zeigt **Passwort und Salt einmal** an, dazu den Abschnitt `[convoyplan-offsite]` der `rclone.conf` zum
   Aufheben, und verlangt zur Bestätigung die letzten vier Zeichen des Passworts. Mit `--yes` gibt es beide nur aus.
6. Erst dann schreibt es `<Installation>/offsite/ziele/<id>/rclone.conf` und `ziel.env` (Rechte 600, Verzeichnis
   700). Scheitert vorher etwas, bleibt nichts zurück.

Ist unter dieser Kennung schon ein Ziel eingerichtet, ändert das Skript nichts; für ein weiteres Ziel eine andere
Kennung nehmen. Eine Einrichtung aus der Zeit vor den Zielen (`offsite/rclone.conf` und `offsite.env`) gilt weiter als
Ziel `standard` und wird beim ersten Aufruf des Skripts oder bei der ersten Änderung im Portal nach `ziele/standard/`
umgezogen. Zum Neueinrichten das Ziel beiseite legen (umbenennen, nicht löschen).

**Passwort und Salt getrennt vom Server aufbewahren** (Passwortmanager, Tresor), am besten auch die `rclone.conf`.
Ohne Passwort und Salt ist die Kopie wertlos — gerade dann, wenn der Server weg ist. Die Konfiguration liegt nur
auf dem Server und **nicht** in der Sicherung; das Portal und die API zeigen sie nie an (auch nicht die, die Sie
über das Portal angelegt haben).

##### OneDrive und andere rclone-Ziele

Für die Cloud-Laufwerke der Tabelle oben reicht im Portal das Token aus `rclone authorize` (siehe „Cloud-Laufwerke per
`rclone authorize`“). Für alle anderen Ziele, die rclone kennt, bleibt der Weg auf dem Server: Mit `--art rclone` startet das Skript `rclone config` im Container. Dort genau ein Remote anlegen (`n`, Name
beliebig, Typ z. B. `onedrive`) und mit `q` beenden. Hat der Server keinen Browser: bei „Use web browser to
automatically authenticate?“ mit `n` antworten, auf einem Rechner mit Browser und rclone

```bash
rclone authorize "onedrive"
```

ausführen und das ausgegebene Token im Server-Terminal einfügen. Wer das Remote schon anderswo angelegt hat, gibt
die Datei mit `--remote-konfig` mit (genau ein Abschnitt; er wird als `convoyplan-ziel` übernommen). Die Kopie liegt
dann im Ordner `convoyplan/sicherungen` des Ziels. Solche Ziele können nur `server`. rclone erneuert den
Anmelde-Token selbst und schreibt ihn in die `rclone.conf` zurück.

##### Was hochgeladen wird und wann

Nach jeder erfolgreichen Sicherung lädt `backup.sh` hoch (`scripts/offsite.sh`), erst wenn die Sicherung selbst
fertig ist; im Portal startet „Jetzt hochladen“ denselben Lauf. Hochgeladen werden alle **vollständigen** Ordner,
die jünger als die Aufbewahrung sind und auf dem Ziel noch fehlen — ein ausgefallener Upload wird beim nächsten Mal
nachgeholt. Das `status.json` eines Ordners geht als letzte Datei hinaus; ein abgebrochener Ordner gilt deshalb als
fehlend. Bei `server` löscht der Lauf danach auf dem Ziel, was älter als die Aufbewahrung ist.

Ein Fehler beim Upload ändert nichts an der lokalen Sicherung, er steht aber im Portal. Der erste Upload kann über
eine langsame Leitung Stunden dauern. Der Server (bzw. der Updater-Container für „Jetzt hochladen“) braucht Zugang
nach außen zum Ziel.

**Automatische Updates warten auf einen laufenden Upload**, höchstens sechs Stunden (`OFFSITE_HOLD_MAX`, 21600
Sekunden; das Portal rechnet mit demselben Wert). Ein von Hand ausgelöstes Update wartet **nicht** — anders als beim
Backup; es kann einen laufenden Upload abbrechen, und der nächste Lauf holt den Ordner nach. Ein so abgebrochener
Upload steht im Portal sofort als „abgebrochen“, nicht erst nach sechs Stunden, und hält danach nichts mehr auf.

##### Im Portal

Die Karte **Admin → System → Sicherung** hat einen Abschnitt „Kopie außer Haus“: je Ziel der Eintrag aus der Tabelle
oben (z. B. Wasabi, Google Drive; bei Zielen von vor dem Register die Art, z. B. S3 — nie Bucket, Pfad oder Zugang), Aufbewahrung, die Schutzstufe im Wortlaut oben, die letzte Übertragung und
die letzte erfolgreiche.

| Anzeige | Bedeutung |
|---|---|
| „Keine Kopie außer Haus eingerichtet“ | Kein Ziel eingerichtet, `scripts/offsite.sh` fehlt (Installer erneut ausführen) oder die Sicherung ist nicht eingebunden. Ein Hinweis, keine Warnung. |
| ● ok | Letzte erfolgreiche Übertragung jünger als 48 Stunden |
| läuft | Ein Upload läuft gerade |
| veraltet | Noch keine erfolgreiche Übertragung, oder die letzte ist älter als 48 Stunden |
| gescheitert | Der letzte Upload ist fehlgeschlagen (die Meldung nennt den Schritt) oder abgebrochen: Er läuft seit über sechs Stunden (`OFFSITE_HOLD_MAX`), oder der Vorgang ist gestorben, etwa weil ein Update den Updater ersetzt hat — dann sofort, und der nächste Lauf holt nach |

„veraltet“ und „gescheitert“ setzen den Hinweis am Reiter System. Die Schutzstufe ist eine Aussage der Einrichtung:
Das Portal prüft Object Lock nicht erneut, denn jede Probe bliebe für die Dauer der Sperrfrist liegen. Was beim
Upload genau passiert ist, steht im Protokoll: nach dem Backup des Timers in `journalctl -u convoyplan-backup.service`,
nach „Jetzt sichern“ in `/update_status/backup.log` und nach „Jetzt hochladen“ in `/update_status/offsite.log` im
Updater (`docker compose exec updater cat /update_status/offsite.log`).

##### Wiederherstellen aus der Kopie

Bewusst nicht im Portal, wie beim Backup. Gebraucht werden **Passwort und Salt** und ein Zugang zum Ziel — den gibt
es notfalls neu beim Anbieter; die alte `rclone.conf` ist nicht zwingend nötig. Auf einem neuen Server zuerst
ConvoyPlan installieren und die aufbewahrte `.env` zurücklegen, dann:

```bash
# Arbeitsverzeichnis nur für root
sudo install -d -m 700 /root/offsite-zurueck
# rclone wie in scripts/offsite.sh (dort steht RCLONE_IMAGE, dieselbe Fassung nehmen)
IMG=rclone/rclone:1.76.1
rc() { sudo docker run --rm -i -v /root/offsite-zurueck:/config/rclone \
  -v /opt/convoyplan/backups:/data -e RCLONE_CONFIG=/config/rclone/rclone.conf "$IMG" "$@"; }

# Passwort und Salt in die Form bringen, die rclone.conf erwartet (je einmal)
printf '%s\n' 'PASSWORT' | sudo docker run --rm -i "$IMG" obscure -
printf '%s\n' 'SALT'     | sudo docker run --rm -i "$IMG" obscure -
```

Dann `/root/offsite-zurueck/rclone.conf` anlegen (oder die aufbewahrte dorthin kopieren). Für S3, mit neuem oder
altem Zugang:

```ini
[convoyplan-ziel]
type = s3
provider = Other
env_auth = false
access_key_id = …
secret_access_key = …
endpoint = https://s3.example.com
no_check_bucket = true

[convoyplan-offsite]
type = crypt
remote = convoyplan-ziel:convoyplan-kopie/sicherungen
filename_encryption = standard
directory_name_encryption = true
password = <Ausgabe von obscure für das Passwort>
password2 = <Ausgabe von obscure für das Salt>
```

`remote` ist `convoyplan-ziel:<bucket[/präfix]>/sicherungen`, bei OneDrive und anderen rclone-Zielen
`convoyplan-ziel:convoyplan/sicherungen`; den Abschnitt `[convoyplan-ziel]` legt dann `rclone config` an (wie oben,
mit `RCLONE_CONFIG` auf diese Datei). Der Abschnitt `[convoyplan-offsite]`, den die Einrichtung zum Aufheben
ausgegeben hat, passt unverändert. Danach:

```bash
rc lsf convoyplan-offsite:                                       # Ordner mit Klarnamen
rc copy convoyplan-offsite:20261202-031500 /data/20261202-031500 # einen Ordner holen
sudo /opt/convoyplan/scripts/restore.sh /opt/convoyplan/backups/20261202-031500
```

Zeigt `lsf` nichts, obwohl am Ziel Dateien liegen, passen Passwort oder Salt nicht: crypt überspringt Namen, die es
nicht entschlüsseln kann, ohne Fehler.

Hat jemand bei `anbieter` die Dateien „gelöscht“, liegen über ihnen nur Löschmarker; die gesperrten Versionen sind
noch da. rclone liest mit `--s3-version-at` den Stand eines früheren Zeitpunkts, etwa
`rc lsf --s3-version-at "2026-12-01 00:00:00" convoyplan-offsite:` und ebenso bei `copy`.

##### Gut zu wissen

- **Windows**: Der Installer für Windows richtet weder den Backup-Timer noch die Kopie außer Haus ein; die
  Einrichtung im Portal gibt es dort nicht.
- **Echte Anbieter**: Object Lock und OneDrive sind nur im Betrieb gegen echte Anbieter geprüft, nicht in der
  automatischen Prüfung des Projekts. Melden Sie, wenn sich ein Anbieter anders verhält.
- **rclone-Fassung**: Das Image steht in `scripts/offsite.sh` fest, mit Tag und Digest. Es wird nicht automatisch
  aktualisiert, sondern mit einem Release von ConvoyPlan (der Installer bringt das neue `offsite.sh` mit).
- **Deinstallation** mit `--delete-data` löscht auch `offsite/` samt `rclone.conf`; die Kopie am Ziel bleibt.
- **Höhere Ansprüche**: Am besten schützt eine Kopie, die ein **zweiter Rechner** abholt (etwa per `rsync` über SSH),
  ohne dass der Server einen Zugang zu ihm hat. Das gehört nicht zu ConvoyPlan, und das Portal sieht es nicht.

### Deinstallation

`scripts/uninstall.sh` (Linux, macOS) und `scripts/uninstall.ps1` (Windows) sind
das Gegenstück zum Installer. Ohne Optionen fragen sie nach:

```bash
curl -fsSL https://convoyplan.de/uninstall.sh | bash
```

```powershell
irm https://convoyplan.de/uninstall.ps1 | iex
```

Standard ist die zurückhaltende Seite:

| Was | Standard | Option (Umgebung) |
|---|---|---|
| Container, Netz, Hilfscontainer des Updaters | entfernt | – |
| systemd-Units (Watchdog, Backup-Timer, [Image-Aufräumer](Auto-Updater#alte-images-aufräumen)) | entfernt, wenn sie zu diesem Verzeichnis gehören | – |
| hosts-Eintrag des Installers | entfernt (nur die Zeile mit `# ConvoyPlan (Installer)`) | – |
| ConvoyPlan-Images (`ghcr.io/retttechsolutions/convoyplan/*`) | entfernt | `--keep-images` (`CONVOYPLAN_KEEP_IMAGES=1`) |
| Datenbank, Uploads, Zertifikate, Routing-Graph, Installationsverzeichnis samt `.env` | **bleiben** | `--delete-data` (`CONVOYPLAN_DELETE_DATA=1`) |
| Backups | **bleiben**, auch mit `--delete-data` | `--delete-backups` (`CONVOYPLAN_DELETE_BACKUPS=1`) |

Bleiben die Daten, nimmt ein erneuter Lauf des Installers mit demselben
Verzeichnis sie wieder auf. Wer im Dialog die Daten löschen will, tippt zur
Bestätigung die Domain der Instanz ein. Ohne Rückfragen:

```bash
curl -fsSL https://convoyplan.de/uninstall.sh \
  | bash -s -- --yes --dir /opt/convoyplan --delete-data
```

Fremde Images (PostGIS, Caddy, Alpine) bleiben liegen, weil andere Anwendungen
sie nutzen können; `docker image prune -a` räumt sie ab, wenn nichts sie mehr
braucht. Gehört das Docker-Projekt zu einer Installation in einem anderen
Verzeichnis als dem angegebenen, bricht das Skript ab und nennt das richtige.

> ℹ️ Frühere Fassungen von `uninstall.sh` ließen den Image-Aufräumer
> (`convoyplan-image-prune.timer`) stehen; er wirkt auf den ganzen Docker-Host. Ist er
> noch da (`systemctl list-timers 'convoyplan-*'`), von Hand entfernen:
> `sudo systemctl disable --now convoyplan-image-prune.timer` und danach
> `sudo rm /etc/systemd/system/convoyplan-image-prune.{service,timer}`.

> ⚠️ **Mit `--delete-data` ist auch die `.env` weg.** Wer die Backups später
> einspielen will, kopiert sie vorher weg — sonst fehlt das `JWT_SECRET`.

---

## Setup-Wizard

Beim ersten Aufruf leitet die Anwendung automatisch auf `/setup` weiter. Der
fünfstufige Wizard führt durch:

1. **Superadmin-Account**: E-Mail-Adresse und Passwort festlegen.
2. **Erste Organisation**: Org-Name und Org-Code anlegen (URL-Slug, 4–8 Zeichen). Der Slug wird Teil aller org-spezifischen URLs (`/o/[slug]/plan/`, `/o/[slug]/admin/`).
3. **Domain und SSL**: Serverdomain (FQDN) eingeben und TLS-Modus wählen:
   - **Let's Encrypt**: automatisches öffentliches Zertifikat
   - **Eigenes Zertifikat**: PEM-Datei hochladen
   - **Interne Zertifizierungsstelle**: HTTPS über Caddys eigene CA, für Server ohne Erreichbarkeit aus dem Internet (siehe [HTTPS im internen Netz](#https-im-internen-netz))

   Domain, E-Mail und TLS-Modus sind aus dem Installer vorausgefüllt.
4. **Branding** (optional): App-Name, Farben und Logo anpassen. Lässt sich überspringen und ist später im Admin-Bereich erreichbar.
5. **Abschluss**: Caddy wird live neu geladen, danach geht es direkt zur Anmeldung unter `https://<DOMAIN>/o/[slug]/login`.

Den Lizenzschlüssel danach im Admin-Bereich unter **System → Lizenz** eintragen.
Ohne Schlüssel läuft die Instanz im Demo-Modus (siehe
[Lizenz und Demo-Modus](Lizenz-und-Demo-Modus)).

---

## Manuelle Installation (ohne Installer)

Nur nötig, wenn der Installer nicht in Frage kommt. Er ist ein Shell-Skript und
macht nichts anderes als die Schritte hier. Ein Repository-Klon wird auch hier
nicht gebraucht:

```bash
mkdir -p ~/convoyplan/caddy && cd ~/convoyplan
# Vom letzten Release, nicht von main: die Images (:latest) gehören zu ihm.
TAG=$(curl -sf https://api.github.com/repos/RettTechSolutions/ConvoyPlan/releases/latest | sed -nE 's/.*"tag_name": *"([^"]+)".*/\1/p')
RAW=https://raw.githubusercontent.com/RettTechSolutions/ConvoyPlan/$TAG
curl -sSfL $RAW/docker-compose.yml -o docker-compose.yml
curl -sSfL $RAW/caddy/entrypoint.sh -o caddy/entrypoint.sh
curl -sSfL $RAW/.env.example        -o .env
chmod +x caddy/entrypoint.sh
chmod 600 .env
```

In der `.env` mindestens setzen:

| Variable | Wert |
|---|---|
| `POSTGRES_PASSWORD` | eigenes Passwort. Ohne Wert startet Compose gar nicht. |
| `JWT_SECRET` | `openssl rand -hex 32`. Mit dem Platzhalter startet das Backend nicht. |
| `DOMAIN`, `ACME_EMAIL` | FQDN bzw. E-Mail für Let's Encrypt |
| `STACK_FILE_PATH` | absoluter Pfad dieser `docker-compose.yml`, z. B. `/home/<user>/convoyplan/docker-compose.yml` (für den Auto-Updater) |
| `CADDY_ENTRYPOINT_PATH` | absoluter Pfad von `caddy/entrypoint.sh` |
| `COMPOSE_PROJECT_NAME` | `convoyplan` |

Dazu nach Bedarf Region und Speicher (`OSM_DOWNLOAD_URL`, `OSM_FILENAME`,
`JAVA_OPTS`, Werte siehe [Voraussetzungen](#voraussetzungen)). Danach:

```bash
docker compose pull
docker compose up -d
```

und den Setup-Wizard unter `https://<DOMAIN>/setup` aufrufen.

---

## Portainer

Portainer kann denselben Stack betreiben. Die Images liegen in der GitHub
Container Registry:

| Variable | Wert |
|---|---|
| `BACKEND_IMAGE` | `ghcr.io/retttechsolutions/convoyplan/backend:latest` |
| `FRONTEND_IMAGE` | `ghcr.io/retttechsolutions/convoyplan/frontend:latest` |
| `GRAPHHOPPER_IMAGE` | `ghcr.io/retttechsolutions/convoyplan/graphhopper:latest` |
| `UPDATER_IMAGE` | `ghcr.io/retttechsolutions/convoyplan/updater:latest` |
| `REGION_MERGE_IMAGE` | `ghcr.io/retttechsolutions/convoyplan/osmium:latest` |
| `MEDIEN_IMAGE` | `ghcr.io/retttechsolutions/convoyplan/medien:latest` |
| `POSTGRES_PASSWORD` | sicheres Datenbankpasswort (Pflicht) |
| `JWT_SECRET` | mit `openssl rand -hex 32` erzeugen (Pflicht) |
| `DOMAIN` / `ACME_EMAIL` | FQDN bzw. E-Mail für Let's Encrypt |

Caddy bindet `caddy/entrypoint.sh` per Bind-Mount ein (`CADDY_ENTRYPOINT_PATH`,
Standard `./caddy/entrypoint.sh`). Bei einem reinen Web-Editor-Stack liegt die
Datei nicht neben der Compose-Datei. Dann muss sie auf dem Host abgelegt und
`CADDY_ENTRYPOINT_PATH` auf diesen absoluten Pfad gesetzt werden.

> **Hinweis:** Der `updater` braucht die Compose-Datei auf dem Host
> (`STACK_FILE_PATH`). In Portainer übernimmt sonst Portainers eigener
> Stack-Update-Mechanismus das Deployment neuer Images.

---

## Konfiguration

Eine vollständige Vorlage liegt in `.env.example`. Die wichtigsten Variablen:

### Datenbank

| Variable | Beschreibung |
|---|---|
| `POSTGRES_USER` | Datenbankbenutzer |
| `POSTGRES_PASSWORD` | Datenbankpasswort – in Produktion zwingend ändern |
| `POSTGRES_DB` | Datenbankname |

### Backend

| Variable | Standard | Beschreibung |
|---|---|---|
| `DATABASE_URL` | *(aus POSTGRES_\* zusammengesetzt)* | PostgreSQL/PostGIS-Verbindung |
| `APP_ENV` | `production` | `production` erzwingt einen starken `JWT_SECRET` (Fail-Closed); `development` lockert die Prüfung für lokale Arbeit |
| `JWT_SECRET` | *(kein sicherer Default)* | Signaturschlüssel für JWTs – in Produktion zwingend ≥ 32 Zeichen; sonst **startet das Backend nicht** |
| `JWT_ALGORITHM` | `HS256` | JWT-Algorithmus |
| `JWT_EXPIRE_MINUTES` | `10080` | Token-Ablaufzeit in Minuten (7 Tage) |
| `GRAPHHOPPER_URL` | `http://graphhopper:8989` | URL der Routing-Engine |
| `APP_BASE_URL` | `https://convoyplan.example.com` | Öffentliche App-Origin (Fallback für CORS in Produktion) |
| `CORS_ORIGINS` | *(leer)* | Komma-getrennte Allowlist oder `*`; leer = App-Origin aus `APP_BASE_URL`. `*` nur in Entwicklung |
| `NODE_ID` | *(Hostname des Containers)* | Name dieses Servers in der [Systemübersicht](Systemuebersicht#live-verbindungen-und-knoten) und in `/health`. Auf einem einzelnen Server ohne Belang; mehrere Backends hinter einem Load Balancer werden noch nicht unterstützt |
| `COMPANION_FASSUNG_URL` | `https://raw.githubusercontent.com/RettTechSolutions/ConvoyPlan/app-fassung/companion.json` | Woher die Instanz die neueste Fassung der Begleit-App erfährt, höchstens stündlich, für den [Update-Hinweis](Live-Tracking#update-hinweis-in-der-begleit-app) in der App. Leer (`COMPANION_FASSUNG_URL=`) = kein Hinweis, etwa ohne Verbindung nach draußen |

Sicheren JWT-Secret generieren (die Installer tun das automatisch):

```bash
openssl rand -hex 32
```

> ⚠️ In Produktion (`APP_ENV=production`, Default) verweigert das Backend den Start, wenn `JWT_SECRET` leer, der Platzhalter oder kürzer als 32 Zeichen ist (Fail-Closed).

### SSL / Caddy

| Variable | Beschreibung |
|---|---|
| `DOMAIN` | Serverdomain (z. B. `convoy.example.com`), Standard: `localhost` |
| `ACME_EMAIL` | E-Mail für Let's Encrypt |
| `CADDY_TLS_CERT` | Pfad zum PEM-Zertifikat (optional, für eigene Zertifikate) |
| `CADDY_TLS_KEY` | Pfad zum PEM-Schlüssel (optional, für eigene Zertifikate) |
| `CADDY_TLS_MODE` | `internal` = Caddys eigene CA vor der Ersteinrichtung (siehe [HTTPS im internen Netz](#https-im-internen-netz)); leer = Let's Encrypt |
| `ADDITIONAL_HOSTS` | Weitere Namen der Instanz (IP, `.local`, zweiter DNS-Eintrag), Komma oder Leerzeichen getrennt; siehe [Unter weiteren Namen erreichbar](#unter-weiteren-namen-erreichbar) |
| `HTTP_PORT` | Externer HTTP-Port, Standard: `80` |
| `HTTPS_PORT` | Externer HTTPS-Port, Standard: `443` |

### GraphHopper

| Variable | Standard | Beschreibung |
|---|---|---|
| `OSM_DOWNLOAD_URL` | `https://download.geofabrik.de/europe/dach/dach-latest.osm.pbf` | Download-URL der OSM-PBF-Datei |
| `OSM_FILENAME` | `dach-latest.osm.pbf` | Dateiname im persistenten OSM-Volume |
| `JAVA_OPTS` | `-Xmx8g -Xms1g -XX:+UseG1GC` | JVM-Speicherkonfiguration für den **Graph-Import** |
| `GH_DATAACCESS` | `MMAP` | Speicherzugriff des laufenden Routing-Servers: `MMAP` (Graph im Seitencache des Kernels, JVM bleibt klein) oder `RAM_STORE` (Graph komplett im Java-Heap) |
| `GH_SERVER_JAVA_OPTS` | *(leer = Standard)* | Zusätzliche JVM-Optionen nur für den Server; Standard gibt ungenutzten Heap im Leerlauf zurück und beendet die JVM bei `OutOfMemoryError` |
| `GH_LM` | `true` | Landmarks (LM) für schnelleres Routing langer Strecken; `false` schaltet sie ab |
| `GRAPHHOPPER_TIMEOUT_S` | `180` | Frist einer Routenanfrage in Sekunden. Sehr lange Routen über mehrere Länder brauchen deutlich länger als früher fest eingestellte 30 s; bei Überschreitung meldet ConvoyPlan eine Zeitüberschreitung (504) statt „Routing-Dienst nicht verfügbar" |

> Richtwerte: DACH `-Xmx8g`, Deutschland `-Xmx6g`, Bayern `-Xmx3g`, Berlin `-Xmx1g`.
> Sie gelten für den Import. Im Betrieb liegt der Graph mit `GH_DATAACCESS=MMAP`
> im Seitencache statt im Heap — der Speicher wird also nur belegt, solange
> er nicht anderweitig gebraucht wird, und die JVM bleibt deutlich unter `-Xmx`.
> Wer genug RAM hat und die Einlesezeit nach einem Neustart vermeiden will,
> setzt `GH_DATAACCESS=RAM_STORE`. MMAP blendet den Graphen in 1-MB-Segmenten
> ein; ein 14-GB-Graph braucht damit rund 14 000 Mappings, der Linux-Standard
> `vm.max_map_count=65530` reicht also bis weit über 50 GB Graph.

> **Landmarks:** Zum Graphen rechnet GraphHopper Landmarks, die lange Routen bei
> „schnell" und „standard" gut doppelt so schnell machen (gemessen auf
> Österreich: 682 km in 3,7 s statt 6,5 s). Das kostet nach dem Import einen
> zweiten Lauf etwa derselben Dauer und 64 Byte je Knoten auf der Platte und
> im Seitencache — für Österreich 262 MB zu 421 MB Graph. Der Heap des Imports
> reicht dafür; neu gebaut wird nichts: Nach dem Update rechnet jede
> Installation die Landmarks einmal zu ihrem vorhandenen Graphen nach, während
> der Zeit pausiert das Routing (Statusseite und Admin-Panel zeigen den Aufbau).
> Scheitert die Rechnung, etwa am Speicher, routet GraphHopper ohne LM weiter
> wie bisher. Einen neuen Versuch (etwa nach mehr Heap in `JAVA_OPTS`) startet,
> wer `.lm_gescheitert` im Graph-Volume löscht und GraphHopper neu startet.

> **Regionswechsel:** Die Variablen hier gelten nur für den **Erststart**. Zum
> Wechseln der Kartenregion im laufenden Betrieb gibt es seit `2026.4.0` die
> Karte „Kartenregion" im Admin-Panel unter **System** — dort mit
> Vorabschätzung von Speicher-, Platten- und Zeitbedarf, Live-Fortschritt und
> ohne nennenswerten Routing-Ausfall (der neue Graph entsteht neben dem
> laufenden). Seit `2026.5.0` lassen sich dort auch **mehrere** Regionen
> gleichzeitig wählen; sie werden zu einer Karte zusammengeführt, sodass
> Routen über die Ländergrenzen hinweg funktionieren.
>
> Die aktive Region liegt danach in `/data/osm/.region` im `osm_data`-Volume
> und hat Vorrang vor den Variablen aus der `.env` — so überlebt sie ein
> `docker compose up`. Wer die Variablen hier nachträglich ändert, ändert
> deshalb **nichts** an einer bereits per Panel gewechselten Installation.
>
> Der Umriss auf der Karte — die Maske, die alles außerhalb des routbaren
> Gebiets abdunkelt — folgt der aktiven Region automatisch: Das Backend leitet
> ihn unter `GET /api/region/outline` aus `.region` und den Geometrien des
> Geofabrik-Index ab. Bis `2026.5.2` war er eine mitgelieferte DACH-Datei und
> musste von Hand getauscht werden; wer das früher getan hat, braucht dafür
> jetzt nichts mehr zu tun.
>
> Bei einer aus mehreren Regionen zusammengesetzten Karte nennt die Karte
> „Kartenregion" unter **Aktuelle Region** zusätzlich die einzelnen
> Bestandteile — praktisch, um nach einem Wechsel nachzuvollziehen, welche
> Länder/Gebiete tatsächlich geladen sind, statt das nur am kryptischen
> `merged-<hash>.osm.pbf`-Dateinamen abzulesen. Bei nur einer Region entfällt
> die Zeile, da der Dateiname (z. B. `dach-latest.osm.pbf`) die Auskunft
> bereits enthält.
>
> Wer eine geladene Karte nur **ergänzen** will, nimmt „Region erweitern"
> statt „Region wechseln": Die Auswahl beginnt dann mit allen Bestandteilen der
> geladenen Karte, Suche und Schnellauswahl fügen hinzu. Gebaut wird trotzdem
> eine vollständig neue Karte aus allen Bestandteilen — Download und Import
> umfassen also auch die schon vorhandenen Länder.
>
> **Wartungsmodus und Terminierung:** Seit `2026.6.0` lässt sich beim Wechsel
> die Option „Routing während des Imports pausieren" aktivieren. GraphHopper
> wird dabei angehalten, **bevor** der Graph gebaut wird, statt erst danach —
> sein Speicher steht damit dem Import zur Verfügung, wodurch große
> kombinierte Karten auf Maschinen mit knappem Arbeitsspeicher überhaupt erst
> baubar werden. Der Preis: keine Routenplanung, bis der Wechsel durch ist.
> Zusätzlich lässt sich unter „Startzeitpunkt" ein Termin für den Wechsel
> setzen (höchstens 30 Tage voraus, in der Vergangenheit abgelehnt) — sinnvoll
> in Kombination mit pausiertem Routing, wenn der Ausfall in eine
> nutzungsarme Zeit fallen soll. Ein geplanter Wechsel übersteht einen
> Neustart des Updaters und lässt sich bis zum Anlauf abbrechen; ohne Termin
> startet der Wechsel sofort. Die Speicherprüfung läuft dabei vor dem
> Download, nicht erst nach zwölf Minuten Import.
>
> **Abbruch:** Ein abgebrochener Wechsel wird als **„Abgebrochen"** gemeldet,
> nicht als „Fehlgeschlagen" — der Unterschied ist der zwischen einer erfüllten
> Absicht und einer Störung. Die bisherige
> Region läuft in beiden Fällen unverändert weiter. Abbrechen lässt sich bis
> einschließlich Phase 3 (Graph-Bau); ab dem Schwenk ist kein Abbruch mehr
> vorgesehen.
>
> **Neue Geofabrik-Adressen (seit November 2026):** Geofabrik legt jede Region
> in ein eigenes Verzeichnis, z. B.
> `europe/germany/berlin/berlin-latest.osm.pbf` statt
> `europe/germany/berlin-latest.osm.pbf`; die alte Adresse liefert 404. Eine
> Adresse im alten Schema — in der `.env`, in `.region` oder in einem geplanten
> Wechsel — wird automatisch auf das neue gehoben, auch eine von Hand
> eingegebene eigene URL. Der Dateiname der Region bleibt gleich, ein Update
> baut deshalb **keinen** Graphen neu. Zu tun ist nichts.
>
> **Wenn Geofabrik hakt:** Die Größenabfrage vor dem Wechsel läuft für alle
> Bestandteile gleichzeitig und wiederholt einen Fehlversuch zweimal (1 s, 3 s
> Pause). Bleibt sie erfolglos, nennt die Meldung die betroffene Region. Sie
> betrifft ausschließlich die Vorab-Rechnung — die geladene Karte und das
> Routing sind davon nicht berührt.

### Sicherheit und Datenschutz

| Variable | Standard | Beschreibung |
|---|---|---|
| `MFA_ENCRYPTION_KEY` | *(aus `JWT_SECRET` abgeleitet)* | Fernet-Schlüssel zur Verschlüsselung der TOTP-Secrets at-rest. Rotation von `JWT_SECRET` macht ohne eigenen Schlüssel bestehende MFA-Secrets unlesbar |
| `PASSWORD_BREACH_CHECK_ENABLED` | `true` | Abgleich neuer Passwörter gegen Have-I-Been-Pwned (k-Anonymity, fail-open). Für Air-Gapped-Setups auf `false` |
| `CSP_ENFORCE` | `false` | Content-Security-Policy erzwingen (Default: Report-Only, bricht die UI nicht) |
| `QUOTA_ROUTING_PER_HOUR` | `240` | Stundenbudget für Routenberechnungen (GraphHopper) je angemeldetem Benutzer. `0` = Drossel aus |
| `QUOTA_ROUTING_DEMO_PER_HOUR` | `40` | Dasselbe für Demo-Sitzungen (zusätzlich pro IP gezählt) |
| `QUOTA_GEOCODE_PER_HOUR` | `600` | Stundenbudget für die Adresssuche (HERE/Photon) je Benutzer |
| `QUOTA_GEOCODE_DEMO_PER_HOUR` | `100` | Dasselbe für Demo-Sitzungen |
| `QUOTA_TRAFFIC_PER_HOUR` | `600` | Stundenbudget für die Live-Verkehrslage (HERE/TomTom) je Benutzer |
| `QUOTA_TRAFFIC_DEMO_PER_HOUR` | `100` | Dasselbe für Demo-Sitzungen |
| `RETENTION_ENABLED` | `true` | Periodisches Purgen alter Daten durch den `retention`-Container |
| `RETENTION_INTERVAL` | `3600` | Sekunden zwischen den Purge-Läufen |
| `RETENTION_POSITIONS_HOURS` | `24` | Live-Positionen älter als dieser Wert werden gelöscht |
| `RETENTION_AUDIT_DAYS` | `365` | Audit-Log-Einträge älter als dieser Wert werden gelöscht |
| `RETENTION_SHARE_LINKS_DAYS` | `30` | Widerrufene Share-Links älter als dieser Wert werden gelöscht |
| `RETENTION_POSITION_TRAIL_DAYS` | `45` | Positionsverlauf der Aktionsseiten älter als dieser Wert wird gelöscht |
| `RETENTION_VERBINDUNG_DAYS` | `14` | Verbindungsprotokoll der Fahrzeuge älter als dieser Wert wird gelöscht |
| `RETENTION_FEEDBACK_DAYS` | `365` | Abgeschlossene [Meldungen](Meldungen) werden so lange nach der letzten Bearbeitung samt Bild gelöscht (`0` = nie) |
| `RETENTION_OAUTH_TOKENS_GRACE_DAYS` | `30` | Karenz für tote MCP-Refresh-Tokens — kürzer setzen schwächt die Wiederverwendungserkennung |
| `RETENTION_OAUTH_CLIENTS_DAYS` | `7` | Verwaiste MCP-Registrierungen (ohne Tokens und Codes) älter als dieser Wert werden gelöscht |
| `BACKUP_DIR` | `./backups` | Zielverzeichnis für `scripts/backup.sh` |
| `BACKUP_RETENTION_DAYS` | `30` | Aufbewahrungsdauer der Backups in Tagen (der Installer setzt 14 in Unit und `.env`) |

> Details zu Härtung, Audit-Log, DSGVO und Backup/Restore: **[Sicherheit und Datenschutz](Sicherheit-und-Datenschutz)**.

### Lizenz und Auto-Updater

| Variable | Beschreibung |
|---|---|
| `LICENSE_KEY` | Lizenzschlüssel. Ohne gültigen Schlüssel läuft die App im Demo-Modus. Alternativ über den Admin-Bereich eintragbar (wird dann in der DB gespeichert). |
| `GITHUB_TOKEN` | Optional. Hebt nur das Rate-Limit der GitHub-API (60 → 5000 Anfragen/Stunde je IP). Wenn, dann ein fine-grained Token mit „Public repositories (read-only)" ohne weitere Rechte. Details: [Auto-Updater](Auto-Updater#github-token-optional). |
| `GITHUB_REPO` | Repository, das der Auto-Updater überwacht. Standard: `RettTechSolutions/ConvoyPlan`. |
| `UPDATE_CHANNEL` | Fallback-Kanal: `stable` (Standard), `beta` oder `nightly`. Der Schalter im Admin-Bereich überschreibt diesen Wert. |
| `UPDATE_MODE` | Fallback-Modus: `auto` (Standard) oder `notify`. Der Schalter im Admin-Bereich überschreibt diesen Wert. |
| `UPDATE_NOTIFY_ON_AUTO` | Nur bei `auto`: `true` schickt zusätzlich eine E-Mail an Superadmins nach automatischer Installation (Standard: `false`). |
| `UPDATE_NOTIFY_INTERVAL` | Prüfintervall in Sekunden für fällige Update-Benachrichtigungen (Standard: `1800`). |

> Details: **[Auto-Updater](Auto-Updater)** und **[Lizenz und Demo-Modus](Lizenz-und-Demo-Modus)**.

### Verkehrsdaten

| Variable | Beschreibung |
|---|---|
| `HERE_TRAFFIC_API_KEY` / `TOMTOM_TRAFFIC_API_KEY` | Optionale API-Keys für die Live-Verkehrslage. Ohne Key bleibt die Funktion inaktiv. Alternativ im Admin-Bereich hinterlegbar (hat Vorrang). |
| `OVERPASS_URLS` | Overpass-Server für Sperrungen, Tankstellen und Brücken ohne Höhenangabe, kommagetrennt, in dieser Reihenfolge versucht. Standard: `https://overpass-api.de/api/interpreter`. Die Abfragen enthalten die geplante Route. Nur Server mit weltweiten Daten eintragen — oder die eigene Instanz (`http://overpass/api/interpreter`), siehe [Eigene Overpass-Instanz](#eigene-overpass-instanz). |
| `OVERPASS_LOCAL` | `true` baut und betreibt die eigene Overpass-Instanz (Dienst `overpass`). Standard: `false`, dann ruht der Dienst. |
| `OVERPASS_RATE_LIMIT` | Gleichzeitige Abfragen an die eigene Instanz (Dienst und Backend). Standard: 8. |
| `OVERPASS_FLUSH_SIZE` | Speicher beim Import der eigenen Instanz (1–256): kleiner braucht weniger RAM und dauert länger. Ungültige Werte gelten als 16. Standard: 16. |
| `TRAFFIC_FLOW_PROVIDER` | Anbieter erzwingen (`here`/`tomtom`). Standard: automatisch, HERE bevorzugt. |
| `HERE_API_KEY` | Optional. Aktiviert die Adresssuche im Plan-Editor über HERE Geocoding & Search (serverseitig proxied). Leer = `HERE_TRAFFIC_API_KEY` mitbenutzen bzw. Photon-Fallback. |
| `HERE_MONTHLY_LIMIT` | Kostendeckel für die Adresssuche: max. HERE-Anfragen pro Kalendermonat (Standard `25000`, `0` = kein App-Deckel). Deckel erreicht → automatischer Photon-Fallback. |
| `OPENDATA_TRAFFIC_ENABLED` | Offene Baustellen-/Sperrungsfeeds aktiviert lassen. Standard: `true`. |
| `OPENDATA_TRAFFIC_FEEDS` | Kommaseparierte Liste `format\|url`. Formate: `mobidata_bw`, `berlin_viz`, `datex2`. |
| `OPENDATA_TRAFFIC_CLIENT_CERT` | Client-Zertifikat (PEM) für per mTLS geschützte `datex2`-Feeds (mobilithek). |
| `OPENDATA_TRAFFIC_CA_CERT` | Nur für Broker mit **privater** CA. Für den mobilithek-Broker **leer lassen**. |

> Schritt-für-Schritt-Anleitung: **[Verkehrsdaten](Verkehrsdaten)**.

---

## Kartenregion wechseln

Die Region wechselt man im laufenden Betrieb im Admin-Panel unter **System →
Kartenregion** (siehe oben). Der neue Graph entsteht dabei neben dem laufenden.

Die Vorabschätzung rechnet den Heap für den Import als `(2 GB + 1,1 × Extract)`
plus 20 % Sicherheitsaufschlag. Gesperrt wird ein Wechsel erst, wenn schon der
Bedarf **ohne** Aufschlag nicht in den freien Speicher (abzüglich 1 GB Reserve)
passt — dieselbe Schwelle, an der der Updater abbräche. Passt nur der Aufschlag
nicht, heißt das „knapp": Der Import läuft mit gedeckeltem Heap, und
„Routing während des Imports pausieren" gibt ihm den Speicher des laufenden
GraphHopper dazu.

Gutgeschrieben wird dabei, was GraphHopper **tatsächlich** belegt, gemessen am
Container (Panel über den `dockerproxy`, Updater über die cgroup), nicht sein
`-Xmx`. Seit der Server den Graphen per MMAP einblendet, sind das meist nur
einige hundert MB — der Wartungsmodus bringt also deutlich weniger als früher.
Lässt sich nicht messen, nennt das Panel den `-Xmx` als Obergrenze und sagt
dazu, dass er nicht gemessen ist.

Wie viel Heap ein Import wirklich gebraucht hat, steht am Ende seines Protokolls
im Panel (`garbage-first heap total …K`). Auf der Platte belegt der fertige
Graph erfahrungsgemäß gut die Hälfte des Extracts (gemessen: 8,5 GB Extracts,
4,9 GB Graph).

Nur wenn das nicht geht, lässt sich der Graph-Cache von Hand verwerfen. Danach
ist das Routing bis zum Ende des Neuimports weg:

```bash
cd ~/convoyplan
docker compose down
docker volume rm convoyplan_gh_graph
docker compose up -d
```

---

## Checkliste für Produktion

- [ ] Installation über den Installer, nicht aus einem Repository-Klon
- [ ] `JWT_SECRET` stark und nirgends versioniert (der Installer erzeugt ihn)
- [ ] Datenbankpasswort zufällig (der Installer erzeugt es)
- [ ] HTTPS: Let's Encrypt, eigenes Zertifikat oder interne CA, deren Wurzel auf allen Geräten verteilt ist. Nie eine IP-Adresse als Domain
- [ ] `CORS_ORIGINS` leer lassen oder auf die produktive Domain einschränken, nie `*`
- [ ] Backup-Timer aktiv (`systemctl list-timers convoyplan-backup.timer`), Ziel auf einem anderen Laufwerk, Wiederherstellung einmal ausprobiert (siehe [Backup und Wiederherstellung](#backup-und-wiederherstellung))
- [ ] `.env` getrennt vom Backup sicher aufbewahrt
- [ ] Genug RAM für den Import der gewählten Region (siehe [Voraussetzungen](#voraussetzungen))
- [ ] GraphHopper-Graph-Cache (`gh_graph`) auf schnellem Speicher
- [ ] Lizenzschlüssel eintragen (Admin → System → Lizenz), sonst läuft die Instanz dauerhaft im Demo-Modus

---

## Nützliche Docker-Befehle

Im Installationsverzeichnis (Standard `~/convoyplan`):

```bash
docker compose ps                   # Zustand und Healthchecks
docker compose logs -f backend      # Backend-Logs
docker compose logs -f graphhopper  # GraphHopper-Logs (Import-Fortschritt)
docker compose pull && docker compose up -d   # Images von Hand aktualisieren (Kanal-Tags aus .env, pflegt der Updater)
docker compose down                 # Dienste stoppen
docker compose down -v              # Dienste stoppen und ALLE Daten löschen
```

---

## Sicherheitshinweise

- `POSTGRES_PASSWORD` ist Pflicht. Ohne Wert verweigert Compose den Start, es gibt kein Standardpasswort.
- In Produktion (`APP_ENV=production`, Default) verweigert das Backend den Start, wenn `JWT_SECRET` leer, der Platzhalter oder kürzer als 32 Zeichen ist (Fail-Closed).
- Datenbank (`5432`) und GraphHopper (`8989`) sind nur an `127.0.0.1` gebunden, das Backend ist von außen nur über Caddy erreichbar.
- Die Caddy-Admin-API läuft auf Port `:2019` und ist nur intern im Docker-Netzwerk erreichbar.
- Caddy liefert Security-Header (HSTS, `X-Content-Type-Options`, `X-Frame-Options` u. a.) und eine Content-Security-Policy aus (Report-Only, mit `CSP_ENFORCE=true` erzwingbar).
- Die persistierte Caddyfile (`/certs/Caddyfile`, vom Setup-Wizard geschrieben) wird bei jedem Backend-Start gegen die aktuelle Header-Baseline geprüft und bei Bedarf neu erzeugt und live nachgeladen.
- Endpunkte, die fremdes Kontingent kosten (Routing, Adresssuche, Verkehrslage), haben ein Stundenbudget je Aufrufer (`QUOTA_*`).
- TOTP-Secrets werden Fernet-verschlüsselt at-rest gespeichert. Passwort- und MFA-Reset entziehen über die `token_version` alle bestehenden JWTs.
- Öffentliche Share-Links sind ohne Login abrufbar. Ihre Tokens sind wie vertrauliche Links zu behandeln und bei Bedarf zu widerrufen.
- Live-Tracking verarbeitet Standortdaten. Die Aufbewahrung regelt der `retention`-Container.

> Vollständige Übersicht: **[Sicherheit und Datenschutz](Sicherheit-und-Datenschutz)**.
