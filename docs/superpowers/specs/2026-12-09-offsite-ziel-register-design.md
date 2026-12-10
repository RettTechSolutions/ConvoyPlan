# Kopie außer Haus: Ziel-Register mit 29 Einträgen

Stand 2026-12-09. Baut auf „Sicherung im Portal einrichten und verwalten“ auf
(`docs/superpowers/specs/2026-12-09-sicherung-einbinden-design.md`, PR #867) und setzt dessen
Bremsen unverändert voraus.

## Absicht

Betreiber sollen ihre Sicherungen dorthin kopieren können, wo sie ohnehin Speicher haben —
nicht nur zu S3, WebDAV, SFTP und (noch nicht freigeschaltet) OneDrive. Vorbild ist
**OffgridCloud** (`backend/app/providers_registry.py` dort): 26 Ziele aus einer Tabelle, ein
Formular, das sich aus der Tabelle baut. ConvoyPlan soll dieselbe Breite bekommen.

Zweites Anliegen: **OneDrive ohne eigene Microsoft-App.** Weder Hersteller noch Kunde sollen
einen Entra-Mandanten brauchen. OffgridCloud löst das mit dem Token aus
`rclone authorize onedrive`, das der Nutzer auf einem Rechner mit Browser erzeugt und einfügt;
dasselbe gilt für Google Drive, Dropbox, Box und pCloud. Der Gerätecode-Weg (`services/onedrive.py`)
bleibt als bequemere Variante, sobald `ONEDRIVE_CLIENT_ID` gesetzt ist.

## Ziele, Nicht-Ziele, Anti-Ziele

**Ziele**

- Die Ziele aus OffgridCloud im Assistenten, nach Gruppen (Objektspeicher, Cloud-Laufwerke,
  Self-Hosted/NAS, Server-Protokolle), beliebte zuerst.
- Ein weiteres Ziel ist **ein Registereintrag plus Test**, keine Arbeit an sechs Stellen.
- OAuth-Laufwerke per eingefügtem `rclone authorize`-Token, ohne Hersteller-App.
- Alles, was heute für ein Ziel gilt, gilt für jedes neue: crypt-Verschlüsselung, Probe vor dem
  Speichern, erneut anmelden, 24 h Wartezeit, Pflichtmail an alle Superadmins, Abbrechen,
  Pausieren, Entfernen, Zugang ändern (Passwort und Salt bleiben).

**Nicht-Ziele**

- Kein **Nextcloud-Freigabelink** (OffgridCloud `nextcloud_share`): braucht eigenen Code für
  Server ohne Chunked-Upload und Aufteilen großer Dateien; eine verschlüsselte Sicherung ist eine
  große Datei. Nextcloud mit Konto bleibt.
- Keine Löschsperre beim Anbieter (`anbieter`) außer bei S3-artigen Zielen — die Löschprobe gibt
  es nur für S3 (`--s3-versions`). Alle S3-Voreinstellungen dürfen `anbieter` wählen; ob es gilt,
  entscheidet wie heute die Löschprobe, nicht der Name des Anbieters. B2 nativ, Azure Blob und GCS kennen Aufbewahrungssperren,
  aber ohne geprüfte Probe gilt dort nur `server`.
- Kein Einrichten neuer Arten in `install.ps1` (hat keine Kopie außer Haus).
- Keine Speicherung von Zugangsdaten im Backend — unverändert nur schreibend durchgereicht.

**Anti-Ziele** (wäre ein Fehlschlag, auch wenn es läuft)

- Eine rclone-Option, die einen **Befehl ausführt oder eine Datei auf dem Host liest**, kommt aus
  dem Portal bis zu rclone durch (z. B. `ssh`, `password_command`, `bearer_token_command`,
  `key_file`, `service_account_file`, `ca_cert`, `client_cert`, `server_command`). Ein übernommenes
  Superadmin-Konto bekäme so Code auf dem Host.
- Ein bestehendes Ziel (S3, WebDAV, SFTP, OneDrive per Gerätecode) ändert beim Update sein
  Verhalten oder braucht einen neuen Updater.
- Das Portal bietet eine Art an, die das Skript auf dem Host noch nicht kennt, und der Auftrag
  verfällt oder scheitert erst nach der Pflichtmail.

## Rahmenbedingungen

- Das Skript `offsite-einrichten.sh` kommt vom **letzten Release** (`_release_ref`), Backend und
  Updater aus dem Image des Kanals. Backend, Updater und Skript können also verschiedene Stände
  haben.
- Der Updater hat weder `jq` noch Python; Aufträge sind einzeilig, jeder Wert base64.
- Werte gehen über die Umgebung an das Skript, Passwörter über stdin an `rclone obscure`.
- Regeln, die zweimal stehen, werden von einem Test verglichen (wie `test_sicherung_pfad.py`).

## Ansätze

1. **Ziel-Register (gewählt).** Eine Tabelle legt je Ziel fest, welches rclone-Backend, welche
   Felder und welche davon geheim oder zu verschleiern sind. Formular, Prüfung, Auftrag und
   `rclone.conf` entstehen daraus. Preis: eine Positivliste der Optionen auf der ausführenden
   Seite, die mit dem Backend übereinstimmen muss.
2. **Jede Art einzeln, wie bisher.** 21 weitere handgeschriebene Arten an je sechs Stellen;
   verworfen wegen Aufwand und auseinanderlaufender Kopien.
3. **Nur S3-Voreinstellungen.** Schnell, erreicht aber weder Laufwerke noch NAS noch FTP;
   verfehlt „selbe Anzahl“.

## Entscheidungen

### Zwei Wege in derselben Tabelle

Viele Ziele aus OffgridCloud sind Voreinstellungen einer Art, die es schon gibt. Sie laufen
**über die bestehenden Aufträge** und funktionieren damit auch mit einem alten Updater und einem
alten Skript:

| Eintrag | bestehende Art | Vorbelegt |
|---|---|---|
| Amazon S3, Cloudflare R2, Backblaze B2 (S3), Wasabi, DigitalOcean Spaces, IDrive e2, Scaleway, Storj, MinIO, Hetzner Object Storage, IONOS S3 | `s3` | Endpunkt/Region je Anbieter, Hilfetext |
| Nextcloud, ownCloud, WebDAV | `webdav` | `vendor` |
| Hetzner Storage Box, SFTP | `sftp` | Port 23 bzw. 22 |
| OneDrive (Gerätecode) | `onedrive` | wie heute, nur mit Client-ID |

Die übrigen brauchen ein anderes rclone-Backend und laufen über die **neue Art `rclone_typ`**:

| Eintrag | rclone-Backend | Anmeldung |
|---|---|---|
| Backblaze B2 (nativ) | `b2` | Key-ID, Application Key |
| Google Cloud Storage | `gcs` | Service-Account-JSON (Inhalt, nie Datei) |
| Azure Blob Storage (Key) | `azureblob` | Konto + Key |
| Azure Blob Storage (SAS) | `azureblob` | SAS-URL |
| Google Drive | `drive` | Token aus `rclone authorize drive` |
| Dropbox | `dropbox` | Token aus `rclone authorize dropbox` |
| OneDrive / SharePoint (Token) | `onedrive` | Token aus `rclone authorize onedrive` |
| Box | `box` | Token aus `rclone authorize box` |
| pCloud | `pcloud` | Token aus `rclone authorize pcloud`, Region EU/US |
| MEGA | `mega` | E-Mail, Passwort (verschleiert) |
| SMB / NAS (Synology, QNAP, TrueNAS) | `smb` | Host, Port, Benutzer, Passwort, Domäne, Freigabe |
| FTP / FTPS | `ftp` | Host, Port, Benutzer, Passwort, TLS implizit/explizit |

Zusammen 29 Einträge (17 Voreinstellungen bestehender Arten, 12 neue; Azure zählt doppelt, weil die Anmeldung zwei Formen hat; der Freigabelink fehlt). Ohne `ONEDRIVE_CLIENT_ID` sind 28 sichtbar. Wer weitere S3-Anbieter will, ergänzt die erste Tabelle.

### Die Tabelle und ihre Positivliste

- **Backend**: `services/offsite_register.py`, rein. Je Eintrag: Schlüssel (`[a-z0-9_]`, nie
  umbenennen — er steht in `ziel.env` als `OFFSITE_ART`), Anzeigename, Gruppe, `beliebt`, Weg
  (`s3`/`webdav`/`sftp`/`onedrive`/`rclone_typ`), bei `rclone_typ` das rclone-Backend, Felder
  (rclone-Optionsname, Label, Typ `text|passwort|zahl|schalter|auswahl|textfeld|token`, Pflicht,
  geheim, verschleiern, Muster, Vorgabe, Hilfe), feste Optionen, Feld für den **Rechner** in der
  Mail (oder fester Name wie „Google Drive“), ob `anbieter` erlaubt ist.
- **Ausführende Seite**: Die Positivliste steht **im Skript** (`offsite-einrichten.sh`), denn das
  Skript schreibt die `rclone.conf`: je rclone-Backend die erlaubten Optionen mit Prüfmuster und
  ob sie verschleiert werden. Alles andere wird abgelehnt (`eingabe`), auch ein Abschnittskopf,
  ein Zeilenumbruch oder `=` in einem Wert.
- **Test** `tests/test_offsite_register.py` vergleicht beide: jedes Feld der Tabelle steht in der
  Positivliste des Skripts mit demselben Verschleiern; keine Option der Sperrliste aus den
  Anti-Zielen steht in einer der beiden.
- Feste Optionen (z. B. `provider`, `vendor`, `hard_delete = false` bei B2) setzt das Skript aus
  seiner eigenen Liste, nie aus dem Auftrag.

### Auftrag und Updater

- **Art und Vorlage getrennt** (Entscheidung beim Schreiben): `ziel_art`/`OFFSITE_ART` bleibt die
  Art, die Updater und Skript ausführen — `s3`, `webdav`, `sftp`, `onedrive` oder neu
  `rclone_typ`. Der Registerschlüssel reist als eigenes Feld `vorlage` und steht in `ziel.env` als
  `OFFSITE_VORLAGE`. Ein alter Updater ignoriert das Feld; Voreinstellungen laufen dort als ihre
  Art und heißen in der Liste „S3“ statt „Wasabi“. Ein neuer Updater spiegelt `vorlage`, die Liste
  zeigt dann den Anzeigenamen.
- Für `rclone_typ` kommen `rc_typ` (Registerschlüssel, `[a-z0-9_]{1,32}`) und `rc_optionen` dazu.
  `rc_optionen` sind Zeilen `option=<base64(wert)>`, als Ganzes noch einmal base64 wie jeder Wert.
  So übersteht ein Wert mit `=`, `&`, `+`, `/`, Anführungszeichen oder Klammern (SAS-URL,
  Service-Account- und Token-JSON) den Weg unverändert. Das Skript dekodiert je Wert und lehnt
  danach ab: Zeilenumbruch, Wagenrücklauf, NUL, und alles, was nicht zum Muster des Feldes passt.
  JSON-Felder (`token`, `service_account_credentials`) zieht das Backend vorher mit
  `json.dumps(…, separators=(",", ":"))` auf eine Zeile; die Zeilenumbrüche im privaten Schlüssel
  sind darin `\n`. Der Updater reicht `rc_typ`/`rc_optionen` als `OFFSITE_RC_TYP`/
  `OFFSITE_RC_OPTIONEN` an das Skript weiter, ohne sie zu deuten.
- **Fähigkeit**: Das Skript nennt mit `offsite-einrichten.sh --typen` die Registerschlüssel, die
  es kennt. Der Updater spiegelt sie als `offsite.typen`. Das Backend bietet nur an, was dort steht;
  sonst erscheint der Eintrag ausgegraut mit „kommt mit dem nächsten Update“. **Fehlt
  `offsite.typen` ganz** (alter Updater oder altes Skript), gelten die Voreinstellungen der
  bestehenden Arten als angeboten (sofern ihre Art in `auftraege` steht), alle `rclone_typ`-Einträge
  als nicht angeboten. Ein neuer Updater nimmt für `rc_typ` nur Schlüssel aus `--typen`. Die Ziel-Routen
  lehnen eine unbekannte Art mit 409 `updater_zu_alt` ab — **vor** der Pflichtmail, wie heute.
- Zugang ändern übernimmt für `rclone_typ` wie heute Passwort und Salt; fehlende Felder kommen aus
  der bisherigen `rclone.conf` des Ziels, nur für Optionen derselben Positivliste. Die Art
  (`rc_typ`) wechselt beim Ändern nicht; wer die Art wechseln will, legt ein neues Ziel an.
- Ziele mit `OFFSITE_ART=rclone` (am Host mit beliebiger Remote-Konfiguration eingerichtet)
  bleiben, wie sie sind: pausieren, fortsetzen, entfernen im Portal, Zugang ändern nur am Host.

### OAuth-Laufwerke per Token

- Der Assistent zeigt den Befehl (`rclone authorize "drive"` usw.) zum Kopieren und einen Link zur
  rclone-Installation; das Textfeld nimmt die Ausgabe. Das Backend schneidet das JSON-Objekt aus
  der Ausgabe und prüft es (`access_token`, `refresh_token`, `expiry`; keine weiteren Schlüssel
  durchreichen). `client_id`/`client_secret` bleiben leer: rclone nimmt seine eigene, gemeinsame
  App — genau die, mit der das Token erzeugt wurde. Wer bei Drive oder Dropbox das optionale Feld
  „eigene Client-ID“ ausfüllt, schickt `client_id` und `client_secret` mit; beide sind Zugang und
  unterliegen denselben Bremsen. Der Assistent zeigt dann den Befehl mit ID und Secret
  (`rclone authorize "drive" <id> <secret>`), damit Token und App zusammenpassen.
- **OneDrive per Token** braucht `drive_id` und `drive_type`. Das Backend fragt sie mit dem
  `access_token` bei Graph ab (`/me/drive`, dieselbe Auswertung wie beim Gerätecode), bevor der
  Auftrag entsteht. Ist das Token schon abgelaufen, sagt die Oberfläche „Befehl erneut ausführen“.
- Grenzen, die die Oberfläche nennt: Die gemeinsame App von rclone wird bei Google stark
  gedrosselt; für große Sicherungen eigene Client-ID (Feld „eigene Client-ID“, optional, nur
  Drive und Dropbox wie in OffgridCloud). Firmen-Tenants können die rclone-App sperren.

### Skripte auf dem Host aktualisieren (Knopf)

Entschieden 2026-12-10: Die neuen Arten brauchen ein neues `offsite-einrichten.sh`; bisher
ersetzen es nur der Installer und das Einbinden. Dafür ein **neuer Auftrag `skripte`**, ausgelöst
im Portal, nie automatisch:

- Die Karte zeigt „Skripte aktualisieren“, wenn `einbinden.skripte_veraltet` gesetzt ist oder das
  Backend Registerschlüssel kennt, die in `offsite.typen` fehlen (Text: welche Ziele danach
  dazukommen). Nur, wenn der Updater die Art `skripte` in `auftraege` meldet; sonst bleibt der
  Installer-Befehl der Weg.
- Der Updater lädt `backup.sh`, `offsite.sh`, `offsite-einrichten.sh`, `restore.sh` vom
  Release-Ref seines Kanals (`_release_ref_kanal`, dieselbe Liste `_einbinden_skripte`, alle oder
  keines) und schreibt sie über den Hilfscontainer ins Installationsverzeichnis, mit den Rechten
  der vorhandenen Dateien. Gemeinsamer Code mit dem Einbinden, keine zweite Download-Logik.
- Er wartet wie `einbinden` und `verzeichnis`, bis Sicherung, Upload, Regionswechsel und Update
  ruhen; das Backend lehnt vorher mit 409 ab (`stack_beschaeftigt_grund`).
- **Erneut anmelden**, keine Wartezeit und keine Mail: Es fließen keine Daten ab, und die Dateien
  kommen nur vom offiziellen Release, nie aus der Anfrage. Audit `admin.sicherung.skripte_aktualisiert`.
- Ergebnis wie bei den anderen Aufträgen (`ok`, `code`); danach meldet der Spiegel die neuen
  `typen` in der nächsten Runde, die Karte fragt wie beim Einbinden alle 3 s, höchstens 120 s.
- Nur Docker-Variante (`moeglich` wie beim Einbinden); `update.sh` bietet den Knopf nicht an.

### Oberfläche

- Schritt „Art“ zeigt die Gruppen mit Kacheln (Name, ein Satz), beliebte zuerst, mit Suche.
  Formular, Pflichtprüfung und Feldtexte kommen aus `GET /api/admin/sicherung/offsite/arten`
  (Tabelle ohne Prüfmuster, dazu `angeboten` je Eintrag). `ZIEL_ARTEN` im Frontend entfällt.
- Danach unverändert: Schlüssel (letzte vier Zeichen), erneut anmelden, Probe, wartend.
- Die Liste der Ziele zeigt den Anzeigenamen des Registereintrags; unbekannte Schlüssel (älteres
  Backend) als Schlüssel selbst.

### Mail und Audit

- Die Mail nennt Anzeigename und Rechner (Feld des Eintrags oder fester Name); nie Bucket, Pfad,
  Benutzer, Freigabe. `ziel_host` liest den Rechner aus der Tabelle.
- Audit wie heute: Art und Name.

## Dem Umsetzenden überlassen

- Dateiaufteilung im Skript (eine Funktion für den allgemeinen Abschnitt statt je Art).
- Prüfmuster je Feld, solange sie mindestens so eng sind wie heute bei S3/WebDAV/SFTP.
- Ob die Basisverzeichnis-Frage (Bucket, Container, Freigabe, Unterordner) je Eintrag als Feld
  oder als gemeinsames Feld „Ordner am Ziel“ gelöst wird.
- Reihenfolge und Wortlaut der Hilfetexte; Verweis ins Wiki „Kopie außer Haus“.

## Tests

- `tests/test_offsite_register.py`: Tabelle gegen Positivliste des Skripts, Sperrliste, jeder
  Eintrag ergibt eine gültige Auftragszeile, `ziel_host` je Eintrag.
- `tests/test_offsite_ziele_api.py` erweitert: Token-Ausgabe zerlegen, OneDrive-Laufwerk (Graph
  gestellt), 409 bei unbekannter Art vor der Mail, nichts Geheimes in Antwort und Audit.
- `scripts/tests/test_offsite_einrichten.sh`: je rclone-Backend ein Fall mit rclone-Attrappe;
  abgelehnte Option, Zeilenumbruch, `[`; `--typen`.
- `docker/updater/tests/test_sicherung.sh` und `…_busybox.sh`: `rc_typ`/`rc_optionen` werden
  unverändert weitergereicht, Spiegel `offsite.typen` und `vorlage`, Auftrag `skripte` (alle oder
  keines, wartet auf ruhigen Stack, Rechte bleiben).
- `backend/tests/test_sicherung_auftraege.py`: `POST …/skripte` (erneut anmelden, 409 bei
  beschäftigtem Stack und altem Updater, Audit).
- `frontend/e2e/sicherung-skripte.spec.ts`: Knopf nur bei veralteten Skripten oder fehlenden Typen,
  sperrt während des Laufs, zeigt danach die neuen Ziele.
- `frontend/e2e/offsite-ziel-anlegen.spec.ts` erweitert: Kachelauswahl, Formular aus der Tabelle,
  ausgegrauter Eintrag, Token einfügen; der abgefangene Aufruf enthält nur die Felder des Eintrags.

## Doku

`CLAUDE.md` (Abschnitt Sicherung: Register, Positivliste im Skript, Test), Wiki
„Kopie außer Haus“ (Tabelle der Ziele, `rclone authorize`), CHANGELOG.
