# Konvoi zusammenführen und Teilungen planen

Baut auf `2026-12-28-konvoi-teilen-design.md` auf (Stamm, Gruppe, Familie, Umziehen). Was dort steht, gilt weiter,
soweit hier nichts anderes steht.

## Worum es geht

Der „Albanien Konvoi“ fuhr gemeinsam bis Durrës und teilte sich: ein Teil nach Shkodra, einer nach Pogradec. Auf dem
Rückweg sollen die Gruppen wieder als ein Konvoi geführt werden, und beides soll sich schon vor der Abfahrt über
Wegpunkte planen lassen.

Vorgaben des Auftraggebers: Zusammenführen auf dem Rückweg; Teilen und Zusammenführen in der Vorplanung über Wegpunkte;
am Wegpunkt mit Bestätigung, Automatik wählbar („A mit B“).

Annahme, dem Auftraggeber genannt und nicht widersprochen: Hin- und Rückfahrt sind **ein** Konvoi.

## Ziele

- Eine Gruppe in einem Schritt zurückholen, auch während der Fahrt. Strecke, Fotos und Ankunft der Gruppe bleiben.
- Teilungspunkt, Gruppen und Treffpunkt vor der Abfahrt planen, mit Route und Zeiten je Gruppe und Wartezeit am Treffpunkt.
- Bis zum Teilungspunkt wird ein Konvoi geführt: eine Marschfolge, eine Karte, ein Alarmkanal.
- Der Fahrer-Link gilt die ganze Fahrt über, niemand stellt etwas um.

## Nicht-Ziele

- Keine Teilung innerhalb einer Gruppe. Mehrere Teilungen nacheinander oder mehrere Gruppen an einem Punkt gehen.
- Kein Zusammenführen von Konvois, die nicht aus einer Teilung stammen.
- Keine MCP-Werkzeuge zum Teilen oder Zusammenführen.
- Kein automatischer Vorschlag, wo man sich trifft.

## Was nicht passieren darf

- Die Linie einer zusammengeführten Gruppe verschwindet von der Aktionsseite oder aus der Bilanz.
- Ein gemeinsamer Halt, auch der am Treffpunkt, steht an zwei Parkplätzen.
- Der Rückweg wird ohne die Maße der Fahrzeuge geroutet, die am Treffpunkt wieder dazukommen.
- Die Automatik teilt wegen fehlender oder alter Positionen.
- Ein Lkw oder ein Kilometer zählt doppelt.

## Wege

Für die Planung:

1. **Gruppe als vorbereiteter Unterkonvoi** (gewählt). Er hat eigene Wegpunkte, Route und Zeiten, aber bis zur Teilung
   keine Fahrzeuge, nur eine Vormerkung. Routing, Zeitplan, Karte und Ausdruck arbeiten schon je Konvoi, und das
   Teilen bleibt das vorhandene Umziehen.
2. **Wegpunkte tragen eine Gruppe, alles in einem Konvoi.** Näher am Bild, aber `order_index`, Route, Zeitplan, Halte,
   Prognose und Restroute rechnen alle mit genau einer Linie je Konvoi und müssten umgebaut werden.
3. **Gruppen ab Start getrennt.** Wenig Arbeit, aber auf dem gemeinsamen Stück führt man zwei Konvois.

Am Wegpunkt: Bestätigung (A), Automatik (B) oder nur Verknüpfung (C). Gewählt vom Auftraggeber: **A als Standard, B als
Schalter je Konvoi**, Standard aus.

## Grundsatz: der Stamm fährt durch

Der Stamm behält die ganze Reise, vom Start bis zum letzten Ziel. An der Teilung fährt immer ein Teil **im Stamm** weiter,
die anderen gehen in Gruppen und kommen in den Stamm zurück. Damit bleibt seine Route eine gewöhnliche Route.

    Albanien Konvoi (Stamm)            Gruppe „Ost“
    Start München
    Fähre Bari
    ⑂ Hafen Durrës      ───────────►   FFB - JU 82, STA-HR 190
    Shkodra                            Pogradec  (Ziel der Gruppe)
    ⑃ Treffpunkt        ◄───────────   Treffpunkt
    Fähre Durrës
    Ziel München

Mindestens ein Fahrzeug bleibt im Stamm. Ohne Treffpunkt endet die Gruppe an ihrem Ziel; das ist das Teilen von heute.

# Schritt 1: Zusammenführen von Hand

Für sich nutzbar, auch für Gruppen, die ohne Plan entstanden sind.

## Was der Planer sieht

„Gruppen zusammenführen“ am Stamm und an der Gruppe (Knopf und Kontextmenü), für `admin` und `planer`.

    Gruppen zusammenführen
    Gruppe        [Albanien Konvoi – Ost  ▾]   FFB - JU 82, STA-HR 190
    Zurück in     Albanien Konvoi
    Treffpunkt    [Adresssuche, optional   ]
    Neues Ziel    ( ) unverändert  (•) zurück zum Start  ( ) [Adresssuche]
    Marschfolge   (•) hinten anhängen  ( ) wie vor der Teilung
    Der Fahrer-Link gilt für alle weiter.
                                   [Abbrechen] [Zusammenführen]

- Beide müssen in Planung, aktiv oder unterwegs sein. Ist einer abgeschlossen, sagt die Meldung (409), dass er erst wieder
  aktiv werden muss.
- Ein neues Ziel macht das bisherige Ziel des Stamms zum letzten Wegpunkt; danach folgen Treffpunkt und neues Ziel.
  Gefahrene Wegpunkte bleiben. Danach wird die Route des Stamms berechnet; scheitert das, bleibt die Zusammenführung
  bestehen, wie beim Teilen.
- Wer Spitzenführer der Gruppe war, verliert die Funktion, wenn der Stamm einen hat; das Ergebnis sagt es.
- Im Dialog lassen sich Fahrzeuge abwählen (liegen geblieben, noch nicht da). Dann bleibt die Gruppe mit ihnen offen;
  zusammengeführt ist sie erst, wenn das letzte zurück ist.
- **Rückgängig** geht eine Stunde lang. Beim Zusammenführen wird der Planungsstand beider Konvois festgehalten (Ziel, Wegpunkte,
  Route, Marschfolge, Sonderfunktionen, gesperrte Links) und dabei wiederhergestellt. Positionen, Status und gefahrene Punkte
  bleiben, wie sie sind. Hat jemand inzwischen am Planungsstand etwas geändert, geht es nicht mehr (409 mit Grund).

## Regeln: Daten

- Neue Spalte `convoys.zusammengefuehrt_at`. Die Gruppe bleibt als Konvoi stehen, Status `completed`, `parent_convoy_id` und
  `geteilt_at` bleiben. Sie lässt sich nicht wieder aktivieren, sondern nur durch „Rückgängig“ öffnen, und in der
  Konvoiliste steht sie als „zusammengeführt am …“.
- **Welche Fahrzeuge dabei waren, bleibt festgehalten**: neue Tabelle `gruppen_fahrten` (Gruppe, Fahrzeug, `von`, `bis`,
  Reihenfolge, Spitze, Name und Farbe wie in `fahrt_punkte`; `vehicle_id` `SET NULL`). Grund: Aktionsseite und Bilanz lesen
  heute nur die Fahrzeuge, die gerade im Konvoi stehen. Eine leere Gruppe hätte keine Linie.
- Umgezogen wird mit dem vorhandenen `_umziehen`, alle Fahrzeuge in einer Transaktion unter Sperre des Stamms.
- Derselbe Weg gilt, wenn jemand mit „In andere Gruppe verschieben“ das letzte Fahrzeug holt: Die leere Gruppe wird
  gefragt, ob sie als zusammengeführt gelten oder gelöscht werden soll (falsch geteilt).
- Audit: `convoy.zusammengefuehrt`, `convoy.zusammenfuehren_rueckgaengig`. Export und Wiederherstellungspunkte nehmen
  Spalte und Tabelle mit.

## Regeln: Fahrer-Link, Tracking, Alarme

Wie beim Teilen in Gegenrichtung: Belegung, Reserve, Quittungen, Tracker und Verbindungen folgen dem Fahrzeug, der Frame
`gruppe` meldet den Stamm. Eigene Links der Gruppe werden dabei gesperrt; der Dialog sagt das, wenn es welche gibt. Offene
Alarme gehen mit in den Stamm.

## Regeln: Aktionsseite und Bilanz

- **Die Gruppe behält ihren Eintrag** mit Linie, Fotos und Fahrzeugzahl. Gerechnet wird aus `gruppen_fahrten`, nur bis
  `bis`. Die Linie endet am Treffpunkt nach denselben Regeln wie jede andere, also mit Abstand zu einem Halt dort.
- **Verzögert wie alles andere**: Die Seite zeigt die Zusammenführung, das neue Ziel, die neue Route und die neue
  Kilometerzahl erst, wenn die Stichzeit sie erreicht. Bis dahin gilt der alte Stand.
- **Ein Halt behält seinen Ort, auch wenn sich das Ziel ändert.** Heute wird er bei jedem Abruf aus dem jetzigen Ziel und der
  jetzigen Route bestimmt; mit „zurück zum Start“ spränge der Halt in Shkodra samt Fotos vom Rasterfeld auf einen Parkplatz. Deshalb
  hält das Zusammenführen bisheriges Ziel und Route des Stamms mit Zeitpunkt fest, und ein Halt nimmt den Stand, der bei
  seinem Beginn galt.
- **Kein zweiter Ort am Treffpunkt**: Der Halt dort gehört der Familie, Parkplatz und Schutzbereich kommen aus Schlüssel und
  Route des Stamms.
- **Status der Gruppe**: am Ziel „angekommen“, auf dem Weg zum Treffpunkt wieder „unterwegs“, beides wie heute. Nach dem
  Zusammenführen meldet das Backend `pause` am letzten gezeigten Ort und dazu ein **neues, optionales** Feld. Ein
  neuer EventTracker zeigt daraufhin „Wieder beim Konvoi“ ohne eigenen Marker, ein älterer läuft mit „Pause“ weiter (wie bei `ferry`).
- **Linie des Stamms ohne den Abstecher**: Vertritt ein zurückgekehrtes Fahrzeug den Stamm, zählen seine Punkte bis zur Teilung und ab
  der Rückkehr. Dazwischen steht der Verlauf eines im Stamm gebliebenen Fahrzeugs; fehlt der, ist es ein Funkloch wie jedes andere.
  Zusammengesetzt wird vor `lage`, nicht darin. So bleiben Strecke und Fotos bis Shkodra, auch wenn der Spitzenführer aus der Gruppe kommt.
- **Fahrzeugzahl**: am Stamm die Fahrzeuge, die zur Stichzeit in ihm fahren; an der Gruppe die, mit denen sie fuhr.
- **Bilanz**: jeder Lkw zählt einmal, seine Kilometer bei der Gruppe bis zur Rückkehr, sonst beim Stamm. Heute rechnet sie je Eintrag
  Kilometer mal Fahrzeuge; das reicht nicht mehr. Summiert wird je Fahrzeug, und die Fassung speichert die Zahl
  verschiedener Lkw und die Lkw-Kilometer. Bei freigegebener Bilanz geht Zusammenführen nicht (409), wie beim Teilen.
- **Fotos nach dem Zusammenführen**: Foto-Link, WhatsApp und Telegram der Gruppe gelten weiter. Was danach aufgenommen wurde, landet beim
  Stamm, entschieden an der einen Stelle, die Beiträge anlegt (`aktionsseite_beitrag`). Steht der Stamm nicht auf derselben Seite, wird das Foto mit Grund abgelehnt.
- Hat der Eintrag des Stamms einen eigenen Zielpunkt, bleibt der. Das Ergebnis sagt, dass ein Org-Admin ihn ändern kann.

## Regeln: Fahrtaufzeichnung

Der Abstecher steht nur im Bericht der Gruppe. Beim Zurückholen werden die Punkte aus der Zeit in der Gruppe nicht in die
Aufzeichnung des Stamms kopiert; dort steht für diese Zeit „in Gruppe Ost“. Der Positionsverlauf der Aktionsseite wird weiter
kopiert, weil ihn die gemeinsamen Halte brauchen.

# Schritt 2: Teilen und Zusammenführen planen

## Was der Planer sieht

In der Wegpunktliste „Hier teilen“ an einem Wegpunkt (Knopf und Kontextmenü):

    Teilung am Hafen Durrës
    Gruppe          [Ost                 ]
    Fahrzeuge       [x] FFB - JU 82  [x] STA-HR 190  [ ] IN-WW 3245
    Ziel der Gruppe [Pogradec            ]
    Treffpunkt      [Raststätte …  ▾]  späterer Wegpunkt des Konvois, neu, oder keiner
    [ ] Automatisch teilen und zusammenführen (gilt für den ganzen Konvoi)

- Die Liste zeigt die Gruppe eingerückt zwischen ⑂ und ⑃ mit eigenen Wegpunkten, Halten, Zeiten und Hinweisen. Bearbeitet
  wird sie wie ein Konvoi. Die Karte zeichnet beide Strecken in verschiedenen Farben.
- Fahrzeuge bleiben bis zur Teilung in der Marschfolge des Stamms, mit einem Abzeichen ihrer Gruppe.
- Wird ein Teilungs- oder Treffpunkt gelöscht oder so umsortiert, dass der Treffpunkt vor der Teilung läge, wird das mit
  Grund abgelehnt. Wer die Teilung verwirft, nimmt „Teilung entfernen“.

## Regeln: Daten

- Neue Tabelle `geplante_teilungen`: Stamm, Gruppe, Wegpunkt der Teilung, Wegpunkt des Treffpunkts (leer = keiner), Wegpunkt
  des Gruppenziels, Fahrzeuge, `geteilt_at`, `zusammengefuehrt_at`.
- Die vorbereitete Gruppe ist ein Unterkonvoi mit `geteilt_at` leer. Sie gehört damit **noch nicht** zur Familie: Fahrer-Link,
  Belegung und Aktionsseite sehen sie bis zur Teilung nicht. Sie lässt sich nicht von Hand aktivieren.
- `convoys.auto_teilen`, Standard aus.
- Ein Fahrzeug steht je Teilungspunkt in höchstens einer Gruppe. Wird es aus dem Stamm entfernt, fällt die Vormerkung.

## Regeln: Route

- Geplant wird für die Gruppe nur ihr Stück, vom Teilungspunkt über ihr Ziel zum Treffpunkt. Bei der Teilung bekommt sie wie
  heute die ganze Strecke ab Start, zusammengesetzt aus dem gemeinsamen Teil des Stamms und ihrem geplanten Stück, **ohne**
  neue Anfrage an GraphHopper: Eine Teilung darf nicht an einem fremden Dienst hängen.
- Die Gruppe wird mit den Maßen ihrer vorgemerkten Fahrzeuge geroutet.
- **Der Stamm wird immer mit den Maßen aller geroutet, die im Stamm fahren oder noch zurückkommen**, auch wenn er nach der
  Teilung neu berechnet wird. Sonst führte der Rückweg unter eine Brücke, die nur die Verbliebenen passieren. Preis: Auf seinem
  getrennten Stück kann er einen Umweg fahren, den er allein nicht bräuchte. Die Oberfläche nennt das Fahrzeug, das ihn verursacht.

## Regeln: Zeitplan

- Die Gruppe fährt am Teilungspunkt mit der Abfahrt des Stamms los.
- Die Wartezeit steht in einer eigenen Spalte neben der Haltezeit, sonst wüchse die eingegebene Haltezeit bei jedem Nachziehen. Die
  Abfahrt enthält beide. Für die Halte-Empfehlung zählt Warten wie Halten.
- **Am Treffpunkt gilt die späteste Ankunft.** Der Stamm fährt frühestens dann weiter, und seine Haltezeit zählt ab da. Wer
  früher da ist, sieht seine Wartezeit („Ost wartet 1 h 20“).
- Eine feste Abfahrt am Treffpunkt bleibt fest. Kommt jemand danach an, warnt der Plan mit Name und Minuten.
- Ändert sich die Zeit in einem Konvoi der Familie, ziehen die anderen nach (`zeitplan.nachziehen`).
- Lenk- und Ruhezeiten rechnet jede Strecke für sich ab Start. Hat eine Gruppe am Treffpunkt länger ohne Pause gelenkt als der
  Stamm, steht dort ein Hinweis; die Empfehlungen danach folgen dem Stamm. Die Begleit-App und die Prognose
  behandeln den Treffpunkt wie jeden Halt.

## Regeln: Teilen und Zusammenführen am Punkt

**Mit Bestätigung (Standard).** Ist der Punkt erreicht, erscheint in Planung und Tracking-Ansicht bei `admin` und `planer`:
„Teilungspunkt Hafen Durrës erreicht: Ost jetzt teilen?“ mit [Teilen] [Später]. „Später“ gilt für dieses Gerät 15 Minuten.
Von Hand geht beides jederzeit, auch vor oder nach dem Punkt. Andere Fahrzeuge als geplant lassen sich dabei wählen.

**Automatisch (Schalter).** Dieselbe Prüfung im Backend alle 15 s, strenger:

| | gilt als erreicht (Hinweis) | automatisch erst, wenn |
|---|---|---|
| Teilung | ein Fahrzeug war im Umkreis von 500 m um den Punkt | ein vorgemerktes Fahrzeug über 2 km auf dem Stück der Gruppe **und** über 2 km neben der Route des Stamms ist, zwei Positionen hintereinander |
| Zusammenführen | je ein Fahrzeug von Stamm und Gruppe im Umkreis von 1 km um den Treffpunkt | **alle** Fahrzeuge der Gruppe und mindestens eines des Stamms fünf Minuten lang im Umkreis von 1 km sind, alle mit Positionen der letzten 10 min |

- **Schweigt ein Fahrzeug der Gruppe oder ist es zurückgeblieben, führt die Automatik nicht zusammen.** Dann bleibt der Hinweis, und
  die Führung wählt im Dialog, wer zurückkommt. Sonst zöge ein in Pogradec liegen gebliebener Lkw still mit um.
- Der Treffpunkt zählt erst, wenn die Gruppe seit der Teilung an ihrem Ziel oder über 5 km vom Treffpunkt weg war. Teilung
  und Treffpunkt liegen oft am selben Hafen; sonst führte die Automatik gleich wieder zusammen.
- Automatisch geteilt werden alle vorgemerkten Fahrzeuge, auch schweigende: Sie waren so geplant, und „Verschieben“ holt eines zurück.
- Automatisch nur bei laufendem Stamm, gültiger Lizenz und nicht abgelaufenem Plan der Organisation, und nicht bei freigegebener Bilanz.
- Danach sagt ein Hinweis, was geschah, mit „Rückgängig“ (Regel aus Schritt 1). Bei einer
  geplanten Teilung wird die Gruppe wieder zur Vorbereitung; hat ihr Eintrag auf der Aktionsseite schon Beiträge, geht es nicht mehr. Nach „Rückgängig“ löst
  derselbe Punkt nicht noch einmal automatisch aus.
- Mehrere Backends: Entschieden wird unter der Sperre des Stamms und am Stand der Datenbank, nie zweimal.
- Audit nennt `automatisch` ohne Handelnden, wie beim automatischen Aktivieren.

## Regeln: Aktionsseite

- Eine geplante Gruppe geht **nie** von selbst hinaus. Der Org-Admin kann ihren Eintrag vorher anlegen (Name, Zielname, Farbe);
  sichtbar wird er mit der Teilung und mit der Verzögerung der Seite. So verrät die Seite keine Pläne.
- „Angekommen“ gilt für die Gruppe an ihrem Ziel (Pogradec), nicht am Treffpunkt. Angezeigt wird es vergröbert, wenn sie keinen eigenen
  Zielpunkt hat.

## Ausdrucke

Marschbefehl, Word-Vorlage, Roadbook und GPX des Stamms nennen Teilung und Treffpunkt mit Zeit, Gruppe und Fahrzeugen, unter den
Durchlaufpunkten der FwDV-Gliederung und nicht als neue Ziffer. Jede Gruppe bekommt ihren eigenen Ausdruck ab dem Teilungspunkt. In der Vorlage kommt nur eine
Liste `teilungen` hinzu.

# Reihenfolge und Prüfung

1. Schritt 1 als eigener PR, dazu der kleine PR am EventTracker. Danach ein Release.
2. Schritt 2a: planen, routen, Zeitplan, Ausdrucke, mit Bestätigung. 2b: Automatik.

Geprüft wird vor allem: ein Halt am alten Ziel steht nach dem Zusammenführen am selben Ort; die Linie des Stamms bleibt vollständig, wenn
ein Rückkehrer ihn vertritt; Linie und Fahrzeugzahl der Gruppe nach dem Zusammenführen; derselbe Parkplatz am Treffpunkt in beiden
Einträgen; die Seite zeigt die Zusammenführung nicht vor der Stichzeit; Rückweg mit dem höchsten zurückkehrenden Fahrzeug; keine
Automatik ohne frische Positionen; gleichzeitiges Bestätigen und Automatik teilen nur einmal; Fahrer-Link am echten Kanal über beide Wechsel.

# Dem Umsetzer überlassen

Namen von Endpunkten und Komponenten, Farben der Strecken, Wortlaut kurzer Meldungen, Zuschnitt der Migrationen.
