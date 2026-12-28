# Fehler melden und Funktionen vorschlagen

ConvoyPlan hat einen Melde-Knopf direkt in der Anwendung. Wer im Einsatz auf
etwas stößt, das nicht stimmt, soll es dort aufschreiben können, wo es passiert
— und nicht später aus dem Gedächtnis in einer E-Mail.

---

## Für Anwender: eine Meldung abschicken

**Wo der Knopf sitzt**

| Ort | Knopf |
|---|---|
| Planungsansicht | unten links in der Seitenleiste, neben *Hilfe* — **🐞 Melden** |
| Org-Admin | oben rechts neben *← Plan* — **🐞 Melden** |
| Begleit-App (iOS, Android) | Einstellungen → **Fehler oder Wunsch melden** |

**Was der Dialog fragt**

- **Art** — *Fehler* (etwas funktioniert nicht) oder *Wunsch* (etwas fehlt).
- **Überschrift** — ein Satz, an dem man die Meldung später wiedererkennt.
- **Beschreibung** — bei einem Fehler: was Sie getan haben, was passiert ist und
  was passieren sollte. Zeilenumbrüche bleiben erhalten, eine nummerierte
  Schrittfolge ist also ausdrücklich erwünscht.
- **Schweregrad** — *niedrig* bis *kritisch*. Das ist **Ihre** Einschätzung; sie
  bleibt erhalten, auch wenn der Betreiber die Sache anders priorisiert.
- **Bildschirmfoto** — freiwillig, hilft am meisten.

**Drei Wege zum Bildschirmfoto**

1. **📸 Bildschirm aufnehmen** — der Browser fragt, was geteilt werden soll
   (Tab, Fenster oder Bildschirm). Der Melde-Dialog blendet sich dafür kurz aus,
   damit das Bild die Anwendung zeigt und nicht den Dialog. Auf dem Telefon gibt
   es diesen Weg nicht — dort die beiden anderen nehmen.
2. **Einfügen** — Bildschirmfoto wie gewohnt machen (Windows: `Druck` oder
   `Win`+`Umschalt`+`S`) und im Dialog **Strg+V** drücken.
3. **📎 Datei wählen** — PNG, JPEG oder WebP.

Große Bilder werden vor dem Abschicken automatisch auf 1920 Pixel Kantenlänge
verkleinert. Ein angehängtes Bild lässt sich vor dem Abschicken wieder
**entfernen**.

**Was mitgeschickt wird**

Unter *Was mitgeschickt wird* steht es ausklappbar und mit den tatsächlichen
Werten:

| Feld | Inhalt |
|---|---|
| `page_url` | die Adresse der Seite, auf der Sie gerade sind |
| `user_agent` | die Kennung Ihres Browsers |
| `app_version` | die Fassung von ConvoyPlan |
| `viewport` | die Größe des Browserfensters |
| `benachrichtigen` | ob Sie per E-Mail über den Stand informiert werden wollen |
| Konto | Name, E-Mail-Adresse und Organisation Ihrer Anmeldung |

Mehr nicht. **Sichtbar ist das alles für den Betreiber dieser Instanz** und — auf
einer selbst gehosteten Instanz — **für den Hersteller von ConvoyPlan**, der die
Programmfehler behebt. Nicht für andere Organisationen und nicht öffentlich. Der
Dialog sagt im Ausklapper, welcher der beiden Fälle gilt.

> **Ein Bildschirmfoto aus dem Einsatz zeigt Einsatzdaten.** Prüfen Sie vor dem
> Abschicken kurz, was darauf zu sehen ist — genauso, wie Sie es vor dem
> Weitergeben an eine andere Stelle tun würden.

Melden kann jedes angemeldete Mitglied, **auch aus einer Demo-Sitzung**.
Höchstens zehn Meldungen je Stunde.

**Was Sie danach hören**

Mit dem Kästchen *Mich per E-Mail über den Stand informieren* (voreingestellt)
bekommen Sie eine E-Mail an die Adresse Ihrer Anmeldung, wenn Ihre Meldung
*eingeplant*, *in Arbeit*, *erledigt*, *abgelehnt* oder als *bereits bekannt*
abgelegt wird — und wenn es eine Antwort dazu gibt. Die Mail kommt vom
Hersteller (bzw. vom Hosting-Server, wenn Sie dort angemeldet sind), nennt Titel,
Kennung, Status und gegebenenfalls die Antwort und enthält keinen Link.
Antworten auf diese Mail werden nicht gelesen. Wer das Kästchen abwählt, bekommt
nichts. Auf einer selbst gehosteten Instanz ohne Weiterleitung an den Hersteller
gibt es das Kästchen nicht — dort mailt niemand —, ebenso wenig in einer
Demo-Sitzung, deren Konto keine echte Adresse hat.

**Aus der Begleit-App**

Die App meldet an die Instanz, mit der sie arbeitet. Ein Konto braucht es dafür
nicht, ein gültiger Tracking-Link genügt. Kennt die App mehrere Instanzen, lässt
sich eine auswählen. Mitgeschickt werden App-Fassung, Gerätemodell,
Betriebssystem und Bildschirmgröße; Standort, Tracking-ID und Konvoi nicht. Die
Organisation ergänzt die Instanz aus dem Link. Statusmails gibt es, wenn Sie im
Formular eine E-Mail-Adresse angeben. Meldet die App ersatzweise über Ihr Konto,
gelten dessen Name und Adresse. In den Einzelheiten der Meldung steht als Rolle `fahrer-link`
oder `lese-link`. Auch hier gelten zehn Versuche je Stunde und Adresse.

---

## Für Betreiber: Meldungen sichten

Im Adminportal unter **Meldungen**. Am Reiter steht die Zahl der offenen
Meldungen, sobald das Portal geladen ist — man muss nicht erst hineinsehen, um
zu merken, dass etwas darin liegt.

**Die Kachelzeile**

| Kachel | Bedeutung |
|---|---|
| Offen | alles, was nicht *erledigt*, *abgelehnt* oder *Duplikat* ist |
| Fehler offen / Wünsche offen | dasselbe, getrennt nach Art |
| Kritisch offen | Priorität *kritisch* und noch offen |
| Neu (7 Tage) | eingegangen in der letzten Woche, unabhängig vom Status |

Die Kacheln zählen immer über den **ganzen** Bestand, auch wenn die Liste
darunter gefiltert ist. Sonst sagte „3 offen" nur noch etwas über den Filter aus.

**Die Liste** lässt sich nach Art und Status filtern; voreingestellt ist *nur
offene*. Ein Klick auf eine Zeile öffnet rechts die Meldung mit Beschreibung,
Bildschirmfoto (Klick öffnet es in voller Größe), Umgebung und Melder.

**Status** — `neu` → `gesichtet` → `geplant` → `in_arbeit` → `erledigt`, daneben
`abgelehnt` und `duplikat`. **Priorität** startet auf dem Schweregrad des
Melders und lässt sich davon unabhängig setzen; was der Melder angegeben hat,
steht weiterhin daneben (*„Gemeldet als …"*).

**Antwort an den Melder** (nur auf dem Hosting-Server) — geht per E-Mail an
den Melder, zusammen mit dem Status. Darunter steht, was mit der Mail ist:
vorgemerkt (mit Uhrzeit), zuletzt gesendet, abbestellt, keine Adresse oder nicht
zustellbar. Verschickt wird erst nach *Antwort speichern*; bis dahin steht
„Noch nicht gespeichert" am Feld, und wer zu einer anderen Meldung wechselt, die
Meldung schließt oder die Seite verlässt, wird vorher gefragt.

**Interne Notiz** — für Einordnung, Ticketnummer, Rückfrage. Der Melder sieht
sie nicht, auch nicht in der Mail.

**Wann gemailt wird.** Bei einem Wechsel auf *geplant*, *in Arbeit*, *erledigt*,
*abgelehnt* oder *Duplikat* und bei einer neuen oder geänderten Antwort — nicht
bei *neu* und *gesichtet*. Die Mail geht **fünf Minuten** nach der letzten
Änderung hinaus und trägt den Stand von dann: Wer sich verklickt und
zurückstellt, löst keine Mail aus, und wer dreimal umstellt, höchstens eine. Was
der Melder schon bekommen hat, geht nicht noch einmal hinaus — auch nicht, wenn
der Status zwischendurch auf *gesichtet* zurückgeht oder die Antwort gelöscht und
wieder eingetragen wird.

Titel, Beschreibung und Schweregrad lassen sich **nicht** ändern. Eine Meldung
ist die Aussage des Melders; wer sie umschreiben kann, kann sie auch
entschärfen.

**Löschen** entfernt Zeile und Bildschirmfoto endgültig. Jede Meldung, jeder
Statuswechsel und jede Löschung steht im Audit-Log
(`feedback.submitted`, `admin.feedback.updated`, `admin.feedback.deleted`).

**Von selbst gelöscht** werden Meldungen, die auf *erledigt*, *abgelehnt* oder
*Duplikat* stehen: zwölf Monate nach der letzten Bearbeitung, samt
Bildschirmfoto. Jedes Speichern im Portal (Status, Priorität, Notiz, Antwort)
zählt als Bearbeitung. Offene Meldungen bleiben, bis jemand sie abschließt oder
löscht.

---

## Betrieb

- **Ablage der Bilder:** `/uploads/feedback/` im Volume `logo_uploads`. Nicht
  statisch ausgeliefert — der Zugriff läuft über
  `GET /api/admin/feedback/{id}/screenshot` und verlangt eine
  Superadmin-Sitzung. Höchstens 4 MB je Bild, nur PNG, JPEG und WebP (erkannt
  am Inhalt, nicht am angegebenen Typ; SVG ist ausgeschlossen).
- **Sicherung:** die Bilder liegen im Volume, die Meldungen in der Datenbank.
  Wird nur die Datenbank zurückgespielt, steht die Meldung ohne Bild da — das
  Portal sagt das dann und liefert keinen Serverfehler.
- **Aufbewahrung:** `RETENTION_FEEDBACK_DAYS` (Vorgabe `365`, `0` = nie löschen);
  `RETENTION_ENABLED=false` schaltet auch diese Frist ab. Das Backend sieht
  stündlich nach und vermerkt die Anzahl im Audit-Log (`retention.purge`). Eine
  weitergeleitete Meldung gibt es zweimal, und jede Instanz löscht nur ihre
  eigene: Entscheidend ist der Status im jeweiligen Portal. In Sicherungen
  bleiben gelöschte Meldungen, bis die Sicherung selbst verfällt.
- **Gelöschte Organisationen und Konten** nehmen ihre Meldungen nicht mit: die
  Verweise stehen auf `SET NULL`, Name, Kürzel und Adresse daneben als
  Textkopie. Ein Fehler ist nicht behoben, nur weil die Demo-Umgebung abgelaufen
  ist, in der er auftrat.
- **Weiterleitung an den Hersteller (selbst gehostet).** Auf einer Instanz mit
  `INSTANCE_MODE=selfhost` (Standard) geht jede neue Meldung zusätzlich an
  `CENTRAL_URL` (Vorgabe `https://web.convoyplan.de`) — mit Text, Umgebung,
  Bildschirmfoto, Name und E-Mail des Melders sowie Name und Kürzel der
  Organisation, aber ohne interne Notiz und Priorität. Die Meldung bleibt auch
  im eigenen Portal; dort steht unter *Hersteller*, ob sie angekommen ist.
  Zugestellt wird sofort und, wenn das scheitert, alle zehn Minuten erneut;
  nach 14 Tagen ohne Erfolg wird aufgegeben. Meldungen von vor dieser
  Änderung werden **nicht** nachgeschickt. Eine Instanz ohne Weg nach außen
  setzt `CENTRAL_URL=` leer — dann wird nichts vorgemerkt.
- **Annahme (Hosting-Server).** Mit `INSTANCE_MODE=hosting` nimmt die Instanz
  unter `POST /api/feedback/eingang` weitergeleitete Meldungen an; sie stehen in
  derselben Liste, markiert mit *extern* und der Adresse der Instanz. Ohne
  Anmeldung (eine kostenlose Installation hat nichts, womit sie sich ausweisen
  könnte), höchstens 60 je Stunde und IP, wiederholte Zustellungen werden an
  Instanz und Kennung erkannt.
- **Benachrichtigung des Melders (Hosting-Server).** Gemailt wird über den
  SMTP-Zugang der Instanz (System → E-Mail), nur mit `INSTANCE_MODE=hosting`.
  Eine Hintergrundschleife prüft jede Minute, was fällig ist. Fehlt SMTP oder
  ist der Server nicht erreichbar, bleibt die Mail vorgemerkt und wird erneut
  versucht, sieben Tage nach der ersten Vormerkung aufgegeben (weiteres Speichern
  verlängert das nicht) — das Portal nennt das als Störung des
  Mailservers, nicht als falsche Adresse, und die nächste Änderung an der
  Meldung versucht es erneut. Adressen auf der Sperrliste
  (Rückläufer), sicher unzustellbare Adressen und Empfänger, die der
  Mailserver dauerhaft ablehnt (5xx, etwa „Postfach unbekannt"), werden nicht
  wiederholt; ein volles Postfach oder Greylisting (4xx) schon. Eine
  weitergeleitete Meldung einer älteren Instanz, die das Kästchen noch nicht
  kennt, gilt als *benachrichtigen*.
- **Wortlaut der Mail.** Unten im Reiter *Meldungen* steht der Abschnitt
  **E-Mail-Vorlage: Stand einer Meldung** (nur auf dem Hosting-Server) — Betreff
  und HTML, mit Vorschau, Testmail und *Auf Standard zurücksetzen*, wie bei den
  übrigen Vorlagen. Was vom Melder stammt (Name, Titel) und die Antwort setzt
  ConvoyPlan als fertigen Text ein; HTML darin wird nie ausgeführt, gleich wie
  die Vorlage aussieht.
- **Ohne gültige Lizenz** bleibt das *Melden* erreichbar; das *Sichten* ist
  gewöhnliche Adminarbeit und bleibt lizenzpflichtig.

## Verwandte Seiten

- [Sicherheit und Datenschutz](Sicherheit-und-Datenschutz)
- [Systemübersicht](Systemuebersicht)
- [Rollen & Berechtigungen](Rollen)
