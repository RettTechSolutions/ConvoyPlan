# Bilanz der Aktionsseite: Design

Stand 2026-12-26, freigegeben im Gespräch. Betrifft ConvoyPlan und Convoyplan-EventTracker.

## Absicht

Nach der Rückkehr soll eine Aktion (Anlass: Weihnachtstrucker 2026) öffentlich zeigen, was zusammengekommen
ist: Kilometer, Lkw, Länder, Tage, die Strecken und die schönsten Fotos. Für Unterstützer und Presse, unter der
Adresse, die sie schon kennen.

## Ziele

- Dieselbe Aktionsseite wird nach Freigabe zur Bilanzseite.
- ConvoyPlan rechnet einen Vorschlag; ein Org-Admin prüft, ergänzt eigene Zahlen (Pakete, Helfer) und gibt frei.
- Was freigegeben ist, übersteht die Löschfristen (Positionsverlauf und Beiträge: 45 Tage).
- Ein Bild zum Teilen (das vorhandene `vorschau.png`, mit Bilanzzahlen).

## Nicht-Ziele

- Kein interner Auswertungsbericht. Dafür gibt es den Fahrtbericht als PDF.
- Keine neue Adresse, kein neuer Dienst, keine automatische Veröffentlichung.
- Keine Pakete oder Spenden aus ConvoyPlan: Das kennt es nicht, es wird von Hand eingetragen.

## Was nicht passieren darf

- Werte je Fahrzeug, Halteorte, Halte-, Lenk- oder Pausenzeiten, Durchschnittstempo werden öffentlich.
- Die Bilanz umgeht die Verzögerung: Freigabe nur, wenn kein Konvoi der Seite mehr läuft und der letzte Punkt
  jedes Konvois älter ist als `delay_minutes`.
- Ein zurückgezogenes Foto bleibt in der Bilanz sichtbar.
- Geratene Zahlen erscheinen als gemessen: Der Admin sieht zu jeder Zahl, woher sie kommt.

## Wege

1. **Bilanz als Zustand der Aktionsseite** (gewählt): gespeicherte Fassung an Seite, Konvoi und Beitrag, ausgeliefert
   über denselben Endpunkt. Token, Bilder, Karte und Adresse bleiben; ein älterer EventTracker zeigt weiter eine
   gültige Seite. Preis: Der Vertrag bekommt ein Feld mehr.
2. Eigene Bilanzseite mit eigenem Endpunkt: sauber getrennt, aber zweite Adresse, zweites Token, doppelte
   Bildauslieferung.
3. Statische Seite von Hand: am schnellsten für dieses Jahr, nächstes Jahr wieder von vorn, und niemand prüft, was
   an Positionsdaten hineingerät.

## Regeln

- **Kilometer je Konvoi**: Strecke des Spitzenfahrzeugs (hat es unter 80 % der längsten: das mit der längsten), aus dem Positionsverlauf
  und aus der Fahrtaufzeichnung desselben Fahrzeugs; es gilt der **größere** Wert, weil die Fahrtaufzeichnung mitten
  in der Fahrt eingeschaltet worden sein kann. Gerundet auf 10 km, änderbar.
- **Gemeinsam gefahren** = Summe aus Kilometer × Fahrzeugzahl, angezeigt mit „rund“. Nicht jeder Lkw sendet.
- **Länder**: Umrisse aus dem Geofabrik-Index; ein Land zählt ab 25 km Strecke darin, weil die Umrisse über die
  Grenze ragen. Nur ein Vorschlag, änderbar. Index nicht erreichbar: leerer Vorschlag mit Hinweis, kein Fehler.
- **Tage**: Kalendertage in Europe/Berlin vom ersten bis zum letzten Punkt, über alle Konvois.
- **Zeitraum**: ab `aktiv_seit`, nicht das 14-Tage-Fenster der Live-Seite.
- **Strecke**: die Linie, die `aktionsseite.konvoi` öffentlich zeigen würde, mit ihren Schutzregeln, gerechnet aus dem
  Verlauf, vorn und hinten um die Fahrtaufzeichnung ergänzt. Dazu die Funklöcher. Halte rechnen wie live mit allen
  Fahrzeugen, sonst läge derselbe Halt an zwei Stellen.
- **Fotos**: Auswahl aus freigegebenen Beiträgen, deren Verzögerung und „ab“-Zeit vorbei sind; höchstens 100 je Konvoi.
  Der Schutzbereich um Halte hält sie nicht mehr zurück, weil die Fahrt vorbei ist; ihr Ort bleibt vergröbert. Ihr Ort wird bei der Freigabe gespeichert, weil er sich ohne Verlauf nicht mehr bestimmen lässt.
- **Eigene Zahlen**: höchstens 6, Wert ≤ 20 Zeichen, Bezeichnung ≤ 40. Danktext ≤ 500.
- **Nach der Freigabe** wird für die Seite kein Verlauf mehr geschrieben. Ändern bleibt möglich; die gespeicherte
  Strecke bleibt. Zurücknehmen führt zur Live-Ansicht zurück, eine neue Freigabe rechnet dann neu.
- **Gültig bis** gilt weiter. Ist es gesetzt, nennt die Freigabe das Datum, ab dem die Bilanz verschwindet.

## Offen für den Bau

Aufteilung der Komponenten, Reihenfolge der Kacheln, Wortlaut der Hinweise.
