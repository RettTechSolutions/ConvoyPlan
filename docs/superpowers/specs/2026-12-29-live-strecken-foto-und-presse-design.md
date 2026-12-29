# Foto-Link und Presse: alle Konvois, bis jetzt

Stand: 29. Dezember 2026. Entscheidung des Auftraggebers.

## Warum

- Nach dem Teilen gilt der Foto-Link weiter, seine Karte zeigte aber nur den Weg des eigenen Konvois. Wer in der
  Gruppe fuhr, fand seine Stelle nicht, und ein dort gewählter Ort zählte nicht.
- Die Karte der Presse endete mit der öffentlichen Strecke, also mindestens eine Stunde hinter jedem frischen Foto.

## Was gilt

- **Foto-Link**: `GET /api/foto/strecke` nennt unter `andere` die Wege der übrigen Konvois der Seite (öffentlicher Name,
  Farbe). Liegt das GPS an einem davon, steht der Beitrag dort (`gezeigt_bei`); `convoy_id` bleibt der Zugang. Auf
  gemeinsamer Strecke (300 m) bleibt es beim eigenen. GPS aus dem Foto wechselt erst, wenn der eigene Weg weiter als
  zwei Kilometer weg ist, eine Wahl von Hand gilt für die nächste gezeichnete Linie.
- **Presse und Org-Admin** („Ort ändern“): die echte Strecke bis jetzt, Halte am echten Ort. Läuft die Seite nicht mehr,
  nur bis zu ihrer Stichzeit: Der Link gilt danach noch Tage.
- **Doppelt befahren**: Es gilt die Fahrt, bei der die Seite den Beitrag schon dort zeigt.
- **Frei auf der Strecke** (Nachtrag, Migration `0112`): Wählbar ist die ganze gezeichnete Linie, auch in Funklöchern, und
  die Stelle steht am Beitrag. Vorher lag er im Schutzbereich eines Halts bis zu 30 km neben der Nadel. Genau hinaus geht
  sie erst, wenn die öffentliche Linie dort schon ist, sie verrät also nichts Neues. Der Halt selbst bleibt versetzt.
- **An der Veröffentlichung ändert sich nichts**: `taken_at` und `created_at` müssen sichtbar sein, am Halt selbst gilt
  der Parkplatz. Wer einen sichtbaren Beitrag weiter nach vorn legt, nimmt ihn bis dahin von der Seite.

## Was das kostet

Presse-Link und QR-Code orten jetzt alle Konvois der Seite, der Presse-Link auch für Leute außerhalb der Organisation.
Org-Admin, Wiki und Datenschutzseite sagen es. Bremse: sperren und ersetzen, beides sofort.
