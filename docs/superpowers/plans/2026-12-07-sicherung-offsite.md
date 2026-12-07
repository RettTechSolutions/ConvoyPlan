# Sicherung außer Haus Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Nach jeder erfolgreichen Instanzsicherung geht der Ordner verschlüsselt (rclone crypt) an ein
Ziel außer Haus — S3 mit Object Lock (`anbieter`) oder ein beliebiges rclone-Ziel (`server`) —; das
Admin-Portal zeigt den Stand und kann den Upload anstoßen.

**Architecture:** Ein neues Host-Skript `scripts/offsite.sh` lädt per Wegwerf-Container `rclone/rclone`
hoch und schreibt `offsite.json`/`.offsite-laeuft` an die Wurzel von `BACKUP_DIR`; `backup.sh` ruft es
nach seinem Abschluss auf, `scripts/offsite-einrichten.sh` richtet das Ziel einmalig ein. Der Updater
(`docker/updater/sicherung.sh`) bekommt einen zweiten Trigger und spiegelt den Upload-Stand unter
`offsite` in `/update_status/sicherung.json`; Backend (`services/sicherung.py`) und Karte „Sicherung“
zeigen ihn an. Kein neuer Dienst, keine neue Tabelle.

**Tech Stack:** Bash (Host: GNU, Updater: busybox), rclone im Container, FastAPI, SvelteKit 5, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-07-sicherung-offsite-design.md` (freigegeben). Baut auf
`docs/superpowers/specs/2026-12-07-sicherung-design.md` und dem Abschnitt „Sicherung“ in `CLAUDE.md`.

## Global Constraints

- Konfiguration nur auf dem Server: `<Installation>/offsite/rclone.conf` (600, Verzeichnis 700) mit Ziel-Remote
  und crypt-Remote **`convoyplan-offsite`**; `<Installation>/offsite/offsite.env` mit `OFFSITE_LOESCHEN=anbieter|server`
  und `OFFSITE_AUFBEWAHRUNG_TAGE` (Vorgabe **30**). Nie in `BACKUP_DIR`, nie im Portal, nie in der API.
- Statusdateien an der Wurzel von `BACKUP_DIR`, Rechte 644: `.offsite-laeuft` = `{"beginn","ausloeser","pid"}`;
  `offsite.json` = `{"ergebnis":"ok"|"fehler"|"nicht_eingerichtet","beginn","ende","ordner_neu","bytes_neu",
  "modus","aufbewahrung_tage","anbieter","meldung","ausloeser"}` — Zeiten UTC `YYYY-MM-DDTHH:MM:SSZ`.
  **Kein** Remote-Name, Bucket, Pfad, Token oder Passwort darin.
- Hochgeladen werden vollständige Ordner (mit `status.json`), deren `beginn` jünger als `OFFSITE_AUFBEWAHRUNG_TAGE`
  ist und die auf dem Ziel fehlen. `server`: danach `rclone delete --min-age <N>d` + `rmdirs`. `anbieter`: nie löschen.
- `backup.sh` ruft `offsite.sh` erst nach endgültigem Status, entferntem `.laeuft` und geschlossener Sperre (fd 9);
  ein Upload-Fehler ändert `letzter-lauf.json` nicht.
- Trigger `/update_status/offsite-trigger`, Log `/update_status/offsite.log`. Hold für automatische Deploys während
  `.offsite-laeuft` jünger als `OFFSITE_HOLD_MAX` = **21600** s; manuelle Updates nicht (Ruling 9 der Sicherung).
  Backend-Konstante `OFFSITE_HOLD_MAX_S = 21600` muss gleich sein.
- Neue Variablen des Updaters stehen in seinem `environment` in `docker-compose.yml` (Restart-Helper).
- Warnung nach **48 h** ohne erfolgreichen Upload. Audit `admin.offsite.triggered`.
- Schutzstufen-Texte wörtlich: `anbieter`: „Löschen nur durch den Anbieter nach Ablauf der Sperrfrist — schützt auch,
  wenn der Server übernommen wird.“ `server`: „Der Server räumt selbst auf. Schützt gegen Ausfall und Hoster, nicht
  gegen einen übernommenen Server.“
- Kein Download, kein Wiederherstellen im Portal. Anbieter gegen echtes Ziel nur im Betrieb geprüft.
- Ohne Ziel scheitert nichts: `offsite.sh` schreibt `nicht_eingerichtet` und endet mit 0.

## Review Focus

- **Upload-Ziel unerreichbar mitten im Lauf** (Netz weg): `offsite.json` = `fehler` mit Meldung, `.offsite-laeuft` weg,
  Sperre frei; der nächste Lauf holt nach — Task 1, Test `test_fehler_mittendrin`.
- **Lokaler Ordner unvollständig** (Backup bricht ab, kein `status.json`): wird nie hochgeladen — Task 1,
  `test_unvollstaendig_bleibt_lokal`.
- **Zwei Auslöser gleichzeitig** (Timer-Lauf und Portal-Knopf): zweiter `offsite.sh` endet mit 75 ohne Status zu ändern —
  Task 1, `test_sperre`.
- **Geheimnis im Log/Status**: rclone-Ausgabe mit Fehlertext enthält Remote-Namen/Pfade; `meldung` darf weder
  `rclone.conf`-Inhalt noch Bucket enthalten — Task 1, `test_status_ohne_zielangaben` (Attrappe gibt Bucket im Fehler aus).
- **Bestandsinstallation ohne `offsite.sh`**: Portal zeigt „nicht eingerichtet“ mit Grund, Knopf 409 statt
  stillem Nichts — Task 4 `fall_offsite_fehlt`, Task 5 `test_hochladen_ohne_skript_409`.

---

### Task 1: `scripts/offsite.sh` — Upload, Aufräumen, Status

**Files:**
- Create: `scripts/offsite.sh`
- Test: `scripts/tests/test_offsite.sh` (ohne Docker/Netz, rclone-Attrappe)

**Interfaces:**
- Produces: `scripts/offsite.sh` (Aufruf ohne Argumente; Env `BACKUP_DIR`, `OFFSITE_AUSLOESER` (Vorgabe `zeitplan`),
  `OFFSITE_KONFIG_DIR` (Vorgabe `$ROOT_DIR/offsite`), `RCLONE` (Testhaken: Befehl statt
  `docker run --rm … rclone/rclone:<tag>@<digest>`)). Exit: 0 ok/nicht eingerichtet, 75 Sperre, 1 Fehler.
  Dateien wie in Global Constraints. Eigene Sperre `$BACKUP_DIR/.offsite.lock` (flock, mkdir-Rückfall wie backup.sh).
- Der Container-Aufruf mountet `$OFFSITE_KONFIG_DIR` nach `/config/rclone` (ro) und `$BACKUP_DIR` nach `/data` (ro);
  Ziel ist `convoyplan-offsite:`; je Ordner `rclone copy /data/<ordner> convoyplan-offsite:<ordner>`;
  vorhandene über `rclone lsf --dirs-only convoyplan-offsite:`.
- `anbieter` in `offsite.json` = Typ des Ziel-Remotes aus `rclone.conf` (`type = s3` → `s3`), nur der Typ.

- [ ] **Step 1: Tests schreiben** — Attrappe `rclone` als Shellskript, das Aufrufe protokolliert und ein Zielverzeichnis
  simuliert. Fälle: `test_nicht_eingerichtet` (kein offsite.env → `ergebnis nicht_eingerichtet`, Exit 0, kein rclone-Aufruf);
  `test_laedt_fehlende_vollstaendige` (3 Ordner, einer schon auf dem Ziel, einer ohne status.json → genau einer kopiert,
  `ordner_neu 1`); `test_unvollstaendig_bleibt_lokal`; `test_zu_alt_wird_nicht_geladen` (beginn älter als N Tage);
  `test_server_loescht` (Aufruf `delete --min-age 30d` und `rmdirs`); `test_anbieter_loescht_nie`;
  `test_fehler_mittendrin` (Attrappe scheitert beim 2. copy → `fehler`, `.offsite-laeuft` weg, Exit 1);
  `test_sperre` (Sperre gehalten → Exit 75, `offsite.json` unverändert); `test_status_ohne_zielangaben`
  (Attrappe schreibt `bucket-geheim` nach stderr → kommt in `offsite.json` nicht vor; ebenso kein Inhalt von rclone.conf);
  `test_json_gueltig` (python3 -m json.tool).
- [ ] **Step 2:** `bash scripts/tests/test_offsite.sh` → FAIL (Skript fehlt).
- [ ] **Step 3: Implementieren.** `meldung`: feste deutsche Texte je Schritt („Upload von <ordner> gescheitert“), nicht
  die rclone-Ausgabe; die geht nur ins Log. rclone-Image per Tag **und** Digest in einer Variablen oben im Skript
  (aktuelle stabile Version; Digest über die Registry ermitteln, sonst Ruling im Ledger). JSON ohne jq (Helfer wie in backup.sh).
- [ ] **Step 4:** Test → PASS; `bash -n`; auch mit `busybox sh`-kompatiblen Optionen (Liste wie im Kopf von backup.sh).
- [ ] **Step 5:** Commit `feat(sicherung): offsite.sh lädt verschlüsselt außer Haus`.

### Task 2: `backup.sh` ruft `offsite.sh`, Installer verteilt es

**Files:**
- Modify: `scripts/backup.sh` (Ende, nach `_abschluss`-Status), `scripts/install.sh` (Liste `for s in backup.sh restore.sh`
  um `offsite.sh offsite-einrichten.sh`; Unit `convoyplan-backup.service` mit `TimeoutStartSec=infinity`; am Ende Hinweis
  „Kopie außer Haus einrichten: <dir>/scripts/offsite-einrichten.sh“, ohne Rückfrage nur Hinweis)
- Test: `scripts/tests/test_backup_status.sh`, `scripts/tests/test_install.sh`

**Interfaces:**
- Consumes: `scripts/offsite.sh` (Task 1). `offsite-einrichten.sh` entsteht in Task 3; der Installer lädt es bereits (fehlt es
  im Release, Warnung wie bei backup.sh).
- Produces: nach erfolgreichem Backup ein Aufruf `OFFSITE_AUSLOESER=<ausloeser> BACKUP_DIR=… "$SCRIPT_DIR/offsite.sh"`;
  nicht bei Fehler, nicht wenn `offsite.sh` fehlt; Exit-Code des Backups unverändert.

- [ ] **Step 1: Tests** — `test_backup_status.sh`: `fall_offsite_nach_erfolg` (Attrappe offsite.sh protokolliert: aufgerufen,
  `.laeuft` existiert zu dem Zeitpunkt **nicht**, Sperre ist frei — die Attrappe versucht `flock -n` auf `.lock` —,
  `letzter-lauf.json` schon `ok`); `fall_offsite_scheitert` (Attrappe exit 1 → Backup-Exit 0, `letzter-lauf.json` `ok`);
  `fall_kein_offsite_bei_fehler`; `fall_offsite_fehlt` (kein Skript → kein Fehler). `test_install.sh`: Unit enthält
  `TimeoutStartSec=infinity`; beide neuen Skripte werden geladen.
- [ ] **Step 2:** FAIL. **Step 3:** implementieren (fd 9 vor dem Aufruf schließen; Aufruf nicht über `exec`, wenn danach
  noch der Exit-Code des Backups gilt). **Step 4:** alle `scripts/tests/test_*.sh` grün.
- [ ] **Step 5:** Commit `feat(sicherung): nach dem Backup außer Haus hochladen`.

### Task 3: `scripts/offsite-einrichten.sh` — Ziel einrichten, Schlüssel, Löschprobe

**Files:**
- Create: `scripts/offsite-einrichten.sh`
- Test: `scripts/tests/test_offsite_einrichten.sh` (Attrappe rclone, keine Netz-/Docker-Aufrufe)

**Interfaces:**
- Produces: Skript mit `OFFSITE_EINRICHTEN_LIB=1` (nur Funktionen laden, wie `CONVOYPLAN_INSTALL_LIB`). Optionen/Env
  (je Frage beides, wie beim Installer): `--art s3|rclone` (`OFFSITE_ART`), `--loeschen anbieter|server`
  (`OFFSITE_LOESCHEN`; `rclone` erzwingt `server`), `--tage N` (`OFFSITE_AUFBEWAHRUNG_TAGE`, Vorgabe 30),
  S3: `OFFSITE_S3_ENDPOINT`, `OFFSITE_S3_BUCKET`, `OFFSITE_S3_ACCESS_KEY`, `OFFSITE_S3_SECRET_KEY`, `OFFSITE_S3_REGION`;
  rclone-Ziel: `OFFSITE_REMOTE_KONFIG` (Pfad zu einer fertigen Remote-Konfiguration, z. B. aus `rclone config` für OneDrive);
  `OFFSITE_CRYPT_PASSWORT`, `OFFSITE_CRYPT_SALT` (leer = erzeugen), `--yes`, `--dir`.
- Funktionen: `_konfig_schreiben DIR` (rclone.conf 600 + offsite.env, Verzeichnis 700, crypt über `rclone obscure`),
  `_probe` (kleine Datei hoch, herunter, vergleichen), `_loeschprobe` (anbieter: endgültiges Löschen genau der Version
  der Probe muss scheitern — `--s3-versions`/Version-ID; gelingt es: Abbruch mit Hinweis auf Standard-Sperrfrist am Bucket,
  **offsite.env wird nicht geschrieben**), `_bestaetigen` (interaktiv: Passwort und Salt einmal zeigen, letzte vier Zeichen
  des Passworts eintippen, `rclone.conf`-Ausschnitt zum Aufheben ausgeben; mit `--yes` nur ausgeben).
- Für OneDrive: interaktiv `rclone config` im Container mit gemountetem `offsite/` ausführen (Hinweis auf `rclone authorize`
  auf einem Rechner mit Browser, wenn der Server keinen hat).

- [ ] **Step 1: Tests** — `test_s3_anbieter_mit_sperre` (Attrappe lehnt Versionslöschen ab → offsite.env `anbieter`, Tage);
  `test_s3_anbieter_ohne_sperre_bricht_ab` (Attrappe löscht → Exit ≠ 0, kein offsite.env, Meldung nennt Sperrfrist);
  `test_rclone_ziel_ist_server`; `test_rechte` (600/700); `test_yes_liest_nie_tty` (stdin `/dev/null`, `--yes`);
  `test_bestaetigung_falsch` (falsche vier Zeichen → erneut fragen, nach 3 Fehlversuchen Abbruch ohne offsite.env);
  `test_geheimnis_nicht_in_backup_dir` (BACKUP_DIR enthält danach keine Datei aus offsite/);
  `test_probe_download_abweichend` → Abbruch.
- [ ] **Step 2:** FAIL. **Step 3:** implementieren. **Step 4:** PASS, `bash -n`.
- [ ] **Step 5:** Commit `feat(sicherung): Ziel außer Haus einrichten`.

### Task 4: Updater — Trigger, Spiegel, Hold

**Files:**
- Modify: `docker/updater/sicherung.sh`, `docker-compose.yml` (Updater-`environment`: `OFFSITE_HOLD_MAX: "${OFFSITE_HOLD_MAX:-21600}"`)
- Test: `docker/updater/tests/test_sicherung.sh`

**Interfaces:**
- Consumes: Statusdateien aus Task 1; `offsite.sh` unter `$CONVOYPLAN_DIR/scripts/`; `offsite.env` unter `$CONVOYPLAN_DIR/offsite/`
  (nur dessen Vorhandensein wird geprüft; `rclone.conf` liest der Updater nie).
- Produces: in `/update_status/sicherung.json` zusätzlich `"offsite": {"eingerichtet": bool, "grund": str|null,
  "status": <offsite.json>|null, "laeuft": <.offsite-laeuft>|null}`. `grund`, wenn Sicherung nicht eingebunden, `offsite.sh`
  fehlt („scripts/offsite.sh fehlt — Installer erneut ausführen“) oder kein `offsite.env` („nicht eingerichtet“).
  `sicherung_trigger_pruefen` behandelt zusätzlich `offsite-trigger` (Hintergrundlauf mit `OFFSITE_AUSLOESER=portal`,
  Log `/update_status/offsite.log`; nicht eingerichtet → Fehlerzeile ins Log, Trigger weg). `sicherung_haelt_deploy` hält
  auch bei `.offsite-laeuft` jünger als `OFFSITE_HOLD_MAX`.

- [ ] **Step 1: Tests** — `fall_offsite_nicht_eingerichtet`, `fall_offsite_fehlt`, `fall_offsite_status_durchgereicht`,
  `fall_offsite_trigger` (Attrappe offsite.sh mit `OFFSITE_AUSLOESER=portal`, Trigger weg), `fall_offsite_hold`
  (frisch → 0, älter als 21600 s → 1), `fall_compose_env` (Updater-`environment` enthält `OFFSITE_HOLD_MAX`).
- [ ] **Step 2–4:** FAIL → implementieren → alle `docker/updater/tests/test_*.sh` grün.
- [ ] **Step 5:** Commit `feat(updater): Upload außer Haus anstoßen und spiegeln`.

### Task 5: Backend — Stand `offsite` und „Jetzt hochladen“

**Files:**
- Modify: `backend/app/services/sicherung.py`, `backend/app/api/routes/admin.py` (neben `/sicherung/jetzt`),
  `backend/app/services/audit.py` (`admin.offsite.triggered`)
- Test: `backend/tests/test_sicherung_status.py`

**Interfaces:**
- Consumes: Spiegel `offsite` aus Task 4.
- Produces: `OFFSITE_TRIGGER = "/update_status/offsite-trigger"`, `OFFSITE_HOLD_MAX_S = 21600`;
  `status()` liefert zusätzlich `"offsite": {"zustand": "nicht_eingerichtet"|"ok"|"warnung"|"fehler", "grund", "laeuft": bool,
  "modus": "anbieter"|"server"|null, "aufbewahrung_tage", "anbieter", "letzte_erfolgreiche", "letzter_lauf"}`
  (bei `updater_alt` der Sicherung: `nicht_eingerichtet` mit dem Grund der Sicherung).
  `POST /api/admin/sicherung/hochladen` → 202; 409 bei Trigger vorhanden, `laeuft`, `nicht_eingerichtet` (Text = `grund`);
  503 wie bei `/jetzt`; Audit.
- Regeln: `.offsite-laeuft` älter als `OFFSITE_HOLD_MAX_S` → `laeuft false`, `fehler`, „Upload abgebrochen“. Letzter Lauf
  `fehler` → `fehler`. Keine erfolgreiche Übertragung oder älter als 48 h → `warnung`. `nicht_eingerichtet` ist kein Fehler.

- [ ] **Step 1: Tests** — je Zustand über `status()`; `test_offsite_veraltetes_laeuft`; `test_offsite_ohne_zielangaben`
  (Schlüssel der Antwort sind genau die oben genannten); Route: 202 + Datei, zweiter Aufruf 409,
  `test_hochladen_ohne_skript_409` (Grund im detail), Nicht-Superadmin 403 (echter Aufruf mit Token ohne Superadmin).
- [ ] **Step 2–4:** FAIL → implementieren → PASS; `ruff check app/`; ganze Suite einmal.
- [ ] **Step 5:** Commit `feat(admin): Kopie außer Haus im Sicherungsstatus`.

### Task 6: Portal — Abschnitt „Kopie außer Haus“

**Files:**
- Modify: `frontend/src/lib/admin/SicherungKarte.svelte`, `frontend/src/lib/admin/sicherung.ts`
  (`sicherungHinweis` berücksichtigt `offsite` `fehler`/`warnung`), `frontend/src/lib/api/index.ts` (`sicherungApi.hochladen()`)
- Test: `frontend/e2e/sicherung-im-admin.spec.ts`

**Interfaces:**
- Consumes: `offsite` aus Task 5; Skizze im Spec.

- [ ] **Step 1: Tests** — `kopie außer Haus zeigt Schutzstufe anbieter` (Text wörtlich), `… server` (wörtlich),
  `nicht eingerichtet ist ein Hinweis, kein Reiter-Hinweis`, `Jetzt hochladen schickt POST und zeigt läuft` (Polling nach 202
  wie beim Backup), `409 zeigt den Grund`, `fehlgeschlagener Upload setzt system-hinweis`, `kein Bucket, Remote oder Link aufs Ziel`
  (Seite enthält keinen Wert aus `anbieter` außer dem Typ, kein `href` außer dem Wiki); `schlüsselhinweis immer sichtbar` (Text wie in der Skizze: Schlüssel und rclone.conf nur auf dem Server, getrennt aufbewahren — auch bei `nicht_eingerichtet`).
- [ ] **Step 2–4:** FAIL → implementieren → PASS; `npm run check`; `e2e/admin-am-telefon.spec.ts` weiter grün.
- [ ] **Step 5:** Commit `feat(admin): Kopie außer Haus in der Karte Sicherung`.

### Task 7: Doku

**Files:**
- Modify: `wiki/Installation-und-Setup.md` (unter „Backup und Wiederherstellung“: „Kopie außer Haus“ — Einrichten, Bucket mit
  Object Lock bei IONOS/Hetzner/Backblaze anlegen: Versionierung, Standard-Sperrfrist = Tage, Lifecycle zum Löschen; OneDrive per
  `rclone config`/`rclone authorize`; Schlüssel getrennt aufbewahren; **Wiederherstellen aus der Kopie** nur mit Passwort+Salt und
  neuem Zugang; Hinweis auf das Abhol-Modell für Anspruchsvolle), `CLAUDE.md` (Abschnitt „Sicherung“ ergänzen: Dateien, Regeln,
  Konstanten, Tests, „gegen echtes Ziel nur im Betrieb geprüft“), Spec-Status „umgesetzt“ samt Abweichungen.
- [ ] **Step 1:** schreiben, jede Aussage gegen den Code geprüft. **Step 2:** Commit `docs: Sicherung außer Haus`.
