# Foto-Link: Ort wählen mit Nadel und Strecke

> Überholt für die Presse und erweitert um die übrigen Konvois: `2026-12-29-live-strecken-foto-und-presse-design.md`.

Stand: 27. Dezember 2026, freigegeben im Gespräch. Klein genug, dass Entwurf und Plan hier zusammen stehen.

## Warum

Auf der Karte „Wo war das?“ gab es ein Fadenkreuz, aber es galt nur, was angetippt oder mit „Kartenmitte“
markiert war. Wer die Karte schon hingeschoben hatte, musste noch einmal tippen. Und ohne Strecke fehlte jede
Orientierung.

## Was es gibt

- **Eine feste Nadel in der Mitte.** Geschoben wird die Karte. Es gilt, was unter der Spitze liegt; ein Tipp rückt
  die Stelle dorthin. Zoomen verschiebt nichts (`around: 'center'`). Gröber als Zoomstufe 9 lässt sich nicht
  übernehmen: Der Server sucht nur zwei Kilometer weit.
- **Die echte Strecke bis jetzt**, unverzögert und ohne Schutz für Halte. *Entscheidung des Auftraggebers:* Fahrer
  schicken Fotos, bevor die öffentliche Strecke dort ankommt.
- **Ein beschrifteter Hinweis**: der Ort aus dem Foto, sonst die Stelle des Konvois zur Uhrzeit des Fotos (ohne
  Uhrzeit: jetzt). Dort beginnt die Karte. Wer nichts verschiebt, ändert nichts, es gilt also weiter die Uhrzeit.
- **Presse („Ort ändern“)**: dieselbe Nadel, die Wahl rastet wie bisher auf der Strecke ein. Ihre Karte zeigt weiter
  nur, was schon öffentlich ist.

## Was das kostet

Wer den QR-Code hat, sieht, wo der Konvoi gerade ist. Vorher war das ausdrücklich ausgeschlossen. Org-Admin, Wiki und
Datenschutzseite sagen es jetzt. Gemildert: nur solange der Link Fotos annimmt, nicht für gesperrte Geräte, gedrosselt
je Gerät und Link, ohne Zeiten, Fahrzeuge und Namen. Sperren und Ersetzen wirken sofort. An der Veröffentlichung
ändert sich nichts: Beide Zeitpunkte (`taken_at`, `created_at`) müssen weiter sichtbar sein.

## Ansätze

1. **Echte Strecke** (gewählt).
2. Nur die öffentliche Strecke: verriete nichts Neues, endete aber mindestens eine Stunde vor jedem frischen Foto.
3. Keine Strecke, nur GPS und eigener Standort: wie bisher, ohne Orientierung.

## Umsetzung

- `GET /api/foto/strecke?alter_s=…` → `{weg, hier}`; Regel rein in `aktionsseite_foto_ort.weg_und_stelle`. `hier` rechnet
  `aktionsseite.stelle_zur_zeit`, dieselbe Funktion wie `beitrag_position`, sonst läge das Foto später woanders.
- `OrtWaehlen.svelte`; die Karte wartet nicht auf die Strecke, und eine späte zieht sie nicht weg.
- Tests: `tests/test_aktionsseite_foto_link_api.py`, `tests/test_aktionsseite_foto_ort.py`,
  `frontend/e2e/foto-angaben.spec.ts`, `presse-korrekturen.spec.ts`.
