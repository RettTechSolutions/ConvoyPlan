# Tracking auf Fähre und Autozug — Plan

**Goal:** Während der Überfahrt eine gekennzeichnete Schätzung statt eines stehenden Punkts.

**Architecture:** Die Regel „wer ist an Bord, seit wann" steht einmal, rein, in `backend/app/services/ueberfahrt.py`; Tracking-Ansicht
(Abfrage alle 15 s) und Aktionsseite benutzen sie. Das Frontend interpoliert nur zwischen `ab` und `an` auf der gelieferten Linie.

**Spec:** `docs/superpowers/specs/2026-12-28-tracking-auf-der-faehre-design.md` · Umsetzung nativ in einer Sitzung.

## Global Constraints
Schätzungen nie in `vehicle_positions`/Verlauf. `MIN_DAUER_S` 600, `SCHWEIGEN_S` 120, `HAFEN_M` 3000, `SEE_M` 10000,
`UEBERFAELLIG_S` 900, `NACHLAUF` 12 h. Uhrzeiten Ortszeit ohne Zone, verglichen in `Europe/Berlin`.

## Review Focus
- Hin- und Rückfahrt über dieselbe Fähre: nach der Rückkehr nicht wieder „an Bord" der Hinfahrt.
- Küstenstraße neben der Fährlinie: nicht „auf See".
- Falsche Schätzung, dann echte Position weiter hinten: die Prognose darf nicht vorn hängen bleiben.
- Route neu berechnet: Fährdaten bleiben. Fähre fällt weg: niemand an Bord.
- Ankunft vor Abfahrt eingetragen: 422.

### Task 1: Regel und Speicherung
`services/ueberfahrt.py`, Migration `0105`, Modelle. Test `tests/test_ueberfahrt.py` (rein).
### Task 2: API
`api/routes/ueberfahrten.py`: `GET/PUT /api/convoys/{id}/ueberfahrten`, `PUT /api/convoys/{id}/vehicles/{vid}/ueberfahrt`. Test `tests/test_ueberfahrt_api.py`.
### Task 3: Aktionsseite
`ferry` in Positivliste, `nutzlast`, Bilanz. Test `tests/test_aktionsseite_faehre.py`.
### Task 4: Tracking-Ansicht
`$lib/tracking/ueberfahrt.ts`, Prognose, Marker, Meldungen, Zeile mit Bedienung. Tests `e2e/ueberfahrt.spec.ts`, `e2e/ueberfahrt-im-tracking.spec.ts`.
### Task 5: Planung
`Ueberfahrten.svelte` im Block „Fähren". Test `e2e/faehre.spec.ts`.
### Task 6: Doku
Wiki (Konvoi-Planung, Live-Tracking, Aktionsseite), CHANGELOG, CLAUDE.md.
