# Sicherung im Portal einrichten und verwalten

Stand 2026-12-09. Baut auf `2026-12-07-sicherung-design.md` und `2026-12-07-sicherung-offsite-design.md` auf und
**ändert eine Entscheidung** der Offsite-Spec: Zugangsdaten eines Ziels dürfen einmal durch das Portal gehen
(nur schreiben, mit Bremsen, siehe § 5).

## 1. Warum

Bestandsinstallationen zeigen in Admin → System → Sicherung „nicht eingebunden“: In der `.env` fehlen
`SICHERUNG_INSTALLATION`/`SICHERUNG_ZIEL`, oft liegt ein `backup.sh` ohne Statusprotokoll auf dem Host. Heute
hilft nur der Installer per SSH. Betreiber sollen ohne Terminal auskommen: einbinden, das lokale Verzeichnis
ändern, Ziele der Kopie außer Haus anlegen, ändern und entfernen — auch mehrere.

## 2. Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**
- Assistent „Sicherung einbinden“ in der Karte, ohne Terminal.
- Zeitplan beim Updater; Uhrzeit, Aufbewahrung und lokales Verzeichnis im Portal änderbar.
- Kopie außer Haus: mehrere Ziele, im Portal anlegen/ändern/pausieren/entfernen. Arten: S3-kompatibel, WebDAV,
  SFTP, OneDrive (Gerätecode).
- Der Installer-Befehl bleibt als Weg für alles, was der Updater nicht kann (systemd-Unit erneuern).

**Nicht-Ziele**
- Download oder Wiederherstellung einer Sicherung im Portal (bleibt `restore.sh` auf dem Host).
- systemd-Unit oder -Timer vom Container aus ändern.
- Windows (`install.ps1` hat keinen Backup-Timer).
- Die `.env` sichern.

**Anti-Ziele** (auch wenn es technisch läuft, wäre es ein Fehlschlag)
- Ein übernommenes Superadmin-Konto leitet still die Datenbank an ein eigenes Ziel ab. → Bremsen § 5.
- Zugangsdaten, crypt-Passwort oder Token stehen je in Datenbank, Log, Audit, Spiegel, `BACKUP_DIR` oder einer
  API-Antwort (Ausnahme: das neu erzeugte crypt-Passwort einmal an den, der das Ziel anlegt).
- Ein Klick löscht Sicherungen (lokal oder am Ziel) ohne Frist.
- Timer und Updater sichern in zwei verschiedene Verzeichnisse.

## 3. Ansätze (entschieden)

- **Einbinden**: auf Klick im Portal (B) plus kopierbarer Installer-Befehl (C); nicht automatisch beim Start (A),
  weil der Updater nur auf ausdrücklichen Wunsch auf den Host schreibt.
- **Lokales Verzeichnis**: Zeitplan zum Updater (A). Verworfen: Unit per `nsenter` umschreiben (B, zu tiefer
  Eingriff, bricht ohne systemd); nur Installer (C, braucht Terminal).
- **OneDrive**: Gerätecode-Anmeldung mit einer App des Herstellers (2) gleich mit; verworfen: Weiterleitung über
  convoyplan.de (3, mehr Aufwand ohne Vorteil).

## 4. Einbinden (Bestandsinstallationen)

1. **Der Updater ermittelt beim Start** (`sicherung.sh`, im Spiegel unter `einbinden`): Installation = Verzeichnis
   von `STACK_FILE_PATH`; Ziel = `BACKUP_DIR` aus `/etc/systemd/system/convoyplan-backup.service` (Hilfscontainer,
   nur diese Datei, nur lesend), sonst `<inst>/backups`, wenn es existiert, sonst `<inst>/backups` als Vorschlag
   (wird angelegt, 700). Dieselben Regeln wie der Installer (`[A-Za-z0-9._/@+-]`, absolut, Ziel ≠ Installation).
   Gemeldet: `moeglich`, `grund`, `installation`, `ziel`, `ziel_quelle` (`unit|verzeichnis|vorschlag`),
   `skripte_veraltet`, `timer_gefunden`, `befehl` (Installer-Befehl, § 4.4).
2. **Assistent** in der Karte (nur bei `nicht_eingebunden` und `moeglich`): Schritt 1 erklärt, was passiert
   (Pfade, Skripte, Neustart des Updaters, Zeitplan geht an den Updater); Ziel vorbelegt, änderbar (Regeln § 6);
   Schritt 2 Bestätigung. `POST /api/admin/sicherung/einbinden` mit optional `ziel` — der Updater prüft es erneut.
3. **Der Updater führt aus**: Skripte `backup.sh`, `offsite.sh`, `offsite-einrichten.sh`, `restore.sh` vom
   Release-Ref (Ref-Wahl wie `_update_stack_file`) nach `<inst>/scripts/`, ausführbar, nur geladen und nicht leer,
   alle oder keines; dann `.env` (`cat >`, Rechte bleiben, vorhandene Zeilen bleiben): `SICHERUNG_INSTALLATION`,
   `SICHERUNG_ZIEL`, `BACKUP_RETENTION_DAYS` (14, falls fehlt), `BACKUP_ZEITPLAN=updater`, `BACKUP_UHRZEIT`
   (03:15, falls fehlt); Ergebnis nach `/update_status/einbinden.json`; Variablen exportieren,
   `_spawn_restart_helper`.
4. **Installer-Befehl** immer bei `nicht_eingebunden`, kopierbar:
   `curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir <installation>`, mit dem Hinweis,
   dass nur er die systemd-Unit erneuert. Der Installer schreibt künftig ebenfalls `BACKUP_ZEITPLAN=updater`.
5. Karte fragt nach dem 202 nach (alle 3 s, höchstens 120 s), bis eingebunden oder `einbinden.json` einen Fehler
   nennt.

## 5. Bremsen für alles, was Daten aus dem Haus bringt oder Sicherungen löscht

Gilt für: Offsite-Ziel anlegen, Zugangsdaten ändern, Modus auf `server`, Aufbewahrung am Ziel senken.

- **Erneut anmelden**: Passwort, bei eingerichteter MFA zusätzlich der Code (TOTP). Gilt 5 Minuten für Aufträge
  dieser Sitzung (kurzlebiges Token aus `POST /api/admin/sicherung/bestaetigen`).
- **24 h Wartezeit**: Die Änderung liegt als `wartend` mit `aktiv_ab` beim Updater und wirkt erst danach; bis dahin
  gilt der alte Stand. Sofort an alle aktiven Superadmins eine Mail (wer, was, ab wann; ohne Ziel-Zugangsdaten) mit
  Link ins Portal; dort bricht jeder Superadmin mit einem Klick ab.
- **Sofort und ohne Wartezeit**, weil nichts abfließt oder verloren geht: Ziel pausieren/fortsetzen/entfernen
  (am Ziel wird nichts gelöscht), Aufbewahrung erhöhen, Modus auf `anbieter`, Uhrzeit, „Jetzt hochladen“. Entfernen
  und Pausieren gehen trotzdem per Mail an alle Superadmins.
- **Nur schreiben**: Zugangsdaten gehen Browser → Backend → Auftragsdatei → Updater → `offsite/ziele/<id>/rclone.conf`.
  Das Backend speichert sie nicht, loggt sie nicht, gibt sie nie zurück. Die Auftragsdatei (`/update_status/auftraege/`,
  600) liest der Updater in der nächsten Runde (≤ 10 s) und löscht sie sofort; nicht abgeholte Aufträge löscht das
  Backend nach 10 Minuten.
- Audit: `admin.sicherung.eingebunden`, `admin.sicherung.verzeichnis_geaendert`, `admin.offsite.ziel_beantragt`,
  `…ziel_aktiv`, `…ziel_abgebrochen`, `…ziel_pausiert`, `…ziel_fortgesetzt`, `…ziel_entfernt` — mit Art und Name,
  nie Zugangsdaten.

## 6. Zeitplan und lokales Verzeichnis

- **Zeitplan beim Updater**: bei `BACKUP_ZEITPLAN=updater` startet der Updater `backup.sh` täglich ab
  `BACKUP_UHRZEIT` (Ortszeit `TZ` des Updaters, Vorgabe Europe/Berlin), einmal je Kalendertag (Merker in
  `/update_status`), `BACKUP_AUSLOESER=zeitplan`; danach wie heute die Kopie außer Haus.
- **Der systemd-Timer bleibt Rückfall**: `backup.sh` beendet sich bei `BACKUP_ZEITPLAN=updater` und Auslöser
  `timer` (die Unit setzt keinen; der Installer setzt künftig `BACKUP_AUSLOESER=timer` in der Unit, ein Lauf ohne
  Auslöser zählt als Timer) mit 0, **wenn** in `SICHERUNG_ZIEL` eine erfolgreiche Sicherung jünger als 26 h liegt;
  sonst sichert er — immer nach `SICHERUNG_ZIEL` aus der `.env`, nicht nach dem `BACKUP_DIR` der Unit. So gibt es
  nie zwei Verzeichnisse, und ein toter Updater kostet höchstens einen Tag.
- **Verzeichnis ändern** (`PUT /api/admin/sicherung/verzeichnis`, erneut anmelden, keine Wartezeit — nichts verlässt
  den Host): absolut, `[A-Za-z0-9._/@+-]`, nicht die Installation, nicht innerhalb der Installation außer
  `<inst>/backups…`, nicht unter `/proc /sys /dev /etc /usr /bin /sbin /lib /boot /run /var/lib/docker`, nicht `/`.
  Option „vorhandene Sicherungen mitnehmen“ (Standard an): Hilfscontainer verschiebt die `20*`-Ordner samt
  Statusdateien; schlägt etwas fehl, bleibt alles am alten Ort und nichts wird umgestellt. Danach `.env`, Neustart des
  Updaters. Nicht während Backup, Upload, Regionswechsel oder Update (409; der Updater prüft erneut).
- **Aufbewahrung und Uhrzeit** (`PUT /api/admin/sicherung/zeitplan`): `BACKUP_RETENTION_DAYS` 1–365,
  `BACKUP_UHRZEIT` HH:MM; Senken der lokalen Aufbewahrung zeigt vorher, wie viele Sicherungen beim nächsten Lauf
  wegfallen, keine Wartezeit (lokal, der Betreiber sieht es sofort).

## 7. Kopie außer Haus: mehrere Ziele

- **Ablage**: `<inst>/offsite/ziele/<id>/rclone.conf` + `ziel.env` (`OFFSITE_NAME`, `OFFSITE_ART`,
  `OFFSITE_LOESCHEN`, `OFFSITE_AUFBEWAHRUNG_TAGE`, `OFFSITE_PAUSIERT`, `OFFSITE_AKTIV_AB`, `OFFSITE_ANGELEGT_VON`),
  `<id>` = `[a-z0-9-]{1,32}`. Wartende Änderung an einem bestehenden Ziel in `ziele/<id>/neu/`, beim Aktivieren
  getauscht. Die alte Einzelablage (`offsite/rclone.conf` + `offsite.env`) gilt weiter als Ziel `standard`, nur
  lesend; ändert man es im Portal, zieht der Updater es nach `ziele/standard/` um.
- **`offsite.sh`** bleibt ein Lauf je Ziel (`OFFSITE_KONFIG_DIR`, Status `offsite-<id>.json`); ein neuer Rahmen
  (`offsite-alle.sh` oder Schleife in `offsite.sh`, Entscheidung beim Bau) läuft nacheinander über alle aktiven,
  nicht pausierten Ziele unter einer Sperre und schreibt `offsite.json` als Zusammenfassung (`ziele: [...]`, je Ziel
  `id`, `name`, `art`, `modus`, `aufbewahrung_tage`, `status`, `aktiv_ab`, `pausiert`, Ergebnisfelder wie heute).
  Ein Ziel, das scheitert, hält die anderen nicht auf. `backup.sh` ruft den Rahmen statt `offsite.sh`.
- **crypt je Ziel**: eigenes Passwort und Salt, erzeugt im Backend (`secrets`), einmal angezeigt, Bestätigung der
  letzten vier Zeichen im Browser, dann mit dem Auftrag hinüber. Wiederverwenden (bestehende Kopie am Ziel) per
  Eingabe beider Werte. Kein Speichern im Backend.
- **Anlegen** läuft durch `offsite-einrichten.sh` im Updater (`--yes`, Umgebung, neue Option `--ziel <id>`,
  Ausgabe nach `ziele/<id>/` bzw. `…/neu/`) samt Probe und Löschprobe (`anbieter`, nur S3) — die Prüfung findet
  also **vor** der Wartezeit statt; Ergebnis ohne Zugangsdaten nach `/update_status/auftraege/<auftrag>.ergebnis.json`.
- **Arten im Portal**: `s3` (Endpoint, Bucket[/Präfix], Region, Access Key, Secret), `webdav` (URL, Anbieter
  nextcloud|owncloud|other, Benutzer, Passwort), `sftp` (Host, Port, Benutzer, Passwort oder privater Schlüssel,
  Pfad; Host-Key wird beim ersten Kontakt gemerkt und angezeigt), `onedrive` (§ 8). Modus `anbieter` nur bei `s3`.
- **Portal**: Abschnitt „Kopie außer Haus“ listet Ziele (Name, Art, Zustand, letzte erfolgreiche Übertragung,
  wartend bis …, pausiert); je Ziel Pausieren/Fortsetzen, Entfernen, Zugangsdaten ändern, Aufbewahrung/Modus;
  „Ziel hinzufügen“ öffnet den Assistenten (Art → Daten → Schlüssel sichern → erneut anmelden → Probe → wartend).
  „Jetzt hochladen“ lädt an alle aktiven Ziele. Die feste Schutzstufe (`SCHUTZ_TEXT`) bleibt je Modus.
- **Status im Backend** (`services/sicherung.py`): Block `offsite` wird zur Liste; Gesamtzustand = schlechtester
  der aktiven Ziele; Felder nur über die Positivliste.

## 8. OneDrive per Gerätecode

- App des Herstellers bei Microsoft Entra (mehrinstanzenfähig und private Konten, „öffentliche Client-Flows
  erlauben“, Scopes `Files.ReadWrite.All offline_access`). Client-ID als Konstante im Code
  (`ONEDRIVE_CLIENT_ID`, nie aus der Umgebung, wie die Wurzeln der Lizenzkette); leer = OneDrive im Portal nicht
  angeboten. **Die App muss der Hersteller registrieren** — bis dahin ist die Konstante leer.
- Ablauf: `POST …/offsite/onedrive/start` → Backend fragt `https://login.microsoftonline.com/common/oauth2/v2.0/devicecode`,
  gibt `user_code`, `verification_uri`, Ablauf und den `device_code` **verschlüsselt** (`crypto.py`) an den Browser —
  kein Zustand im Backend (mehrere Knoten). Browser fragt `…/onedrive/pruefen` (alle `interval` s); bei Erfolg holt
  das Backend `GET https://graph.microsoft.com/v1.0/me/drive` (`id`, `driveType`) und gibt Auswahl und das
  Token **nur** in den Auftrag (nie zum Browser zurück): Der Browser erhält ein verschlüsseltes Paket, das er mit
  dem Auftrag zurückschickt. rclone-Konfiguration: `type = onedrive`, `client_id`, leeres `client_secret`, `token`
  (JSON mit `access_token`, `refresh_token`, `expiry`), `drive_id`, `drive_type`.
- Firmen-Tenants können unverifizierte Apps sperren; die Oberfläche sagt das bei `AADSTS65001`/`consent`-Fehlern.
- Gegen echtes Microsoft nur im Betrieb geprüft, nicht in der CI (wie Object Lock).

## 9. Updater: Aufträge

Ein Verzeichnis `/update_status/auftraege/`, je Auftrag `<uuid>.json` (600, vom Backend), Arten: `einbinden`,
`verzeichnis`, `zeitplan`, `ziel_anlegen`, `ziel_aendern`, `ziel_pausieren`, `ziel_fortsetzen`, `ziel_entfernen`,
`ziel_abbrechen`. Der Updater nimmt je Runde höchstens einen, löscht die Datei vor der Ausführung, schreibt
`<uuid>.ergebnis.json` (`ok`, `meldung`, bei Fehler fester Text, Details nur ins Log `auftraege.log` ohne
Zugangsdaten — rclone-Ausgabe gefiltert wie heute). Was den Stack anfasst (`einbinden`, `verzeichnis`), wartet auf
laufende Sicherung, Upload, Regionswechsel, Update (Auftrag bleibt liegen). Aktivierung wartender Ziele prüft der
Updater je Runde (`aktiv_ab` ≤ jetzt → tauschen, Ergebnis in den Spiegel; das Backend sendet „Ziel jetzt aktiv“ an
die Superadmins, wenn der Spiegel es zeigt). Ziel-Änderungen fassen `.env` nicht an.

## 10. Was der Hersteller tun muss

- Microsoft-Entra-App registrieren und die Client-ID in `ONEDRIVE_CLIENT_ID` eintragen (Anleitung in
  `docs/` dieses Repos). Ohne sie fehlt nur OneDrive.

## 11. Dem Bauenden überlassen

Name und Form des Rahmens um `offsite.sh`; Aufteilung der Karte in Komponenten; Texte im Rahmen der festen
Aussagen oben; Reihenfolge der Tasks.

## 12. Tests und Doku

Shell: `test_sicherung.sh` (Ermitteln, Aufträge, Zeitplan, Aktivierung, Verzeichniswechsel mit Mitnahme und
Fehlschlag, nichts Geheimes in Spiegel und Log), `test_backup_status.sh` (Timer-Rückfall, 26 h, nie zwei
Verzeichnisse), `test_offsite.sh`/`test_offsite_busybox.sh` (mehrere Ziele, eines scheitert, pausiert, wartend,
alte Ablage), `test_offsite_einrichten.sh` (`--ziel`, webdav/sftp/onedrive-Konfiguration), `test_install.sh`
(`BACKUP_ZEITPLAN`, Unit mit Auslöser). Backend: Status mit Liste, Aufträge (Rechte, erneut anmelden, Wartezeit nur
wo § 5, Mails, Audit ohne Geheimnis, nichts Geheimes in Antworten/DB), OneDrive gegen gestelltes Microsoft.
Frontend e2e: Assistent einbinden, Verzeichnis ändern, Ziel anlegen je Art samt Schlüssel-Bestätigung, wartend
und abbrechen, OneDrive-Code. Doku: CLAUDE.md (Sicherung, geänderte Entscheidung), Wiki „Backup und
Wiederherstellung“, „Kopie außer Haus“, CHANGELOG.

## 13. Festlegungen nach der Prüfung (Entscheidungen des Entwurfs, zur Kontrolle)

1. **Aufbewahrung**: Bei `BACKUP_ZEITPLAN=updater` gilt für **jeden** Lauf der Wert aus der `.env`, auch wenn die
   Unit `BACKUP_RETENTION_DAYS` setzt — sonst löschte ein Rückfall-Lauf des Timers mit 14 Tagen, was im Portal auf
   60 steht.
2. **Schreiben auf den Host nur über Hilfscontainer**; das Installationsverzeichnis bleibt im Updater `:ro`
   (dokumentierte Entscheidung, keine Compose-Änderung). `offsite-einrichten.sh` läuft dafür in einem
   Hilfscontainer (bash + docker-cli, Socket, Installationsverzeichnis beschreibbar unter demselben absoluten Pfad).
3. **Auslöser**: Das Überspringen (frische Sicherung < 26 h) gilt **nur** bei `BACKUP_AUSLOESER=timer`; der Installer
   setzt ihn in der Unit. Ein Lauf ohne Auslöser (alte Unit, von Hand, cron) sichert immer — aber bei
   `BACKUP_ZEITPLAN=updater` immer nach `SICHERUNG_ZIEL`. Eine alte Unit sichert damit zusätzlich zum Updater, nie in
   ein anderes Verzeichnis; der Installer-Befehl in der Karte behebt das.
4. **Ohne Mailversand gesperrt**: Kann die Instanz nicht mailen (SMTP nicht eingerichtet oder der Testversand an die
   Superadmins scheitert), lehnt das Backend alles mit Wartezeit ab (409, `grund: "kein_mailversand"`); die Karte
   verweist auf die E-Mail-Einstellungen und auf `offsite-einrichten.sh` auf dem Host. Scheitert die Mail beim
   Beantragen selbst, wird der Auftrag nicht angelegt. Alles ohne Wartezeit (§ 5) geht weiter.
5. **Zugangsdaten ändern**: Der Updater übernimmt Passwort und Salt des crypt-Remotes aus der bisherigen
   `rclone.conf` des Ziels; der Browser sieht sie nicht. Neue crypt-Werte gibt es nur bei einem neuen Ziel.
6. **Erneut anmelden** geht auch mit Passkey (Benutzerverifikation Pflicht, wie beim Login); sonst Passwort plus TOTP,
   wenn MFA eingerichtet ist.
7. **Host-Befehl**: `offsite-einrichten.sh` schreibt künftig nach `ziele/<id>` (Vorgabe `standard`), sofort aktiv,
   ohne Wartezeit — wer auf dem Host ist, braucht keine Bremse. Eine vorhandene alte Ablage zieht es vorher nach
   `ziele/standard/` um.
8. **Nicht im Umfang**: Schutz vor einem übernommenen Superadmin, der während der Wartezeit andere Superadmins
   entfernt oder ihre Adressen ändert.
