# Presse: Beiträge per Link freigeben

Diese Anleitung ist für die Pressestelle — und für alle, die ihr den Zugang
geben. Mit dem **Presse-Link** gebt ihr Beiträge einer Aktionsseite frei,
ohne Konto und ohne Telegram: Link öffnen, Beiträge ansehen, freigeben.
Beiträge kommen aus jedem Kanal (Foto-Link, Telegram, WhatsApp); wie sie entstehen, steht
in [Fotos aus dem Konvoi posten (Foto-Link)](Foto-Link),
[(Telegram)](Telegram-Fotos-posten) und
[(WhatsApp)](WhatsApp-Fotos-posten). Beiträge aus Foto-Link und WhatsApp gebt ihr hier oder
im Org-Admin frei, und wenn die Organisation es eingeschaltet hat auch über
[private Karten in Telegram](Telegram-Presse-Freigabe#private-karten-foto-link-und-whatsapp). Die Freigabe in
Telegram beschreibt [Presse: Beiträge aus Telegram freigeben](Telegram-Presse-Freigabe).

## Was ihr entscheidet — und was nicht

**Ihr entscheidet**, *ob* ein Beitrag hinausgeht, *mit welchem Text* und
gegebenenfalls *ab wann*. Liegt er auf der Karte falsch, könnt ihr ihn auf der
gefahrenen Strecke [verschieben](#ort-ändern). Wie früh er erscheint, setzt
ConvoyPlan — früher als die Verzögerung der Seite geht nie etwas hinaus, auch
nicht für euch.

## Für die Organisation: Link anlegen

**Org-Admin → Aktionsseiten → Fotos von unterwegs → Presse-Links** (Rolle *Admin*):

1. **Name** vergeben, z. B. „Pressestelle Kreisverband“. Der Name steht später
   bei jeder Entscheidung („geprüft von …“) — ein Link je Empfänger lässt sich
   einzeln sperren.
2. **Ablauf** wählen. Höchstens bis eine Woche nach „Sichtbar bis“ der Seite;
   hat die Seite kein Ende, höchstens 90 Tage. Ein späterer Wunsch wird auf
   diese Grenze gekürzt.
3. Optional **E-Mail-Adressen** für den Hinweis (höchstens fünf, siehe unten).
4. Anlegen. Der Link steht **genau einmal** da — mit **Kopieren**-Knopf und
   **QR-Code** fürs Telefon. Gespeichert ist nur ein Hash; wer ihn verliert,
   legt einen neuen an.

Weitergeben an die Presse mit dem Hinweis: **als Lesezeichen speichern** oder
den QR-Code auf dem Telefon aufnehmen. Wer den Link hat, kann freigeben — also
nicht in öffentliche Kanäle stellen.

**Sperren** nimmt dem Link sofort die Wirkung. Gelöscht wird er beim Aufräumen
(stündlich, auch bei ausgeschaltetem WhatsApp), **30 Tage nachdem er gesperrt
oder abgelaufen ist** — bis dahin bleibt er im Org-Admin sichtbar.

**Seit Version 2026.12.37** zeigt „Ort ändern“ die gefahrenen Strecken aller Konvois der
Seite bis jetzt, auch über Links, die ihr vorher verteilt habt. Solange die
Seite läuft, sieht damit jeder mit dem Link, wo die Konvois gerade sind. Prüft, wer ihn
noch hat; im Zweifel **sperren** und einen neuen anlegen.

### Wann der Link gilt

- Er gilt, bis er **gesperrt** oder **abgelaufen** ist.
- Er gilt **auch, wenn die Aktionsseite ausgeschaltet oder abgelaufen ist** —
  damit die Presse nach der Aktion noch etwas zurückziehen kann. Deshalb der
  Nachlauf von sieben Tagen.
- Ist die Seite gelöscht oder das Modul Aktionsseiten der Organisation abgeschaltet,
  gilt der Link nicht mehr.
- Geprüft wird bei jedem Aufruf. Wer einen gesperrten oder abgelaufenen Link
  öffnet, liest „Dieser Link gilt nicht mehr“ — keine Anmeldemaske.

### Der E-Mail-Hinweis

Die Adressen am Link bekommen eine Mail, wenn Beiträge warten:

- **Höchstens eine Mail je Link und 15 Minuten**, gebündelt. Kommt in der Pause
  nichts Neues dazu, kommt keine.
- Die Mail nennt **nur Zahlen je Konvoi** („Konvoi Albanien: 2“) — keinen Text,
  keinen Absender und **keinen Link**. Das ist Absicht: Ein Link in einer Mail
  liegt für immer in Postfächern und Weiterleitungen. Die Presse öffnet ihren
  Link aus dem Lesezeichen oder per QR-Code.
- Das Adressfeld ist immer sichtbar, braucht aber den **eingerichteten
  SMTP-Versand** der Instanz ([E-Mail-Versand](E-Mail-Versand)). Ohne SMTP
  scheitert das Speichern von Adressen mit einer Meldung; ein Link ohne Adressen
  geht weiterhin.
- Abbestellen: der Org-Admin entfernt die Adresse. Einen Abmeldelink gibt es
  nicht, er bräuchte ein zweites Geheimnis.

## Was ihr seht

Der Link öffnet eine Seite nur für **diese** Aktionsseite, gebaut für das
Telefon: eine Spalte, große Knöpfe, Videos mit Bedienelementen, ohne Autoplay.
Oben steht, wie viele Beiträge warten; darunter ein Filter nach Zustand
(zuerst „wartend“) und Konvoi.

Zu jedem Beitrag seht ihr Bilder, Video oder Link, ein Abzeichen **Telegram**,
**WhatsApp** oder **Foto-Link** (woher er kam), den **Originaltext** und —
nur wenn die Organisation *Absender auf den Beiträgen nennen* eingeschaltet hat
— den **Namen des Absenders**. Telefonnummern und Telegram-Kennungen seht ihr
nie — auch nicht bei Beiträgen aus WhatsApp. Entschiedene Beiträge tragen „geprüft von …“: der Name des Presse-Links, bei
einer Entscheidung im Org-Admin der Name des Kontos (ohne Namen „Organisation“,
nie die E-Mail-Adresse), bei einer Entscheidung in Telegram „Presse“. Im
Org-Admin steht dort statt „Presse“ „Telegram“.

| Zustand | Aktionen |
|---|---|
| ⏳ **Wartet auf Presse** | Freigeben · Text ändern · Ablehnen · Ab … · Ort ändern · Bilder löschen |
| ✅ **Freigegeben** / 🌍 **öffentlich** | Text ändern · Zurückziehen · Ort ändern · Bilder löschen |
| ❌ **Abgelehnt** / ↩️ **Zurückgezogen** | Doch freigeben · Bilder löschen |

Die Regeln sind dieselben wie bei den Knöpfen in Telegram und im Org-Admin —
wer zuerst entscheidet, gilt. Zum Text ändern (höchstens 500 Zeichen, `-` heißt
„ohne Text“), zu **Ab …** (höchstens sieben Tage voraus, eine frühere Zeit
als die Verzögerung wird zu der, die ohnehin gilt) und zum **Zurückziehen**
steht Näheres in [Presse: Beiträge aus Telegram freigeben](Telegram-Presse-Freigabe#der-ablauf-eines-beitrags).
Zurückziehen nimmt einen Beitrag sofort von der Seite.

### Ort ändern

**Ort ändern** öffnet eine Karte mit der gefahrenen Strecke **bis jetzt**. Schiebt die Karte, bis die Nadel dort steht, wo der Beitrag liegen soll: Er rastet auf der Strecke ein.
Auch die Wege der anderen Konvois der Seite sind zu sehen. Legt ihr ihn auf einen davon, steht er danach
bei diesem Konvoi. Das hilft, wenn ein Konvoi geteilt wurde und ein Foto der Gruppe über den alten Foto-Link kam.
**Übernehmen** speichert, am Beitrag steht danach „Ort von der Presse gesetzt“.

- **Die Karte zeigt mehr als die Seite:** wo die Konvois gerade sind, ohne Verzögerung und
  ohne Versatz. **Gebt den Link deshalb nicht weiter** und veröffentlicht keine
  Bildschirmfotos davon. Läuft die Seite nicht mehr, endet die Karte dort, wo die Seite endet.
- **Auf der Seite** erscheint der Beitrag an der neuen Stelle erst, wenn sie dort angekommen
  ist. Legt ihr einen schon sichtbaren weiter nach vorn, verschwindet er bis dahin.
- **Er liegt dann genau dort, wo die Nadel stand**, auch kurz vor oder nach einer Rast und in
  einem Funkloch. Nur direkt **auf einem Halt** bleibt er versetzt, wie der Konvoi selbst;
  ebenso rund um das Ziel, solange die Linie der Seite davor endet.
- **Uhrzeit und Reihenfolge ändern sich mit**: Es gilt die Zeit, zu der der Konvoi dort war.
- **Früher erscheint dadurch nichts.** Ein Foto von der jetzigen Rast wartet weiter bis zur
  Weiterfahrt, auch wenn ihr es an eine andere Stelle oder zu einem anderen Konvoi legt.
- Ist die [Bilanz](Aktionsseite) freigegeben, verschiebt ihr den Beitrag auf ihrer Karte,
  und die Uhrzeit bleibt. Nimmt die Organisation die Bilanz zurück, gilt wieder die Stelle
  von davor; er bleibt aber bei dem Konvoi, zu dem ihr ihn gelegt habt.

### Einzelne Bilder löschen

Bei mehreren Bildern blendet **Bilder löschen …** an jedem ein ✕ ein. ConvoyPlan fragt nach
und löscht dann **endgültig**, die übrigen Bilder bleiben. Das letzte Bild lässt sich nicht
löschen: Dafür gibt es *Ablehnen* und *Zurückziehen*.

Von der Aktionsseite verschwindet das Bild nach ein bis zwei Minuten. Was jemand schon
gespeichert hat und was in der Telegram-Gruppe steht, bleibt dort. Private Karten in Telegram
räumt der Bot weg; wartet der Beitrag noch, schickt er eine neue.

### Beiträge aus dem Foto-Link

Den [Foto-Link](Foto-Link) kann jeder benutzen, der den QR-Code hat. Deshalb seht ihr
an diesen Beiträgen mehr:

- **„neues Gerät“**: Von diesem Telefon wurde noch nichts freigegeben. Seine Bilder und Videos sind
  verdeckt, bis ihr sie antippt. Gebt ihr frei, solange noch eins verdeckt ist, fragt
  ConvoyPlan vorher nach.
- **Woher der Ort kommt**, etwa „Ort aus GPS“. Bei „Ort aus Sendezeit, bitte prüfen“ und
  „Ort von Hand gesetzt“ lohnt ein genauer Blick, ob Bild und Stelle zusammenpassen.
- **Gerät sperren** lehnt ab, was von diesem Telefon wartet, und nimmt nichts mehr von
  ihm an. Aufheben kann das nur der Org-Admin.
- Oben steht **„Viele Beiträge neuer Geräte warten. Bitte aufräumen.“**, wenn der Link
  von neuen Telefonen nichts mehr annimmt. Freigeben oder ablehnen schafft Platz.

Was die Angaben zum Ort bedeuten, steht unter [Foto-Link: Für die Presse](Foto-Link#für-die-presse).

Beim ersten Öffnen steht die Prüfung (siehe unten) oben **ausgeklappt**, später
zugeklappt.

## Vor dem Freigeben: kurze Prüfung

Ihr seid die letzte Stelle vor der Öffentlichkeit, und ihr wart nicht dabei.

- **Menschen im Bild**: Dürften alle Erkennbaren einverstanden sein? Besonders
  Kinder bei der Übergabe, Grenzbeamte, Empfänger, Patienten.
- **Der Text verrät keinen Ort.** Die Karte zeigt den Konvoi absichtlich
  verzögert und ungenau, parkende Fahrzeuge sogar versetzt. „Übernachtung am
  Autohof XY“ oder „Wir stehen gerade in …“ hebelt das aus. Lieber umformulieren.
- **Das Bild verrät keinen Ort, wo es nicht soll**: Ortsschilder sind meist
  unkritisch, weil Fotos von einer Rast erst nach der Weiterfahrt erscheinen.
  Kritisch sind Adressen von Empfängern, Lagern, Unterkünften.
- **Papiere und Bildschirme**: Ladelisten, Ausweise, Kennzeichen privater
  Fahrzeuge, Tablets mit Einsatzdaten.
- **Videos anhören** (die Karte sagt „🔊 mit Ton — vor dem Freigeben anhören“):
  Funk, Telefonate und Durchsagen verraten, was das Bild nicht zeigt.
- **Links**: Die Karte zeigt die Adresse so, wie sie hinausgeht (ohne
  Tracking-Anhänge), und ob ein Vorschaubild mitgeht. Kurz öffnen, ob der
  verlinkte Beitrag passt — er gehört nicht euch und kann sich ändern.

## Datenschutz und Betrieb

- Die Seite wird nicht von Suchmaschinen erfasst, gibt keine Herkunft weiter und
  wird nicht zwischengespeichert. Sie lädt nichts von fremden Servern.
- Jeder Link sieht nur die Beiträge seiner Aktionsseite; eine fremde Kennung
  gibt „nicht gefunden“.
- Falsche Links werden je Adresse gezählt und gedrosselt, damit Raten auffällt.
- **Hinweis für Betreiber:** Das Token steht im Pfad der Adresse. ConvoyPlan
  schwärzt es in seinen eigenen Logs (Backend und Frontend-Container). Der mitgelieferte Caddy schreibt
  standardmäßig **kein** Zugriffslog — wer es einschaltet, oder ein CDN oder
  einen Proxy davor betreibt, hat das Token dort im Klartext und muss es
  schwärzen oder das Log kurz halten.

## Kurz gefragt

**Freigegeben, aber auf der Seite ist nichts zu sehen.** Erst muss die
Verzögerung der Seite um sein, bei einer Rast auch die Weiterfahrt. Steht der
Konvoi in ConvoyPlan noch auf *In Planung*, zeigt die Seite gar keine Beiträge:
Die Organisation muss ihn zur Abfahrt [aktivieren](Konvoi-Planung#konvoi-aktivieren-und-abschließen).

**„Dieser Link gilt nicht mehr.“** Er wurde gesperrt oder ist abgelaufen. Einen
neuen gibt es beim Org-Admin.

**Ich bekomme eine Mail, aber ohne Link.** Das ist so gewollt; der Link steht in
eurem Lesezeichen oder im QR-Code, den ihr bei der Einrichtung bekommen habt.

**Kann ich ein Foto früher zeigen, weil es eilt?** Nein. Die Verzögerung schützt
den Konvoi und gilt für alle Beiträge.
