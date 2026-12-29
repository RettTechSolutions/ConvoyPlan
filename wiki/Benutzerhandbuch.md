# Benutzerhandbuch

Dieses Handbuch richtet sich an Planer, Fahrer und Administratoren, die ConvoyPlan im Alltag verwenden.

---

## Rollen

| Rolle | Berechtigungen |
|---|---|
| **Beobachter** | Routen und Live-Tracking lesen |
| **Fahrer** | Eigene Position aktualisieren, Fahrzeugstatus setzen |
| **Planer** | Konvois erstellen und bearbeiten, Fahrzeuge zuordnen, Routen berechnen |
| **Admin (Org)** | Alle Planer-Rechte + Organisationsverwaltung |
| **Superadmin** | Vollzugriff auf alle Bereiche und Benutzer |

---

## Anmeldung

1. Die Anwendung im Browser öffnen (z. B. `https://convoy.example.com`).
2. E-Mail-Adresse und Passwort eingeben.
3. Auf **Anmelden** klicken.

> Beim ersten Start der Instanz wird automatisch auf den **Setup-Wizard** weitergeleitet. Dieser muss zuerst abgeschlossen werden, bevor eine Anmeldung möglich ist.

---

## Ersteinrichtung (Setup-Wizard)

Der Setup-Wizard erscheint automatisch beim ersten Start.

### Schritt 1 – Superadmin-Account

E-Mail-Adresse und Passwort für den Superadmin-Account eingeben. Dieser Account hat vollen Zugriff auf alle Einstellungen.

### Schritt 2 – Domain und SSL

- **Domain:** Den vollständigen Domainnamen eingeben (z. B. `convoy.example.com`). Für lokale Tests `localhost` verwenden.
- **TLS-Modus wählen:**
  - *Let's Encrypt* – automatisches öffentliches Zertifikat (erfordert öffentlich erreichbare Domain)
  - *Eigenes Zertifikat* – PEM-Zertifikat und Schlüssel hochladen
  - *Intern* – selbstsigniertes Zertifikat für lokale Nutzung

### Schritt 3 – Abschluss

Caddy wird automatisch neu geladen. Danach ist die Anmeldung direkt möglich.

---

## Kontextmenü (rechte Maustaste)

Fast überall, wo eine Zeile oder ein Punkt Knöpfe trägt, öffnet die **rechte Maustaste**
ein Menü mit denselben Aktionen — am Telefon **lange drücken**, per Tastatur die Taste
*Kontextmenü* oder **Umschalt+F10**. Das Menü ist eine Abkürzung: alles darin gibt es
auch als Knopf.

![Kontextmenü auf der Karte der Planung: Start, Ziel, Wegpunkt oder Halt an der angeklickten Stelle, Route berechnen, Sperrungen, Koordinaten kopieren](bilder/kontextmenue-karte.jpg)

*Rechtsklick auf die Karte: oben die Koordinaten der Stelle, darunter, was sich dort setzen lässt.*

Um einen Wegpunkt oder ein Fahrzeug in Apple Karten oder Google Maps zu öffnen, braucht es das
Menü nicht: antippen und in der Blase den Knopf wählen
([Details](Live-Tracking#die-karte-in-der-begleit-app)).

| Wo | Was im Menü steht |
|---|---|
| **Karte der Planung** | Start/Ziel hier setzen, Wegpunkt oder Halt hier anlegen, Route berechnen, ganze Route zeigen, Karte einnorden, Sperrungen/Verkehrslage ein- und ausblenden, Koordinaten kopieren, in OpenStreetMap, Google Maps oder Apple Maps öffnen |
| **Marker auf der Karte** | Wegpunkt: bearbeiten, umsortieren, löschen · Start/Ziel: neu setzen · jeweils in OpenStreetMap, Google Maps oder Apple Maps öffnen |
| **Wegpunktliste** | Bearbeiten, auf Karte zeigen, nach oben/unten, an den Anfang/ans Ende, Koordinaten kopieren, in OpenStreetMap, Google Maps oder Apple Maps öffnen, löschen · Start/Ziel-Zeile: neu setzen, Kartenlinks |
| **Fahrzeuge** | Bearbeiten, zum Verband hinzufügen bzw. herausnehmen, Funkrufname/Kennzeichen kopieren, löschen |
| **Marschfolge** | Eine Position vor/zurück, an die Spitze, ans Ende, aus dem Verband nehmen |
| **Marschverband** (Kopf der Seitenleiste) | Bearbeiten, Route berechnen, Marschbefehl, Roadbook, GPX, Tracking-Ansicht, Link kopieren, öffentlich teilen |
| **Konvoi-Ansicht (Tracking)** | Fahrzeug auf Karte zeigen, Karte folgen lassen, Funkrufname und Position kopieren; auf der Karte Punkt in OpenStreetMap, Google Maps oder Apple Maps öffnen, im manuellen Modus „Meine Position hierher" |
| **Karte der Begleit-App** (lange drücken) | Koordinaten der Stelle kopieren, in OpenStreetMap, Google Maps oder Apple Maps öffnen |
| **Org-Admin** | Mitglieder: Rolle wechseln, E-Mail kopieren, entfernen · Leitstellen · GPS-Freigaben · KI-Verbindungen |
| **Admin-Bereich** | Benutzer: bearbeiten, aktiv/Superadmin schalten, Passwort, MFA, löschen · Organisationen · Leitstellen · API-Keys |

<table>
<tr>
<td width="50%"><img src="bilder/kontextmenue-wegpunkte.png" alt="Kontextmenü an einem Wegpunkt: Bearbeiten, Auf Karte zeigen, Nach oben/unten, An den Anfang, Ans Ende, Koordinaten kopieren, Löschen"></td>
<td width="50%"><img src="bilder/kontextmenue-mitglieder.png" alt="Kontextmenü an einem Mitglied im Org-Admin: aktuelle Rolle markiert, andere Rollen wählbar, E-Mail kopieren, Entfernen"><br><br><img src="bilder/kontextmenue-benutzer.png" alt="Kontextmenü an einem Benutzer im Admin-Bereich: Schalter Aktiv und Superadmin mit Stand, Passwort, E-Mail kopieren, Löschen"></td>
</tr>
<tr>
<td><em>Wegpunktliste: umsortieren ohne Ziehen.</em></td>
<td><em>Org-Admin und Admin-Bereich: Punkt bzw. Haken zeigen den aktuellen Stand. Was gerade nicht geht, ist ausgegraut — z. B. Passwort per E-Mail ohne eingerichteten Mailversand.</em></td>
</tr>
</table>

In **Eingabefeldern**, auf **Links** und auf **markiertem Text** bleibt das gewohnte Menü des
Browsers (Einfügen, Kopieren, in neuem Tab öffnen). Wer es auch anderswo braucht, hält beim
Rechtsklick **Umschalt** gedrückt.

Mit der Tastatur: **Pfeiltasten** wählen, **Enter** führt aus, **Esc** schließt; ein
Anfangsbuchstabe springt zum passenden Eintrag.

---

## Fahrzeuge verwalten

Fahrzeuge werden einmalig angelegt und können dann beliebigen Konvois zugeordnet werden.

### Fahrzeug anlegen

1. In der Planung den Tab **Fahrzeuge** öffnen und **+ Neu** klicken.
2. Optional eine **Vorlage** antippen (Pkw, Mini-Bus, 7,5 t, 16 t, 40 t). Sie füllt Maße und Gewichte mit Richtwerten.
3. Felder ausfüllen und die Werte der Vorlage prüfen:
   - **Name**, **Funkrufname** (z. B. `RTW 1-1`) und **Kennzeichen**
   - **Höhe, Länge und Breite mit Spiegeln** (cm)
   - **Gewicht** und **größte Achslast** (kg)
   - **Antriebsart und Tank- bzw. Akkudaten** (für die Kraftstoffplanung)
4. **Speichern**.

Zum Bearbeiten öffnet ✏️ denselben Dialog. Alle Felder und die Werte der Vorlagen: [Fahrzeugverwaltung](Fahrzeuge).

---

## Marschverband planen

### Neuen Konvoi erstellen

1. **Planung** im Menü öffnen.
2. **Neuer Konvoi** klicken und den Wizard starten:
   - Name und Beschreibung eingeben
   - Startzeit festlegen
   - Marschgeschwindigkeiten (innerorts / außerorts) eintragen
   - Fahrzeuge aus der Liste auswählen und zuordnen

### Wegpunkte setzen

1. Den Konvoi öffnen und zur **Kartenansicht** wechseln.
2. Auf der Karte Klicken um Wegpunkte zu setzen, oder über die Seitenleiste manuell hinzufügen.
   - Alternativ zum Kartenklick lässt sich jeder Punkt über die **Adresssuche** setzen: Start, Ziel und jeder Wegpunkt haben ein eigenes Suchfeld, das schon während des Tippens Vorschläge liefert. Auch **Koordinaten** gehen dort, so wie Karten-Apps sie kopieren: `42.08748, 19.50783` oder `42°05'14.9"N 19°30'28.2"E` (Breite zuerst).
3. Für jeden Wegpunkt kann festgelegt werden:
   - **Typ:** Start, Stopp, Kontrollpunkt, Tankhalt, Technischer Halt
   - **Haltezeit** in Minuten oder feste **Abfahrtszeit**
   - **Zweck / Notiz**

### Route berechnen

1. Mindestens Start- und Zielpunkt setzen.
2. **Route berechnen** klicken.
3. GraphHopper berechnet die Route; ConvoyPlan erstellt automatisch den Zeitplan mit streckenproportionalen Ankunfts- und Abfahrtszeiten je Wegpunkt (ein Wegpunkt bei 40 % der Strecke bekommt auch 40 % der Fahrzeit als ETA). Der **Zeitplan**-Tab zeigt zusätzlich eine **Abmarsch**-Zeile (Startzeit) und eine **Ziel**-Zeile mit der Gesamt-Ankunftszeit.
4. Was die Berechnung über die Strecke sagt, steht im Tab **Route**: Tank- bzw. Ladestopp, empfohlene Halte, **Durchfahrtshöhen** und **Gewichtsgrenzen**. Die Zahl am Tab nennt die offenen Hinweise – rot bei fehlendem Tankstopp, enger Durchfahrt oder überschrittener Grenze. Gibt es Hinweise, öffnet ConvoyPlan nach der Berechnung den Tab **Route**, sonst den **Zeitplan**. Höhen und Gewichte stehen eingeklappt mit ihrem Befund in einer Zeile und klappen von selbst auf, sobald eine Stelle zu prüfen ist.

### Konvoi bearbeiten

Bestehende Konvois können jederzeit vollständig bearbeitet werden: Name, Beschreibung, Start-/Endzeit, Geschwindigkeitsprofile und Wegpunkte.

---

## Teilverbände (Sub-Convoys)

Für mehrstufige Marschverbände können Teilverbände angelegt werden.

1. Einen Konvoi öffnen.
2. **Neuer Teilverband** klicken.
3. Name und Fahrzeuge des Teilverbandes eingeben.
4. Der Teilverband ist dem übergeordneten Konvoi zugeordnet.

Fährt ein Teil eines bestehenden Konvois woanders hin, nimm stattdessen [**Konvoi teilen**](Konvoi-Planung#konvoi-teilen): Die
Gruppe übernimmt Fahrzeuge, Status und gefahrene Strecke, und der Fahrer-Link gilt weiter. Sie lässt sich später wieder
[zusammenführen](Konvoi-Planung#gruppen-wieder-zusammenführen) oder schon
[vor der Abfahrt planen](Konvoi-Planung#teilungen-schon-vor-der-abfahrt-planen).

---

## Export und Freigabe

### Marschbefehl als PDF

1. Konvoi öffnen → Reiter **Export**.
2. **PDF herunterladen** klicken.
3. Der Marschbefehl enthält Zeitplan, Wegpunkte, Fahrzeugliste und Kanalwechsel.

### GPX / JSON exportieren

1. Konvoi öffnen → Reiter **Export**.
2. **GPX exportieren** oder **JSON exportieren** wählen.
3. Die Datei kann in Navigationsgeräten oder zur Dokumentation verwendet werden.

### Route importieren

1. Konvoi öffnen → Reiter **Export** → Abschnitt **Import**.
2. GPX-Track oder GeoJSON-Datei hochladen.
3. Die Route wird in den Konvoi übernommen.

### Tracking-Link (Freigabe ohne Login)

1. Konvoi öffnen → **Teilen** (Dialog **Live-Tracking teilen**).
2. Rolle des Links wählen:
   - **Nur ansehen** – Empfänger verfolgen den Verband live (Viewer).
   - **Fahrer** – Empfänger können zusätzlich ohne Konto ein Fahrzeug wählen und Position/Status senden.
3. Passwortschutz wählen: *ohne Passwort*, *Passwort generieren* (10 Zeichen, wird **nur einmal** angezeigt) oder *Passwort selbst setzen* (min. 4 Zeichen).
4. **Link erstellen** und den Link – bei Passwortschutz getrennt davon das Passwort – weitergeben.

Die Liste **Vorhandene Links** zeigt Rolle, Passwortschutz, letzten Zugriff und Aufrufzähler; **Widerrufen** macht einen Link sofort ungültig.

> Ein **Fahrer-Link ist ein Schreibzugriff**: Wer ihn hat, kann für ein beliebiges Fahrzeug des Konvois Position und Status senden – ein versehentlich gesetzter Ausfall alarmiert alle Beteiligten. Für Fahrer-Links deshalb immer ein Passwort setzen. Details: [Teilen & Öffentliche Ansicht](Teilen).

---

## Live-Tracking

### Als Fahrer

1. Den Konvoi öffnen → Reiter **Tracking** (oder einen **Fahrer-Tracking-Link** öffnen).
2. Das eigene Fahrzeug auswählen und die Browser-Standortfreigabe erlauben.
3. **Tracking starten** – die Position wird laufend übermittelt. Ohne HTTPS oder ohne Freigabe lässt sie sich per Tippen auf die Karte setzen.
4. Status im Reiter **Status** unter **Mein Status** melden:
   - *Geplant* → *Unterwegs* → *Angekommen*
   - **Techn. Halt** mit Dringlichkeit *Standard*, *Dringend* oder *Sehr dringend*
   - **Ausfall/Störung** als *Totalausfall – sofort halten* oder *Eingeschränkt – in Sicherheit fahren*
   - Zu Halt und Ausfall lässt sich eine kurze Bemerkung mitgeben.

> **Am Telefon:** Die Reiter der Seitenleiste scrollen seitlich (ein Pfeil zeigt verdeckte Reiter), Karten im Admin-Bereich lassen sich zuklappen, und die Kartenknöpfe der Tracking-Ansicht stehen hinter einem „⋯". Share-Link und Fahrer-Link ordnen Zeitplan und Karte untereinander an.

### Als Beobachter / Planer

1. Den Konvoi öffnen → Reiter **Tracking**.
2. Alle Fahrzeugpositionen werden in Echtzeit auf der Karte angezeigt, eingefärbt nach Status.
3. **Techn. Halt** und **Ausfall** lösen bei allen Verbundenen einen Alarm mit Banner, Ton und Vibration aus; über **Anzeigen** geht es in den Reiter **Status**, **Quittieren** blendet ihn aus.
4. Erreichte **Wegpunkte** und **Leitstellenwechsel** werden automatisch angekündigt, sobald die Spitze des Verbands den Punkt passiert.
5. Der Reiter **Zeitplan** zeigt die aktuelle **Verspätung** und für jeden Wegpunkt und das Ziel eine eigene **Prognose**. Haltezeiten, feste Abfahrten und Fähren sind darin eingerechnet ([so wird gerechnet](Live-Tracking#zeitplan-und-verspätungsprognose)).
6. Über **Norden** und **Fahrtrichtung** lässt sich die Karte ausrichten; reißt die Verbindung ab, meldet ein Banner den Ausfall der Übertragung.

Ausführlich: [Live-Tracking](Live-Tracking).

---

## Lagedaten

GeoJSON-Lagedaten können als zusätzliche Kartenebenen hochgeladen werden (z. B. Sperrzonen, Sammelplätze, Einsatzräume).

1. Konvoi öffnen → Reiter **Lage**.
2. **Layer hochladen** klicken und eine GeoJSON-Datei auswählen.
3. Der Layer wird sofort auf der Karte angezeigt.
4. Layer können ein- und ausgeblendet oder gelöscht werden.

---

## Systemstatus in der Planung

In der Planungsansicht zeigt eine kleine Statusleiste über der Karte mit farbigen Punkten, ob die Dienste erreichbar sind (Backend, Datenbank, Routing, Wetter, Sperren über Overpass, Autobahn-API), und daneben 👥 mit der Zahl der gerade aktiven Nutzer. Ein Klick klappt den **Systemstatus** mit Antwortzeiten, Wetter am Startort und der Zahl der Straßensperren auf.

- **Aktive Nutzer** zählt nur Mitglieder der **eigenen Organisation**, die gerade in der Planung sind. Auf einer gemeinsam genutzten Instanz sieht keine Organisation, wie viele bei einer anderen arbeiten. Superadmins, die in einer Organisation nachsehen, zählen nicht mit. In der Demo fehlt die Anzeige, weil jede Demo-Sitzung ihre eigene Organisation hat.
- **Overpass „ausgelastet"** (gelber Punkt) heißt nur, dass der öffentliche Overpass-Server gerade alle Plätze für diese Instanz belegt hat. Abfragen warten dann kurz und kommen trotzdem durch, notfalls über einen Ausweichserver; ein Ausfall ist das nicht. Den genauen Grund nennt der Tooltip. Auf der öffentlichen Statusseite heißt derselbe Zustand „eingeschränkt".

---

## Wetter und Sperrungen

### Wetter

- Das Wetter-Widget wird direkt auf der Planungskarte angezeigt.
- Daten kommen von Open-Meteo – kein API-Key erforderlich.

### Sperrungen und Baustellen

1. In der Kartenansicht das **Sperrungen-Layer** aktivieren.
2. Aktuelle Sperrungen und Baustellen entlang der gesamten Route werden angezeigt – zusammengeführt aus OpenStreetMap/Overpass, der offiziellen Autobahn-API (bund.dev), lizenzfreien offenen Baustellenfeeds (MobiData BW, Berlin VIZ) und optional DATEX-II-Feeds der mobilithek (weitere Bundesländer, auch mTLS-geschützt). Fällt eine Quelle aus, liefern die anderen weiterhin Ergebnisse. **Hinweis:** Die amtlichen Feeds sind je Land einzeln einzurichten (siehe [Verkehrsdaten](Verkehrsdaten)). Ohne dieses Setup kommen Sperrungen auf österreichischen und Schweizer Streckenteilen aus OpenStreetMap/Overpass und der Live-Verkehrslage. Auf der Karte sind die Meldungen nach Schweregrad eingefärbt (rot = Voll-/Sperrung, gelb = Warnung/Hindernis, orange = Baustelle).

Diese Ebene zeigt, *wo* etwas gemeldet ist. Ob der Verband durch eine **Autobahnbaustelle** passt und ob eine Sperrung zur geplanten Durchfahrt gilt, prüft ConvoyPlan getrennt davon nach jeder Routenberechnung: siehe [Autobahn: Baustellen und Sperrungen](Konvoi-Planung#autobahn-baustellen-und-sperrungen).

### Live-Verkehrslage (Stau)

Zeigt die Fließgeschwindigkeit entlang der Route als Ampel-Ebene (grün → gelb → rot) – wie bei Google Maps.

1. Die Funktion ist nur aktiv, wenn ein Superadmin einen HERE- oder TomTom-API-Key hinterlegt hat (Admin-Bereich oder Umgebungsvariable). Ohne Key erscheint kein Schalter.
2. Im Export-Tab bzw. auf der Planungskarte den Schalter **Verkehrslage laden** aktivieren.
3. Die Verkehrsdaten werden als farbige Linien direkt über die Karte gelegt.

> HERE/TomTom decken den gesamten DACH-Raum ab – anders als die regionalen offenen Baustellenfeeds. Die Nutzungsbedingungen des jeweiligen Anbieters sind vor Produktivbetrieb zu prüfen.

---

## Leitstellen und Kanalwechsel

Leitstellen definieren Zuständigkeitsbereiche. Bei der Routenberechnung werden automatisch Kanalwechselpunkte ermittelt und im Zeitplan sowie im PDF ausgewiesen.

### Leitstelle anlegen (Admin)

1. **Admin-Bereich** öffnen → Reiter **Leitstellen**.
2. **Neue Leitstelle** klicken.
3. Name und Anrufgruppe eintragen, bei Bedarf weitere Rufgruppen: **+ Standard-Rufgruppe** bietet Rettungsdienst, Feuerwehr und Bevölkerungsschutz zur Schnellwahl (der Cursor steht danach gleich im Kanal), **+ Eigene Rufgruppe** eine freie Zeile. Enter im Kanal-Feld legt die nächste Zeile an; leere Zeilen werden nicht gespeichert, eine Bezeichnung ohne Kanal hält das Speichern auf.
4. Zuständigkeitsgebiet angeben. Zwei Wege:
   - **Gebiete auswählen** (Standard) – Landkreis, Stadt, Bezirk oder Kanton **suchen** (Enter übernimmt den ersten Treffer) oder in der Karte anklicken: Landkreise und kreisfreie Städte (Deutschland), politische Bezirke (Österreich), Kantone (Schweiz) sowie Liechtenstein. Die Auswahl steht unter der Karte als Liste und lässt sich dort mit × wieder entfernen. Der Tooltip nennt Name, Bundesland bzw. Land und ggf. die Leitstelle, die es schon belegt. Beim Bearbeiten ist die gespeicherte Auswahl wieder da – zum Ergänzen genügt der neue Kreis.
   - **Fläche zeichnen** – freie Grenze direkt auf der Karte, für Zuständigkeiten, die keiner Verwaltungsgrenze folgen; Doppelklick oder **Fertig** schließt die Fläche.
   - Beim Bearbeiten lässt sich die Grenze außerdem aus einer GeoJSON- oder KML-Datei übernehmen.
   - **Gebiet entfernen** (beim Bearbeiten) merkt vor, das Gebiet beim Speichern zu löschen; ein gelber Hinweis sagt das, **Rückgängig** hebt es auf, ebenso ein neu gewähltes Gebiet. Ohne Gebiet bleibt die Leitstelle mit Namen und Rufgruppen bestehen, erscheint aber in keinem Kanalwechsel mehr.

   Ein Klick neben den Dialog schließt ihn nicht mehr; **Abbrechen**, ✕ und Escape fragen nach, sobald etwas eingetragen ist.

   Bereits vergebene Gebiete stehen von Anfang an grau gestrichelt auf der Karte – auch solche, die gezeichnet oder als GeoJSON/KML importiert wurden. Mit dem Mauszeiger darüber erscheint der Name der Leitstelle.

   Die Übersichtstabelle gruppiert Leitstellen nach Bundesland; Schweizer und Liechtensteiner Leitstellen stehen unter dem Landesnamen, weil es dort unterhalb des Bundes keine weitere Ebene gibt.

### Globale Leitstellen für die eigene Organisation anpassen (Org-Admin)

Stimmt ein globaler Eintrag für eure Organisation nicht – andere Anrufgruppe, eine Rufgruppe fehlt, das Gebiet ist zu klein –, müsst ihr nicht auf den Betreiber warten:

1. **Org-Admin** → Reiter **Leitstellen**, bei der globalen Leitstelle **✎ Anpassen**.
2. Anrufgruppe, Zusatzkanäle (Rufgruppen) oder Gebiet ändern.
3. **Für uns speichern** – die Fassung gilt sofort, aber nur für eure Organisation: in der Liste, auf der Karte und beim Kanalwechsel entlang der Route. Andere Organisationen sehen weiter den zentralen Stand.
   **Speichern & vorschlagen** – dasselbe, und der Betreiber bekommt die Änderung zur Prüfung. Er sieht dabei genau, was sich gegenüber dem zentralen Stand ändert (z. B. „Anrufgruppe: 468 → 470", „Zusatzkanäle: + Konvoi (471)").

Was danach passiert:

- **Freigegeben** – der zentrale Eintrag wird geändert und gilt für alle; eure eigene Fassung entfällt, weil sie nicht mehr nötig ist.
- **Abgelehnt** – eure Fassung bleibt für euch bestehen, mit dem Grund des Betreibers. Ihr könnt sie überarbeiten und erneut vorschlagen.
- **↺ Zurück zum zentralen Stand** verwirft eure Fassung jederzeit.

Ändert der Betreiber den zentralen Eintrag, nachdem ihr ihn angepasst habt, steht an eurer Fassung „zentral geändert". Wer den neuen Stand will, verwirft die eigene und passt neu an.

> **Hinweis:** Ein freigegebener Vorschlag ist für alle Organisationen dieser Instanz sichtbar. Rufgruppenpläne im BOS-Digitalfunk sind vielerorts *VS – Nur für den Dienstgebrauch*; schlagt nur vor, was alle Organisationen der Instanz sehen dürfen. Was nur euch betrifft, bleibt mit **Für uns speichern** bei euch.

### Zentraler Leitstellen-Katalog (selbst gehostete Instanzen)

Eine selbst gehostete Instanz holt die gepflegten Leitstellen vom Hersteller-Server – einmal kurz nach dem Start und danach täglich, im Admin-Bereich unter **Leitstellen → Zentraler Katalog** auch auf Knopfdruck (**Jetzt abgleichen**).

- **Nur mit Lizenz.** Der Katalog – Name, Gebiet, Anrufgruppe und Rufgruppen – ist gepflegte Arbeit des Herstellers und kommt nur mit gültigem, an diese Instanz gebundenem Lizenzschlüssel und laufendem Wartungsvertrag (plus 14 Tage). Eine Lizenz v3 muss dazu das Datenmodul enthalten (`daten-leitstellen`, für die Rastplätze `daten-rastplaetze`); eine Basislizenz bekommt keine gepflegten Daten. Ältere Schlüssel ohne Module beziehen weiter wie bisher. Fehlt das Modul, nennt die Karte das; nach dem Nachlizenzieren kommt die erweiterte Lizenz mit der nächsten Meldung an den Lizenzserver von selbst. Ohne Lizenz fragt die Instanz gar nicht erst; die Karte sagt, warum. Lehnt der Hersteller-Server ab (Vertrag abgelaufen, Schlüssel für eine andere Instanz, gesperrt), steht sein Grund in der Karte.
- **Geprüfte Stände.** Der Hersteller veröffentlicht den Katalog in Versionen. Jede Auslieferung ist für eure Instanz signiert; die Instanz prüft sie, bevor sie etwas übernimmt, und die Karte nennt den Stand („Stand 7 ✓"). Besteht ein Stand die Prüfung nicht, wird nichts übernommen.
- **Was schon da ist, bleibt.** Läuft die Lizenz aus, wird nichts gelöscht; es kommen nur keine neuen Stände mehr.
- **Eigene Änderungen werden nicht überschrieben.** Ändert die Zentrale einen Eintrag, den ihr auch geändert habt, steht er unter *Konflikte*: **Zentral übernehmen** oder **Eigenen behalten**.
- **Nichts wird gedoppelt.** Überschneidet sich ein zentraler Eintrag mit einer eigenen Leitstelle, wird er nicht übernommen und unter *Nicht übernommen* genannt.
- Übernommene Leitstellen tragen die Marke **zentral**. Die Angaben sind gepflegt, aber nicht amtlich – prüft sie vor dem Einsatz.

**Beim Hersteller einreichen** (📤 an einer globalen Leitstelle, nur mit Lizenz): Nach der Prüfung steht sie im Katalog für alle lizenzierten Instanzen, mit Anrufgruppe und Rufgruppen. Reicht nur ein, was dort stehen darf – Rufgruppenpläne sind vielerorts nur für den Dienstgebrauch. Den Stand (eingereicht, abgelehnt mit Grund) zeigt die Liste nach dem nächsten Abgleich.

Ohne Weg nach außen (Behördennetz) setzt ihr `CENTRAL_URL=` leer; dann gibt es keinen Abgleich.

### Rastplätze für Großfahrzeuge

Unter **Admin-Bereich → Rastplätze** liegt das Verzeichnis, aus dem die Planung zu jedem empfohlenen Halt Rastplätze vorschlägt (siehe [Konvoi-Planung](Konvoi-Planung.md#rastplätze-für-großfahrzeuge)).

- **Auf dem Hosting-Server** wird es gepflegt: einzeln anlegen, ändern, löschen, oder als GeoJSON importieren (Punkte; Eigenschaften `name`, `art`, `stellplaetze_lkw` … oder die OSM-Tags eines Overpass-Exports wie `capacity:hgv`, `highway=services`). Was näher als 150 m an einem vorhandenen Eintrag liegt, wird beim Import ausgelassen — ein Import lässt sich wiederholen. Hinaus geht der Bestand erst über **Datenstand · Rastplätze → Stand veröffentlichen**.
- **Aus OpenStreetMap übernehmen** (nur Hosting-Server): Land wählen, **Vorschau** zeigt, was neu kommt, sich ändert oder entfällt; **Übernehmen** führt es aus. Geholt werden Rastanlagen, Parkplätze an der Autobahn und Parkplätze für Lkw. Liegen mehrere OSM-Objekte an einem Ort (Rastanlage und Lkw-Parkplatz darin), wird daraus ein Eintrag. Von Hand geänderte Einträge – etwa mit nachgetragener Fahrtrichtung, die OSM nicht kennt – und Einträge der Redaktion bleiben unangetastet; entfernt wird nur, was in OSM verschwunden und seit dem Import unverändert ist. Einträge aus OSM tragen die Marke **OSM** und gehen mit Quellenangabe hinaus (© OpenStreetMap-Mitwirkende, ODbL). Für ein ganzes Land dauert die Abfrage bei OpenStreetMap einige Minuten; beides läuft auf dem Server weiter, auch wenn die Seite geschlossen wird, und beim nächsten Öffnen zeigt die Karte den laufenden Import wieder an. Es läuft immer nur ein Import zur Zeit. Gefragt wird in Abschnitten (ein Land ist für eine einzige Abfrage zu groß); scheitert einer, wird nichts übernommen, und die Meldung nennt Abschnitt und Grund (etwa „ausgelastet (HTTP 429)“). Ein erneuter Versuch holt die schon geladenen Abschnitte aus dem Zwischenspeicher (6 Stunden).
- **Aus dem Stellplatz-Informationsdienst (SID) übernehmen** (nur Hosting-Server): Toll Collect veröffentlicht über die [Mobilithek](https://mobilithek.info) die Rastanlagen und Autohöfe an deutschen Autobahnen mit der offiziellen Zahl der Lkw-Stellplätze und je Zufahrt Straße und Fernziel („A 24 Richtung Dreieck Havelland (A 10)“) — beides fehlt in OpenStreetMap meist. Voraussetzung ist ein Abonnement der *statischen Daten* mit demselben Maschinenkonto und Zertifikat wie die Baustellen-Feeds ([Verkehrsdaten](Verkehrsdaten.md)) und die HTTPS-Abruf-URL in `SID_STATISCH_URL`. Wie beim OSM-Import erst **Vorschau**, dann **Übernehmen**. Liegt eine Anlage näher als 150 m an einem vorhandenen Eintrag, **ergänzt** sie ihn nur, wo etwas fehlt (Marke **+SID**), überschrieben wird nichts; sonst wird sie ein eigener Eintrag (Marke **SID**). Eine Fahrtrichtung in Grad kennt der SID nicht.
  **Hinaus geht nichts ohne Freigabe.** Es gelten die [Nutzungsbedingungen von Toll Collect](https://company.toll-collect.de/go/sid-agb-lb): kostenlos und auch kommerziell nutzbar, mit Quellenangabe; wer die Daten an Dritte weitergibt — an Kundeninstanzen über den Datenstand und an die Nutzer des Hosting-Servers —, muss sie über Bedingungen und Qualität informieren und **vertraglich** zur Einhaltung verpflichten. Deshalb erst **Freigeben**, wenn das in den Lizenz- bzw. Kundenbedingungen steht. Ab der Freigabe nennt die Planung unter den Rastplätzen die Quelle samt Hinweis, dass die Angaben ungenau oder veraltet sein können. **Zurückhalten** nimmt die SID-Daten mit dem nächsten veröffentlichten Stand wieder heraus; **Alles aus dem SID entfernen** (etwa nach Ende des Abonnements) löscht eigene SID-Einträge und löst die Ergänzungen, Redaktion und OSM bleiben. Eine selbst gehostete Instanz zeigt SID-Daten nur mit gültigem Lizenzschlüssel; läuft er ab, verschwinden die betroffenen Rastplätze aus der Planung und beim nächsten Abgleich aus der Datenbank, und mit einer neuen Lizenz kommen sie wieder. Selbst gehostete Instanzen ab dieser Version nennen die Quelle; ältere zeigen die Daten ohne sie — erst freigeben, wenn die Instanzen aktualisiert sind.
- **Selbst gehostet** ist die Liste nur lesbar. Jeder neue Stand ersetzt sie ganz, beim täglichen Abgleich mit dem Leitstellen-Katalog oder per **Jetzt abgleichen**. Wie beim Katalog nur mit gültiger Lizenz; anders als dort gibt es keinen ungeprüften Weg — ein Stand, der die Signaturprüfung nicht besteht, wird verworfen und die bisherige Liste bleibt.

---

## Organisationen

Organisationen ermöglichen die mandantenfähige Nutzung: jede Organisation hat eigene Mitglieder und Rollen.

### Organisation anlegen

1. Im Menü **Organisationen** öffnen.
2. **Neue Organisation** anlegen.

### Mitglieder einladen

1. Organisation öffnen → **Mitglied einladen**.
2. E-Mail-Adresse eingeben und Rolle wählen.

Die Adresse wird beim Anlegen geprüft: An Beispiel- und Wegwerfdomains oder an eine
Domain ohne Mailserver legt ConvoyPlan kein Konto an — dort käme weder die Einladung
noch eine spätere Mail an. Sieht die Domain nach einem Tippfehler bei einem großen
Anbieter aus (`gmial.com`), steht unter dem Feld „Meintest du …?": den Vorschlag
übernehmen oder mit **Nein, trotzdem einladen** bei der eingegebenen Adresse bleiben.

### Rollen

| Rolle | Vergabe durch |
|---|---|
| Beobachter | Org-Admin |
| Fahrer | Org-Admin |
| Planer | Org-Admin |
| Org-Admin | Org-Admin oder Superadmin |

### Gelöschte Konvois und Fahrzeuge wiederherstellen (Org-Admin)

Konvois und Fahrzeuge werden beim Löschen wirklich entfernt. Damit ein Versehen nicht gleich die ganze
Instanz zurücksetzen muss, legt ConvoyPlan für jede Organisation **Wiederherstellungspunkte** an: jede Nacht
gegen 02:30 Uhr (Ortszeit des Servers, Europe/Berlin) und auf Wunsch sofort. Ein Punkt hält Konvois,
Wegpunkte, Routen, Fahrzeuge und die Zuordnung der Fahrzeuge zu den Konvois fest. Ein neuer Punkt entsteht nur,
wenn sich seit dem letzten etwas geändert hat. Punkte bleiben 14 Tage; der jüngste bleibt immer.
Demo-Organisationen haben keine Punkte.

Im Org-Admin gibt es dafür den Reiter **Wiederherstellung** (nur für Org-Admins):

1. Einen Punkt wählen. „Jetzt Punkt anlegen“ erzeugt einen neuen (höchstens fünf von Hand pro Tag).
2. Die Liste zeigt, was dieser Stand enthält und **heute nicht mehr vorhanden ist**.
3. Konvois und Fahrzeuge ankreuzen und „Wiederherstellen“ wählen. Das gilt ganz oder gar nicht.

Was dabei passiert:

- Zurück kommt nur, was heute fehlt, mit seiner alten Kennung. Bestehende Konvois, Fahrzeuge und Wegpunkte
  werden nie verändert.
- Ein Konvoi kommt mit Wegpunkten und Route zurück. Die Route wird **nicht** neu berechnet.
- Ein Fahrzeug wird nur in heutige Konvois im Status „in Planung“ wieder eingeplant, ans Ende der
  Marschfolge und ohne seine frühere Sonderfunktion (Spitzenführer, Schließender …). Läuft ein Konvoi schon
  oder ist er abgeschlossen, bleibt er unberührt.
- Teilverbände werden nicht wieder an ihren Konvoi gehängt. Fehlt der übergeordnete Konvoi, kommt der Konvoi
  eigenständig zurück.
- Gibt es den früheren Besitzer nicht mehr, wird Besitzer, wer wiederhergestellt hat.
- Ein zurückgeholter Konvoi bekommt einen **neuen Lese-Link** („🔗 Link kopieren“); der frühere bleibt
  ungültig, wie mit dem Löschen. Teilen-Links mit Passwort und Fahrer-Links kommen nicht zurück, sie werden
  neu angelegt.
- Liegen Start, Ziel oder Wegpunkte außerhalb des heutigen Kartengebiets der Organisation, kommt der Konvoi
  trotzdem zurück, mit Hinweis; die Route lässt sich erst berechnen, wenn die Punkte im Gebiet liegen.
- Was nicht klappt oder anders ausfällt, steht als Hinweis im Ergebnis. Hat inzwischen jemand anderes dasselbe
  zurückgeholt oder etwas geändert, meldet ConvoyPlan das und holt nichts zurück; dann Liste neu laden.

Die Wiederherstellung wird im Audit-Log festgehalten. Bei abgelaufenem Plan der Organisation ist sie wie jedes
Schreiben gesperrt. Punkte sind nicht Teil des Organisations-Exports. Die ganze Instanz zurückzusetzen ist
Sache des Betreibers, siehe [Backup und Wiederherstellung](Installation-und-Setup#backup-und-wiederherstellung).

---

## Admin-Bereich

Superadmins haben Zugriff auf alle Verwaltungsfunktionen.

### Benutzer verwalten

1. **Admin** → **Benutzer**.
2. Benutzer aktivieren, deaktivieren oder Rolle ändern.
3. Die Liste lässt sich über die Spaltenüberschriften sortieren (zweiter Klick dreht die Richtung), per Suchfeld nach Name, E-Mail und Organisation durchsuchen und nach Organisation filtern. Einträge ohne Wert in der sortierten Spalte stehen in beiden Richtungen unten.

### Branding anpassen

1. **Admin** → **Branding**.
2. Logo hochladen, Primär- und Akzentfarbe sowie App-Name anpassen.
3. Eine Live-Vorschau zeigt die Änderungen sofort.

> Dies ist das **globale Plattform-Branding**. Jede Organisation kann zusätzlich ein eigenes Branding im Org-Admin-Bereich hinterlegen, das nur innerhalb ihres `/o/[slug]`-Bereichs gilt – siehe [Multi-Tenancy](Multi-Tenancy#org-spezifische-login-seite-und-branding).

### System und Updates

1. **Admin** → **Software-Update**.
2. Aktuelle und verfügbare Version werden angezeigt.
3. **Update-Kanal** wählen: **Stable** (Standard – nur veröffentlichte Releases), **Beta** (nummerierte Vorabversionen/Release-Kandidaten) oder **Nightly** (jeder Commit auf `main`, für Tests).
4. **Update-Modus** wählen: **Automatisch** (Standard – installiert verfügbare Updates im gewählten Kanal ohne weiteres Zutun) oder **Benachrichtigen** (informiert Superadmins per E-Mail, Installation erfolgt bewusst über **Jetzt updaten**).
5. Der Updater prüft standardmäßig alle 5 Minuten (`UPDATE_INTERVAL`) auf neue Stände im gewählten Kanal.
6. Optional: E-Mail-Benachrichtigung an alle aktiven Superadmins **nach** einem automatischen Update aktivieren.

### HTTPS-Zertifikat (Admin)

1. **Admin** → **System** → **HTTPS-Zertifikat** zeigt Domain, eingestellten TLS-Modus und das Zertifikat, das der Proxy gerade ausliefert (Aussteller, gültig bis).
2. Modus wählen: **Let's Encrypt** (Domain aus dem Internet erreichbar), **Interne Zertifizierungsstelle** (nur internes Netz) oder **Eigenes Zertifikat** (Zertifikat und Schlüssel als PEM hochladen). **Übernehmen** lädt den Proxy sofort neu; übernimmt er nicht, bleibt alles beim Alten.
3. Passt das ausgelieferte Zertifikat nicht zum Modus, steht ein Hinweis in der Karte und ein **!** am Reiter „System". Hintergrund und Weg ohne Portal: [HTTPS im internen Netz](Installation-und-Setup#https-im-internen-netz).

### Live-Verkehrslage-Keys (Admin)

1. **Admin** → **Live-Verkehrslage (Stau)**.
2. HERE- und/oder TomTom-API-Key hinterlegen und bevorzugten Anbieter wählen.
3. Der Status zeigt, ob ein Key gesetzt ist (Datenbank oder Umgebungsvariable) und welcher Anbieter aktiv ist. Der gespeicherte Key wird nie im Klartext angezeigt.

### Demo-Sitzungen (Admin)

Jede Demo-Nutzung läuft als eigene, befristete Organisation.

1. **Admin** → **Demo-Sitzungen** zeigt alle offen laufenden Demo-Sitzungen mit Name, Ablaufzeit und Anzahl angelegter Konvois.
2. Die Spalte **Herkunft** zeigt Stadt/Region/Land der Sitzung, ermittelt aus der Client-IP beim Start der Sitzung (Geolokation läuft im Hintergrund und verzögert den Demo-Start nie). Bei privaten oder nicht auflösbaren IPs (z. B. lokale Entwicklung) bleibt das Feld leer.
3. Sitzungen können hier verlängert oder sofort beendet werden. Herkunftsdaten werden zusammen mit der Demo-Organisation vom Retention-Job gelöscht — siehe [Lizenz und Demo-Modus](Lizenz-und-Demo-Modus#offene-demo-sitzungen-verwalten-admin).

---

## Saison-Designs

Zu bestimmten Anlässen färbt die Oberfläche ihre Flächen ein: Halloween (30.10.–1.11.), Advent (1.–26.12.), Winter (27.12.–6.1., zu Silvester mit Feuerwerk), Fasching, 112-Tag (11.2.), 1. April, Ostern und Wiesn. Im jeweiligen Zeitraum ist das Design in Planung, Org-Admin und Admin-Bereich von selbst eingeschaltet; beim ersten Mal sagt eine Blase, wo es wieder ausgeht. Ausschalten (und wieder einschalten) geht über den Saison-Knopf — in der Planung unten in der Seitenleiste, in den Admin-Bereichen oben rechts — oder per Konami-Code. Die Wahl merkt sich der Browser je Saison und Jahr. Wer in der Blase **Nie automatisch** wählt, bekommt künftig nur noch den Knopf, wie früher. Fahrer-Link, Tracking-Ansicht, Share-Link und Statusseite bleiben immer neutral.

- Nur Hintergrundflächen werden getönt. Branding, Status-, Alarm- und Routenfarben sowie die Karte bleiben unverändert.
- Fahrer-Link, Tracking-Ansicht, Share-Link und Statusseite bleiben immer neutral — dort schaut jemand im Einsatz drauf.
- Ausnahme: die Kartenansicht eines Links als Zuschauer-Bildschirm, aber nur mit `?saison=` in der Adresse (siehe Live-Tracking, „Die Karte in der Begleit-App“).
- Bei aktivierter Einstellung „Bewegung reduzieren“ im Betriebssystem gibt es keine Animationen.
- **Schneedecke:** Schneit es (Advent und Winter), bleibt der Schnee auf Karten, Knöpfen und Feldern liegen und wird mit der Zeit höher. Bedienen lässt sich alles wie sonst; die Karte bleibt frei.
- **Ostereiersuche:** Zu Ostern sind in der Planung zehn Eier versteckt, dazu ein goldenes im Org-Admin. Der Fortschritt steht am Saison-Knopf.
- **Geisterjagd:** Zu Halloween lugt in der Planung ab und zu ein Geist 👻 hinter einem Bedienelement hervor. Wer ihn antippt, fängt ihn – und bekommt Süßes oder Saures. Ab 13 Geistern ist man Geisterjäger.
- **Adventskalender:** Vom 1. bis 24. Dezember versteckt sich jeden Tag ein Türchen 🎁 in der Planung, mal in diesem Reiter, mal in einem anderen. Wer es findet, öffnet es; danach liegt an derselben Stelle der Kalender 📅, in dem sich verpasste Tage nachholen lassen. Türchen 24 hat eine Überraschung.

---

## Häufige Probleme

| Problem | Lösung |
|---|---|
| Route wird nicht berechnet | GraphHopper-Logs prüfen: `docker compose logs -f graphhopper`. Erster Start dauert mehrere Minuten. |
| Login schlägt fehl | JWT_SECRET in `.env` prüfen. Nach Änderung alle Container neu starten. |
| Portal nach einem Update per HTTPS nicht erreichbar, Caddy-Log zeigt `NXDOMAIN` bei Let's Encrypt | Die Domain ist nur intern erreichbar, eingestellt ist aber Let's Encrypt. Siehe [HTTPS im internen Netz](Installation-und-Setup#https-im-internen-netz). |
| Karte lädt nicht | Internetverbindung der Instanz prüfen — die Kacheln kommen über deren Kachel-Proxy (`/api/tiles/…`) von OpenStreetMap. |
| PDF ist leer | Route muss vor dem PDF-Export berechnet worden sein. |
| Tracking-Position wird nicht übertragen | Standortfreigabe im Browser erlauben. Verbindung zum WebSocket prüfen. |
