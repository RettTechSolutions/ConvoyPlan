# Presse: Beiträge aus Telegram freigeben

Diese Anleitung ist für die Pressestelle: alle, die entscheiden, welche Fotos,
Videos und Links aus den Telegram-Gruppen eines Konvois auf der öffentlichen
**Aktionsseite** erscheinen. Was die Gruppe postet und wie, steht in
[Fotos aus dem Konvoi posten](Telegram-Fotos-posten); die Einrichtung im
Org-Admin unter [Aktionsseite](Aktionsseite#fotos-von-unterwegs-telegram).

## Was ihr entscheidet — und was nicht

**Ihr entscheidet**, *ob* ein Beitrag hinausgeht, *mit welchem Text* und
gegebenenfalls *ab wann*.

**Nicht euer Thema** ist, *wo* er auf der Karte erscheint und *wie früh*:
ConvoyPlan setzt jedes Foto an die Stelle, an der der Konvoi zu der Zeit war
(nicht an die GPS-Daten des Fotos, die werden entfernt), hält es mindestens so
lange zurück wie die Positionen und zeigt Fotos von einer Rast erst, wenn der
Konvoi weitergefahren ist. Früher als diese Verzögerung geht nie — auch nicht
für euch.

## Einmalig: als Presse eintragen

Ihr bekommt von der Organisation einen **Presse-Link** (oder Bot-Name und
Code) und braucht Zugang zu den **Telegram-Gruppen** der Konvois.

**Mit Link** (`https://t.me/…?start=presse-…`): öffnen, Telegram zeigt den Bot,
**Starten** drücken. Fertig.

**Mit Code**:

1. Den Bot (z. B. `@MeinKonvoiBot`) in Telegram suchen, öffnen und **Starten** drücken.
2. Dem Bot **privat** schreiben: `/presse CODE` (Groß- und Kleinschreibung egal).

In beiden Fällen bestätigt der Bot: „Du gibst jetzt Beiträge für … frei“ und
schickt eine Kurzanleitung mit.

Der Code gilt 24 Stunden und für mehrere Personen — ihr könnt ihn im Team
weitergeben. Er gilt für **eine** Aktionsseite; für eine zweite braucht ihr
deren Code. Wer nicht mehr freigeben soll, wird im Org-Admin entfernt, und das
wirkt sofort.

**Wichtig:** Die Beiträge aus Telegram erscheinen in den **Gruppen** der
Konvois, nicht im Privatchat mit dem Bot. Ihr müsst also Mitglied der Gruppen
sein. In den Privatchat kommen nur die
[privaten Karten](#private-karten-foto-link-und-whatsapp) für Foto-Link und
WhatsApp, wenn die Organisation sie eingeschaltet hat.

## Der Ablauf eines Beitrags

Auf jeden Beitrag antwortet der Bot in der Gruppe mit **einer Karte**. Sie
wird bei jeder Änderung aktualisiert, es kommt keine neue Nachricht dazu.

```
📷 Beitrag · Konvoi Albanien · 3 Bilder · von Jonas
„Grenze nach Kroatien geschafft“

⏳ Wartet auf Presse
[✅ Freigeben] [✏️ Text ändern] [❌ Ablehnen]
```

| Zustand | Knöpfe | Was passiert |
|---|---|---|
| ⏳ **Wartet auf Presse** | Freigeben · Text ändern · Ablehnen | Noch nichts öffentlich. |
| ✅ **Freigegeben** · in der Warteschlange | Text ändern · Zurückziehen | Die Karte sagt, ab wann er frühestens erscheint. |
| 🌍 **Öffentlich seit …** | Text ändern · Zurückziehen | Steht auf der Seite. |
| ❌ **Abgelehnt** / ↩️ **Zurückgezogen** | Doch freigeben | Nicht (mehr) öffentlich. |

Die Knöpfe gehen nur für eingetragene Presse; alle anderen bekommen „Freigeben
darf nur die Presse“. Auf der Karte steht nach der Entscheidung, wer sie
getroffen hat.

### Text ändern

1. **✏️ Text ändern** drücken. Der Bot fragt in der Gruppe nach dem neuen Text.
2. **Auf genau diese Frage antworten** (Wischen bzw. „Antworten“), innerhalb
   einer Stunde. Höchstens 500 Zeichen; `-` heißt „ohne Text“.

Nur die Antwort derjenigen Person zählt, die gedrückt hat. Ändert der Absender
später seine Bildunterschrift in Telegram, bleibt euer Text öffentlich; die
Karte weist darauf hin.

### Später zeigen: `/ab`

Soll ein Beitrag erst nach einer Pressekonferenz oder Übergabe erscheinen:
**als Antwort auf die Karte** (oder das Foto) in der Gruppe schreiben:

| Eingabe | Bedeutung |
|---|---|
| `/ab 18:00` | das nächste 18:00 Uhr |
| `/ab 27.12. 18:00` | an einem bestimmten Tag |
| `/ab -` | Termin wieder entfernen |

Höchstens sieben Tage voraus, deutsche Zeit. Eine Zeit vor der Verzögerung ist
kein Fehler — der Bot antwortet mit der Zeit, die ohnehin gilt. Ist ein Beitrag
schon öffentlich, geht `/ab` nicht mehr; dann **Zurückziehen**.

Freigeben müsst ihr trotzdem: Ein Termin allein gibt nichts frei.

### Zurückziehen

**↩️ Zurückziehen** nimmt einen Beitrag sofort von der Seite, auch wenn er
schon öffentlich ist. Löschen in Telegram reicht dafür **nicht** — davon
erfährt der Bot nichts. Bittet euch jemand aus der Gruppe, ein Foto
herauszunehmen, ist das euer Knopf.

## Foto-Link und WhatsApp: der Hinweis in der Gruppe

Hat ein Konvoi neben der Telegram-Gruppe auch Fahrer, die über den
[Foto-Link](Foto-Link) (QR-Code, Hochladen im Browser) oder per
[WhatsApp](WhatsApp-Fotos-posten) posten, bekommen deren Beiträge **in der Gruppe
keine Karte**: Freigegeben werden sie mit dem [Presse-Link](Presse-Link), im
Org-Admin oder über eure [private Karte](#private-karten-foto-link-und-whatsapp).
Damit ihr sie nicht übersieht, schreibt der Bot in die Gruppe (oder das Thema)
eine Zeile:

```
📷 2 Beiträge warten auf Presse — freigeben im Presse-Link.
```

- Die Zeile nennt **nur die Zahl**: kein Foto, kein Text, kein Name, keine
  Knöpfe, auch keinen Link — die Gruppe ist größer als die Presse, und ein
  Absender, der nicht in der Gruppe ist, wird dort nicht genannt.
- Sie kommt **höchstens alle 15 Minuten** je Gruppe und nur, wenn seit der
  letzten Zeile ein **neuer** solcher Beitrag wartet. Ist alles entschieden,
  kommt keine. Ging ein Foto über den Foto-Link kurz vor einer Zeile ein, kann
  nach der Pause eine zweite kommen, obwohl nichts dazugekommen ist.
- Den Presse-Link bekommt ihr wie sonst von der Organisation; er steht nicht in
  der Gruppe.
- Die Zeile kommt auch, wenn die privaten Karten eingeschaltet sind: Sie
  erreicht auch die, die keine bekommen.
- Beiträge aus Telegram laufen weiter wie oben beschrieben, mit Karte und Knöpfen.

## Private Karten: Foto-Link und WhatsApp

Die Organisation kann je Aktionsseite einschalten, dass euch der Bot wartende
Beiträge aus Foto-Link und WhatsApp **im Privatchat** zeigt, mit Bild und
Knöpfen. Von Haus aus ist das aus. In eine Gruppe gehen diese Bilder nie.

### Damit Karten kommen

- Ihr seid als Presse **dieser** Seite eingetragen
  ([siehe oben](#einmalig-als-presse-eintragen)). Eintragen geht nur im
  Privatchat mit dem Bot, der Start ist damit erledigt.
- Die Organisation hat den Bot **entfernt oder durch einen anderen ersetzt**:
  Jede und jeder von euch schreibt dem Bot einmal neu, zum Beispiel `/karten`.
  Vorher darf er euch nicht anschreiben.
- Habt ihr den Bot blockiert, kommt nichts, bis ihr ihn wieder freigebt.
- `/karten aus` stellt die Karten für euch ab, `/karten an` wieder ein, `/karten`
  zeigt den Stand. Das gilt für alle Seiten eurer Organisation. Die Gruppe und
  eure Rechte ändert es nicht.
- Es kommen nur Beiträge, die **nach dem Einschalten** geschickt wurden, und nur,
  wenn der Fahrer vorher den Hinweis auf Telegram gesehen hat. Alles andere
  wartet wie bisher nur im Browser. Verlasst euch also nicht darauf, dass die
  Karten vollständig sind.

Im Org-Admin steht an jeder Person „bekommt Karten“, „Karten abgeschaltet“ oder
„Bot noch nicht gestartet“.

### Die Karte lesen

```
[ Foto, bei neuem Gerät verdeckt ]
Konvoi Albanien · Foto-Link · neues Gerät
27.12., 14:50 Uhr · Ort aus GPS
„Pause am Tauern“
1 von 4 Fotos

⏳ Wartet auf Presse
[🖼 Alle 4 zeigen]
[✅ Freigeben] [❌ Ablehnen]
[✏️ Text] [🚫 Gerät sperren]
```

- Oben stehen Konvoi und Weg, bei Seiten mit Absendern auch „von …“.
  Telefonnummern und Gerätekennungen stehen nie da.
- **Verdeckte Bilder:** Kam von diesem Telefon („neues Gerät“) oder dieser
  WhatsApp-Nummer („neuer Absender“) noch nichts Freigegebenes, ist das Bild
  verdeckt. Antippen deckt es auf.
- **Woher der Ort kommt** steht hinter der Zeit, siehe
  [Foto-Link: Für die Presse](Foto-Link#für-die-presse).
- **Höchstens zehn offene Karten** je Person und Seite. Die jüngste nennt dann,
  wie viele weitere im Browser warten. Ist eine erledigt, rückt die älteste nach.
- Die erste Karte kommt mit Ton, weitere innerhalb von 15 Minuten stumm.
- Weiterleiten und Speichern der Bilder sperrt der Bot. Bildschirmfotos kann
  niemand verhindern.

### Entscheiden

| Knopf | Was passiert |
|---|---|
| **✅ Freigeben** | Wie überall: erscheint nach der Verzögerung der Seite, nie früher. |
| **❌ Ablehnen** | Geht nicht hinaus. |
| **🖼 Alle 4 zeigen** | Schickt die übrigen Fotos als Album in den Privatchat. |
| **▶️ Video zeigen** | Schickt das Video. Mit Ton vorher anhören. |
| **✏️ Text** | Der Bot fragt nach; **auf diese Nachricht antworten**, innerhalb einer Stunde. `-` heißt „ohne Text“. |
| **🚫 Gerät sperren** | Nur Foto-Link, mit Rückfrage. Das Telefon kann nichts mehr schicken. Aufheben kann das nur die Organisation. |
| **↩️ Zurückziehen** | Nimmt einen freigegebenen Beitrag von der Seite. |
| **✅ Doch freigeben** | Nach Ablehnen oder Zurückziehen. |

Wollt ihr freigeben, ohne alle Fotos oder das Video gesehen zu haben, fragt die
Karte einmal nach („3 Fotos hast du noch nicht gesehen. Trotzdem freigeben?“).
Mit **↩️ Doch nicht** geht es zurück; ohne Antwort verschwindet eine Rückfrage nach
zehn Minuten.

Einen Termin (`/ab`) setzt ihr an diesen Beiträgen nicht in Telegram, sondern im
[Presse-Link](Presse-Link) oder Org-Admin.

Entscheidet jemand anderes, in Telegram oder im Browser, zieht eure Karte nach
und nennt, wer es war. Bei **Abgelehnt** und **Zurückgezogen** ersetzt der Bot
das Bild durch ein leeres. Antwortet Telegram gerade nicht, kann das bis zu einer
Stunde dauern. Telegram kann trotzdem eine Kopie behalten.

„Diese Karte gilt nicht mehr“ steht da, wenn die Organisation die Karten
abschaltet, ihr ausgetragen werdet, `/karten aus` schreibt oder der Beitrag
gelöscht ist.

## Vor dem Freigeben: kurze Prüfung

Ihr seid die letzte Stelle vor der Öffentlichkeit, und ihr wart nicht dabei. Die
Checkliste (Menschen im Bild, Orte in Text und Bild, Papiere, Videos, Links)
steht an einer Stelle: [Presse-Link — Vor dem Freigeben: kurze Prüfung](Presse-Link#vor-dem-freigeben-kurze-prüfung).
Sie gilt für jeden Weg der Freigabe, auch für Telegram.

## Gut zu wissen

- **Alben** sind ein Beitrag: Ihr gebt alle Bilder zusammen frei oder keins. Ein einzelnes
  Bild löschen oder den Ort ändern geht im Browser, über den
  [Presse-Link](Presse-Link#einzelne-bilder-löschen) oder im Org-Admin. Nach dem Löschen
  räumt der Bot private Karten zu diesem Beitrag weg und schickt eine neue, solange er wartet.
- **Der Absender** steht auf der Karte nur für euch („von Jonas“), auf der Seite
  nie. Hat die Organisation das abgeschaltet, steht dort kein Name.
- **Ohne Telegram**: Mit dem [Presse-Link](Presse-Link) gebt ihr ohne Konto und
  ohne Telegram frei, auch die Beiträge aus WhatsApp und Foto-Link, am Telefon wie am Rechner. Im Org-Admin unter
  *Aktionsseiten* stehen dieselben Beiträge mit denselben Aktionen — für alle,
  die dort ein Konto haben.
- **Liegengebliebenes** verfällt: Nie bearbeitete Beiträge werden nach 30 Tagen
  gelöscht, abgelehnte und zurückgezogene nach 7, alle übrigen nach 45 Tagen.
- **Mehrere Personen** können gleichzeitig freigeben. Wer zuerst drückt,
  entscheidet; ein zweiter Klick bekommt „Schon erledigt“.

## Kurz gefragt

**Ich sehe keine Karten.** Für Beiträge aus Telegram: Seid ihr in der Gruppe des
Konvois? Die Karten kommen dort. Für Foto-Link und WhatsApp: siehe
[Damit Karten kommen](#damit-karten-kommen).

**Freigegeben, aber auf der Seite ist nichts zu sehen.** Erst muss die
Verzögerung der Seite um sein, bei einer Rast auch die Weiterfahrt. Steht der
Konvoi in ConvoyPlan noch auf *In Planung*, zeigt die Seite gar keine Beiträge:
Die Organisation muss ihn zur Abfahrt [aktivieren](Konvoi-Planung#konvoi-aktivieren-und-abschließen).

**Der Bot sagt „Freigeben darf nur die Presse“.** Ihr seid für diese
Aktionsseite noch nicht eingetragen, oder der Eintrag wurde entfernt. Neuen
Link oder Code bei der Organisation holen und wie oben eintragen.

**„Der Code ist unbekannt oder abgelaufen.“** Er galt 24 Stunden. Einen neuen
gibt es im Org-Admin.

**Kann ich ein Foto früher zeigen, weil es eilt?** Nein. Die Verzögerung schützt
den Konvoi und gilt für alle Beiträge.
