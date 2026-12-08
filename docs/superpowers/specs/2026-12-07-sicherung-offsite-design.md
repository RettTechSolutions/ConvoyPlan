# Sicherung außer Haus: verschlüsselte Kopie in S3 oder OneDrive

Status: umgesetzt (2026-12-08); freigegeben 2026-12-07
Baut auf: `2026-12-07-sicherung-design.md` (Instanz-Backup im Portal)

## Warum

Die nächtliche Instanzsicherung (`scripts/backup.sh`) liegt auf demselben Server wie die
Instanz. Fällt der Server aus, kündigt der Hoster oder verschlüsselt Ransomware die Platte,
ist die Sicherung mit weg. Gewünscht ist eine Kopie außerhalb des Servers, die automatisch
mitläuft und rollierend aufgeräumt wird.

Wovor sie schützen soll, in dieser Reihenfolge (Betreiber): **Hardwareausfall**,
**Hoster** (Verlust, Kündigung, Fehler) und **Ransomware, wenn möglich**.

## Ziele

- Nach jeder erfolgreichen Sicherung geht der neue Ordner verschlüsselt an ein Ziel außerhalb
  des Servers.
- Auf dem Ziel bleiben die letzten N Tage liegen, Älteres verschwindet von selbst.
- Eingerichtet wird einmal auf dem Server (Entscheidung des Betreibers). Das Portal zeigt den
  Stand und hat den Knopf „Jetzt hochladen“.
- Das Portal sagt ehrlich, wie weit der Schutz reicht: „Schutz auch gegen einen übernommenen
  Server“ nur bei Object Lock.
- Wiederherstellen aus der Kopie ist im Wiki beschrieben und braucht nur rclone und den
  Schlüssel.

## Nicht-Ziele

- Kein Wiederherstellen und kein Herunterladen über das Portal. Das gilt wie beim
  Instanz-Backup: Exfiltration.
- Keine Einrichtung des Ziels und keine Zugangsdaten im Portal oder in der Datenbank.
- Kein Abhol-Modell, bei dem ein zweiter Rechner die Sicherung zieht. Höchstens ein Hinweis im
  Wiki.
- Die Wiederherstellungspunkte je Organisation sind nicht betroffen. Sie liegen in der
  Datenbank und gehen mit deren Dump ohnehin mit.

## Anti-Ziele (wäre ein Misserfolg, auch wenn es technisch läuft)

- Unverschlüsselte Daten beim Anbieter. Der Ordner enthält den Datenbank-Dump, die TLS-Schlüssel
  (`certs.tar.gz`) und gegebenenfalls die Wurzel der internen CA (`caddy-data.tar.gz`).
- Zugangsdaten oder der Krypto-Schlüssel landen in der Sicherung selbst, im Portal, in der API, im
  Log oder in der Spiegeldatei.
- Ein Upload-Fehler bleibt still. Er muss im Portal sichtbar werden wie ein gescheitertes Backup.
- Der Upload bricht das lokale Backup oder einen Deploy. Ein Upload-Fehler macht die lokale
  Sicherung nicht zu „fehler“.
- Das Portal behauptet Schutz gegen Ransomware, den es nicht gibt (Modus „Server“).

## Ansätze

| | Ansatz | Abwägung | |
|---|---|---|---|
| **A** | S3-kompatibler Bucket mit Object Lock (IONOS S3, Hetzner, Backblaze B2, Wasabi …). Der Server darf nur schreiben, der Anbieter löscht nach Ablauf der Sperrfrist. | Echter Schutz gegen Ransomware: Selbst mit den Zugangsdaten vom Server lässt sich vor Fristablauf nichts löschen. Dafür nicht OneDrive, ein paar Euro im Monat. | **gewählt** |
| **B** | Jedes rclone-Ziel (OneDrive, Google Drive, SFTP …). Der Server räumt selbst auf und löscht alles, was älter als N Tage ist. | Geht mit vorhandenem Speicher. Gegen einen übernommenen Server schützt es nur, soweit der Anbieter selbst einen Papierkorb oder Versionen hat. | **gewählt** |
| C | Ein zweiter Rechner holt die Sicherung per SSH/rsync ab. | Bester Schutz, braucht aber eine weitere ständig laufende Maschine. Der Status kommt nicht von selbst ins Portal, und es passt nicht zu einer Installation per Skript. | verworfen |

A und B sind **eine** Umsetzung mit rclone. Die Einrichtung legt fest, wer aufräumt:
`anbieter` (A, empfohlen) oder `server` (B).

**Verschlüsselung: rclone crypt** (Entscheidung von Claude). Gründe:
- Alles bleibt in einem Werkzeug, und Datei- und Ordnernamen sind mitverschlüsselt.
- Die Verschlüsselung funktioniert über jedem rclone-Ziel.
- Zum Wiederherstellen reicht `rclone copy` mit derselben Konfiguration.

age wäre ein zweites Programm und ergäbe eine verschlüsselte Datei je Ordner. Der Vorteil
eines öffentlichen Schlüssels ohne Geheimnis auf dem Server trägt hier nicht weit: Der Server
hält ohnehin die Zugangsdaten zum Ziel.

## Entscheidungen

**Betreiber:**
- Das Ziel wird auf dem Server eingerichtet, nicht im Portal.
- Das Portal zeigt den Status und bietet „Jetzt hochladen“.
- A + B wie oben.

**Claude:**
1. **rclone als Wegwerf-Container** (`rclone/rclone`, im Compose-Kontext auf eine Version
   festgelegt). Ins Updater-Image kommt nichts, und auf dem Host wird nichts installiert. Der
   Aufruf funktioniert vom Host (systemd) und aus dem Updater gleich, wie `backup.sh` mit
   `docker run … alpine`.
2. **Konfiguration in einer Datei neben der Installation**: `<Installation>/offsite/rclone.conf`
   (Rechte 600, Verzeichnis 700) mit zwei Remotes. Das erste ist das Ziel, das zweite
   `convoyplan-offsite` vom Typ `crypt` darüber. Daneben liegt `offsite/offsite.env` mit
   `OFFSITE_LOESCHEN=anbieter|server` und `OFFSITE_AUFBEWAHRUNG_TAGE` (Vorgabe 30).
   - Die Datei liegt außerhalb von `BACKUP_DIR` und geht deshalb nie in die Sicherung.
   - Die Konfiguration gehört zur Installation wie die `.env`: Wer den Server neu aufsetzt,
     braucht sie, oder zumindest das crypt-Passwort und das Salt.
3. **Eingerichtet wird mit `scripts/offsite-einrichten.sh`**, interaktiv:
   - Es fragt nach der Art des Ziels (S3 mit Object Lock / anderes rclone-Ziel) und den
     Zugangsdaten.
   - Für OneDrive führt es den Browser-Login über `rclone authorize` bzw. `rclone config`
     im Container aus.
   - Passwort und Salt für crypt erzeugt es selbst und zeigt sie **einmal** an, mit der
     Aufforderung, sie getrennt aufzubewahren.
   - Es macht einen Probe-Upload und einen Probe-Download einer kleinen Datei. Bei
     `anbieter` prüft es außerdem, dass ein Löschen der Probe abgelehnt wird; nur dann gilt
     Object Lock als wirksam.
   - Ohne Rückfrage (`--yes`) geht es über Umgebungsvariablen, wie beim Installer. Der
     Installer bietet es am Ende an, richtet es aber nicht ungefragt ein.
4. **`scripts/offsite.sh`** lädt hoch:
   - Es lädt alle **vollständigen** Ordner (mit `status.json`), die auf dem Ziel noch fehlen,
     nicht nur den neuesten. Damit holt es nach, wenn ein Upload ausgefallen ist.
     `rclone copy` überspringt Vorhandenes.
   - Bei `server` folgt danach `rclone delete --min-age <N>d` samt `rmdirs`.
   - Bei `anbieter` löscht der Server nie. Die Sperrfrist und das Löschen nach Ablauf stellt
     der Betreiber im Bucket ein (Default Retention plus Lifecycle-Regel); das Wiki beschreibt,
     wie.
   - Es schreibt an die Wurzel von `BACKUP_DIR`:
     - `.offsite-laeuft`
     - `offsite.json`, mit dem Ergebnis (`ok`/`fehler`/`nicht_eingerichtet`), Beginn und Ende
       in UTC, der Zahl der Ordner und Bytes, dem Modus, den Aufbewahrungstagen, dem
       **Anbietertyp** (z. B. `s3`, `onedrive`) und einer Meldung.
   - Kein Name, kein Bucket und kein Pfad des Ziels geht in die Statusdatei: das Portal muss
     nicht wissen, wo die Kopie liegt.
   - Sperre wie bei `backup.sh` (`flock`, eigene Sperrdatei).
5. **Ausgelöst wird** auf zwei Wegen:
   - Ist ein Ziel eingerichtet, ruft `backup.sh` nach einer erfolgreichen Sicherung
     `offsite.sh` auf. Das Ergebnis ändert den Status der lokalen Sicherung nicht.
   - Ein Trigger `/update_status/offsite-trigger` aus dem Portal. Der Updater führt
     `offsite.sh` im Hintergrund aus wie `backup.sh`.
6. **Spiegel und Deploy**:
   - Der Updater nimmt `offsite.json` und `.offsite-laeuft` in `/update_status/sicherung.json`
     auf, unter dem Schlüssel `offsite`.
   - `sicherung_haelt_deploy` hält automatische Deploys auch während eines Uploads zurück,
     gedeckelt durch eine eigene Höchstdauer `OFFSITE_HOLD_MAX` (Vorgabe 6 h, weil ein
     Erst-Upload über eine langsame Leitung dauert).
   - Manuelle Updates werden nicht zurückgehalten, wie Ruling 9 der Sicherung.
7. **Backend und Portal**:
   - `services/sicherung.py` bekommt einen Teil `offsite`. Er enthält den Zustand
     (`nicht_eingerichtet` / `ok` / `warnung` / `fehler`), die Schutzstufe, die letzte
     erfolgreiche Übertragung, ob gerade hochgeladen wird, und die Meldung.
   - Gewarnt wird nach 48 h ohne erfolgreichen Upload, wie lokal.
   - `POST /api/admin/sicherung/hochladen` funktioniert wie „Jetzt sichern“: 202, 409 wenn
     gerade hochgeladen wird oder kein Ziel eingerichtet ist, 503, Audit
     `admin.offsite.triggered`.
   - Die Karte „Sicherung“ bekommt einen Abschnitt „Kopie außer Haus“.
   - Fehler und Warnung setzen den Hinweis am Reiter System.
8. **Schutzstufe im Portal, wörtlich ehrlich**:
   - `anbieter`: „Löschen nur durch den Anbieter nach Ablauf der Sperrfrist — schützt auch, wenn
     der Server übernommen wird.“
   - `server`: „Der Server räumt selbst auf. Schützt gegen Ausfall und Hoster, nicht gegen
     einen übernommenen Server.“
   - Was das Portal anzeigt, ist eine Aussage der Einrichtung; das Portal prüft Object Lock
     nicht selbst. Belegt wurde es beim Einrichten durch die Löschprobe. Wiederholt wird die
     Probe nicht, denn jede Probe bleibt für die Dauer der Sperrfrist liegen.

**Nachgetragen nach der Prüfung durch einen Bauenden (Entscheidungen von Claude):**

9. **Ablauf nach dem Backup**: `backup.sh` ruft `offsite.sh` **am Ende** auf, und zwar synchron,
   aber erst nachdem es seinen Status endgültig geschrieben, `.laeuft` entfernt und die Sperre
   (fd 9) geschlossen hat; `offsite.sh` erbt fd 9 nicht. Die lokale Sicherung ist damit fertig
   und gemeldet, bevor der Upload beginnt. Ein langer Upload blockiert weder „Jetzt sichern“
   noch den nächsten Timer, und `HOLD_MAX_S` gilt weiter nur für das lokale Backup. Bewusst
   nicht abgekoppelt: Unter systemd (`Type=oneshot`) beendet das Ende der Unit abgekoppelte
   Kindprozesse. Unter systemd sorgt das Skript für eine ausreichende Laufzeit:
   `TimeoutStartSec=infinity` in der Unit, die der Installer schreibt.
10. **Wann die Löschprobe als bestanden gilt**: Ein Löschen über `DeleteObject` legt auf einem
    versionierten Bucket nur einen Löschmarker an und „gelingt“ auch ohne Sperre. Deshalb gilt:
    Die Probe besteht nur, wenn das **endgültige** Löschen genau der hochgeladenen Version vom
    Anbieter abgelehnt wird (rclone mit `--s3-versions` / Version-ID). Fehlt eine
    Standard-Sperrfrist am Bucket, gelingt das Löschen, und die Einrichtung bricht mit einem
    Hinweis ab, statt `anbieter` zu speichern. Die Sperrfrist selbst setzt der Betreiber am
    Bucket (Wiki); das Skript setzt sie nicht. Die Probedatei bleibt bis zum Fristablauf liegen,
    das sagt das Skript. Andere Ziele als S3 können nur `server`.
11. **Wie die Dateien auf Bestandsinstallationen kommen**: `offsite.sh` und
    `offsite-einrichten.sh` lädt der Installer wie `backup.sh`/`restore.sh` (vom letzten
    Release). Fehlt `offsite.sh` oder ist `backup.sh` zu alt, meldet der Updater im Spiegel unter
    `offsite` den Grund („Installer erneut ausführen“), und „Jetzt hochladen“ antwortet 409 mit
    diesem Text, wie `_sich_grund`. Das rclone-Image ist kein Dienst in `docker-compose.yml`,
    sondern in `offsite.sh` per Tag **und** Digest festgelegt. Ein Weg, wie Updates
    hereinkommen (Dependabot oder ein Test, der das Alter meldet), entscheidet der Bauende. Mit
    der Signaturprüfung der eigenen Images hat es nichts zu tun; es wird nur ausgeführt, nicht
    deployt.
12. **Was hochgeladen wird**: vollständige Ordner, deren `beginn` jünger als
    `OFFSITE_AUFBEWAHRUNG_TAGE` ist, und die auf dem Ziel noch fehlen; in beiden Modi. Damit
    lädt der Upload keinen Ordner, den `server` in derselben Nacht wieder löscht, und bei
    `anbieter` keinen, den die Sperrfrist ohnehin bald freigäbe. Bei `anbieter` soll der Wert
    der Sperrfrist des Buckets entsprechen; das Einrichten fragt ihn ab, und das Portal zeigt
    ihn an.
13. **Schlüssel nach einem Hardwareausfall**: Das Wiederherstellen setzt voraus, dass der
    Betreiber **crypt-Passwort und Salt** hat. Zugang zum Ziel bekommt er notfalls neu beim
    Anbieter, die `rclone.conf` braucht er nicht zwingend. `offsite-einrichten.sh` zeigt
    Passwort und Salt einmal an, verlangt zur Bestätigung die letzten vier Zeichen des Passworts
    (wie Wiederherstellungscodes) und gibt einen fertigen Ausschnitt der `rclone.conf` zum
    Aufheben aus. Mit `--yes` kommen beide aus Umgebungsvariablen oder werden erzeugt und auf
    stdout ausgegeben. Bestätigt wird dann nicht; das sagt die Hilfe.

## Abweichungen bei der Umsetzung

- **Namen in `rclone.conf`**: Das Ziel-Remote heißt `convoyplan-ziel`. `offsite.sh` ermittelt den Anbietertyp
  trotzdem über `remote = <name>:` von `[convoyplan-offsite]` und dessen `type` — robust gegen eine von Hand
  eingesetzte Konfiguration mit anderem Namen.
- **Fertig-Marke am Ziel** ist `<ordner>/status.json`, als letzte Datei hochgeladen, nicht das bloße Vorhandensein
  des Ordners: ein abgebrochener Upload wird sonst nie nachgeholt.
- **Konfig-Verzeichnis beschreibbar** im rclone-Container (erneuerte OAuth-Token, OneDrive), `BACKUP_DIR` nur lesend.
- **Kein Upload-Hold in `sicherung_haelt_deploy`**: Seit dort auch der manuelle Trigger wartet, steht der Hold in
  einer eigenen Funktion `offsite_haelt_deploy`, die nur die automatischen Deploys fragen (Entscheidung 6 bleibt
  damit erhalten: manuelle Updates warten nicht auf einen Upload).
- **Löschprobe**: besteht nur, wenn das endgültige Löschen der Probe-Version scheitert **und** die Version danach
  noch gelistet ist; jedes andere Ergebnis bricht ab (Anbieter ohne Versionslisting bekommen kein `anbieter`).
- **`offsite.json` trägt zusätzlich `letzte_erfolgreiche`** (bei Fehler aus der vorigen Datei übernommen), damit die
  letzte gelungene Übertragung auch nach einem Fehler sichtbar bleibt; das Backend nimmt sie vorrangig.
- **`install.ps1`** bleibt ohne Kopie außer Haus (der Windows-Installer hat auch keinen Backup-Timer).
- **rclone-Image** wird nicht von Dependabot erfasst; Tag und Digest in `offsite.sh` werden von Hand gehoben.
- **Einrichtung**: `rclone.conf` und `offsite.env` entstehen erst nach bestandener Probe und bestätigtem Schlüssel
  (vorher nur eine Arbeitsdatei, die bei Abbruch verschwindet); eine vorhandene Einrichtung wird nie überschrieben;
  die Probe liegt unter `<basis>/.probe/`, außerhalb des crypt-Ordners; `--art rclone` mit `--loeschen anbieter`
  ist ein Fehler.

## Skizze im Portal (Karte „Sicherung“, neuer Abschnitt)

```
Kopie außer Haus                                  ● ok
  Ziel: S3 · verschlüsselt (rclone crypt)
  Schutz: Löschen nur durch den Anbieter nach Ablauf der Sperrfrist —
          schützt auch, wenn der Server übernommen wird.
  Letzte Übertragung: heute 03:41 · 2 Ordner · 1,2 GB
  [ Jetzt hochladen ]
  Schlüssel und rclone.conf liegen nur auf dem Server — getrennt aufbewahren,
  ohne sie ist die Kopie wertlos.
```

Nicht eingerichtet: „Keine Kopie außer Haus eingerichtet“, dazu ein Verweis auf das Wiki. Das
ist ein Hinweis, keine Warnung am Reiter.

## Randbedingungen

- Fließt in die Regeln der Instanzsicherung ein (CLAUDE.md „Sicherung“): Der Updater sourced
  keine weitere Datei, sondern `sicherung.sh` wächst. Neue Variablen beim Updater stehen in
  dessen `environment`, damit der Restart-Helper sie mitnimmt (Befund der Schlussprüfung der
  Sicherung).
- Das `rclone/rclone`-Image ist ein fremdes Image. Es gehört in Dependabot und in die
  Image-Liste, falls `test_image_liste.sh` fremde Images führt; der Bauende prüft das.
- Offline-Installationen: ohne Ziel kein Upload. Nichts darf ohne Ziel scheitern.
- Netz: Der Updater bzw. Host braucht Zugriff nach außen zum Ziel. Das ist die Sache des
  Betreibers, im Wiki zu erwähnen.

## Dem Bauenden überlassen

- Das genaue Format von `offsite.env` und die Fragen von `offsite-einrichten.sh`, solange es
  ohne Rückfrage gleichwertig bedienbar ist.
- Ob `offsite.sh` und `backup.sh` Hilfsfunktionen teilen (JSON, Sperre) oder dupliziert halten.
- Die rclone-Parameter je Anbieter (`--s3-no-check-bucket` bei Object Lock, Bandbreite,
  Wiederholungen).

## Tests

- Shell, ohne Docker und ohne Netz: `offsite.sh` gegen eine rclone-Attrappe (Modi `anbieter` und
  `server`, Nachholen, Fehler, nicht eingerichtet, Sperre). Updater-Trigger, Spiegel und Hold in
  `test_sicherung.sh`.
- Backend: Zustände von `offsite` in `test_sicherung_status.py`, Route `hochladen`.
- E2E: Abschnitt in der Karte, Schutzstufen-Text je Modus, Knopf, kein Link auf Ziel oder Datei.
- Gegen einen echten Anbieter nur im Betrieb geprüft (wie Overpass). Das steht so in CLAUDE.md.
