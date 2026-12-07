# Sicherung: Instanz-Backup im Portal, Wiederherstellungspunkte je Organisation

Stand: 2026-12-07 · Status: umgesetzt

## Worum es geht

Zwei Lücken, zwei Teile:

1. **Superadmin:** Das Instanz-Backup (`scripts/backup.sh`, systemd-Timer des
   Installers) läuft unsichtbar auf dem Host. Ob es läuft, ob das letzte gelang und wie viel
   Platz es belegt, sieht im Portal niemand, und anstoßen lässt es sich dort auch nicht.
2. **Organisationen:** Konvois und Fahrzeuge werden **hart** gelöscht (kein `deleted_at`,
   Kaskaden). Wer gestern versehentlich einen Konvoi oder ein Fahrzeug gelöscht hat, hat heute
   nur den Weg über den Betreiber und `restore.sh`. Das setzt aber die ganze Instanz zurück, für alle
   Organisationen. Der vorhandene Organisations-Export (`org_export.py`) ist nur ein Export, einen
   Import gibt es dazu nicht.

Gewünscht (vom Auftraggeber): **beides** — versehentlich Gelöschtes wiederherstellen **und** die
Anzeige im Portal.

## Ziele

- Org-Admin holt einen gelöschten **Konvoi** (samt Wegpunkten, Route, Fahrzeugzuordnung) oder ein
  gelöschtes **Fahrzeug** aus dem Stand der letzten Tage zurück, ohne Betreiber, ohne dass
  irgendetwas anderes überschrieben wird.
- Superadmin sieht im Portal Zustand und Bestand der Instanz-Backups und kann eines anstoßen.

## Nicht-Ziele

- Kein Papierkorb (Soft-Delete). Ist als späterer Ausbau denkbar, aber nicht Teil dieses Vorhabens.
- Keine Wiederherstellung von Mitgliedern, Leitstellen, Trackern, Aktionsseiten, Share-Links,
  Positionen, Fotos/Videos.
- Kein Zurücksetzen einer **ganzen** Organisation auf einen alten Stand.
- **Kein Download** von Instanz-Backups über den Browser und **kein Restore** der Instanz im Portal
  (ausdrücklich so entschieden). Das bleibt bei `restore.sh` auf dem Host.

## Anti-Ziele (wäre ein Fehlschlag, auch wenn es technisch läuft)

- Eine Wiederherstellung ändert oder löscht ein Objekt, das es heute gibt.
- Ein Instanz-Backup verlässt über das Portal den Server (mehrere GB, TLS-Schlüssel der internen
  CA — ein gekapertes Superadmin-Konto wäre sonst ein Exfiltrationsweg).
- Das Portal meldet „Backup ok“, obwohl keines lief (Muster `up -d || true`, siehe Installer).
- Zwei Zeitpläne für dasselbe Backup (Timer **und** Updater) → doppelte Läufe.

## Gewählte Ansätze

### Organisationen — betrachtet

| | Ansatz | Abwägung |
|---|---|---|
| 1 | Papierkorb (Soft-Delete) | sofort, bis zur letzten Minute; aber jede Delete-Stelle und jede Abfrage muss filtern — größter Umbau |
| **2** | **Nächtliche Wiederherstellungspunkte, einzelne Objekte zurückholen** | **gewählt.** Deckt „gestern gelöscht“ ab, berührt keine Löschwege, nutzt die Zeilenlogik von `org_export` |
| 3 | Ganze Organisation zurücksetzen | einfach, überschreibt aber die Arbeit aller seit dem Punkt — im Einsatzbetrieb nicht vertretbar |

### Superadmin — betrachtet

| | Ansatz | Abwägung |
|---|---|---|
| **A** | **Updater führt `backup.sh` aus, Portal zeigt an und stößt an** | **gewählt.** Ein Backup, dasselbe wie heute, nur sichtbar |
| B | Backend sichert selbst (`pg_dump` im Backend-Image) | Logik doppelt, Caddy-Zustand und Zertifikate fehlten — ein schlechteres Backup neben dem guten |
| C | Nur Statusdatei, keine Steuerung | am billigsten, aber kein „Jetzt sichern“ |

## Teil 1: Wiederherstellungspunkte je Organisation

### Was ein Punkt ist

Ein Stand der Konvois und Fahrzeuge **einer** Organisation, als gzip-JSON, gespeichert in einer
neuen Tabelle `org_wiederherstellungspunkte` (Migration `0088`): `id`, `organization_id`
(FK, `ON DELETE CASCADE`), `erstellt_at`, `anlass` (`zeitplan` | `manuell`), `format_version`,
`alembic_rev`, `inhalt_sha256`, `groesse_bytes`, `daten` (`bytea`), `anzahl_konvois`,
`anzahl_fahrzeuge`, `erstellt_von` (nullable).

*Meine Entscheidung:* Datenbank statt `/uploads`. So liegen die Punkte im Instanz-Backup mit,
jeder Knoten sieht sie (Mehrere-Server-Plan, kein prozesslokaler Zustand), und es gibt keine
verwaisten Dateien.

Inhalt (alle Spalten, aus dem Modell gelesen wie `org_export.zeile`):
`convoys` (inkl. Unterkonvois), `waypoints`, `routes`, `convoy_vehicles`, `vehicles`.
Nicht enthalten: `vehicle_positions`, `vehicle_position_trail`, Share-Links, Aktionsseiten-Zeilen,
Tracker. Das sind Live-Zustand oder Zugänge, keine Planung.

### Wann einer entsteht

- **Nächtlich** je Organisation, aus einer Schleife im Backend (wie `retention`), im Cluster nur
  ein Knoten (`pg_try_advisory_lock`, Schlüssel in `knoten`). Uhrzeit *meine Entscheidung:*
  02:30 Ortszeit des Servers, also vor dem Instanz-Backup um 03:15.
- **Unverändert = kein neuer Punkt:** Ist `inhalt_sha256` gleich dem letzten Punkt, wird nur
  dessen `erstellt_at` nicht angefasst und nichts geschrieben. Ruhende Organisationen kosten so
  nichts.
- **Manuell:** Org-Admin kann „Jetzt Punkt anlegen“ (etwa vor einer großen Umplanung), höchstens
  `MANUELL_JE_TAG` = 5.
- Demo-Organisationen: keine Punkte.
- **Aufbewahrung:** `RETENTION_WIEDERHERSTELLUNG_DAYS`, Standard 14, gelöscht im
  Retention-Durchgang — **der jüngste Punkt einer Organisation bleibt immer**, sonst stünde eine
  ruhende Organisation nach 14 Tagen ohne da. Die Liste nennt bei ihm „unverändert seit …“
  (Zeitpunkt der letzten Prüfung in `geprueft_at`). *Meine Entscheidung.*

### Wiederherstellen

Org-Admin → neuer Reiter **„Wiederherstellung“** (kein Modul, wie Datenexport):

```
Wiederherstellungspunkte
  ● 06.12.2026 02:30  (nächtlich)   12 Konvois · 31 Fahrzeuge
  ○ 05.12.2026 02:30  (nächtlich)   13 Konvois · 31 Fahrzeuge
  ○ 04.12.2026 17:12  (manuell, A. Muster)
                                         [Jetzt Punkt anlegen]

Im Stand vom 06.12. — heute nicht mehr vorhanden:
  Konvois
   [x] Hilfskonvoi Lviv 3   (8 Wegpunkte, Route, 6 Fahrzeuge)
  Fahrzeuge
   [ ] FL-KdoW 1
   [x] FL-WLF 2             → war in: Hilfskonvoi Lviv 3, Übung Mai
                                         [Ausgewählte wiederherstellen]
```

Regeln, alle in einem reinen Dienst `services/wiederherstellung.py` (ohne Datenbank testbar),
Ausführung in `wiederherstellung_lauf.py`:

- **Angeboten wird nur, was heute fehlt**, erkannt an der ID. Was es noch gibt (auch verändert),
  steht nicht in der Liste und wird nie angefasst.
- **Original-IDs** werden wieder eingesetzt. Verweise von außen (Audit-Log, Aktionsseiten-Historie)
  passen damit wieder.
- **Konvoi** kommt mit Wegpunkten, Route und `convoy_vehicles` zurück. Zuordnungen gibt es nur zu
  Fahrzeugen, die heute existieren **oder** im selben Vorgang mit zurückkommen; die anderen werden
  ausgelassen und in der Antwort genannt. `parent_convoy_id` auf einen fehlenden Konvoi → `NULL`.
- **Fahrzeug** wird wieder eingeplant, aber **nur in Konvois mit Status `planning`** (also weder `active`/`running` noch abgeschlossen), die heute
  existieren, und dort **ans Ende** der Marschfolge (nicht an die alte `position`, die inzwischen
  belegt sein kann). In Konvois, die laufen oder abgeschlossen sind, wird es nicht eingeplant. Die
  Vorschau und die Antwort nennen sie („war in: …, nicht wieder eingeplant, Konvoi läuft“).
  Entschieden vom Auftraggeber (Variante b): Ein laufender Einsatz wird nicht nachträglich verändert.
  Kommt ein Konvoi im selben Vorgang mit zurück, gilt das nicht. Er bringt seine Zuordnungen samt
  Positionen mit.
- **Status** des Konvois bleibt wie im Punkt.
- **Besitzer weg** (`owner_id` zeigt auf einen inzwischen gelöschten Nutzer): Besitzer wird der
  wiederherstellende Admin, die Antwort nennt es. *Meine Entscheidung*, sonst scheiterte der ganze
  Vorgang an einer Fremdschlüsselverletzung.
- **Unterkonvois** eines wiederhergestellten Elternkonvois werden **nicht** wieder angehängt (sie
  existieren heute, also fasst die Wiederherstellung sie nicht an); die Vorschau nennt sie als
  Hinweis. *Meine Entscheidung*, folgt dem Anti-Ziel.
- `pending_placement`, `vorschlag_art` usw. kommen unverändert mit, weil alle Spalten gelesen werden.
- **Schemaabweichung:** Spalten aus dem Punkt, die es nicht mehr gibt, fallen weg. Neue Spalten
  bekommen ihren Standard. Ist `format_version` unbekannt → 409, nichts geschieht.
- **Eine Transaktion.** Scheitert ein Objekt, kommt nichts zurück.
- Gesperrte Organisation (Plan abgelaufen): schreibend gesperrt wie überall (`get_org_context`).
  Planbegrenzungen (Fahrzeuge) sind weich, also nur der übliche Hinweis.
- Audit-Log: `org.wiederhergestellt` mit Punkt und Objekt-IDs, `org.wiederherstellungspunkt_angelegt`
  bei manuellem Anlegen.
- Recht: nur Rolle **admin** der Organisation (wie Export). Nicht über MCP.
- Nach dem Wiederherstellen wird die Route **nicht** neu berechnet. Sie kommt so zurück, wie sie
  gespeichert war.

### Abgrenzung

- Punkte stehen in `NICHT_EXPORTIERT` von `org_export` (sie sind eine Kopie, kein eigener Bestand).
- Wird die Organisation gelöscht, sind ihre Punkte weg (Kaskade). Das ist Absicht: Daten einer gelöschten
  Organisation gehören nicht weiter auf den Server. Dafür ist das Instanz-Backup da.

### API

- `GET  /api/org/wiederherstellung/punkte`
- `POST /api/org/wiederherstellung/punkte` (manuell)
- `GET  /api/org/wiederherstellung/punkte/{id}/fehlend`, Liste der heute fehlenden Objekte
- `POST /api/org/wiederherstellung/punkte/{id}/wiederherstellen` `{konvois: [...], fahrzeuge: [...]}`.
  Der Server prüft erneut, dass jedes Objekt im Punkt steht und heute fehlt. Dem Client wird nichts geglaubt.

## Teil 2: Instanz-Backup im Portal

### Ablauf

- Auslöser über eine Trigger-Datei `/update_status/backup-trigger`, wie beim manuellen Update.
  Der Updater ruft `backup.sh` auf und protokolliert in `/update_status/backup.log`.
- **`backup.sh` schreibt seinen Stand selbst**, egal ob Timer oder Portal es gestartet hat:
  - in jeden fertigen Ordner eine `status.json` (`beginn`, `ende`, `groesse_bytes`, `dateien`,
    `version`), **nach** `SHA256SUMS`, also erst ganz am Ende;
  - an die Wurzel von `BACKUP_DIR` `letzter-lauf.json` (`ergebnis: ok|fehler`, `meldung`, Zeit),
    per `trap` auch bei Abbruch;
  - einen Ordner ohne `status.json` zeigt das Portal als unvollständig, nicht als Backup.
- **Welche `backup.sh`:** die des Hosts (dieselbe wie der Timer, vom letzten Release). Der Updater
  bindet das Installationsverzeichnis und `BACKUP_DIR` jeweils **unter demselben absoluten Pfad**
  ein wie auf dem Host (`CONVOYPLAN_DIR`, `BACKUP_DIR` in `.env`), weil `backup.sh` per Docker-Socket
  `docker run -v "$DEST":…` aufruft und der Daemon Host-Pfade auflöst. *Meine Entscheidung.*
- **Ein Lauf zur Zeit:** `backup.sh` nimmt `flock` auf `BACKUP_DIR/.lock` und schreibt
  `BACKUP_DIR/.laeuft` (Beginn, Auslöser); Timer und Portal respektieren beide dieselbe Sperre,
  das Backend liest `.laeuft` für „läuft“ und die 409. *Meine Entscheidung.*
- **Zeitplan bleibt beim systemd-Timer** des Installers. Der Updater plant nicht selbst
  (Anti-Ziel: zwei Zeitpläne).
- Das Backend bindet `BACKUP_DIR` **nur lesend** unter `/backups` ein und liest Liste und Status
  daraus. Der Updater bindet es schreibend ein.

### Portal (Admin → System → Karte „Sicherung“, `use:klappbar`)

```
Sicherung                                    [Jetzt sichern]
  Letzte: 07.12.2026 03:15 · ok · 2,4 GB · Prüfsummen ✓
  Aufbewahrung: 14 Tage · Ziel: /opt/convoyplan/backups
  20261207-031500   2,4 GB   ok
  20261206-031500   2,3 GB   ok
  20261205-031502   —        unvollständig
  ⚠ Das Backup enthält die .env nicht — sichere sie getrennt.
```

Abzeichen im Kopf (`kopf-status`), wenn das letzte Backup scheiterte oder älter als 48 h ist.
Dazu ein Hinweis am Reiter „System“ (`systemHinweis`).

### API

- `GET  /api/admin/sicherung` → Liste, letzter Lauf, ob `/backups` eingebunden ist, ob ein Lauf läuft
- `POST /api/admin/sicherung/jetzt` → schreibt den Trigger. 409, wenn schon einer läuft

### Ältere Installationen

Die neuen Mounts stehen in `docker-compose.yml` und erreichen frische Installationen erst mit dem
nächsten Release (CLAUDE.md, Installer-Regeln). Bis dahin zeigt das Portal „Sicherungsverzeichnis
nicht eingebunden“ mit Verweis aufs Wiki, nie „kein Backup“. Der Installer schreibt
`CONVOYPLAN_DIR` und `BACKUP_DIR` in die `.env` (auch beim erneuten Lauf über eine bestehende
Installation); fehlen sie, bindet Compose nichts ein, und das Portal sagt das. Für Bestand reicht
ein erneuter Installer-Lauf oder zwei Zeilen von Hand (Wiki). *Meine Entscheidung.*

## Abweichungen bei der Umsetzung

Der Code folgt dem Spec bis auf diese Punkte; wo sie dem Text oben widersprechen, gelten sie.

1. **Das Backend bindet `BACKUP_DIR` nicht ein** (Spec: nur lesend unter `/backups`). Der Installer legt es mit
   `chmod 700` für root an, das Backend läuft als Nicht-root. Stattdessen spiegelt der Updater (root) den Stand nach
   `/update_status/sicherung.json`.
2. **Die Statusdateien liegen an der Wurzel von `BACKUP_DIR`** (`sicherungen.json`, `letzter-lauf.json`, `.laeuft`),
   nicht nur im Ordner der Sicherung; die Ordner sind 700. `status.json` je Ordner bleibt.
3. **Altes Löschen läuft in der Backend-Schleife**, nicht im `retention`-Container: dessen Umgebung ist eine feste
   Liste in der Compose-Datei, die erst mit dem nächsten Release kommt.
4. **Kein automatisches Update während eines Backups.** Der Updater stellt es zurück, solange `.laeuft` jünger als
   `BACKUP_HOLD_MAX` (7200 s) ist; im Backend dieselbe Zahl als `HOLD_MAX_S`.
5. ~~**Nur automatische Updates warten** (Entscheidung 9), nicht der manuelle Trigger — wie `anwesenheit.sh`.~~
   Nachträglich geändert: auch der manuelle Trigger wartet; er bleibt liegen und greift nach dem Backup.
   Ein Klick auf „Aktualisieren“ soll keinen laufenden `pg_dump` abbrechen.
6. **Mount-Variablen heißen `SICHERUNG_INSTALLATION` und `SICHERUNG_ZIEL`** (Entscheidung 10), nicht `CONVOYPLAN_DIR`
   und `BACKUP_DIR`: nur der Installer schreibt sie, immer absolut; ein relativer Wert (wie `BACKUP_DIR` in `.env.example`)
   hätte jedes `compose up` gebrochen. Ziel des Installers: vorhandene `.env`, dann systemd-Unit, dann Standard.
   Der Test des Updaters heißt `test_sicherung.sh` (nicht `test_backup_trigger.sh`).

## Tests

- `backend/tests/test_wiederherstellung.py`: Regeln ohne Datenbank (was fehlt, Zuordnungen,
  Elternkonvoi, Schemaabweichung), dann durch die App: löschen → wiederherstellen → identisch;
  vorhandenes Objekt wird nie angeboten oder angefasst; fremde Organisation 404; Planer 403;
  gesperrte Organisation; Deduplizierung; Aufbewahrung.
- `backend/tests/test_sicherung_status.py`: Lesen von `status.json`/`letzter-lauf.json`,
  unvollständige Ordner, fehlender Mount, Trigger.
- `scripts/tests/test_backup_status.sh`: `backup.sh` schreibt Status bei Erfolg und bei Abbruch
  (Attrappen für docker).
- `docker/updater/tests/test_backup_trigger.sh`.
- `frontend/e2e/wiederherstellung.spec.ts`, `frontend/e2e/sicherung-im-admin.spec.ts`.

## Doku

`wiki/Benutzerhandbuch.md` (Wiederherstellung), `wiki/Installation-und-Setup.md` (Sicherung im
Portal, `BACKUP_DIR` in `.env`), Abschnitt in `CLAUDE.md`.

## Dem Umsetzer überlassen

Namen von Konstanten und Komponenten, Gestaltung der Karten im Rahmen der bestehenden Portale,
genaue Form von `status.json`, die Aufteilung auf Commits.
