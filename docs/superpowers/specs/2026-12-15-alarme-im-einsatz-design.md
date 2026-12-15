# Alarme im Einsatz: Fahrer-Link, Protokoll, Signal je Gerät

Stand 2026-12-15. Kurze Design-Notiz (kleine Änderung, nur Frontend).

## Wozu

Ein Technischer Halt oder Ausfall (`alert`) darf im Verband nicht untergehen. Heute:

- **Fahrer-Link im Browser** wertet `alert` gar nicht aus — kein Ton, kein Banner, kein
  Protokoll. Der Server schickt den Frame trotzdem an jede Verbindung (`tracking_manager.broadcast`),
  und `alarm_quittieren` nimmt er vom Fahrer-Link schon an (`track._alarm_quittieren`, so quittiert
  die Begleit-App).
- **Tracking-Ansicht** hat Protokoll, Ton und Vibration, aber das Protokoll lebt nur im Speicher
  (nach Neuladen leer, Alarme aus einem Funkloch fehlen), es gibt keine Systembenachrichtigung, und
  der Ton hängt daran, dass vorher zufällig jemand auf die Seite getippt hat (Autoplay-Sperre).

## Ziele

1. Fahrer-Link (beide Link-Arten) bekommt Alarme wie die Tracking-Ansicht: Banner, Ton, Vibration,
   Systembenachrichtigung, Protokoll. Quittieren nur mit `scope: driver` (Lese-Links sind read-only,
   der Server lehnt dort ab).
2. **Alarme einschalten**: ein ausdrücklicher Klick, der Audio entsperrt und die
   Benachrichtigungserlaubnis erfragt. Hinweis bleibt sichtbar, solange nicht eingeschaltet.
3. **Protokoll übersteht Neuladen und Funkloch**: beim Laden und nach jedem Neuverbinden aus dem
   Fahrzeugzustand vorbelegen (Fahrzeug mit Alarmstatus und `alarm_ts`/`status_changed_at`,
   Quittung aus `alarm_quittiert_*`), ohne Doppelte zu einem schon bekannten Alarm (Fahrzeug + `ts`).
   Vorbelegte Alarme lösen **kein** Signal aus — sie sind keine Neuigkeit.
4. **Signal je Gerät einstellbar** (`localStorage`), je Alarmart (Technischer Halt, Ausfall):
   `ton` (Ton + Vibration + Benachrichtigung), `vibration` (Vibration + Benachrichtigung), `aus`
   (nur Banner und Protokoll). Vorgabe: beide `ton`.
5. Eigener Alarm (Fahrzeug, das dieses Gerät belegt) signalisiert nicht.

## Nicht-Ziele

- Kein Web-Push über einen Server (VAPID, Zustellung über Google/Apple): bei Selbsthostern ohne
  Internet nicht verlässlich. Benachrichtigt wird nur, solange die Seite offen ist.
- Keine Backend-Änderung, keine Änderung an Admin-Mails, Bannern oder Telegram.
- Keine Änderung an der Begleit-App.

## Ansätze

- **A — Gemeinsames Modul `$lib/tracking/alarme.ts`** (gewählt): reine Logik (Vorbelegen,
  Zusammenführen, Signal-Entscheidung) ohne DOM, dazu `notify.ts` um Entsperren, Benachrichtigung und
  Einstellungen erweitert. Beide Seiten nutzen dasselbe; testbar ohne Browser-APIs.
- B — Alarmbehandlung im Fahrer-Link nachbauen: schnell, aber zwei Umsetzungen derselben Regel —
  genau das, was CLAUDE.md an anderer Stelle ständig mitziehen muss.
- C — Fahrer-Link auf den Store der Tracking-Ansicht umstellen: der Store hängt an Anmeldung und
  Stream-Ticket, der Umbau wäre groß und riskant für den Einsatzpfad.

## Festgelegt (Builder-Entscheidungen, korrigierbar)

- Benachrichtigung über `ServiceWorkerRegistration.showNotification`, sonst `new Notification`
  (Android-Chrome wirft beim Konstruktor). Fehler werden geschluckt; iOS kann es nur als
  installierte Web-App — dann bleibt es bei Banner und Ton.
- Benachrichtigung nur, wenn die Seite nicht sichtbar ist (`document.visibilityState`), sonst reicht
  das Banner. `tag` je Fahrzeug, damit ein Alarm nicht gestapelt wird.
- Einstellungen und „Alarme einschalten" liegen als eine Komponente (`AlarmEinstellungen.svelte`)
  im Alarm-Bereich beider Seiten.

## Tests

- `frontend/e2e/alarme-im-einsatz.spec.ts`: Fahrer-Link zeigt Banner und Protokoll bei `alert`,
  quittiert mit `alarm_quittieren` (Körper geprüft), Lese-Link ohne Quittier-Knopf, Vorbelegen aus
  `alarm_ts` ohne Signal, Einstellung `aus` unterdrückt Ton (über ein Spionieren auf `AudioContext`),
  eigener Alarm ohne Signal.
- Anwenderdoku: `wiki/Live-Tracking.md`, Abschnitt „Alarme".
