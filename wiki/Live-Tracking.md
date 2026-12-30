# Live-Tracking

## Übersicht

ConvoyPlan verfolgt alle Fahrzeuge eines Konvois in Echtzeit über eine
WebSocket-Verbindung. Fahrer übermitteln ihre GPS-Position und ihren Status,
Planer und Beobachter sehen beides live auf der Karte. Die Positionen werden
zusätzlich **auf die geplante Route projiziert** – daraus leitet ConvoyPlan
Wegpunkt- und Leitstellenmeldungen sowie die Verspätungsprognose ab.

<p align="center">
  <img src="https://raw.githubusercontent.com/RettTechSolutions/ConvoyPlan/main/docs/diagrams/live-tracking.svg" alt="Datenfluss: Fahrzeuge senden Position an den WebSocket-Hub, der sie live an alle Beteiligten verteilt" width="880">
</p>

Zugang zur Tracking-Ansicht gibt es auf zwei Wegen:

- **Angemeldet** über den Konvoi im Portal (Rollen Admin, Planer, Fahrer, Beobachter)
- **Ohne Login** über einen [Tracking-Link](Teilen) – als *Viewer* (nur ansehen)
  oder als *Fahrer* (darf Position und Status senden)

---

## Tracking als Fahrer starten

1. Konvoi öffnen → Reiter **Tracking** (bei einem Fahrer-Link: direkt der Block
   **„Meine Position (Fahrer)"** oben in der Ansicht)
2. Das eigene Fahrzeug aus der Liste wählen
3. **Tracking starten** – der Browser fragt nach der Standortfreigabe
4. Freigabe bestätigen

Die Position wird danach vom Browser gemeldet, sobald sie sich ändert
(`watchPosition` mit hoher Genauigkeit); zwischengespeicherte Ortungen bis zu
5 Sekunden Alter werden akzeptiert.

> **GPS erfordert HTTPS.** Ohne gesicherte Verbindung bietet der Browser keine
> Standortbestimmung an; ConvoyPlan weist darauf hin und schaltet auf den
> manuellen Modus um.

### Manueller Modus

Ohne GPS-Signal oder ohne Standortfreigabe:

1. Auf der Karte auf die aktuelle Position tippen
2. Die gemeldete Position wird manuell gesetzt und übertragen

---

## Den Link weitergeben (QR)

In jeder Tracking-Ansicht steht in der Seitenleiste **📱 Link weitergeben (QR)** —
bei einem Fahrer-Link heißt derselbe Knopf **📱 Link für Mitfahrer (QR)**.
Aufgeklappt zeigt er den QR-Code der geöffneten Adresse, zum Abscannen vom
Nachbargerät, dazu **PNG herunterladen** und **Drucken**. Niemand muss eine
achtstellige Zeichenfolge diktieren.

Was der Code bedeutet, hängt an der Rolle des Links — dass es ihn gibt, nicht:

| Rolle | Wer ihn scannt … |
|---|---|
| **Nur ansehen** (Viewer) | sieht denselben Verband live: Positionen, Status, Zeitplan. Senden kann er nichts. |
| **Fahrer** | kann zusätzlich ein Fahrzeug wählen und Position und Status senden. |

> **Der Code *ist* der Link.** Bei einem Fahrer-Link gibt er damit Schreibzugriff
> weiter — nur an die eigene Besatzung, nicht an Umstehende. Ist der Link
> passwortgeschützt, braucht der Empfänger zusätzlich das Passwort; es steckt
> **nicht** im QR-Code und auch nicht auf dem Ausdruck, sondern ist getrennt
> mitzuteilen. Der Hinweis in der Ansicht sagt beides an Ort und Stelle.

---

## Ein Fahrzeug, ein Gerät

Wer ein Fahrzeug wählt — in der Begleit-App, über den Fahrer-Link im Browser
oder in der angemeldeten Tracking-Ansicht —, **belegt** es. Auf allen anderen
Geräten steht es danach in der Fahrzeugwahl mit dem Zusatz **„belegt"** und lässt
sich nicht mehr wählen. So senden nie zwei Geräte für dasselbe Fahrzeug, und die
Karte springt nicht zwischen zwei Standorten.

Frei wird ein Fahrzeug,

- sobald das Gerät ein anderes Fahrzeug oder keins mehr wählt, die Seite schließt
  oder den Konvoi verlässt,
- nach **fünf Minuten**, in denen von diesem Gerät nichts mehr kam — etwa nach
  einem leeren Akku. Ein kurzes Funkloch gibt es **nicht** frei,
- sofort, wenn die Führung für das Fahrzeug **„GPS-Freigabe zurücksetzen"** wählt.

War ein anderes Gerät schneller, nimmt die Ansicht die Wahl zurück und sagt es:
*„Dieses Fahrzeug sendet bereits von einem anderen Gerät."* Dann ein anderes
Fahrzeug wählen oder die Besatzung fragen, wer schon sendet.

Hält die Begleit-App ein Fahrzeug von **zwei Telefonen** (das zweite als
GPS-Reserve), steht in der Fahrzeugwahl **„belegt (2 Geräte)"**. Die Browser-Ansichten
bleiben Erstgerät: Sie lassen sich auch dann nicht auf ein solches Fahrzeug wählen.

> Ältere Fassungen der Begleit-App kennen die Belegung noch nicht. Sie werden
> nicht abgewiesen, und was sie senden, belegt das Fahrzeug für alle anderen —
> sie selbst sehen aber nicht, welche Fahrzeuge schon vergeben sind.

---

## Fahrzeugstatus melden

Die Kurz-Stati liegen im Reiter **Status** unter **„Mein Status"** (ein Fahrzeug
muss vorher gewählt sein). Sie dienen der knappen Verständigung zwischen
Fahrzeugen und Konvoiführung:

| Status | Farbe | Bedeutung |
|--------|-------|-----------|
| ○ **Geplant** | grau | Fahrzeug ist noch nicht gestartet |
| ▶ **Unterwegs** | blau | Fahrzeug befindet sich auf der Route |
| ✓ **Angekommen** | grün | Fahrzeug hat das Ziel erreicht |
| ⏸ **Techn. Halt** | gelb | Halt angefordert (Panne, Pause, Nachtanken) |
| ⚠ **Ausfall/Störung** | rot | Fahrzeug fällt aus oder ist eingeschränkt |

**Techn. Halt** und **Ausfall/Störung** werden zusätzlich abgestuft, damit die
Führung ohne Rückfrage weiß, wie dringend die Lage ist:

| Status | Stufen |
|---|---|
| Techn. Halt | *Standard* · *Dringend* · *Sehr dringend* |
| Ausfall/Störung | *Totalausfall – sofort halten* · *Eingeschränkt – in Sicherheit fahren* |

Zu beiden lässt sich eine kurze Bemerkung mitgeben (max. 200 Zeichen), etwa
„Bio-Pause" oder eine Beschreibung des Defekts.

> Ältere Konvois können noch den früheren Status *Verspätet* (`delayed`)
> tragen; er wird als *Unterwegs* angezeigt. Verspätung wird nicht mehr von
> Hand gemeldet, sondern aus der Position berechnet – siehe unten.

---

## Mannschaftsstärke melden

Unter den Status-Schaltflächen steht **Mannschaftsstärke melden** mit drei
Feldern — *Führer*, *Unterführer*, *Mannschaften*. Die Gesamtzahl rechnet
ConvoyPlan selbst; gemeldet wird erst auf Knopfdruck, Zwischenstände bleiben im
Fahrzeug. Geschrieben wird die Stärke in der üblichen Notation:

```
0/1/8//9
│ │ │   └─ Gesamt (gerechnet)
│ │ └───── Mannschaften
│ └─────── Unterführer
└───────── Führer
```

Die Führung sieht die Meldung neben dem Fahrzeug in der Liste, dazu die
**Verbandsstärke** als Summe über alle Fahrzeuge.

### Eine Funkmeldung nachtragen

Nicht jede Besatzung hat den Fahrer-Link offen — durchgegeben wird die Stärke
dann über Funk. In der angemeldeten Tracking-Ansicht trägt die Führung sie
nach: im Reiter **Fahrzeuge** auf das **✎** neben der Stärke des Fahrzeugs,
Zahlen eintragen, **Stärke eintragen**. Die Meldung steht sofort bei allen
offenen Ansichten.

Wer selbst in einem Fahrzeug sitzt und die Ansicht angemeldet offen hat, meldet
seine eigene Stärke im Reiter **Status** unter *Mannschaftsstärke melden* —
für das Fahrzeug, das oben unter *Meine Position* gewählt ist.

Beides braucht mindestens die Rolle **Fahrer**; ein *Beobachter* sieht die
Stärke, kann sie aber nicht setzen. Wessen Meldung es war, hält ConvoyPlan
nicht fest — eingetragen ist eingetragen.

Die Felder starten bei einer bereits gemeldeten Stärke, damit sich eine
Korrektur nicht neu tippen lässt, sonst bei null — **nie** beim Soll: eine
vorausgefüllte Planzahl wird im Einsatz bestätigt statt gezählt.

Zwei Dinge hält die Anzeige auseinander:

- **Noch nichts gemeldet** steht als `–/–/–` da und zählt nicht in die Summe;
  darunter steht, wie viele Fahrzeuge noch offen sind.
- **`0/0/0//0`** ist eine Meldung — das Fahrzeug fährt unbesetzt.

Ist im Marschbefehl eine **Sollstärke** geplant (Planung → *Im Verband* →
*Sollstärke*), steht sie klein daneben, und eine Abweichung wird hervorgehoben.
Das Soll ändert nur die Planung, nie die Meldung der Besatzung.

> Die Stärke ist eine Zahl, kein Name: ConvoyPlan speichert zu keiner Meldung,
> **wer** an Bord ist.

---

## Betriebsstofflage

Die Besatzung meldet über die **Companion-App** (Reiter *Melden*), wie es um
den Kraftstoff steht: **Füllstand** in Prozent, dazu auf Wunsch **Verbrauch**
(l/100 km) und **Tankvolumen** (l). In der Fahrzeugliste steht dann neben der
Stärke ein **⛽** mit dem Füllstand; der Tooltip nennt Liter im Tank, Verbrauch
und die **Reichweite**. Ab 25 % wird die Anzeige gelb.

Lässt die Meldung Tank oder Verbrauch offen, rechnet die Reichweite mit den
**Stammdaten** des Fahrzeugs und sagt das dazu. Umgekehrt ändert eine Meldung
die Stammdaten nicht: Die Planung der Tankstopps rechnet weiter mit dem, was am
Fahrzeug eingetragen ist.

Bei **E-Fahrzeugen** steht statt ⛽ ein **🔌** mit dem gemeldeten Ladestand.
Kapazität und Verbrauch kommen dabei aus den kWh-Stammdaten des Fahrzeugs
(Akkukapazität, Verbrauch je 100 km); der Tooltip nennt Ladestand, kWh im Akku
und Reichweite — in kWh gerechnet, nicht in Litern. Liter, die eine Meldung für
ein E-Fahrzeug trüge, zählen nicht mit.

Ohne Meldung steht nichts da. Eine neue Meldung ersetzt die vorige ganz; ein
leerer Tank (0 %) ist eine Meldung und keine Lücke.

### Eine Funkmeldung nachtragen

Meldet eine Besatzung ihren Füllstand über Funk, trägt die Konvoiführung ihn
nach: im Reiter **Fahrzeuge** auf das **✎** neben dem Fahrzeug — dasselbe Feld,
in dem auch die Stärke nachgetragen wird. Tank und Verbrauch stehen aus der
letzten Meldung oder aus den Stammdaten schon drin; meist genügt ein Griff auf
**¼**, **½**, **¾** oder **Voll** und **Betriebsstoff eintragen**. Die Meldung
steht sofort bei allen Beteiligten, auch in der Companion-App.

Wie bei der Stärke braucht es dafür mindestens die Rolle **Fahrer**; ein
Beobachter sieht die Lage, kann sie aber nicht setzen.

## Alarm bei technischem Halt und Ausfall

Fordert ein Fahrzeug einen technischen Halt an oder meldet einen Ausfall,
erhalten **alle verbundenen Tracking-Clients** sofort einen Alarm:

- Ein Banner über der Karte mit Fahrzeug, Art, Stufe und Bemerkung
- Ein akustisches Signal und – auf Mobilgeräten – Vibration; bei einem Ausfall
  dringlicher als bei einem Halt
- In der Tracking-Ansicht springt **Anzeigen** in den Reiter **Status**,
  **Quittieren** (✕) quittiert; im Fahrer-Link quittiert **Quittieren**, und ✕
  blendet das Banner nur aus

Das gilt für die angemeldete Tracking-Ansicht **und für den Fahrer-Link** im
Browser. Im Fahrer-Link stehen die Alarme im Reiter **Fahrzeuge** ganz oben unter
**Alarme**, in der Tracking-Ansicht im Reiter **Status** unter **Meldungen**;
**Alle quittieren** räumt dort alles gesammelt ab. Quittierte Meldungen
bleiben bis zur Erledigung sichtbar. Der Alarm des eigenen Fahrzeugs steht im
Protokoll, tönt aber nicht und hat kein Banner – die Besatzung weiß es ja.

### Alarme einschalten

Browser spielen einen Ton erst ab, nachdem man auf die Seite getippt hat. Deshalb
steht über der Liste der Knopf **🔔 Alarme einschalten**: einmal tippen, dann ist
der Ton frei, und der Browser fragt, ob er **Systembenachrichtigungen** zeigen
darf. Die erscheinen, solange die Seite offen ist, aber gerade nicht zu sehen ist
(anderer Tab, andere App); bei sichtbarer Seite reicht das Banner. Nach einem
Neuladen steht der Knopf wieder da – der Browser hat die Freigabe vergessen, und
besonders auf dem iPhone bliebe ein Alarm sonst stumm.

Darunter lässt sich **je Gerät** einstellen, wie laut ein Alarm ist, getrennt für
Ausfall und Technischen Halt: **Ton** (Ton, Vibration, Benachrichtigung), **Nur
Vibration** oder **Aus** (nur Banner und Liste). Der Browser merkt sich die Wahl.

Grenzen, die man kennen sollte:

- **Ohne offene Seite kein Alarm.** Es gibt keinen Push über einen Server – der
  bräuchte Zustelldienste von Google und Apple, und die erreicht nicht jede
  selbst betriebene Instanz. Wer verlässlich auch mit gesperrtem Telefon
  alarmiert werden will, nimmt die Begleit-App.
- **iPhone:** Systembenachrichtigungen gibt es im Browser nur, wenn die Seite
  als Web-App auf dem Home-Bildschirm liegt. Ton, Vibration (wo vorhanden) und
  Banner gehen trotzdem; „Alarme einschalten" sagt dann, dass
  Benachrichtigungen nicht möglich sind.

### Neu geladen oder im Funkloch

Die Liste übersteht ein Neuladen: Ein Alarm, der beim Öffnen noch läuft, steht
gleich drin – samt Quittung, falls schon jemand quittiert hat –, aber **ohne
Ton**; er ist keine Neuigkeit. Dasselbe nach einem Funkloch: Sobald die
Verbindung zurück ist, holt die Ansicht den Stand neu, und ein Alarm, der in der
Zwischenzeit kam, erscheint in der Liste – mit Banner, falls er noch läuft. Ist
er inzwischen beendet oder quittiert, zeigt die Ansicht auch das. Im Fahrer-Link
fehlen bei einem so nachgeholten Alarm Stufe und Bemerkung; die liefert erst der
nächste Alarm über die Verbindung.

### Die Quittung erreicht die Besatzung

**Quittieren** gilt nicht nur für den eigenen Browser. Die Quittung geht an den
Server und steht danach bei allen:

- In der **Tracking-Ansicht** anderer Führungskräfte steht unter der Meldung
  **Quittiert von …** mit Namen. Quittieren muss sie niemand ein zweites Mal.
- Die **Besatzung**, die den Alarm ausgelöst hat, sieht unter **Mein Status**
  „Von der Führung quittiert: …“ mit Uhrzeit. Bis dahin steht dort „Noch nicht
  von der Führung quittiert.“ So weiß das liegengebliebene Fahrzeug, dass die
  Meldung angekommen **und gesehen** ist.
- In der **Companion-App** gilt dasselbe, am Telefon wie in CarPlay.

Wer quittiert hat, steht dabei so da, wie es der Server weiß: in der
Tracking-Ansicht mit dem Namen des Kontos, am Fahrer-Link mit dem Fahrzeug, das
das Gerät gewählt hat (sonst „Fahrer-Link“). Es zählt die **erste** Quittung.
Meldet das Fahrzeug danach einen neuen Status, ist die Quittung erledigt; ein
neuer Alarm muss neu quittiert werden. Den Alarm des eigenen Fahrzeugs kann man
nicht quittieren, und ein Link **nur zum Ansehen** quittiert gar nicht.

---

## Wegpunkte und Leitstellenwechsel

ConvoyPlan projiziert die Fahrzeugpositionen auf die Routenlinie und kennt
damit den Streckenabschnitt, den der Verband gerade belegt – von der Spitze bis
zum Schlusslicht.

- 📍 **Wegpunkt erreicht** – die Spitze hat den Wegpunkt passiert
- 📡 **Leitstellenwechsel** – der Übergabepunkt zweier Zuständigkeitsbereiche
  ist erreicht; das Banner nennt die abzumeldende und die anzumeldende
  Leitstelle samt Anrufgruppe

Ein Punkt gilt als **erreicht**, sobald die Spitze ihn überfahren hat, und als
**vollständig passiert**, wenn auch das letzte Fahrzeug darüber ist. Die
Anmeldung des Verbands bei der Startleitstelle (km 0) wird nicht angekündigt –
sie erfolgt vor dem Abmarsch.

Details zur Berechnung der Übergabepunkte: [Konvoi-Planung](Konvoi-Planung).

---

## Abbiegehinweise

Wurde die Route **berechnet** (nicht importiert), kennt ConvoyPlan zu jedem
Manöver Richtung, Straße und die Kilometrierung ab Start — dieselben
Anweisungen wie im gedruckten [Roadbook](Marschbefehl-Export#roadbook-pdf).

**Im Fahrer-Link** steht oben auf der Karte, direkt neben der
Streckenpunkt-Ankündigung, das nächste Manöver ab der **eigenen Position**:
Richtungspfeil, Entfernung, Hinweis — sobald ein Fahrzeug gewählt ist. Ein
Beobachter-Link zeigt dieses Banner nicht: gegen die Verbandsspitze gerechnet
gälte „In 300 m rechts" nicht fürs Schlusslicht.

**Im Seitenmenü** listet der Reiter **Route** alle Abbiegehinweise mit
Kilometrierung wie im Roadbook — für jede Tracking-Ansicht, auch für
Beobachter. Der Stand bezieht sich auf die **Verbandsspitze**: gefahrene
Hinweise sind ausgegraut, der nächste ist hervorgehoben und zeigt die
Entfernung ab der Spitze; die Liste rollt beim Öffnen automatisch dorthin.
Ohne Live-Position steht sie ohne Stand da.

> Eine **importierte** Route (GPX/GeoJSON) hat keine Abbiegehinweise. Eine
> Route, die vor diesem Update berechnet wurde, braucht für die Kilometrierung
> der Hinweise einmal eine Neuberechnung.

---

## Zeitplan und Verspätungsprognose

Der Reiter **Zeitplan** rechnet laufend mit, wann der Konvoi die nächsten
Wegpunkte und das Ziel erreicht. Grundlage ist das vorderste Fahrzeug, das
gerade Positionen sendet; welches das ist und wie alt seine Position ist, steht
unter dem Banner. Angezeigt werden:

- Ein Banner mit der aktuellen Abweichung – **verspätet** (rot), **vor der
  Zeit** (blau) oder **im Plan** (grün, bei bis zu ±2 Minuten)
- Je Wegpunkt die geplante Zeit und die **Prognose**. Erreichte Wegpunkte sind
  abgehakt, mit Uhrzeit, wenn die Ansicht bei der Ankunft offen war.

So wird gerechnet:

- **Haltezeiten** sind eingeplant und zählen nicht als Verspätung.
- Eine **feste Abfahrt** gilt: Wer früher da ist, wartet, und die Wegpunkte
  danach bleiben im Plan. Wer später kommt, holt die Wartezeit auf.
- Eine **Fähre** legt nicht vor der geplanten Zeit ab; eingetragene Abfahrt und Ankunft
  der [Überfahrt](#auf-fähre-und-autozug) gehen vor. Ob eine Verspätung die
  gebuchte Überfahrt kostet, weiß ConvoyPlan nicht – das bitte selbst prüfen.
- **Am Halt** zählt die Haltezeit ab der Ankunft. War die Ansicht da noch nicht
  offen, gilt die geplante Abfahrt.
- Gefahren wird im Tempo des Plans; Stau kennt die Prognose erst, wenn der
  Konvoi darin steht.
- Schweigt ein Fahrzeug mehr als zehn Minuten länger als andere, zählt es nicht
  als Spitze; ebenso eines, das noch nie auf der Route war.

Die Prognose erscheint, sobald ein Fahrzeug auf der Route Positionen sendet;
sonst bleibt es beim geplanten Zeitplan. Der Reiter wird nur angezeigt, wenn für den
Konvoi überhaupt ein Zeitplan hinterlegt ist.

---

## Auf Fähre und Autozug

An Bord kommt kein GPS an. Führt die Route über eine Fähre oder einen Autozug,
zeigt die Tracking-Ansicht die Fahrzeuge deshalb **geschätzt nach Fahrplan**: Sie
wandern von der Abfahrt bis zur Ankunft gleichmäßig die Fährlinie entlang. Die
Marke ist blasser und gestrichelt und trägt „⛴ … geschätzt"; in der Blase steht,
wann zuletzt wirklich eine Position kam. Gespeichert wird die Schätzung nie.

**An Bord** ist ein Fahrzeug von selbst, wenn es zuletzt am Abfahrtshafen war, die
Abfahrt vorbei ist und es seit zwei Minuten schweigt — oder wenn eine Position auf
See kommt. Der Konvoi muss dafür aktiv sein.

- **Echte Positionen gelten immer.** Sendet das Schiff (Bord-WLAN, Küstennähe),
  rückt die Schätzung danach zurecht. Eine Position im Hafen nach der Abfahrtszeit
  heißt: Es geht später los. Die erste Position an Land beendet die Überfahrt.
- **Keine Funkstille, kein Abriss** für Fahrzeuge an Bord. Kommt 15 Minuten nach
  der erwarteten Ankunft noch nichts, erscheint „Überfahrt überfällig".
- **Fährt das Schiff anders als geplant:** Reiter **Fahrzeuge** → **Fahrplan** an
  der Überfahrt, Abfahrt und Ankunft eintragen. Das gilt für alle an Bord.
- **Einzelne Fahrzeuge:** ✎ an der Zeile, dann **An Bord** mit der tatsächlichen
  Abfahrt oder **Nicht an Bord**, wenn eines zurückblieb. **Automatisch** nimmt
  die Eintragung zurück. Eintragen können Planer und Admins.

Die Schätzung weiß nur, was im Fahrplan steht. Liegt das Schiff nach der
Abfahrtszeit noch im Hafen und kein Gerät sendet, fährt sie zu früh los.
Überfahrten unter zehn Minuten schätzt ConvoyPlan nicht von selbst.

**Fahrer-Link, Lese-Link und Begleit-App** zeigen dieselbe Schätzung, fragen aber nur alle 30
Sekunden nach. Auch „Überfahrt überfällig" erscheint in Fahrer- und Lese-Link, nur nicht für
das eigene Fahrzeug. Bricht an Bord das Netz weg, rechnen sie mit dem letzten Stand weiter.
Fahrplan und „An Bord" trägt nur die Führung in der Tracking-Ansicht ein. Im Reiter „Karte" der Begleit-App
steht die Schätzung sofort, in Fahrzeugliste und Marschstreifen ab der nächsten App-Fassung.

---

## Karte bedienen

| Bedienelement | Wirkung |
|---|---|
| 🗺️ **Route** | Zeigt die gesamte Route und nordet ein; ein aktives Folgen endet dabei |
| 📍 **Nur bis nächsten Wegpunkt** | Nur im Fahrer-Link mit eigenem Fahrzeug (in der Karte der Begleit-App **🏁 Bis Wegpunkt**): zeigt die Route nur vom eigenen Fahrzeug bis zum nächsten Wegpunkt (hinter dem letzten bis zum Ziel). Bleibt auf dem Gerät gemerkt |
| 🚐 **Konvoi** | Zoomt auf alle Fahrzeuge, die gerade senden, und nordet ein; ein aktives Folgen endet dabei. Positionen, die älter als 30 Minuten sind, zählen nur, wenn kein Fahrzeug aktuell sendet |
| 🧭 **Norden** | Dreht die Karte zurück nach Norden und hebt die Neigung auf |
| ⬆️ **Fahrtrichtung** | Richtet die Karte in Fahrtrichtung des eigenen Fahrzeugs aus (Heading-up) und folgt ihm |
| **Folgen** | Sperrt die Karte auf das eigene Fahrzeug |

### Nur die Strecke, die noch vor einem liegt

Sobald Positionen eintreffen, zeigt die Karte nur noch den **Rest der Route**; was
gefahren ist, verschwindet. Die Wegpunkte bleiben alle stehen.

- **Fahrer-Link mit gewähltem Fahrzeug** und **Karte in der Begleit-App**: ab dem
  **eigenen** Fahrzeug.
- **Konvoi-Ansicht**, **Lese-Link**, Fahrer-Link ohne Fahrzeug: ab dem **Schluss des
  Verbands** — die Führung sieht weiter die Strecke, auf der noch eigene Fahrzeuge
  unterwegs sind, und das Schlusslicht verliert seine Linie nicht.

Die Linie wandert nur vorwärts: GPS-Zittern zieht sie nicht zurück, und ein Fahrzeug
weiter als 500 m neben der Route (Umleitung, Parkplatz) ändert nichts. Fährt die Route
ein Stück doppelt (Wendestelle, Abstecher zur Tankstelle), bleibt sie auf der richtigen
Vorbeifahrt. Damit sich eine solche Route nicht übereinander malt, gibt es im
Fahrer-Link **📍 Nur bis nächsten Wegpunkt** und in der Karte der Begleit-App
**🏁 Bis Wegpunkt**.

In der Konvoi-Ansicht schaltet das Kontextmenü der Karte (Rechtsklick, langes Drücken)
mit **Gefahrene Strecke ausblenden** zurück auf die ganze Route, etwa zur Nachbereitung;
die Wahl merkt sich der Browser. **Route** zeigt in jedem Fall die ganze Strecke im
Ausschnitt.

Die Karte lässt sich frei drehen. Die Richtungspfeile der Fahrzeuge
kompensieren die Kartendrehung und zeigen immer die echte Fahrtrichtung. Im
kurzen Querformat auf Smartphones rücken die Bedienelemente in eine größere,
besser greifbare Anordnung.

Ein Klick auf ein Fahrzeug öffnet eine Blase mit dem, was auch in der
Fahrzeugliste steht: Tempo und Zeitpunkt der letzten Position (und ob sie vom
Tracker kam), Fahrzeugname, Status (bei Halt oder Ausfall mit der Bemerkung — nicht im
Fahrer-Link), Stärke gegen das Soll, Betriebsstoff und —
in der Konvoi-Ansicht — Akku und Empfang des Trackers.

Dazu der **nächste Wegpunkt** mit Entfernung und erwarteter Ankunft, etwa
„Nächster: Rastplatz in 8,3 km · an ca. 14:52 (+5 min)“. Die Ankunft kommt aus
dem Zeitplan, nicht aus dem momentanen Tempo — ein Fahrzeug an der Ampel
„erreicht“ den Wegpunkt sonst nie: Die geplante Fahrzeit vom letzten Wegpunkt
(oder vom Abmarsch) bis zum nächsten wird nach der Strecke geteilt, und was
davon noch vor dem Fahrzeug liegt, kommt auf die aktuelle Uhrzeit. Die
Abweichung vom Plan steht ab drei Minuten dabei, eine Verspätung hervorgehoben.
Ohne geplante Zeiten gibt es nur die Entfernung, und ein Fahrzeug, das mehr als
einen Kilometer neben der Route steht, bekommt keine Angabe. Im Fahrer-Link ist
die geplante Ankunft am Ziel nicht bekannt; dort zeigt die letzte Etappe nur
die Entfernung.

Außerdem der **Abstand zum Vordermann**, etwa „Vordermann Akkon 10/1: 350 m“.
Vordermann ist das Fahrzeug davor in der Marschfolge; hat es kein Gerät, das
nächste davor mit Position. Gemessen wird entlang der Route. Weil die beiden
Positionen selten gleich alt sind, wird die ältere mit ihrem Tempo
fortgeschrieben; liegen sie mehr als eine Minute auseinander, steht statt einer
Zahl „Positionen nicht gleichzeitig“. Ist das Fahrzeug am Vordermann vorbei,
steht „… dahinter“. Ab **1 km Abstand** steht „– Abriss“ dabei, hervorgehoben.
Gegen die Sollabstände wird nicht gewarnt: Sie hängen an der Straßenklasse und
liegen in der Größenordnung der GPS-Genauigkeit. Ein überholter Vordermann ist
kein Abriss.

Bleibt der Abstand **eine Minute lang** über 1 km, erscheint in der
Konvoi-Ansicht ein orangefarbenes **Abriss-Banner** über der Karte, mit Ton:
„Abriss: Akkon 14/1 · 1,7 km hinter Akkon 10/1 — seit 1 min“. Die Minute
verhindert, dass jede Ampel, die den Verband für einen Umlauf trennt, Alarm
schlägt; fällt der Abstand zwischendurch unter 1 km, beginnt sie von vorn,
ebenso, wenn die Positionen nicht gleichzeitig genug für eine Zahl sind.
**Zeigen** fliegt zum Fahrzeug und öffnet seine Blase, **✕** blendet diesen
Abriss auf diesem Gerät aus, bis die Lücke geschlossen ist. Schließt der
Verband auf, verschwindet das Banner von selbst. Ein Technischer Halt oder
Ausfall hat Vorrang. Im Fahrer-Link gibt es das Banner nicht.

Ein violettes **Funkstille-Banner** erscheint, wenn ein Fahrzeug **fuhr** und
seit **drei Minuten** keine Position mehr geschickt hat: „Funkstille: Akkon 14/1
· keine Position, zuletzt 60 km/h — seit 3 min“. Gewarnt wird nur, wenn das
Fahrzeug bei seiner letzten Position mindestens 5 km/h fuhr. Ein Telefon meldet
nur, wenn es sich bewegt, und ein Tracker schläft nach fünf Minuten Stand; ein
Fahrzeug am Rastplatz schweigt also zu Recht. Wer fährt, liefert dagegen
laufend Positionen — bleiben die aus, ist das Gerät weg (Funkloch, Akku,
Absturz). Ohne Tempoangabe (Handeingabe) und bei angekommenen Fahrzeugen gibt
es keine Warnung. In der Blase steht dann unter dem „Stand“ „Funkstille: keine
Position seit … min“. **Letzte Position** fliegt dorthin, **✕** blendet die
Meldung aus, bis wieder eine Position kommt. Gemessen wird ab dem Eintreffen
der Position beim Betrachter, damit eine falsch gehende Uhr am Führungsrechner
keine Alarme auslöst.

Gezählt wird nur, solange die **eigene Verbindung** steht: Reißt sie ab,
schweigen alle Fahrzeuge zugleich, und das ist dann die Funkstille des
Betrachters. Nach dem Wiederverbinden beginnen die drei Minuten neu.

Das Banner erscheint auch im **Fahrer-Link**, für jedes Fahrzeug außer dem
eigenen — die Besatzung dahinter merkt als Erste, wenn der Vordermann fehlt.
Der Kanal des Fahrer-Links beantwortet keine Pings; ob er selbst noch lebt,
zeigt sich nur an dem, was ankommt. Gemeldet wird deshalb nur, wenn in der
letzten Minute irgendeine Nachricht kam, etwa die Position eines anderen
Fahrzeugs. Schweigt der ganze Kanal, bleibt die Meldung aus: Dann lässt sich
die eigene Funkstille nicht von der der anderen trennen.

Was Aufmerksamkeit
verdient (Halt oder Ausfall, Abweichung vom Soll, knapper Betriebsstoff,
schwacher Akku), steht hervorgehoben. Die Blase bleibt aktuell, solange sie
offen ist.

### Update-Hinweis in der Begleit-App

Gibt es eine neuere Fassung der App, zeigt sie auf dem Startbildschirm und in den Einstellungen **Neue Fassung verfügbar**.
**Aktualisieren** öffnet TestFlight, Google Play oder den App Store, **Später** blendet den Hinweis auf dem Startbildschirm
sieben Tage aus. Während einer Übertragung erscheint er nie, denn ein Update beendet die App.

Die App fragt dafür nur ihre ConvoyPlan-Instanz. Diese holt die Angabe höchstens stündlich bei GitHub; mit leerem
`COMPANION_FASSUNG_URL` in der `.env` tut sie es nicht, dann gibt es keinen Hinweis. Ältere Fassungen der App kennen ihn nicht.

### Die Karte in der Begleit-App

Die Begleit-App hat einen Reiter **Karte**. Er zeigt dieselbe Karte wie dieser Link, aber nur die
Karte: die restliche Route ab dem eigenen Fahrzeug (ohne gewähltes ab dem Schluss des Verbands),
Wegpunkte und die Fahrzeuge live, dazu die Knöpfe **Route** (ganze Strecke),
**Konvoi** (alle Fahrzeuge), **Ich** (folgt dem eigenen Fahrzeug, sobald in der App eins
gewählt ist) und, mit eigenem Fahrzeug, **Bis Wegpunkt** (Route nur bis zum nächsten Wegpunkt,
bleibt gemerkt). Diese Ansicht liest nur: Sie belegt kein Fahrzeug und sendet keine Position, das tut
die App selbst. Sie braucht eine Verbindung; ohne Netz sagt der Reiter das.

**Einen Punkt in Apple Karten oder Google Maps öffnen:** Wegpunkt oder Fahrzeug antippen, dann in der
Blase **Apple Karten** oder **Google Maps** wählen (auf Android nur Google Maps). Für jede andere Stelle
lange auf die Karte drücken; das Menü kopiert auch die Koordinaten. Die Knöpfe stehen in jeder Karte mit
Wegpunkten oder Fahrzeugen, auch im Browser. Übergeben werden nur die Koordinaten, nicht der Name und
nicht die Route. Die andere App kennt die Marschroute nicht: Wer sich dort navigieren lässt, fährt
**deren** Strecke.

Im Browser liegt sie unter `/track/<link>/karte`, für einen eigenen Fahrzeugknopf mit
`?fahrzeug=<Fahrzeugkennung>`.

**Als Bildschirm für Zuschauer** (Veranstaltung, Gerätehaus) kann die Karte ein Saison-Design
tragen. Das muss in der Adresse stehen: `?saison=auto` nimmt das Design der laufenden Saison
(außerhalb einer Saison bleibt die Karte neutral), `?saison=advent`, `halloween`, `winter`,
`fasching`, `notruf`, `april`, `ostern` oder `wiesn` ein bestimmtes. Beispiel:
`/track/<link>/karte?saison=auto`. Getönt werden nur die Flächen, dazu Band und, ohne
„Bewegung reduzieren“, Schnee oder Konfetti; Karte, Route und Fahrzeuge bleiben unverändert, und
es gibt nichts zu bedienen. Mit `?fahrzeug=` (so öffnet die Begleit-App die Karte im Fahrzeug)
wirkt der Parameter nicht. Ein Lese-Link genügt dafür, ein Fahrer-Link gehört nicht auf einen
öffentlichen Bildschirm.

---

## Verbindungsüberwachung

Auf schwankendem Mobilfunk bleibt eine tote WebSocket-Verbindung technisch
„offen" – weder ein Fehler noch der Verbindungsstatus verraten den Abriss.
ConvoyPlan sendet deshalb alle **3 Sekunden** einen anwendungseigenen Ping und
wertet die Verbindung als tot, wenn **7 Sekunden** lang überhaupt kein Paket
mehr eintrifft.

- Bricht die Verbindung ab, erscheint ein Banner: *Deine Position wird auf der
  Karte angezeigt, aber nicht übertragen.*
- Ist sie zurück, meldet ein Banner *Wieder online*, und die Übertragung läuft
  weiter.

### Die Anzeige in der Kopfzeile

Der Punkt neben dem Konvoinamen kennt vier Zustände statt zwei — ein
Verbindungsaufbau ist kein Abriss, und Stille ist keiner:

| Anzeige | Bedeutung |
|---|---|
| **Live** (grün) | Verbindung steht, Meldungen kommen an |
| **Still** (gelb) | Verbindung steht, seit über einer Minute keine Meldung — normal bei stehendem Konvoi |
| **Verbindet…** (gelb) | Aufbau läuft oder ein Abriss wird gerade überbrückt |
| **Getrennt** (rot) | Der Aufbau scheitert seit über zehn Sekunden |

Der Kanal baut sich **unabhängig von den Stammdaten** auf: hakt der Abruf von
Konvoi, Route oder Positionen, läuft die Live-Verfolgung trotzdem an. Scheitert
er, steht die Begründung in der Kopfzeile, samt Schaltfläche *Erneut laden*.

Die öffentliche Tracking-Ansicht verbindet sich nach einem Abriss selbständig
neu — mit wachsendem Abstand zwischen den Versuchen und sofort, sobald das Netz
zurück ist oder die Seite wieder in den Vordergrund kommt. Ein widerrufener
Link führt zu einem Hinweis statt zu endlosen Versuchen; bei einem abgelaufenen
Passwortlink erscheint wieder die Passwortabfrage.

### Verbindungsprotokoll: warum keine Position kam

Admins und Planer öffnen in der Tracking-Ansicht im Reiter **Fahrzeuge** das **📶 Verbindungsprotokoll**. Es zeigt je
Fahrzeug, wann es über den Fahrer-Link verbunden war und wann mindestens drei Minuten keine Position kam, das Neueste oben.

| Im Protokoll | Was es heißt | Was hilft |
|---|---|---|
| Keine Position, **die Verbindung war weg** | Funkloch, App angehalten oder beendet | Steht „Telefon lieferte keinen Standort“ oder „App beendet“ daneben, lag es am Telefon, sonst am Netz |
| Keine Position, **obwohl die Verbindung stand** | Das Telefon hat nicht geortet, oder die Übertragung war aus | Standortfreigabe und Ortungsdienste prüfen, Stromsparmodus aus |
| **App beendet** während der Übertragung | Das System oder jemand hat die App geschlossen | App öffnen, „Übertragung fortsetzen“ |
| **Ortungsdienste aus**, **Standortfreigabe fehlt**, **nur ungefährer Standort** | Einstellung am Telefon | In den Einstellungen des Telefons erlauben |

Die Angaben vom Telefon selbst liefert die Begleit-App in einer aktuellen Fassung. Bei älteren Fassungen und beim Fahrer-Link
im Browser steht da, was der Server sieht. Orte enthält das Protokoll nicht; es wird nach 14 Tagen gelöscht
([Datenschutz](Sicherheit-und-Datenschutz#verbindungsprotokoll)).

---

## Tracking als Planer / Beobachter

1. Konvoi öffnen → Reiter **Tracking**
2. Alle Fahrzeuge erscheinen als **Marker** mit Statusfarbe und Richtungspfeil
3. Ein Klick auf einen Marker zeigt Fahrzeugdetails (Name, Funkrufname, Status,
   letzte Meldung)
4. Der Reiter **Fahrzeuge** listet den Verband mit Status und letzter Meldung
5. Ab der Rolle **Fahrer** lässt sich dort die [Mannschaftsstärke](#eine-funkmeldung-nachtragen)
   nachtragen, die über Funk hereinkam
6. Die Ansicht aktualisiert sich fortlaufend ohne Neuladen
7. Oben in der Seitenleiste steht der Status des Konvois. Planer schalten ihn dort
   mit **▶ Konvoi aktivieren** aktiv und mit **⏹ Konvoi abschließen** oder **↩ Zurück in Planung** wieder ab —
   fest eingebaute [Tracker](Tracker) senden nur, solange er aktiv ist. Ist die Startzeit
   erreicht und der Konvoi noch in Planung, [erinnert ein Hinweis](Konvoi-Planung#konvoi-aktivieren-und-abschließen) Admins und Planer daran

---

## Wenn sich der Konvoi teilt

[Teilt der Planer den Konvoi](Konvoi-Planung#konvoi-teilen), gilt der bisherige Fahrer-Link für alle Fahrzeuge weiter. Der
Server ordnet jede Meldung der Gruppe zu, in der das Fahrzeug heute fährt.

- **Im Browser** erscheint „Du fährst jetzt in …“, und die Karte zeigt Route und Fahrzeuge der eigenen Gruppe. Das Senden
  läuft ohne Unterbrechung weiter.
- **In der Fahrzeugauswahl** stehen alle Fahrzeuge, nach Gruppen gegliedert. Ein in der anderen Gruppe vergebenes Fahrzeug gilt
  auch hier als vergeben.
- **Alarme** bleiben in der Gruppe, in der sie ausgelöst wurden.
- **Eine ältere Begleit-App** sendet und meldet richtig, zeigt aber Name und Route des ursprünglichen Konvois, bis sie
  aktualisiert ist.
- **Ein Lese-Link** zeigt weiter nur den ursprünglichen Konvoi. Für die Gruppe legst du einen eigenen an.
- **Sperrst du den Link**, trennt das auch die Geräte, die über ihn in einer Gruppe senden.

**Kommen die Gruppen [wieder zusammen](Konvoi-Planung#gruppen-wieder-zusammenführen)**, geht es genauso zurück: Der Fahrer-Link
des ursprünglichen Konvois gilt weiter, das Senden läuft durch. Einen eigenen Fahrer-Link der Gruppe sperrt ConvoyPlan, sobald alle
zurück sind; wer ihn benutzt hat, braucht den des Konvois.

In der Tracking-Ansicht wechselst du mit dem Umschalter zwischen dem Konvoi und seinen Gruppen. Ein Punkt daran heißt: In einer
anderen Gruppe ist ein Alarm offen.

## Fahrtaufzeichnung

Hat die Planung für den Konvoi **Fahrt aufzeichnen** eingeschaltet ([Konvoi-Planung](Konvoi-Planung#gefahrene-strecke-aufzeichnen)), steht im Fahrer-Link und in der Tracking-Ansicht links unten dauerhaft **„Fahrt wird aufgezeichnet"**. Der Hinweis lässt sich nicht wegklicken und erscheint auch in einem Lese-Link. Er kommt beim Umschalten ohne Neuladen, und wer gerade im Funkloch war, bekommt den aktuellen Stand beim Wiederverbinden; Geräte ohne Kennung (ältere App-Fassungen) sehen ihn erst beim nächsten Laden. Die **Begleit-App** zeigt ihn erst nach ihrem eigenen Update – aufgezeichnet wird ab dem Umschalten trotzdem.

Planer und Admins schalten in der Tracking-Ansicht über das Kartenmenü („⋯") die Ebene **Gefahrene Strecke** zu: je Fahrzeug eine Linie in seiner Farbe, die mit den Live-Positionen weiterwächst, und grau gepunktet die Route, die zur Fahrt galt. Der Knopf steht da, solange aufgezeichnet wird oder schon Punkte gespeichert sind. Beobachter und Fahrer sehen nur den Hinweis.

---

## Öffentliche Lageübersicht

Über einen [Tracking-Link](Teilen) können auch Personen ohne Login mitverfolgen.
Ein **Fahrer-Link** erlaubt zusätzlich das Senden von Position und Status – mit
demselben Statusumfang inklusive technischem Halt und Ausfall.

Solange der Fahrer-Link sendet, hält er den Bildschirm an; nach einem
App-Wechsel oder Anruf fordert er die Sperre selbst wieder an, damit das Display
in der Halterung nicht ausgeht und die Ortung weiterläuft.

Die Tracking-Ansicht ist als PWA installierbar und fragt beim Start nach der
Tracking-ID.

---

## Hinweise

- Die Genauigkeit hängt vom GPS-Empfang des Endgeräts ab; bei schlechter
  Verbindung wird die letzte bekannte Position angezeigt
- Positionen werden serverseitig gespeichert und sind Teil des
  Einsatzprotokolls; der Retention-Container löscht sie nach Ablauf der Frist
  (siehe [Sicherheit und Datenschutz](Sicherheit-und-Datenschutz))
- Die Karten-Kacheln entlang der Route werden für den Offline-Betrieb vorgeladen —
  in der Tracking-Ansicht und im **Fahrer-Link** (nicht im reinen Lese-Link).
  Ausgeliefert werden sie im Funkloch vom Service Worker der App; der wird beim
  ersten Aufruf eingerichtet (rund 3 MB, komprimiert unter 1 MB) und gilt für eine **schon geöffnete**
  Seite. Ein Neuladen ohne Netz geht nicht — die Seite also offen lassen.
- Eine neue Version der Instanz lädt eine offene Seite **nicht** neu — auch
  nicht den Fahrer-Link im Einsatz. Sie gilt ab dem nächsten Aufruf, nachdem
  alle Tabs der Instanz geschlossen waren.

---

## Nächste Schritte

- [Teilen & Öffentliche Ansicht →](Teilen)
- [Rollen & Berechtigungen →](Rollen)
- [Konvoi-Planung →](Konvoi-Planung)
