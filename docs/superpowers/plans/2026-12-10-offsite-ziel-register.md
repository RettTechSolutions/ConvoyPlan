# Ziel-Register für die Kopie außer Haus — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 29 Ziele für die Kopie außer Haus aus einer Tabelle: 17 Voreinstellungen der bestehenden Arten (s3/webdav/sftp/onedrive) und 12 neue rclone-Backends über die neue Art `rclone_typ`, OAuth-Laufwerke per eingefügtem `rclone authorize`-Token, dazu ein Knopf „Skripte aktualisieren“.

**Architecture:** Das Backend hält das Register (`services/offsite_register.py`) und baut daraus Formular, Prüfung und Auftrag. Das Skript `offsite-einrichten.sh` hält die Positivliste der rclone-Optionen (Block `RC-REGISTER`) und schreibt die `rclone.conf`; ein Test vergleicht beide. Der Updater reicht neue Felder ungedeutet durch, spiegelt die Typen, die das Host-Skript kennt, und führt den Auftrag `skripte` aus.

**Tech Stack:** Python 3 / FastAPI / Pydantic (Backend), Bash 5 + busybox (Updater, Skripte), Svelte 5 / Playwright (Frontend), rclone.

**Spec:** `docs/superpowers/specs/2026-12-09-offsite-ziel-register-design.md`

## Global Constraints

- Bremsen unverändert für jedes Ziel: crypt, Probe vor dem Speichern, erneut anmelden (`X-Sicherung-Bestaetigung`), 24 h Wartezeit (`offsite_ziele.braucht_wartezeit` = `_ziel_braucht_wartezeit`), Pflichtmail an alle Superadmins **vor** dem Auftrag, 409 `updater_zu_alt` **vor** der Mail.
- Zugangsdaten nur schreibend: nie in Antwort, Log, Audit, Spiegel, `BACKUP_DIR`; Pydantic-Felder mit `repr=False`; Fehlermeldungen nennen Feldnamen, nie Werte.
- `OFFSITE_ART` bleibt die ausgeführte Art: `s3|webdav|sftp|onedrive|rclone|rclone_typ`. Der Registerschlüssel steht in `OFFSITE_VORLAGE`. Schlüssel nie umbenennen.
- Registerschlüssel: `^[a-z0-9_]{1,32}$`.
- Sperrliste (darf in **keiner** Positivliste stehen): `ssh`, `password_command`, `bearer_token_command`, `key_file`, `pubkey_file`, `known_hosts_file`, `service_account_file`, `ca_cert`, `client_cert`, `client_key`, `server_command`, `path_override`, `md5sum_command`, `sha1sum_command`, `env_auth`, `kerberos_ccache`, `auth_url`, `token_url`, `config_file`, `use_insecure_cipher`.
- Löschen durch den Anbieter (`anbieter`) nur bei Art `s3`; jede S3-Voreinstellung darf es wählen, die Löschprobe entscheidet.
- Updater: kein `jq`, kein Python; Auftragswerte base64, einzeilig. Skripte laufen auch unter busybox (`bash:5.2`).
- Das Host-Skript kommt vom letzten Release (`_release_ref`): neue Arten müssen mit fehlendem `offsite.typen` umgehen.
- Texte deutsch, Anrede „Sie“ wie in der bestehenden Karte; `install.ps1` bleibt unberührt.
- Commits enden mit den Trailern `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` und `Claude-Session: https://claude.ai/code/session_01WMuT9xncrNymR6ReAwtZeM`; keine Modellnamen, keine Geheimnisse.

## Review Focus

1. Eingefügte `rclone authorize`-Ausgabe mit Rahmentext, CRLF (Windows-Terminal), führenden Leerzeichen oder als neue base64-Form → wird angenommen (Task 4, `test_token_formen`).
2. OneDrive-Token schon abgelaufen (Graph 401) → 422 `token_abgelaufen` mit „Befehl erneut ausführen“, **keine** Mail (Task 5, `test_onedrive_token_abgelaufen_ohne_mail`).
3. Wert mit `=`, `&`, `+`, `/`, `"` (Azure-SAS, Service-Account-JSON) kommt bytegleich in `rclone.conf` an (Task 1, Fall `sas_sonderzeichen`; Task 2, Durchreichen).
4. Alter Updater/altes Skript ohne `offsite.typen`: Voreinstellungen angeboten, `rclone_typ` ausgegraut, POST mit `rclone_typ` → 409 vor der Mail (Task 5, `test_rclone_typ_ohne_typen_409_vor_mail`).
5. Zugang eines `rclone_typ`-Ziels ändern, nur ein Feld neu → übrige Optionen und crypt bleiben (Task 1, Fall `aendern_teilweise`).

---

### Task 1: Positivliste und Art `rclone_typ` im Skript

**Files:**
- Modify: `scripts/offsite-einrichten.sh`, `scripts/offsite.sh` (`_art_gueltig`: `rclone_typ` zulassen; sonst nichts)
- Test: `scripts/tests/test_offsite_einrichten.sh`, `scripts/tests/test_offsite.sh` (ein Fall: Ziel mit `OFFSITE_ART=rclone_typ` wird hochgeladen)

**Interfaces:**
- Produces: Block im Skript, zeilengenau zwischen `# RC-REGISTER-ANFANG` und `# RC-REGISTER-ENDE`, je Zeile ein Kommentar-freier Eintrag in einer Heredoc-Variable `_RC_REGISTER`, Felder durch `|` getrennt:
  - Option: `typ|backend|option|muster|verschleiern(0/1)|pflicht(0/1)` — `muster` ist ein Bash-ERE ohne `|` (Alternativen über Zeichenklassen oder mehrere erlaubte Werte als eigener Mustername, siehe unten).
  - Feste Option: `typ|backend|option|=wert|0|0`.
  - Basis: `typ|backend|@basis|muster|0|1` — das Muster für `OFFSITE_RC_BASIS`.
  Damit `|` im Muster nie nötig ist, gibt es benannte Muster: `muster` ist entweder ein ERE oder `@name` aus `_RC_MUSTER` (assoziatives Array im Skript: `@bool` = `^(true|false)$`, `@token` = JSON-Objekt einzeilig `^\{.*\}$` ohne Steuerzeichen, `@json` dasselbe, `@pcloud_host` = `^(api|eapi)\.pcloud\.com$`, `@drive_type` = `^(personal|business|documentLibrary)$`, `@host`, `@port`, `@druckbar` = `^[ -~]{1,512}$`, `@url_https`).
- Produces: `offsite-einrichten.sh --typen` gibt die Registerschlüssel (`typ`) sortiert, eine Zeile je Schlüssel, aus und endet mit 0 — ohne Docker, ohne Konfiguration.
- Produces: Umgebung beim Einrichten mit `--art rclone_typ`: `OFFSITE_RC_TYP` (Schlüssel), `OFFSITE_RC_OPTIONEN` (base64 von Zeilen `option=<base64(wert)>`), `OFFSITE_RC_BASIS` (Ordner am Ziel, z. B. `bucket/convoyplan`), `OFFSITE_VORLAGE` (optional, `^[a-z0-9_]{1,32}$`, wird in `ziel.env` geschrieben, auch bei den alten Arten).
- Register-Inhalt (typ → backend → Optionen; `*` = verschleiert, `!` = Pflicht, `=` = fest):
  - `b2` → `b2`: `account!`, `key!`, `hard_delete=false`; Basis `bucket[/ordner]`
  - `gcs` → `gcs`: `service_account_credentials!` (`@json`), `bucket_policy_only` (`@bool`); Basis `bucket[/ordner]`
  - `azureblob_key` → `azureblob`: `account!`, `key!`; Basis `container[/ordner]`
  - `azureblob_sas` → `azureblob`: `sas_url!` (`@url_https`); Basis `container[/ordner]`
  - `gdrive` → `drive`: `token!` (`@token`), `client_id`, `client_secret`, `scope=drive`; Basis Ordner
  - `dropbox` → `dropbox`: `token!`, `client_id`, `client_secret`; Basis Ordner
  - `onedrive_token` → `onedrive`: `token!`, `drive_id!`, `drive_type!` (`@drive_type`); Basis Ordner
  - `box` → `box`: `token!`; Basis Ordner
  - `pcloud` → `pcloud`: `token!`, `hostname!` (`@pcloud_host`); Basis Ordner
  - `mega` → `mega`: `user!`, `pass!*`; Basis Ordner
  - `smb` → `smb`: `host!`, `port`, `user!`, `pass!*`, `domain`; Basis `freigabe[/ordner]`
  - `ftp` → `ftp`: `host!`, `port`, `user!`, `pass!*`, `tls` (`@bool`), `explicit_tls` (`@bool`); Basis Ordner
  Basis-Muster für alle: `^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$`, ohne `.`/`..`-Segmente.

- [ ] **Step 1: Failing tests** in `test_offsite_einrichten.sh` (rclone-Attrappe wie bestehend), Fälle:
  - `typen`: `--typen` listet genau die 12 Schlüssel oben.
  - je Typ ein Anlegen mit `--yes --art rclone_typ --ziel t1`: `rclone.conf` enthält `[convoyplan-ziel]` mit `type = <backend>`, genau die übergebenen und festen Optionen, verschleierte Werte ≠ Klartext (Attrappe für `rclone obscure`), crypt-Remote auf `convoyplan-ziel:<basis>/sicherungen`; `ziel.env` enthält `OFFSITE_ART=rclone_typ` und `OFFSITE_VORLAGE=<typ>`.
  - `sas_sonderzeichen`: `sas_url` `https://k.blob.core.windows.net/c?sv=2022-11-02&ss=b&sig=a%2Bb%3D` kommt bytegleich an.
  - Abgelehnt mit Code `eingabe` und ohne Wert im Protokoll: unbekannte Option (`ssh=…`), Option aus der Sperrliste, Wert mit Zeilenumbruch/CR/NUL nach dem Dekodieren, Wert gegen Muster, fehlende Pflichtoption, unbekannter Typ, Basis mit `..`, Option eines anderen Typs (`account` bei `gdrive`).
  - `aendern_teilweise`: bestehendes `rclone_typ`-Ziel (smb), Änderung nur `pass` → `host`, `user`, `domain` und crypt bleiben wie in der alten `rclone.conf`; Typwechsel (`OFFSITE_RC_TYP` ≠ bisheriger) → `eingabe`.
  - `--art rclone_typ` + `--loeschen anbieter` → Fehler wie bei den übrigen Nicht-S3-Arten.
- [ ] **Step 2:** `bash scripts/tests/test_offsite_einrichten.sh` → neue Fälle FAIL.
- [ ] **Step 3: Implementieren** in `offsite-einrichten.sh`: `_art_gueltig` um `rclone_typ`; `_rc_register_zeilen TYP`, `_rc_wert_pruefen MUSTER WERT`, `_rc_abschnitt` (baut `ZIEL_TYP`, `ZIEL_BASIS`, `ZIEL_ABSCHNITT` aus Register + Umgebung; Verschleiern über `_obscure`, also stdin), beim Ändern Übernahme fehlender Optionen aus der bisherigen `rclone.conf` nur für Optionen dieses Typs (`_konf_wert` vorhanden); `--typen` in `_optionen_lesen`; `OFFSITE_VORLAGE` in `ziel.env` für jede Art. Hilfe-Text (`_hilfe`) und `--art`-Liste ergänzen.
- [ ] **Step 4:** Test grün; zusätzlich `bash scripts/tests/test_offsite.sh` und `bash scripts/tests/test_offsite_busybox.sh` grün; `shellcheck` wie in der CI.
- [ ] **Step 5: Commit** `feat(offsite): Art rclone_typ mit Positivliste im Einrichtungsskript`

### Task 2: Updater reicht `rclone_typ` durch und spiegelt Typen und Vorlage

**Files:**
- Modify: `docker/updater/sicherung.sh`
- Test: `docker/updater/tests/test_sicherung.sh`, `docker/updater/tests/test_sicherung_busybox.sh`

**Interfaces:**
- Consumes: Block `RC-REGISTER` aus Task 1 (nur lesen per `sed`, das Host-Skript wird im Updater **nie ausgeführt**).
- Produces: `_ZIEL_ARTEN="s3 rclone webdav sftp onedrive rclone_typ"`; `_ZIEL_FELDER_ZUGANG` um `rc_optionen rc_basis`; `_ZIEL_FELDER_ANLEGEN`/`_AENDERN` um `rc_typ vorlage` (Variablen `OFFSITE_RC_TYP`, `OFFSITE_RC_OPTIONEN`, `OFFSITE_RC_BASIS`, `OFFSITE_VORLAGE` über die bestehende Regel `OFFSITE_${feld^^}`); `rc_typ`, `vorlage` nicht geheim, `rc_optionen`, `rc_basis` geheim.
- Produces: `_offsite_typen` → Schlüssel aus `${CONVOYPLAN_DIR}/scripts/offsite-einrichten.sh` (Spalte 1 der Zeilen zwischen den Markern, eindeutig, `^[a-z0-9_]{1,32}$`). Spiegel: `offsite.typen` als JSON-Liste, `null`, wenn Skript fehlt oder keinen Block hat. Je Ziel zusätzlich `"vorlage"` aus `OFFSITE_VORLAGE` (gültig nach Muster, sonst `null`).
- Regeln: Auftrag mit `ziel_art=rclone_typ` verlangt `rc_typ` aus `_offsite_typen`, sonst Ergebnis `code: eingabe`; `ziel_aendern` mit `rc_typ` ≠ `OFFSITE_RC_TYP`-Bestand → `eingabe` (der Bestand steht als `OFFSITE_RC_TYP` in `ziel.env` — Task 1 schreibt ihn mit); `vorlage` ungültig → `eingabe`.

- [ ] **Step 1: Failing tests**: Durchreichen (die Env-Datei des Einrichten-Containers enthält `OFFSITE_RC_OPTIONEN` unverändert, Wert mit `=`/`+`/`/`), Protokoll ohne Werte, `rc_typ` unbekannt → `eingabe`, Typwechsel → `eingabe`, Spiegel `typen` (mit Block, ohne Block = `null`, ohne Skript = `null`), Spiegel `vorlage`, `anbieter` bei `rclone_typ` → `eingabe`. Dieselben Kernfälle in der busybox-Suite.
- [ ] **Step 2:** Suiten → FAIL.
- [ ] **Step 3:** Implementieren wie oben; `ziel.env` schreibt `OFFSITE_RC_TYP` mit (Feld `rc_typ`).
- [ ] **Step 4:** `bash docker/updater/tests/test_sicherung.sh` und `…_busybox.sh` (lokal mit `TEST_CA_BUNDLE`) grün.
- [ ] **Step 5: Commit** `feat(updater): rclone_typ durchreichen, Typen und Vorlage spiegeln`

### Task 3: Updater-Auftrag `skripte`

**Files:**
- Modify: `docker/updater/sicherung.sh` (Download aus `_auftrag_einbinden` in `_skripte_laden DIR` herauslösen; neuer `_auftrag_skripte`; `AUFTRAEGE_ARTEN` um `skripte`)
- Test: `docker/updater/tests/test_sicherung.sh`, `…_busybox.sh`

**Interfaces:**
- Produces: `_skripte_laden DIR` → 0 und alle vier Dateien aus `_einbinden_skripte` in DIR, sonst ≠ 0 und DIR leer geräumt (alle oder keines; Prüfungen wie heute: nicht leer, `#!`).
- Produces: Auftrag `skripte` ohne Felder. Ergebnis-Codes: `ok`, `nicht_moeglich` (Quellbau-Variante/`moeglich` false oder Stack beschäftigt, `_einbinden_stack_grund`), `download`, `schreiben`, `intern`, `verfallen` (bestehende Verfallsregel). Geschrieben über `_sich_helfer` nach `<inst>/scripts/`, je Datei Rechte und Eigentümer der vorhandenen Datei übernehmen (fehlt sie: 755, root), atomar je Datei (`.neu` + `mv`). Das Einbinden nutzt `_skripte_laden` weiter, Verhalten unverändert.

- [ ] **Step 1: Failing tests**: Erfolg (alle vier ersetzt, Rechte bleiben, z. B. 750 bleibt 750), ein Download scheitert → keine Datei geändert, Code `download`; Stack beschäftigt → `nicht_moeglich`, nichts geladen; `auftraege` im Spiegel enthält `skripte`; Einbinden-Tests unverändert grün.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** Suiten grün.
- [ ] **Step 5: Commit** `feat(updater): Auftrag skripte lädt die Host-Skripte vom Release`

### Task 4: Register und Token-Leser im Backend

**Files:**
- Create: `backend/app/services/offsite_register.py`, `backend/app/services/offsite_token.py`
- Modify: `backend/app/services/offsite_ziele.py` (`ziel_host`, `ART_NAMEN` → aus dem Register)
- Test: `backend/tests/test_offsite_register.py`

**Interfaces:**
- Produces in `offsite_register.py`:
  - `@dataclass(frozen=True) class Feld`: `schluessel: str` (bei `rclone_typ` = rclone-Option, bei alten Arten = Feld des bestehenden Schemas, z. B. `endpoint`), `label: str`, `typ: Literal["text","passwort","zahl","schalter","auswahl","textfeld","token","pem"]`, `pflicht: bool`, `geheim: bool`, `verschleiern: bool`, `muster: str` (Python-Regex, `fullmatch`), `vorgabe: str = ""`, `hilfe: str = ""`, `optionen: tuple[str, ...] = ()`, `beispiel: str` (gültiger Wert für Tests).
  - `@dataclass(frozen=True) class Vorlage`: `schluessel`, `name`, `gruppe: Literal["objekt","laufwerk","eigen","protokoll"]`, `beliebt: bool`, `weg: Literal["s3","webdav","sftp","onedrive","rclone_typ"]`, `rc_backend: str | None`, `felder: tuple[Feld, ...]`, `basis: Feld | None` (nur `rclone_typ`), `rechner_feld: str | None`, `rechner_fest: str | None`, `befehl: str | None` (z. B. `rclone authorize "drive"`), `beschreibung: str`, `hilfe: str`.
  - `VORLAGEN: dict[str, Vorlage]` mit den 29 Einträgen aus der Spec (alte Arten: Felder = heutiges Schema mit Vorgaben je Anbieter; Hetzner Storage Box: `port` 23; Nextcloud/ownCloud: `vendor` fest). Schlüssel: `s3`, `cloudflare_r2`, `backblaze_b2_s3`, `wasabi`, `digitalocean_spaces`, `idrive_e2`, `scaleway`, `storj`, `minio`, `hetzner_os`, `ionos_s3`, `nextcloud`, `owncloud`, `webdav`, `hetzner_storagebox`, `sftp`, `onedrive`, und die 12 aus Task 1.
  - `vorlage(schluessel: str) -> Vorlage | None`; `fuer_api(typen: list[str] | None, auftraege: list[str], onedrive_verfuegbar: bool) -> list[dict]` — ohne `muster`/`beispiel`, je Eintrag `angeboten: bool` und `grund: str | None` (Regel: alte Wege angeboten, wenn `ziel_anlegen` in `auftraege`; `rclone_typ`, wenn zusätzlich Schlüssel in `typen`; `onedrive` nur mit `onedrive_verfuegbar`, sonst gar nicht gelistet).
  - `rc_felder_pruefen(v: Vorlage, felder: dict[str, str], basis: str | None, *, aendern: bool) -> dict[str, str]` → bereinigte Werte (JSON-Felder kompakt, `token` über `offsite_token.lesen`); `ValueError` mit Feldnamen, nie mit Wert. Unbekannte Felder → Fehler. Beim Ändern sind Pflichtfelder optional, `basis` ebenso.
  - `rc_optionen_kodieren(werte: dict[str, str]) -> str` → base64 der Zeilen `option=<base64(wert)>`, sortiert.
  - `SPERRLISTE: frozenset[str]` (aus Global Constraints).
- Produces in `offsite_token.py`: `lesen(text: str) -> TokenAuszug` mit `TokenAuszug(token: str, extra: dict[str, str])`; nimmt (a) das JSON-Objekt aus der Ausgabe zwischen beliebigem Rahmentext, (b) die base64-Form neuerer rclone-Fassungen (dekodiert ein JSON mit Schlüssel `token` als String, übrige String-Schlüssel wie `drive_id`, `drive_type` landen in `extra`). Verlangt `access_token`, `token_type`, `refresh_token`, `expiry`; gibt das Token kompakt mit **nur** diesen vier Schlüsseln zurück. `ValueError("token")` sonst.
- `offsite_ziele.ziel_host(art, zugang, vorlage: Vorlage | None = None)`: mit Vorlage `rechner_fest` oder Hostname aus `rechner_feld`; ohne wie heute. `ART_NAMEN` bleibt für die Mail und wird um `rclone_typ: "rclone"` ergänzt; die Mail nimmt bevorzugt `vorlage.name`.

- [ ] **Step 1: Failing tests** `test_offsite_register.py`:
  - `test_anzahl_und_schluessel`: 29 Schlüssel, alle `^[a-z0-9_]{1,32}$`, Gruppen gültig.
  - `test_positivliste_wie_im_skript`: parst den Block `RC-REGISTER` aus `scripts/offsite-einrichten.sh` (Pfad über Repo-Wurzel) und verlangt je `rclone_typ`-Vorlage: gleiche Optionsmenge, gleiches `verschleiern`, gleiches `pflicht`, `rc_backend` = Backend-Spalte; `beispiel` jedes Feldes passt auf das Skript-Muster (Bash-ERE in Python mit `re.fullmatch` geprüft; benannte Muster aus `_RC_MUSTER` mitgeparst).
  - `test_sperrliste`: keine Option der Sperrliste in Register oder Skript.
  - `test_token_formen`: JSON mit Rahmentext, mit CRLF, mit führenden Leerzeichen, base64-Form mit `drive_id` → gleicher kompakter Token, `extra` gefüllt; fehlendes `refresh_token` → `ValueError`; zusätzliche Schlüssel im Token werden entfernt.
  - `test_rc_felder_pruefen`: Muster, Pflicht, unbekanntes Feld, Zeilenumbruch → Fehler ohne Wert in der Meldung; Service-Account-JSON mehrzeilig → einzeilig.
  - `test_kodieren_rundlauf`: Werte mit `=`, `&`, `"`, `+/` überstehen `rc_optionen_kodieren` + Dekodieren bytegleich.
  - `test_fuer_api_angeboten`: `typen=None` → alte Wege angeboten, `rclone_typ` nicht (mit `grund`); `typen` ohne `box` → nur `box` nicht angeboten; ohne `ziel_anlegen` → nichts angeboten; `onedrive` fehlt ohne Client-ID; keine Antwort enthält `muster` oder `beispiel`.
  - `test_ziel_host_aus_vorlage`: Wasabi → Hostname des Endpunkts, `gdrive` → „Google Drive“, `smb` → Host.
- [ ] **Step 2:** `cd backend && pytest tests/test_offsite_register.py -v` → FAIL.
- [ ] **Step 3:** Implementieren.
- [ ] **Step 4:** Test grün, `ruff check app/` sauber.
- [ ] **Step 5: Commit** `feat(sicherung): Register der Ziele und Token-Leser`

### Task 5: API für Vorlagen, `rclone_typ` und Skripte

**Files:**
- Modify: `backend/app/schemas/sicherung.py`, `backend/app/api/routes/sicherung_verwaltung.py`, `backend/app/services/sicherung.py`, `backend/app/services/onedrive.py`, `backend/app/services/audit.py`, `backend/app/services/sicherung_auftrag.py` (`ARTEN` um `skripte`)
- Test: `backend/tests/test_offsite_ziele_api.py`, `backend/tests/test_sicherung_auftraege.py`, `backend/tests/test_sicherung_status.py`

**Interfaces:**
- Consumes: Task 4 (`offsite_register.*`, `offsite_token.lesen`).
- Schema: `ZielAnlegen.art: Literal["s3","webdav","sftp","onedrive","rclone_typ"]`, neu `vorlage: str | None` (Muster `^[a-z0-9_]{1,32}$`); `RcloneTypZugang(extra="forbid")`: `felder: dict[str, str]` (je Wert `max_length=16384`, `repr=False`), `basis: str | None`. `_ZielZugang` um `rclone_typ: RcloneTypZugang | None`, `ZUGANG_ARTEN` ergänzt. Regel: `vorlage` muss existieren und `weg == art` haben; fehlt sie, gilt die gleichnamige Vorlage (`s3` usw.); bei `rclone_typ` Pflicht.
- Routen:
  - `GET /api/admin/sicherung/offsite/arten` (Superadmin) → `{"gruppen": [...], "vorlagen": offsite_register.fuer_api(...)}` aus dem Spiegel (`offsite.typen`, `auftraege`).
  - `ziel_anlegen`/`ziel_aendern`: bei `rclone_typ` vor der Mail `rc_typ` in `offsite.typen` prüfen, sonst 409 `updater_zu_alt`; Felder über `rc_felder_pruefen`; Auftragsfelder `rc_typ`, `rc_optionen`, `rc_basis`, `vorlage`. Bei `onedrive_token`: fehlen `drive_id`/`drive_type` in `extra`, `await onedrive.laufwerk(access_token)`; Graph 401 → 422 `{"grund": "token_abgelaufen", "meldung": "Das Token ist abgelaufen — bitte den Befehl erneut ausführen und die neue Ausgabe einfügen."}`, ohne Mail. `ziel_aendern` mit `rclone_typ`: `vorlage` aus dem Bestand (Spiegel `vorlage`), andere → 422.
  - `POST /api/admin/sicherung/skripte` (`require_bestaetigung`, 202 `{"auftrag": id}`): 409 `updater_zu_alt` ohne `skripte` in `auftraege`, 409 bei `stack_beschaeftigt_grund`, 409, wenn `einbinden.moeglich` false; Audit `SICHERUNG_SKRIPTE_AKTUALISIERT = "admin.sicherung.skripte_aktualisiert"`.
- `onedrive.laufwerk(access_token: str) -> tuple[str, str]` (aus dem bestehenden Code von `pruefen` herausgelöst; wirft `LaufwerkFehler` mit `abgelaufen: bool`).
- Status (`services/sicherung.py`): `ZIEL_ARTEN` um `rclone_typ`; je Ziel `vorlage` (Positivliste, Muster), `offsite.typen` (Liste gültiger Schlüssel oder `None`); neuer Block `skripte: {"angeboten": bool, "fehlende_typen": list[str], "veraltet": bool}` — `fehlende_typen` = `rclone_typ`-Vorlagen ohne Eintrag in `typen`, `veraltet` = `einbinden.skripte_veraltet`, `angeboten` = (`veraltet` oder `fehlende_typen`) und `skripte` in `auftraege` und `einbinden.moeglich`.

- [ ] **Step 1: Failing tests**:
  - `test_arten_liste` (Spiegel mit/ohne `typen`), keine Muster in der Antwort.
  - `test_rclone_typ_anlegen_auftrag`: b2 → Auftrag hat `ziel_art=rclone_typ`, `rc_typ=b2`, `vorlage=b2`, `rc_optionen` dekodiert = Eingabe; Antwort und Audit ohne Werte; Mail nennt „Backblaze B2“ und keinen Bucket.
  - `test_rclone_typ_ohne_typen_409_vor_mail` (SMTP-Attrappe zählt null Mails).
  - `test_vorlage_passt_nicht_zur_art` (422), `test_wasabi_als_s3` (Auftrag `ziel_art=s3`, `vorlage=wasabi`), `test_anbieter_nur_s3` (rclone_typ + anbieter → 422).
  - `test_gdrive_token_einfuegen` (Rahmentext), `test_onedrive_token_laufwerk` (Graph gestellt), `test_onedrive_token_abgelaufen_ohne_mail`.
  - `test_aendern_rclone_typ_teilweise` (nur `pass` → Auftrag mit nur `pass` in `rc_optionen`, wartet 24 h, Mail).
  - In `test_sicherung_auftraege.py`: `test_skripte_aktualisieren` (Bestätigung nötig, 202, Audit), `…_409_alt`, `…_409_beschaeftigt`.
  - In `test_sicherung_status.py`: `skripte`-Block, `vorlage`, `typen` unplausibel → `None`.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** `pytest tests/ -q` grün (ganze Suite), `ruff check app/`.
- [ ] **Step 5: Commit** `feat(sicherung): Vorlagen, rclone_typ und Skripte-Auftrag in der API`

### Task 6: Assistent aus dem Register

**Files:**
- Modify: `frontend/src/lib/admin/OffsiteZielAssistent.svelte`, `frontend/src/lib/admin/sicherung.ts` (`ZIEL_ARTEN`, `AssistentArt` entfallen; Typen `Vorlage`, `VorlageFeld`, `ArtenAntwort`; Body-Bau `zielBody(v: Vorlage, werte, basis)`), `frontend/src/lib/admin/OffsiteZiele.svelte` (Anzeigename über `vorlage`; Zugang ändern für `rclone_typ` mit den Feldern der Vorlage, Geheimes leer = behalten)
- Test: `frontend/e2e/offsite-ziel-anlegen.spec.ts`, `frontend/e2e/offsite-ziele.spec.ts`, `frontend/e2e/offsite-onedrive.spec.ts` (Gerätecode-Kachel weiter nur mit `onedrive_verfuegbar`)

**Interfaces:**
- Consumes: `GET …/offsite/arten` (Task 5).
- Schritt „Art“: Gruppen in fester Reihenfolge `objekt`, `laufwerk`, `eigen`, `protokoll` (Überschriften „Objektspeicher (S3 & Co.)“, „Cloud-Laufwerke“, „Eigener Server & NAS“, „Server-Protokolle“), darin `beliebt` zuerst, Suchfeld (Name und Beschreibung, ohne Groß/Klein), Kachel `data-testid="art-<schluessel>"`; nicht angeboten: `disabled` mit `grund` (Standard „Kommt mit dem nächsten Update — „Skripte aktualisieren“ in der Karte.“).
- Feldtyp `token`: zeigt `befehl` mit Kopieren-Knopf und Hinweis auf rclone (Link `https://rclone.org/downloads/`), Textfeld nimmt die Ausgabe; Hinweis zur Drosselung bei `gdrive`.
- Body: alte Wege wie heute plus `vorlage`; `rclone_typ`: `{art: "rclone_typ", vorlage, rclone_typ: {felder, basis}}`, leere optionale Felder weglassen.
- Fehlergrund `token_abgelaufen` → bleibt im Schritt „Daten“, Meldung am Token-Feld.

- [ ] **Step 1: Failing tests**: Kacheln aus gestellter `/arten`-Antwort in Gruppenreihenfolge; Suche „wasabi“ zeigt nur Wasabi; ausgegraute Kachel nicht wählbar, zeigt Grund; Wasabi schickt `{art:'s3', vorlage:'wasabi', s3:{endpoint:'s3.eu-central-1.wasabisys.com', …}}`; Dropbox mit Token schickt genau `felder.token` und keine leeren Felder; `token_abgelaufen` bleibt im Schritt; abgefangener Aufruf enthält kein Feld außerhalb der Vorlage; Zielliste zeigt „Backblaze B2“ für `vorlage: 'b2'`, für unbekannte Vorlage den Schlüssel.
- [ ] **Step 2:** `cd frontend && npx playwright test e2e/offsite-ziel-anlegen.spec.ts` → FAIL. **Step 3:** Implementieren. **Step 4:** die drei Specs grün, `npm run check` 0 Fehler.
- [ ] **Step 5: Commit** `feat(portal): Assistent für Ziele aus dem Register`

### Task 7: Knopf „Skripte aktualisieren“

**Files:**
- Modify: `frontend/src/lib/admin/SicherungKarte.svelte`, `frontend/src/lib/admin/sicherung.ts` (Typ `skripte` im Stand)
- Create: `frontend/e2e/sicherung-skripte.spec.ts`

**Interfaces:**
- Consumes: Status `skripte` und `POST …/skripte` (Task 5), `ErneutAnmelden` wie bei den anderen bestätigten Aktionen, `auftragAbwarten`.
- Verhalten: sichtbar nur bei `skripte.angeboten`; Text nennt die fehlenden Ziele mit Namen (aus `/arten`) bzw. „Die Sicherungsskripte auf dem Server sind veraltet.“; Knopf `data-testid="skripte-aktualisieren"`; nach 202 gesperrt, fragt alle 3 s, höchstens 120 s, bis `skripte.angeboten` false oder das Ergebnis `ok: false` ist (dann Meldung zum `code`); 409 → neu laden und Meldung.

- [ ] **Step 1: Failing tests**: Knopf fehlt ohne `angeboten`; mit fehlenden Typen nennt der Text „Google Drive“; Klick ohne Bestätigung → Anmeldedialog, danach Aufruf mit Header; Knopf gesperrt bis der gestellte Status umschlägt; Ergebnis `download` zeigt Meldung.
- [ ] **Step 2:** FAIL. **Step 3:** Implementieren. **Step 4:** Spec grün, `npm run check`.
- [ ] **Step 5: Commit** `feat(portal): Skripte auf dem Server per Knopf aktualisieren`

### Task 8: Doku

**Files:**
- Modify: `CLAUDE.md` (Abschnitt Sicherung: Register, `RC-REGISTER` im Skript, `test_offsite_register.py`, Sperrliste, `OFFSITE_VORLAGE`, Auftrag `skripte`, Audit), `wiki/Installation-und-Setup.md` („Kopie außer Haus“: Tabelle der 29 Einträge, `rclone authorize`, Skripte aktualisieren, `--art rclone_typ` mit `OFFSITE_RC_*`), `CHANGELOG.md`, `docs/onedrive-entra-app.md` (Hinweis: ohne App geht OneDrive per Token)

- [ ] **Step 1:** Schreiben; jede genannte Datei, Funktion und Testdatei existiert (`grep`).
- [ ] **Step 2: Commit** `docs: Ziel-Register der Kopie außer Haus`
