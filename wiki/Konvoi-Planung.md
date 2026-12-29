# Konvoi planen

## Neuen Konvoi erstellen

1. Klicke in der linken Seitenleiste auf **Konvois** → **Neuer Konvoi**
2. Fülle die Grundeinstellungen aus:

| Feld | Beschreibung |
|------|-------------|
| **Name** | Bezeichnung des Konvois (z. B. „Marsch nach Musterdorf") |
| **Organisation** | Zugehörige Organisation |
| **Startzeit** | Geplanter Abfahrtszeitpunkt (Datum + Uhrzeit) |
| **Zur Startzeit automatisch aktivieren** | Aus, bis du es einschaltest. Siehe [Konvoi aktivieren und abschließen](#konvoi-aktivieren-und-abschließen) |
| **Geschwindigkeit urban** | Km/h in Ortschaften (Standard: 40 km/h) |
| **Geschwindigkeit rural** | Km/h außerorts (Standard: 65 km/h) |
| **Abstand urban / rural / Autobahn** | Fahrzeugabstand in Metern |

---

## Route festlegen

### Startpunkt und Ziel setzen
- Klicke auf die Karte, um **Startpunkt** (grün) und **Zielort** (rot) zu setzen
- Alternativ: Adresse über die **Suchleiste** eingeben und als Punkt übernehmen

Die Routenberechnung deckt standardmäßig den gesamten DACH-Raum ab (Deutschland, Österreich, Schweiz, Liechtenstein — der GraphHopper-Graph enthält das entsprechende Straßennetz). Die Karte zeigt das direkt: Alles außerhalb dieser Region ist abgedunkelt bzw. ausgegraut, die Außengrenze selbst als feine Linie gezogen — ein Ziel jenseits davon fällt so schon vor der Berechnung auf. Betreiber, die einen kleineren Kartenausschnitt (z. B. nur Deutschland) installiert haben, sehen die Maske entsprechend enger gefasst. Die Kartendarstellung folgt außerdem dem gewählten Hell-/Dunkel-Design der App, ohne dass die Karte dafür neu geladen wird.

### Wegpunkte hinzufügen
Über das Panel können folgende Wegpunkttypen hinzugefügt werden:

| Typ | Bedeutung |
|-----|-----------|
| **Waypoint** | Normaler Durchfahrtspunkt ohne Halt |
| **Stop (Halt)** | Geplanter Aufenthalt mit Haltedauer |
| **Checkpoint** | Kontrollpunkt, z. B. zur Lageüberprüfung |
| **Technischer Halt** | Fahrtechnische Pause (Kraftstoff, Inspektion) |

Für jeden Wegpunkt kann ein **Halt** sowie eine **Notiz** erfasst werden. Den Halt legst du auf eine von zwei Arten fest:

- **Haltezeit** in Minuten — die Abfahrt folgt aus der Ankunft.
- **Abfahrtszeit** — „weiter am 24.12. um 07:00“. Sie bleibt stehen, auch wenn sich die Ankunft durch eine Umplanung verschiebt; die Haltezeit folgt daraus und steht unter dem Feld. In der Liste trägt der Wegpunkt dann „ab 24.12. 07:00“.

Für die Abfahrtszeit braucht der Konvoi eine Startzeit und eine berechnete Route. Dazu gilt:

- Kommt der Verband erst **nach** der festen Abfahrt an, fährt er ohne Halt weiter. Der Wegpunkt trägt in der Liste und im Zeitplan **„zu spät“**.
- Eine Tagesruhe, die dadurch unter 11 Stunden fällt, zählt nicht mehr als solche — die [Halte-Empfehlung](#technische-halte) schlägt wieder eine vor.
- Verschiebst du den Marsch auf einen **anderen Tag**, wandern feste Abfahrten um dieselbe Zahl von Tagen mit. Änderst du nur die Uhrzeit des Abmarschs, bleiben sie stehen.

Der Knopf **🗺** in der Wegpunktliste öffnet den Punkt in OpenStreetMap, Google Maps oder Apple Maps (oder kopiert seine Koordinaten) — etwa um sich die Zufahrt zu einem Halt in Street View oder auf dem Luftbild anzusehen. Gesucht wird nach den Koordinaten, der Name beschriftet nur die Stecknadel. Dieselben Einträge stehen im Kontextmenü des Wegpunkts. **Start** und **Ziel** stehen als eigene Zeile über bzw. unter der Liste, ebenfalls mit 🗺; sie lassen sich nicht in die Liste ziehen.

Berechnet wird im Tab **Plan** mit „Route berechnen". Wer gerade in einem anderen Tab ist (etwa Wegpunkte umsortiert), findet links unten auf der Karte denselben Knopf, nach der ersten Berechnung als „Route neu berechnen". Er lässt den Tab stehen, statt nach der Berechnung zur Route oder zum Zeitplan zu springen. Am Telefon gibt es dafür den Knopf rechts unten.

### Route auf eine andere Straße ziehen
Wie bei Google Maps: Mit der Maus über die berechnete Route fahren, bis die
Hand erscheint, die Linie greifen und auf die gewünschte Straße ziehen. Beim
Loslassen entsteht dort ein Wegpunkt, und die Route wird neu berechnet.

Der Wegpunkt kommt nicht ans Ende der Liste, sondern **zwischen die beiden
Wegpunkte, zwischen denen das gegriffene Stück lag** — die gestrichelte
Vorschau zeigt beim Ziehen genau diese beiden Nachbarn. Name, Typ und
Haltedauer lassen sich danach im Reiter *Wegpunkte* ändern.

- `Esc` während des Ziehens bricht ab, ein bloßer Klick auf die Route legt nichts an.
- Nur mit der Maus: Am Telefon verschiebt dieselbe Geste die Karte. Dort
  legt langes Drücken → *Wegpunkt hier anlegen* einen Punkt an (er landet am
  Listenende und lässt sich in der Liste an seinen Platz ziehen).
- Beobachter können die Route nicht ziehen.

### Wegpunkte, Start und Ziel auf der Karte verschieben
Jeden Wegpunkt sowie **Start** und **Ziel** kann man auf der Karte greifen und an
eine andere Stelle ziehen, mit der Maus oder mit dem Finger. Beim Loslassen wird
die neue Lage gespeichert, und eine schon berechnete Route wird sofort neu
berechnet. Die Reihenfolge der Wegpunkte bleibt dabei, wie sie ist.

- Ein bloßer Klick öffnet wie bisher die Infoblase, langes Drücken das Kontextmenü.
- Lehnt der Server die neue Lage ab (etwa außerhalb des Kartengebiets), springt der
  Punkt zurück, und die Meldung sagt, warum.
- Ein übernommener Halte-Vorschlag gilt nach dem Verschieben als eigener Halt;
  *Halte neu verteilen* ersetzt ihn nicht mehr.
- Während eine Route berechnet wird und für Beobachter lassen sich die Punkte nicht ziehen.

### Infoblase am Wegpunkt
Ein Klick auf einen Wegpunkt öffnet seine Blase. Sie zeigt mehr als den Namen:

- **Art** auf Deutsch (Wegpunkt, Halt, Kontrollpunkt, Technischer Halt), bei Halten
  den Haltegrund, dazu den Platz in der Reihenfolge („3 von 7“),
- geplante **Ankunft und Abfahrt** sowie die **Haltedauer**,
- hervorgehoben den **Halte-Vermerk**, wenn ein empfohlener Halt in diesem Wegpunkt
  aufgeht („zugleich Technischer Halt, empfohlen 30 min“) — derselbe Text wie in der Liste,
- die **Bemerkung**, eine gesetzte [Ausnahme für die Zufahrt](#keine-route-gefunden-punkt-nicht-erreichbar),
  einen Hinweis auf noch einzuordnende Halte-Vorschläge und die Koordinaten,
- unten die Knöpfe **Apple Karten** und **Google Maps** (auf Android nur Google Maps). Sie
  öffnen den Punkt in der anderen App. Übergeben werden nur die Koordinaten, nicht der Name
  und nicht die Route — die andere App kennt die Marschroute also nicht.

Dieselbe Blase gibt es in der Tracking-Ansicht, im Fahrer- und Lese-Link, auf dem
Share-Link und in der Karte der Begleit-App. Dort steht der Halte-Vermerk nur mit Art und
empfohlener Dauer.

### Routing-Präferenz
Wähle im Konvoi-Menü die bevorzugte Streckenführung:

| Option | Bedeutung |
|--------|-----------|
| **Schnell** | Kürzeste Fahrzeit (Autobahnen bevorzugt) |
| **Bundesstraße** | Vorrangig überörtliche Hauptstraßen |
| **Landstraße** | Bevorzugt ländliche Strecken |

---

## Automatische Zeitplanung

Sobald Start, Ziel und Wegpunkte gesetzt sind, berechnet ConvoyPlan automatisch:

- **Ankunftszeit** an jedem Wegpunkt
- **Abfahrtszeit** (Ankunft + Haltedauer, oder die [feste Abfahrtszeit](#wegpunkte-hinzufügen))
- **Gesamtfahrtdauer** und **Gesamtstrecke**

Die Fahrzeit bis zu jedem Wegpunkt wird **streckenproportional** zur Gesamtroute berechnet, nicht gleichmäßig auf alle Wegpunkte verteilt: Ein Wegpunkt bei 40 % der Streckenlänge erhält auch rechnerisch 40 % der Gesamtfahrzeit als ETA. Haltezeiten an vorherigen Wegpunkten verschieben alle nachfolgenden Zeiten entsprechend nach hinten.

Der **Zeitplan**-Tab zeigt zusätzlich zu den Wegpunkten eine **Abmarsch**-Zeile (Startzeit des Konvois) und eine **Ziel**-Zeile mit der berechneten Ankunftszeit am Zielort (Startzeit + Gesamtfahrzeit + alle Haltezeiten). Eine geänderte Haltezeit, Abfahrtszeit oder Startzeit steht sofort im Zeitplan, ohne die Route neu zu berechnen.

---

## Kraftstoffanalyse

ConvoyPlan analysiert automatisch, ob der Konvoi einen Tankstopp benötigt:

1. Basierend auf den Fahrzeugdaten (Tankinhalt, Verbrauch, aktueller Füllstand) wird die **minimale Reichweite** des Konvois ermittelt
2. Reicht die Reichweite nicht für die gesamte Strecke, wird ein **empfohlener Tankstopp** auf der Route vorgeschlagen
3. Über die **Tankstellen-Suche** werden nahe gelegene Tankstellen (aus OpenStreetMap) mit Name, Betreiber und Öffnungszeiten angezeigt

---

## Technische Halte

Ab **3 Stunden** Marschdauer simuliert ConvoyPlan die Lenkzeit des Verbands und empfiehlt daraus Halte in Anlehnung an die Lenk- und Ruhezeiten der VO (EG) 561/2006. Dabei werden drei Haltearten unterschieden:

| Halteart | Auslöser | Haltedauer |
|---|---|---|
| 🔧 **Technischer Halt (WOLKE)** | Alle **2 Stunden** Lenkzeit | **15 Minuten** pro angefangener 3 Fahrzeuge |
| ☕ **Lenkpause** | Spätestens nach **4,5 Stunden** Lenkzeit am Stück | **45 Minuten** (länger, falls der fahrzeuganzahlbasierte Halt ohnehin mehr Zeit braucht) |
| 🛏 **Tagesruhezeit** | Spätestens nach **9 Stunden** Tageslenkzeit | **11 Stunden** |

Dabei gilt:

- Ein technischer Halt, der wegen der Verbandsgröße bereits ≥ 45 Minuten dauert, erfüllt die fällige Lenkpause mit — er wird in der Übersicht dann zusätzlich mit **„deckt Lenkpause ab"** markiert, ein separater Stopp entfällt.
- Fallen zwei Halttermine dicht hintereinander (innerhalb von 30 Minuten), werden sie zu einem einzigen Halt der höherwertigen Art zusammengefasst (Tagesruhezeit vor Lenkpause vor technischem Halt), statt zwei Stopps kurz nacheinander vorzuschlagen.
- **Bereits geplante Halte zählen mit.** Jeder Wegpunkt mit Haltedauer — etwa ein eingeplanter Tankhalt — gilt als technischer Halt: Die 2 Stunden laufen danach neu an, und ein technischer Halt, der höchstens 30 Minuten vor ihm fällig wäre, entfällt. Eine Lenkpause oder Tagesruhezeit ersetzt ein geplanter Halt nur, wenn er lang genug dauert (45 Minuten bzw. 11 Stunden); ist sie kurz danach fällig, wird sie auf dessen Position gelegt, statt einen zweiten Stopp kurz dahinter vorzuschlagen. Übernommene Vorschläge verschwinden deshalb aus der Liste.
- **Zusammengelegt heißt nicht weggelassen.** Geht ein fälliger Halt in einem geplanten auf, trägt dieser einen Vermerk: in der Wegpunktliste und im Zeitplan die Marke **„+ TH"** (bzw. „+ Lenkpause", „+ Tagesruhe"), im Tab **Route** der Block **Zusammengelegt**, im Roadbook und im Marschbefehl (Marschpausen) der Zusatz **„zugleich Technischer Halt (WOLKE)"**. Ist der geplante Halt kürzer, als der Technische Halt für den Verband wäre, steht die empfohlene Dauer dabei („empfohlen 30 min"). Der Vermerk wird bei jeder Anzeige neu bestimmt — wird der Tankhalt verschoben oder gelöscht, wandert er mit oder verschwindet.
- Kurz vor dem Ziel entfällt der letzte Halt, wenn er ohnehin am Ziel selbst fällig wäre. Wie groß dieses Zeitfenster ist, richtet sich nach der Gesamtlenkzeit (10 % davon, mindestens 30 Minuten, höchstens 2 Stunden) — auf einer Tagesfahrt wird so nur der allerletzte Halt übersprungen, nie eine ganze Gruppe.

Jeder empfohlene Halt zeigt in der Planungsansicht seine Art, die Haltedauer und die kumulierte Lenkzeit bis zu diesem Punkt an. Die empfohlenen Positionen werden auf der Route interpoliert und können per Klick als Wegpunkte übernommen werden.

### Rastplätze für Großfahrzeuge

Der empfohlene Punkt ist nur der Zeitpunkt, an dem ein Halt fällig wird — dort steht selten ein Parkplatz für einen Verband. Unter jedem empfohlenen Halt nennt ConvoyPlan deshalb bis zu drei **Rastplätze für Großfahrzeuge** aus einem gepflegten Verzeichnis (Autohöfe, Rastanlagen, Lkw-Parkplätze):

- **Nur davor, nie dahinter.** Gesucht wird auf den 30 km **vor** dem fälligen Punkt. Ein früherer Halt ist zulässig, ein späterer überschritte die Lenkzeit oder den Abstand der technischen Halte.
- **An der Strecke und in Fahrtrichtung.** Höchstens 3 km neben der Route; eine Rastanlage, die nur von der Gegenfahrbahn erreichbar ist, erscheint nicht.
- **Passt der Verband?** Ist bekannt, wie lang ein Fahrzeug dort sein darf, fällt ein Platz für den längsten Wagen zu kurz weg. Die Zahl der Lkw-Stellplätze steht dabei; reicht sie nicht für die Zahl der Fahrzeuge, ist sie gelb markiert — ob jedes Fahrzeug einen Lkw-Stellplatz braucht, entscheidet ihr.
- **Hier halten** legt einen Halt am Rastplatz an, mit Dauer und Grund des empfohlenen Halts. Er gilt als eigener Halt: Die Empfehlung rechnet ab ihm neu, und **Halte neu verteilen** fasst ihn nicht an.

Das Verzeichnis pflegt der Hersteller, teils aus OpenStreetMap (dann mit Quellenangabe unter der Liste). Selbst gehostete Instanzen bekommen es mit gültiger Lizenz als geprüften, signierten Stand (Admin-Bereich → **Rastplätze**); ohne gibt es die Empfehlung ohne Rastplätze. Die Angaben sind gepflegt, aber nicht amtlich — Stellplätze können belegt sein.

### Fähren

Führt die Route über eine Fähre, erkennt ConvoyPlan die Überfahrt aus den Kartendaten und zeigt sie im Tab **Route** im Block **Fähre** mit Kilometer, Länge und Dauer. Die Dauer stammt aus der Fahrplanangabe der Fährlinie in OpenStreetMap; fehlt sie oder ist sie unplausibel, wird mit 25 km/h geschätzt und „(geschätzt)" dazugeschrieben.

- **Auf See vergeht keine Lenkzeit.** Die Strecke über das Wasser zählt nicht als Fahrt; die Dauer der Überfahrt steht aber im Zeitplan und in der Ankunftszeit.
- **Kein Halt auf dem Wasser.** Wäre ein Halt während der Überfahrt fällig, liegt er am Hafen davor.
- **Die Überfahrt ist selbst ein Halt:** ab 45 Minuten als Lenkpause, ab **9 Stunden als Tagesruhe**. Das ist die reduzierte Tagesruhezeit der VO (EG) 561/2006; an Bord gilt sie nur mit **Schlafkabine** (Art. 9). Ob der Verband Kabinen gebucht hat, weiß die Planung nicht — ohne Kabine ist vor oder nach der Fähre eine Tagesruhe einzuplanen.
- Routen, die vor dieser Funktion berechnet wurden, rechnen wie bisher, bis sie neu berechnet werden.

Auch **Autozüge** (Sylt, Alpentunnel mit Verladung) erkennt ConvoyPlan, wenn die Route über sie führt.

**Fahrplan eintragen** nimmt je Überfahrt auf, was die Karte nicht weiß: Fähre oder Autozug, Name, Abfahrt und Ankunft (deutsche Zeit), bei Fähren auch Schiff und MMSI. Nach diesem Fahrplan zeigt das Tracking die Fahrzeuge, solange an Bord kein GPS ankommt ([Live-Tracking](Live-Tracking#auf-fähre-und-autozug)). Ohne Eintrag gelten Abfahrt laut Zeitplan und Dauer aus der Karte.

- Die Angaben bleiben, wenn die Route neu berechnet wird, solange sie über dieselben Häfen führt.
- **Den Zeitplan ändern sie nicht.** Soll er mit der gebuchten Abfahrt rechnen, am Hafen einen Wegpunkt mit fester Abfahrt setzen.
- Mit der **MMSI** (neunstellige Schiffskennung) erscheint ein Link zur Schiffsposition bei MarineTraffic. ConvoyPlan selbst fragt dort nichts ab.

### Nach einer Umplanung: Halte neu verteilen

Ein übernommener Halt steht dort, wo er für die Route **zum Zeitpunkt der Übernahme** fällig war. Ändert sich die Route danach — anderer Weg, weil Höhe oder Gewicht sperren, ein zusätzlicher Wegpunkt —, kann er zu spät kommen. Die Empfehlung legt dann einen neuen Halt davor, und ohne Eingreifen stünden zwei Tagesruhezeiten kurz hintereinander in der Planung.

ConvoyPlan merkt sich deshalb, welche Halte aus der Empfehlung übernommen und seitdem **nicht geändert** wurden. Passen sie nach einer neuen Berechnung nicht mehr (Abweichung mehr als etwa 15 Minuten Fahrzeit), zeigt der Tab **Route** den Hinweis **„Übernommene Halte passen nicht mehr zur Route"**, und die Halte tragen in der Wegpunktliste die Marke **„veraltet"**. **Halte neu verteilen** entfernt genau diese Halte, legt die aktuell empfohlenen an und berechnet die Route neu. Automatisch geschieht das nicht.

- Halte, die du selbst gesetzt hast, bleiben immer stehen. Das gilt auch für übernommene Halte, an denen du **Name, Art, Lage, Dauer oder Grund** geändert hast. Umsortieren und Notizen zählen nicht als Änderung.
- Übernommene Halte heißen nur noch „Technischer Halt", „Lenkpause" oder „Tagesruhezeit", ohne Kilometer im Namen. Der Kilometer galt nur für die Route von damals.
- Halte, die vor diesem Update übernommen wurden, werden erkannt, solange ihr Name noch die Form „Lenkpause (km 252.2)" hat und Dauer und Grund unverändert sind.

---

## Durchfahrtshöhen

Hat mindestens ein Fahrzeug im Verband eine **Höhe** (siehe [Fahrzeuge](Fahrzeuge)), meidet die Routenberechnung jede Unterführung, die niedriger ist als das höchste Fahrzeug. Unter welchen Höhenbeschränkungen die Route trotzdem hindurchführt, zeigt die Planungsansicht nach der Berechnung im Tab **Route**, Block **Durchfahrtshöhen**:

| Stufe | Spielraum zum höchsten Fahrzeug | Bedeutung |
|---|---|---|
| **eng – vor Ort prüfen** | unter 10 cm | Die Kartendaten sind auf 10 cm gerundet; der Spielraum kann in Wirklichkeit fehlen. |
| **knapp** | 10 bis 30 cm | Durchfahrt möglich, die Besatzungen sollten davon wissen. |
| frei | ab 30 cm | Wird erst auf Klick („+ N weitere") angezeigt. |
| **Höhe fehlt** | – | Kein Fahrzeug im Verband hat eine Höhe; dann wird auch nichts gemieden. |

In der Seitenleiste stehen **Durchfahrtshöhen** und **Gewichtsgrenzen** eingeklappt mit ihrem Befund in einer Zeile (z. B. „✓ frei“ oder „1 eng“). Gibt es etwas zu prüfen — eine enge Stelle, eine überschrittene Grenze —, klappen sie von selbst auf. Die empfohlenen Halte stehen davor, die Eckdaten des Marschverbands als Kurzzeile (Start, Tempo, Routenwahl), der Rest unter „Alle Eckdaten“.

Ein Klick auf den **Kilometer** (📍 km …) holt die Stelle auf die Karte und markiert sie mit einem roten Ring; das gilt auch für die Brücken ohne Höhenangabe und die Gewichtsgrenzen. Ein Klick auf den Ring nimmt die Markierung wieder weg.

**Abschnitte statt Punkte.** Die Kartendaten kennen eine Beschränkung je Straßenabschnitt, nicht je Schild — wo genau auf dem Abschnitt das Schild steht, weiß niemand. Reicht eine Beschränkung über mindestens 200 m, steht ihre Länge dabei („4,0 m auf 1,1 km"), und die Karte hebt die ganze Teilstrecke gelb hervor; der rote Ring sitzt an ihrem Anfang. Ein Beispiel: An der Mautstelle des Karawankentunnels gilt `maxheight=4` ab dem Ende einer Brücke für gut einen Kilometer. Ohne die Teilstrecke sah es so aus, als hätte die Brücke 4,0 m. Liste, Marschbefehl und Roadbook nennen die Länge ebenso, bei Durchfahrtshöhen und Gewichtsgrenzen.

Fahrzeuge ohne Höhenangabe zählen beim Meiden nicht mit — der Block nennt ihre Anzahl. Enge und knappe Stellen stehen zusätzlich im [Marschbefehl](Marschbefehl-Export) unter „Durchfahrtshöhen", und **jede** Stelle steht im [Roadbook](Marschbefehl-Export#roadbook-pdf) an ihrem Kilometer — auch die mit viel Spielraum, damit die Besatzung weiß, wo sie unbesorgt durchfahren kann.

### Brücken ohne Höhenangabe

Eine Brücke, an deren unterführter Straße in OpenStreetMap keine Höhe steht, kennt die Routenberechnung nicht — sie meidet sie nicht und nennt sie nicht. Deshalb sucht ConvoyPlan nach der Berechnung zusätzlich nach **Brücken, die über die Route führen** (Straßen-, Eisenbahn-, Fuß- und Radwegbrücken), und listet die ohne bekannte Höhe im selben Block unter **Brücken ohne Höhenangabe** auf, mit Kilometer, Art, Namen und einem Link zur Stelle in OpenStreetMap.

- Brücken, auf denen die Route selbst fährt, und Wege, die nur an die Route anschließen, zählen nicht.
- Brücken über Autobahn- und Kraftfahrstraßenabschnitten werden nur gezählt; aufgelistet werden sie erst auf Klick — dort kreuzt alle paar hundert Meter eine Überführung.
- Die Suche läuft über den öffentlichen OpenStreetMap-Dienst Overpass (wie die Baustellensuche) und dauert einige Sekunden. Dabei geht die Linie der Route an diesen Dienst. Ist er nicht erreichbar, steht dort „Suche fehlgeschlagen" mit der Möglichkeit, es erneut zu versuchen.
- Jede Neuberechnung verwirft das Ergebnis; gesucht wird dann neu. Beobachter sehen das Ergebnis, stoßen die Suche aber nicht an.

Fährt die Route auf einer Brücke über eine andere Brücke hinweg (etwa eine Straßenbrücke über eine Bahnbrücke am Fluss), erscheint die untere fälschlich als Brücke über der Route.

**Grenzen der Daten:** Alle Angaben stammen aus OpenStreetMap. Die Liste ist ein Hinweis, keine Freigabe — maßgeblich ist die Beschilderung vor Ort, bei Großraum- und Schwertransporten die Genehmigung. Für Routen, die vor dieser Funktion berechnet wurden, erscheint der Block erst nach einer Neuberechnung.

---

## Gewichtsgrenzen

Hat mindestens ein Fahrzeug ein **Gewicht** (siehe [Fahrzeuge](Fahrzeuge)), meidet die Routenberechnung jede Strecke mit einer Gewichtsgrenze unter dem schwersten Fahrzeug — Brücken mit Tragfähigkeitsbeschränkung genauso wie Lkw-Durchfahrtsverbote („Verbot für Fahrzeuge über 7,5 t"). Ausnahmen auf dem Zusatzzeichen gelten so:

- **Anlieger frei**: wird nicht gesperrt, sondern stark gemieden. Liegt das Ziel hinter so einer Grenze, gäbe es sonst keine Route. Führt die Route trotzdem hindurch, steht die Stelle als **über der Grenze** in der Liste — dann bitte prüfen, ob der Verband dort wirklich Anlieger ist.
- **Lieferverkehr frei**, **Forstverkehr frei**: gesperrt, ein Konvoi ist keins von beidem.

Genauso sperrt die **größte Achslast** im Verband jede Achslastgrenze darunter (Zeichen 263 „Tatsächliche Achslast", in OpenStreetMap `maxaxleload`) — ohne Ausnahme, denn für Achslasten kennt die Karte keine.

Nach der Berechnung zeigt der Block **Gewichtsgrenzen** (Tab **Route**) jede Grenze an der Route mit Kilometer und **Reserve** (Grenze minus schwerstes Fahrzeug bzw. größte Achslast); Achslastgrenzen stehen als „Achslast" darin. **Knapp** heißt eine Grenze unter 2 t Reserve beim Gewicht und unter 1 t bei der Achslast, weil die Achslast in der Karte gröber gespeichert ist. Die Stellen stehen außerdem im Marschbefehl (alles außer „frei") und im Roadbook (alle).

Findet die Routenberechnung keinen Weg, der Höhe, Gewicht und Achslast des Verbands einhält, sagt sie das mit den Werten, mit denen sie gesucht hat — dann Fahrzeugdaten, Start, Ziel und Wegpunkte prüfen.

**Grenzen der Daten:** Die Werte stammen aus OpenStreetMap; das Gewicht ist auf 0,1 t gerundet, die Achslast auf 0,5 t. Auf dem Schild gilt das *tatsächliche* Gewicht bzw. die tatsächliche Achslast, verglichen wird mit den eingetragenen Werten — wer dort die zulässigen Werte einträgt, rechnet auf der sicheren Seite. Militärische Lastklassen (MLC) kennt OpenStreetMap kaum. Maßgeblich ist die Beschilderung vor Ort, bei Schwertransporten die Genehmigung.

Nach dem Update auf diese Version baut jede Installation ihren Routing-Graphen einmal neu (die Gewichtsdaten müssen hinein); bis dahin wird ohne Gewichtsgrenzen geroutet, und der Block erscheint erst mit dem neuen Graphen.

## Lkw-Verbote und Zufahrtsbeschränkungen

Wiegt das schwerste Fahrzeug im Verband **mehr als 3,5 t**, meidet die Routenberechnung **Lkw-Durchfahrtsverbote** (Zeichen 253 „Verbot für Kraftfahrzeuge über 3,5 t", in OpenStreetMap `hgv=no`). Die Grenze von 3,5 t ist die des Verkehrszeichens — ein MTW mit 3,5 t ist kein Lkw. Verbote mit einer anderen Tonnage („über 7,5 t") stehen bei den [Gewichtsgrenzen](#gewichtsgrenzen).

- **Lkw-Verbot**: gesperrt. Ausnahme sind Servicestraßen (Zufahrten, Fahrspuren am Fähranleger oder an der Grenze): Sie werden stark gemieden, aber nicht gesperrt. Vor Fähren sind Pkw- und Lkw-Spuren oft getrennt eingetragen, und die Route läuft dann über die Pkw-Spur. Sie steht in der Liste als Lkw-Verbot; gefahren wird vor Ort die ausgeschilderte Lkw-Spur daneben.
- **Lkw-Verbot, Anlieger frei / Lieferverkehr frei / Landwirtschaft frei**: nicht gesperrt, aber stark gemieden — liegt ein Wegpunkt dahinter, gäbe es sonst keine Route.
- **Für Lkw nicht empfohlen**: leicht gemieden.

Für **jeden** Verband, auch ohne Gewicht, meidet sie **Zufahrtsbeschränkungen**: „Anlieger frei" für alle Kraftfahrzeuge (`motor_vehicle=destination`), Lieferverkehr, Kunden, Forst- und Landwirtschaftswege und Privatwege. Ein Konvoi ist keins davon. „Durchfahrt verboten" ist gesperrt.

Gemieden heißt: Gibt es einen anderen Weg, nimmt die Route ihn — auch wenn er ein paar Kilometer länger ist. Führt sie trotzdem durch so eine Stelle, steht sie im Block **Lkw-Verbote und Zufahrt** (Tab **Route**) mit Kilometer und Länge, der Block ist dann rot und aufgeklappt, und der Reiter **Route** trägt eine rote Marke. Meist ist es die Zufahrt zu einem Wegpunkt, der selbst in einem Anliegerbereich liegt (Schule in der Altstadt, Schulhof). Die Stellen stehen außerdem im Marschbefehl (unter 3., „Besondere Einzelheiten"; in der Word-Vorlage als Liste `durchfahrtsverbote`) und im Roadbook (Symbol ⊘).

**Ohne Fahrzeuggewicht** weiß ConvoyPlan nicht, ob der Verband ein Lkw ist: Lkw-Verbote werden dann nicht gemieden, sondern nur mit „Gewicht fehlt" aufgeführt. Gewicht beim schwersten Fahrzeug eintragen und die Route neu berechnen.

**Grenzen der Daten:** Die Verbote stammen aus OpenStreetMap. Zeitlich begrenzte Verbote („Mo–Fr 7–9 Uhr") kennt die Routenberechnung nicht, Verbote nur für Durchgangsverkehr mit eigener Kennzeichnung auch nicht. Maßgeblich ist die Beschilderung vor Ort.

Nach dem Update auf diese Version baut jede Installation ihren Routing-Graphen einmal neu (die Lkw-Verbote müssen hinein); bis dahin wird ohne sie geroutet, und der Block erscheint erst mit dem neuen Graphen. Bestehende Routen behalten ihren Stand — **neu berechnen**, damit sie die Verbote meiden.

## Autobahn: Baustellen und Sperrungen

Baustellen engen die Fahrstreifen oft auf 3 m oder weniger ein. ConvoyPlan prüft nach jeder Routenberechnung die Meldungen der Autobahn GmbH gegen das **breiteste** und das **schwerste** Fahrzeug im Verband (Tab **Route**, Block **Autobahn: Baustellen und Sperrungen**). Voraussetzung ist die *Breite mit Spiegeln* am [Fahrzeug](Fahrzeuge).

| Anzeige | Bedeutung |
|---|---|
| **passt nicht durch** (rot) | Fahrzeug breiter oder schwerer als erlaubt |
| **prüfen – Fahrtrichtung unklar** | überschritten, aber die Meldung nennt keine Richtung |
| **knapp** | weniger als 10 cm Spielraum |
| **Fahrzeugmaß fehlt** | keine Breite bzw. kein Gewicht erfasst |

Dazu kommen **gesperrte Fahrbahnen, Auffahrten und Abfahrten**. Eine gesperrte Rampe steht nur da, wenn deine Route sie befährt, nicht beim Vorbeifahren.

| Anzeige | Bedeutung |
|---|---|
| **gesperrt zur Durchfahrt** (rot) | zur geplanten Durchfahrtszeit gesperrt |
| **Zeitraum prüfen** | Sperrung bis 1 Stunde vor oder 3 Stunden nach der Durchfahrt, oder der Konvoi hat keine Startzeit. Viele Sperrungen gelten nur nachts. |
| **prüfen – Meldung unklar** | die Meldung sagt nicht eindeutig, was gesperrt ist |

Zum Ausweichen die Route [auf eine andere Straße ziehen](#route-auf-eine-andere-straße-ziehen) oder die Startzeit ändern und **Neu prüfen**.

- Geprüft werden nur Baustellen **auf deiner Strecke und in deiner Fahrtrichtung**, die zur geplanten Durchfahrt gelten (mit etwas Zeit davor und danach). Ohne Startzeit steht jede laufende und angekündigte Baustelle und Sperrung da.
- Wechselt eine Baustelle bis dahin in eine spätere Bauphase, sind deren Einschränkungen noch nicht bekannt. Das steht als eigener Hinweis da.
- **Neu prüfen** holt den aktuellen Stand, ohne die Route neu zu berechnen. Ändern sich Fahrzeuge oder Startzeit, meldet der Block „veraltet".
- Die Stellen stehen mit ihrem Stand auch im Marschbefehl (unter 3., „Besondere Einzelheiten"; in der Word-Vorlage als Liste `baustellen`) und im Roadbook (Symbol ⚒, Sperrungen ⊘).

> **Nur eine Warnung, und nur für Bundesautobahnen.** Die Route weicht nicht von selbst aus. Für Bundes- und Landesstraßen gibt es keine bundesweiten Daten. Kurzfristige Baustellen und Sperrungen werden oft erst wenige Tage vorher gemeldet: kurz vor dem Abmarsch neu prüfen. Maßgeblich ist die Beschilderung vor Ort.

## Keine Route gefunden: Punkt nicht erreichbar

Gesperrte Straßen umfährt die Routenberechnung von selbst. „Keine Route gefunden" heißt deshalb: zu mindestens einem Punkt gibt es **überhaupt keinen** erlaubten Weg — typisch ist ein Wegpunkt auf einem Schulgelände oder in einer Altstadt, deren Zufahrten alle eine Gewichtsgrenze ohne „Anlieger frei", ein Lkw-Verbot oder eine zu niedrige Brücke haben.

ConvoyPlan sucht dann selbst nach dem Grund und nennt ihn: welcher Punkt (Start, Ziel oder Wegpunkt), welche Sperre (Höhe, Gewicht, Achslast, Lkw-Verbot, Zufahrtsverbot, Kartengebiet) und wie hoch die Grenze ist. Zu jedem Punkt gibt es drei Knöpfe:

- **Sperre zeigen** — die Stelle auf der Karte, vor der der Verband stehen bleiben müsste.
- **An erreichbare Stelle verschieben** — der Punkt rückt an die nächste Stelle, die der Verband regulär erreicht (meist die Einmündung vor der Sperre, also die Straße vor der Schule), und die Route wird neu berechnet.
- **Ausnahme (Sondergenehmigung)** — für Fälle, in denen der Verband trotzdem hinein darf: eine Ausnahmegenehmigung, „Lieferverkehr frei" auf dem Schild, das in OpenStreetMap fehlt, oder eine Absprache vor Ort. Nach einer Rückfrage gibt ConvoyPlan **nur den kürzesten Weg** zum Punkt frei; hinaus geht es **auf demselben Weg**. Alle anderen Sperren gelten weiter — die Route nutzt die Ausnahme nicht als Abkürzung. Die Ausnahme wirkt nur, wenn es ohne sie nicht geht, und steht im Protokoll der Organisation.

Gegen eine **zu niedrige Brücke** und das **Kartengebiet** gibt es keine Ausnahme — dort bleibt nur das Verschieben. Eine gesetzte Ausnahme steht als Marke **Ausnahme** am Wegpunkt (bei Start und Ziel im Reiter **Plan**) und lässt sich dort mit ✕ wieder entfernen. Die Stelle selbst erscheint nach der Berechnung wie gewohnt bei den [Gewichtsgrenzen](#gewichtsgrenzen) bzw. bei den Lkw-Verboten, als überschritten.

**Wichtig:** Die Ausnahme in ConvoyPlan ersetzt keine Genehmigung. Wer sie setzt, bestätigt, dass die Zufahrt erlaubt ist; maßgeblich bleiben Genehmigung und Beschilderung vor Ort.

---

## Linksabbiegen über Gegenverkehr

Biegt die Route von einer Nebenstraße **links über den Gegenverkehr** auf eine Bundesstraße oder Kraftfahrstraße ab, steht die Stelle im Block **↰ Linksabbiegen** (Tab **Route**) mit Kilometer und Straße. Das ist kein Fehler der Route — sie ist dort oft die kürzeste —, aber ein langer Verband braucht an so einer Einmündung eine große Lücke im Gegenverkehr. Gemeldet war die Einmündung der Römerkesselstraße auf die B 17 bei Fuchstal; ein paar hundert Meter weiter liegt ein Anschluss mit Abbiegespur.

- **Was nicht gemeldet wird:** das Auffahren über eine Rampe (Anschlussstelle), Linksabbiegen *von* der Bundesstraße weg und alles auf Straßen unterhalb der Bundesstraße.
- **Meiden:** Der Knopf **Meiden** neben einer Stelle speichert die Kreuzung beim Konvoi und berechnet die Route neu, ohne den Reiter zu wechseln. Danach steht einmal da, was die neue Route kostet („Neue Route: +1,5 km, +1 min"). Gemieden werden die **Nebenstraßen** an dieser Kreuzung (60 m um den Punkt) — in beide Richtungen: die Zufahrt auch geradeaus und nach rechts, nicht nur das Linksabbiegen, und ebenso das Abbiegen von der Bundesstraße hinein. Die Bundesstraße selbst bleibt frei. Liegt ein Wegpunkt oder das Ziel in dieser Nebenstraße, fährt die Route trotzdem dorthin, notfalls über die gemiedene Kreuzung; sie steht dann als „ließ sich nicht umfahren“ da.
- **Wieder zulassen:** Unter **Gemieden** steht jede gespeicherte Kreuzung; **Wieder zulassen** nimmt sie heraus und rechnet neu.
- **Ließ sich nicht umfahren:** Liegt ein Wegpunkt dahinter oder gibt es keinen anderen Weg, nimmt die Route die Stelle trotzdem; sie steht dann rot mit „ließ sich nicht umfahren" da.
- **Ampeln** kennt die Routenberechnung nicht: Eine Kreuzung mit Ampel steht ebenfalls im Block. Ob man sie meidet, entscheidet, wer die Strecke kennt.

Die Stellen stehen auch im Marschbefehl (unter 3., „Besondere Einzelheiten"; in der Word-Vorlage als Liste `linksabbieger`) und im Roadbook (Symbol ↰). Bestehende Routen zeigen den Block erst nach dem **Neuberechnen**; ein neuer Routing-Graph ist dafür nicht nötig.

---

## Leitstellen & Kanalwechsel

Führt die Route durch Bereiche verschiedener Leitstellen, werden automatisch **Kanalwechsel-Punkte** berechnet:

- Position (Koordinaten + Streckenkilometer)
- Name der Leitstelle, Anrufgruppe
- Zu aktivierende Zusatzkanäle

Diese Angaben erscheinen im PDF-Marschbefehl und in der Routenansicht.

---

## Konvoi aktivieren und abschließen

Ein neuer Konvoi steht auf *In Planung*. Zur Abfahrt schalten ihn *Admin* oder *Planer* mit **▶ Konvoi aktivieren** auf *Aktiv*, nach der Ankunft mit **⏹ Konvoi abschließen** auf *Abgeschlossen*. Die Knöpfe stehen in der Planung im Reiter **Export** unter *Live-Tracking* und in der Tracking-Ansicht oben in der Seitenleiste.

Daran hängt mehr als die Beschriftung:

| Funktion | Bei aktivem Konvoi |
|---|---|
| [Tracker](Tracker#wann-ein-tracker-sendet) | senden ihre Position |
| [Fahrtaufzeichnung](#gefahrene-strecke-aufzeichnen) | speichert die gefahrene Strecke, wenn sie eingeschaltet ist |
| [Aktionsseite](Aktionsseite) | zeigt Position, Strecke und Fotos; in Planung gilt der Konvoi dort als noch nicht losgefahren. Abschließen nimmt den Verlauf nicht von der Seite |

**Erinnerung zur Startzeit:** Ist die Startzeit erreicht und der Konvoi noch in Planung, erscheint in der Planung und in der Tracking-Ansicht der Hinweis *Abmarschzeit erreicht* mit dem Knopf **▶ Konvoi aktivieren**. Er kommt immer, bei *Admin* und *Planer*, und in der Planung auch für Konvois, die gerade nicht ausgewählt sind. Er bleibt bis zum Aktivieren, höchstens 24 Stunden. Hat sich die Abfahrt verschoben, ändere die Startzeit.

**Automatisch aktivieren:** Mit **Zur Startzeit automatisch aktivieren** schaltet der Server den Konvoi zur Startzeit selbst aktiv, auch wenn niemand ConvoyPlan geöffnet hat. Den Haken gibt es beim Anlegen, unter **✎ Bearbeiten** und bei den Knöpfen zum Aktivieren. Dazu gilt:

- Der Konvoi braucht eine Startzeit in der Zukunft. Sie zählt als deutsche Zeit.
- Der Haken gilt für eine Abfahrt. Sobald der Konvoi aktiv ist, geht er aus; nach **↩ Zurück in Planung** setzt du ihn bei Bedarf neu.
- Verschiebt sich die Abfahrt, ändere die Startzeit **vorher**. Sonst senden Tracker und läuft die Fahrtaufzeichnung schon auf dem Hof.
- War der Server zur Startzeit nicht erreichbar, holt er das Aktivieren bis zu einer Stunde lang nach. Danach erinnert nur noch der Hinweis.
- Abgeschlossen wird ein Konvoi immer von Hand.

Ein abgeschlossener Konvoi lässt sich wieder aktivieren. **↩ Zurück in Planung** setzt ihn ganz zurück – während einer Fahrt mit Aktionsseite nicht verwenden, die öffentliche Strecke beginnt danach von vorn.

---

## Gefahrene Strecke aufzeichnen

Nach einem Marsch zeigt ConvoyPlan auf Wunsch, welchen Weg die Fahrzeuge tatsächlich genommen haben – neben der geplanten Route. Gedacht ist das für die Nachbereitung („Wo wichen wir ab, wo standen wir?") und als Dokumentation. Die Aufzeichnung ist **standardmäßig aus** und gilt je Konvoi.

**Einschalten:** Im Reiter **Plan** den Schalter **Fahrt aufzeichnen** setzen (Rollen *Admin* und *Planer*; eine angebundene KI kann ihn über die [KI-Schnittstelle](MCP-Server) ebenso setzen, das Audit-Log nennt dann die Quelle `mcp`). Gespeichert wird nur, solange der Konvoi **aktiv** oder **laufend** ist und ein Fahrzeug seine Position sendet – ein Fahrzeug ohne Sender hat keine Linie. Fahrer sehen dabei dauerhaft den Hinweis „Fahrt wird aufgezeichnet". Ausschalten beendet die Aufzeichnung, löscht aber nichts.

**Die Karte:** Der Knopf **Gefahrene Strecke** blendet je Fahrzeug eine gestrichelte Linie in der Fahrzeugfarbe ein und dazu, dünn und grau gepunktet, die **Route, die zur Fahrt galt** (bei Umplanung jede Fassung) – neben der aktuellen Route, die danach neu berechnet worden sein kann. Wo länger als zehn Minuten keine Position ankam, ist die Linie unterbrochen – es wird nichts überbrückt. In der Tracking-Ansicht (am Telefon im Kartenmenü „⋯") wächst die Linie live mit.

**Geplant gegen gefahren:** Verglichen wird mit der Route, die **zur Fahrt** galt, nicht mit der später berechneten. Wird die Route im laufenden Marsch neu berechnet, merkt sich ConvoyPlan die neue Fassung mit Zeitpunkt; nach dem Abschluss entstehen keine mehr.

**Exporte** (Exportbereich der Planung, Abschnitt „Fahrtaufzeichnung"):

- **Fahrt (GPX):** ein Track je Fahrzeug mit Zeitstempeln, die geplante Route als Track „Geplant" (bei Umplanung je Fassung einer, mit Datum und Uhrzeit ihres Beginns, z. B. „Geplant (ab 14.12. 09:00)") und die Wegpunkte.
- **Fahrtbericht (PDF):** Karte geplant gegen gefahren, je Fahrzeug seine Farbe (als Farbfeld, wie auf der Karte), Zeitraum, gefahrene gegen geplante Strecke und Dauer (von der ersten bis zur letzten Position, Lücken eingeschlossen), die **Halte** (Stillstand ab fünf Minuten, mit dem nächsten geplanten Wegpunkt), die **Abweichungen** (mehr als 300 m von der geplanten Route entfernt, über mindestens einen Kilometer) und die Umplanungen.

**Löschen:** **Aufzeichnung löschen** (nur *Admin*) entfernt Punkte und Plan dieses Konvois. Sonst löscht ConvoyPlan automatisch nach der Frist der Organisation (Org-Admin → GPS-Freigaben, 7 bis 730 Tage, Vorgabe 90), gezählt ab dem **letzten** Punkt der Fahrt.

**Gut zu wissen:**

- Positionen vom **Fahrer-Link** tragen die Zeit, zu der sie bei ConvoyPlan **ankamen**. Im Funkloch gepufferte Positionen erscheinen deshalb zeitlich gestaucht am Ende der Lücke; der Bericht weist darauf hin. Fest eingebaute [Tracker](Tracker) senden ihre GNSS-Zeit; ihre Bündel nach einem Funkloch werden auch noch bis 24 Stunden nach dem Abschließen des Konvois eingeordnet, sofern die Fixes vor dem Abschluss entstanden.
- Ansehen und Exportieren dürfen nur *Admin* und *Planer*. Beobachter, Fahrer und Links (Fahrer-, Lese- und Share-Link) sehen nur den Hinweis, nie die Strecke; auch die KI-Schnittstelle liest sie nicht.
- Die Knöpfe „Gefahrene Strecke" und die Exporte erscheinen, wenn aufgezeichnet wird oder Punkte gespeichert sind – auch bei einem Konvoi, der zurück in die Planung gesetzt wurde. Ein Konvoi, der nie aufgezeichnet hat, zeigt sie nicht.
- Die Begleit-App zeigt den Hinweis „Fahrt wird aufgezeichnet" erst nach ihrem nächsten Update; aufgezeichnet wird trotzdem.
- Wird ein Fahrzeug nach dem Marsch aus dem Pool gelöscht, bleibt seine Strecke mit Name und Farbe bis zum Ablauf der Frist erhalten.

---

## Unterkonvois

Konvois können hierarchisch strukturiert werden. Ein **Übergeordneter Konvoi** kann mehrere **Unterkonvois** enthalten, die jeweils eigenständige Routen und Fahrzeuglisten haben.

---

## Konvoi teilen

Fährt ein Teil des Konvois unterwegs woanders hin, wird daraus mit **Konvoi teilen** eine eigene Gruppe mit eigenem Ziel,
eigener Route, eigenem Zeitplan und eigenen Alarmen. Das geht vor der Abfahrt, während der Fahrt und auch nachträglich,
wenn die Fahrzeuge längst abgebogen sind. Teilen dürfen die Rollen Admin und Planer.

1. Konvoi auswählen und **Konvoi teilen** öffnen (auch im Kontextmenü des Konvois).
2. Name und Ziel der neuen Gruppe eintragen und die Fahrzeuge ankreuzen, die mitgehen. Mindestens eines muss bleiben.
3. **Gemeinsame Wegpunkte** prüfen. Vorausgewählt ist, was die gewählten Fahrzeuge schon hinter sich haben. Ohne bekannte
   Position ist nichts vorausgewählt.
4. **Teilen**. Danach berechnet ConvoyPlan die Route der neuen Gruppe: vom gemeinsamen Start über die gewählten Wegpunkte
   zum neuen Ziel. Gelingt das nicht, bleibt die Teilung bestehen; Ziel oder Wegpunkte lassen sich danach ändern.

Status, Stärke, Betriebsstoff, Quittungen, letzte Position und die bisher gefahrene Strecke gehen mit. Der Marschbefehl
wird übernommen. War der Spitzenführer unter den gewählten Fahrzeugen, weist ConvoyPlan darauf hin; einen neuen
bestimmst du selbst.

**Der Fahrer-Link gilt für alle weiter.** Niemand muss einen neuen Link öffnen, siehe
[Live-Tracking → Wenn sich der Konvoi teilt](Live-Tracking#wenn-sich-der-konvoi-teilt).

**Falsch geteilt?** Mit **In andere Gruppe verschieben** und **Nur verschieben** kommt ein Fahrzeug zurück. Sind alle zurück, kannst du die leere
Gruppe löschen. Ist der ursprüngliche Konvoi schon abgeschlossen, muss er dafür zuerst wieder aktiv werden.

Gut zu wissen:

- Der ursprüngliche Konvoi lässt sich mehrmals teilen, eine Gruppe selbst nicht.
- Ein Fahrzeug steht immer nur in einer Gruppe.
- Den ursprünglichen Konvoi kannst du nicht löschen, solange eine Gruppe unterwegs ist oder auf einer Aktionsseite steht.
- Auf der öffentlichen Aktionsseite ergänzt nur ein Org-Admin die Gruppe, siehe
  [Aktionsseite → Wenn sich der Konvoi teilt](Aktionsseite#wenn-sich-der-konvoi-teilt).

### Gruppen wieder zusammenführen

Treffen sich die Gruppen wieder, etwa auf dem Rückweg, holst du sie mit **Gruppen zusammenführen** zurück. Der Knopf steht im
Reiter **Plan** am ursprünglichen Konvoi und an der Gruppe, auch im Kontextmenü. Beide Konvois dürfen nicht abgeschlossen sein.

**Wann:** Am besten, wenn sich die Fahrzeuge treffen, nicht schon bei der Abfahrt der Gruppe. Ab diesem Moment fahren
alle in einem Konvoi mit einer Route, und die Strecke der Gruppe endet dort.

1. **Fahrzeuge** prüfen. Wer noch nicht da ist, wird abgewählt; die Gruppe bleibt dann mit ihm bestehen.
2. **Treffpunkt** eintragen, wenn er als Wegpunkt in der Route stehen soll.
3. **Ziel des Konvois** wählen: zurück zum Start, unverändert oder ein anderes. Bei einem neuen Ziel wird das bisherige zum
   Wegpunkt davor; gefahrene Wegpunkte bleiben.
4. **Marschfolge** wählen: hinten anhängen oder wie vor der Teilung. Bei Gruppen, die vor diesem Update entstanden, geht nur das Erste.
5. **Zusammenführen**. Danach berechnet ConvoyPlan die Route des Konvois neu.

- Die Gruppe bleibt mit ihrer Strecke als **zusammengeführt** in der Liste stehen. Wieder aktivieren lässt sie sich nicht;
  löschen, auch nach teilweiser Rückkehr, erst, wenn der ursprüngliche Konvoi auf keiner Aktionsseite mehr steht.
- Hat der Konvoi schon einen Spitzenführer oder Schließenden, verliert der aus der Gruppe diese Funktion.
- **Rückgängig** steht eine Stunde lang im Reiter **Plan**. Es stellt Ziel, Wegpunkte, Route und Marschfolge wieder her und geht nicht
  mehr, sobald jemand etwas daran geändert hat.
- Verschiebst du ein Fahrzeug aus der Gruppe zurück, fragt ConvoyPlan, ob es von ihrer Fahrt zurückkommt oder nur falsch
  zugeordnet war. Nur beim Zusammenführen bleibt die Strecke der Gruppe auf der Aktionsseite und in der Bilanz richtig.
- Im Fahrtbericht des Konvois steht für die Zeit dazwischen „in Gruppe …“ statt einer Lücke ohne Erklärung; die Strecke steht im
  Bericht der Gruppe.

### Teilungen schon vor der Abfahrt planen

Steht vorher fest, dass ein Teil des Verbands unterwegs abbiegt und später zurückkommt, planst du beides mit:

1. Im Reiter **Wegpunkte** am Wegpunkt der Teilung auf **⑂** tippen (oder im Kontextmenü **Hier teilen…**). Er muss schon einen
   Platz auf der Strecke haben, sonst zuerst die Route berechnen.
2. **Name**, **Fahrzeuge** und **Ziel der Gruppe** eintragen. Die Fahrzeuge lassen sich auch später ergänzen.
3. **Treffpunkt** wählen: ein späterer Wegpunkt des Konvois, ein anderer Ort oder keiner. Ein neuer Ort kommt ans Ende der
   Wegpunkte; zieh ihn an die richtige Stelle.
4. **Speichern**. ConvoyPlan berechnet die Strecke des Konvois und die der Gruppe. Die Karte zeigt beide in verschiedenen Farben.

Danach gilt:

- Die Fahrzeuge bleiben bis zur Teilung im Konvoi, mit einem Abzeichen **⑂ Gruppe** in der Marschfolge.
- Die Gruppe steht als **(geplant)** in der Konvoiliste. Dort planst du ihre Halte. Abfahrt, Teilungspunkt und Treffpunkt kommen
  aus dem Konvoi und lassen sich nur dort ändern.
- **Am Treffpunkt wartet, wer zuerst da ist.** Der Zeitplan nennt die Wartezeit und schiebt alles danach. Hat der Treffpunkt eine
  feste Abfahrt, bleibt sie; kommt jemand später an, steht dort eine Warnung.
- Der Konvoi wird mit den Maßen **aller** Fahrzeuge berechnet, die noch zurückkommen. Auf seinem Stück ohne die Gruppe kann dadurch
  ein Umweg dabei sein; der Reiter **Route** nennt nach der Teilung das Fahrzeug, das ihn verursacht.
- Teilungs- und Treffpunkt lassen sich nicht löschen und nicht so umsortieren, dass der Treffpunkt vor der Teilung läge. Mit
  **Teilung entfernen** geht die Planung der Gruppe verloren, der Konvoi bleibt. Nach der Teilung bleibt der Teilungspunkt stehen.
- Änderst du danach die Fahrzeuge so, dass die Planung nicht mehr aufgeht, steht das als Hinweis an der Teilung.
- Ein Wiederherstellungspunkt bringt Konvoi und Gruppe zurück, aber nicht die geplante Teilung.
- Marschbefehl, Word-Vorlage, Roadbook und GPX nennen Teilungen und Treffpunkte. Die Gruppe hat einen eigenen Ausdruck ab dem
  Teilungspunkt.

**Unterwegs:** War ein Fahrzeug des laufenden Konvois am Teilungspunkt (500 m), fragen Planung und Tracking-Ansicht Admins und
Planer, ob jetzt geteilt werden soll. Im Dialog lassen sich andere Fahrzeuge wählen als geplant. **Später** fragt auf diesem Gerät nach 15 Minuten
wieder. Am Treffpunkt (1 km) kommt dieselbe Frage zum Zusammenführen, sobald Konvoi und Gruppe dort sind. Von Hand geht beides
jederzeit: **Jetzt teilen** am Wegpunkt, **Gruppen zusammenführen** im Reiter **Plan**.

**Automatisch teilen und zusammenführen** schaltest du im Dialog der Teilung oder über der Wegpunktliste ein. Es gilt für den ganzen
Konvoi und ist aus, solange du nichts einstellst. Damit nichts aus Versehen geschieht, gilt es strenger als die Nachfrage:

- **Geteilt** wird, wenn ein vorgemerktes Fahrzeug über 2 km auf dem Weg der Gruppe und zugleich über 2 km neben der Route des Konvois
  ist, zwei Positionen hintereinander. Vorher muss jemand am Teilungspunkt gewesen sein. Es gehen alle vorgemerkten Fahrzeuge, auch wenn eines gerade nichts sendet.
- **Zusammengeführt** wird, wenn **alle** Fahrzeuge der Gruppe und mindestens eines des Konvois fünf Minuten lang höchstens 1 km vom
  Treffpunkt entfernt sind, alle mit Positionen der letzten zehn Minuten. Schweigt eines oder ist es zurückgeblieben, bleibt es bei
  der Nachfrage, und du wählst im Dialog, wer zurückkommt.
- Es braucht einen laufenden Konvoi und berechnete Strecken. Bei freigegebener Bilanz geschieht nichts.
- Danach steht in Planung und Tracking-Ansicht, was geschah, mit **Rückgängig**. Derselbe Punkt löst danach nicht noch einmal aus.

**Eine Teilung zurücknehmen** geht eine Stunde lang, auch nach einer Teilung von Hand: **Rückgängig** im Hinweis oder an der Teilung
in der Wegpunktliste. Die Gruppe ist dann wieder geplant, ihre Fahrzeuge stehen im Konvoi wie zuvor. Es geht nicht mehr, wenn die Gruppe abgeschlossen
oder die Gruppe oder die Marschfolge inzwischen geändert ist, schon Fahrzeuge zurück sind oder es Fotos zur Gruppe auf der Aktionsseite gibt.
Bei mehreren Teilungen nimmst du die jüngste zuerst zurück.

Auf einer Aktionsseite erscheint eine geplante Gruppe erst nach der Teilung und mit der Verzögerung der Seite, auch wenn ihr
Eintrag schon angelegt ist.

## Nächste Schritte

- [Fahrzeuge hinzufügen →](Fahrzeuge)
- [Marschbefehl exportieren →](Marschbefehl-Export)
