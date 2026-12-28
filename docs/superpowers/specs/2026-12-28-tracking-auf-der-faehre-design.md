# Tracking auf Fähre und Autozug

**Anlass:** Auf der Fähre bricht das Tracking ab, auf Autozügen ebenso. Die Fahrzeuge stehen in der Tracking-Ansicht am
letzten Punkt, ein Schiff in Fahrt löst „Funkstille" aus, die öffentliche Aktionsseite zeigt „Pause".

**Ziel:** Die Führung sieht während der Überfahrt, wo der Verband ungefähr ist und wann er ankommt. Freigegeben am 2026-12-28.

## Ansätze

1. **Schätzung nach Fahrplan entlang der Fährlinie (gewählt).** Kostet nichts, wirkt auf offener See und beim Autozug.
   Merkt eine Verspätung unterwegs nicht.
2. **AIS-Position des Schiffs.** Günstige Dienste empfangen meist nur küstennah, Satellit kostet, für Züge nutzlos. Zweiter
   Schritt; die MMSI wird schon erfasst.
3. **Nur die Alarme abstellen.** Behebt den Fehlalarm, beantwortet aber nicht „wo sind sie?".

## Verhalten

- **Fährdaten je Überfahrt** (`convoys.ueberfahrten`): Art (Fähre/Autozug), Name, Schiff, MMSI, Abfahrt, Ankunft. Erkannt werden
  die Überfahrten weiter aus der Route (`routes.faehren`; GraphHopper führt `route=shuttle_train` auch als `ferry`).
  Zugeordnet wird über die beiden Häfen, damit eine Neuberechnung die Angaben nicht löscht. Ohne Abfahrt gilt der Zeitplan,
  ohne Ankunft die Dauer aus der Route. Uhrzeiten sind deutsche Zeit wie überall. **Der Zeitplan ändert sich dadurch nicht**
  (dafür gibt es den Wegpunkt mit fester Abfahrt); die Oberfläche sagt es.
- **An Bord je Fahrzeug.** Automatisch: letzte Position am Abfahrtshafen, Abfahrt vorbei, 2 min Stille — oder eine Position auf See.
  Von Hand (`convoy_vehicles.ueberfahrt`): „an Bord" mit Abfahrtszeit, „nicht an Bord", zurück auf automatisch.
- **Echte Positionen gewinnen und eichen:** Eine Position am Hafen nach der Abfahrtszeit schiebt die Abfahrt, eine auf See rückt die
  Schätzung zurecht, eine an Land dahinter beendet die Überfahrt.
- **Geschätzt ist nie gespeichert** und immer gekennzeichnet (blasser Marker, ⛴, „geschätzt").
- **Keine Funkstille, kein Abriss** für Fahrzeuge an Bord. 15 min nach der erwarteten Ankunft ohne Signal: Hinweis „überfällig".
  Nach 12 h endet die Schätzung.
- **Prognose** rechnet mit der erwarteten Ankunft der Überfahrt; vor der Fähre mit der eingetragenen Abfahrt.
- **Aktionsseite:** Zur Stichzeit an Bord heißt: geschätzter Ort auf der Fährlinie statt Parkplatz, neues Feld `ferry`
  (`faehre`/`autozug`/`null`). `status` bleibt `pause`, damit ein älterer EventTracker weiterläuft. Kein Name, kein Schiff.

## Grenzen

Fahrer-Link, Lese-Link und Begleit-App zeigen weiter die letzte echte Position. Kein AIS-Abruf. Überfahrten unter 10 min werden nicht geschätzt.
Liegt das Schiff trotz Abfahrtszeit noch im Hafen und schweigt das Gerät, fährt die Schätzung zu früh los — die Führung korrigiert.
