# Konvoi teilen: Design

Stand 2026-12-28, freigegeben im Gespräch. Betrifft ConvoyPlan (Backend, Frontend); die Begleit-App
bekommt einen Folge-PR. Der EventTracker bleibt unverändert.

## Absicht

Ein Konvoi fährt gemeinsam los und teilt sich unterwegs. Anlass am 2026-12-28: Vom „Albanien Konvoi“ fuhr
IN-WW 3245 nach Shkodra, FFB - JU 82 und STA-HR 190 fuhren von Durrës nach Osten. Beide Gruppen sollen danach
eigenständig geführt werden (Route, Zeitplan, Tracking, Alarme) und auf der Aktionsseite mit eigenem Ziel und
eigenem „Angekommen“ stehen. Die Fahrer merken davon nichts: Ihr Fahrer-Link gilt weiter.

## Ziele

- Teilen in einem Schritt, auch während der Fahrt und auch nachträglich, wenn die Gruppe längst abgebogen ist.
- Der Fahrer-Link des ursprünglichen Konvois („Stamm“) gilt für alle Fahrzeuge beider Gruppen weiter.
- Die bisherige Strecke, Status, Stärke, Betriebsstoff und Quittungen gehen nicht verloren.
- Ein Fahrzeug lässt sich danach zwischen den Gruppen verschieben. So wird auch ein falsches Teilen rückgängig
  gemacht: alle zurück, leere Gruppe löschen.

## Nicht-Ziele

- Kein automatisches Erkennen einer Teilung.
- Kein Teilen einer Gruppe, die selbst durch Teilen entstand. Der Stamm darf mehrmals geteilt werden.
- Keine Zuordnung von Fotos zu einer Gruppe aus der Position. Fotos über Zugänge des Stamms bleiben beim Stamm.
- Kein MCP-Werkzeug.

## Was nicht passieren darf

- Eine Position, ein Status oder ein Alarm geht verloren oder landet in beiden Gruppen.
- Ein gemeinsamer Halt steht auf der Aktionsseite an **zwei** Parkplätzen. Zwei Versätze für denselben Halt
  grenzen ihn ein.
- Der Fahrer-Link öffnet Unterkonvois, die nicht durch Teilen entstanden sind.
- Ein gesperrter Link hält eine Verbindung in der zweiten Gruppe offen.
- Ein Fahrer mit alter App oder altem Tab wird abgewiesen oder verliert sein Fahrzeug.

## Wege

1. **Umziehen, neuer Fahrer-Link.** Wenig Eingriff in den Live-Kanal, aber die Fahrer müssen wechseln.
2. **Umziehen, der alte Link läuft weiter** (gewählt). Der Server ordnet jedes Fahrzeug seiner Gruppe zu.
   Preis: Ein Link führt in mehrere Konvois; Sperren, Belegung und Quittungen müssen das wissen.
3. **Fahrzeuge in beiden Konvois.** Verworfen: doppelte Buchung, und Restroute, Prognose und Funkstille im
   Stamm rechneten mit Fahrzeugen, die nicht mehr dorthin fahren.

## Was der Planer sieht

Knopf „Konvoi teilen“ am Konvoi in der Planung (auch im Kontextmenü), für `admin` und `planer`, bei jedem Status
außer `completed` und nur, wenn mindestens zwei Fahrzeuge eingeplant sind.

    Konvoi teilen
    Name der neuen Gruppe   [Albanien Konvoi – Ost       ]
    Ziel                    [Adresssuche                 ]
    Fahrzeuge               [x] FFB - JU 82  [x] STA-HR 190  [ ] IN-WW 3245 …
    Gemeinsame Wegpunkte    [x] Treffpunkt [x] Tagesruhezeit [x] Fähre Bari [x] Hafen Durrës
    Aktionsseite            [x] „Weihnachtstrucker 2026“ – Anzeigename, Zielname, Farbe
    Der Fahrer-Link gilt für alle weiter.
                                         [Abbrechen] [Teilen]

- Mindestens ein Fahrzeug muss gehen, mindestens eines bleiben.
- **Gemeinsame Wegpunkte**: vorausgewählt ist, was auf der Route vor der letzten bekannten Stelle der gewählten
  Fahrzeuge auf dieser Route liegt; ohne Position keiner. Der Planer kann es ändern.
- Nach dem Teilen wird die Route der neuen Gruppe berechnet. Scheitert das, bleibt die Teilung bestehen und die
  übliche Meldung samt Diagnose erscheint.
- In der Konvoiliste steht die Gruppe eingerückt unter dem Stamm (vorhandene Darstellung der Unterkonvois).
- „In andere Gruppe verschieben“ am Fahrzeug, wenn es eine Gruppe gibt.
- In der Tracking-Ansicht führt ein Umschalter vom Stamm zu seinen Gruppen und zurück. Alarme bleiben in ihrer
  Gruppe; der Umschalter zeigt einen Punkt, solange in der anderen Gruppe ein Alarm offen ist.

## Regeln: Daten

- Neue Spalte `convoys.geteilt_at`. Eine Gruppe ist durch Teilen entstanden, wenn `parent_convoy_id` **und**
  `geteilt_at` gesetzt sind. Nur für diese gilt alles Weitere, nicht für andere Unterkonvois.
- Eine Transaktion unter Sperre des Stamms. Die Gruppe übernimmt alle Felder des Stamms (Marschbefehl, Tempo,
  Status, `start_time`, `start_point`, `aktiv_seit`, `fahrt_aufzeichnen`, Überfahrten, gemiedene Kreuzungen), außer
  Name, Ziel, `share_token`, `auto_aktivieren`.
- **Die Route der Gruppe beginnt am Start des Stamms**, führt über die gemeinsamen Wegpunkte (Kopien samt Zeiten) und
  endet am neuen Ziel. So stimmen Gesamtkilometer, Restroute und Zeitplan ohne Sonderfall.
- `convoy_vehicles` zieht mit allen Live-Spalten um, `vehicle_positions` ebenso. Marschfolge in beiden lückenlos.
  Verliert eine Gruppe ihren Spitzenführer, sagt das Ergebnis es; gesetzt wird keiner.
- **Verlauf und Fahrtaufzeichnung** (`vehicle_position_trail`, `fahrt_punkte`, `fahrt_plaene`) werden für die umgezogenen
  Fahrzeuge in die Gruppe **kopiert** und bleiben im Stamm liegen: Er braucht sie für Funklöcher und gemeinsame Halte.
  Beim Verschieben kommen nur fehlende Punkte dazu.
- **Ein Fahrzeug steht in höchstens einem Konvoi aus Stamm und Gruppen.** Hinzufügen und Wiederherstellen lehnen das
  zweite Mal ab (409, mit Verweis auf „Verschieben“) bzw. lassen die Zuordnung mit Hinweis aus.
- Verschieben geht nur zwischen Konvois, die beide nicht `completed` sind. Ist der Stamm schon abgeschlossen, muss er
  zuerst wieder aktiv werden; die Meldung sagt das.
- Der Stamm kann nicht gelöscht werden, solange eine seiner Gruppen `active` oder `running` ist (mit ihm fiele der
  Fahrer-Link) oder auf einer Aktionsseite steht (mit ihm fielen die gemeinsamen Halte): 409 mit Grund. Eine Gruppe mit Fahrzeugen löschen geht wie bisher.
- Audit: `convoy.geteilt`, `convoy.fahrzeug_verschoben`. Wiederherstellungspunkte und Export nehmen die Spalte mit;
  ohne Stamm kommt eine Gruppe eigenständig zurück, wie heute jeder Unterkonvoi.

## Regeln: Fahrer-Link

Nur Links mit `scope = driver` des Stamms folgen den Fahrzeugen. Ein Lese-Link zeigt weiter nur den Stamm.

- **Zuordnung**: Für jeden Frame mit eigenem Fahrzeug bestimmt der Server die Gruppe, in der es heute eingeplant ist,
  unter Stamm und Gruppen. Alles danach (Belegung, Position, Meldungen, Quittungen, Anwesenheit) gilt dieser Gruppe.
- **Die Verbindung zieht mit**: Weicht die Gruppe von der bisherigen ab, wechselt die WebSocket im `tracking_manager` dorthin
  und bekommt deren Anfangsstand (Belegung, Fahrtaufzeichnung) wie beim Aufbau. Sie hört danach nur noch diese Gruppe.
  Ohne eigenes Fahrzeug bleibt sie beim Stamm.
- **Beim Teilen** ziehen Belegung samt letztem Halter und Reserve, laufende Quittungen und die Marke „GPS zurückgesetzt“
  mit. Eine Meldung, die vor dem Teilen ankam und danach wiederholt wird, zählt nicht zweimal.
- **Kein Zwischenspeicher** der Zuordnung: Sie wird je Frame aus der Datenbank gelesen. Prozesslokal ist nur die Tabelle
  Gruppe → Stamm; sie kommt in die Bestandsaufnahme des Skalierungsplans.
- `GET /api/track/{slug}` nennt für einen Fahrer-Link **alle** Fahrzeuge aus Stamm und Gruppen, damit auch eine alte App ihr
  Fahrzeug findet. Neu und optional je Fahrzeug: `gruppe` (Kennung, Name). Mit `?fahrzeug=<id>` kommen Name, Route, Wegpunkte,
  Überfahrten und Positionen der Gruppe dieses Fahrzeugs; `/ueberfahrten` ebenso, `/baken` nennt alle.
- **Neuer Frame `gruppe`** `{type, vehicle_id, gruppe: {id, name}}`, nur an Verbindungen mit Gerätekennung, wenn die
  Verbindung umzieht. Der Browser lädt daraufhin mit `?fahrzeug=` neu und zeigt „Du fährst jetzt in ‚…‘“. GPS läuft weiter.
- **Alte Clients** (Store-App, offener Tab) senden und belegen weiter richtig. Sie zeigen Route und Namen des Stamms, bis
  sie den Frame kennen.
- **Sperren** eines Links trennt auch die Verbindungen, die über ihn in einer Gruppe hängen, aber keine anderen dort.
  Passwort und Sitzungstoken gelten wie bisher je Link. Eine Gruppe kann zusätzlich eigene Links haben.
- **Tracker**: folgen ohne Zutun, weil sie nach dem Fahrzeug suchen. Der Nahfunk-Schlüssel wechselt mit dem Konvoi; eine App
  im Funkloch bekommt den neuen erst mit der nächsten Verbindung. Das wird hingenommen.

- **Die andere Gruppe ist in der Fahrzeugliste nur zur Auswahl da**: ohne Alarm, Status und Meldungen, denn ihre Änderungen
  hört die Verbindung nicht. Belegt oder frei gilt dagegen über Stamm und Gruppen hinweg, im Anfangsstand wie bei Änderungen;
  sonst sähe jemand ein vergebenes Fahrzeug als frei.

**Angemeldete Tracking-Ansicht**: Wer dort für ein umgezogenes Fahrzeug sendet (WebSocket wie REST), wird nach derselben
Zuordnung in dessen Gruppe gebucht und zieht mit um; die Ansicht lädt dann diese Gruppe. Das gehört zu Schritt 1. Wer nur
zusieht, bleibt, wo er ist.

## Regeln: Aktionsseite

- Die Gruppe wird ein eigener Eintrag der Seite mit eigenem Anzeigenamen, Zielnamen und Farbe; als Ziel gilt
  das aus dem Dialog, nur ungefähr. Standard im Dialog: an, wenn der Stamm auf einer aktiven Seite steht. Grenze von zehn Konvois bleibt.
- **Nur ein Org-Admin veröffentlicht**, wie bisher. Ein Planer sieht den Block nicht, sondern den Hinweis, dass ein Admin die
  Gruppe auf der Aktionsseite ergänzen muss.
- Beide Linien beginnen am Start und liegen bis zum Abzweig übereinander. Kilometer und Fahrzeugzahl stimmen dadurch je
  Eintrag, und in der Bilanz zählt jeder Lkw den gemeinsamen Weg genau einmal.
- **Ein Halt steht an einem Ort, gleich welcher Eintrag oder welches Fahrzeug ihn zeigt.** Parkplatz und Schutzbereich
  hängen nur am Halt und an der Familie: der Schlüssel des Stamms, die Fahrzeuge aus Stamm und Gruppen zusammen und die
  Route des Stamms, wenn der Halt an ihr liegt (2 km), sonst die nächste unter der des Stamms und denen der Gruppen, die es
  bei Beginn des Halts schon gab. Ein Halt von vor dem Teilen bleibt damit, wo ihn die Seite schon zeigte, auch nach dem
  Abzweig; ein Umzug, auch zurück oder ein zweiter, ändert nichts. Das Ziel zählt ebenso: Ist der Halt das Ziel eines
  Konvois der Familie auf dieser Seite, steht er für alle dort.
  Es gilt auch, wenn nur eine der beiden auf der Seite steht.
- Steht eine Gruppe noch an einem gemeinsamen Halt und auf derselben Seite, spart die Linie der weitergefahrenen ihn aus,
  und ihre Fotos von dort warten, beides höchstens 24 h. Nicht an einem öffentlichen Ziel und nicht in der Bilanz.
- Umgezogene Fahrzeuge vertreten den Stamm nicht mehr, füllen aber bis zum Teilen seine Funklöcher.
- Verzögerung, Vergröberung und Positivliste bleiben, wie sie sind. Kein neues Feld im Vertrag.
- Fotos, Telegram-Gruppe, WhatsApp-, Foto- und Presse-Zugänge bleiben beim Stamm. Die Gruppe kann eigene bekommen.
  Bekannte Grenze: Ein Foto, das ein Fahrer der Gruppe über einen Zugang des Stamms schickt, liegt beim Stamm und folgt
  dessen Schutzbereich. Es kann erscheinen, während die Gruppe noch am fotografierten Ort rastet; das prüft die Presse.
- Die Gruppe bekommt auf der Seite nie von selbst einen eigenen Zielpunkt; es gilt ihr Ziel aus der Planung, vergröbert. Das
  Ziel aus dem Dialog ist oft das Lager und ginge mit `destination_exact` sonst metergenau hinaus, auch wenn der Schalter erst
  später angeht. Ist er schon an, sagt es ein Hinweis nach dem Teilen.
- Hat die Seite eine freigegebene Bilanz, kann keine Gruppe dazukommen und kein Fahrzeug eines ihrer Konvois umziehen
  (409): erst die Bilanz zurücknehmen. Sonst zählte ein Lkw doppelt.

## Reihenfolge

1. Teilen und Verschieben in Backend und Planung **zusammen mit** dem Fahrer-Link. Einzeln ausgeliefert verlören Fahrer
   ihr Fahrzeug.
2. Aktionsseite mit gemeinsamen Halten.
3. Umschalter in der Tracking-Ansicht.
4. Folge-PR in der Begleit-App (`gruppe`, `?fahrzeug=`).

Bis Schritt 2 da ist, kann eine Gruppe nicht auf eine Aktionsseite, auf der ihr Stamm steht.

## Prüfen

- Regel ohne Datenbank: Zuordnung, Vorauswahl der Wegpunkte, gemeinsamer Halt an nur einem Parkplatz.
- Durch die App, am echten Kanal: teilen, während ein Gerät sendet, und danach kommt die nächste Position in der Gruppe an und
  nirgends sonst; wiederholte Meldung; alter Client ohne Kennung; gesperrter Link; anderer Unterkonvoi bleibt unerreichbar;
  Senden aus der Tracking-Ansicht; belegtes Fahrzeug der anderen Gruppe gilt als belegt.
- E2E: Dialog, Fahrer-Link mit laufendem GPS über das Teilen hinweg.
- Die Fahrt vom 2026-12-28 nachgestellt: Shkodra „angekommen“, die andere Gruppe unterwegs.

## Dem Umsetzenden überlassen

Form der Endpunkte, Ort des Codes, Darstellung im Dialog im Rahmen der Skizze, Texte, Zuschnitt der Tests.
