# Presse: Ort ändern und einzelne Bilder löschen

> „Wählbar ist nur, was die Seite schon zeigt“ gilt nicht mehr: `2026-12-29-live-strecken-foto-und-presse-design.md`.

Stand: 26. Dezember 2026, freigegeben im Gespräch. Klein genug, dass Entwurf und Plan hier zusammen stehen.

## Warum

Liegt ein freigegebenes Foto falsch auf der Karte, kann die Presse es nur zurückziehen und den Fahrer bitten,
es neu zu schicken. Ist in einer Serie ein Bild unbrauchbar, muss die ganze Serie weg.

## Was es gibt

**Ort ändern** (Presse-Link und Org-Admin, wartende und freigegebene Beiträge): eine Karte mit der Strecke, die
schon öffentlich ist. Ein Tipp rastet auf der nächsten wählbaren Stelle ein.

- Ein Beitrag hat weiter keinen eigenen Ort, sondern einen Zeitpunkt (`taken_at`), aus dem
  `beitrag_position` ihn legt. Verschieben heißt: anderer Zeitpunkt. Uhrzeit und Reihenfolge ändern sich mit.
- **Wählbar ist nur, was die Seite schon zeigt.** Punkte der öffentlichen Linie, im Schutzbereich eines
  verlassenen Halts dessen Parkplatz. Die Karte liefert nie mehr, sonst ortete ein weitergegebener Presse-Link
  den Konvoi. Hat der Beitrag selbst noch keinen öffentlichen Ort, sagt die Antwort nichts über ihn.
- **Verschieben beschleunigt nichts.** Mit `ort_quelle = 'presse'` muss wie am Foto-Link auch `created_at`
  sichtbar sein (`zeiten_fuer_sichtbarkeit`). Sonst erschiene ein Foto vom jetzigen Halt sofort, sobald es
  jemand auf die Strecke von mittags legt.
- Doppelt befahrene Strecke: Unter fast gleich nahen Stellen (300 m) gewinnt die zeitlich nächste zum bisherigen Ort.
- **Bilanz**: Dort zählt `bilanz_position`, und der Verlauf kann gelöscht sein. Gewählt wird auf der
  gespeicherten Linie, die Uhrzeit bleibt.

**Einzelnes Bild löschen**, in jedem Zustand, endgültig, mit Rückfrage. Nicht das letzte (dafür gibt es
Zurückziehen und Ablehnen), nicht Vorschaubild oder Standbild von Link und Video.

- Die übrigen rücken auf: `position = len(photos)` für das nächste Bild eines Albums muss frei bleiben.
- Private Karten in Telegram zählen nur, *wie viele* Bilder jemand sah. Sie werden deshalb gelöst
  (`post_id = NULL`): Der Bot nimmt die Bilder aus dem Chat, und ein wartender Beitrag bekommt eine neue Karte.
  Sonst ginge ein ungesehenes Bild ohne Rückfrage hinaus.

Nicht im Telegram-Bot. Jede Änderung steht im Audit-Log, ohne Koordinate.

## Ansätze

1. **Zeitpunkt verschieben** (gewählt): alle Schutzregeln gelten unverändert.
2. Eigene Koordinate am Beitrag: frei setzbar, umginge aber Parkplatz und Verzögerung.
3. Uhrzeit eintippen lassen: am wenigsten Code, aber niemand weiß, wo der Konvoi um 14:10 war.

## Umsetzung

- `services/aktionsseite_korrektur.py`: `stellen`, `waehlen` (rein), `strecke`, `ort_setzen`, `bild_loeschen`.
- `GET …/beitraege/{id}/strecke`, `PUT …/beitraege/{id}/ort`, `DELETE …/beitraege/{id}/bilder/{bild}` an beiden Routern.
- Migration `0104`: `ort_quelle` kennt `presse`.
- Oberfläche: `OrtWaehlen.svelte` mit `strecke`, Knöpfe in `PresseFreigabe.svelte`.
- Tests: `tests/test_aktionsseite_korrektur.py`, `frontend/e2e/presse-korrekturen.spec.ts`.
