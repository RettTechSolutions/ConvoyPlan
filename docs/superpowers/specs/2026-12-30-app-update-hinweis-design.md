# Update-Hinweis in der Begleit-App

Stand 2026-12-30. Freigegeben als Weg A („Die Instanz nennt die neueste Fassung“).

## Warum

Wer wochenlang mit einer alten App fährt, dem fehlen die Korrekturen an der Übertragung. TestFlight und Google Play
aktualisieren nur von selbst, wenn das am Gerät eingeschaltet ist.

## Wege

- **A, gewählt: Die Instanz nennt die neueste Fassung.** Kein neuer Empfänger für die App, gilt für Beta und Store.
- B: Die App fragt Apple und Google. Vor dem Store-Start gibt es dort nichts, und es wären neue Empfänger.
- C: Buildnummer von Hand im Portal. Müsste auf jeder Instanz gepflegt werden und würde vergessen.

## Weg der Angabe

1. `promote-beta.yml` und `release.yml` (Companion) tragen den beförderten Build in `companion.json` auf dem Zweig
   **`app-fassung`** dieses Repos ein (Token der GitHub App, nur `contents: write` auf dieses Repo). Der Zweig hat keine
   gemeinsame Historie mit `main` und löst keine CI aus. Scheitert das, scheitert die Freigabe nicht.
2. Das Backend holt die Datei höchstens stündlich, und nur wenn eine App fragt (`services/app_fassung.py`,
   `COMPANION_FASSUNG_URL`). Bei einer Störung bleibt der letzte Stand.
3. Die App fragt `GET /api/version/app` ihrer Instanz und vergleicht mit ihrer eigenen Buildnummer.

```jsonc
{ "schema": 1,
  "ios":     { "beta": [{ "build": 212, "version": "1.0.1", "ab": "2026-12-30T16:00:00Z" }], "store": [] },
  "android": { "beta": [], "store": [] } }
```

## Regeln

- **Verglichen wird die Buildnummer**, je Plattform. Alle Beta-Builds heißen gleich.
- **`ab`**: Beta sechs Stunden nach der Beförderung (Prüfung bei Apple und Google), Store acht Tage nach der Einreichung
  (Prüfung und gestaffelte Verteilung). Vorher führte der Knopf ins Leere. Deshalb eine Liste statt eines Werts: Bis der
  neue gilt, gilt der vorige.
- **Gibt es einen Store-Eintrag, zählt nur noch der**, auch vor seinem `ab`. Sonst bekäme ein Store-Nutzer Beta-Builds
  angeboten, die er nicht laden kann. Beta-Tester sind dann ohnehin weiter.
- **Links stehen in der App**, nicht in der Datei: Wer sie verändert, kann höchstens einen falschen Hinweis auslösen.
  Einzige Ausnahme ist die Apple-Kennung der App (nur Ziffern), die erst mit dem Store-Eintrag feststeht.
- **In der App**: Karte auf der Startseite und in den Einstellungen, nie während einer Übertragung. „Später“ blendet sie
  auf der Startseite sieben Tage aus, auch wenn inzwischen ein weiterer Build erscheint. Kein Zwang.

## Bewusst nicht

Keine Mindestfassung, keine Push-Nachricht, kein Text aus der Datei auf dem Schirm.
