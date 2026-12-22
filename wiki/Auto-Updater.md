# Auto-Updater

ConvoyPlan bringt einen Updater-Container mit, der das GitHub-Repository pollt und neue Versionen automatisch deployt. Kanal und Modus lassen sich im Admin-Bereich (**Admin → Software-Update**) umschalten; die Env-Variablen dienen nur als Fallback vor dem ersten Setzen in der UI.

---

## GitHub-Token (optional)

Der Updater fragt Releases und Build-Stände über die GitHub-API ab. Das
Repository ist öffentlich, dafür braucht es **keinen Token**.

Ein **`GITHUB_TOKEN`** hebt nur das Rate-Limit: Ohne Token erlaubt GitHub 60
API-Anfragen pro Stunde **je IP-Adresse**, mit Token 5000. Eine einzelne Instanz
kommt mit dem kleinen Kontingent aus (der Updater prüft alle 5 Minuten). Eng wird
es erst, wenn mehrere Instanzen oder andere Werkzeuge hinter derselben öffentlichen
IP GitHub abfragen. Dann meldet die Instanz „GitHub nicht erreichbar", bis die
Stunde um ist.

Wer einen Token hinterlegt, nimmt einen
[fine-grained Token](https://github.com/settings/personal-access-tokens/new) mit
**„Public repositories (read-only)"** und **ohne** weitere Berechtigungen. Einen
klassischen Token mit `repo` oder `public_repo` nicht nehmen: beide erlauben
Schreibzugriff, `repo` sogar auf alle privaten Repositories des Kontos. Der Token
steht im Klartext in der `.env` bzw. in der Datenbank.

Hinterlegt wird er im Admin-Bereich unter **Software-Update** (wirkt ohne Neustart)
oder als Env-Variable. Die Installer fragen ihn nicht ab.

`GITHUB_REPO` legt das überwachte Repository fest (Standard `RettTechSolutions/ConvoyPlan`; bei Fork anpassen).

---

## Update-Kanäle

| Kanal | Verhalten | Docker-Tag |
|---|---|---|
| **Stable** (Standard, empfohlen) | Nur veröffentlichte GitHub-Releases | `:latest` |
| **Beta** | Nummerierte Vorabversionen / Release-Kandidaten (`vX.Y.Z-beta.N`) | `:beta` |
| **Nightly** | Jeder Commit auf `main` | `:nightly` |
| **LTS** (Wartungsvertrag) | Releases der aktuellen LTS-Linie: 12 Monate nur Sicherheits- und Fehlerkorrekturen | `:lts` |

Der Beta-Kanal funktioniert auch bei image-basierten Standard-Installationen.

Fallback-Env: `UPDATE_CHANNEL=stable|beta|nightly|lts`.

Der Updater trägt die Tags des gewählten Kanals auch in die `.env` im
Installationsverzeichnis ein (`BACKEND_IMAGE`, `FRONTEND_IMAGE`,
`GRAPHHOPPER_IMAGE`, `UPDATER_IMAGE`, `REGION_MERGE_IMAGE`, `MEDIEN_IMAGE`) — beim Start und nach
jedem Kanalwechsel. Ein `docker compose pull && docker compose up -d` von Hand
zieht damit dieselben Images wie der Updater. Vorher las es die `.env` mit
`:latest` und tauschte eine Nightly-Installation still auf das ältere
Stable-Image zurück. Angefasst werden nur Einträge, die auf ein Image dieses
Projekts mit Tag zeigen; ein eigener Mirror oder ein Digest (`@sha256:…`) bleibt
stehen.

Umgekehrt **liest** der Updater die `.env` vor jedem Deploy und gibt sie an Docker
Compose weiter. Bis Version 2026.12.4 interpolierte er die Compose-Datei nur mit
seiner eigenen Umgebung, und darin fehlten viele Einstellungen aus der `.env`
(z. B. `INSTANCE_MODE`, `MFA_ENCRYPTION_KEY`): Jedes automatische Update startete
das Backend dann mit den Vorgaben neu. Eine Variable, die ihr in der `.env`
ergänzt, gilt damit auch nach einem automatischen Update — ein zusätzlicher
Eintrag beim Dienst `updater` in der `docker-compose.yml` ist nicht nötig.
Kanal-Tags und ein Rollback des Updaters haben weiterhin Vorrang vor den Werten
aus der Datei.

### LTS-Kanal

Der LTS-Kanal gehört zum Wartungsvertrag. Wählbar ist er nur, wenn der
Lizenzschlüssel eine LTS-Freigabe (`lts_until`) trägt und das Datum nicht
überschritten ist. Die Freigabe steht unter **Admin → Lizenz**.

- Eine LTS-Linie ist eine Version wie `2026.7`, die 12 Monate lang nur Sicherheits-
  und Fehlerkorrekturen bekommt (`v2026.7.1`, `v2026.7.2`, …), keine neuen Funktionen.
- Pro Jahr beginnt eine neue Linie. Dann wechselt der Kanal von selbst auf sie — im
  Modus **Benachrichtigen** erst nach Klick auf „Jetzt updaten“.
- Läuft die Freigabe ab, bleibt eine Installation auf dem LTS-Kanal stehen, statt
  ungefragt auf die neueste Stable-Version zu springen. Die Admin-Oberfläche weist
  darauf hin.

---

## Update-Modi

| Modus | Verhalten |
|---|---|
| **Automatisch** (`auto`, Standard) | Verfügbare Updates werden im gewählten Kanal automatisch installiert |
| **Benachrichtigen** (`notify`) | Es wird nicht automatisch installiert; stattdessen erhalten Superadmins eine E-Mail. Installation erfolgt manuell |

Ergänzende Env-Variablen:

| Variable | Beschreibung |
|---|---|
| `UPDATE_MODE` | `auto` oder `notify` (Fallback) |
| `UPDATE_NOTIFY_ON_AUTO` | Nur bei `auto`: `true` schickt zusätzlich eine Bestätigungs-Mail nach automatischer Installation (Standard `false`) |
| `UPDATE_NOTIFY_INTERVAL` | Prüfintervall in Sekunden für fällige Benachrichtigungen (Standard `1800`) |

> Der `notify`-Modus und `UPDATE_NOTIFY_ON_AUTO` setzen einen konfigurierten SMTP-Dienst voraus (Admin → SMTP).

### Kein automatisches Update, solange jemand angemeldet ist

Im Modus **Automatisch** wartet der Updater, solange **Nutzer oder Demo-Nutzer** im Portal aktiv sind (eine Anfrage in den letzten fünf Minuten) oder ein **Fahrer-Link** eines Konvois mit Status *aktiv* oder *läuft* verbunden ist (auch die Begleit-App; ein Fahrer-Link an einem Konvoi in Planung oder einem abgeschlossenen hält nichts auf, ebenso wenig einer aus einer Organisation, deren Plan abgelaufen ist; nach einem Verbindungsabriss noch fünf Minuten — ein Funkloch ist kein Feierabend). Superadmins zählen nicht — sonst hielte der Betreiber sein eigenes Update auf. Der Admin-Bereich zeigt neben „Update verfügbar“, seit wann und wegen wie vieler Nutzer zurückgehalten wird; installiert wird beim ersten Zyklus, in dem niemand mehr aktiv ist.

- **„Jetzt updaten“ wartet nicht auf Nutzer.** Wer den Knopf drückt, hat entschieden. Nur ein
  laufendes Backup lässt auch ihn warten (höchstens zwei Stunden), sonst bräche die Datenbank mitten im Dump weg.
- **Ein laufender Upload der [Kopie außer Haus](Installation-und-Setup#kopie-außer-haus)** hält nur das
  automatische Update auf, höchstens sechs Stunden (`OFFSITE_HOLD_MAX`, Sekunden). „Jetzt updaten“ wartet nicht
  darauf; ein abgebrochener Upload wird beim nächsten Lauf nachgeholt.
- **Höchstens `UPDATE_HOLD_MAX` Sekunden am Stück** (Standard `86400` = 24 h, `0` = unbegrenzt). Danach wird trotzdem installiert — eine Instanz, auf der rund um die Uhr gearbeitet wird, bekäme sonst nie ein Update, auch keinen Sicherheitsfix.
- **Meldet das Backend nichts** (kein Lebenszeichen seit drei Minuten), wird installiert: Ein Backend, das hängt, darf das Update, das es reparieren könnte, nicht blockieren.
- **Tracker zählen**, wenn sie sich in den letzten fünf Minuten gemeldet haben und ihr Fahrzeug in einem Konvoi mit Status *aktiv* oder *läuft* steht — ein Deploy mitten in der Fahrt ließe ihre Bündel ins Leere laufen, auch wenn niemand mit Telefon dabei ist. Gesperrte Tracker zählen nicht, ebenso wenig Tracker einer gesperrten Organisation (Plan abgelaufen, Modul *Tracker* nicht freigegeben, Instanz ohne Lizenz) — sie bekommen ohnehin die Anweisung zu schweigen.
- Lese-Links zählen **nicht**: Über sie plant und fährt niemand.

---

## Update von 2026.12.10 oder älter: erst den Updater tauschen

Das Update fährt immer der **alte** Updater. Bis 2026.12.10 startete er sich am Ende eines
Updates mit `docker compose up -d --force-recreate updater` neu, ohne `--no-deps` und ohne die
`.env` des Hosts. Compose erzeugte dabei auch das Backend neu, und zwar ohne
`MFA_ENCRYPTION_KEY` und `INSTANCE_MODE`. Der Instanzschlüssel war danach nicht lesbar, und bis
2026.12.11 entstand an seiner Stelle ein neuer. Eine an den alten gebundene Lizenz v3 (etwa
Hosting) galt dann nicht mehr. Behoben ist das ab 2026.12.11, das erste Update dorthin läuft
aber noch mit dem alten Updater.

Deshalb einmalig, **vor** dem Update und auf dem Host:

```bash
curl -fsSL https://convoyplan.de/updater-ersetzen.sh | sudo bash -s -- --dir /opt/convoyplan
```

`convoyplan.de/updater-ersetzen.sh` leitet auf `scripts/updater-ersetzen.sh` im Repo weiter, wie
`install.sh`.

Das Skript zieht das Updater-Image des Kanals und prüft dessen Signatur mit `cosign` im noch
laufenden alten Updater, gegen den Digest. Dann wartet es, bis der alte Updater nichts tut,
hält ihn an und erzeugt **nur** den Updater neu: mit Projektname, Stack-Datei und `.env` der
Installation (`up -d --no-deps --force-recreate updater`). Danach prüft es, dass kein anderer
Container neu erstellt wurde und der neue Updater mit dem geprüften Image läuft. Erst dann folgt
das reguläre Update, mit `--update` sofort, sonst über „Jetzt updaten“ im Portal (im Modus
„automatisch“ beginnt es der neue Updater von selbst). Läuft schon der neue Updater, tut das
Skript nichts. Optionen: `--yes` (ohne Rückfrage), `--wait SEK` (Vorgabe 900).

Seit 2026.12.12 überschreibt das Backend einen unlesbaren Instanzschlüssel nicht mehr. Fehlte
ihm die `.env`, reicht ein Neustart mit ihr, dann gilt dieselbe Lizenz wieder. Siehe
[Lizenz und Demo-Modus](Lizenz-und-Demo-Modus#instanzschlüssel-nicht-lesbar).

## Update-Status und manueller Trigger

Der Admin-Bereich zeigt den aktuellen Deploy-SHA und den GitHub-Stand. Ein Update lässt sich per Button manuell anstoßen; der Updater-Prozess wird als Live-Log (SSE) im Browser mitgeschrieben.

Relevante Endpunkte:

| Methode | Endpunkt | Zweck |
|---|---|---|
| `POST` | `/api/admin/trigger-update` | Update manuell anstoßen |
| `GET` | `/api/admin/update-status` | Deploy-Stand abrufen |
| `GET` | `/api/admin/update-log` | Live-Update-Log (SSE) |
| `GET/PUT` | `/api/admin/settings/update-channel` | Kanal lesen/setzen |
| `GET/PUT` | `/api/admin/settings/update-mode` | Modus lesen/setzen |

---

## Selbstheilung bei fehlgeschlagenen Deployments

Ein Backend-Image, das älter als der DB-Migrationsstand ist (z. B. ein versehentliches Downgrade auf ein `:beta`-Image, das eine bereits angewendete Migration nicht kennt), konnte früher die gesamte API lautlos lahmlegen — Caddy lieferte auf alle `/api/*`-Routen 502, ohne dass jemand benachrichtigt wurde. Vier Schutzebenen verhindern das jetzt:

| Ebene | Wirkung |
|---|---|
| **Healthcheck** | Der `backend`-Dienst hat einen Docker-Healthcheck auf `/health`; Docker und der Updater erkennen einen crashenden Container, statt „gestartet" als Erfolg zu werten |
| **Robuster Boot-Entrypoint** (`backend/docker-entrypoint.sh`) | Erkennt „Image älter als DB-Schema", protokolliert eine klare Diagnose, hinterlegt einen Alert-Marker und bricht bewusst fail-closed ab |
| **Automatischer Rollback** | Der Updater merkt sich vor jedem Deploy das laufende Backend-Image (per Image-ID), wartet nach dem Deploy auf `healthy` und stellt bei Fehlschlag automatisch die vorherige Version wieder her (beide Updater-Varianten) |
| **Alert an Superadmins** | Der wieder gesunde Backend-Container liest den Alert-Marker und benachrichtigt alle Superadmins per E-Mail über den fehlgeschlagenen Deploy bzw. Rollback — genau einmal pro Ereignis |

---

## Routing-Graph: kein Deploy mitten im Import

GraphHopper baut aus den OSM-Daten einen Routing-Graphen. Bei den größeren Kartenregionen dauert das 45–75 Minuten, und in dieser Zeit routet die Instanz nicht. Ein Deploy, der den Container mitten darin austauscht, hinterlässt Bruchstücke im Graph-Volume — der Import beginnt anschließend von vorn.

Der Updater nimmt den `graphhopper`-Dienst deshalb aus dem Deploy heraus, solange dort ein Import läuft, und zieht ihn nach, sobald der Graph fertig ist. Im Update-Log steht dann:

```
GraphHopper baut gerade den Routing-Graphen (kein /data/graph/edges) — dieser
Dienst wird aus dem Deploy herausgenommen und nach dem Import nachgezogen;
alle anderen werden aktualisiert.
```

Alle übrigen Dienste werden normal aktualisiert; das Update gilt als erfolgreich. Nach spätestens vier Stunden ohne fertigen Graphen wird der Dienst trotzdem mitgetauscht — sonst käme ein Container, der aus einem anderen Grund nie fertig wird (zu wenig Speicher, volle Platte), nie an das Update, das den Fehler behebt.

Bleibt trotzdem ein unvollständiger Graph zurück (Host-Neustart, abgeschossener Container), erkennt GraphHopper das beim nächsten Start selbst, räumt das Verzeichnis und baut neu. Das kostet den Import erneut, aber die Instanz routet danach wieder statt in einer Neustart-Schleife zu hängen.

### Eigene Overpass-Instanz

Dasselbe gilt für die optionale [eigene Overpass-Instanz](Installation-und-Setup#eigene-overpass-instanz). Ihr Import dauert bei großen Regionen Stunden und begänne nach einem Containertausch von vorn. Solange sie in `/db/status.json` `"zustand":"import"` meldet, nimmt der Updater den Dienst `overpass` aus dem Deploy und zieht ihn nach, sobald der Import durch ist. Im Update-Log steht dann:

```
Die eigene Overpass-Instanz importiert gerade — dieser Dienst wird aus dem
Deploy herausgenommen und nach dem Import nachgezogen; alle anderen werden
aktualisiert.
```

Die Frist ist hier länger: nach **24 Stunden** (`OP_IMPORT_GRACE`) wird der Dienst trotzdem mitgetauscht. Ein gescheiterter Import meldet `fehler` und hält kein Update auf. Abgefragt wird per `docker exec`, eine ältere Compose-Datei reicht dafür.

Sichtbar ist ein laufender Bau an zwei Stellen. Die öffentliche Statusseite (`/status`) nennt ihn als Grund, warum die Routenplanung gerade nicht verfügbar ist. Im Admin-Portal steht er unter **System → Kartenregion**, mit Beginn und Dauer:

- **Kartendaten werden heruntergeladen**: Es liegt noch kein Extract vor, GraphHopper lädt es und baut danach.
- **Routing-Graph wird neu aufgebaut**: Der Import läuft, die Karte zeigt, seit wann.
- **Import ohne Abschluss**: Seit mehr als vier Stunden gibt es keinen fertigen Graphen. Das ist dieselbe Frist wie oben. Die Ursache steht im Container-Log (`docker compose logs graphhopper`), meist zu wenig Speicher oder eine volle Platte. Ein Neustart des Containers räumt den Rest weg und baut neu. Die Statusseite meldet diesen Fall nicht mehr als Neuaufbau, sondern als Störung.

Solange heruntergeladen oder importiert wird, startet kein Regionswechsel **sofort**: „Wechsel starten" ist gesperrt, und auch die API lehnt ab (409). Ein Wechsel liefe parallel zum laufenden Import, konkurrierte mit ihm um den Speicher und würfe ihn am Ende weg. **Einplanen** geht dagegen. Der Updater startet einen geplanten Wechsel erst, wenn sein Termin erreicht **und** der Aufbau fertig ist, und schreibt das Warten einmal ins Log. Die Karte zeigt dann „Fällig, aber GraphHopper baut gerade seinen Routing-Graphen". Ein hängender Import hält nichts auf: Dann kann ein Wechsel auf eine kleinere Region gerade der Ausweg sein.

Abgelesen wird das an den Dateien im Graph-Volume, nicht am Container. Einen Lebensbeweis für den Import gibt es dabei nicht: Ein Container, der mitten im Import angehalten wurde und nicht wiederkommt, sieht bis zum Ablauf der Frist aus wie ein laufender Import.

---

## Host-Watchdog

Ein systemd-Timer (`scripts/updater-watchdog.sh`) räumt verwaiste Updater-Container auf und startet einen fehlenden oder beendeten Updater neu. Er wird vom Linux-Installer eingerichtet; eine neue Fassung des Skripts bringt erst der nächste Lauf des Installers (`--update`).

Fassungen bis 2026.12.16 starten einen **fehlenden** Updater nicht. Im Journal (`journalctl -u convoyplan-updater-watchdog`) steht dann „unbekannter Status … missing — keine Aktion“, und das Portal meldet keinen Sicherungsstand. Abhilfe im Installationsverzeichnis: `sudo docker compose up -d --no-deps updater`.

## Alte Images aufräumen

Jedes Update zieht neue Images, die alten bleiben liegen. Ohne Aufräumen füllen sie mit der Zeit die Platte — auf einem Host im Nightly-Kanal kamen so über 250 GB zusammen. Der Linux-Installer richtet deshalb einen zweiten Timer ein, `convoyplan-image-prune.timer`. Er läuft täglich gegen 04:30 Uhr und ruft `docker-image-prune.sh` im Installationsverzeichnis auf, also `docker image prune -a --filter until=168h`:

- Images, die ein Container benutzt, bleiben immer.
- Images der letzten **7 Tage** bleiben ebenfalls, damit ein Rollback auf eine gerade ersetzte Fassung ohne neuen Download geht.

> ⚠️ Der Befehl gilt für den **ganzen Docker-Host**, nicht nur für ConvoyPlan: auch ungenutzte Images anderer Anwendungen, die älter als 7 Tage sind, werden entfernt. Wer das nicht will, schaltet den Timer ab: `sudo systemctl disable --now convoyplan-image-prune.timer`.

Bestehende Installationen bekommen den Timer beim nächsten Lauf des Installers. Was er freigegeben hat, steht im Journal: `journalctl -u convoyplan-image-prune.service`. Die [Deinstallation](Installation-und-Setup#deinstallation) entfernt den Timer wieder.

> In Portainer übernimmt der Stack-Update-Mechanismus von Portainer selbst das Deployment neuer Images; der `updater`-Container ist nur in `docker-compose.yml` enthalten.
