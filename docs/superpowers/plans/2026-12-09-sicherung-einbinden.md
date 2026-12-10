# Sicherung im Portal einrichten und verwalten – Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Betreiber binden die Instanz-Sicherung im Portal ein, ändern Uhrzeit, Aufbewahrung und lokales Verzeichnis
und verwalten mehrere Ziele der Kopie außer Haus (S3, WebDAV, SFTP, OneDrive) — ohne Terminal, mit Bremsen
(erneut anmelden, 24 h Wartezeit, Mail an alle Superadmins) für alles, was Daten aus dem Haus bringt.

**Architecture:** Das Backend schreibt Aufträge (`/update_status/auftraege/<uuid>.json`, 600, alle Werte base64) und
liest Ergebnisse; es speichert keine Zugangsdaten. Der Updater (`docker/updater/sicherung.sh`, beide Varianten)
nimmt je Runde einen Auftrag, schreibt auf den Host nur über Hilfscontainer (Installationsverzeichnis bleibt im
Updater `:ro`), startet die Sicherung nach Zeitplan und aktiviert wartende Ziele. `offsite.sh` läuft über alle Ziele
unter `offsite/ziele/<id>/`, `offsite-einrichten.sh` legt ein Ziel samt Probe an (auch im Hilfscontainer).
Die Karte „Sicherung“ bekommt Assistenten für Einbinden, Verzeichnis/Zeitplan und Ziele.

**Tech Stack:** Bash (Host GNU, Updater busybox), rclone im Wegwerf-Container, FastAPI/Pydantic, Fernet (`crypto.py`),
pyotp, webauthn, httpx (`MockTransport` in Tests), SvelteKit 5, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-09-sicherung-einbinden-design.md` (freigegeben, § 13 geht vor). Baut auf
`docs/superpowers/plans/2026-12-07-sicherung.md`, `…-sicherung-offsite.md` und CLAUDE.md „Sicherung“.

## Global Constraints

- Zugangsdaten, crypt-Passwort/Salt und Token stehen nie in Datenbank, Log (Backend und `auftraege.log`), Audit, Spiegel (`sicherung.json`), `BACKUP_DIR`, Ergebnisdatei oder API-Antwort — einzige Ausnahme: das neu erzeugte crypt-Paar einmal in der Antwort von `POST …/offsite/geheimnis` an den, der anlegt.
- Auftragsdateien: `/update_status/auftraege/<uuid>.json`, 600, vom Backend; Verzeichnis legt nur das Backend an (700); Updater löscht die Datei **vor** der Ausführung; nicht abgeholte löscht das Backend nach **600 s**.
- Installationsverzeichnis bleibt im Updater `:ro`; jeder Schreibzugriff auf den Host geht über einen Hilfscontainer (`alpine` für Dateien/`.env`, `${UPDATER_IMAGE}` mit `--entrypoint bash` für `offsite-einrichten.sh`), gemountet unter demselben absoluten Pfad; nie ein Datei-Mount auf einen Pfad, der fehlen kann.
- Wartezeit **86400 s** (`OFFSITE_WARTEZEIT_S`) gilt genau für: Ziel anlegen, Zugangsdaten ändern, Modus auf `server`, Aufbewahrung am Ziel senken; der Updater erzwingt sie selbst (`aktiv_ab ≥ Eingang + 86400`). Sofort: pausieren, fortsetzen, entfernen (am Ziel wird nichts gelöscht), Aufbewahrung am Ziel erhöhen, Modus auf `anbieter`, Name, Uhrzeit, lokale Aufbewahrung, „Jetzt hochladen“.
- Erneut anmelden (`POST /api/admin/sicherung/bestaetigen`): Passwort plus TOTP, wenn MFA eingerichtet, **oder** Passkey mit Benutzerverifikation; Token gilt **300 s**, nur für diesen Benutzer und diese Sitzung, Header `X-Sicherung-Bestaetigung`. Pflicht für die vier Wartezeit-Fälle und für `PUT …/verzeichnis`.
- Ohne Mailversand (SMTP leer oder Mail an einen aktiven Superadmin scheitert) lehnt das Backend jeden Wartezeit-Fall mit 409 `{"grund": "kein_mailversand", "meldung": …}` ab; scheitert die Mail beim Beantragen, wird keine Auftragsdatei geschrieben. Alles Sofortige geht weiter (Mail dann bestmöglich).
- Pfadregel (lokales Verzeichnis, Einbinden-Ziel): absolut, nur `[A-Za-z0-9._/@+-]`, keine Segmente `.`/`..`, kein `//`, nicht `/`, nicht die Installation, innerhalb der Installation nur `<inst>/backups` und darunter, nicht unter `/proc /sys /dev /etc /usr /bin /sbin /lib /boot /run /var/lib/docker`; steht dreimal (Backend, Updater, Installer-Zeichensatz), Backend-Test vergleicht mit dem Updater.
- Aufbewahrung: bei `BACKUP_ZEITPLAN=updater` gilt für jeden Lauf `BACKUP_RETENTION_DAYS` aus der `.env` (vor der Umgebung der Unit); sonst Umgebung > `.env` > 30. Portal: 1–365; `BACKUP_UHRZEIT` `HH:MM` (00:00–23:59), Vorgabe `03:15`, Ortszeit `Europe/Berlin` (`SICHERUNG_TZ`).
- `backup.sh` überspringt nur bei `BACKUP_ZEITPLAN=updater` **und** `BACKUP_AUSLOESER=timer` **und** einer vollständigen Sicherung in `SICHERUNG_ZIEL` jünger als **93600 s** (26 h), Exit 0; Läufe ohne Auslöser sichern immer, bei `updater` immer nach `SICHERUNG_ZIEL`.
- `ONEDRIVE_CLIENT_ID` ist eine Konstante in `backend/app/services/onedrive.py`, nie aus der Umgebung; leer = OneDrive wird nicht angeboten (`onedrive_verfuegbar: false`, Endpunkte 404).
- Oberflächentexte deutsch; Tests nach CLAUDE.md (Backend `pytest`, Shell `scripts/tests/`, `docker/updater/tests/`, Frontend `npm run check` + Playwright in `frontend/e2e/`, Namen nach Verhalten).
- Commits ohne Modellbezeichnung im Text; jede Commit-Nachricht endet mit
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` und
  `Claude-Session: https://claude.ai/code/session_01WMuT9xncrNymR6ReAwtZeM`.

## Review Focus

1. **Pfadeingaben, die den Zeichensatz bestehen und trotzdem falsch sind**: `/srv/../etc`, `/srv/./x`, `/srv//x`,
   `/etc2` (erlaubt) gegen `/etc/x` (verboten), `<inst>/backups2` (verboten) gegen `<inst>/backups/alt` (erlaubt),
   Symlink auf `/etc` — Task 6 (`fall_pfadregel`, `realpath` im Hilfscontainer), Task 11 (`test_shell_und_python_gleich`).
2. **Geheimnisse mit Sonderzeichen** (`"`, `\`, `'`, `$(touch x)`, Leerzeichen, `=`, Zeilenumbruch im SFTP-Schlüssel)
   überleben Backend → Auftrag → Env-Datei → `rclone.conf` unverändert, werden nie ausgeführt und tauchen in keinem
   Argument, Log, Spiegel oder Ergebnis auf — Task 11 (`test_sonderzeichen_rundreise`), Task 9 (`fall_geheimnis_sonderzeichen`), Task 4.
3. **Zwei Verzeichnisse**: alte Unit ohne Auslöser mit `BACKUP_DIR=/alt`, Portal hat auf `/neu` gewechselt; Timer-Lauf
   mit 14 Tagen aus der Unit gegen 60 in der `.env`; Deinstallation sieht `/neu` nicht — Task 1
   (`fall_nie_zwei_verzeichnisse`, `fall_aufbewahrung_env_gewinnt`), Task 5 (`test_uninstall`: `.env` vor Unit).
4. **Umgehen der Wartezeit**: `ziel_aendern` mit Zugangsdaten und leerem oder frühem `aktiv_ab`, Modus `server` ohne
   Bestätigung, `aktiv_ab` in der Vergangenheit im Auftrag — Task 9 (`fall_wartezeit_erzwungen`), Task 13
   (`test_aendern_zugang_wartet`, `test_wartezeit_faelle_ohne_bestaetigung_403`).
5. **Mailversand fällt teilweise aus** (SMTP gesetzt, eine von zwei Adressen gesperrt/Fehler): kein Auftrag, 409
   `kein_mailversand`; Pausieren/Entfernen gehen trotzdem — Task 13 (`test_anlegen_mail_teilweise_kein_auftrag`,
   `test_pausieren_ohne_smtp_geht`).

---

## File Structure

| Datei | Verantwortung |
|---|---|
| `scripts/backup.sh` (ändern) | `BACKUP_ZEITPLAN`, Überspringen bei `timer`, Ziel/Aufbewahrung aus `.env` |
| `scripts/offsite.sh` (ändern) | Rahmen über alle Ziele (ohne `OFFSITE_ZIEL_ID`), Einzellauf je Ziel, `offsite-<id>.json`, Zusammenfassung `offsite.json` |
| `scripts/offsite-einrichten.sh` (ändern) | `--ziel`, `--neu`, `--crypt-aus-bestand`, `--nur-loeschprobe`, `ziel.env`, Umzug der alten Ablage, Arten `webdav`/`sftp`/`onedrive`, Meldungscodes |
| `scripts/install.sh`, `scripts/uninstall.sh` (ändern) | `BACKUP_ZEITPLAN=updater`, `BACKUP_UHRZEIT`, Unit mit `BACKUP_AUSLOESER=timer`; Abbau liest `SICHERUNG_ZIEL` |
| `docker/updater/sicherung.sh` (ändern) | Pfadregel, Ermitteln, Aufträge, Zeitplan, Verzeichniswechsel, Ziel-Aufträge, Aktivierung, Spiegel |
| `docker/updater/update-images.sh` (ändern) | `_release_ref_kanal` aus `_update_stack_file` herausgelöst |
| `docker/updater/Dockerfile` (ändern) | `tzdata`, `openssh-client` (ssh-keyscan/ssh-keygen) |
| `backend/app/services/sicherung.py` (ändern) | Status: `einbinden`, `zeitplan`, `offsite.ziele` |
| `backend/app/services/sicherung_pfad.py` (neu) | Pfadregel in Python |
| `backend/app/services/sicherung_auftrag.py` (neu) | Auftrag schreiben, Ergebnis lesen, aufräumen |
| `backend/app/services/sicherung_bestaetigung.py` (neu) | Kurzlebiges Bestätigungstoken |
| `backend/app/services/offsite_ziele.py` (neu) | Reine Regeln: Ziel-ID, Wartezeit-Entscheidung, Mail-Texte |
| `backend/app/services/sicherung_mail.py` (neu) | Mail an alle aktiven Superadmins, `KeinMailversand` |
| `backend/app/services/sicherung_lauf.py` (neu) | Schleife: Aufträge aufräumen, „Ziel jetzt aktiv“ melden |
| `backend/app/services/onedrive.py` (neu) | Gerätecode-Ablauf, verschlüsselte Pakete |
| `backend/app/services/crypto.py` (ändern) | `paket_verschluesseln`/`paket_entschluesseln` (ohne Klartext-Durchreichen) |
| `backend/app/services/passkey.py`, `audit.py` (ändern) | Zweck `BESTAETIGUNG`; neue Audit-Konstanten |
| `backend/app/schemas/sicherung.py` (neu) | Pydantic-Modelle, `extra="forbid"` |
| `backend/app/api/routes/sicherung_verwaltung.py` (neu) | Alle neuen `/api/admin/sicherung/*`-Endpunkte |
| `backend/app/main.py` (ändern) | Router, `sicherung_loop` |
| `frontend/src/lib/api/index.ts` (ändern) | Typen und `sicherungApi`-Methoden |
| `frontend/src/lib/admin/sicherung.ts` (ändern) | reine Helfer (Abwarten, Wegfall, Arten) |
| `frontend/src/lib/admin/Sicherung{Einbinden,Verzeichnis}.svelte`, `ErneutAnmelden.svelte`, `OffsiteZiele.svelte`, `OffsiteZielAssistent.svelte`, `OnedriveAnmeldung.svelte` (neu); `SicherungKarte.svelte` (ändern) | Oberfläche |
| `CLAUDE.md`, `wiki/Installation-und-Setup.md`, `CHANGELOG.md`, `docs/onedrive-entra-app.md` (neu) | Doku |

---

### Task 1: `backup.sh` — Zeitplan beim Updater, Timer als Rückfall, Ziel und Aufbewahrung aus der `.env`

**Files:**
- Modify: `scripts/backup.sh`
- Test: `scripts/tests/test_backup_status.sh`

**Interfaces:**
- Consumes: `.env` neben `ROOT_DIR` (`env_get`), Umgebung `BACKUP_ZEITPLAN`, `BACKUP_AUSLOESER`, `BACKUP_DIR`, `BACKUP_RETENTION_DAYS`.
- Produces: `ZEITPLAN="${BACKUP_ZEITPLAN:-$(env_get BACKUP_ZEITPLAN)}"`; `AUSLOESER_GESETZT` (leer, wenn `BACKUP_AUSLOESER` fehlt; Statusfeld dann `"timer"`).
  Bei `ZEITPLAN=updater` und Auslöser leer oder `timer`: `BACKUP_DIR := SICHERUNG_ZIEL` aus `.env`, wenn sie `^/[A-Za-z0-9._/@+-]+$` erfüllt (Läufe aus dem Updater — `zeitplan`, `portal` — behalten ihr `BACKUP_DIR`, das sein Mount von `SICHERUNG_ZIEL` ist).
  Bei `ZEITPLAN=updater`: `RETENTION_DAYS` = `.env` > Umgebung > 30.
  `_frische_sicherung_da <dir>` → 0, wenn ein `20*/status.json` mit `ende` ≥ jetzt − 93600 s (UTC-Textvergleich) liegt.
  Überspringen (vor `_sperren`, ohne Status anzufassen, ohne Offsite): Log `[backup] Zeitplan beim Updater: frische Sicherung vorhanden — nichts zu tun`, Exit 0.
  Marker für den Updater: der Text `BACKUP_ZEITPLAN` steht im Skript.

- [ ] **Step 1: Failing tests** in `test_backup_status.sh` (neue Fälle, bestehende `lauf`/`feld`-Helfer):
  - `fall_timer_ueberspringt_bei_frischer`: `.env` `BACKUP_ZEITPLAN=updater`, `SICHERUNG_ZIEL=$Z`; `$Z/20261209-031500/status.json` mit `ende` = jetzt−1 h; `BACKUP_AUSLOESER=timer` → Exit 0, `letzter-lauf.json` unverändert (Prüfsumme), kein neuer Ordner, Offsite-Attrappe nicht aufgerufen.
  - `fall_timer_sichert_ohne_frische`: dieselbe mit `ende` = jetzt−27 h → neuer Ordner in `$Z`, `ausloeser` `timer`.
  - `fall_ohne_ausloeser_sichert_immer`: frische Sicherung da, kein `BACKUP_AUSLOESER` → sichert; `feld letzter-lauf.json "d['ausloeser']"` = `timer`.
  - `fall_nie_zwei_verzeichnisse`: Umgebung `BACKUP_DIR=$ALT` (wie Unit), `.env` `SICHERUNG_ZIEL=$NEU`, `BACKUP_ZEITPLAN=updater`, kein Auslöser → Ordner nur in `$NEU`, `$ALT` bleibt leer.
  - `fall_updater_lauf_behaelt_backup_dir`: `BACKUP_AUSLOESER=portal BACKUP_DIR=$M` → sichert nach `$M`.
  - `fall_aufbewahrung_env_gewinnt`: Umgebung `BACKUP_RETENTION_DAYS=14`, `.env` `BACKUP_RETENTION_DAYS=60`, `BACKUP_ZEITPLAN=updater`; Ordner mit mtime −20 Tage bleibt; `feld sicherungen.json "d['aufbewahrung_tage']"` = `60`. Gegenprobe ohne `BACKUP_ZEITPLAN`: Ordner weg, `14`.
  - `fall_ungueltiges_sicherung_ziel`: `SICHERUNG_ZIEL=relativ/x` → sichert nach Umgebung `BACKUP_DIR`.
- [ ] **Step 2:** `bash scripts/tests/test_backup_status.sh` → FAIL in den neuen Fällen.
- [ ] **Step 3: Implement** in `scripts/backup.sh` (Abschnitt „Konfiguration“): `ZEITPLAN`, `AUSLOESER_GESETZT`, Zielwahl, Aufbewahrungs-Rangfolge, `_frische_sicherung_da`; Kopfkommentar um `BACKUP_ZEITPLAN`/`SICHERUNG_ZIEL` ergänzen. Nur GNU+busybox-Optionen (`date -u -d @…`).
- [ ] **Step 4:** `bash scripts/tests/test_backup_status.sh` → `ALLE TESTS GRUEN`.
- [ ] **Step 5: Commit** `git add scripts/backup.sh scripts/tests/test_backup_status.sh` — „backup.sh: Zeitplan beim Updater, Timer nur als Rückfall“.

---

### Task 2: `offsite.sh` — mehrere Ziele

**Files:**
- Modify: `scripts/offsite.sh`
- Test: `scripts/tests/test_offsite.sh`, `scripts/tests/test_offsite_busybox.sh`

**Interfaces:**
- Ablage je Ziel `<inst>/offsite/ziele/<id>/` (`<id>` `^[a-z0-9-]{1,32}$`): `rclone.conf`, `ziel.env` mit `OFFSITE_NAME`, `OFFSITE_ART`, `OFFSITE_LOESCHEN`, `OFFSITE_AUFBEWAHRUNG_TAGE`, `OFFSITE_PAUSIERT` (`1`/leer), `OFFSITE_AKTIV_AB` (UTC ISO, leer = sofort), `OFFSITE_ANGELEGT_VON`, optional `OFFSITE_HOSTKEY`; wartende Änderung in `…/<id>/neu/` (wird von `offsite.sh` ignoriert). Alte Ablage `offsite/offsite.env` + `offsite/rclone.conf` gilt als Ziel `standard`, solange `ziele/standard/` fehlt.
- **Einzellauf** (`OFFSITE_ZIEL_ID=<id>`, `OFFSITE_KONFIG_DIR=<dir>`): liest `ziel.env`, sonst `offsite.env`; Status `$BACKUP_DIR/offsite-<id>.json` (Felder wie bisher `offsite.json`); mit `OFFSITE_RAHMEN=1` ohne eigene Sperre und ohne `.offsite-laeuft`.
- **Rahmen** (ohne `OFFSITE_ZIEL_ID`): Sperre `.offsite.lock` (Exit 75), `.offsite-laeuft`; Ziele in Namensreihenfolge; übersprungen: `OFFSITE_PAUSIERT=1`, `OFFSITE_AKTIV_AB` > jetzt; je Ziel Kindprozess `OFFSITE_RAHMEN=1 OFFSITE_ZIEL_ID=… OFFSITE_KONFIG_DIR=… "$0"`; ein Fehler hält die anderen nicht auf; `offsite-<id>.json` unbekannter IDs werden gelöscht.
- `offsite.json` (644): `{"ergebnis": "ok"|"fehler"|"nicht_eingerichtet", "beginn", "ende", "ausloeser", "ziele": [{"id", "name", "art", "modus", "aufbewahrung_tage", "status": "aktiv"|"pausiert"|"wartend", "pausiert": bool, "aktiv_ab": str|null, "ergebnis", "beginn", "ende", "ordner_neu", "bytes_neu", "anbieter", "meldung", "letzte_erfolgreiche"}]}`; Ergebnisfelder aus `offsite-<id>.json` des Ziels (bei übersprungenen der letzte Stand). Exit Rahmen: 0 alle ok/keins, 1 mindestens eines gescheitert, 75 Sperre. Keine Ziele → `nicht_eingerichtet`, Exit 0.
- Marker für den Updater: Text `offsite/ziele` im Skript. `backup.sh` ruft weiter `offsite.sh` ohne Argumente (= Rahmen).

- [ ] **Step 1: Failing tests** (`test_offsite.sh`, Attrappe wie bisher, je Ziel eigenes Fake-Ziel über den Konfig-Pfad):
  - `test_mehrere_ziele_nacheinander`: Ziele `a`, `b` → beide bekommen die Ordner; `offsite.json` `ziele` hat 2 Einträge, `offsite-a.json`/`offsite-b.json` liegen.
  - `test_eines_scheitert_andere_laufen`: `a` Attrappe Exit 1 bei `lsf` → `b` lädt; Gesamt `fehler`, Exit 1; Eintrag `a` `ergebnis fehler`, `b` `ok`.
  - `test_pausiert_uebersprungen`: `OFFSITE_PAUSIERT=1` → kein rclone-Aufruf mit seiner Konfig, `status pausiert`.
  - `test_wartend_uebersprungen`: `OFFSITE_AKTIV_AB` = jetzt+1 h → `status wartend`, `aktiv_ab` gesetzt; `neu/` wird nie gelesen (Konfig dort mit Marker, Marker nie im Aufrufprotokoll).
  - `test_alte_ablage_ist_standard`: nur `offsite/offsite.env` + `rclone.conf` → Ziel `standard` lädt; liegt zusätzlich `ziele/standard/`, gilt nur diese.
  - `test_unbekannte_statusdatei_entfernt`: `offsite-weg.json` → gelöscht.
  - `test_rahmen_sperre`: gehaltene `.offsite.lock` → Exit 75, `offsite.json` unverändert.
  - `test_status_ohne_zielangaben` erweitert: Bucket/Passwort aus `rclone.conf` in keiner `offsite*.json`.
  - `test_offsite_busybox.sh`: Fall `mehrere` (zwei Ziele, eines pausiert) im Image `bash:5.2`.
- [ ] **Step 2:** `bash scripts/tests/test_offsite.sh; bash scripts/tests/test_offsite_busybox.sh` → FAIL.
- [ ] **Step 3: Implement** in `scripts/offsite.sh`: bisherigen Ablauf in `_ein_ziel` kapseln (Statusdatei-Name aus `OFFSITE_ZIEL_ID`, Sperre/`.offsite-laeuft` nur ohne `OFFSITE_RAHMEN`), neue `_ziele_auflisten` (gibt `id<TAB>dir` aus), `_rahmen`, `_zusammenfassung_schreiben` (JSON ohne jq, Werte aus `ziel.env` über `_env_wert` mit Datei-Parameter, alle Zeichenketten durch `_json_str`). Kopfkommentar anpassen.
- [ ] **Step 4:** beide Suiten → `ALLE TESTS GRUEN` (inkl. bestehender Fälle).
- [ ] **Step 5: Commit** `git add scripts/offsite.sh scripts/tests/test_offsite.sh scripts/tests/test_offsite_busybox.sh` — „offsite.sh: mehrere Ziele nacheinander“.

---

### Task 3: `offsite-einrichten.sh` — Ablage je Ziel, wartende Änderung, Umzug, Meldungscodes

**Files:**
- Modify: `scripts/offsite-einrichten.sh`
- Test: `scripts/tests/test_offsite_einrichten.sh`

**Interfaces:**
- Neue Optionen (je mit Umgebung, `--yes` liest nie `/dev/tty`): `--ziel ID` (`OFFSITE_ZIEL`, Vorgabe `standard`), `--name TEXT` (`OFFSITE_NAME`, Vorgabe `Standard`), `--aktiv-ab ISO` (`OFFSITE_AKTIV_AB`, leer = sofort), `--angelegt-von TEXT` (`OFFSITE_ANGELEGT_VON`), `--neu` (`OFFSITE_NEU=1`: Ausgabe nach `ziele/<id>/neu/`, Ziel muss existieren), `--crypt-aus-bestand` (`OFFSITE_CRYPT_AUS_BESTAND=1`: `password`/`password2` des Abschnitts `[convoyplan-offsite]` aus `ziele/<id>/rclone.conf` **verschleiert** übernehmen, ohne `_obscure`; Bestätigung entfällt), `--meldung-datei PFAD` (`OFFSITE_MELDUNG_DATEI`).
- `KONFIG_DIR` = `<inst>/offsite/ziele/<id>` bzw. `…/neu`; `OFFSITE_KONFIG_DIR` überschreibt weiter (Tests).
- `_alte_ablage_umziehen <inst>`: liegt `offsite/offsite.env` und fehlt `ziele/standard/`, werden `rclone.conf` → `ziele/standard/rclone.conf`, `offsite.env` → `ziele/standard/ziel.env` (+ `OFFSITE_NAME=Standard`, `OFFSITE_ART=<type des Ziel-Remotes>`) verschoben, Rechte 600/700. Regel steht zweimal (hier und `_offsite_alt_umziehen` in `sicherung.sh`, Task 9).
- `_uebernehmen` schreibt `ziel.env` (statt `offsite.env`) mit allen `OFFSITE_*`-Feldern aus Task 2.
- „Nie über Vorhandenes“: ohne `--neu` Abbruch, wenn `ziele/<id>/` existiert; mit `--neu` Abbruch, wenn `ziele/<id>/` fehlt oder `neu/` schon liegt.
- Meldungsdatei: genau ein Code je Lauf, eine Zeile: `ok`, `eingabe`, `vorhanden`, `ziel_unlesbar`, `ziel_belegt`, `crypt_passt_nicht`, `probe`, `loeschprobe_keine_sperre`, `loeschprobe_unschluessig`, `hostkey`, `rclone_image`. Nie Werte.

- [ ] **Step 1: Failing tests:**
  - `test_ziel_ablage`: `--yes --ziel z1 --name "Büro S3" --aktiv-ab 2026-12-10T08:00:00Z` → `offsite/ziele/z1/{rclone.conf,ziel.env}` (600, Verzeichnis 700), `ziel.env` enthält `OFFSITE_AKTIV_AB=2026-12-10T08:00:00Z`, `OFFSITE_NAME=Büro S3`, kein `offsite/offsite.env`.
  - `test_ohne_ziel_ist_standard_sofort`: ohne `--ziel` → `ziele/standard/`, `OFFSITE_AKTIV_AB=` leer.
  - `test_alte_ablage_wird_umgezogen`: alte Ablage vorhanden, Aufruf `--ziel z2` → `ziele/standard/ziel.env` mit `OFFSITE_LOESCHEN` der alten, alte Dateien weg, `z2` angelegt.
  - `test_ziel_vorhanden_bricht_ab`: `ziele/z1/` existiert → Exit 1, Meldungscode `vorhanden`, nichts geändert.
  - `test_neu_mit_crypt_aus_bestand`: bestehendes `z1`, `--neu --crypt-aus-bestand` mit neuem S3-Secret → `ziele/z1/neu/rclone.conf` trägt dieselben `password`/`password2`-Zeilen wie das alte (byte-gleich), neues Secret; Attrappe `obscure` nicht für crypt aufgerufen; kein Schlüsselblock auf stdout.
  - `test_meldung_codes`: Probe-Download abweichend → Datei enthält genau `probe`; S3 ohne Sperre → `loeschprobe_keine_sperre`; Erfolg → `ok`. Datei enthält nie das Secret.
- [ ] **Step 2:** `bash scripts/tests/test_offsite_einrichten.sh` → FAIL.
- [ ] **Step 3: Implement** in `scripts/offsite-einrichten.sh`: `_optionen_lesen` erweitern, `_pfade_bestimmen` (Ziel-Verzeichnis, `_ziel_id_gueltig`), `_alte_ablage_umziehen`, `_crypt_aus_bestand <conf>` (setzt `CRYPT_PW_OBSCURED`/`CRYPT_SALT_OBSCURED`, `_konfig_schreiben` nimmt sie dann wörtlich), `_meldung <code>` an jeder `_fehler`-Stelle mit Abbruch, `_uebernehmen` → `ziel.env`; Hilfe und Schlusstext („wirksam ab …“ bei `--aktiv-ab`).
- [ ] **Step 4:** Suite → `ALLE TESTS GRUEN` (bestehende Fälle auf `ziele/standard` umgestellt).
- [ ] **Step 5: Commit** `git add scripts/offsite-einrichten.sh scripts/tests/test_offsite_einrichten.sh` — „offsite-einrichten.sh: Ziele unter ziele/<id>, wartende Änderung, Meldungscodes“.

---

### Task 4: `offsite-einrichten.sh` — WebDAV, SFTP, OneDrive, Löschprobe allein

**Files:**
- Modify: `scripts/offsite-einrichten.sh`
- Test: `scripts/tests/test_offsite_einrichten.sh`

**Interfaces:**
- `--art` nimmt `s3|rclone|webdav|sftp|onedrive`; `anbieter` nur bei `s3` (sonst Exit 2, Code `eingabe`).
- WebDAV: `OFFSITE_WEBDAV_URL` (`^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]*)?$`), `OFFSITE_WEBDAV_VENDOR` (`nextcloud|owncloud|other`), `OFFSITE_WEBDAV_USER` (`^[ -~]{1,256}$`), `OFFSITE_WEBDAV_PASS` (`^[ -~]{1,512}$`, über `_obscure`) → `type = webdav`, `url`, `vendor`, `user`, `pass`; `ZIEL_BASIS=convoyplan`.
- SFTP: `OFFSITE_SFTP_HOST` (`^[A-Za-z0-9.-]{1,253}$`), `OFFSITE_SFTP_PORT` (1–65535, Vorgabe 22), `OFFSITE_SFTP_USER`, `OFFSITE_SFTP_PASS` **oder** `OFFSITE_SFTP_KEY_B64` (base64 eines PEM, dekodiert in `key_pem` mit `\n`-Escapes), `OFFSITE_SFTP_PFAD` (`^/?[A-Za-z0-9._/-]{1,256}$`, Vorgabe `convoyplan`). Host-Key: `${SSH_KEYSCAN:-ssh-keyscan} -p PORT HOST` → `known_hosts` im Konfig-Verzeichnis (600), `known_hosts_file = /config/rclone/known_hosts`; Fingerabdruck (`ssh-keygen -lf`, SHA256) als `OFFSITE_HOSTKEY` in `ziel.env` und Zeile `Host-Key: SHA256:…` auf stdout; kein Schlüssel → Exit 1, Code `hostkey`.
- OneDrive: `OFFSITE_ONEDRIVE_CLIENT_ID`, `OFFSITE_ONEDRIVE_TOKEN` (einzeiliges JSON mit `access_token`, `refresh_token`, `expiry`), `OFFSITE_ONEDRIVE_DRIVE_ID`, `OFFSITE_ONEDRIVE_DRIVE_TYPE` (`personal|business|documentLibrary`) → `type = onedrive`, `client_id`, `client_secret =` (leer), `token`, `drive_id`, `drive_type`; `ZIEL_BASIS=convoyplan`.
- `--nur-loeschprobe` (`OFFSITE_NUR_LOESCHPROBE=1`): mit bestehender `ziele/<id>/rclone.conf`, nur `_probe` + `_loeschprobe` (S3), schreibt nichts, Code `ok`/`loeschprobe_*`.

- [ ] **Step 1: Failing tests:** `test_webdav_konfiguration` (Abschnitt hat `vendor = nextcloud`, `pass` ist verschleiert — Attrappe `obscure` liefert `OBS(<wert>)`; Passwort mit Leerzeichen und `"` kommt über stdin an, nie als Argument im Aufrufprotokoll); `test_sftp_mit_schluessel_und_hostkey` (`SSH_KEYSCAN`-Attrappe; `known_hosts` 600; `ziel.env` hat `OFFSITE_HOSTKEY=SHA256:`; `key_pem` einzeilig; Schlüsseltext nie auf stdout); `test_sftp_ohne_hostkey_bricht_ab` (Code `hostkey`); `test_onedrive_konfiguration` (`client_secret =` leer, `token = {"access_token"…}` einzeilig, `drive_type = personal`); `test_anbieter_nur_bei_s3` (`--art webdav --loeschen anbieter` → Exit 2); `test_nur_loeschprobe_schreibt_nichts` (Dateiliste vorher = nachher).
- [ ] **Step 2:** Suite → FAIL.
- [ ] **Step 3: Implement** `_webdav_abschnitt`, `_sftp_abschnitt`, `_hostkey_holen`, `_onedrive_abschnitt`, Prüffunktionen wie oben, Zweig `OFFSITE_NUR_LOESCHPROBE` in `main`; `_hilfe` ergänzen.
- [ ] **Step 4:** Suite → `ALLE TESTS GRUEN`.
- [ ] **Step 5: Commit** `git add scripts/offsite-einrichten.sh scripts/tests/test_offsite_einrichten.sh` — „offsite-einrichten.sh: WebDAV, SFTP und OneDrive“.

---

### Task 5: Installer und Deinstallation — Zeitplan beim Updater, Unit mit Auslöser

**Files:**
- Modify: `scripts/install.sh`, `scripts/uninstall.sh`
- Test: `scripts/tests/test_install.sh`, `scripts/tests/test_uninstall.sh`

**Interfaces:**
- `_backup_pfade_in_env` schreibt zusätzlich `BACKUP_ZEITPLAN=updater` (immer) und `BACKUP_UHRZEIT=03:15` (nur falls fehlt); vorhandene Zeilen bleiben.
- `_backup_unit` enthält `Environment="BACKUP_AUSLOESER=timer"`. Timer unverändert (`03:15`, `RandomizedDelaySec=30min`).
- `uninstall.sh`: `_backup_dir_ermitteln <dir>` — `SICHERUNG_ZIEL` aus `.env` (absolut) vor `BACKUP_DIR` der Unit vor `<dir>/backups`.
- Kein neuer Schalter: keine neue Frage, also keine neue Option.

- [ ] **Step 1: Failing tests:** `test_install.sh` — `_backup_unit /opt/cp /srv/b` enthält `Environment="BACKUP_AUSLOESER=timer"`; `_backup_pfade_in_env` auf `.env` ohne Zeilen → `BACKUP_ZEITPLAN=updater`, `BACKUP_UHRZEIT=03:15`; mit `BACKUP_UHRZEIT=05:00` bleibt `05:00`; ganze Installation (Attrappen) → `.env` hat `BACKUP_ZEITPLAN=updater`. `test_uninstall.sh` — Unit `BACKUP_DIR=/alt`, `.env` `SICHERUNG_ZIEL=$DIR/backups/neu`, `--delete-data` ohne `--delete-backups` → `$DIR/backups/neu` bleibt.
- [ ] **Step 2:** `bash scripts/tests/test_install.sh; bash scripts/tests/test_uninstall.sh` → FAIL.
- [ ] **Step 3: Implement** wie oben; Kommentar an `_backup_unit` (Auslöser für das Überspringen in `backup.sh`).
- [ ] **Step 4:** beide Suiten → grün.
- [ ] **Step 5: Commit** `git add scripts/install.sh scripts/uninstall.sh scripts/tests/test_install.sh scripts/tests/test_uninstall.sh` — „Installer: Zeitplan beim Updater, Unit meldet Auslöser timer“.

---

### Task 6: Updater — Pfadregel, Ermitteln, Auftragskern, Auftrag `einbinden`

**Files:**
- Modify: `docker/updater/sicherung.sh`, `docker/updater/update-images.sh`
- Test: `docker/updater/tests/test_sicherung.sh`

**Interfaces:**
- `_sich_pfad_pruefen <pfad> <installation>` → stdout Fehlertext (deutsch), Exit 1; gültig Exit 0, keine Ausgabe (Regel siehe Global Constraints).
- `SICHERUNG_HELFER_IMAGE="${SICHERUNG_HELFER_IMAGE:-alpine}"`; `_sich_helfer <inst> <sh-skript> [args…]` = `docker run --rm -i -v "<inst>:<inst>" "$SICHERUNG_HELFER_IMAGE" sh -c "<skript>" sh args…`.
- `sicherung_ermitteln` (einmal beim Start und nach `einbinden`/`verzeichnis`) → `${SICHERUNG_STATUS_DIR}/einbinden-ermittelt.json`:
  `{"moeglich": bool, "grund": str|null, "installation": str|null, "ziel": str|null, "ziel_quelle": "unit"|"verzeichnis"|"vorschlag"|null, "skripte_veraltet": bool, "timer_gefunden": bool, "unit_ohne_ausloeser": bool, "befehl": str|null}`.
  Installation = `dirname "$STACK_FILE_PATH"`; Unit gelesen mit `docker run --rm -v /etc/systemd/system:/sd:ro alpine sh -c 'cat /sd/convoyplan-backup.service; …'` (**Verzeichnis**-Mount, nur diese Datei gelesen; `timer_gefunden` = `/sd/convoyplan-backup.timer` existiert). `moeglich=false` mit Grund, wenn: `STACK_FILE_PATH` leer/`/dev/null`; `/stack/docker-compose.yml` enthält `SICHERUNG_INSTALLATION` nicht („Compose-Datei zu alt — erst das nächste Update einspielen“); `_spawn_restart_helper` nicht definiert (Variante `update.sh`: „Nur mit dem Image-Updater möglich“); Ziel verletzt die Pfadregel. `skripte_veraltet`: `backup.sh` fehlt oder ohne `BACKUP_ZEITPLAN`, oder `offsite.sh` ohne `offsite/ziele`. `befehl` = `curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir <installation>`.
- Spiegel `sicherung.json` bekommt `"einbinden": <ermittelt|null>` und oben `"ziel": "<BACKUP_DIR>"|null`.
- Aufträge: `AUFTRAEGE_DIR="${SICHERUNG_STATUS_DIR}/auftraege"` (wird vom Updater **nie** angelegt), `auftraege_runde` (aus `sicherung_runde`): ältester `*.json` ohne `.ergebnis.`, Name `^[0-9a-f-]{36}\.json$`, sonst löschen; Art-Prüfung; Auftrag zum Stack (`einbinden`, `verzeichnis`) bleibt liegen, solange `_stack_beschaeftigt` (`sicherung_haelt_deploy`, `.offsite-laeuft` frisch und nicht verwaist, `region_switch_blocked`, `${TRIGGER_FILE}` liegt); sonst Datei nach `/tmp/auftrag.$$` (600) kopieren, **Original löschen**, ausführen, Kopie löschen.
- `_auftrag_wert <datei> <schluessel>`: Wert per `sed` aus einzeiligem JSON, nur `[A-Za-z0-9+/=]*`, dann `base64 -d`; fehlt → leer.
- `_auftrag_ergebnis <uuid> <art> <ok:true|false> <code> [json-zusatz]` → `<uuid>.ergebnis.json` (644, tmp+mv): `{"auftrag", "art", "ok", "code", "meldung", "ende", …zusatz}`; `meldung` = fester Text aus `_auftrag_text <code>`. Details nur nach `${SICHERUNG_STATUS_DIR}/auftraege.log` (ohne Werte; rclone-Ausgabe läuft durch `_log_filtern`, das Zeilen mit `pass|secret|token|key|password` verwirft).
- `_release_ref_kanal` (update-images.sh): Ref-Wahl aus `_update_stack_file` herausgelöst; beide benutzen sie.
- `_auftrag_einbinden <datei>`: Felder `ziel` (optional), `von`. Ziel = Auftrag oder ermittelt; Pfadregel erneut; vier Skripte `backup.sh offsite.sh offsite-einrichten.sh restore.sh` von `https://raw.githubusercontent.com/${GITHUB_REPO}/<ref>/scripts/<s>` nach `/tmp`, jedes nicht leer und `#!` in Zeile 1, sonst keines (Code `download`); Hilfscontainer: Skripte nach `<inst>/scripts/` (755), `mkdir -p` Ziel (700); `.env` per `_sich_env_ergaenzen` (stdin→stdout, `KEY=VAL` setzt, `KEY?=VAL` nur falls fehlt, Rest bytegleich) mit `SICHERUNG_INSTALLATION=<inst> SICHERUNG_ZIEL=<ziel> BACKUP_ZEITPLAN=updater BACKUP_RETENTION_DAYS?=14 BACKUP_UHRZEIT?=03:15`, geschrieben per `cat >` in die bestehende Datei; Ergebnis `ok`; `export SICHERUNG_INSTALLATION SICHERUNG_ZIEL`; `_spawn_restart_helper`.

- [ ] **Step 1: Failing tests** (`test_sicherung.sh`, neue `docker`-Attrappe in `$TMP/bin`, die `run … sh -c SKRIPT` lokal ausführt — gleiche absolute Pfade machen das möglich — und Argumente nach `$TMP/docker.proto` schreibt; `curl`-Attrappe liefert Skripte aus `$TMP/release/`):
  - `fall_pfadregel`: Tabelle — gültig: `/srv/sich`, `/etc2/x`, `$INST/backups`, `$INST/backups/alt`; ungültig: `/`, `relativ`, `/srv/../etc`, `/srv/./x`, `/srv//x`, `/etc/x`, `/var/lib/docker/v`, `$INST`, `$INST/daten`, `$INST/backups2`, `/srv/a b`.
  - `fall_ermitteln_unit`: Unit mit `Environment="BACKUP_DIR=/srv/b"` → `ziel /srv/b`, `ziel_quelle unit`, `unit_ohne_ausloeser true`; Protokoll zeigt Mount `/etc/systemd/system:/sd:ro`, nie einen Datei-Mount der Unit.
  - `fall_ermitteln_vorschlag`: keine Unit, kein `backups` → `ziel <inst>/backups`, `ziel_quelle vorschlag`, `befehl` enthält `--dir <inst>`.
  - `fall_ermitteln_compose_alt`: Compose ohne `SICHERUNG_INSTALLATION` → `moeglich false`, Grund nennt das Update.
  - `fall_einbinden`: Auftrag `{"art":"<b64 einbinden>","von":"…"}` → vier Skripte in `$INST/scripts` (755), `.env` behält Fremdzeilen und Rechte 600, hat die fünf Schlüssel; vorhandenes `BACKUP_RETENTION_DAYS=60` bleibt; Auftragsdatei weg, Ergebnis `ok true`; Restart-Helper mit `SICHERUNG_ZIEL` in der Env-Datei.
  - `fall_einbinden_download_teilweise`: `restore.sh` fehlt im Release → kein Skript geschrieben, `.env` unverändert, `code download`.
  - `fall_einbinden_wartet`: `.laeuft` frisch → Auftrag bleibt liegen, kein Ergebnis.
  - `fall_auftrag_unbekannt`: `art` `rm_rf` → gelöscht, Ergebnis `code art`; Dateiname `../x.json` → nie gelesen.
  - Verdrahtung: `update.sh` und `update-images.sh` rufen `sicherung_runde` (enthält `auftraege_runde`); `_update_stack_file` ruft `_release_ref_kanal`.
- [ ] **Step 2:** `bash docker/updater/tests/test_sicherung.sh` → FAIL.
- [ ] **Step 3: Implement** die Funktionen oben in `docker/updater/sicherung.sh` (Kopfkommentar: Liste erweitern), `_release_ref_kanal` in `update-images.sh`, Aufruf `sicherung_ermitteln` vor der Hauptschleife beider Varianten.
- [ ] **Step 4:** Suite → `ALLE TESTS GRUEN`; zusätzlich `bash docker/updater/tests/test_update_lock_precedence.sh` (mountet `sicherung.sh`) grün.
- [ ] **Step 5: Commit** `git add docker/updater/sicherung.sh docker/updater/update-images.sh docker/updater/update.sh docker/updater/tests/test_sicherung.sh` — „Updater: Sicherung einbinden per Auftrag“.

---

### Task 7: Updater — täglicher Zeitplan und Auftrag `zeitplan`

**Files:**
- Modify: `docker/updater/sicherung.sh`, `docker/updater/Dockerfile`
- Test: `docker/updater/tests/test_sicherung.sh`

**Interfaces:**
- `_sich_env_lesen <schluessel>`: aus `${CONVOYPLAN_DIR}/.env` (Mount `:ro`), ohne Ausführen. Zeitplan wird so je Runde neu gelesen, kein Neustart nötig.
- `_sich_heute` (`TZ="${SICHERUNG_TZ:-Europe/Berlin}" date +%Y-%m-%d`) und `_sich_jetzt_hm` (`… date +%H:%M`) als eigene Funktionen, die Tests nach dem `source` überschreiben.
- `sicherung_zeitplan_pruefen` (aus `sicherung_runde`): nur eingebunden, `BACKUP_ZEITPLAN=updater`, `backup.sh` enthält `BACKUP_ZEITPLAN`; `_sich_jetzt_hm` ≥ `BACKUP_UHRZEIT` (Vorgabe `03:15`, ungültig → Vorgabe), Merker `${SICHERUNG_STATUS_DIR}/backup-zeitplan.tag` ≠ `_sich_heute`, keine Sicherung läuft → Merker schreiben, dann `BACKUP_AUSLOESER=zeitplan BACKUP_DIR="$BACKUP_DIR" bash "$CONVOYPLAN_DIR/scripts/backup.sh" > …/backup.log 2>&1 &`.
- Spiegel: `"zeitplan": {"art": "updater"|"timer", "uhrzeit": "HH:MM", "aufbewahrung_tage": int|null, "letzter_start_tag": str|null, "tz": "Europe/Berlin"}`.
- `_auftrag_zeitplan`: Felder `uhrzeit` (`^([01][0-9]|2[0-3]):[0-5][0-9]$`), `aufbewahrung_tage` (1–365); `.env` per Hilfscontainer (`BACKUP_UHRZEIT=…`, `BACKUP_RETENTION_DAYS=…`); Ergebnis `ok`; kein Neustart.
- Dockerfile: `apk add --no-cache git bash curl tzdata openssh-client`.

- [ ] **Step 1: Failing tests** (`_sich_heute`/`_sich_jetzt_hm` im Test überschrieben): `fall_zeitplan_startet_einmal` (`03:15`/`03:20` → startet, `backup.sh`-Attrappe sieht `BACKUP_AUSLOESER=zeitplan`; zweiter Aufruf am selben Tag startet nicht; Merker = `_sich_heute`; neuer Tag → startet wieder); `fall_zeitplan_vor_uhrzeit` (`03:14` → nichts); `fall_zeitplan_ungueltige_uhrzeit` (`BACKUP_UHRZEIT=25:00` → wie `03:15`); `fall_zeitplan_tz_vorgabe` (ohne `SICHERUNG_TZ` ruft die echte `_sich_heute` `date` mit `TZ=Europe/Berlin` — am Quelltext geprüft); `fall_zeitplan_timer` (`BACKUP_ZEITPLAN` fehlt → nie); `fall_zeitplan_altes_backup_sh` (ohne Marker → nie); `fall_zeitplan_laeuft_schon` (`.laeuft` frisch → nichts, Merker unverändert); `fall_auftrag_zeitplan` (`.env` hat neue Werte, Fremdzeilen bleiben; `uhrzeit 24:00` → `code eingabe`, `.env` unverändert); Spiegel enthält `"zeitplan": {"art": "updater"`; Dockerfile enthält `tzdata` und `openssh-client`.
- [ ] **Step 2:** Suite → FAIL.
- [ ] **Step 3: Implement** wie oben.
- [ ] **Step 4:** Suite → grün.
- [ ] **Step 5: Commit** `git add docker/updater/sicherung.sh docker/updater/Dockerfile docker/updater/tests/test_sicherung.sh` — „Updater: tägliche Sicherung nach Uhrzeit“.

---

### Task 8: Updater — Auftrag `verzeichnis` mit Mitnahme und Rückfall

**Files:**
- Modify: `docker/updater/sicherung.sh`
- Test: `docker/updater/tests/test_sicherung.sh`

**Interfaces:**
- `_auftrag_verzeichnis`: Felder `ziel`, `mitnehmen` (`1`/`0`), `von`. Prüfungen: eingebunden; `_sich_pfad_pruefen`; neu ≠ alt, keines im anderen enthalten (Code `pfad`); `_stack_beschaeftigt` → liegen lassen.
- Hilfscontainer mit `-v <inst>:<inst> -v <alt>:<alt> -v <neu-elternteil>:<neu-elternteil>` (Elternteil existiert; sonst Code `pfad`): `realpath` des Elternteils erneut gegen die Regel (Symlink), `mkdir -p neu`, `chmod 700`; `neu` darf weder `20*` noch Statusdateien enthalten (Code `ziel_belegt`). Mitnahme: `cp -a` je `20*`-Ordner und `sicherungen.json letzter-lauf.json offsite.json offsite-*.json` nach `neu`; scheitert ein Schritt → alles Kopierte in `neu` löschen, Code `mitnahme`, nichts umgestellt; sonst Originale löschen.
- Danach `.env` (`SICHERUNG_ZIEL=<neu>`), `export SICHERUNG_ZIEL=<neu>`, `sicherung_ermitteln`, Ergebnis `ok`, `_spawn_restart_helper`.

- [ ] **Step 1: Failing tests:** `fall_verzeichnis_mit_mitnahme` (zwei Ordner + `letzter-lauf.json` in alt → in neu, alt leer, `.env` neu, Restart-Env enthält `SICHERUNG_ZIEL=<neu>`); `fall_verzeichnis_ohne_mitnahme` (alt unverändert); `fall_verzeichnis_mitnahme_scheitert` (`cp`-Attrappe scheitert beim zweiten Ordner → alt vollständig, neu ohne Ordner, `.env` alt, kein Restart, `code mitnahme`); `fall_verzeichnis_ziel_belegt`; `fall_verzeichnis_symlink` (Elternteil `$TMP/link` → `/etc`, Ziel `$TMP/link/sich` → `code pfad`, nichts angelegt); `fall_verzeichnis_waehrend_upload` (`.offsite-laeuft` frisch, Sperre gehalten → Auftrag bleibt).
- [ ] **Step 2:** Suite → FAIL.
- [ ] **Step 3: Implement** `_auftrag_verzeichnis` und das Helferskript (POSIX `sh`, busybox `cp -a`).
- [ ] **Step 4:** Suite → grün.
- [ ] **Step 5: Commit** `git add docker/updater/sicherung.sh docker/updater/tests/test_sicherung.sh` — „Updater: Sicherungsverzeichnis wechseln samt Mitnahme“.

---

### Task 9: Updater — Ziele im Spiegel, Ziel-Aufträge, Aktivierung

**Files:**
- Modify: `docker/updater/sicherung.sh`
- Test: `docker/updater/tests/test_sicherung.sh`

**Interfaces:**
- `OFFSITE_WARTEZEIT_S=86400`, fest (kein Umgebungs-Haken); Tests prüfen Aktivierung, indem sie `OFFSITE_AKTIV_AB` in der Vergangenheit direkt in die Dateien schreiben.
- Spiegel-Block `offsite` erweitert: `"ziele": [{"id", "name", "art", "modus", "aufbewahrung_tage", "pausiert": bool, "aktiv_ab": str|null, "aenderung_ab": str|null, "hostkey": str|null, "angelegt_von": str|null}]` aus `ziel.env` (nur diese Schlüssel, `_ziel_env_wert`) bzw. alte Ablage als `standard`; `"status"` = rohes `offsite.json`; `"aktiviert": […]` aus `${SICHERUNG_STATUS_DIR}/offsite-aktiviert.json` (je `{"schluessel": "<id>:<aktiv_ab>", "id", "name", "art", "aenderung": bool, "at"}`, die letzten 20). `rclone.conf` wird nie gelesen.
- `_offsite_alt_umziehen` (wie Task 3) vor jedem Auftrag an `standard`.
- `_ziel_einrichten <datei> <id> <neu:0|1>`: Env-Datei (umask 077) mit `OFFSITE_*`-Variablen aus dem Auftrag (einzeilig; SFTP-Schlüssel bleibt `OFFSITE_SFTP_KEY_B64`), `docker create --rm --env-file … -v /var/run/docker.sock:/var/run/docker.sock -v <inst>:<inst> --entrypoint bash "${UPDATER_IMAGE}" <inst>/scripts/offsite-einrichten.sh --yes --ziel <id> [--neu --crypt-aus-bestand] --aktiv-ab <t> --meldung-datei /tmp/m` → Env-Datei **sofort nach `create` löschen** → `docker start -a`; Ausgabe gefiltert ins Log; Code aus der Meldungsdatei (per `docker cp` aus dem Container gelesen, oder `--meldung-datei` unter `<inst>/offsite/.meldung-<uuid>` und danach per Helfer gelöscht).
- Aufträge (Felder base64, Namen wie Task 13):
  - `ziel_anlegen`: `aktiv_ab_effektiv = max(auftrag.aktiv_ab, jetzt + 86400)`; Ergebnis `{"aktiv_ab": …, "hostkey": …}`.
  - `ziel_aendern`: braucht Wartezeit, wenn Zugangsdaten im Auftrag **oder** `loeschen` von `anbieter` auf `server` **oder** `aufbewahrung_tage` < bisher (Regel steht zweimal: hier `_ziel_braucht_wartezeit`, Backend `offsite_ziele.braucht_wartezeit`). Dann: mit Zugangsdaten `_ziel_einrichten … neu=1`, sonst `neu/ziel.env` per Helfer; `OFFSITE_AKTIV_AB` = `max(auftrag, jetzt+86400)`. Ohne Wartezeit sofort in `ziel.env`; Wechsel auf `anbieter` erst nach `--nur-loeschprobe` ok.
  - `ziel_pausieren`/`ziel_fortsetzen`: `OFFSITE_PAUSIERT=1`/leer. `ziel_entfernen`: `rm -rf ziele/<id>` und `offsite-<id>.json` bleibt bis zum nächsten Rahmenlauf. `ziel_abbrechen`: liegt `neu/` → löschen; ist das Ziel selbst noch wartend (`AKTIV_AB` > jetzt) → Ziel löschen; sonst Code `schon_aktiv`.
- `offsite_aktivieren` (je Runde): `neu/ziel.env` mit `AKTIV_AB` ≤ jetzt → per Helfer `neu/rclone.conf` (falls da) und `neu/ziel.env` an ihren Platz (je `mv`, gleiche Partition), `neu/` weg, Ereignis `aenderung: true`; Ziel mit `AKTIV_AB` ≤ jetzt ohne Ereignis-Schlüssel → Ereignis `aenderung: false`.
- Texte (`_auftrag_text`) u. a.: `ok` „Erledigt.“, `probe` „Die Probe am Ziel ist gescheitert — Adresse, Zugang und Netz prüfen.“, `loeschprobe_keine_sperre` „Am Bucket fehlt eine Sperrfrist (Object Lock) — mit Modus „server“ einrichten oder die Sperrfrist einstellen.“, `ziel_belegt` „Am Ziel liegt schon eine Kopie — Passwort und Salt der alten Einrichtung eingeben oder einen anderen Ordner wählen.“, `schon_aktiv` „Die Änderung ist bereits wirksam.“

- [ ] **Step 1: Failing tests:**
  - `fall_ziele_im_spiegel`: zwei Ziele, eines mit `neu/` → `ziele` hat beide, `aenderung_ab` gesetzt; Marker `GEHEIM-XYZ` aus beiden `rclone.conf` steht weder in `sicherung.json` noch in `auftraege.log`.
  - `fall_ziel_anlegen`: Auftrag mit S3-Werten → Einrichten-Aufruf (Attrappe) bekommt `--ziel` und `--aktiv-ab`; Env-Datei existiert nach `create` nicht mehr; kein Geheimnis in `docker.proto` (Argumente); Ergebnis `ok` mit `aktiv_ab`.
  - `fall_geheimnis_sonderzeichen`: Secret `a"b\c'd $(touch $TMP/boom) e=f` → kommt bytegleich in der Env-Datei an (Attrappe vergleicht), `$TMP/boom` entsteht nie.
  - `fall_wartezeit_erzwungen`: `ziel_aendern` mit Zugangsdaten und `aktiv_ab` = gestern → `neu/ziel.env` hat `AKTIV_AB` ≥ jetzt+86400−5; `ziel_anlegen` mit leerem `aktiv_ab` ebenso.
  - `fall_aendern_sofort`: Aufbewahrung 30→60 → `ziel.env` sofort, kein `neu/`; 60→30 → `neu/`.
  - `fall_anbieter_braucht_loeschprobe`: Probe scheitert → Modus bleibt `server`, Code `loeschprobe_keine_sperre`.
  - `fall_pausieren_entfernen_abbrechen`: je Auftrag Zustand im Dateisystem; Abbrechen nach Aktivierung → `schon_aktiv`.
  - `fall_aktivierung`: `neu/` mit `AKTIV_AB` in der Vergangenheit (direkt geschrieben) → getauscht, Ereignis in `offsite-aktiviert.json`; zweite Runde → kein zweites Ereignis.
  - `fall_alte_ablage_umzug`: Auftrag `ziel_pausieren` an `standard` bei alter Ablage → zuerst umgezogen.
- [ ] **Step 2:** Suite → FAIL.
- [ ] **Step 3: Implement** obige Funktionen; `_offsite_grund` gilt als eingerichtet, sobald ein Ziel oder die alte Ablage liegt; `offsite_aktivieren` in `sicherung_runde`.
- [ ] **Step 4:** Suite → grün.
- [ ] **Step 5: Commit** `git add docker/updater/sicherung.sh docker/updater/tests/test_sicherung.sh` — „Updater: Ziele der Kopie außer Haus anlegen, ändern, aktivieren“.

---

### Task 10: Backend — Status mit Einbinden, Zeitplan und Zielliste

**Files:**
- Modify: `backend/app/services/sicherung.py`
- Test: `backend/tests/test_sicherung_status.py`

**Interfaces:**
- `status(spiegel, jetzt)` ergänzt:
  - `"einbinden"`: Positivliste `_EINBINDEN_FELDER = ("moeglich","grund","installation","ziel","ziel_quelle","skripte_veraltet","timer_gefunden","unit_ohne_ausloeser","befehl")` aus `spiegel["einbinden"]`, sonst `None`; auch bei `nicht_eingebunden`, nie bei `updater_alt`.
  - `"zeitplan"`: `{"art","uhrzeit","aufbewahrung_tage","tz"}` oder `None`.
  - `"ziel"`: `spiegel["ziel"]` vor `index["ziel"]`.
  - `"offsite"`: `{"zustand","grund","laeuft","ziele": [...]}` (`aktiviert` liest nur die Schleife aus Task 13, nicht die API); je Ziel `_ZIEL_FELDER = ("id","name","art","modus","aufbewahrung_tage","pausiert","aktiv_ab","aenderung_ab","hostkey","angelegt_von")` plus aus dem Laufstand (`status.ziele[id]`, `_OFFSITE_FELDER`) `letzter_lauf`, `letzte_erfolgreiche`, `anbieter`, und `"zustand": "ok"|"warnung"|"fehler"|"pausiert"|"wartend"`, `"grund"`.
  - Gesamt: keine Ziele → `nicht_eingerichtet`; nur wartende → `nicht_eingerichtet` (Grund „Ziel wird am … aktiv“); alle aktiven pausiert → `warnung` „Alle Ziele sind pausiert — es wird nichts außer Haus kopiert.“; sonst schlechtester der aktiven (`fehler` > `warnung` > `ok`). `laeuft`/`verwaist`/abgebrochen wie bisher am Gesamtblock.
  - Spiegel ohne `ziele` (älterer Updater) → ein Ziel `standard` aus dem bisherigen Block.

- [ ] **Step 1: Failing tests:** `test_einbinden_block_positivliste` (Zusatzfeld `"secret": "x"` fällt weg), `test_einbinden_auch_bei_nicht_eingebunden`, `test_zeitplan_block`, `test_ziel_aus_spiegel_vor_index`, `test_offsite_gesamt_schlechtester_aktiver`, `test_pausiert_und_wartend_zaehlen_nicht`, `test_nur_wartend_ist_nicht_eingerichtet`, `test_alle_pausiert_ist_warnung`, `test_alter_spiegel_wird_ziel_standard`, `test_ziel_felder_nur_positivliste` (`secret_access_key`, `token` im Spiegel-Ziel → nicht in `json.dumps(status(...))`).
- [ ] **Step 2:** `cd backend && pytest tests/test_sicherung_status.py -q` → FAIL.
- [ ] **Step 3: Implement** `_einbinden`, `_zeitplan`, `_ziel_zustand(ziel: dict, lauf: dict|None, jetzt) -> dict`, `_offsite` auf Liste umbauen; Docstring der Regeln ergänzen.
- [ ] **Step 4:** `pytest tests/test_sicherung_status.py -q` → PASS; `ruff check app/`.
- [ ] **Step 5: Commit** `git add backend/app/services/sicherung.py backend/tests/test_sicherung_status.py` — „Sicherungsstatus: Einbinden, Zeitplan, mehrere Ziele“.

---

### Task 11: Backend — Pfadregel, Auftragsablage, Einbinden und Zeitplan

**Files:**
- Create: `backend/app/services/sicherung_pfad.py`, `backend/app/services/sicherung_auftrag.py`, `backend/app/schemas/sicherung.py`, `backend/app/api/routes/sicherung_verwaltung.py`
- Modify: `backend/app/main.py` (Router), `backend/app/services/audit.py`
- Test: `backend/tests/test_sicherung_pfad.py`, `backend/tests/test_sicherung_auftraege.py`

**Interfaces:**
- `sicherung_pfad.pruefen(pfad: str, installation: str | None) -> str | None` (Fehlertext oder `None`); `VERBOTEN = ("/proc","/sys","/dev","/etc","/usr","/bin","/sbin","/lib","/boot","/run","/var/lib/docker")`.
- `sicherung_auftrag`: `AUFTRAEGE_DIR = "/update_status/auftraege"`, `VERFALL_S = 600`, `ARTEN = frozenset({"einbinden","verzeichnis","zeitplan","ziel_anlegen","ziel_aendern","ziel_pausieren","ziel_fortsetzen","ziel_entfernen","ziel_abbrechen"})`;
  `schreiben(art: str, felder: dict[str, str]) -> str` (uuid4; einzeiliges JSON, **jeder** Wert `base64(utf-8)`, Schlüssel `^[a-z_]+$`; `os.open(..., O_CREAT|O_EXCL|O_WRONLY, 0o600)`; Verzeichnis 700; `OSError` → `AblageFehler`);
  `ergebnis(auftrag_id: str, jetzt: float) -> dict` → `{"status": "offen"|"fertig"|"verfallen", "ok"?, "code"?, "meldung"?, "aktiv_ab"?, "hostkey"?}` (ID muss UUID sein, sonst `KeyError` → 404; Felder des Ergebnisses nur über Positivliste);
  `aufraeumen(jetzt: float) -> int` (Aufträge > 600 s löschen und als `<id>.verfallen` merken; Ergebnisse/Merker > 3600 s löschen).
- Audit: `SICHERUNG_EINGEBUNDEN = "admin.sicherung.eingebunden"`, `SICHERUNG_ZEITPLAN = "admin.sicherung.zeitplan_geaendert"`, `SICHERUNG_VERZEICHNIS = "admin.sicherung.verzeichnis_geaendert"`.
- Router `sicherung_verwaltung.router` (prefix `/api/admin/sicherung`, `require_superadmin`):
  - `POST /einbinden` Body `EinbindenAnfrage{ziel: str | None}` → 202 `{"auftrag": id}`; 409, wenn Zustand nicht `nicht_eingebunden` oder `einbinden.moeglich` false (Detail = Grund); 422 bei Pfadregel (mit `einbinden.installation`).
  - `PUT /zeitplan` Body `ZeitplanAnfrage{uhrzeit: constr(pattern=r"^([01]\d|2[0-3]):[0-5]\d$"), aufbewahrung_tage: conint(ge=1, le=365)}` → 202; 409 wenn nicht eingebunden.
  - `GET /auftraege/{auftrag_id}` → `ergebnis()`.
  - Schemas mit `model_config = ConfigDict(extra="forbid")`.

- [ ] **Step 1: Failing tests:**
  - `test_sicherung_pfad.py`: Tabelle wie Task 6 (`@pytest.mark.parametrize`); `test_shell_und_python_gleich` ruft `bash -c 'source docker/updater/sicherung.sh; _sich_pfad_pruefen "$1" "$2"'` je Fall und vergleicht gültig/ungültig.
  - `test_sicherung_auftraege.py`: `test_auftrag_datei_600_und_base64` (`stat` 0o600; jeder Wert passt auf `^[A-Za-z0-9+/=]*$`); `test_sonderzeichen_rundreise` (Wert `a"b\\c'd $(touch x)\nzeile` → `bash _auftrag_wert` liefert ihn bytegleich); `test_verfall_nach_10_minuten` (`aufraeumen(t0+601)` löscht, `ergebnis` → `verfallen`); `test_ergebnis_positivliste`; `test_auftrag_id_kein_pfad` (`../x` → 404); `test_einbinden_202_audit` (Audit-Aufruf mit `admin.sicherung.eingebunden`, Datei mit `art`); `test_einbinden_eingebunden_409`; `test_einbinden_ungueltiges_ziel_422` (`/etc/x`); `test_zeitplan_grenzen` (`0`, `366`, `"3:15"`, `"24:00"` → 422; `14`, `"03:15"` → 202); `test_nicht_superadmin_403`.
- [ ] **Step 2:** `cd backend && pytest tests/test_sicherung_pfad.py tests/test_sicherung_auftraege.py -q` → FAIL.
- [ ] **Step 3: Implement** Module und Router; in `main.py` `app.include_router(sicherung_verwaltung.router)`.
- [ ] **Step 4:** Tests → PASS; `ruff check app/`.
- [ ] **Step 5: Commit** `git add backend/app/services/sicherung_pfad.py backend/app/services/sicherung_auftrag.py backend/app/schemas/sicherung.py backend/app/api/routes/sicherung_verwaltung.py backend/app/main.py backend/app/services/audit.py backend/tests/test_sicherung_pfad.py backend/tests/test_sicherung_auftraege.py` — „Backend: Aufträge an den Updater, Einbinden und Zeitplan“.

---

### Task 12: Backend — erneut anmelden und lokales Verzeichnis

**Files:**
- Create: `backend/app/services/sicherung_bestaetigung.py`
- Modify: `backend/app/services/passkey.py`, `backend/app/api/routes/sicherung_verwaltung.py`, `backend/app/schemas/sicherung.py`
- Test: `backend/tests/test_sicherung_bestaetigen.py`

**Interfaces:**
- `passkey.BESTAETIGUNG = "bestaetigung"` (Challenge an `user_id` gebunden).
- `sicherung_bestaetigung`: `GUELTIG_S = 300`, `HEADER = "X-Sicherung-Bestaetigung"`, `sitzung_kennung(credential: str) -> str` (SHA-256 hex, 32 Zeichen), `ausstellen(user: User, sitzung: str, jetzt: datetime) -> tuple[str, datetime]` (JWT `typ="sicherung_bestaetigt"`, `sub`, `tv`=token_version, `sitzung`, `exp`), `pruefen(token: str, user: User, sitzung: str) -> bool`.
- Dependency `require_bestaetigung(request, current=Depends(require_superadmin)) -> User`: fehlt/ungültig → 403 `{"grund": "bestaetigung_noetig", "meldung": "Bitte erneut anmelden."}`; Sitzung aus `deps.credential_from_request(request)`.
- `POST /bestaetigen` Body `BestaetigenAnfrage{passwort: str|None, code: str|None, challenge_id: str|None, credential: dict|None}` (genau Passwort **oder** Passkey) → 200 `{"bestaetigung": str, "gueltig_bis": iso}`; Passwort über `auth._checkpw`; MFA eingerichtet und `code` fehlt → 401 `{"grund": "code_noetig"}`; Code über `pyotp.TOTP(decrypt_secret(...)).verify(code, valid_window=1)`; Passkey über `verify_authentication_response(…, require_user_verification=True)` gegen einen Passkey **dieses** Benutzers, Zähler prüfen und speichern. Rate-Limit `rate_limit("sicherung-bestaetigen", max_attempts=10, window_seconds=300)`. Fehlschlag → Audit `LOGIN_FAILURE` mit `detail={"zweck": "sicherung"}`.
- `POST /bestaetigen/passkey` → `{"challenge_id", "options"}` (nur Passkeys des Benutzers in `allow_credentials`).
- `PUT /verzeichnis` (mit `require_bestaetigung`) Body `VerzeichnisAnfrage{ziel: str, mitnehmen: bool = True}` → 202 `{"auftrag"}`; 422 Pfadregel (Installation aus Spiegel `einbinden.installation`); 409 nicht eingebunden, Sicherung/Upload läuft, `region_switch.is_busy()`, Update-Trigger liegt; Audit `admin.sicherung.verzeichnis_geaendert` mit `{"ziel": …}`.

- [ ] **Step 1: Failing tests** (echte DB wie `test_passkey_anmeldung.py`; `Geraet` von dort importiert): `test_passwort_ohne_mfa`, `test_passwort_falsch_401`, `test_mfa_braucht_code`, `test_mfa_code_falsch_401`, `test_passkey_bestaetigt` (Software-Authenticator, `uv=True`), `test_passkey_ohne_uv_401`, `test_passkey_eines_anderen_401`, `test_token_nach_300_s_ungueltig` (`jetzt` + 301 s), `test_token_anderer_sitzung_403`, `test_verzeichnis_ohne_bestaetigung_403_grund`, `test_verzeichnis_mit_bestaetigung_202`, `test_verzeichnis_waehrend_sicherung_409`, `test_verzeichnis_pfadregel_422`, `test_antwort_ohne_passwort` (Passwort steht in keiner Antwort und keinem Audit-Detail).
- [ ] **Step 2:** `pytest tests/test_sicherung_bestaetigen.py -q` → FAIL.
- [ ] **Step 3: Implement** wie oben.
- [ ] **Step 4:** PASS; `ruff check app/`.
- [ ] **Step 5: Commit** `git add backend/app/services/sicherung_bestaetigung.py backend/app/services/passkey.py backend/app/api/routes/sicherung_verwaltung.py backend/app/schemas/sicherung.py backend/tests/test_sicherung_bestaetigen.py` — „Backend: erneut anmelden für die Sicherung, Verzeichnis ändern“.

---

### Task 13: Backend — Ziele mit Wartezeit, Mails, Aktiv-Meldung

**Files:**
- Create: `backend/app/services/offsite_ziele.py`, `backend/app/services/sicherung_mail.py`, `backend/app/services/sicherung_lauf.py`
- Modify: `backend/app/api/routes/sicherung_verwaltung.py`, `backend/app/schemas/sicherung.py`, `backend/app/services/audit.py`, `backend/app/main.py`, `backend/app/api/routes/admin.py` (Status-Route ergänzt `mailversand`, `onedrive_verfuegbar`)
- Test: `backend/tests/test_offsite_ziele_api.py`

**Interfaces:**
- `offsite_ziele` (rein): `WARTEZEIT = timedelta(hours=24)`; `ziel_id_neu() -> str` (`"z" + secrets.token_hex(4)`); `braucht_wartezeit(alt: dict, aenderung: dict, zugang: bool) -> bool` (Zugang **oder** `loeschen` anbieter→server **oder** `aufbewahrung_tage` < alt); `ziel_host(art, zugang) -> str|None` (S3-Endpoint-Host bzw. `s3.amazonaws.com`, WebDAV-Host, SFTP-Host, OneDrive `None`); `mail_beantragt(wer, art, name, host, aktiv_ab, link) -> tuple[str, str]`, `mail_aktiv(...)`, `mail_abgebrochen(...)`, `mail_pausiert(...)`, `mail_entfernt(...)` — escaped HTML, nie Zugangsdaten; Link `f"{settings.app_base_url}/admin"` mit Text „Admin → System → Sicherung“.
- `sicherung_mail`: `class KeinMailversand(Exception)`; `async def mailversand_moeglich(db) -> bool` (= `email.is_smtp_configured`); `async def an_alle(db, betreff: str, html: str, *, pflicht: bool) -> int` — alle `User.is_superadmin & is_active` mit Adresse über `email.send_update_notification`; `pflicht=True`: SMTP leer, keine Empfänger oder **ein** Fehlschlag (auch `AdresseGesperrt`) → `KeinMailversand`; `pflicht=False`: Fehler nur ins Log.
- Audit: `OFFSITE_ZIEL_BEANTRAGT = "admin.offsite.ziel_beantragt"`, `…_AKTIV = "admin.offsite.ziel_aktiv"`, `…_ABGEBROCHEN`, `…_PAUSIERT`, `…_FORTGESETZT`, `…_ENTFERNT`, `…_GEAENDERT = "admin.offsite.ziel_geaendert"`; `detail` nur `{"ziel_id","art","name"}`.
- Schemas (`extra="forbid"`): `S3Zugang{endpoint: str|None, bucket, region: str|None, access_key, secret_key}`, `WebdavZugang{url, vendor: Literal["nextcloud","owncloud","other"], benutzer, passwort}`, `SftpZugang{host, port: int = 22, benutzer, passwort: str|None, schluessel: str|None, pfad: str = "convoyplan"}` (genau eines von passwort/schluessel), `OnedriveZugang{paket: str}`; `ZielAnlegen{name: constr(1..60, ohne Steuerzeichen, `"`, `\\`, `$`, `` ` ``), art: Literal["s3","webdav","sftp","onedrive"], loeschen: Literal["anbieter","server"], aufbewahrung_tage: conint(1, 3650) = 30, crypt_passwort: constr(16..256, printable ohne Leerzeichen), crypt_salt: dito, s3|webdav|sftp|onedrive: …}` (Zugang passend zur Art; `anbieter` nur bei `s3` → 422); `ZielAendern{name?, loeschen?, aufbewahrung_tage?, s3?|webdav?|sftp?|onedrive?}`. Regex der Zugangsfelder wie in Task 4.
- Endpunkte (Router aus Task 11):
  - `POST /offsite/geheimnis` → `{"crypt_passwort": secrets.token_urlsafe(24), "crypt_salt": secrets.token_urlsafe(24)}` (nichts gespeichert, nicht geloggt).
  - `POST /offsite/ziele` (`require_bestaetigung`) → Reihenfolge: eingebunden prüfen (409) → `an_alle(pflicht=True)` (sonst 409 `{"grund": "kein_mailversand", …}`) → `schreiben("ziel_anlegen", {…, "aktiv_ab": jetzt+24h, "von": email})` → Audit `ziel_beantragt` → 202 `{"auftrag", "ziel_id", "aktiv_ab"}`.
  - `PATCH /offsite/ziele/{ziel_id}`: altes Ziel aus dem Status (404, wenn unbekannt); `braucht_wartezeit` → dann `require_bestaetigung` (manuell geprüft, 403) + Pflichtmail + `aktiv_ab`; sonst sofort (`aktiv_ab` leer) + Audit `ziel_geaendert`. 202 `{"auftrag", "wartend": bool, "aktiv_ab": str|None}`.
  - `POST /offsite/ziele/{id}/pausieren` | `/fortsetzen` | `/abbrechen`, `DELETE /offsite/ziele/{id}` → 202 `{"auftrag"}`, keine Bestätigung; Mail `pflicht=False` bei pausieren/entfernen/abbrechen; Audit je Art.
  - OneDrive-`paket` wird hier mit `onedrive.zugang_aus_paket` (Task 14) in Auftragsfelder übersetzt; bis Task 14 → 422 „OneDrive nicht verfügbar“.
  - Auftragsfelder: `ziel_id, name, ziel_art, loeschen, aufbewahrung_tage, aktiv_ab, von, crypt_passwort, crypt_salt, s3_endpoint, s3_bucket, s3_region, s3_access_key, s3_secret_key, webdav_url, webdav_vendor, webdav_user, webdav_pass, sftp_host, sftp_port, sftp_user, sftp_pass, sftp_key_b64, sftp_pfad, onedrive_client_id, onedrive_token, onedrive_drive_id, onedrive_drive_type`.
- `GET /api/admin/sicherung` (admin.py) ergänzt `"mailversand": await sicherung_mail.mailversand_moeglich(db)`, `"onedrive_verfuegbar": bool(onedrive.ONEDRIVE_CLIENT_ID)` (bis Task 14: `False`).
- `sicherung_lauf.sicherung_loop()` alle 60 s: `sicherung_auftrag.aufraeumen`; unter `pg_try_advisory_lock(knoten.sperrschluessel("sicherung-meldung"))` je `offsite.aktiviert`-Eintrag, dessen `schluessel` nicht in `system_settings["sicherung.offsite_aktiv_gemeldet"]` (JSON-Liste, letzte 50) steht → `an_alle(pflicht=False)` „Ziel jetzt aktiv“, Audit `ziel_aktiv`, Schlüssel merken. In `main._lifespan` starten wie `nacht_loop`.

- [ ] **Step 1: Failing tests** (`smtp`-Versand gestellt über Monkeypatch von `email.send_update_notification`; Auftragsverzeichnis in `tmp_path`):
  - `test_wartezeit_faelle_ohne_bestaetigung_403` (anlegen; PATCH mit Zugang; PATCH `loeschen: server`; PATCH Aufbewahrung 30→7).
  - `test_anlegen_ohne_smtp_409_kein_mailversand` (keine Datei im Auftragsverzeichnis).
  - `test_anlegen_mail_teilweise_kein_auftrag` (zwei Superadmins, zweiter Versand wirft → 409, keine Datei).
  - `test_anlegen_wartend_24h_mail_an_alle` (beide Mails; `aktiv_ab` ≈ jetzt+24 h; Auftrag enthält base64 von `aktiv_ab`).
  - `test_mail_ohne_zugangsdaten` (Secret `GEHEIM-Q1`, Access Key, Passwort nicht im Mailtext; Art, Name, Host drin).
  - `test_audit_antwort_log_ohne_geheimnis` (`caplog`, Audit-Aufrufe, `response.text` ohne `GEHEIM-Q1`).
  - `test_aendern_zugang_wartet`, `test_aendern_aufbewahrung_hoeher_sofort`, `test_aendern_modus_anbieter_sofort`.
  - `test_pausieren_ohne_smtp_geht` (202, Datei da), `test_entfernen_mail_an_alle`, `test_abbrechen_ohne_bestaetigung`.
  - `test_anbieter_nur_s3_422`, `test_name_mit_steuerzeichen_422`, `test_sftp_passwort_oder_schluessel`.
  - `test_geheimnis_frisch_je_aufruf` (zwei Aufrufe verschieden, je ≥ 32 Zeichen).
  - `test_aktiv_mail_einmal` (Spiegel mit `aktiviert` → eine Mail; zweiter Durchlauf → keine).
  - `test_status_meldet_mailversand`.
- [ ] **Step 2:** `pytest tests/test_offsite_ziele_api.py -q` → FAIL.
- [ ] **Step 3: Implement** wie oben.
- [ ] **Step 4:** PASS; `pytest tests/test_sicherung_status.py tests/test_sicherung_auftraege.py -q` weiter grün; `ruff check app/`.
- [ ] **Step 5: Commit** `git add backend/app/services/offsite_ziele.py backend/app/services/sicherung_mail.py backend/app/services/sicherung_lauf.py backend/app/api/routes/sicherung_verwaltung.py backend/app/api/routes/admin.py backend/app/schemas/sicherung.py backend/app/services/audit.py backend/app/main.py backend/tests/test_offsite_ziele_api.py` — „Backend: Ziele außer Haus mit Wartezeit und Mail an alle Superadmins“.

---

### Task 14: Backend — OneDrive per Gerätecode

**Files:**
- Create: `backend/app/services/onedrive.py`
- Modify: `backend/app/services/crypto.py`, `backend/app/api/routes/sicherung_verwaltung.py`
- Test: `backend/tests/test_offsite_onedrive.py`

**Interfaces:**
- `crypto.paket_verschluesseln(daten: dict) -> str`; `crypto.paket_entschluesseln(token: str, ttl_s: int) -> dict` — `Fernet.decrypt(..., ttl=ttl_s)`, wirft `UngueltigesPaket` bei `InvalidToken`/kein JSON (**kein** Klartext-Durchreichen wie `decrypt_secret`).
- `onedrive`: `ONEDRIVE_CLIENT_ID = ""` (Kommentar: vom Hersteller einzutragen, `docs/onedrive-entra-app.md`); `SCOPES = "Files.ReadWrite.All offline_access"`; `GERAETECODE_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/devicecode"`; `TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"`; `DRIVE_URL = "https://graph.microsoft.com/v1.0/me/drive"`; `PAKET_TTL_S = 900`; `ZUGANG_TTL_S = 1800`; `def _client() -> httpx.AsyncClient`;
  `async def starten(user_id: str) -> dict` → `{"user_code","verification_uri","expires_in","interval","paket"}` (Paket `{"zweck":"onedrive_geraet","user":…,"device_code":…}`);
  `async def pruefen(paket: str, user_id: str) -> dict` → `{"status": "wartet"|"fertig"|"abgelaufen"|"abgelehnt"|"zustimmung"|"fehler", "interval"?, "paket"?, "drive_type"?, "konto"?}`; bei Erfolg Token + `GET /me/drive` (`id`, `driveType`, `owner.user.displayName`) in ein Paket `{"zweck":"onedrive_zugang","user":…,"token":{access_token,refresh_token,expiry},"drive_id","drive_type"}` — Token nie in der Antwort; `authorization_pending` → `wartet`, `slow_down` → `wartet` mit `interval+5`, `expired_token` → `abgelaufen`, `access_denied` → `abgelehnt`, Fehlertext mit `AADSTS65001` oder `consent` → `zustimmung` (Meldung: „Ihr Microsoft-Konto oder Ihre Organisation lässt die App nicht zu — Administrator um Zustimmung bitten oder ein anderes Ziel wählen.“).
  `def zugang_aus_paket(paket: str, user_id: str) -> dict[str, str]` → Auftragsfelder `onedrive_client_id, onedrive_token (einzeiliges JSON), onedrive_drive_id, onedrive_drive_type`; falscher Zweck, fremder Benutzer, abgelaufen → `UngueltigesPaket` → 422.
- Endpunkte: `POST /offsite/onedrive/start`, `POST /offsite/onedrive/pruefen` Body `{"paket": str}`; beide 404 bei leerer `ONEDRIVE_CLIENT_ID`. Status `onedrive_verfuegbar` aus der Konstante.

- [ ] **Step 1: Failing tests** (Microsoft per `httpx.MockTransport`, `monkeypatch` auf `ONEDRIVE_CLIENT_ID="test-client"`): `test_leer_heisst_nicht_angeboten` (404, `onedrive_verfuegbar false`); `test_start_gibt_code_und_paket_ohne_device_code` (`device_code` nicht im Klartext der Antwort); `test_pruefen_wartet`, `test_pruefen_slow_down_erhoeht_interval`, `test_pruefen_fertig_ohne_token_in_antwort` (`refresh_token`-Wert nicht in `response.text`, `drive_type personal`); `test_zustimmung_bei_aadsts65001`; `test_paket_unverschluesselt_422` (Klartext-JSON als Paket — darf nicht wie bei `decrypt_secret` durchgehen); `test_paket_anderer_benutzer_422`; `test_geraetepaket_als_zugang_422` (Zweck vertauscht); `test_anlegen_mit_onedrive_schreibt_token_in_auftrag` (Auftragsfeld `onedrive_token` dekodiert = Token-JSON, Antwort ohne Token).
- [ ] **Step 2:** `pytest tests/test_offsite_onedrive.py -q` → FAIL.
- [ ] **Step 3: Implement** wie oben; Task-13-Platzhalter durch `zugang_aus_paket` ersetzen.
- [ ] **Step 4:** PASS; `ruff check app/`.
- [ ] **Step 5: Commit** `git add backend/app/services/onedrive.py backend/app/services/crypto.py backend/app/api/routes/sicherung_verwaltung.py backend/tests/test_offsite_onedrive.py` — „Backend: OneDrive als Ziel per Gerätecode“.

---

### Task 15: Frontend — API und Assistent „Sicherung einbinden“

**Files:**
- Create: `frontend/src/lib/admin/SicherungEinbinden.svelte`
- Modify: `frontend/src/lib/api/index.ts`, `frontend/src/lib/admin/sicherung.ts`, `frontend/src/lib/admin/SicherungKarte.svelte`
- Test: `frontend/e2e/sicherung-einbinden.spec.ts`, `frontend/e2e/sicherung-im-admin.spec.ts` (Mocks auf neue Form)

**Interfaces:**
- Typen: `SicherungEinbinden`, `SicherungZeitplan`, `OffsiteZiel`, `OffsiteZielArt = 's3'|'webdav'|'sftp'|'onedrive'`, `AuftragStand`, `SicherungStand` + `einbinden`, `zeitplan`, `mailversand`, `onedrive_verfuegbar`, `offsite.ziele`.
- `sicherungApi`: `einbinden(ziel?: string)`, `auftrag(id)`, `bestaetigen(body)`, `bestaetigenPasskey()`, `verzeichnis(body, bestaetigung)`, `zeitplan(body)`, `geheimnis()`, `zielAnlegen(body, bestaetigung)`, `zielAendern(id, body, bestaetigung?)`, `zielPausieren(id)`, `zielFortsetzen(id)`, `zielEntfernen(id)`, `zielAbbrechen(id)`, `onedriveStart()`, `onedrivePruefen(paket)`; Bestätigung als Header `X-Sicherung-Bestaetigung`.
- `sicherung.ts`: `auftragAbwarten(id: string, opts: {intervallMs: number; hoechstensMs: number; fertig?: () => boolean}): Promise<AuftragStand | 'zeitueberschreitung'>`.
- Karte: bei `zustand === 'nicht_eingebunden'` immer Installer-Befehl (`einbinden.befehl`, Kopierknopf, Hinweis „Nur der Installer erneuert die systemd-Unit.“); bei `einbinden.moeglich` Knopf „Sicherung einbinden“ → Schritt 1 (Pfade, Skripte, Neustart des Updaters, Zeitplan geht an den Updater; Ziel vorbelegt und änderbar, Quelle genannt), Schritt 2 Bestätigung → `einbinden(ziel)` → alle **3 s**, höchstens **120 s** neu laden, bis `zustand !== 'nicht_eingebunden'` oder Ergebnis `ok: false` (Meldung zeigen). Eingebunden mit `einbinden.timer_gefunden && unit_ohne_ausloeser`: Hinweis mit Installer-Befehl.

- [ ] **Step 1: Failing tests** (`sicherung-einbinden.spec.ts`, `mockApi` aus `kontextmenue-attrappe`): `zeigt Installer-Befehl bei nicht eingebunden`, `Assistent schickt das geänderte Ziel` (Körper `{"ziel": "/srv/sich"}`), `Assistent ohne Änderung schickt kein Ziel`, `fragt nach, bis eingebunden` (dritte Statusantwort eingebunden → Karte zeigt Bestand; Abstände ≥ 3 s per `page.clock`), `zeigt Fehler aus dem Ergebnis`, `nach 120 s Hinweis statt endlosem Warten`, `kein Assistent ohne moeglich, aber Grund`.
- [ ] **Step 2:** `cd frontend && npx playwright test e2e/sicherung-einbinden.spec.ts e2e/sicherung-im-admin.spec.ts` → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4:** Specs grün; `npm run check`.
- [ ] **Step 5: Commit** `git add frontend/src/lib/api/index.ts frontend/src/lib/admin/sicherung.ts frontend/src/lib/admin/SicherungKarte.svelte frontend/src/lib/admin/SicherungEinbinden.svelte frontend/e2e/sicherung-einbinden.spec.ts frontend/e2e/sicherung-im-admin.spec.ts` — „Portal: Sicherung einbinden“.

---

### Task 16: Frontend — erneut anmelden, Verzeichnis und Zeitplan

**Files:**
- Create: `frontend/src/lib/admin/ErneutAnmelden.svelte`, `frontend/src/lib/admin/SicherungVerzeichnis.svelte`
- Modify: `frontend/src/lib/admin/SicherungKarte.svelte`, `frontend/src/lib/admin/sicherung.ts`
- Test: `frontend/e2e/sicherung-verzeichnis.spec.ts`

**Interfaces:**
- `ErneutAnmelden.svelte`: Props `onBestaetigt: (token: string, gueltigBis: string) => void`, `onAbbrechen`; Passwort, bei 401 `grund: code_noetig` zusätzlich Code-Feld; Knopf „Mit Passkey“ über `$lib/passkey.ts` (`bestaetigenPasskey()` → `navigator.credentials.get` → `bestaetigen({challenge_id, credential})`). Das Token lebt nur im Komponentenzustand, nie in Storage.
- `sicherung.ts`: `wegfallendeSicherungen(sicherungen: SicherungEintrag[], tage: number, jetzt: Date): number` (vollständige Einträge, deren `ende`/`beginn` älter als `tage` Tage ist).
- `SicherungVerzeichnis.svelte`: Uhrzeit (`<input type="time">`), Aufbewahrung (1–365) mit Vorschau „Beim nächsten Lauf fallen N Sicherungen weg.“ beim Senken → `zeitplan()`; Verzeichnis mit „vorhandene Sicherungen mitnehmen“ (Standard an) → `ErneutAnmelden` → `verzeichnis({ziel, mitnehmen}, token)` → `auftragAbwarten` (3 s/120 s). 409/422 zeigen `detail`.

- [ ] **Step 1: Failing tests:** `Zeitplan schickt Uhrzeit und Tage`, `Senken zeigt die Zahl wegfallender Sicherungen` (Mock: 3 Einträge, 2 älter als 7 Tage → „2“), `Verzeichnis verlangt erneute Anmeldung` (Anfrage trägt Header `x-sicherung-bestaetigung` mit dem Token aus `/bestaetigen`), `Code wird nachgefragt, wenn MFA aktiv`, `Passkey-Weg` (virtueller Authenticator wie `passkey-anmeldung.spec.ts`, Körper hat `challenge_id`), `mitnehmen ist vorausgewählt und abwählbar`, `Ablehnung 422 zeigt die Begründung`, `Token steht nicht in localStorage/sessionStorage`.
- [ ] **Step 2:** `npx playwright test e2e/sicherung-verzeichnis.spec.ts` → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4:** grün; `npm run check`.
- [ ] **Step 5: Commit** `git add frontend/src/lib/admin/ErneutAnmelden.svelte frontend/src/lib/admin/SicherungVerzeichnis.svelte frontend/src/lib/admin/SicherungKarte.svelte frontend/src/lib/admin/sicherung.ts frontend/e2e/sicherung-verzeichnis.spec.ts` — „Portal: Verzeichnis, Uhrzeit und Aufbewahrung der Sicherung“.

---

### Task 17: Frontend — Liste der Ziele

**Files:**
- Create: `frontend/src/lib/admin/OffsiteZiele.svelte`
- Modify: `frontend/src/lib/admin/SicherungKarte.svelte`, `frontend/src/lib/admin/sicherung.ts`
- Test: `frontend/e2e/offsite-ziele.spec.ts`

**Interfaces:**
- Liste je Ziel: Name, Art (`anbieterName`), Zustand, letzte erfolgreiche Übertragung, „wartet bis <Datum Uhrzeit>“ (`aktiv_ab` bzw. `aenderung_ab`), „pausiert“, Host-Key bei SFTP, Schutzstufe `SCHUTZ_TEXT[modus]` je Ziel; Knöpfe Pausieren/Fortsetzen, Entfernen (Rückfrage: „Am Ziel wird nichts gelöscht.“), Abbrechen (bei wartend, ohne erneutes Anmelden), Aufbewahrung/Modus ändern (Senken oder `server` → `ErneutAnmelden`, Hinweis auf 24 h), „Ziel hinzufügen“ (öffnet Task-18-Assistent; bis dahin ausgeblendet), „Jetzt hochladen“ (alle aktiven).
- `mailversand === false`: Hinweis „Ohne E-Mail-Versand lassen sich keine Ziele anlegen oder Zugänge ändern“ mit Verweis auf Admin → System → E-Mail und auf `scripts/offsite-einrichten.sh` auf dem Host; Anlegen/Zugang ändern gesperrt; 409 `kein_mailversand` zeigt denselben Hinweis.
- `sicherungHinweis`/`offsiteOffen` lesen den Gesamtzustand weiter aus `offsite.zustand`.

- [ ] **Step 1: Failing tests:** `zeigt mehrere Ziele mit Zustand`, `wartend zeigt Datum und Abbrechen` (POST `/abbrechen`, kein Bestätigungs-Header), `pausieren schickt POST`, `entfernen fragt nach und sagt, dass am Ziel nichts gelöscht wird`, `Aufbewahrung senken verlangt erneute Anmeldung und nennt 24 h`, `Aufbewahrung erhöhen ohne Anmeldung`, `ohne Mailversand Hinweis und gesperrtes Anlegen`, `Schutzstufe je Ziel wörtlich`, `nichts davon führt zu einem Download`.
- [ ] **Step 2:** `npx playwright test e2e/offsite-ziele.spec.ts` → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4:** grün; `npx playwright test e2e/sicherung-im-admin.spec.ts`; `npm run check`.
- [ ] **Step 5: Commit** `git add frontend/src/lib/admin/OffsiteZiele.svelte frontend/src/lib/admin/SicherungKarte.svelte frontend/src/lib/admin/sicherung.ts frontend/e2e/offsite-ziele.spec.ts` — „Portal: Ziele der Kopie außer Haus verwalten“.

---

### Task 18: Frontend — Assistent „Ziel hinzufügen“ (S3, WebDAV, SFTP)

**Files:**
- Create: `frontend/src/lib/admin/OffsiteZielAssistent.svelte`
- Modify: `frontend/src/lib/admin/OffsiteZiele.svelte`, `frontend/src/lib/admin/sicherung.ts`
- Test: `frontend/e2e/offsite-ziel-anlegen.spec.ts`

**Interfaces:**
- Schritte: **Art** (s3/webdav/sftp; onedrive erst Task 19) → **Daten** (Felder je Art wie Task 13; Modus nur bei s3 wählbar, sonst fest `server`; Aufbewahrung, Name) → **Schlüssel sichern** (neu: `geheimnis()`, beide Werte einmal angezeigt, Bestätigung durch die **letzten vier Zeichen** des Passworts; oder „Vorhandene Kopie weiter nutzen“: Passwort und Salt eingeben) → **erneut anmelden** → **Probe** (`zielAnlegen` → `auftragAbwarten(3 s, 120 s)`; Fehler mit `meldung`) → **wartend** („wirksam ab <aktiv_ab>“, Host-Key bei SFTP, Hinweis auf die Mail an alle Superadmins).
- `sicherung.ts`: `ZIEL_ARTEN` (Label, Felder), `letzteVierPassen(passwort: string, eingabe: string): boolean`.
- Nach dem Absenden werden Zugangsfelder und crypt-Werte im Komponentenzustand geleert.

- [ ] **Step 1: Failing tests:** je Art `legt <art> an` (Körper hat genau die Felder der Art, `crypt_passwort` = Wert aus `/geheimnis`); `falsche vier Zeichen sperren Weiter`; `Weiter-Nutzen schickt eingegebene Werte, fragt kein Geheimnis ab`; `anbieter nur bei S3 wählbar`; `SFTP zeigt Host-Key aus dem Ergebnis`; `Probe gescheitert zeigt Meldung und bleibt im Assistenten`; `nach Absenden stehen Passwort und Secret nicht mehr im DOM`.
- [ ] **Step 2:** `npx playwright test e2e/offsite-ziel-anlegen.spec.ts` → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4:** grün; `npm run check`.
- [ ] **Step 5: Commit** `git add frontend/src/lib/admin/OffsiteZielAssistent.svelte frontend/src/lib/admin/OffsiteZiele.svelte frontend/src/lib/admin/sicherung.ts frontend/e2e/offsite-ziel-anlegen.spec.ts` — „Portal: Ziel außer Haus anlegen“.

---

### Task 19: Frontend — OneDrive im Assistenten

**Files:**
- Create: `frontend/src/lib/admin/OnedriveAnmeldung.svelte`
- Modify: `frontend/src/lib/admin/OffsiteZielAssistent.svelte`
- Test: `frontend/e2e/offsite-onedrive.spec.ts`

**Interfaces:**
- Art `onedrive` nur bei `onedrive_verfuegbar`. `OnedriveAnmeldung.svelte`: `onedriveStart()` → zeigt `user_code` groß, Link `verification_uri` (neuer Tab), Ablaufzeit; fragt `onedrivePruefen(paket)` alle `interval` s (bei `slow_down` größeres `interval`), bis `fertig` (zeigt `konto`, `drive_type`, gibt das Zugangspaket an den Assistenten) oder `abgelaufen`/`abgelehnt`/`zustimmung` (Text aus Task 14, „Neu starten“). Das Paket geht nur mit `zielAnlegen({..., onedrive: {paket}})` zurück.

- [ ] **Step 1: Failing tests:** `ohne Client-ID keine OneDrive-Kachel`, `zeigt Code und fragt im Takt nach` (`page.clock`, Abstand = `interval`), `slow_down verlängert den Abstand`, `fertig: Konto sichtbar, Anlegen schickt nur das Paket`, `Zustimmung fehlt: Hinweis auf Administrator`.
- [ ] **Step 2:** `npx playwright test e2e/offsite-onedrive.spec.ts` → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4:** grün; `npm run check`.
- [ ] **Step 5: Commit** `git add frontend/src/lib/admin/OnedriveAnmeldung.svelte frontend/src/lib/admin/OffsiteZielAssistent.svelte frontend/e2e/offsite-onedrive.spec.ts` — „Portal: OneDrive als Ziel per Gerätecode“.

---

### Task 20: Doku

**Files:**
- Modify: `CLAUDE.md` (Abschnitt „Sicherung: …“ inkl. „Kopie außer Haus“), `wiki/Installation-und-Setup.md` („Backup und Wiederherstellung“, „Kopie außer Haus“), `CHANGELOG.md` (`[Unreleased]` → „Neu“)
- Create: `docs/onedrive-entra-app.md`
- Test: `bash .github/workflows/tests/test_image_liste.sh` und `bash docker/updater/tests/test_sicherung.sh` (unverändert grün); Prüfung, dass Wiki-Überschrift „Kopie außer Haus“ unverändert ist (`grep -n '^#### Kopie außer Haus' wiki/Installation-und-Setup.md`).

**Inhalt:**
- CLAUDE.md: **geänderte Entscheidung** (Zugangsdaten gehen einmal durch das Portal, nur schreibend, Bremsen); Aufträge (`/update_status/auftraege/`, base64, 600, 10 min, ein Auftrag je Runde, Schreiben nur über Hilfscontainer, `:ro` bleibt); Zeitplan beim Updater (`BACKUP_ZEITPLAN`, `BACKUP_UHRZEIT`, `SICHERUNG_TZ`, Merker), Timer-Rückfall (nur `BACKUP_AUSLOESER=timer`, 26 h, immer nach `SICHERUNG_ZIEL`, Aufbewahrung aus `.env`); Pfadregel steht dreimal; Ablage `offsite/ziele/<id>/` samt `neu/`, alte Ablage = `standard` (Umzug zweimal: Skript und Updater); Wartezeit-Regel zweimal (`offsite_ziele.braucht_wartezeit`, `_ziel_braucht_wartezeit`); `kein_mailversand`; erneut anmelden (Passkey); `ONEDRIVE_CLIENT_ID` leer bis zur Registrierung; `paket_entschluesseln` statt `decrypt_secret`; Unit-Mount als Verzeichnis; Tests-Liste; § 13.8 (kein Schutz gegen Entfernen anderer Superadmins in der Wartezeit).
- Wiki: Einbinden im Portal mit Installer-Befehl als Alternative; Uhrzeit/Aufbewahrung/Verzeichnis; mehrere Ziele, Arten, 24 h Wartezeit und Abbrechen; ohne Mailversand nur per Host-Befehl; OneDrive (Firmen-Tenants können unverifizierte Apps sperren).
- `docs/onedrive-entra-app.md`: Registrierung in Microsoft Entra (mehrinstanzenfähig + private Microsoft-Konten, „Öffentliche Clientflows zulassen“, delegierte Berechtigungen `Files.ReadWrite.All`, `offline_access`, kein Secret, Client-ID in `ONEDRIVE_CLIENT_ID` eintragen, Publisher-Verifizierung empfohlen).
- CHANGELOG: ein Eintrag „Sicherung im Portal einrichten und verwalten“.

- [ ] **Step 1:** Texte schreiben.
- [ ] **Step 2:** Prüfbefehle oben → grün.
- [ ] **Step 3: Commit** `git add CLAUDE.md wiki/Installation-und-Setup.md CHANGELOG.md docs/onedrive-entra-app.md` — „Doku: Sicherung im Portal einrichten und verwalten“.

---

## Rulings (Entscheidungen beim Planen, zur Kontrolle)

- **Rahmen um `offsite.sh`**: Schleife in `offsite.sh` selbst (ohne `OFFSITE_ZIEL_ID`), kein neues Skript — Installer, Einbinden und Deinstallation kennen dann keine fünfte Datei, und `backup.sh` bleibt unverändert beim Aufruf.
- **Auftragsformat**: einzeiliges JSON, jeder Wert base64 — der Updater hat weder jq noch python, und nur so übersteht ein Geheimnis mit Anführungszeichen, Backslash oder `$(…)` das Lesen per `sed`.
- **Zeitplan aus der `.env` je Runde** statt aus der Umgebung des Updaters — keine Compose-Änderung, Uhrzeit wirkt ohne Neustart; Zeitzone über `tzdata` im Image, Vorgabe im Code.
- **Updater erzwingt die 24 h selbst** (`max(Auftrag, Eingang + 86400)`) — die Wartezeit hängt nicht allein am Backend.
- **Die Mail beim Beantragen ist der „Testversand“**; scheitert sie an einem einzigen aktiven Superadmin, gibt es keinen Auftrag — ein stummer Superadmin ist genau der Fall, gegen den die Bremse hilft.
- **Mail nennt den Ziel-Host** (kein Zugangsdatum), damit andere Superadmins ein fremdes Ziel erkennen; Audit nur Art und Name.
- **Modus auf `anbieter`** sofort, aber erst nach bestandener Löschprobe — sonst behauptete die Schutzstufe, was nicht geprüft ist.
- **Unit lesen per Verzeichnis-Mount** (`/etc/systemd/system:ro`) — ein Datei-Mount legte bei fehlender Unit ein Verzeichnis an (Falle aus `env-kanal.sh`).
- **Läufe aus dem Updater behalten ihr `BACKUP_DIR`**, nur Host-Läufe (Timer, ohne Auslöser) nehmen `SICHERUNG_ZIEL` aus der `.env` — der Updater-Mount ist `SICHERUNG_ZIEL`, und während eines Wechsels schriebe sonst ein alter Updater in einen nicht gemounteten Pfad.
- **Verzeichniswechsel kopiert, dann löscht** — einheitlich über Dateisysteme hinweg und rückholbar; Ziel muss leer sein, keines der beiden Verzeichnisse im anderen.
- **`update.sh` (Quellbau-Variante)** bietet Einbinden/Verzeichnis nicht an (`moeglich: false`) — dort gibt es keinen Restart-Helper.
- **Einbinden nur mit passender Compose-Datei** (`SICHERUNG_INSTALLATION` darin), sonst Grund „erst das nächste Update“.
- **Mail-Antrag vor der Probe**: scheitert die Probe danach, wartet nichts; die Mail sagt „sofern die Probe gelingt“.
- **Passwörter für WebDAV/SFTP** dürfen Leerzeichen enthalten (`[ -~]`), aber keine Nicht-ASCII-Zeichen (Env-Datei, `rclone obscure` über stdin).
- **Ergebnis des Einbindens** steht in `<uuid>.ergebnis.json` wie bei jedem Auftrag (§ 9), nicht in einer eigenen
  `einbinden.json` (§ 4.3) — eine Ablage für alle Aufträge; die Karte fragt `GET …/auftraege/<id>` und den Status ab.
- **Ziel-Aufträge warten nie** auf einen laufenden Upload (Entfernen löscht sofort, Tausch per `mv`); nur `einbinden`
  und `verzeichnis` bleiben liegen. Ein dabei verfallener Auftrag (10 min) meldet „verfallen“; das Backend lehnt
  diese beiden vorher mit 409 ab, wenn Sicherung, Upload, Regionswechsel oder Update laufen.
