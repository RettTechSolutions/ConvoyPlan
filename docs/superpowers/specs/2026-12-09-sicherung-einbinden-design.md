# Sicherung nachträglich einbinden (Bestandsinstallationen)

## Warum

Installationen von vor dem Portal-Backup zeigen in Admin → System → Sicherung „nicht eingebunden“: In der `.env`
fehlen `SICHERUNG_INSTALLATION`/`SICHERUNG_ZIEL`, oft liegt auf dem Host ein `backup.sh` ohne Statusprotokoll.
Heute hilft nur der Installer per SSH. Ziel: Der Superadmin bindet die Sicherung mit einem Klick ein; wer lieber
selbst auf den Server geht, bekommt den fertigen Befehl.

## Entschieden

- **B: Knopf „Einbinden“** in der Karte, nur bei `nicht_eingebunden` und nur, wenn der Updater es kann.
- **C: Installer-Befehl** in der Karte, zum Kopieren, immer bei `nicht_eingebunden`.
- Nicht A (automatisch beim Start): Der Updater schreibt auf den Host, nur auf ausdrücklichen Wunsch.

## Ablauf

1. **Updater ermittelt vorab** (`sicherung.sh`, im Spiegel `einbinden`): Installation = Verzeichnis von
   `STACK_FILE_PATH`; Ziel = `BACKUP_DIR` aus `/etc/systemd/system/convoyplan-backup.service` (Hilfscontainer,
   nur diese Datei, nur lesend), sonst `<inst>/backups`, wenn es existiert; sonst nicht möglich (Grund). Dieselben
   Regeln wie der Installer (`[A-Za-z0-9._/@+-]`, absolut, Ziel ≠ Installation). Gemeldet: `moeglich`, `grund`,
   `installation`, `ziel`, `veraltete_skripte` (`backup.sh` ohne Statusprotokoll), `befehl`.
   Ermittelt einmal je Updater-Start, nicht je Runde.
2. **Portal** zeigt Ziel und Installation vor dem Klick („Folgende Pfade werden in die `.env` eingetragen …“),
   Bestätigung im Dialog. `POST /api/admin/sicherung/einbinden` (Superadmin, 202, 409 wenn nicht möglich oder
   schon eingebunden, 503 ohne Updater; Audit `admin.sicherung.eingebunden`) legt `/update_status/einbinden-trigger`.
   Der Client schickt **keine Pfade** — der Updater rechnet sie selbst noch einmal aus.
3. **Updater führt aus**: Skripte `backup.sh`, `offsite.sh`, `offsite-einrichten.sh`, `restore.sh` vom Release-Ref
   (dieselbe Ref-Wahl wie `_update_stack_file`) nach `<inst>/scripts/`, ausführbar, nur wenn geladen und nicht leer;
   dann `.env`: beide Pfade, `BACKUP_RETENTION_DAYS=14` falls fehlt (vorhandene Zeilen bleiben, Rechte bleiben,
   `cat >` wie `env-kanal.sh`); Ergebnis nach `/update_status/einbinden.json`; dann beide Variablen exportieren
   und `_spawn_restart_helper` — der neue Updater hat die Mounts. Kein Deploy, wartet nicht auf Anwesenheit,
   aber nicht während Backup/Upload/Regionswechsel/Update (Trigger bleibt liegen).
4. **Karte** fragt nach dem 202 wie bei „Jetzt sichern“ nach, bis der Zustand nicht mehr `nicht_eingebunden`
   ist oder `einbinden.json` einen Fehler meldet (höchstens 120 s, der Neustart dauert).

## Installer-Befehl (C)

`curl -sSL https://convoyplan.de/install.sh | bash -s -- --update --yes --dir <installation>` — `<installation>`
aus dem Spiegel, sonst Platzhalter. Ein Satz dazu: richtet auch die systemd-Unit neu ein (`SuccessExitStatus=75`),
was der Knopf nicht kann.

## Nicht im Umfang

- systemd-Unit/Timer anfassen (bleibt Installer). Ohne Timer gibt es kein Ziel aus der Unit; mit `<inst>/backups`
  wird eingebunden, der Zeitplan fehlt trotzdem — Karte sagt „kein Zeitplan, Installer ausführen“ nur, wenn
  der Updater keine Unit fand.
- Windows (`install.ps1` hat keinen Backup-Timer).

## Tests

`docker/updater/tests/test_sicherung.sh` (Ermitteln aus Unit/Verzeichnis/ungültig, Trigger schreibt `.env` mit
erhaltenen Zeilen, Skripte nur bei Erfolg, Restart-Helper mit Variablen, Trigger während Backup bleibt liegen),
`backend/tests/test_sicherung_status.py` + API-Test (Rechte, 409/503, Audit, keine Pfade aus dem Körper),
`frontend/e2e/sicherung-im-admin.spec.ts` (Knopf nur bei möglich, Bestätigung zeigt Pfade, Befehl kopierbar).
Doku: CLAUDE.md (Sicherung), Wiki „Backup und Wiederherstellung“, CHANGELOG.
