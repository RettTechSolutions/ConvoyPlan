# Öffentliche Aktionsseite

Konvois öffentlich zeigen — zum Teilen, für die Presse, auf einem Bildschirm
bei einer Veranstaltung. Gedacht für Hilfskonvois, bei denen viele Menschen
mitfiebern, aber niemand wissen soll, wo die beladenen Lkw gerade stehen.

## Was die Öffentlichkeit sieht — und was nicht

| Sichtbar | Nicht sichtbar |
|---|---|
| ein Punkt je Konvoi, die gefahrene Strecke | einzelne Fahrzeuge, Rufnamen, Kennzeichen |
| die Zahl der eingeplanten Fahrzeuge (nicht der gerade fahrenden) | alles Weitere aus den Fahrzeugen |
| Status: noch nicht los, unterwegs, Pause, angekommen, auf dem Rückweg | Stärke, Betriebsstoff, Alarme, Telefonnummern |
| gefahrene und verbleibende Kilometer | der interne Konvoiname |
| Ziel als Text, auf Wunsch als grober Punkt | die geplante Route und die Wegpunkte (Ausnahme: geglättete Stücke während der Pause und in Funklöchern, siehe unten) |

Dazu fünf Regeln, die der Server durchsetzt — nicht die Seite im Browser:

- **Verzögert.** Alles ist mindestens eine Stunde alt (einstellbar bis sechs
  Stunden, empfohlen zwei). Die Seite sagt das offen dazu.
- **Versetzt, sobald ein Konvoi steht.** Hält er, erscheint er nicht am
  Rastplatz, sondern 10 bis 25 Kilometer davor oder dahinter auf seiner Route,
  und die Linie endet vorher. Das gilt schon auf den letzten Kilometern vor
  dem Halt und noch eine Strecke danach — sonst verriete die letzte genaue
  Position den Ort. Ohne berechnete Route zeigt die Seite die Mitte eines
  Rasters von etwa zehn Kilometern. Sonst stünde der Rastplatz trotz
  Verzögerung die ganze Nacht metergenau auf der Seite.
  Damit die Strecke nicht abgeschnitten aussieht, ergänzt die Seite das fehlende
  Stück bis zum gezeigten Ort gestrichelt aus der geplanten Route (höchstens
  60 Kilometer). Abstecher zu geplanten Halten werden dabei herausgeglättet; ein
  Umweg, der durch einen Ort führt statt umzukehren, bleibt erkennbar.
- **Funklöcher.** Kommen vom gezeigten Fahrzeug über mehr als fünf Kilometer
  keine Positionen an, nimmt die Seite dort die eines anderen Fahrzeugs, das
  mitgefahren ist. Je mehr Fahrzeuge senden, desto vollständiger werden Strecke
  und Fotoorte. Passen deren Zeiten nicht, etwa weil der Konvoi auseinandergezogen
  ist, folgt die Linie trotzdem der Straße, die sie gefahren sind. Hatte keines
  Empfang, ergänzt die Seite das Stück aus der geplanten Route. Passt auch die
  nicht zur Fahrt, bleibt dort eine gerade Linie.
- **In Planung heißt: noch nicht losgefahren.** Solange ein Konvoi in Planung
  ist, zeigt die Seite weder Position noch Strecke noch Fotos, auch wenn
  Fahrzeuge schon senden. **Zur Abfahrt den Konvoi aktivieren** („▶ Konvoi
  aktivieren") — sonst bleibt die Seite während der Fahrt leer. Was vor dem
  Aktivieren aufgezeichnet wurde, etwa eine Probefahrt, erscheint auch danach
  nicht. **Unterwegs nicht „↩ Zurück in Planung" wählen:** Das nimmt Position,
  Strecke und Fotos von der Seite, und nach dem erneuten Aktivieren beginnt die
  Strecke von vorn. Abschließen und wieder aktivieren behält sie.
- **Nur freigegebene Felder.** Was nicht in der Tabelle oben links steht, geht
  nicht hinaus.

## Einrichten

**Org-Admin → Aktionsseiten → „+ Neue Aktionsseite"** (Rolle *Admin*):

1. Titel, optional Untertitel und eine Zeile Fakten („3 Konvois · 36 Lkw").
2. Verzögerung, Gestaltung (*Neutral* oder *Weihnachten*), optional „Sichtbar bis".
3. Konvois ankreuzen und **öffentlich benennen** — „Konvoi Bosnien" statt des
   internen Namens. Ziel und Farbe sind optional.
   **Zielpunkt auf der Karte:** Ohne Angabe gilt das 🏁 Ziel aus der
   Konvoi-Planung, und fehlt auch das, der letzte Wegpunkt. Wer nur bis zur
   Fähre in Bari plant, fährt aber nach Albanien weiter: dann den Zielort über
   die Ortssuche setzen (auch als Koordinate, z. B. `42.08748, 19.50783`). Am Ziel (3 km Umkreis) zeigt die Seite „angekommen"
   statt „Pause"; liegt das Ziel am Startort, erst nach der Rückkehr.
   Fährt der Konvoi nach mindestens 20 Minuten am Ziel weiter, merkt sich die Seite die Ankunft: Statt „noch … km"
   steht dort „War in Pogradec, auf dem Rückweg". Das gilt, bis er ein neues Ziel bekommt oder die Gruppe
   zusammengeführt wird. Standen die Lkw mehr als 3 km neben dem Zielpunkt, zählt es nicht als Ankunft; dann den
   Zielpunkt näher heransetzen, das wirkt auch nachträglich.
   Planst du Hin- und Rückfahrt in einem Konvoi und soll die Ankunft beim Empfänger
   zählen, setze dessen Ort als Zielpunkt; das Formular weist darauf hin.
   Auf der Karte erscheint er nur mit dem Haken
   „Zielort als Punkt auf der Karte zeigen", und auch dann grob: in der Mitte
   eines Feldes von rund 11 km, also bis zu 8 km daneben.
   **Ziel genau zeigen** setzt ihn genau dorthin, wo der Zielpunkt liegt. Nur für
   öffentlich bekannte Orte nehmen (Rathausplatz), nicht für Lager oder
   Privatadressen: Der Punkt steht schon vor der Ankunft im Netz. Das Ziel aus
   der Planung bleibt immer grob, genau wird nur ein eigener Zielpunkt. Nach
   der Ankunft stehen auch der Konvoi und die Fotos vom Ziel an diesem Punkt,
   nicht dort, wo die Lkw tatsächlich parken. Die Strecke führt bis zu ihm: gefahren
   bis 4 km davor, das letzte Stück gestrichelt und geradeaus. Ohne den Haken endet
   sie 10 km vor dem Halt. Der Haken gilt auch für eine
   schon freigegebene Bilanz: Ausgeschaltet liegen Zielpunkt und Fotos vom Ziel
   wieder grob.
4. Anlegen. Danach steht das **Abruf-Token genau einmal** da, zusammen mit dem
   fertigen Eintrag für den EventTracker. Übernehmen, bevor die Seite verlassen
   wird — gespeichert ist nur ein Hash. Der Eintrag enthält auch die Adresse
   dieser Instanz (`"convoyplan":"https://<instanz>"`); der EventTracker nimmt
   sie von dort, sie muss nicht getrennt eingetragen werden.

Ausgeliefert wird die öffentliche Seite **nicht** von ConvoyPlan, sondern vom
[Convoyplan-EventTracker](https://github.com/RettTechSolutions/Convoyplan-EventTracker).
Der holt den Stand einmal pro Minute mit dem Token ab — egal, wie viele Leute
zuschauen, ConvoyPlan merkt davon nichts. Einrichtung dort in der README. Die Abruf-Adresse beginnt immer mit `https://`;
wurde früher eine mit `http://` im EventTracker eingetragen, auf `https://`
umstellen — sonst bleibt die öffentliche Seite leer.

Einige Funktionen zeigt erst eine neuere Fassung des EventTrackers. Eine ältere läuft
weiter, nur ohne sie:

| Funktion | EventTracker ab |
|---|---|
| Strecke bis zum gezeigten Ort während der Pause | 1.8.0 |
| Funklöcher folgen der Straße | 1.10.0 |
| [Bilanz nach der Rückkehr](#bilanz-nach-der-rückkehr) | 1.11.0 |
| „Auf der Fähre" statt „Pause" als Text | 1.12.0 |
| „War in …, auf dem Rückweg" statt „noch … km" | 1.14.0 |

Auf **Fähre und Autozug** steht der Konvoi dort, wo er nach [Fahrplan](Konvoi-Planung#fähren) war,
verzögert wie alles andere — nicht auf einem Parkplatz vor dem Hafen. Name der Verbindung und Schiff gehen nie
hinaus. Der EventTracker muss dafür nicht neu sein; er schreibt bis zur passenden Fassung „Pause" dazu.

## Im Betrieb

- **Zur Abfahrt: „▶ Konvoi aktivieren"** ([wo der Knopf steht](Konvoi-Planung#konvoi-aktivieren-und-abschließen)).
  Vorher bleibt der Konvoi auf der Seite „noch nicht los". Damit es niemand vergisst,
  lässt sich je Konvoi **Zur Startzeit automatisch aktivieren** einschalten; verschiebt
  sich die Abfahrt, vorher die Startzeit ändern.
- **Vorschau** zeigt genau das, was gerade hinausgeht, mit derselben Verzögerung.
- **Token erneuern** macht das alte sofort ungültig; der EventTracker zeigt die
  Seite erst wieder, wenn dort das neue eingetragen ist.
- **Ausschalten** oder **„Sichtbar bis" überschritten**: Die öffentliche Seite
  sagt „beendet" und zeigt nichts mehr.
- **Löschen** entfernt Seite und Zuordnung. Der Positionsverlauf geht nach
  45 Tagen von selbst (`RETENTION_POSITION_TRAIL_DAYS`).

### Wenn sich der Konvoi teilt

[Teilst du einen Konvoi](Konvoi-Planung#konvoi-teilen), der auf einer aktiven Aktionsseite steht, kann die neue Gruppe gleich mit
auf die Seite: mit eigenem Anzeigenamen, eigenem Ziel, eigener Farbe und eigenem „Angekommen“. Das darf nur ein Org-Admin.
Teilt ein Planer, muss ein Admin die Gruppe danach in der Aktionsseite ergänzen.

- Beide Linien beginnen am gemeinsamen Start und liegen bis zum Abzweig übereinander.
- Ein gemeinsamer Halt steht für beide an derselben, ungenauen Stelle, auch wenn später Fahrzeuge zwischen den Gruppen
  wechseln. Halte aus der Zeit vor dem Teilen bleiben, wo die Seite sie schon zeigte.
- Fährt eine Gruppe weiter, während die andere noch am gemeinsamen Halt steht, zeigt ihre Linie dort nur die geplante
  Strecke. Ihre Fotos von diesem Halt erscheinen, sobald auch die andere weg ist, spätestens nach 24 Stunden.
- Fotos, Telegram-Gruppe, WhatsApp-, Foto- und Presse-Link bleiben beim ursprünglichen Konvoi. Die Gruppe kann eigene bekommen.
- Schickt ein Fahrer der Gruppe Fotos weiter über den Zugang des ursprünglichen Konvois, erscheinen sie bei diesem. Die Presse
  sollte vor dem Freigeben prüfen, ob sie verraten, wo die Gruppe gerade rastet.
- Zeigt die Seite Ziele genau, steht das Ziel der neuen Gruppe trotzdem nur ungefähr da, bis ein Admin ihr auf der
  Aktionsseite einen eigenen Zielpunkt setzt.
- Ist die Bilanz der Seite schon freigegeben, musst du sie zuerst zurücknehmen.

**Führst du die Gruppen [wieder zusammen](Konvoi-Planung#gruppen-wieder-zusammenführen)**, gilt auf der Seite:

- Beides erscheint erst nach der Verzögerung der Seite, auch das neue Ziel.
- Die Gruppe bleibt mit Strecke und Fotos stehen; ihre Linie endet, wo sich die Konvois trafen. Die Linie des ursprünglichen
  Konvois enthält ihren Abstecher nicht.
- Halte und Fotos am bisherigen Ziel bleiben, wo die Seite sie zeigte.
- Foto-Link, WhatsApp und Telegram der Gruppe gelten weiter. Was nach dem Zusammenführen aufgenommen wurde, erscheint beim
  ursprünglichen Konvoi, sofern er auf derselben Seite steht.
- Ein eigener Zielpunkt auf der Aktionsseite bleibt. Soll sie das neue Ziel zeigen, muss ein Admin ihn dort ändern. Nicht leeren,
  sonst rückt das bisherige Ziel auf die ungefähre Stelle.
- In der Bilanz zählt jeder Lkw und jeder Kilometer einmal, auch wenn ein Lkw in beiden Konvois fuhr.

## Fotos von unterwegs (Telegram)

> **Drei Wege, dieselbe Freigabe:** Am schnellsten eingerichtet ist der
> [Foto-Link](#fotos-von-unterwegs-foto-link): QR-Code drucken, fertig, Fotos und Videos.
> Telegram (dieser Abschnitt) und [WhatsApp](#fotos-von-unterwegs-whatsapp) nehmen
> auch Videos und Links an. Alle drei gehen zugleich.

Fahrer und Begleiter posten Fotos mit ein paar Worten in eine Telegram-Gruppe.
Die Presse gibt sie dort frei; erst dann erscheinen sie auf der Aktionsseite —
**nach denselben Regeln wie der Konvoi selbst**:

- **Verzögert** wie die Positionen. Ein Foto von 14:00 Uhr erscheint bei zwei
  Stunden Verzögerung frühestens um 16:00 Uhr.
- **Dort, wo der Konvoi zu der Zeit war**, aus seinem Positionsverlauf — nie aus
  den GPS-Daten im Foto. Die werden beim Eingang entfernt, das Bild neu
  gespeichert.
- **Fotos von einem Halt** (Rastplatz, Autohof, Übernachtung) erscheinen erst,
  wenn der Konvoi auf der Seite wieder fährt, und dann an seinem versetzten
  Punkt. Mit „Ort ändern“ kann die Presse sie genau auf die schon gezeigte
  Strecke legen. Ein Foto zeigt den Ort auch ohne Koordinate — Ortsschild, Rastplatz,
  Kirchturm. Am Ziel kommen die Übergabefotos, sobald er angekommen ist. Fotos von
  kurz nach der Abfahrt dort warten, bis er auf der Seite ein Stück weiter ist.
- **Nichts über die Absender.** Auf der Seite steht der Konvoi und die Uhrzeit,
  nicht wer das Foto geschickt hat. Hinaus geht nur der Text, den die Presse
  freigegeben hat. Intern nennt die Karte des Bots den Absender („von Jonas“),
  damit die Presse nachfragen kann. Wer das nicht will, nimmt an der Seite den
  Haken *Absender auf den Beiträgen nennen* heraus: Dann speichert ConvoyPlan
  keinen Namen mehr, und die schon gespeicherten der Seite werden gelöscht.

> **Zum Weitergeben:** [Fotos aus dem Konvoi posten](Telegram-Fotos-posten) für
> alle in der Gruppe, [Foto-Link](Foto-Link) für Fahrer mit QR-Code, [Presse: Beiträge freigeben](Telegram-Presse-Freigabe) für
> die Pressestelle in Telegram, [Presse-Link](Presse-Link) für die Freigabe ohne
> Telegram und ohne Konto. Die Telegram-Anleitungen schickt der Bot auch selbst in Kurzform:
> als angeheftete Nachricht nach `/verbinden` und als Antwort auf `/presse CODE`.

### Einrichten

**Org-Admin → Aktionsseiten** (Rolle *Admin*):

1. **Bot anlegen** bei [@BotFather](https://t.me/BotFather) mit `/newbot` und
   den Token oben in der Karte *Telegram-Bot* eintragen. Er wird verschlüsselt
   gespeichert und nie wieder angezeigt. ConvoyPlan legt dabei die Befehle im
   Bot ab: Wer `/` tippt, bekommt im Privatchat `/presse` und in der Gruppe
   `/verbinden` und `/ab` angeboten — bei @BotFather ist dafür nichts zu tun.
2. **Privacy Mode abschalten:** bei @BotFather `/setprivacy` → den Bot wählen →
   *Disable*. Sonst sieht der Bot in Gruppen keine Fotos; die Karte zeigt das
   gelb an. Alternativ den Bot in jeder Gruppe zum Admin machen.
3. **Bot in die Gruppe holen** — eine Gruppe je Konvoi oder eine Gruppe mit
   *Themen*, ein Thema je Konvoi (empfohlen ab drei Konvois). Der Bot meldet
   sich dort und erklärt, wie man ihn verbindet. Am besten macht ihr ihn zum
   **Admin** mit *Gruppeninfo ändern* und *Nachrichten anheften*.
4. **Verbinden:** In der Aktionsseite unter *Fotos von unterwegs* beim Konvoi
   *Code erzeugen* und `/verbinden CODE` in die Gruppe bzw. das Thema schreiben
   (15 Minuten gültig). Der Bot bestätigt in der Gruppe, was mit den Fotos
   geschieht, und richtet eine ganze Gruppe gleich ein:
   - **Beschreibung**: wofür die Gruppe da ist, wie verzögert die Seite ist;
   - **Gruppenbild**: die Konvoifarbe der Seite mit den Anfangsbuchstaben des
     öffentlichen Namens („Konvoi Albanien“ → *A*);
   - seine Bestätigung als **angeheftete Anleitung**.

   Den Gruppennamen lässt er, wie er ist. Ein Thema richtet er nicht ein —
   Bild und Beschreibung gälten sonst für alle Konvois der Gruppe. Fehlen ihm
   die Rechte, sagt er welche, und holt alles nach, sobald er Admin wird.
5. **Presse eintragen:** *Presse-Code erzeugen*. Daneben steht ein **Link**
   (`t.me/<bot>?start=presse-…`): an die Pressestelle geben, öffnen,
   **Starten** drücken — eingetragen. Ohne Link geht es wie bisher: dem Bot
   **privat** `/presse CODE` schicken. 24 Stunden gültig, für mehrere Personen.

### Im Betrieb

- **Wer neu in die Gruppe kommt**, bekommt vom Bot gesagt, dass Fotos von hier
  nach Freigabe öffentlich erscheinen können — und dass, wer das nicht möchte,
  hier keine Fotos postet. Höchstens einmal je Minute; die vorige Begrüßung
  löscht er, damit die Gruppe nicht zuläuft. In Gruppen mit Themen begrüßt er
  nicht.
- **Eigener Zusatz zur Begrüßung:** Was eure Leute sonst noch wissen müssen —
  Treffpunkt, Ansprechpartner, Funkkanal, Verhaltensregeln —, tragt ihr an der
  Seite unter *Zusatz zur Begrüßung in Telegram* ein (höchstens 1000 Zeichen).
  Der Bot hängt ihn an die Begrüßung und an die angeheftete Anleitung an. Den
  Hinweis, dass Fotos öffentlich werden können, ersetzt er **nicht**: Der steht
  immer davor. Der Zusatz geht nicht auf die öffentliche Seite. Ändert ihr ihn
  (oder Titel und Verzögerung der Seite), bearbeitet der Bot die angeheftete
  Anleitung binnen etwa einer Minute selbst. Das gilt für Gruppen, die ab
  dieser Fassung verbunden wurden; ältere verbindet ihr dafür einmal neu.
  Hat jemand die Anleitung gelöscht, lässt er es dabei.
- Auf jeden Beitrag antwortet der Bot mit **einer** Karte und Knöpfen:
  *Freigeben*, *Text ändern*, *Ablehnen*, nach der Freigabe *Zurückziehen*.
  Drücken darf nur, wer als Presse eingetragen ist. Die Karte zeigt, wann der
  Beitrag frühestens erscheint, und später „Öffentlich seit …".
- **Später zeigen:** `/ab 18:00` als Antwort auf die Karte (oder das Foto)
  hält einen Beitrag bis dahin zurück, etwa bis zur Pressekonferenz. `18:00`
  ist das nächste 18:00, `/ab 27.12. 18:00` ein bestimmter Tag, `/ab -` nimmt
  den Termin weg; höchstens sieben Tage voraus. Früher als die Verzögerung geht
  nie — eine frühere Zeit beantwortet der Bot mit der, die ohnehin gilt. Im
  Org-Admin heißt es *Erst ab …*.
- **Alben** sind ein Beitrag. **Weitergeleitete** Fotos nimmt der Bot nicht an.
- **Videos** bis 5 Minuten werden ebenfalls ein Beitrag. ConvoyPlan rechnet
  sie neu (höchstens 720p, ohne GPS-Daten, Gerät und Aufnahmezeit) — dafür
  läuft der Dienst `medien` mit. Der **Ton bleibt drin**; auf der Seite startet
  ein Video stumm, Zuschauer können ihn einschalten. Die Karte des Bots sagt
  „🔊 mit Ton — vor dem Freigeben anhören“: Durchsagen und Gespräche verraten
  Orte, die das Bild nicht zeigt. Im Org-Admin öffnet ein Klick auf das
  Standbild das Video. Längere Videos lehnt der Bot mit Begründung ab; ein
  Video in einem Album wird ein eigener Beitrag. Telegram gibt einem Bot nur
  Dateien bis 20 MB heraus — ist das Original größer (schnell der Fall bei
  Videos in voller Telefonqualität), nimmt der Bot die kleinere Fassung, die
  Telegram selbst anlegt. Gibt es keine (etwa *als Datei* geschickt), sagt er
  es und bittet um eine kleinere. Ohne `medien`
  (`MEDIEN_URL=` leer) sagt der Bot einmal, dass er nur Fotos annimmt.
- **Links zu Instagram, YouTube, Facebook oder TikTok** werden ebenfalls ein
  Beitrag, mit derselben Freigabe. Als **Antwort auf ein Foto** (oder auf die
  Karte des Bots) gehört der Link zu dessen Zeit und Ort, sonst zur Zeit der
  Nachricht. Auf der Seite erscheint ein Polaroid mit dem Symbol des Dienstes;
  den Link öffnet erst ein Klick — eingebettet wird nichts, die Seite lädt
  weiter nichts von außen. Bei **YouTube und TikTok** holt ConvoyPlan einmal
  das Vorschaubild des Dienstes und zeigt es im Polaroid; die Karte des Bots
  sagt, ob eins mit hinausgeht. Instagram und Facebook geben keins her, dort
  bleibt es beim Symbol. Abschalten: `LINK_VORSCHAU_ENABLED=false`. Tracking-Anhänge wie `?igsh=…` oder `?si=…` entfernt
  der Bot, die Karte zeigt die Adresse, wie sie hinausgeht. Andere Adressen
  nimmt er nicht als Link-Beitrag an.
- Ändert jemand nach der Freigabe seinen Text in Telegram, bleibt öffentlich
  der freigegebene; die Karte weist darauf hin.
- **Zurückziehen** über den Knopf, nicht durch Löschen in Telegram — das
  bekommt der Bot nicht mit.
- Ist die Aktionsseite nicht aktiv (abgelaufen, abgeschaltet) oder die
  Tagesgrenze erreicht (300 Fotos bzw. 100 Links in 24 Stunden je Gruppe),
  **sagt der Bot es in der Gruppe** — einmal, nicht auf jedes Foto. Was er dann
  nicht annimmt, wird nicht gespeichert.
- Bremst Telegram den Bot (viele Fotos in kurzer Zeit), kommen seine Karten
  etwas später, aber sie kommen.
- Im Org-Admin stehen alle Beiträge mit Zähler („3 warten …") und denselben
  Aktionen — für den Fall, dass in Telegram gerade niemand erreichbar ist.
- **Nachträglich richten:** Im Org-Admin und über den Presse-Link lässt sich ein Beitrag auf
  der gefahrenen Strecke [verschieben](Presse-Link#ort-ändern) und ein
  [einzelnes Bild einer Serie löschen](Presse-Link#einzelne-bilder-löschen).
- **Presse-Link:** Unter *Fotos von unterwegs → Presse-Links* legt der Admin
  einen Link an (Name, Ablauf, optional E-Mail-Adressen für den Hinweis). Er
  steht einmal da, mit Kopieren-Knopf und QR-Code; die Presse speichert ihn als
  Lesezeichen und gibt damit ohne Konto und ohne Telegram frei — Beiträge aus
  jedem Kanal. Er gilt bis zur Sperre (wirkt sofort) oder zum Ablauf, höchstens
  sieben Tage nach „Sichtbar bis“ (ohne Ende 90 Tage), und **auch bei
  abgeschalteter oder abgelaufener Seite**, damit die Presse zurückziehen kann.
  Der Hinweis per Mail (höchstens alle 15 Minuten, nur Zahlen, **ohne Link**)
  braucht den SMTP-Versand der Instanz. **Betreiber:** Das Token steht im Pfad
  der Adresse; wer ein Zugriffslog am Proxy oder CDN einschaltet (Caddy
  schreibt standardmäßig keins), hat es dort im Klartext. Alles Weitere:
  [Presse-Link](Presse-Link).
- **WhatsApp statt Telegram:** Fahrer ohne Telegram schicken Fotos, Videos
  und Links an die WhatsApp-Business-Nummer der Organisation (Abschnitt unten).
  Im Org-Admin trägt jeder Beitrag ein Abzeichen **Telegram**, **WhatsApp** oder **Foto-Link**.
- **Gruppe trennen** nimmt keine neuen Fotos mehr an; vorhandene Beiträge
  bleiben. Fotos werden nach 45 Tagen gelöscht, abgelehnte und
  zurückgezogene nach 7, nie bearbeitete nach 30 Tagen. Fotos einer
  veröffentlichten [Bilanz](#bilanz-nach-der-rückkehr) bleiben.

### Fotos von unterwegs (WhatsApp)

Der zweite Eingang neben Telegram, für Fahrer ohne Telegram. Alles Weitere —
Meta-App, Webhook, Link je Konvoi — steht in [WhatsApp einrichten](WhatsApp-einrichten),
die Anleitung für Fahrer in [Fotos posten (WhatsApp)](WhatsApp-Fotos-posten).

- **Einrichten:** Karte *WhatsApp für Fotos von unterwegs* oben im Reiter
  *Aktionsseiten* (Telefonnummer-ID, WABA-ID, Systemnutzer-Token, App-Secret;
  danach Callback-URL und Verifizierungstoken bei Meta eintragen). Die Instanz
  muss von außen erreichbar sein; Betreiber können den Eingang mit
  `WHATSAPP_ENABLED=false` abschalten.
- **Verbinden:** Je Konvoi *WhatsApp-Link* — Link und QR-Code, 24 Stunden gültig,
  für mehrere Fahrer. Der Fahrer tippt, schickt `verbinden CODE` und ist
  verbunden; `stopp` trennt. Der Telegram-Code gilt hier nicht.
- **Beiträge** durchlaufen dieselbe Verarbeitung wie die aus Telegram (Bilder
  neu kodiert, Videos durch `medien`, Links bereinigt, Verzögerung, Platzierung).
  Bilder derselben Nummer innerhalb von 30 Sekunden sind ein Beitrag, die
  Tagesgrenzen zählen je Konvoi und Kanal.
- **Freigeben** im Browser — im Org-Admin oder mit dem
  [Presse-Link](Presse-Link) —, auf Wunsch auch über
  [private Karten in Telegram](Telegram-Presse-Freigabe#private-karten-foto-link-und-whatsapp). In einer Telegram-Gruppe des Konvois erscheint
  dafür höchstens alle 15 Minuten eine Zeile mit der Zahl der Beiträge, die im
  Browser warten (WhatsApp und Foto-Link zusammen), ohne Inhalt.
- **Absender:** Wird ein Beitrag öffentlich, sagt die Nummer es dem Fahrer — nur
  wenn seine letzte Nachricht weniger als 24 Stunden her ist; Vorlagen-Nachrichten
  gibt es nicht.
- **Daten:** Nummern nur als Hash und verschlüsselt; eine Verbindung endet
  spätestens 14 Tage nach der letzten Nachricht
  ([Sicherheit und Datenschutz](Sicherheit-und-Datenschutz#whatsapp-fotos-von-unterwegs)).

### Fotos von unterwegs (Foto-Link)

Fahrer scannen einen QR-Code und laden Fotos und Videos im Browser hoch, ohne App, Konto oder
Telefonnummer. Es braucht weder Bot noch Meta-Konto. Alles Weitere steht unter
[Foto-Link](Foto-Link).

- **Anlegen:** *Fotos von unterwegs → Foto-Links*, je Konvoi **Foto-Link anlegen**. Link
  und QR-Code stehen nur dieses eine Mal da: drucken oder kopieren. Er gilt bis
  „Sichtbar bis“ der Seite, ohne Ende 90 Tage. Verlängert ihr die Seite, gilt der alte
  Ablauf weiter: **Ersetzen …** und den neuen QR-Code verteilen.
- **Der QR-Code verrät, wo der Konvoi gerade ist.** Beim Wählen des Orts sehen Fahrer die
  gefahrene Strecke bis jetzt, ohne Verzögerung und Versatz, auch die der anderen Konvois der
  Seite. Dasselbe gilt für den [Presse-Link](Presse-Link#ort-ändern). Die Aktionsseite selbst bleibt
  verzögert. Den Ausdruck deshalb innen im Fahrzeug und von außen nicht lesbar anbringen
  und nicht weitergeben ([mehr](Foto-Link#link-anlegen-und-qr-code-drucken)).
- **Ort und Zeit** kommen hier aus dem Foto, wenn sie darin stehen, oder vom Fahrer. Das
  Foto liegt immer an der gefahrenen Strecke, und am Beitrag steht, woher der Ort kommt.
- **Dieselbe Verzögerung.** Zusätzlich zählt, wann das Foto ankam: Was am Halt
  abgeschickt wird, erscheint erst nach der Weiterfahrt, auch wenn es von mittags ist.
- **Videos** bis 5 Minuten und 200 MB, neu kodiert wie bei Telegram. Dafür braucht es den
  Dienst `medien`; ohne ihn bietet die Seite nur Fotos an. Angefangene Uploads belegen auf dem
  Server höchstens 4 GB. Sind weniger als gut 2 GB frei, nimmt er keine Videos an.
- **Freigeben** im Browser, auf Wunsch auch über
  [private Karten in Telegram](Telegram-Presse-Freigabe#private-karten-foto-link-und-whatsapp)
  (Schalter an der Seite, von Haus aus aus). Bilder von Telefonen, von denen noch nichts
  freigegeben wurde, sind verdeckt.
- **Missbrauch:** Neue Telefone dürfen nur zwei wartende Beiträge haben. Stört eins, hilft
  **Gerät sperren**. Haben Fremde den Code, gleich **Ersetzen …**: Der alte zeigt dann auch
  die Strecke nicht mehr.

Auf Fotos sind Menschen. Wer freigibt, entscheidet auch, ob die Abgebildeten
einverstanden sein dürften — Grenzbeamte, Empfänger, Kinder bei der Übergabe.


Positionen werden für die Aktionsseite nur aufgezeichnet, solange ein Konvoi an
einer eingeschalteten, nicht abgelaufenen Seite ohne veröffentlichte Bilanz hängt — ein Bewegungsprofil
jedes Einsatzes entsteht nicht. Die Fahrerinnen und Fahrer sollten vorher
wissen, dass die Position ihres Konvois verzögert und vergröbert öffentlich
gezeigt wird und dass der QR-Code eines Foto-Links sie ohne Verzögerung zeigt.

## Bilanz nach der Rückkehr

Ist die Aktion vorbei, zeigt dieselbe Adresse, was zusammengekommen ist: gemeinsame Kilometer, Lkw, Länder, Tage,
eigene Zahlen wie Päckchen, die Strecken und ausgewählte Fotos. Dazu gibt es ein Bild zum Teilen.
Dafür braucht es den EventTracker ab 1.11.0; ein älterer zeigt weiter nur Strecken und Fotos.

**Vor der Abfahrt:** Am Konvoi **Fahrt aufzeichnen** einschalten. Die Kilometer werden damit genauer, vor allem wenn
die Aktionsseite erst später angelegt wurde.

**Nach der Rückkehr:** Jeden Konvoi auf **abgeschlossen** setzen, dann in *Org-Admin → Aktionsseiten* den Abschnitt
**Bilanz nach der Rückkehr** aufklappen. ConvoyPlan schlägt vor, Sie prüfen und veröffentlichen:

| Angabe | Woher sie kommt |
|---|---|
| Kilometer je Konvoi | Strecke des Spitzenfahrzeugs, auf 10 km gerundet. Fiel es unterwegs aus, die des Fahrzeugs mit der längsten Strecke. Gezählt wird ab dem Aktivieren. Die Karte nennt die Quelle. |
| Gemeinsam gefahren | Kilometer mal Lkw, über alle Konvois. Wer aus einer Gruppe zurückkam, zählt nur einmal. Auf der Seite mit „rund“, weil nicht jeder Lkw seine Position sendet. |
| Länder | Aus der Strecke, ab 25 km je Land. Bitte prüfen, eine Fahrt entlang der Grenze kann ein Land zu viel ergeben. |
| Tage | Vom ersten bis zum letzten Tag mit Positionen |
| Eigene Zahlen, Dank | Tragen Sie ein, bis zu sechs Zahlen |
| Fotos | Freigegebene Beiträge. Was nicht in die Bilanz soll, abwählen. Ausgewählte bleiben über die 45 Tage hinaus. |

Alles außer Strecke und Lkw-Zahl lässt sich ändern, auch nach der Veröffentlichung. Öffentlich werden nur Summen je
Konvoi und gesamt, keine einzelnen Fahrzeuge, Halte oder Fahrzeiten.

Vier Dinge vorab:

- **Bald veröffentlichen.** Der Positionsverlauf wird nach 45 Tagen gelöscht. Der Abschnitt nennt das Datum, bis zu
  dem die Fahrt vollständig ist. Nach der Veröffentlichung sind Strecke und Fotos gesichert.
- **„Sichtbar bis“ gilt weiter.** Endet die Seite, ist auch die Bilanz weg. Soll sie stehen bleiben, das Datum leeren.
- **Zurücknehmen** bringt den Live-Stand zurück. Nach den 45 Tagen gehen dabei Strecke und Fotos verloren,
  ebenso Fotos, die Sie dann noch abwählen. Zum Ändern reicht *Änderungen veröffentlichen*.
- **Konvois nicht löschen.** Mit einem gelöschten Konvoi verschwinden seine Zahlen, Strecke und Fotos aus der Bilanz.

Gesperrt ist die Veröffentlichung, solange ein Konvoi der Seite nicht abgeschlossen ist oder seine letzten Positionen
jünger sind als die Verzögerung der Seite.

## Was die Seite zuverlässig macht

Die Seite ist nur so gut wie die Positionen, die ankommen:

- Im Spitzenfahrzeug die **Begleit-App** mit Dauerstrom. Der Fahrer-Link im
  Browser sendet nur bei eingeschaltetem Bildschirm.
- Außerhalb der EU (z. B. Albanien, Bosnien und Herzegowina, Serbien) kostet
  mobiles Internet je nach Vertrag extra — vorher klären.
- Fällt das Spitzenfahrzeug aus oder liegt es weit zurück (die meisten anderen
  sind mehr als 10 km voraus), zeigt die Seite das vorderste Fahrzeug der
  Marschfolge, das gerade sendet. Stehen beide auf demselben Rastplatz (keine 2 km
  auseinander), bleibt der gezeigte Pausenort derselbe.
- Teilt sich der Konvoi, folgt die Seite dem Teil auf der geplanten Route: Ein
  Fahrzeug, das mehr als 10 km neben ihr fährt, wird nicht mehr gezeigt, sobald ein
  anderes auf ihr mehr als 10 km weiter ist als bis zum Abzweig. Biegen mehr
  Fahrzeuge ab, als weiterfahren, gilt es als Umleitung, bis eines das Ende der
  Route erreicht. Kommt das abgebogene
  Fahrzeug später auf die Route zurück, kann es wieder gezeigt werden — fährt es
  dauerhaft eigene Wege, nimm es aus dem Verband.
