# Alarme im Einsatz Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fahrer-Link und Tracking-Ansicht signalisieren Alarme (Technischer Halt, Ausfall) gleich, führen ein Protokoll, das Neuladen und Funkloch übersteht, und lassen je Gerät einstellen, wie laut.

**Architecture:** Reine Logik in `$lib/tracking/alarme.ts` (ohne DOM, direkt aus Playwright importierbar wie `saison/kalender.ts`), Browser-Seite in `$lib/tracking/notify.ts`, eine Komponente `AlarmEinstellungen.svelte`. Beide Seiten nutzen sie; kein Backend.

**Tech Stack:** SvelteKit 2 / Svelte 5 Runes, TypeScript, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-alarme-im-einsatz-design.md`

## Global Constraints

- Keine Backend-Änderung. Frames bleiben: `alert`, `status_update`, `alarm_quittiert`, gesendet `alarm_quittieren {vehicle_id, alarm_ts}`.
- Signalmodi wörtlich `'ton' | 'vibration' | 'aus'`, Vorgabe beide Arten `'ton'`; `localStorage`-Schlüssel `convoyplan-alarmsignal`.
- Vorbelegte Alarme lösen kein Signal aus; eigener Alarm (belegtes Fahrzeug) auch nicht.
- Quittieren im Fahrer-Link nur bei `scope === 'driver'`.
- Gleicher Alarm = gleiches Fahrzeug **und** gleicher Zeitpunkt per `Date.parse` (wie `gleicherZeitpunkt` im Store).
- Protokoll höchstens 50 Einträge (wie bisher).

## Review Focus

- Neuverbinden nach Funkloch im Fahrer-Link: Daten werden neu geladen → Alarm darf nicht doppelt im Protokoll stehen und nicht erneut tönen (Test in Task 3).
- Alarm, der während der Verbindung kam und danach per `status_update` endet (Fahrzeug wieder `en_route`): bleibt im Protokoll, Banner verschwindet (Test in Task 3).
- `Notification` nicht verfügbar / verweigert (iOS-Browser): „Alarme einschalten" funktioniert trotzdem für Ton (Test in Task 3, `Notification` gelöscht).
- Zeitpunkt anders geschrieben (`+02:00` vs. `Z`): Vorbelegen und Live-Frame ergeben einen Eintrag (Test in Task 1).
- Kaputte Einstellung im `localStorage` (altes Format, Unsinn): Vorgabe statt Absturz (Test in Task 1).

---

### Task 1: Reine Alarmlogik

**Files:**
- Create: `frontend/src/lib/tracking/alarme.ts`
- Test: `frontend/e2e/alarme-logik.spec.ts`

**Interfaces:**
- Produces:
  - `type AlarmArt = 'technical_halt' | 'breakdown'`; `ALARM_ARTEN: AlarmArt[]`
  - `interface Alarm { id; alert_type: AlarmArt; vehicle_id; vehicle_label: string|null; level: string|null; note: string|null; ts: string; acknowledged: boolean; quittiert_von: string|null }` (Form von `TrackingAlert`, das Store-Interface wird ein Alias)
  - `type SignalModus = 'ton'|'vibration'|'aus'`; `type AlarmEinstellung = Record<AlarmArt, SignalModus>`; `EINSTELLUNG_VORGABE`
  - `interface AlarmQuelle { vehicle_id; label: string|null; status: string|null; ts: string|null; level?: string|null; note?: string|null; quittiert_von: string|null }`
  - `alarmAusFrame(raw: unknown, id: string): Alarm | null` — nur `type: 'alert'` mit gültiger Art und `vehicle_id`
  - `offeneAlarme(quellen: AlarmQuelle[], neueId: () => string): Alarm[]` — nur Status in `ALARM_ARTEN` mit `ts`; `acknowledged = quittiert_von !== null`
  - `zusammenfuehren(liste: Alarm[], neu: Alarm[]): { liste: Alarm[]; hinzu: Alarm[] }` — Bekanntes gewinnt, neue vorne, nach `ts` absteigend, max 50
  - `quittiertAnwenden(liste: Alarm[], vehicle_id: string, alarm_ts: string, von: string): Alarm[]`
  - `signalFuer(a: Alarm, e: AlarmEinstellung, eigenesFahrzeug: string|null): SignalModus` — eigenes → `'aus'`
  - `einstellungLesen(roh: string|null): AlarmEinstellung` / `einstellungSchreiben(e): string`

- [ ] **Step 1:** Tests schreiben: `alarmAusFrame` lehnt `type:'status_update'` und unbekannte Art ab; `offeneAlarme` nimmt nur `breakdown`/`technical_halt` mit `ts`, quittiert → `acknowledged`; `zusammenfuehren` mit `'…T11:12:44+02:00'` vorhanden und `'…T09:12:44Z'` neu → `hinzu` leer, Länge 1; 60 Einträge → 50; `quittiertAnwenden` setzt nur passendes Fahrzeug+Zeitpunkt; `signalFuer` eigenes Fahrzeug → `'aus'`, sonst Einstellung je Art; `einstellungLesen('kaputt')`, `('{"breakdown":"laut"}')`, `(null)` → Vorgabe bzw. gültige Teile übernommen.
- [ ] **Step 2:** `cd frontend && npx playwright test e2e/alarme-logik.spec.ts` → FAIL (Modul fehlt).
- [ ] **Step 3:** `alarme.ts` implementieren.
- [ ] **Step 4:** Test → PASS; `npm run check` ohne Fehler.
- [ ] **Step 5:** Commit.

### Task 2: Signal, Benachrichtigung, Einstellungen

**Files:**
- Modify: `frontend/src/lib/tracking/notify.ts`
- Create: `frontend/src/lib/components/AlarmEinstellungen.svelte`

**Interfaces:**
- Consumes: Task 1 (`SignalModus`, `AlarmEinstellung`, `einstellungLesen/Schreiben`)
- Produces:
  - `notifySignal(urgent?)` bleibt (Wegpunkt-Ansagen)
  - `alarmeEntsperren(): Promise<void>` — `AudioContext` anlegen/`resume()`, stiller Ton, `Notification.requestPermission()` falls vorhanden und `default`; merkt Entsperrung in `sessionStorage` `convoyplan-alarme-an`
  - `alarmeEntsperrt(): boolean`
  - `alarmSignal(modus: SignalModus, urgent: boolean): void` — `ton`: Vibration+Ton, `vibration`: nur Vibration, `aus`: nichts
  - `alarmBenachrichtigen(titel: string, text: string, tag: string): Promise<void>` — nur bei `document.visibilityState !== 'visible'` und `granted`; erst `navigator.serviceWorker.getRegistration()?.showNotification`, sonst `new Notification`; alle Fehler geschluckt
  - `alarmEinstellung: Writable<AlarmEinstellung>` (aus `localStorage` `convoyplan-alarmsignal`, schreibt zurück)
  - Komponente `<AlarmEinstellungen />`: Knopf „🔔 Alarme einschalten" (`data-testid="alarme-einschalten"`) solange nicht entsperrt, danach Text „Alarme an"; je Art eine `<select aria-label="Signal bei Ausfall">` / `"Signal bei Technischem Halt"` mit Optionen „Ton", „Nur Vibration", „Aus"; Hinweis, wenn Benachrichtigungen verweigert/nicht verfügbar: „Systembenachrichtigungen sind in diesem Browser nicht möglich – Ton und Banner bleiben."

- [ ] **Step 1:** Implementieren (Tests kommen mit den Seiten in Task 3/4, die Komponente steht ohne Seite nirgends).
- [ ] **Step 2:** `npm run check` → 0 Fehler.
- [ ] **Step 3:** Commit.

### Task 3: Fahrer-Link

**Files:**
- Modify: `frontend/src/routes/track/[slug]/+page.svelte`
- Test: `frontend/e2e/alarme-im-fahrer-link.spec.ts`

**Interfaces:** Consumes Task 1 und 2.

Verhalten: `alarme = $state<Alarm[]>([])`. Nach jedem `load()` `zusammenfuehren(alarme, offeneAlarme(data.vehicles → {status: vehicle_status, ts: alarm_ts, quittiert_von: alarm_quittiert_von, label: callsign||name}))` — **ohne** Signal. `alert`-Frame → `zusammenfuehren`, für `hinzu` `alarmSignal(signalFuer(…, myVehicleId||null), breakdown)` und `alarmBenachrichtigen(<Art> · <label>, note ?? '', 'alarm-'+vehicle_id)`. `alarm_quittiert` zusätzlich → `quittiertAnwenden`. Banner (`data-testid="alarm-banner"`, wie in der Tracking-Ansicht) für den neuesten nicht quittierten Alarm eines Fahrzeugs, dessen aktueller Status (live oder geladen) noch ein Alarmstatus ist und das nicht meins ist. Reiter „Fahrzeuge" bekommt oben den Block „Alarme" mit `<AlarmEinstellungen />` und dem Protokoll (`.alert-row`, Zeit, Art, Notiz, „Quittiert von …"); Knopf „Quittieren" nur `isDriver`, sendet `{type:'alarm_quittieren', vehicle_id, alarm_ts: ts}` über `live.send` und markiert lokal.

- [ ] **Step 1:** Tests (Gegenstelle wie `alarm-quittung.spec.ts`, `kanal()` kopieren; AudioContext per `addInitScript` durch Zähler `window.__toene` ersetzen):
  - `ein Alarm erscheint als Banner und im Protokoll` — `alert` v2 → `alarm-banner` enthält „Florian 1/11", `.alert-row` 1×.
  - `quittieren geht mit Fahrzeug und Zeitpunkt an den Server` — driver, Klick „Quittieren" → gesendet `{type:'alarm_quittieren', vehicle_id:'v2', alarm_ts: ALARM_TS}`.
  - `ein Lese-Link quittiert nicht` — `scope:'viewer'` → Protokoll da, Knopf „Quittieren" 0×.
  - `ein laufender Alarm von vor dem Öffnen steht im Protokoll und tönt nicht` — v2 mit `vehicle_status:'breakdown', alarm_ts` → `.alert-row` 1×, `__toene` 0.
  - `nach Neuverbinden kein doppelter Eintrag` — Alarm vorbelegt, dann derselbe `alert` mit `+02:00`-Schreibweise → 1 Zeile, `__toene` 0.
  - `Signal aus unterdrückt den Ton` — Einstellung „Aus" für Ausfall, `alert` breakdown → `__toene` 0; Technischer Halt mit „Ton" → `__toene` > 0 (vorher „Alarme einschalten" klicken).
  - `der eigene Alarm tönt nicht` — v1 gewählt, `alert` v1 → `__toene` 0, kein Banner.
  - `ohne Notification-API lassen sich Alarme einschalten` — `delete window.Notification` im Init-Skript → Klick → „Alarme an", Hinweistext sichtbar.
  - `endet der Alarm, verschwindet das Banner, der Eintrag bleibt` — `status_update` v2 `en_route` → Banner 0, Zeile 1.
- [ ] **Step 2:** `npx playwright test e2e/alarme-im-fahrer-link.spec.ts` → FAIL.
- [ ] **Step 3:** Seite umsetzen.
- [ ] **Step 4:** Neue Spec, `alarm-quittung.spec.ts`, `fahrer-link-am-telefon.spec.ts`, `funkstille-im-fahrer-link.spec.ts` → PASS; `npm run check` 0 Fehler.
- [ ] **Step 5:** Commit.

### Task 4: Tracking-Ansicht

**Files:**
- Modify: `frontend/src/lib/stores/tracking.ts`, `frontend/src/routes/o/[slug]/tracking/[convoy_id]/+page.svelte`
- Test: `frontend/e2e/alarme-in-der-tracking-ansicht.spec.ts`

**Interfaces:** Consumes Task 1 und 2. Store: `TrackingAlert = Alarm`; `alert` und `alarm_quittiert` über `alarmAusFrame`/`zusammenfuehren`/`quittiertAnwenden`; neu `alarmeVorbelegen(quellen: AlarmQuelle[]): void` (ohne Signal) und `neueAlarme: Writable<Alarm[]>` (die zuletzt hinzugekommenen, für das Signal). Seite: nach Laden des Konvois und nach jedem Neuverbinden (`trackingConnection` → `connected`) `alarmeVorbelegen` aus `convoy.vehicles` (`status_changed_at` als `ts`, `status_level`, `status_note`); der `$effect` an `lastAlertCount` wird ersetzt durch einen auf `neueAlarme` mit `alarmSignal`/`alarmBenachrichtigen`; `<AlarmEinstellungen />` oben im Meldungsbereich.

- [ ] **Step 1:** Tests (`mockOrgPortal`, `konvoiFahrzeug({vehicle_status:'breakdown', status_changed_at: ALARM_TS})`):
  - `ein Alarm von vor dem Öffnen steht in der Meldungsliste` → `.alert-row` 1×, `__toene` 0.
  - `derselbe Alarm live kommt nicht doppelt` → 1 Zeile.
  - `Signal aus unterdrückt den Ton` wie in Task 3.
- [ ] **Step 2:** → FAIL.
- [ ] **Step 3:** Umsetzen.
- [ ] **Step 4:** Neue Spec, `alarm-quittung.spec.ts`, `tracking-am-telefon.spec.ts` → PASS; `npm run check`.
- [ ] **Step 5:** Commit.

### Task 5: Doku

**Files:** `wiki/Live-Tracking.md` (Abschnitt „Alarme": einschalten, Einstellung je Art, Protokoll, Grenzen ohne offene Seite/iOS), `CLAUDE.md` (kurzer Absatz unter „Alarmquittung": eine Stelle `alarme.ts`, Vorbelegen ohne Signal, kein Web-Push).

- [ ] **Step 1:** Schreiben. **Step 2:** Commit, Push, PR.
