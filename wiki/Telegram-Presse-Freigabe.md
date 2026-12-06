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

**Wichtig:** Die Beiträge erscheinen in den **Gruppen** der Konvois, nicht im
Privatchat mit dem Bot. Ihr müsst also Mitglied der Gruppen sein.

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

## Gut zu wissen

- **Alben** sind ein Beitrag: Ihr gebt alle Bilder zusammen frei oder keins.
- **Der Absender** steht auf der Karte nur für euch („von Jonas“), auf der Seite
  nie. Hat die Organisation das abgeschaltet, steht dort kein Name.
- **Ohne Telegram**: Im Org-Admin unter *Aktionsseiten* stehen dieselben
  Beiträge mit denselben Aktionen — für alle, die dort ein Konto haben.
- **Liegengebliebenes** verfällt: Nie bearbeitete Beiträge werden nach 30 Tagen
  gelöscht, abgelehnte und zurückgezogene nach 7, alle übrigen nach 45 Tagen.
- **Mehrere Personen** können gleichzeitig freigeben. Wer zuerst drückt,
  entscheidet; ein zweiter Klick bekommt „Schon erledigt“.

## Kurz gefragt

**Ich sehe keine Karten.** Seid ihr in der Gruppe des Konvois? Die Karten
kommen dort, nicht im Privatchat mit dem Bot.

**Der Bot sagt „Freigeben darf nur die Presse“.** Ihr seid für diese
Aktionsseite noch nicht eingetragen, oder der Eintrag wurde entfernt. Neuen
Link oder Code bei der Organisation holen und wie oben eintragen.

**„Der Code ist unbekannt oder abgelaufen.“** Er galt 24 Stunden. Einen neuen
gibt es im Org-Admin.

**Kann ich ein Foto früher zeigen, weil es eilt?** Nein. Die Verzögerung schützt
den Konvoi und gilt für alle Beiträge.
