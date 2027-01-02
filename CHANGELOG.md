# Changelog

All notable changes to ConvoyPlan are documented here.

## Versionierung

Ab `2026.1.1` nutzt ConvoyPlan das kalenderbasierte Schema **`YYYY.MASTER.FIX`**
(z. B. `2026.1.1`):

- **`YYYY`** – Jahreszahl des Releases (z. B. `2026`).
- **`MASTER`** – Master-Release: größere Feature-Veröffentlichung innerhalb des
  Jahres; beginnt bei jedem Jahreswechsel wieder bei `1`.
- **`FIX`** – Fix-/Beta-Release: Bugfixes, Sicherheits-Patches und
  Dependabot-Wellen auf einem Master-Release.

Zuvor galt die semantische Versionierung (`MAJOR.MINOR.PATCH`); das Schema
wurde nach `1.0.2` umgestellt. Alle älteren Einträge unterhalb behalten ihre
ursprünglichen SemVer-Nummern.

---

## [Unreleased]

### Hinzugefügt

- **Update-Hinweis in der Begleit-App.** Die Instanz holt die neueste Fassung der App und nennt sie ihr (`GET /api/version/app`),
  die App weist ab ihrer nächsten Fassung darauf hin. Sie fragt dafür nur ihre Instanz. Abschaltbar mit leerem
  `COMPANION_FASSUNG_URL`.
- **Verbindungsprotokoll: warum von einem Fahrzeug keine Position kam.** Admins und Planer sehen in der Tracking-Ansicht je
  Fahrzeug, wann es verbunden war, wann Positionen ausblieben und woran es lag: kein Netz, keine Ortung, App beendet. Was am
  Telefon war, meldet die Begleit-App ab ihrer nächsten Fassung. Ohne Orte, gelöscht nach 14 Tagen (`RETENTION_VERBINDUNG_DAYS`).

### Sicherheit

- `aiosmtplib` 6.0.0: STARTTLS wird auch erkannt, wenn die erste Zeile der EHLO-Antwort leer ist. Vorher konnte eine
  Verbindung samt Anmeldung unverschlüsselt bleiben. ConvoyPlan erzwingt STARTTLS und war davon nicht betroffen; das
  Update ist Vorsorge.
- `Pillow` 13.1.0: behebt CVE-2026-137940 (`ImageMath`, von ConvoyPlan nicht benutzt) und weitere Lücken, darunter
  JPEG-Bilder, die einen Prozess minutenlang beschäftigen konnten. Die Ausnahme in der CI entfällt.

## [2026.12.38] – 2026-12-29

### Behoben

- **Aktionsseite: Eine Ankunft bleibt gemerkt.** Fuhr ein Konvoi nach der Übergabe weiter, stand er wieder als „Macht Pause“ oder
  „unterwegs“ da, mit „noch … km“ zu einem Ziel, an dem er schon war. War er mindestens 20 Minuten im Umkreis des Ziels, zeigt die
  Seite jetzt „War in Pogradec, auf dem Rückweg“ (EventTracker ab 1.14.0). Kurz nach der Abfahrt bleibt er am Ziel, statt auf einen
  Parkplatz weitab zu springen.

## [2026.12.37] – 2026-12-29

### Hinzugefügt

- **Teilungen schon vor der Abfahrt planen.** „Hier teilen“ an einem Wegpunkt legt Gruppe, Fahrzeuge, Ziel und Treffpunkt fest. Der
  Konvoi und jede Gruppe bekommen ihre Strecke, und der Zeitplan rechnet das Warten am Treffpunkt ein. Marschbefehl, Word-Vorlage,
  Roadbook und GPX nennen beides. Unterwegs fragt ConvoyPlan am Teilungs- und am Treffpunkt nach und teilt mit einem Klick.
- **Automatisch teilen und zusammenführen.** Als Schalter je Konvoi: geteilt wird, sobald ein vorgemerktes Fahrzeug eindeutig abgebogen
  ist, zusammengeführt, wenn alle am Treffpunkt stehen. Eine Teilung lässt sich eine Stunde lang zurücknehmen.
- **Foto-Link und Presse sehen alle Konvois bis jetzt.** Die Karte zum Ort wählen zeigt auch Gruppen und die übrigen Konvois der
  Aktionsseite; ein Foto von deren Weg steht dann bei ihnen. „Ort ändern“ endet nicht mehr an der öffentlichen Strecke. Der
  Presse-Link verrät damit, wo die Konvois gerade sind: nicht weitergeben, bei Verlust sperren. Die Aktionsseite bleibt verzögert.

### Behoben

- **„Ort ändern“ legt Fotos frei auf die Strecke.** In der Nähe von Halten und in Funklöchern sprang die Nadel kilometerweit weg.
  Jetzt ist die ganze Linie wählbar, und das Foto liegt auf der Aktionsseite genau dort. Nur direkt auf einem Halt bleibt es
  versetzt. Schon verschobene Fotos bei Bedarf noch einmal setzen.
- **Fähren für Verbände über 3,5 t.** Wo Pkw- und Lkw-Spuren am Anleger getrennt eingetragen sind (Kamenari–Lepetane in der Bucht
  von Kotor), kam ein Lkw-Verband nicht auf die Fähre, und die Route führte außen herum. Bestehende Routen neu berechnen.

## [2026.12.36] – 2026-12-28

### Hinzugefügt

- **Gruppen wieder zusammenführen.** Ein geteilter Konvoi lässt sich in einem Schritt zurückholen, auch während der Fahrt: mit
  Treffpunkt, neuem Ziel („zurück zum Start“) und wahlweise der Marschfolge von vor der Teilung. Eine Stunde lang geht es rückgängig.
  Auf der Aktionsseite bleiben Strecke, Fotos und Ziel der Gruppe stehen, und in der Bilanz zählt jeder Lkw und Kilometer einmal.
- **„Ort ändern“ zeigt die Wege aller Konvois der Seite.** Ein Foto lässt sich so auf den Weg einer Gruppe legen, auch wenn es über
  den Foto-Link des ursprünglichen Konvois kam. Es steht danach bei der Gruppe.

### Behoben

- **Aktionsseite: Bei einer Rast auf dem Rückweg verschwindet der Hinweg nicht mehr aus der Linie.** Sie wurde bis zu der Stelle
  gekürzt, an der der Konvoi auf dem Hinweg am Rastplatz vorbeikam.

## [2026.12.35] – 2026-12-28

### Hinzugefügt

- **Abgeschlossene Meldungen werden nach zwölf Monaten gelöscht**, samt Bildschirmfoto. Gezählt wird ab der letzten
  Bearbeitung, offene Meldungen bleiben. Die Frist steht in `RETENTION_FEEDBACK_DAYS`, `0` schaltet sie ab. Das gilt
  ab dem Update auch für ältere Meldungen.

### Behoben

- **Aktionsseite: Wird ein Konvoi erst nach der Ankunft geteilt, fehlt der Gruppe die Strecke ab dem Abzweig nicht mehr.**
- **Aktionsseite: „Ziel genau zeigen“ führt die Strecke auch dann bis zum Zielpunkt, wenn erst nach der Ankunft geteilt wurde.**
- **Aktionsseite: Nach einem Funkloch bis ans Ziel fehlt die Strecke nicht mehr.** Meldete sich das gezeigte Fahrzeug erst am
  Ziel wieder, endete die Linie dort, wo der Empfang abriss, auch wenn ein anderes Fahrzeug den ganzen Weg aufgezeichnet hatte.
  Jetzt folgt sie dessen Weg, sonst der geplanten Route. Wo die Lkw am Ziel stehen, verrät sie weiterhin nicht.

## [2026.12.34] – 2026-12-28

### Hinzugefügt

- **Fehler und Wünsche aus der Begleit-App melden.** Besatzungen melden jetzt ohne Konto, der Tracking-Link genügt. Die
  Meldung steht wie jede andere unter „Meldungen" und geht von einer selbst gehosteten Instanz auch an den Hersteller.
  Braucht eine App-Fassung mit dem Eintrag „Fehler oder Wunsch melden" in den Einstellungen.
- **Konvoi teilen.** Fährt ein Teil des Konvois woanders hin, wird daraus vor, während oder nach der Trennung eine eigene
  Gruppe mit eigenem Ziel, eigener Route, eigenem Zeitplan und eigenen Alarmen. Der Fahrer-Link gilt für alle weiter, das Senden
  läuft ohne Unterbrechung durch. Fahrzeuge lassen sich zwischen den Gruppen verschieben. Auf der Aktionsseite
  bekommt die Gruppe ein eigenes Ziel und ein eigenes „Angekommen". Eine ältere Begleit-App sendet richtig, zeigt
  aber bis zum Update die Route des ursprünglichen Konvois.
- **Tracking-Ansicht: Umschalter zwischen Konvoi und Gruppen**, mit Punkt, solange nebenan ein Alarm offen ist.

### Behoben

- **Planung: Unterkonvois stehen in der Liste jetzt eingerückt unter ihrem Konvoi.** Die Angabe dazu fehlte in der Antwort des Servers.
- **Fahrer-Link sperren trennt nur noch die Geräte dieses Links.** Bisher flogen alle Verbindungen des Konvois heraus.

## [2026.12.33] – 2026-12-28

### Behoben

- **Aktionsseite: Am genau gezeigten Ziel fehlen die letzten Kilometer nicht mehr.** Mit „Ziel genau zeigen" stand der
  Konvoi nach der Ankunft am Zielpunkt, die Strecke endete aber zehn Kilometer davor. Jetzt reicht sie bis 4 km an den
  Zielpunkt, der Rest ist gestrichelt. Wo die Lkw wirklich parken, zeigt sie weiter nicht.
- **Aktionsseite: Teilt sich der Konvoi, zeigt die Karte den Teil, der zum Ziel fährt.** Bog das Spitzenfahrzeug
  unterwegs ab, folgte ihm die Seite auch dann, wenn andere der geplanten Route bis ans Ziel folgten. Jetzt vertritt den
  Konvoi, wer auf der Route weitergefahren ist. Biegen mehr Fahrzeuge ab, als weiterfahren, gilt es als Umleitung,
  bis eines das Ende der Route erreicht.
- **Aktionsseite: „Ziel genau zeigen" gilt auch für eine freigegebene Bilanz.** Wer den Haken nach der Freigabe
  herausnahm, bekam nur den Zielpunkt wieder grob; Fotos vom Ziel zeigten weiter den genauen Ort. Jetzt folgen sie
  dem Haken, auch in schon freigegebenen Bilanzen.
- **Koordinaten in der Adresssuche.** Wer `42.08748, 19.50783` eingab, bekam „liegen nur außerhalb des
  Kartengebiets", auch wenn das Land freigeschaltet war. Die Suche nimmt jetzt genau diesen Punkt,
  auch in Grad, Minuten und Sekunden, und fragt dafür keinen Anbieter.

## [2026.12.32] – 2026-12-28

### Hinzugefügt

- **Aktionsseite: „Ziel genau zeigen".** Der Zielort lag auf der öffentlichen Karte immer in der Mitte eines Feldes von
  rund 11 km. Auf Wunsch steht er jetzt genau am eigenen Zielpunkt. Nach der Ankunft
  stehen dann auch Konvoi und Fotos dort. Standard ist aus, das Ziel aus der Planung bleibt grob.
- **Fähre und Autozug auch im Fahrer-Link und Lese-Link.** Fahrzeuge an Bord stehen dort jetzt wie in der Tracking-Ansicht
  geschätzt auf der Fährlinie, mit Ankunft und ohne falsche „Funkstille". Meldet sich eines 15 Minuten nach der
  Ankunft noch nicht, erscheint „Überfahrt überfällig". Dasselbe zeigt der Reiter „Karte" der Begleit-App;
  ihre Fahrzeugliste braucht dafür eine neue App-Fassung.

### Geändert

- Backend: `fastapi` 0.169.0. Build-Werkzeuge des Frontends: `postcss` 8.5.35, `serialize-javascript` 7.1.6.

### Behoben

- **Aktionsseite: „Angekommen" gilt jetzt am geplanten Ziel.** Ohne eigenen Zielpunkt zählte bisher nur der letzte
  Wegpunkt: An einem Tankhalt stand „Angekommen", am echten Ziel „Macht Pause". Jetzt gilt das 🏁 Ziel aus der Planung,
  und nur ohne eines der letzte Wegpunkt. Bei einer Rundfahrt steht „Angekommen" erst nach der Rückkehr, nicht schon bei
  der Abfahrt. Soll dort die Ankunft beim Empfänger zählen, braucht der Konvoi einen eigenen Zielpunkt; das Formular
  weist darauf hin.

## [2026.12.31] – 2026-12-28

### Hinzugefügt

- **Tracking auf Fähre und Autozug.** Auf See und im Autozug kommt kein GPS an; die Fahrzeuge blieben am Hafen stehen und
  lösten „Funkstille" aus. Die Tracking-Ansicht zeigt sie jetzt **geschätzt nach Fahrplan** auf der Fährlinie, deutlich
  gekennzeichnet, ohne Fehlalarm und mit erwarteter Ankunft. Eine echte Position gewinnt immer. Bleibt ein Fahrzeug nach der
  Ankunft stumm, kommt ein Hinweis.
- **Fahrplan je Überfahrt** (Planung → Route → Fähren, und in der Tracking-Ansicht): Fähre oder Autozug, Name, Schiff, MMSI,
  Abfahrt, Ankunft. Die Führung kann je Fahrzeug „an Bord" oder „nicht an Bord" eintragen.
- **Aktionsseite:** Während der Überfahrt steht der Konvoi auf See statt auf einem Parkplatz vor dem Hafen. „Auf der Fähre"
  als Text zeigt erst eine neuere Fassung des EventTrackers.

### Geändert

- **Aktionsseite: Videos dürfen jetzt fünf Minuten lang sein** statt 60 Sekunden, über Telegram, WhatsApp und
  Foto-Link. Damit die Datei für Zuschauer unter 25 MB bleibt, sinkt über zwei Minuten die Bildqualität, ab etwa drei
  Minuten auf 540p. Telegram gibt dem Bot weiterhin höchstens 20 MB je Video; größere gehen über den Foto-Link.

## [2026.12.30] – 2026-12-27

### Geändert

- **Foto-Link: Den Ort wählt man jetzt unter einer festen Nadel.** Karte schieben, bis die Stelle unter der Nadel liegt,
  dann übernehmen; das zusätzliche Antippen entfällt. Zur Orientierung zeigt die Karte die Strecke des Konvois und einen
  Hinweismarker dort, wo er zur Aufnahmezeit war, oder am GPS-Ort des Fotos. Presse-Link und Org-Admin nutzen dieselbe
  Karte und zeigen weiter nur die öffentliche Strecke.
- **Foto-Link: Wer den QR-Code hat, sieht damit, wo der Konvoi gerade ist.** Die Karte zeigt Fahrern die Strecke ohne
  Verzögerung, weil Fotos entstehen, bevor die öffentliche Strecke dort ankommt. Das gilt auch für schon verteilte Links,
  solange sie Fotos annehmen. Ist einer in falsche Hände geraten, vor dem Update im Org-Admin ersetzen. An der
  Aktionsseite und ihrer Verzögerung ändert sich nichts.

## [2026.12.29] – 2026-12-26

### Hinzugefügt

- **Presse: Ort ändern und einzelne Bilder löschen.** Über den Presse-Link und im Org-Admin lässt sich ein wartender oder
  freigegebener Beitrag auf der Karte verschieben. Er rastet auf der schon öffentlichen Strecke ein, und früher erscheint
  dadurch nichts. Aus einer Serie lässt sich ein einzelnes Bild endgültig löschen. Beides steht im Audit-Log.

### Behoben

- **Aktionsseite: Die Strecke wird nach einem Funkloch nicht mehr zeitweise gerade.** Meldete sich das Spitzenfahrzeug
  zurück, bevor die anderen dieselbe Stelle erreicht hatten, zog die Karte eine Gerade über das ganze Funkloch, bis das
  nächste Fahrzeug dort vorbeikam. Jetzt folgt die Linie sofort dem Weg der anderen Fahrzeuge, auch wenn der Konvoi
  unterwegs auseinandergezogen wurde oder anders fuhr als geplant.

## [2026.12.28] – 2026-12-26

### Hinzugefügt

- **Foto-Link: auch Videos.** Fahrer schicken im Browser jetzt Videos bis 60 Sekunden und 200 MB. Sie gehen in Stücken
  hinaus: Reißt das Netz ab, geht es dort weiter, wo es aufgehört hat. Wie bei Telegram und WhatsApp werden sie neu
  kodiert, ohne Ort und Gerät, und erscheinen erst nach Freigabe und Verzögerung. Braucht den Dienst `medien`; ohne ihn
  bietet die Seite nur Fotos an.

### Behoben

- **Presse-Ansicht: Videos von neuen Geräten sind verdeckt**, wie schon Fotos. Bisher stand ihr Standbild offen da, und
  die Freigabe fragte nicht nach.

## [2026.12.27] – 2026-12-26

### Geändert

- **Aktionsseite: Funklöcher füllen die anderen Fahrzeuge.** Die Seite zeigt den Verlauf eines Fahrzeugs. Riss dessen
  Empfang ab, fehlten Teile der Strecke, und Fotos aus dieser Zeit lagen am letzten bekannten Ort, zum Teil weit
  daneben. Jetzt kommen dort die Positionen der Fahrzeuge hinein, die an beiden Enden der Lücke mitgefahren sind; die
  geplante Route ergänzt nur noch, wo keines Empfang hatte. Verzögerung und Schutz der Halte bleiben unverändert.

### Behoben

- **Aktionsseite: Der Konvoi fährt nicht mehr rückwärts.** Meldete sich ein Spitzenfahrzeug weit hinter den anderen
  zurück, sprang der ganze Konvoi zu ihm. Jetzt vertritt es ihn erst wieder, wenn nicht mehr als die Hälfte der anderen
  über 10 km voraus ist. Fällt es aus, übernimmt das vorderste der Marschfolge statt des zuletzt sendenden, das bisher
  jede Minute ein anderes sein konnte.

### Security

- **`docker-socket-proxy` auf den gepflegten Stand der Reihe 3.4 gehoben.** Das bisherige Image v0.5.0 trug zwölf bereits behobene CVEs der Stufe HIGH (OpenSSL, musl, busybox, pcre2, zlib) und HAProxy 3.4.2; das neue bringt HAProxy 3.4.10 und keine davon. Umgebungsvariablen und Freigaben bleiben gleich. Festgelegt per Digest, weil es keine neueren Versionstags gibt.

## [2026.12.26] – 2026-12-26

### Neu

- **Aktionsseite: Bilanz nach der Rückkehr.** Ist die Fahrt abgeschlossen, schlägt ConvoyPlan Kilometer, Länder und Tage
  vor; der Org-Admin prüft, ergänzt eigene Zahlen und einen Dank, wählt Fotos und veröffentlicht. Dieselbe Adresse zeigt
  dann die Bilanz statt des Live-Stands, auch wenn der Positionsverlauf längst gelöscht ist. Sie braucht den
  EventTracker ab 1.11.0; ein älterer zeigt weiter Strecken und Fotos. Migration `0103`.

## [2026.12.25] – 2026-12-26

### Geändert

- **Aktionsseite: Funklöcher folgen der Straße.** Fehlen unterwegs Positionen, zog die Karte eine Gerade quer durchs
  Gelände. ConvoyPlan liefert für solche Stücke jetzt die geplante Route mit, geglättet und ohne Abstecher zu geplanten
  Halten. Zu sehen ab EventTracker 1.10.0.

## [2026.12.24] – 2026-12-26

### Behoben

- **Aktionsseite: Der gezeigte Pausenort springt nicht mehr.** Hörte das Spitzenfahrzeug während einer Pause auf zu
  senden, rückte ein anderes Fahrzeug nach, und der versetzte Ort wurde neu ausgewürfelt: Der Konvoi sprang um bis zu
  50 km, und zwei Orte für denselben Halt grenzten ihn ein. Fahrzeuge, die gemeinsam halten, teilen sich jetzt einen
  Pausenort. Auch langsames Umparken auf dem Rastplatz verschiebt ihn nicht mehr.

## [2026.12.23] – 2026-12-26

### Sicherheit

- `aiosmtplib` 5.1.5: STARTTLS prüft das Zertifikat immer gegen einen Hostnamen, und ein Anzeigename, der wie eine
  Adresse aussieht, wird nicht mehr als Empfänger oder Absender gelesen. ConvoyPlan war nach Prüfung des Mailversands
  von beidem nicht betroffen; das Update ist Vorsorge.

### Geändert

- **Aktionsseite: Strecke ohne Lücke während der Pause.** Hält ein Konvoi, endet die gefahrene Linie zum Schutz vor dem
  Halt. Das Stück bis zum gezeigten Ort liefert ConvoyPlan jetzt aus der geplanten Route mit, geglättet und ohne
  Abstecher zu geplanten Halten. Zu sehen ab EventTracker 1.8.0.
- Backend: `fastapi` 0.168.5.

## [2026.12.22] – 2026-12-26

### Behoben

- **Prognose im Zeitplan der Tracking-Ansicht.** Bisher galt eine einzige Verspätung für alle Wegpunkte, gerechnet ohne
  Halte: Nach der ersten Pause stand der Konvoi „hinter Plan“, obwohl er pünktlich war. Jetzt rechnet die Prognose den
  Plan ab der Spitze des Verbands durch, mit Haltezeiten, festen Abfahrten und Fähren, und nennt je Wegpunkt und für das
  Ziel eine eigene Ankunftszeit. Sie läuft alle paar Sekunden mit und zeigt, von wann die Position stammt, auf der sie
  beruht. Hat der Browser die Ankunft an einem Halt nicht gesehen, gilt dort die geplante Abfahrt.

## [2026.12.21] – 2026-12-26

### Neu

- **Presse gibt Fotos aus Foto-Link und WhatsApp privat in Telegram frei.** Je Aktionsseite zuschaltbar (Standard aus):
  Eingetragene Presseleute bekommen wartende Beiträge als Karte im Privatchat mit dem Bot, mit Bild und Knöpfen, nie in
  der Gruppe. Dann gehen auch ungeprüfte Fotos an Telegram; die Fahrer lesen das vorher. Wer per WhatsApp schon
  verbunden ist, schickt dafür noch einmal `verbinden CODE`. Abstellen je Person mit `/karten aus`. Migration `0102`.
- **Foto-Link: Fotos zur Aktionsseite per QR-Code.** Fahrer scannen einen QR-Code, wählen Fotos aus und schicken sie im
  Browser ab, ohne App, Konto oder Telefonnummer. Weder Telegram-Bot noch Meta-Konto ist nötig; beide Wege laufen
  daneben weiter. Den Link legt der Admin je Konvoi unter *Aktionsseiten → Fotos von unterwegs* an und druckt ihn aus.
  Migration `0101`.
- **Fotos liegen dort, wo sie entstanden sind.** Beim Foto-Link zählen Ort und Uhrzeit aus dem Foto; fehlen sie oder
  stimmen sie nicht, setzt der Fahrer sie selbst. Die Koordinate wird nicht gespeichert. Öffentlich wird ein Foto
  weiterhin erst nach Freigabe und Verzögerung, und was an einem Halt abgeschickt wird, erst nach der Weiterfahrt.
- **Schutz, falls Fremde den QR-Code haben.** Neue Telefone dürfen nur zwei wartende Beiträge haben, ihre Bilder sind für
  die Presse verdeckt. Einzelne Geräte lassen sich sperren, ein Link mit einem Klick ersetzen.

### Geändert

- Die Zeile des Telegram-Bots über wartende Beiträge zählt WhatsApp und Foto-Link zusammen und kommt auch ohne WhatsApp.
- Kommt ein Foto eines Albums erst nach der Freigabe an, wird daraus ein eigener Beitrag, der wieder auf die Presse
  wartet. Bisher hängte es sich ungeprüft an den freigegebenen an (Telegram und WhatsApp).

## [2026.12.20] – 2026-12-25

### Neu

- **Erinnerung zur Abmarschzeit.** Ist die Startzeit erreicht und der Konvoi noch in Planung, erscheint bei Admins und
  Planern in der Planung und in der Tracking-Ansicht ein Hinweis mit Knopf zum Aktivieren. Wer das Aktivieren bisher
  vergaß, merkte erst unterwegs, dass Tracker, Fahrtaufzeichnung und Aktionsseite schweigen.
- **Konvoi zur Startzeit automatisch aktivieren.** Je Konvoi zuschaltbar, Standard aus; nach dem Update wird also kein
  Konvoi von selbst aktiv. Der Schalter gilt für eine Abfahrt: Verschiebt sie sich, vorher die Startzeit ändern. Auch
  über API und MCP (`auto_aktivieren`). Migration `0100`.
- **Schnee bleibt liegen.** Schneit es (Advent und Winter), sammelt sich der Schnee in Planung, Org-Admin und
  Admin-Bereich auf Karten, Knöpfen und Feldern und wird mit der Zeit höher. Bedienen lässt sich alles wie sonst, die
  Landkarte bleibt frei. Auf Fahrer-Link, Tracking-Ansicht und Share-Link schneit es weiterhin nicht. Aus geht es wie
  bisher über den Saison-Knopf; bei reduzierter Bewegung schneit es gar nicht.

### Geändert

- Medien-Container: `ffmpeg` 9.1. Frontend: `vite` 8.4.6. Beides keine Sicherheitsupdates.
- Wiki: Kartenpunkte in Apple Karten und Google Maps öffnen.

## [2026.12.19] – 2026-12-24

### Neu

- **Punkte aus der Karte in Apple Karten oder Google Maps öffnen, auch am Telefon.** Die Blase an Wegpunkten und
  Fahrzeugen hat dafür zwei Knöpfe (auf Android nur Google Maps). In der Kartenansicht der Begleit-App öffnet langes
  Drücken auf eine freie Stelle dasselbe Menü wie der Rechtsklick in der Planung. Übergeben werden aus Blase und
  Begleit-App nur Koordinaten, weder Name noch Route.

### Behoben

- **Beispiele in leeren Feldern sahen aus wie Eingaben.** In den weißen Dialogen (Fahrzeug, Marschverband, Marschbefehl,
  Teilen) standen Platzhalter wie „z. B. GW-L 1" fast schwarz da. Sie sind jetzt heller und bleiben gut lesbar.

### Geändert

- **Handbücher auf dem Stand von 2026.12.18.** Anwender-, Betriebshandbuch und das Heft zur Begleit-App.
- Backend: `mcp` 2.4.1. Frontend: `@sveltejs/kit` 3.7.0, `@sveltejs/adapter-node` 6.0.8.

## [2026.12.18] – 2026-12-23

### Neu

- **Autobahn: Baustellen und Sperrungen.** Nach jeder Routenberechnung vergleicht ConvoyPlan die Meldungen der
  Autobahn GmbH mit dem breitesten und dem schwersten Fahrzeug im Verband. Genannt wird, was auf der Strecke, in
  Fahrtrichtung und zur geplanten Durchfahrt gilt: zu enge oder zu schwach belastbare Baustellen, dazu gesperrte
  Fahrbahnen, Auf- und Abfahrten. Zu sehen im Reiter Route, im Marschbefehl (PDF und Word-Vorlage, Liste
  `baustellen`) und im Roadbook. Nur eine Warnung, die Route weicht nicht von selbst aus, und nur für
  Bundesautobahnen. Migration `0098`.
- **Neues Fahrzeugfeld „Breite mit Spiegeln".** Bestehende Fahrzeuge haben noch keine; bis sie eingetragen ist, meldet
  die Baustellenprüfung „Fahrzeugmaß fehlt". Gemeint ist die Breite mit ausgeklappten Spiegeln, nicht die aus dem
  Fahrzeugschein.
- **Fahrzeuge in einem eigenen Dialog, mit Vorlagen.** Anlegen und Bearbeiten laufen nicht mehr in der Seitenleiste.
  Vorlagen für Pkw, Mini-Bus, 7,5 t, 16 t und 40 t füllen Maße und Gewichte mit Richtwerten vor.
- **Halt über eine feste Abfahrtszeit festlegen.** Statt der Haltezeit in Minuten lässt sich an einem Wegpunkt
  „weiter am 24.12. um 07:00" eintragen. Die Abfahrt bleibt stehen, wenn sich die Ankunft verschiebt, und die
  Haltezeit folgt daraus; kommt der Verband erst danach an, steht dort „zu spät". Auch über MCP (`abfahrt_fest`).
  Migration `0099`.

### Geändert

- **Schrift in beiden Designs besser lesbar.** Graue und farbige Schrift, Platzhalter und die Hinweise zur Route
  erreichen einen Kontrast von mindestens 4,5:1, ebenso weiße Schrift auf grünen Knöpfen und Bannern. Im hellen Design
  waren die Adressfelder für Start, Ziel und Wegpunkte weiß auf weiß. Fehlermeldungen sind jetzt immer rot, auch bei
  blauem Branding.

### Behoben

- **Eine geänderte Haltezeit steht sofort im Zeitplan.** Bisher zeigten die Wegpunkte die alten Zeiten bis zur nächsten
  Routenberechnung, während die Ankunft am Ziel die Änderung schon enthielt.
- **„Neuer Marschverband" am Telefon.** Der Dialog öffnete sich hinter der Seitenleiste.
- **Ausfälle der Autobahn-API werden gemeldet.** Bisher sah „nicht abrufbar" aus wie „nichts gemeldet".

### Sicherheit

- Backend: `mcp` 2.4.0 (weist unter anderem doppelte `Host`- und `Origin`-Header ab), `fastapi` 0.168.4, `setuptools` ab
  84.1.0 (GHSA-xmj3-9gf7-h52w, betrifft nur Windows, das Image war nicht betroffen).
- Frontend: `svelte` 5.63.0, `vite` 8.4.5, `maplibre-gl` 6.23.1.

## [2026.12.17] – 2026-12-22

### Neu

- **Eigener Zusatz zur Begrüßung in Telegram.** An der Aktionsseite lässt sich ein Text hinterlegen
  (*Zusatz zur Begrüßung in Telegram*, höchstens 1000 Zeichen), den der Bot unter die Begrüßung neuer
  Mitglieder und unter die angeheftete Anleitung setzt — etwa Treffpunkt, Ansprechpartner oder Funkkanal.
  Er ergänzt den festen Text, ersetzt ihn nicht: Der Hinweis, dass Fotos öffentlich werden können, bleibt.
  Nur intern, nicht auf der öffentlichen Seite. Migration `0096`.
- **Die angeheftete Anleitung bleibt aktuell.** Ändern sich Zusatz, Titel oder Verzögerung der Seite, bearbeitet
  der Bot seine Anleitung in der Gruppe binnen etwa einer Minute. Für Gruppen, die ab dieser Fassung verbunden
  werden; ältere einmal neu verbinden.

### Behoben

- **Aktionsseite: Ein Konvoi in Planung macht keine „Pause" mehr.** Sendeten Fahrzeuge schon vor der Abfahrt, zeigte
  die öffentliche Seite „Macht Pause" samt grobem Standort. Jetzt gilt der Konvoi bis zum Aktivieren als noch nicht
  losgefahren, ohne Position, Strecke und Fotos; Punkte von davor erscheinen auch danach nicht. **Zur Abfahrt den
  Konvoi aktivieren** — wer ihn in Planung losfahren lässt, sieht auf der Seite nichts. Schon aktive Konvois zeigen
  ihren Verlauf wie bisher. Migration `0097`.
- **Der Updater verschwand nach einem Update und kam nicht wieder.** Damit standen auch Sicherungen aus dem
  Portal, der tägliche Zeitplan und automatische Updates still. Zwei Fehler im Host-Watchdog: Er konnte den
  neuen Updater-Container abräumen, während Docker ihn gerade austauschte, und einen fehlenden Updater
  erkannte er nicht („unbekannter Status … missing — keine Aktion“). Beides ist behoben, und der Updater
  wiederholt einen gescheiterten Neustart jetzt selbst. Das Watchdog-Skript auf dem Host ersetzt erst der
  nächste Lauf des Installers (`--update`).
- **Rastplatz-Import mit eigener Overpass-Instanz.** „Aus OpenStreetMap übernehmen“ brach ohne öffentlichen Server in
  `OVERPASS_URLS` ab, auch wenn die eigene Instanz das Land kennt. Liegt das Land ganz in der geladenen Region, fragt
  der Import jetzt die eigene Instanz; sonst nennt die Meldung den Ausweg (`--overpass-fallback`).
- **Die Deinstallation entfernt den Image-Aufräumer.** `uninstall.sh` ließ `convoyplan-image-prune.timer` und
  `.service` stehen: Der Timer räumte weiter Images auf dem ganzen Docker-Host auf oder scheiterte täglich, wenn sein
  Skript mit `--delete-data` gelöscht war. Wer schon deinstalliert hat, entfernt ihn von Hand
  (Wiki „Installation und Setup“, „Deinstallation“).

### Sicherheit

- **Updater: cosign 3.1.7.** Behebt CVE-2026-116591 (DoS in `klauspost/compress`); die Ausnahme in `.trivyignore`
  entfällt. Neu ausgenommen ist CVE-2026-97050 (DoS in Gos `encoding/json`) in cosign, Compose und Buildx: Eine Fassung
  mit Go 1.27.5 gibt es für keines der drei, Wiedervorlage 2027-01-16.
- **CI: CVE-2026-137940 in Pillow befristet ausgenommen.** Betroffen ist nur `ImageMath`, das ConvoyPlan nicht benutzt.
  Pillow 13.1.0 mit dem Fix ist noch nicht erschienen, Wiedervorlage 2027-01-16.
- Backend: `starlette` 1.11.2 (prüft beim Ausliefern die bereits geöffnete Datei), `webauthn` 3.1.0 (strengere
  Attestierung; bestehende Passkeys gelten weiter), `fastapi` 0.168.3, `uvicorn` 0.58.0, `python-multipart` 0.0.37.
- Frontend: `maplibre-gl` 6.23.0.

## [2026.12.16] – 2026-12-16

### Sicherheit

- **rclone für die Kopie außer Haus auf 1.76.1.** Das Image in `scripts/offsite.sh` (`RCLONE_IMAGE`, Tag und Digest)
  folgt keiner Dependabot-Regel und wurde von Hand gehoben. 1.76.1 bringt Go 1.27.5 (u. a. CVE-2026-97053,
  CVE-2026-97054) und `pkg/sftp` 1.13.13 (GHSA-2cq8-f6vp-3rjq) — SFTP ist eine der Ziel-Arten. Installationen bekommen
  es mit diesem Release, weil `offsite.sh` vom letzten Release auf den Host kommt.
- Backend: `fastapi` 0.168.0, `pyotp` 2.12.5.

## [2026.12.15] – 2026-12-16

### Neu

- **Speicher beim Overpass-Import einstellbar.** `OVERPASS_FLUSH_SIZE` in der `.env` (1–256, Vorgabe 16) legt fest,
  wie viel der Import im Arbeitsspeicher sammelt, bevor er schreibt. Auf Servern mit wenig freiem RAM senkt `8` die
  Spitze beim ersten Aufbau. Ungültige Werte fallen mit Warnung auf 16 zurück.
- **Alte Docker-Images werden täglich aufgeräumt.** Der Installer richtet einen systemd-Timer ein
  (`docker-image-prune.sh`), der ungenutzte Images älter als sieben Tage entfernt; jüngere bleiben für ein Rollback
  liegen. Bestehende Installationen bekommen ihn mit dem nächsten Installer-Lauf.

### Behoben

- **Ein Update bricht den Overpass-Import nicht mehr ab.** Solange die eigene Overpass-Instanz ihre Datenbank baut,
  nimmt der Updater den Dienst aus dem Deploy und zieht ihn danach nach (höchstens 24 h, `OP_IMPORT_GRACE`). Vorher
  begann der Import nach jedem Update von vorn. Wirkt ab dem Update **nach** diesem Release, weil jedes Update noch der
  installierte Updater fährt — wer es sofort will, ersetzt ihn vorher mit `scripts/updater-ersetzen.sh`.

### Sicherheit

- **Backend-Image:** `passwd`/`login.defs` auf 1:4.17.5-0+deb13u1 (CVE-2026-150246); der Bau scheitert, wenn eine
  ältere Fassung im Image landet.
- **Updater-Image:** fünf Go-CVEs in cosign, Compose und Buildx (CVE-2026-97044, -97047, -97048, -97049, -97053) sind
  mit Begründung in `.trivyignore` vermerkt — eine Fassung mit Fix gibt es upstream noch nicht; Wiedervorlage
  2027-01-16.
- `softprops/action-gh-release` 3.0.6.

## [2026.12.14] – 2026-12-16

### Neu

- **Eigene Overpass-Instanz (optional).** Brücken ohne Höhenangabe, Tankstellen und Sperrungen lassen sich aus einer
  eigenen OpenStreetMap-Abfrage beantworten statt vom öffentlichen Overpass-Server. Der neue Dienst `overpass` baut
  seine Datenbank aus derselben PBF-Datei, die GraphHopper geladen hat, und hält sie stündlich mit Diffs aktuell.
  Standardmäßig ruht er (`OVERPASS_LOCAL=false`); eingeschaltet wird er im Installer (`--overpass`) oder in der
  `.env`. Gefragt wird er nur, solange seine Datenbank zur aktiven Kartenregion passt; während des ersten Aufbaus
  oder nach einem Regionswechsel geht die Anfrage an die öffentlichen Server in `OVERPASS_URLS` oder antwortet mit
  einem klaren Hinweis statt mit „nichts gefunden“. Neues siebtes Image `overpass`. Anleitung: Wiki,
  „Installation und Setup“, Abschnitt „Eigene Overpass-Instanz“.

### Behoben

- **Overpass-Antwort 502 wird wiederholt.** Der öffentliche Overpass-Server antwortet unter Last oft mit 502; die
  Brückensuche, Tankstellen, Sperrungen und der Rastplatz-Import aus OpenStreetMap fragten dann nicht erneut und
  meldeten „abgelehnt“. 502 gilt jetzt wie 429/503/504 als „besetzt“ und wird nach einer Pause erneut gefragt.

- **Überholte Meldung über Nahfunk ist keine Ablehnung mehr.** Kommt eine Fahrer-Meldung über den Tracker an, nachdem
  schon eine neuere gilt, meldet der Server dem Tracker jetzt `superseded` statt „abgelehnt, server-error“. Die
  Companion-App zeigt dann „Überholt, inzwischen gemeldet: …“ und fordert nicht mehr zum erneuten Senden auf. Gilt die
  Meldung in mehreren Konvois, geht „ok“ vor „überholt“ vor „abgelehnt“.

## [2026.12.13] – 2026-12-16

### Neu

- **Wegpunkte, Start und Ziel auf der Karte ziehen.** In der Planung lassen sich die Marker greifen und verschieben;
  Loslassen speichert wie die Adresssuche und rechnet eine vorhandene Route neu, die Reihenfolge bleibt. Lehnt der
  Server ab, springt der Marker zurück. Ein Wegpunkt auf der Linie greift dabei nicht mehr zugleich die Route.

- **Mehr Angaben in der Wegpunkt-Blase.** Ein Klick auf einen Wegpunkt der Karte zeigt jetzt Art und Haltegrund,
  Platz in der Reihenfolge, Ankunft, Abfahrt, Haltedauer, Bemerkung, Zufahrtsausnahme und Koordinaten — und den
  Halte-Vermerk, wenn ein fälliger Halt darin aufgeht („zugleich Technischer Halt (WOLKE), empfohlen 30 min“). In
  Planung, Tracking-Ansicht, Fahrer- und Lese-Link, Share-Link und der Karte der Begleit-App; öffentliche Links
  bekommen dafür nur Art und Dauer der Halte.

- **Saison-Design auf der Kartenansicht als Zuschauer-Bildschirm.** `/track/<slug>/karte` zeigt ein Saison-Design,
  wenn die Adresse selbst `?saison=<id>` oder `?saison=auto` trägt — nie von selbst und nie mit `?fahrzeug=`
  (Begleit-App im Fahrzeug). Nur Tönung, Band und Partikel.

- **Zweites Telefon als GPS-Reserve.** Ein Fahrzeug kann von zwei Geräten gehalten werden; das zweite liefert nur
  Reserve-Positionen und übernimmt, wenn das erste ausfällt. In der Fahrzeugwahl steht dann „belegt (2 Geräte)".
  Meldungen tragen ihr Alter (`alter_ms`), und eine nachgeschickte, überholte Meldung löst keinen Alarm mehr aus.
  Protokoll: `docs/tracking-app-plan.md`.

## [2026.12.12] – 2026-12-15

### Neu

- **Alarme gehen im Einsatz nicht mehr unter.** Der Fahrer-Link zeigt Technischen Halt und Ausfall jetzt mit
  Banner, Ton, Vibration und Systembenachrichtigung an und führt ein Protokoll im Reiter „Fahrzeuge"; quittieren
  kann, wer einen Fahrer-Link hat. Die Meldungsliste der Tracking-Ansicht übersteht Neuladen und Funkloch.
  „🔔 Alarme einschalten" schaltet den Ton frei, das Signal ist je Gerät und Alarmart einstellbar (Ton, nur
  Vibration, aus). Der eigene Alarm tönt nicht.

- **Live-Karten zeigen nur noch die Strecke, die vor einem liegt.** Im Fahrer-Link mit gewähltem Fahrzeug und in der
  Karte der Begleit-App beginnt die Linie am eigenen Fahrzeug, sonst am Schluss des Verbands. Der Fahrer-Link kann
  wahlweise nur bis zum nächsten Wegpunkt zeichnen; in der Tracking-Ansicht lässt sich die gefahrene Strecke über das
  Kontextmenü wieder einblenden.

- **Punkte in einer Karten-App öffnen.** Neben jedem Wegpunkt und an Start und Ziel (jetzt als eigene Zeilen im
  Reiter Wegpunkte) öffnet der Knopf 🗺 OpenStreetMap, Google Maps, Apple Maps oder kopiert die Koordinaten. Apple Maps
  steht auch in jedem Ortsmenü der Karte. Gesucht wird nach Koordinaten, nie nach dem Namen.

- **Saison-Designs sind in ihrem Zeitraum von selbst an.** Beim ersten Mal je Saison erklärt eine Blase, wo man es
  abschaltet; „Nie automatisch" bringt das alte Verhalten zurück. Fahrer-Link, Tracking-Ansicht, Share-Link und
  Statusseite bleiben neutral.

- **„Keine Route gefunden" nennt den Grund — und bietet einen Ausweg.** Bisher zählte die Meldung alle Sperren auf,
  die es *sein könnten*; gemeldet war ein 12-Tonner, dessen Wegpunkt an einer Schule hinter einer 3,5-t-Grenze lag.
  Jetzt prüft ConvoyPlan Abschnitt für Abschnitt und Sperre für Sperre und nennt den unerreichbaren Punkt, die Sperre
  und ihre Stelle. Dazu drei Knöpfe: Sperre auf der Karte zeigen, Punkt an die nächste erreichbare Stelle verschieben,
  oder — mit Sondergenehmigung — eine **Ausnahme** setzen: dann wird der Punkt auf dem kürzesten Weg angefahren und auf
  demselben Weg verlassen, alle anderen Sperren gelten weiter. Nicht bei Höhe und Kartengebiet. Migration `0094`.

- **Linksabbiegen über Gegenverkehr wird angezeigt und lässt sich meiden.** Biegt die Route von einer Nebenstraße
  links über den Gegenverkehr auf eine Bundes- oder Kraftfahrstraße ab, steht die Stelle im neuen Block
  „↰ Linksabbiegen" im Reiter Route, im Marschbefehl (Word-Vorlage: Liste `linksabbieger`) und im Roadbook.
  „Meiden" speichert die Kreuzung beim Konvoi und rechnet neu — die Route nimmt dann z. B. den Anschluss mit
  Abbiegespur ein Stück weiter; danach steht einmal, was die neue Route länger dauert. Gemeldet an der Einmündung
  der Römerkesselstraße auf die B 17. Kein Neuaufbau des Routing-Graphen; bestehende Routen neu berechnen. Migration `0095`.

### Behoben

- **Ein nicht lesbarer Instanzschlüssel wird nicht mehr überschrieben.** Fehlte dem Backend die `.env` (etwa nach
  einem Update mit dem Restart-Helper bis 2026.12.10), erzeugte es bisher still einen neuen Instanzschlüssel, und
  die an den alten gebundene Lizenz v3 war verloren, auch nachdem die `.env` wieder passte. Jetzt bleibt der
  gespeicherte Wert unverändert. Bis zur Abhilfe gilt die Lizenz v3 nicht (sie lässt sich nicht prüfen), Hosting
  fällt zurück, die Instanz meldet sich nicht und aktiviert nicht. Das Portal sagt unter System → Lizenz
  „Instanzschlüssel nicht lesbar“ und nennt die `.env` als Abhilfe. Mit ihr gilt dieselbe Lizenz wieder, ohne
  Neuausstellung. Einen neuen Schlüssel gibt es nur noch als bewussten Schritt eines Superadmins (Bestätigung
  `NEU ERZEUGEN`, Audit `license.instanzschluessel_neu`). Der alte Wert bleibt dabei in der Datenbank.

- **„Fahrt wird aufgezeichnet" stimmt nach einem Funkloch.** Wurde die Aufzeichnung umgeschaltet, während ein
  Gerät keinen Empfang hatte, fehlte der Hinweis nach dem Wiederverbinden oder blieb stehen, obwohl nichts mehr
  aufgezeichnet wurde: Der Live-Kanal meldete nur künftige Änderungen. Jetzt schickt der Server jeder Verbindung mit
  Gerätekennung (Begleit-App, Fahrer-Link) beim Aufbau den gespeicherten Stand, auch „aus". Schaltet die Führung
  genau währenddessen um, gewinnt ihr Umschalten.

- **Die Karte in der Begleit-App bewegte sich nicht.** Die Kartenansicht `/track/<slug>/karte` zeigte die
  Fahrzeuge nur an der Stelle, an der sie beim Öffnen standen: Sie verwarf jede Nachricht des Live-Kanals mit
  `type`, und der Server schickt Positionen als `type: "position"`. Jetzt kommen sie an. Der Test schickte die
  Position ohne `type` und lief deshalb grün.

### Hinweis

- **Vor dem Update von 2026.12.10 oder älter: erst den Updater tauschen.** Das Update fährt der alte Updater, und
  dessen Restart-Helper (ohne `--no-deps`, ohne `.env`) erzeugt am Ende das Backend ohne `MFA_ENCRYPTION_KEY` neu.
  Neu: `scripts/updater-ersetzen.sh` ersetzt vom Host aus nur den Updater (Signatur geprüft vom alten Updater,
  danach geprüft, dass Backend und Datenbank unverändert sind), danach läuft das reguläre Update. Anleitung: Wiki,
  „Auto-Updater“, „Update von 2026.12.10 oder älter“.

## [2026.12.11] – 2026-12-14

### Neu

- **Lkw-Verbote und Anliegerstraßen werden gemieden.** Bisher kannte die Routenberechnung weder Lkw-Durchfahrtsverbote
  (`hgv=no`) noch „Anlieger frei" (`motor_vehicle=destination`) — ein 12-Tonner fuhr wie ein Pkw mit Höhen- und
  Gewichtssperre, gemeldet bei einer Sammeltour über die TÖL 5 und durch die Altstadt von Murnau. Jetzt sperrt die
  Route Lkw-Verbote, sobald das schwerste Fahrzeug mehr als 3,5 t wiegt, und meidet „Lkw-Verbot, Anlieger frei"
  sowie Anlieger-, Liefer- und Privatwege für jeden Verband. Was sich nicht umfahren ließ (meist die Zufahrt zu
  einem Wegpunkt), steht im neuen Block „Lkw-Verbote und Zufahrt", im Marschbefehl (auch als Liste `durchfahrtsverbote` in der Word-Vorlage) und im Roadbook. **Der
  Routing-Graph wird beim Update einmal neu gebaut**; bis dahin wird ohne die neuen Regeln geroutet. Bestehende
  Routen neu berechnen.

- **Fahrtaufzeichnung: gefahrene Strecke neben der geplanten.** Je Konvoi lässt sich „Fahrt aufzeichnen“
  zuschalten; dann speichert die Instanz die tatsächlich gefahrene Strecke jedes Fahrzeugs (ausgedünnt, aus
  Fahrer-Link, App und Tracker) und friert die Route ein, die dabei galt — bei einer Umplanung unterwegs als neue
  Fassung. Planung und Tracking zeigen beides übereinander, dazu Abweichungen (über 300 m auf mindestens 1 km), Halte
  und Lücken; Export als GPX und als PDF-Fahrtbericht. Fahrer-Link und Tracking sagen „Fahrt wird aufgezeichnet“.
  Ohne Schalter wird nichts gespeichert; gelöscht wird nach einer Frist je Organisation (Standard 90 Tage, im
  Org-Admin 7–730). Lesen und Exportieren nur Admin und Planer, Löschen nur Admin. Anleitung: Wiki,
  „Konvoi-Planung“.

- **Kartenansicht für die Begleit-App.** Unter `/track/<slug>/karte` liefert die Instanz nur die Karte eines
  Konvois: Route, Wegpunkte, Fahrzeuge live und drei Ausschnitte (Route, Konvoi, eigenes Fahrzeug per
  `?fahrzeug=`). Die Seite liest nur und belegt kein Fahrzeug, damit sie im WebView der App nicht mit deren
  Belegung konkurriert. Anleitung: Wiki, „Live-Tracking".

- **Presse-Link: Beiträge ohne Konto freigeben.** Der Org-Admin legt unter Aktionsseiten → Fotos von unterwegs
  einen Link mit Namen und Ablauf an (einmal sichtbar, mit Kopieren-Knopf und QR-Code). Wer ihn öffnet, sieht die
  wartenden Beiträge der Seite — Fotos, Videos, Links aus jedem Kanal — und kann freigeben, ablehnen, den Text ändern,
  terminieren und zurückziehen, auch am Telefon. Gesperrte Links wirken sofort; der Link gilt auch nach Ende der Seite
  noch bis zu sieben Tage, damit die Presse zurückziehen kann. Optional meldet eine Mail (höchstens alle 15 Minuten,
  nur Zahlen je Konvoi, bewusst ohne Link), dass Beiträge warten; sie braucht den SMTP-Versand der Instanz. Betreiber:
  Das Token steht im Pfad der Adresse und gehört nicht in Zugriffslogs von Proxy oder CDN. Anleitung: Wiki,
  „Presse-Link".
- **WhatsApp als zweiter Eingang für Fotos von unterwegs.** Fahrer ohne Telegram schicken Fotos, Videos (bis
  60 Sekunden) und Links an die WhatsApp-Business-Nummer der Organisation (Cloud API von Meta, direkt, ohne
  Zwischenanbieter). Der Org-Admin trägt Nummer und Zugang in einer neuen Karte ein, trägt Callback-URL und
  Prüftoken bei Meta ein und erzeugt je Konvoi einen Link mit QR-Code (24 Stunden gültig, für mehrere Fahrer);
  der Fahrer tippt, sendet `verbinden CODE` und ist verbunden, `stopp` trennt. Beiträge durchlaufen dieselbe
  Verarbeitung wie die aus Telegram (Bilder ohne GPS, Videos über `medien`, Links bereinigt, Verzögerung,
  Platzierung, Tagesgrenzen je Konvoi und Kanal); Bilder innerhalb von 30 Sekunden sind ein Beitrag. Freigegeben
  wird im Browser (Presse-Link oder Org-Admin), wo jeder Beitrag nun ein Abzeichen „Telegram“ oder „WhatsApp“
  trägt; in einer Telegram-Gruppe des Konvois nennt der Bot höchstens alle 15 Minuten die Zahl wartender
  WhatsApp-Beiträge — ohne Foto, Text, Namen oder Knöpfe. Wird ein Beitrag öffentlich, sagt die Nummer es dem
  Fahrer, sofern seine letzte Nachricht weniger als 24 Stunden her ist (keine Vorlagen-Nachrichten).
  **Datenschutz:** Meta ist Auftragsverarbeiter; Nummern liegen nur als Hash und verschlüsselt vor, eine
  Verbindung endet spätestens 14 Tage nach der letzten Nachricht, der Webhook prüft die Signatur vor jedem
  Parsen. **Betreiber:** Die Instanz muss von außen erreichbar sein; abschaltbar mit `WHATSAPP_ENABLED=false`
  (das Aufräumen läuft weiter). Die Quelle eines Beitrags geht nicht an den EventTracker. Anleitungen: Wiki,
  „WhatsApp einrichten“ und „Fotos aus dem Konvoi posten (WhatsApp)“.

### Behoben

- **Ein Update erzeugte den Instanzschlüssel neu, die Lizenz galt nicht mehr.** Brachte ein Update ein neues
  Updater-Image, startete der Updater sich über einen Hilfscontainer neu — und Docker Compose erzeugte dabei auch
  das Backend neu, allerdings ohne die `.env` des Hosts. Ohne `MFA_ENCRYPTION_KEY` war der gespeicherte
  Instanzschlüssel nicht lesbar, ein neuer entstand, die gebundene Lizenz v3 galt nicht mehr (ebenso fehlten bis
  zum nächsten Deploy `INSTANCE_MODE` & Co.). Derselbe Neustart folgt auf „Sicherung einbinden" und den
  Verzeichniswechsel. Der Hilfscontainer startet jetzt nur noch den Updater (`--no-deps`).

### Hinweis

- **Der Routing-Graph wird beim Update einmal neu gebaut** (`hgv` und `road_access` im Graphen). Je nach Region
  dauert das wie bei früheren Neuaufbauten eine Dreiviertelstunde oder länger; bis der neue Graph steht, routet
  das Backend ohne die neuen Regeln. Update außerhalb einer Lage legen und danach bestehende Routen neu berechnen.
- **Migrationen `0090` bis `0092`** (Presse-Links, WhatsApp, Lkw-Verbote an der Route) laufen beim Update automatisch.

## [2026.12.10] – 2026-12-10

### Neu

- **Sicherung im Portal einrichten und verwalten.** Superadmins binden die Sicherung in Admin → System →
  Sicherung selbst ein (statt den Installer per SSH laufen zu lassen; der Installer-Befehl steht als Alternative in
  der Karte), stellen Uhrzeit, Aufbewahrung und Sicherungsverzeichnis ein (mit Mitnahme vorhandener Sicherungen)
  und legen Ziele der Kopie außer Haus an, ändern, pausieren und entfernen sie — auch mehrere: S3-kompatibel, WebDAV,
  SFTP und OneDrive (Gerätecode; die Kachel erscheint, sobald der Hersteller die Microsoft-App registriert hat,
  `docs/onedrive-entra-app.md`). Den Zeitplan führt jetzt der Updater (`BACKUP_ZEITPLAN=updater`), der
  systemd-Timer bleibt Rückfall und sichert nur, wenn 26 Stunden lang nichts gelungen ist. Zugangsdaten gehen einmal
  durch das Portal und werden nur geschrieben; neue oder geänderte Ziele verlangen erneutes Anmelden und wirken erst
  nach 24 Stunden, jeder Superadmin wird gemailt und kann abbrechen (ohne Mailversand nur per Host-Befehl). Der
  Installer-Befehl erneuert die systemd-Unit; Installationen mit alter Unit sichern bis dahin zweimal täglich. Anleitung:
  Wiki, „Sicherung im Portal einrichten" und „Kopie außer Haus".
- **Kopie außer Haus: 29 Ziele.** Der Assistent zeigt die Ziele als Kacheln in vier Gruppen (Objektspeicher,
  Cloud-Laufwerke, eigener Server & NAS, Server-Protokolle) und fragt genau deren Felder ab: Voreinstellungen für
  Amazon S3, Cloudflare R2, Backblaze B2 (S3), Wasabi, DigitalOcean Spaces, IDrive e2, Scaleway, Storj, MinIO,
  Hetzner Object Storage, IONOS S3, Nextcloud, ownCloud, WebDAV, Hetzner Storage Box und SFTP, dazu neu Backblaze B2
  (eigene Schnittstelle), Google Cloud Storage, Azure Blob Storage (Schlüssel oder SAS), Google Drive, Dropbox,
  OneDrive / SharePoint, Box, pCloud, MEGA, SMB/NAS und FTP/FTPS. **Cloud-Laufwerke ohne eigene App:** Die Ausgabe von
  `rclone authorize` auf einem Rechner mit Browser einfügen — OneDrive geht damit auch ohne die Microsoft-App des
  Herstellers. Für jedes Ziel gelten dieselben Bremsen wie bisher (Verschlüsselung, Probe, erneut anmelden,
  24 Stunden Wartezeit, Mail an alle Superadmins); Optionen, die auf dem Server einen Befehl ausführen oder eine Datei
  lesen könnten, nimmt ConvoyPlan nicht an. Die neuen Ziele brauchen aktuelle Skripte auf dem Server: Der Knopf
  **„Skripte aktualisieren"** in der Karte lädt sie vom Release (erneut anmelden, ohne Wartezeit); bis dahin stehen
  sie ausgegraut da. Am Host: `scripts/offsite-einrichten.sh --art rclone_typ`. Anleitung: Wiki, „Kopie außer Haus".
- **Hinweis auf den zweiten Faktor.** Konten ohne Authenticator-App und ohne Passkey bekommen nach der Anmeldung den
  Dialog „Konto absichern" und können TOTP oder einen Passkey gleich dort einrichten. „Später erinnern" stellt den
  Hinweis für sieben Tage zurück, auf allen Geräten; Schließen blendet ihn nur für die aktuelle Seite aus. Er erscheint
  nur in Planung, Org-Admin und Admin-Portal, nie in Fahrer-Link, Tracking oder Share-Link, und nie für Demo-Konten.
  Anleitung: Wiki, „Hinweis auf den zweiten Faktor".

### Geändert

- **Frontend auf SvelteKit 3.5.2, adapter-node 6.0.7 und Vite 8.4.2.**
- **CI:** `actions/setup-node` 7.2.0, `softprops/action-gh-release` 3.0.5.

### Behoben

- **Kopie außer Haus: Eingaben mit Leerzeichen am Rand.** Host, Benutzer, Bucket, Endpoint und ähnliche Felder werden
  jetzt auch im Backend beschnitten, wie schon im Formular; ein Ziel scheiterte sonst erst an der Probe. Passwörter,
  Schlüssel und Tokens bleiben, wie sie eingegeben wurden.
- **Kopie außer Haus: Protokoll des Updaters lesbarer.** Schalter (`true`/`false`) und reine Zahlen in den Optionen eines
  Ziels werden in `auftraege.log` nicht mehr als Geheimnis geschwärzt.
- **„Skripte aktualisieren": richtige Meldung, wenn der neue Stand nicht lädt.** Waren die Skripte aktualisiert, ließ
  sich der Stand danach aber nicht laden, verwies die Karte fälschlich auf den Update-Kanal; jetzt sagt sie, dass
  nur das Neuladen fehlt.

### Hinweis

- **Die neuen Ziele der Kopie außer Haus brauchen die Skripte dieses Releases auf dem Server.** Im Portal genügt ein
  Klick auf „Skripte aktualisieren" in der Karte „Sicherung"; eine Installation, deren Sicherung noch nicht eingebunden
  ist, bekommt sie beim Einbinden. Bis dahin stehen die neuen Ziele ausgegraut da.
- **Migration `0089`** (Spalte für „Später erinnern" am Konto) läuft beim Update automatisch.

## [2026.12.9] – 2026-12-08

### Neu

- **Instanz-Backup im Portal und Wiederherstellungspunkte je Organisation.** Die Karte „Sicherung" in Admin → System
  zeigt Stand, letzte Läufe und Fehler des täglichen Backups und startet eines auf Knopfdruck („Jetzt sichern");
  heruntergeladen oder wiederhergestellt wird die Instanz bewusst nicht im Portal, dafür bleibt `restore.sh` auf dem
  Host. Org-Admins holen im neuen Reiter „Wiederherstellung" gelöschte Konvois und Fahrzeuge aus einem nächtlichen
  Wiederherstellungspunkt ihrer Organisation zurück (14 Tage, der jüngste bleibt immer); zurück kommt nur, was heute
  fehlt, Bestehendes wird nie überschrieben. Anleitung: Wiki, „Backup und Wiederherstellung" und Benutzerhandbuch.
- **Kopie außer Haus für die Instanz-Sicherung.** Jede fertige Sicherung geht verschlüsselt (rclone crypt)
  an einen S3-Bucket oder ein anderes rclone-Ziel; die Karte „Sicherung" im Portal zeigt Zustand und Schutzstufe
  und startet den Upload auf Knopfdruck („Jetzt hochladen"). Eingerichtet wird auf dem Server mit
  `scripts/offsite-einrichten.sh` (Probe-Upload, Löschprobe bei Object Lock, Schlüssel nur auf dem Server);
  `scripts/offsite.sh` lädt hoch. Ein automatisches Update wartet auf einen laufenden Upload. Die systemd-Unit
  des Backups hat dafür `TimeoutStartSec=infinity` (Installer erneut ausführen). Der Installer legt beide Skripte
  auf den Host, sobald sie in einem Release stehen — **auf frischen Installationen also erst mit dem nächsten
  Release**; bis dahin meldet er einen Hinweis. Anleitung: Wiki, „Kopie außer Haus".
- **Der Installer nennt zum Schluss den Deinstaller.**

### Behoben

- **Kopie außer Haus: abgebrochener Upload hält nichts mehr auf.** Ersetzt ein Update den Updater mitten in einem
  Upload aus dem Portal, blockierte die liegengebliebene Laufmarke automatische Updates und „Jetzt hochladen“ bis zu
  sechs Stunden; jetzt erkennt der Updater den gestorbenen Lauf an der freien Sperre, und das Portal zeigt ihn als
  abgebrochen. Ein zweiter Klick während eines Uploads leert dessen Protokoll nicht mehr. Die Löschprobe der
  Einrichtung wertet einen Netz- oder Serverfehler nicht mehr als Sperre. Das Portal zeigt Modus und Aufbewahrung
  schon vor dem ersten Upload und rechnet mit den Fristen (`BACKUP_HOLD_MAX`, `OFFSITE_HOLD_MAX`) aus der `.env`
  statt mit festen Werten. Der Installer unterscheidet „im Release noch nicht enthalten“ von einem Netzfehler.
- **Ein von Hand ausgelöstes Update wartet auf ein laufendes Backup.** Bisher hielt nur das automatische
  Update an; ein Klick auf „Jetzt aktualisieren" während der Sicherung startete die Datenbank mitten im
  `pg_dump` neu. Der Auftrag bleibt jetzt liegen und läuft nach dem Backup (höchstens zwei Stunden).
- **Backup-Timer meldet keinen Fehlschlag mehr, wenn schon ein Backup läuft.** `backup.sh` endet dann mit
  Exit 75; die systemd-Unit wertet das als Erfolg. Bestehende Installationen bekommen die Unit mit dem
  nächsten Installer-Lauf.
- **`install.ps1`/`uninstall.ps1`:** Bei `irm … | iex` schließt sich das Fenster nicht mehr, ohne Konsole brechen sie
  sauber ab, und leere oder einelementige Docker-Listen scheitern nicht mehr unter StrictMode.

### Hinweis

- **Bestehende Installationen: Installer einmal erneut ausführen**, damit die Karte „Sicherung" im Portal
  das Backup sieht (`SICHERUNG_INSTALLATION`, `SICHERUNG_ZIEL` in der `.env`, aktuelles `backup.sh`). Bis
  dahin zeigt sie „nicht eingebunden"; das tägliche Backup läuft unverändert weiter.

## [2026.12.8] – 2026-12-07

### Neu

- **HTTPS-Zertifikat im Admin-Portal wählen** (System → HTTPS-Zertifikat): Let's Encrypt,
  interne CA oder eigenes Zertifikat, auch nach der Ersteinrichtung. Erst übernimmt Caddy die
  neue Konfiguration, dann wird gespeichert; lehnt er ab, bleibt alles beim Alten. Die Karte
  zeigt, welches Zertifikat Caddy gerade ausliefert. Ist Let's Encrypt eingestellt, kommt aber
  nur ein Zertifikat der internen CA, warnen Karte und Reiter „System" — bevor der nächste
  Neustart des Proxy das Portal unerreichbar macht. Gemeldet nach einem Update, bei dem eine nur
  intern auflösende Domain kein Zertifikat mehr bekam.

- **Instanz unter weiteren Namen erreichbar (`ADDITIONAL_HOSTS`).** Bisher antwortete Caddy
  nur auf die Domain; per IP-Adresse, `.local`-Name oder zweitem DNS-Eintrag brach der
  Browser im TLS-Handshake ab. Weitere Namen bekommen jetzt eigene Site-Blöcke mit
  denselben Routen und Sicherheitsköpfen: IPs und lokale Namen mit Caddys interner CA,
  öffentliche wie die Domain. Per IP schickt der Browser kein SNI, deshalb setzt Caddy
  `default_sni`. CORS und CSP nehmen die Namen auf, eine hinterlegte Proxy-Konfiguration
  schreibt das Backend beim Start nach. Installer: `--additional-hosts`
  (`CONVOYPLAN_ADDITIONAL_HOSTS`), auch mit `--update`. Passkeys und Links bleiben bei der
  Domain.

- **Deinstallation** mit `uninstall.sh` bzw. `uninstall.ps1` (auch über
  `convoyplan.de/uninstall.sh`): entfernt Container, Netz, systemd-Units, den hosts-Eintrag des
  Installers und die Images. Daten und `.env` bleiben, gelöscht wird nur mit `--delete-data`,
  Backups nur zusätzlich mit `--delete-backups`.

- **Installer: Domain ohne DNS-Eintrag in die hosts-Datei.** Bei interner CA trägt der Installer
  eine Domain, die auf dem Server nicht auflöst, nach Rückfrage als `127.0.0.1 <domain>` in
  `/etc/hosts` ein (Windows: hosts-Datei, PowerShell als Administrator). Einen vorhandenen
  DNS-Eintrag übersteuert er nie. Ohne Rückfrage: `--hosts` / `--no-hosts` bzw. `CONVOYPLAN_HOSTS`.

- **Rastplätze aus dem Stellplatz-Informationsdienst (SID) von Toll Collect** (Hosting-Server,
  Admin → Rastplätze): offizielle Zahl der Lkw-Stellplätze und Straße mit Fernziel je Zufahrt für
  Rastanlagen und Autohöfe an deutschen Autobahnen, über die Mobilithek. SID-Daten ergänzen
  vorhandene Einträge nur, wo etwas fehlt, und gehen erst nach ausdrücklicher Freigabe hinaus —
  die Nutzungsbedingungen verlangen, die Empfänger vertraglich zu binden. Neue Einstellung
  `SID_STATISCH_URL`. Eine selbst gehostete Instanz ohne gültige Lizenz zeigt die SID-Anteile
  nicht mehr und löscht sie aus ihrem Spiegel.

### Geändert

- **Leitstellen- und Rastplatz-Datenstände nur mit passendem Lizenzmodul** (Hosting-Server):
  Eine Lizenz v3 bezieht einen gepflegten Datensatz nur, wenn sie dessen Modul trägt
  (`daten-leitstellen`, `daten-rastplaetze`; `leitstellen-funk` gilt als `daten-leitstellen`).
  Ältere Schlüssel ohne Module beziehen weiter, außer mit Vertrag `free`. Einreichen braucht
  kein Modul.

### Behoben

- **Gewählte Kartenregion im Admin-Portal.** Wer im Installer zum Beispiel Bayern gewählt hatte,
  sah im Admin-Portal, im Kartenumriss und in der Länderliste des Kartengebiets trotzdem DACH,
  bis zum ersten Regionswechsel. GraphHopper hatte immer die richtige Region gebaut; nur das
  Backend kannte sie nicht. Wirkt nach dem Update ohne weiteres Zutun.
- **Installer: Logs-Befehl am Ende** nennt jetzt das Installationsverzeichnis und funktioniert
  deshalb aus jedem Verzeichnis.

## [2026.12.7] – 2026-12-06

Automatisches Fix-Release: Abhängigkeiten (u. a. cryptography 51.0.1), Rastplätze aus
OpenStreetMap als Hintergrundauftrag für ganze Länder, Anleitungen für Telegram-Gruppe und
Presse auf der Aktionsseite.

## [2026.12.6] – 2026-12-04

### Geändert

- **Nach dem Aktivieren meldet die Instanz sich gleich beim Lizenzserver**, nicht erst
  nach rund 24 Stunden. Vorher stand eine frisch aktivierte Instanz dort bis zum nächsten
  Tag als „Demo".

### Hinzugefügt

- **Hinweis, wenn der Instanzschlüssel neu erzeugt wurde.** Das Admin-Portal zeigt unter
  System → Lizenz, wann und warum (meist geänderter `MFA_ENCRYPTION_KEY`/`JWT_SECRET`),
  ob die gespeicherte Lizenz deshalb nicht mehr gilt und dass Zwei-Faktor-Codes betroffen
  sind. Bisher stand das nur im Log.

## [2026.12.5] – 2026-12-04

### Behoben

- **Automatische Updates setzten Einstellungen aus der `.env` zurück.** Der Updater
  baute die Container mit seiner eigenen Umgebung neu, und die enthielt nur einen Teil
  der Variablen. `INSTANCE_MODE`, `MFA_ENCRYPTION_KEY`, `DATENSTAND_SIGNATURSCHLUESSEL`,
  `CENTRAL_URL`, `LIZENZSERVER_URL` und rund vierzig weitere fielen nach jedem Update
  auf ihre Vorgaben zurück. Auf dem Hosting-Server hieß das: danach selbst gehostet, keine
  Rastplatzpflege mehr. Der Updater liest jetzt vor jedem Deploy die `.env` des Hosts.
  Wer eine eigene Einstellung gesetzt hat, sollte nach dem Update dieses Releases einmal
  `docker compose up -d` im Installationsverzeichnis ausführen: Der Neustart, den das
  Update selbst auslöst, läuft noch mit dem alten Updater.

## [2026.12.4] – 2026-12-04

Das saubere Release nach dem fehlerhaften 2026.12.2. Gegenüber 2026.12.3 neu: Hosting nur mit Lizenzmodul (siehe unten) und die Prüfung der Release-Tags. Keine Migration.

### Wichtig beim Update

- **Der Hosting-Server braucht vor dem Update eine Lizenz mit dem Modul `hosting`.** `INSTANCE_MODE=hosting` allein reicht nicht mehr: Hosting gilt nur mit einer Lizenz v3, die das Modul `hosting` trägt und an genau diese Instanz gebunden ist (Instanz-UUID und Instanzschlüssel). Fehlt sie, läuft die Instanz als `selfhost` weiter — Rastplätze und Datenstände lassen sich nicht mehr bearbeiten oder veröffentlichen, Pläne, Meldungsannahme und Agenten-Auskunft fehlen. Das Log nennt den Grund (`keine Hosting-Erlaubnis (…)`), ebenso das Admin-Portal unter System → Lizenz. Ein Ablauf der Lizenz nimmt die Erlaubnis nicht weg, Widerruf und fremde Bindung schon. Selbst betriebene Instanzen betrifft das nicht.

### Added

- **Signierte Datenstände werden geprüft, Rastplätze kommen auf jede Instanz.** Der öffentliche Schlüssel des Herstellers für Datenstände ist eingetragen. Instanzen mit Lizenz holen Leitstellen und Rastplätze jetzt als signierten Stand vom Hosting-Server und übernehmen ihn nur, wenn Signatur, Prüfsumme und Empfänger-Instanz stimmen; bei einem Fehler bleibt der bisherige Bestand. Solange der Hosting-Server noch keinen Leitstellen-Stand veröffentlicht hat, gilt der Katalog wie bisher. Keine Migration.

### Changed

- **Mail an den Melder als Vorlage.** Der Wortlaut der Mail an den Melder ist jetzt die Vorlage *Stand einer Meldung* im Reiter Meldungen (nur Hosting-Server), mit Vorschau, Testmail und Zurücksetzen.
- **Release-Tags werden vor dem Bau geprüft.** Der Release-Workflow baut nur noch, wenn der getaggte Commit auf `main` oder einer LTS-Linie liegt, das vorige Release enthält und nicht vor einer Release-Vorbereitung liegt. Sonst bricht er ab, bevor ein Image entsteht.

### Fixed

- **Antwort an den Melder geht nicht mehr still verloren.** Wer eine Antwort tippte und dann eine andere Meldung öffnete oder die Meldung schloss, verlor sie ohne Rückfrage. Jetzt steht „Noch nicht gespeichert“ am Feld, Wechseln und Schließen fragen nach, und der Browser warnt beim Verlassen der Seite.
- **Abgelehnte Empfängeradresse wird nicht wiederholt.** Lehnt der Mailserver den Melder dauerhaft ab (5xx), gilt die Adresse als unzustellbar; vorher wurde sieben Tage lang wiederholt und am Ende eine Störung des Mailservers gemeldet.
- **Mail an den Melder: Datum in Ortszeit, Betreff auf einer Zeile.** Eine Meldung zwischen Mitternacht und 1 bzw. 2 Uhr trug in der Mail das Datum des Vortags. Ein Zeilenumbruch im Titel ließ den Versand scheitern, der danach sieben Tage wiederholt und aufgegeben wurde; der Titel wird im Betreff jetzt auf eine Zeile gezogen.

## [2026.12.3] – 2026-12-04

Korrektur-Release: setzt `:latest` wieder auf den aktuellen Stand. Enthält, was unter 2026.12.4 steht, außer der Lizenzpflicht für Hosting und der Prüfung der Release-Tags. Die Release-Notes nennen nur die PR-Liste.

## [2026.12.2] – 2026-12-04

**Fehlerhaft, nicht installieren.** Der Tag lag auf einem Commit vom 20.10.2026; der Release-Lauf baute daraus `:latest`. Stable-Installationen, die das Update zogen, starteten das Backend nicht (die Datenbank war neuer als der Code) und rollten automatisch auf ihren vorigen Stand zurück; Daten wurden nicht verändert. Was für 2026.12.2 vorbereitet war, kam mit 2026.12.3.

## [2026.12.1] – 2026-12-04

Wurde vor dem Merge der vorbereiteten Änderungen getaggt und enthält gegenüber 2026.12.0 nichts, was Anwender bemerken. Der Schlüssel für signierte Datenstände kam erst mit 2026.12.3.

## [2026.12.0] – 2026-12-04

Enthält auch alles, was mit den automatischen Fix-Releases 2026.11.6 bis 2026.11.9 bereits ausgeliefert wurde.

### Changed

- **Leitstellen-Katalog nur mit gültiger Lizenz.** Der Hosting-Server gibt Katalog und Einreichen nur noch an Instanzen mit gültiger, an die Instanz gebundener Lizenz heraus (vorher gab es Name und Gebiet frei). Ohne Lizenz fragt die Instanz gar nicht erst; eine Ablehnung zeigt sie mit Grund an und löscht nichts. Jeder Abruf steht auf dem Hosting-Server im Protokoll (nur Prüfsumme des Schlüssels, 180 Tage) und ist je Stunde begrenzt; Lizenzen und Instanzen lassen sich im Superadmin-Portal sperren. Migration `0083`.
- **Marschbefehl nach FwDV 100, Anlage 4.** Das PDF folgt jetzt dem Muster der Dienstvorschrift: Kopf mit Abgangsort, -datum und -zeit, „Befehl für den Marsch in den Raum …“ und Karte; unter den Hauptziffern 1–5 die Unterpunkte der FwDV in deren Reihenfolge (u. a. Eigene Lage, Zuteilung/Unterstellung von Kräften, Marschführer/in, Schließende/r, Marschabstand, Marschüberwachung und Verkehrssicherung, Marschpausen getrennt nach Technischen Halten und Rasten, die vier Punkte der Versorgung, Platz der Führungskraft); Anlagen und Verteiler ohne Ziffer, Unterschrift mit Name und Dienststellung. Jede Hauptziffer steht auch leer da. Die Marschgeschwindigkeit nennt zusätzlich die theoretische Durchschnittsgeschwindigkeit. Beflaggung, Durchlaufpunkte, Fahrzeugmaße, Durchfahrtshöhen und Gewichtsgrenzen stehen unter „Besondere Einzelheiten je nach Lage“, die Kanalwechsel unter den Kommunikationsverbindungen. 20 neue Felder im Formular (Migration `0076`), in der Word-Vorlage und im MCP-Werkzeug `konvoi_aktualisieren`; bestehende Vorlagen bleiben gültig.

### Added

- **Signierte Datenstände.** Gepflegte Datensätze gehen nur noch als vom Superadmin veröffentlichter Stand hinaus (Leitstellen → *Datenstand*), signiert je Auslieferung und Empfänger-Instanz; die Instanz prüft die Signatur und übernimmt bei einem Fehler nichts. Solange der Prüfschlüssel in der Instanz nicht eingetragen ist, gilt der Katalog wie bisher. Neu in der `.env` des Hosting-Servers: `DATENSTAND_SIGNATURSCHLUESSEL`. Migration `0084`.
- **Rastplätze für Großfahrzeuge.** Die Halte-Empfehlung schlägt vor dem fälligen Punkt passende Rastplätze vor (Korridor neben der Route, Fahrtrichtung, Länge des längsten Fahrzeugs, Stellplätze); „Hier halten“ legt den Halt an. Gepflegt werden sie auf dem Hosting-Server, auch per Import aus OpenStreetMap je Land mit Vorschau; Instanzen spiegeln den signierten Stand. Migrationen `0085`, `0086`.
- **Melder erfahren, was aus ihrer Meldung wird.** Der Hosting-Server mailt bei Statuswechsel (geplant, in Arbeit, erledigt, abgelehnt, Duplikat) und bei einer Antwort an den Melder, auch für weitergeleitete Meldungen; im Dialog lässt es sich abwählen. Migration `0082`.
- **Installer für den Betrieb beim Kunden.** `--yes` und `CONVOYPLAN_*`-Variablen für Installationen ohne Rückfragen, Vorabprüfung (RAM, Platte, Ports, DNS, Architektur), Stack-Dateien vom letzten Release statt von `main`, zufälliges und geprüftes Datenbankpasswort, Erfolg erst nach gesundem Backend, Backup-Skripte samt systemd-Timer. `--tls internal` nimmt Caddys eigene CA für Server ohne Erreichbarkeit aus dem Internet; der Setup-Assistent übernimmt Domain, E-Mail und Modus aus dem Installer. Backup und Wiederherstellung sichern `caddy_data` mit.
- **Lizenzen und Antworten des Lizenzservers werden geprüft.** Die öffentlichen Wurzelschlüssel des Herstellers sind eingetragen. Damit gelten Lizenzen im neuen Format (`CPL3.…`, per Aktivierungscode oder Datei) — vorher lehnte die Instanz sie mit „Wurzel A unbekannt“ ab — und Verlängerung, Widerruf und Hinweise aus der Meldung an den Lizenzserver wirken, sofern die Antwort signiert ist. Bestehende Lizenzschlüssel gelten unverändert. Keine Migration.
- **Betreiberfunktionen nur, wo sie gelten.** Eine selbst betriebene Instanz zeigt keine Pläne je Organisation mehr (Reiter „Pläne“ und die Admin-API gibt es nur bei `INSTANCE_MODE=hosting`; ein Plan aus einer eingespielten Sicherung sperrt dort niemanden). Module und Kartengebiet je Organisation erscheinen bei `hosting` oder ab der zweiten Organisation, sonst gilt der Standard. Portal und Org-Admin fragen dafür `GET /api/admin/funktionen` bzw. `GET /api/org/funktionen`. Der Demo-Modus bleibt unverändert.
- **Aktivieren mit Code.** Unter System → Lizenz lässt sich ein Aktivierungscode des Herstellers eingeben; die Lizenz kommt danach von selbst vom Lizenzserver, meist binnen einer Minute, auch wenn die Seite zu ist. Ohne Internet gibt es dieselbe Anfrage als Aktivierungsdatei zum Verschicken; die Lizenz, die als Datei zurückkommt, lädt **Datei…** ins Schlüsselfeld. Lizenzen sind an Instanz-UUID und Instanzschlüssel gebunden; eine Lizenz, die hier nicht gilt, wird nicht gespeichert.
- **Meldung an den Lizenzserver.** Ist die Instanz online, meldet sie sich kurz nach dem Start und danach etwa täglich beim Lizenzserver des Herstellers: Fassung, Lizenz (nur Prüfsumme und ID), Region und je Organisation Name und Zahlen — keine Personen, Positionen, Konvoi- oder Ortsnamen, Demo-Organisationen nur als Zahl. Offline läuft die Instanz unverändert weiter. Signiert mit einem Schlüsselpaar der Instanz, das beim ersten Start entsteht. Unter System → Lizenz stehen Stand, „Jetzt melden“, „Meldedatei herunterladen“ (für Instanzen ohne Netz) und im Ausklapper „Was gemeldet wird“ genau die zuletzt gesendete Nutzlast. Eine geprüfte Antwort kann Hinweise zeigen, eine ausdrücklich widerrufene Lizenz beenden und eine Verlängerung einspielen. `LIZENZSERVER_URL=` leer meldet nie, ohne Lizenz schaltet `LIZENZ_MELDUNG=false` ab. Lizenzschlüssel v3 (`CPL3.…`) werden erkannt, sobald die Wurzelschlüssel des Herstellers eingetragen sind; ältere Schlüssel gelten unverändert.

- **Rückläufer per IMAP auswerten.** Unter System → Rückläufer (IMAP) liest die Instanz stündlich das Absenderpostfach (nur lesend) und sperrt Adressen nach endgültigen Rückläufern (RFC 3464, Status 5.x.x) zu Mails von ConvoyPlan; an sie geht danach keine Mail mehr. Sperrliste mit Grund und „Entsperren“, Verfall nach `RETENTION_EMAIL_SPERREN_DAYS` (365). Migration `0077`.

### Fixed

- **Abgebrochene Melder-Benachrichtigung nicht mehr als „unzustellbar“ angezeigt.** Gab der Versand nach sieben Tagen SMTP-Fehlern auf, nannte das Portal die Adresse des Melders unzustellbar, obwohl der Mailserver gestört war. Jetzt mit eigenem Text und dem Hinweis, dass die nächste Änderung erneut vormerkt.
- **SMTP-Passwort blieb beim Speichern nicht erhalten.** Das Formular verspricht „leer lassen = nicht ändern“, das Backend überschrieb das gespeicherte Passwort aber mit dem leeren Feld.
- **Adressprüfung auch beim Anlegen von Konten.** Superadmin („Anlegen“, „Anlegen & Einladen“) und Org-Admin („Einladen“) legen kein Konto mehr an Beispiel-, Wegwerf- oder Domains ohne Mailserver an; bei vermuteten Tippfehlern steht „Meintest du …?“ am Feld, mit „Nein, trotzdem anlegen/einladen“.
- **Verständlichere Absage beim Demo-Start.** Statt „Bitte später nochmal versuchen“ für jeden Fehler: eine unvollständige Adresse (`max@gmx`) steht als Hinweis am Feld, Server- und Verbindungsfehler werden als solche benannt, und „Erneut versuchen“ führt zurück ins Formular.
- **Weniger Bounces durch die Demo-Nachfrage.** Beim Demo-Start werden Beispiel- und Wegwerfdomains, `noreply@…` und Domains ohne Mailserver (DNS: MX bzw. A/AAAA, Null-MX) abgewiesen; bei Tippfehlern großer Anbieter (`gmial.com`, `gmx.dee`) fragt das Formular „Meintest du …?" und lässt sich mit „Nein, stimmt so" übergehen. Vor dem Versand der Nachfrage wird erneut geprüft — sicher unzustellbare Kontakte ruhen sofort. Abschaltbar mit `EMAIL_PLAUSIBILITY_CHECK=false`.
- **Geleerte Marschbefehl-Felder werden gelöscht.** Das Formular schickte ein geleertes Feld als `null`, das Backend verwarf es, und der alte Text blieb stehen.


### Security

- **Backend-Image mit aktuellem Debian-Sicherheitsstand** (OpenSSL und zstd, HIGH).
- **Updater- und GraphHopper-Image mit aktuellem Alpine-Sicherheitsstand.** openssl CVE-2026-124709 (HIGH) steckte noch in beiden Images, weil `apk upgrade` aus dem Build-Cache kam. Ein Build-Argument `ALPINE_SICHERHEITSSTAND` erzwingt jetzt einen frischen Lauf, wie `DEBIAN_SICHERHEITSSTAND` bei medien und osmium. Beim Update wird der GraphHopper-Container getauscht und lädt den vorhandenen Graphen neu (Routing-Pause von einigen Minuten); neu gebaut wird der Graph nicht.
- **Updater: cosign 3.1.6.** Behebt CVE-2026-78661 (DoS in `golang.org/x/net/html`) im cosign-Binary. Der Eintrag in `.trivyignore` gilt nur noch für das Compose-Plugin aus `docker:cli`, für das es noch kein korrigiertes Release gibt; neue Frist 2027-01-13.

## [2026.11.5] – 2026-11-13

### Security

- **Medien- und Osmium-Image mit aktuellem Debian-Sicherheitsstand.** Beide führen `apt-get upgrade` aus, aber Docker hatte die Schicht aus dem Cache genommen: Das Medien-Image enthielt noch ein zlib mit CVE-2026-76844 und CVE-2026-85091 (HIGH, behoben in DSA-6613). Ein neues Build-Argument `DEBIAN_SICHERHEITSSTAND` erzwingt jetzt einen frischen Lauf. Beide Images werden beim nächsten Release neu gebaut.
- **Updater: CVE-2026-78661 begründet zurückgestellt.** Die DoS-Lücke in `golang.org/x/net/html` steckt in cosign 3.1.4 und im Compose-Plugin von `docker:cli`. Für beides gibt es noch kein korrigiertes Release, und keins der beiden Programme verarbeitet hier fremdes HTML. Der Eintrag in `.trivyignore` ist bis 2026-12-13 befristet.

### Fixed

- **`/robots.txt` auch ohne Agenten-Auskunft.** Auf selbst gehosteten Instanzen (und bei `AGENT_DISCOVERY=false`) antwortete `/robots.txt` mit der HTML-404-Seite. Jetzt kommt eine knappe robots.txt, die die Bereiche hinter der Anmeldung (`/admin`, `/setup`, `/o/`, `/oauth/`, `/share/`, `/plan`) sperrt und sonst nichts — kein `Disallow: /`, damit Suchmaschinen das `noindex` öffentlicher Seiten wie `/demo` weiterhin sehen. In der ausführlichen Fassung gelten dieselben Sperren jetzt auch in den Abschnitten der KI-Crawler; dort fehlten `/oauth/`, `/share/` und `/plan`.

## [2026.11.4] – 2026-11-06

> Ausgeliefert über die automatischen Fix-Releases 2026.11.2 bis 2026.11.4 (Dependabot-Wellen, `auto-release.yml`); der CHANGELOG wurde dabei nicht mitgezogen und wird hier nachgetragen.

### Added

- **Fahrer-Links gesperrter Organisationen halten kein automatisches Update auf.** Ist der Plan einer Organisation abgelaufen (nur noch lesbar), zählen ihre Fahrer-Links für den Updater nicht mehr — wie schon ihre Tracker.
- **Automatische Updates warten auch auf Tracker.** Ein Tracker, der sich in den letzten fünf Minuten gemeldet hat und dessen Fahrzeug in einem Konvoi mit Status *aktiv* oder *läuft* steht, hält ein automatisches Update zurück wie ein verbundener Fahrer-Link. Tracker einer gesperrten Organisation (Plan abgelaufen, Modul nicht freigegeben, keine Lizenz) zählen nicht — sie schweigen ohnehin. Das Admin-Panel nennt die Tracker mit.
- **Automatische Updates warten auch auf Fahrer-Links.** Solange ein Fahrer-Link (Browser oder Begleit-App) eines Konvois mit Status *aktiv* oder *läuft* verbunden ist, hält der Updater ein automatisches Update zurück — nach einem Verbindungsabriss noch fünf Minuten, damit ein Funkloch nicht als Feierabend gilt. Lese-Links zählen nicht. Das Admin-Panel nennt die Fahrer-Links neben Nutzern und Demo-Nutzern.
- **Aktionsseite: Fahrzeugzahl je Konvoi.** Die öffentliche Antwort trägt `vehicles`, die Zahl der im Konvoi eingeplanten Fahrzeuge (nicht der gerade fahrenden — ein Ausfall unterwegs zeigt sich nicht). Der EventTracker zeichnet damit eine Kolonne statt eines einzelnen Lkw. Sonst geht nichts aus den Fahrzeugen hinaus; die Positivliste ist entsprechend erweitert.

## [2026.11.1] – 2026-10-15

### Fixed

- **Videos über 20 MB.** Telegram gibt einem Bot nur Dateien bis 20 MB heraus, und ein Video in voller Telefonqualität ist schon nach wenigen Sekunden größer — der Bot lehnte es ab („so groß gibt Telegram es mir nicht"). Jetzt nimmt er die kleinere Fassung, die Telegram selbst anlegt (`qualities`): die kleinste mit mindestens 720p, sonst die größte, die passt. Nur wenn es keine gibt (etwa *als Datei* geschickt), lehnt er ab und sagt, wie es geht.

## [2026.11.0] – 2026-10-15

### Wichtig beim Update

- **Neuer Dienst `medien`** (Image `ghcr.io/retttechsolutions/convoyplan/medien`): Er kodiert Videos aus Telegram neu und läuft als eigener Container, weil sein ffmpeg mit x264 unter der GPL steht. Der Updater zieht ihn mit; wer ohne Updater aktualisiert, braucht `docker compose pull && docker compose up -d`. Er nimmt bis zu 2 CPU-Kerne und 1 GB Speicher, solange ein Video umgerechnet wird (rund 15–60 s je Video), sonst nichts. Ohne ihn (`MEDIEN_URL=` leer) nimmt der Bot nur Fotos an.
- Datenbank-Migration `0072` läuft beim Start des Backends.
- Der Organisations-Export wird jetzt in einer temporären Datei gebaut und gestreamt, nicht mehr im Speicher.
- Das Backend fragt `i.ytimg.com` und `www.tiktok.com` an, sobald jemand einen YouTube- oder TikTok-Link in eine verbundene Telegram-Gruppe schickt — einmal je Link. Ohne Ausgang dorthin oder wenn das nicht gewünscht ist: `LINK_VORSCHAU_ENABLED=false`.

### Added

- **Videos von unterwegs.** Videos bis 60 Sekunden aus der Telegram-Gruppe werden Beiträge der Aktionsseite, mit derselben Freigabe, Verzögerung und Platzierung wie Fotos. Ein neuer Dienst **`medien`** kodiert sie mit ffmpeg neu — höchstens 720p, 30 Bilder/s, H.264/AAC, ohne GPS-Daten, Gerät und Aufnahmezeit, aufrecht gedreht. Der Ton bleibt; die Karte des Bots sagt der Presse, dass sie vor dem Freigeben hinhören muss. Gespeichert unter `/uploads/aktionsseite/videos/` (Upload-Volume, im Backup), das Standbild in der Datenbank; im Org-Admin öffnet ein Klick das Video, im Organisations-Export liegen sie unter `beitraege/videos/`. Öffentlich als `video` am Beitrag; anzeigen kann sie der EventTracker ab 1.3.0. Migration `0072`.
- **Link-Beiträge mit Vorschaubild.** Bei YouTube- und TikTok-Links holt ConvoyPlan beim Eingang einmal das Vorschaubild des Dienstes, kodiert es neu (ohne Metadaten) und gibt es nach der Freigabe als `link.vorschau` an den EventTracker. Die Zuschauer laden weiter nichts vom Dienst. Die Karte des Bots sagt der Presse, ob ein Bild mit hinausgeht; im Org-Admin steht es auf dem Link. Instagram und Facebook bleiben ohne Bild: Meta gibt seit November 2025 keine Vorschaubilder mehr über oEmbed heraus. Anzeigen kann es der EventTracker ab 1.3.0; ältere zeigen den Link wie bisher.

## [2026.10.0] – 2026-10-15

### Wichtig beim Update

- Datenbank-Migrationen `0070` und `0071` laufen beim Start des Backends.
- Das Backend fragt `api.telegram.org` an, sobald eine Organisation einen Telegram-Bot einträgt (sonst nicht). Ohne Ausgang dorthin: `TELEGRAM_ENABLED=false`.

### Added

- **Fotos von unterwegs auf der Aktionsseite.** Fahrer und Begleiter posten Fotos in eine Telegram-Gruppe, die Presse gibt sie dort per Knopf frei. Freigegebene Beiträge stehen in der öffentlichen Antwort (`posts` je Konvoi) — verzögert wie die Positionen, platziert aus dem Positionsverlauf statt aus den GPS-Daten im Bild, und Fotos von einem Halt erst, wenn der Konvoi wieder fährt. Bilder werden beim Eingang neu kodiert, ohne EXIF; Absender und Telegram-Text gehen nie hinaus. Einrichten unter **Org-Admin → Aktionsseiten**: Telegram-Bot, Gruppe je Konvoi per Code, Presse per Code; dort auch alle Beiträge mit denselben Aktionen. Auch **Links zu Instagram, YouTube, Facebook und TikTok** werden Beiträge (`link` in der Antwort, bereinigt um Tracking-Anhänge); als Antwort auf ein Foto mit dessen Zeit und Ort. Mit `/ab 18:00` (im Org-Admin *Erst ab …*) hält die Presse einen Beitrag bis zu einer Uhrzeit zurück, nie kürzer als die Verzögerung. Ist die Seite nicht aktiv oder die Tagesgrenze erreicht, sagt der Bot es der Gruppe einmal; bremst Telegram ihn, holt er seine Karten nach. Anzeigen kann sie der EventTracker ab 1.2.0. Migration `0070`. Anwenderdoku: `wiki/Aktionsseite.md`, „Fotos von unterwegs".
- **Der Telegram-Bot bringt seine Befehle mit.** Beim Eintragen im Org-Admin (und für schon eingerichtete Bots beim nächsten Start) legt ConvoyPlan die Befehlsliste im Bot ab: `/presse` im Privatchat, `/verbinden` und `/ab` in der Gruppe. Telegram bietet sie beim Tippen von „/“ an; bei @BotFather ist dafür nichts mehr zu tun.
- **Absendernamen abschaltbar.** Je Aktionsseite: Ohne den Haken *Absender auf den Beiträgen nennen* zeigt die Karte des Bots kein „von …“ mehr, ConvoyPlan speichert den Namen nicht, und vorhandene Namen der Seite werden gelöscht. Migration `0071`, Standard wie bisher an.
- **Fotos im Organisations-Export.** Beiträge der Aktionsseiten stehen im JSON (`beitraege`, `beitrag_bilder`) — ohne Absender und ohne Telegram-Kennungen —, die Bilder liegen als WebP unter `beitraege/` im ZIP.
- **Der Bot richtet die Gruppe ein und holt die Leute ab.** Nach `/verbinden` setzt er Beschreibung und Gruppenbild (Konvoifarbe mit Anfangsbuchstaben) und heftet seine Anleitung an; den Gruppennamen lässt er stehen, ein Thema richtet er nicht ein. Fehlen ihm die Adminrechte, sagt er welche und holt es nach, sobald er sie bekommt. In einer noch nicht verbundenen Gruppe erklärt er, wie man ihn verbindet. Neue Mitglieder erfahren, dass ihre Fotos nach Freigabe öffentlich erscheinen können.
- **Admin-Portal am Telefon.** Die Reiterleiste von Superadmin- und Org-Admin-Portal scrollt seitlich, zeigt auf der verdeckten Seite einen Pfeil (mit Punkt, wenn dahinter ein Reiter mit Hinweis liegt), und der aktive Reiter rollt ins Bild. Karten in Reitern mit mehreren Themen (System, MCP, Demo, Branding, Systemübersicht, Leitstellenkarte) lassen sich über ihren Titel zuklappen; am Telefon starten sie zu, am Schreibtisch offen, die Wahl merkt sich der Browser. Software-Update und Kartenregion zeigen ihren Zustand als Abzeichen in der Kopfzeile, der Reiter „System“ einen Hinweis, wenn etwas ansteht.

### Fixed

- **Reiter bleiben beim Neuladen stehen.** Admin-Portal, Org-Admin, Planung und Tracking-/Fahrer-Link springen nach einem Neuladen nicht mehr auf den ersten Reiter; der gewählte Reiter wird je Seite im Browser (nicht in der Adresse) gemerkt.
- **Regionswechsel: Log spult nicht mehr, „Schließen“ gilt dauerhaft.** Das Log-Terminal spielte bei jedem Öffnen eines abgeschlossenen Wechsels Hunderte Zeilen sichtbar durch und reißt Hochgescrollte nicht mehr nach unten. „Schließen“ wird am Server quittiert (`POST /api/admin/region/seen`, `seen` im Status), sodass Phasenkarte und Log nicht bei jedem Seitenaufruf wieder aufklappen; ein laufender oder neuer Wechsel bleibt sichtbar.

## [2026.9.0] – 2026-10-14

### Wichtig beim Update

- **Jede Instanz baut ihren Routing-Graphen erneut neu** — `max_weight`, `max_weight_except` und `max_axle_load` stehen jetzt im Graphen, und die Encoded Values stehen im Fingerprint. Wie unter 2026.8.0: je nach Region 45–75 Minuten ohne Routenplanung, Update außerhalb einer Lage legen. Bis der neue Graph steht, routet das Backend ohne Gewichtsgrenzen statt gar nicht.
- **Routen können sich ändern.** Die Höhe wird jetzt mit dem *höchsten* Fahrzeug gesperrt (siehe *Fixed*), und jedes Fahrzeug mit Gewicht oder Achslast sperrt Grenzen darunter. Bestehende Routen bleiben, bis sie neu berechnet werden.
- Datenbank-Migrationen `0059` bis `0069` laufen beim Start des Backends.

### Added

- **Module je Organisation: der Betreiber schaltet frei.** Tracker, Aktionsseiten, Branding und KI-Zugriff schaltet der Superadmin unter **Organisationen → Module** je Organisation frei; im Org-Admin bleibt ein gesperrtes Modul als ausgegrauter Reiter mit 🔒 stehen. Ohne Eintrag gilt der Standard der Betriebsart (selbst gehostet: frei, Hosting-Server: gesperrt, Demo: frei); bestehende Organisationen behalten per Migration `0068` alle Module. Es wird nichts gelöscht — Geräte, Seiten, Logos und Richtlinie gelten nach der Freigabe wieder. Siehe Wiki *Lizenz-und-Demo-Modus*.
- **„Region erweitern" übernimmt die geladenen Bestandteile.** Wer eine Karte um ein Land ergänzt, startet in der Kartenregion mit allen Bestandteilen der geladenen Karte; Suche und Schnellauswahl fügen hinzu. Gebaut wird weiterhin eine vollständig neue Karte aus allen Bestandteilen.
- **Eigener Zielpunkt je Konvoi auf der Aktionsseite.** Bisher galt als Ziel der letzte Wegpunkt — bei einem Hilfskonvoi nach Albanien also die Fähre in Bari statt Shkodra. Unter **Org-Admin → Aktionsseiten** lässt sich der Zielpunkt je Konvoi über die Ortssuche setzen; ohne Angabe bleibt es beim letzten Wegpunkt. Er zählt auch für „angekommen" und geht, wie bisher, nur mit „Zielort als Punkt zeigen" und nur grob hinaus. Migration `0069`. Anwenderdoku: `wiki/Aktionsseite.md`.
- **Automatische Updates warten, bis niemand mehr angemeldet ist.** Im Modus „Automatisch“ hält der Updater ein Update zurück, solange Nutzer oder Demo-Nutzer im Portal aktiv sind (Superadmins zählen nicht); der Admin-Bereich zeigt, seit wann und weshalb. „Jetzt updaten“ wartet nicht. Spätestens nach `UPDATE_HOLD_MAX` (Standard 24 h) wird trotzdem installiert, und meldet das Backend nichts, ebenfalls.
- **Meldungen über den Tracker, wenn das Telefon kein Netz hat (Nahfunk).** Die Begleit-App gibt Status, Stärke und Betriebsstoff per Bluetooth an den Tracker ihres Fahrzeugs, der sie über sein Mobilfunkmodem weiterreicht: neuer Aufruf `POST /api/geraete/meldungen`, verarbeitet wie am Fahrer-Link und mit derselben Quittung, sodass eine Meldung über beide Wege nur einmal zählt. Den Schlüssel bekommen der Tracker mit seiner Anweisung (`nahfunk`) und die App über den Fahrer-Link (Frame `nahfunk`, nur an die Verbindung, die das Fahrzeug belegt; `hello` nennt `nahfunk`). Er wird aus dem Geheimnis der Instanz abgeleitet, nicht gespeichert, und wechselt mit Konvoi und Besatzung. Keine Migration. Protokoll im Repo ConvoyPlan-Tracker, Anwenderdoku: `wiki/Tracker.md`, „Meldungen über den Tracker".
- **Sendetakt der Tracker wählt der Org-Admin, mit Rechenbeispiel fürs Datenvolumen.** Unter **Org-Admin → Tracker → Sendetakt** stehen 10, 15, 30, 60 und 120 s zur Wahl, für alle Tracker der Organisation, ab ihrem nächsten Kontakt. Standard ist jetzt 15 s statt 30 s. Zu jedem Takt zeigt die Seite, wie weit die Position bei 50 km/h springt und wie viel Datenvolumen je Fahrstunde geschätzt anfällt, hochgerechnet auf Tracker und Fahrstunden im Monat; der Einmal-Code beim Einrichten nennt den aktuellen Wert. Änderungen stehen im Audit-Log (`org.geraet.takt_updated`). API `GET/PUT /api/org/geraete/takt`. Migration `0065`. Anwenderdoku: `wiki/Tracker.md`, „Sendetakt und Datenvolumen".
- **„Verbindung unterbrochen" und „GPS gestört" am Tracker.** Während der Fahrt erwartet die Instanz im Sendetakt der Organisation ein Bündel. Bleiben zwei aus (2 × Takt + 15 s, beim Standard von 15 s also 45 s), steht am Fahrzeug in der Konvoi-Ansicht und in der Tracker-Liste rot *Verbindung unterbrochen*; kommen Bündel, aber länger als 60 s + Takt + 15 s (beim Standard 90 s) keine plausible Position, orange *GPS gestört*. Ein Tracker meldet sich mit `ruhe: true` ab, bevor er schläft (fünf Minuten Halt, Zündung aus), damit ein parkendes Fahrzeug keinen Alarm auslöst, und sendet in Fahrt auch leere Bündel, damit fehlendes GPS nicht wie ein Funkloch aussieht (Protokoll im Repo ConvoyPlan-Tracker). Unplausible Fixes — 0°/0°, Genauigkeit über 100 m, über 250 km/h, Sprünge im Bündel — werden verworfen und landen nicht mehr auf der Karte. Die Konvoi-Ansicht fragt den Tracker-Zustand jetzt alle 15 s statt jede Minute ab. Migration `0066`. Anwenderdoku: `wiki/Tracker.md`, „Verbindung unterbrochen, GPS gestört".
- **Tracker übernehmen neue Wurzelzertifikate von ihrer Instanz.** Wer eine eigene Zertifizierungsstelle betreibt und sie wechselt, muss nicht mehr jedes Gerät per USB neu einrichten: Mit `TRACKER_WURZELN` (PEM-Datei, höchstens drei CA-Zertifikate) verteilt die Instanz das Bündel beim nächsten `hallo`, und das Gerät übernimmt es erst, wenn eine Verbindung damit gelingt. Die Tracker-Liste zeigt, welches Gerät es noch nicht übernommen hat. Ablauf im Wiki unter „Eigene Zertifizierungsstelle wechseln". Ohne Einstellung ändert sich nichts.

- **„Auf Akku seit …" bei Trackern.** Die Instanz merkt sich, seit wann ein Tracker ohne Bordnetz läuft (gesetzt bei der ersten Meldung `extern=false`, gelöscht mit Strom), und die Tracker-Liste im Org-Admin zeigt es an, ab einem Tag hervorgehoben. So fällt ein gezogener Stecker auf, bevor der Akku leer ist und der Tracker als *nicht erreichbar* erscheint. Migration `0063`.
- **Akku und Empfang der Tracker als Symbole — auch am Fahrzeug im Konvoi.** Batterie mit Füllstand (gelber Blitz am Bordnetz, rot mit Zahl unter 20 % ohne Bordnetz) und vier Empfangsbalken nach der gemeldeten Signalstärke, grau, wenn die letzte Meldung älter als zehn Minuten ist. In der Tracker-Liste des Org-Admins (dort zusätzlich *Akku schwach*) und neu in der Konvoi-Ansicht direkt am Fahrzeug, damit die Führung einen schwachen Akku sieht, bevor die Position ausbleibt (`GET /api/convoys/{id}/tracker`, jedes Mitglied, ohne Gerätekennung, samt `akku_seit`). Anwenderdoku: `wiki/Tracker.md`, „Akku und Empfang".
- **Tracker per USB einrichten, direkt aus dem Org-Admin.** Nach dem Anlegen eines Trackers steht neben dem Einmal-Code der Knopf **Per USB einrichten** (Chrome und Edge, Web Serial). Die Seite schreibt Adresse und Code aufs angesteckte Gerät; der Tracker löst den Code selbst über sein Mobilfunknetz ein und prüft damit gleich Netz, Erreichbarkeit und Zertifikat. Fehler nennen die Ursache (kein Netz, Code abgelehnt, Zertifikat nicht prüfbar), der Code bleibt dann stehen. Für eine Instanz mit eigener Zertifizierungsstelle lassen sich bis zu drei Wurzelzertifikate mitgeben. Der Browser sieht dabei kein Token. Protokoll und Geräteseite im Repo ConvoyPlan-Tracker.
- **Tracker im Paket einer Organisation.** Der Plan einer Organisation zählt jetzt auch ihre Tracker (Ortungsgeräte); gesperrte zählen nicht. Die Grenze `max_trackers` ist weich wie die übrigen: Anlegen klappt immer, Planer und Admins sehen einen Hinweis, der Betreiber die Überschreitung im Reiter **Pläne**. Kein Paket des Katalogs begrenzt Tracker, und jeder schon gesetzte Plan bleibt ohne Grenze — kein Update meldet eine Überschreitung. Migration `0062`.
- **Gewichtsgrenzen entlang der Route.** Die Routenberechnung meidet Strecken mit einer Gewichtsgrenze unter dem schwersten Fahrzeug — Brücken mit Tragfähigkeitsbeschränkung genauso wie Lkw-Durchfahrtsverbote. „Anlieger frei" sperrt nicht, sondern wird gemieden; führt die Route doch hindurch, steht die Stelle als *über der Grenze* da. Planungsansicht und Marschbefehl zeigen jede Grenze mit Kilometer und Reserve (*knapp* unter 2 t). Findet die Berechnung mit Höhe, Gewicht und Achslast keinen Weg, nennt die Meldung die Werte, statt „Routing fehlgeschlagen". Migration `0059`. Anwenderdoku: `wiki/Konvoi-Planung.md`, „Gewichtsgrenzen".
- **Größte Achslast als Fahrzeugfeld.** Fahrzeuge tragen jetzt ihre größte Achslast (Planung, MCP `fahrzeug_anlegen`/`fahrzeug_aktualisieren` mit `achslast_kg`). Die Routenberechnung meidet Achslastgrenzen (Zeichen 263, OSM `maxaxleload`) unter der größten Achslast im Verband; die Stellen stehen als „Achslast" bei den Gewichtsgrenzen, in Marschbefehl und Roadbook. *Knapp* unter 1 t Reserve, weil der Graph Achslasten auf 0,5 t rundet. Migration `0060`.
- **Höhen, Gewichtsgrenzen und Brücken ohne Angabe im Roadbook.** Zwischen den Abbiegehinweisen steht an ihrem Kilometer jede Durchfahrtshöhe (↕, mit Spielraum — auch die freien), jede Gewichtsgrenze (⚖, mit Reserve) und jede Brücke ohne Höhenangabe abseits der Autobahn (⚠). Enge Stellen und überschrittene Grenzen sind rot hinterlegt.

- **Kontextmenü mit der rechten Maustaste.** Rechtsklick, Taste *Kontextmenü*/Umschalt+F10 und langes Drücken öffnen ein Menü in Planung (Karte, Marker, Wegpunkte, Fahrzeugpool, Marschfolge, Teilverbände), Konvoi-Ansicht, Org-Admin und Admin-Bereich. Jeder Eintrag tut dasselbe wie der Knopf daneben; in Eingabefeldern, auf Links und mit gedrückter Umschalttaste bleibt das Menü des Browsers. Anwenderdoku mit Bildern im Wiki.
- **Halte-Empfehlung rechnet mit geplanten Halten.** Ein Wegpunkt mit Haltedauer zählt als Technischer Halt; ein fälliger TH bis 30 min davor oder danach geht in ihm auf, Lenkpause und Tagesruhe ersetzt er ab 45 min bzw. 11 h. Die Liste nennt nur noch, was fehlt, und am Wegpunkt steht, was zusammengelegt wurde („+ TH"), auch in Roadbook und Marschbefehl. Gemeldet war ein TH wenige Kilometer hinter dem Tankhalt.
- **Eigener Reiter „Route" in der Planung.** Tankstopp, empfohlene Halte, Durchfahrtshöhen und Gewichtsgrenzen stehen jetzt zwischen „Plan" und „Wegpunkte". Höhen und Grenzen sind eingeklappt mit ihrem Befund in einer Zeile und klappen von selbst auf, sobald es eine enge Stelle oder überschrittene Grenze gibt.
- **Konvoi aktivschalten in der Oberfläche.** Der Status eines Konvois ließ sich bisher nur über API und MCP setzen — fest eingebaute Tracker senden aber nur bei *aktiv*. Neuer Schalter in der Tracking-Ansicht und in der Planung: aktivieren, abschließen, wieder aktivieren, zurück auf „In Planung". Ab Planer. `status` ist kein Freitext mehr (sonst 422).
- **Kartenblase mit Live-Angaben, Banner bei Abriss und Funkstille.** Die Blase am Fahrzeug zeigt, was die Fahrzeugzeile zeigt — Status, Stärke, Betriebsstoff, Akku und Empfang des Trackers, Zeitpunkt und Quelle der Position, bei Halt oder Ausfall die Bemerkung — und bleibt aktuell. Funkstille eines Fahrzeugs meldet ein Banner, in der Konvoi-Ansicht und am Fahrer-Link, aber nur, solange die eigene Verbindung steht.
- **Knopf „Konvoi" auf der Karte** zoomt auf alle sendenden Fahrzeuge; er und „Route" lösen dabei das Folgen, damit die nächste Position die Karte nicht zurückzieht.
- **Benutzerliste im Admin-Bereich** sortierbar (Standard: Nachname), durchsuchbar und nach Organisation filterbar.
- **Tracker: drei Wege ins Netz.** Neben Mobilfunk sendet ein Tracker über WLAN und, ohne Netz, per Bluetooth über die Begleit-App (`POST /api/track/{slug}/tracker`, signiert mit einem Geräteschlüssel). Über WLAN und Bluetooth geht jeder Fix sofort hinaus; der Sendetakt der Organisation gilt nur im Mobilfunk. WLAN, APN und Funknetz der SIM lassen sich beim Einrichten per USB mitgeben. Migration `0067`. Protokoll im Repo ConvoyPlan-Tracker.
- **Betriebsart `INSTANCE_MODE` (selfhost/hosting).** Entscheidet über Standards, nicht über Funktionen: Agenten-Auskunft, Module neuer Organisationen, Umgang mit Meldungen. Selbst gehostet geht jede neue Meldung aus dem Melde-Dialog zusätzlich an den Hersteller (erst gespeichert, dann zugestellt, nach 14 Tagen aufgegeben; ältere Meldungen nicht). Der Dialog nennt den Empfänger. **Der Hosting-Server braucht `INSTANCE_MODE=hosting`.** Migration `0061`.

### Fixed

- **Die Fußzeile meldete nach dem Update noch „Update verfügbar“.** Der Zehn-Minuten-Puffer von `/api/version` galt je Kanal und kannte nach einem Deploy noch den alten Commit, während die Admin-Karte schon „Aktuell ✓“ zeigte. Der Puffer gilt jetzt je Kanal und installiertem Stand, und die Admin-Karte gleicht die Fußzeile ab.
- **Die Aktionsseite verrät den Halt eines Konvois nicht mehr.** Bisher galt ein Konvoi erst nach 20 Minuten am selben Ort als stehend; so lange stand er auf der Seite metergenau auf dem Parkplatz, danach in der Mitte einer ~10-km-Rasterzelle um ihn herum. Jetzt erscheint ein haltender Konvoi an einer Stelle seiner Route 10 bis 25 km vor oder hinter dem Halt, fest je Halt und je Seite. Weil die Seite ohnehin mindestens eine Stunde verzögert, sieht die Instanz den Halt kommen: Der Konvoi gilt schon auf der Anfahrt und noch eine Strecke nach der Abfahrt als haltend (12–30 km, je Halt zufällig), damit weder die letzte genaue Position vor der Pause noch die erste danach den Ort verrät. Die gefahrenen Kilometer passen während der Pause zum Parkplatz, in ganzen Kilometern. Ohne berechnete Route bleibt es beim Raster. Keine Migration, der Vertrag mit dem EventTracker bleibt gleich.

- **Die Durchfahrtshöhe wurde mit dem niedrigsten Fahrzeug gesperrt.** Statt des höchsten nahm die Routenberechnung das *niedrigste* Fahrzeug im Verband mit Höhenangabe: Ein Wechsellader (3,90 m) neben einem MTW (2,50 m) wurde wie ein 2,50 m hoher Verband geroutet, und die Planungsansicht nannte 2,50 m als „Höchstes Fahrzeug". Betroffen waren alle Verbände mit Fahrzeugen unterschiedlicher Höhe. Routen, die vor diesem Update berechnet wurden, sollten neu berechnet werden.
- **Ein geplanter Regionswechsel sperrte „Jetzt updaten“.** Solange ein Wechsel auf einen späteren Zeitpunkt gelegt war, lehnte das Backend jedes manuelle Update mit „Ein Regionswechsel läuft“ ab — bei einem nachts geplanten Wechsel den ganzen Tag. Gesperrt wird jetzt nur noch, solange der Wechsel läuft oder unmittelbar ansteht; bis zum Termin läuft die bisherige Region unverändert, und der Updater arbeitet Update und Wechsel nacheinander ab.
- **Dunkle Dreiecke in der Adria auf der Karte.** Die Maske außerhalb der Kartenregion zeigte zwischen Italien, Kroatien und Albanien Keile über dem Meer. Das waren echte Lücken zwischen den Geofabrik-Umrissen, die auf See entlang grober Linien geschnitten sind. Der Umriss schließt solche Lücken jetzt, aber nur über Wasser (Natural Earth 1:50m, gemeinfrei); fremdes Land wie Kosovo bleibt maskiert, die Region wird nie kleiner.
- **Tracker hat Vorrang vor „GPS senden".** Mit aktivem Tracker ließ sich im Browser trotzdem senden; der Server verwarf die Punkte, und „Senden stoppen" löschte die Position, die gerade dem Tracker gehörte. Der Knopf ist jetzt gesperrt, solange der Tracker sendet, und ein laufendes Senden endet ohne Löschen.
- **Tracker-Störung erschien erst nach dem Neuladen.** Hing eine Abfrage, stand die Uhr für „Verbindung unterbrochen" still. Konvoi-Ansicht und Tracker-Liste im Org-Admin aktualisieren sich jetzt laufend.
- **Tracker ohne Lizenz fragten alle 30 s nach.** Statt 402 bekommen sie `schweigen`; beim Einrichten per USB meldet das Gerät `keine_lizenz`.
- **Tracker mit verlorenem Speicher** bekommen immer einen neuen Geräteschlüssel, damit mitgeschnittene Rahmen nicht wieder gelten.
- **Brückensuche meldete „OpenStreetMap-Dienst nicht erreichbar".** Nach einer Berechnung liefen drei Overpass-Abfragen zugleich, der Server erlaubt zwei. Jetzt höchstens zwei, ein besetzter Server wird nach einer Pause erneut gefragt, ein Abbruch mit halber Liste gilt als Fehler. Spiegel per `OVERPASS_URLS`.
- **Export scheiterte an Sonderzeichen im Konvoinamen** (Gedankenstrich, Emoji): GPX, JSON, Marschbefehl und Roadbook endeten mit 500.
- **Zustimmungsschirm der KI-Schnittstelle schickte Mitglieder auf die Superadmin-Anmeldung.** Wer nur in seiner Organisation angemeldet war, landete auf `/admin` und verlor den Rücksprung.
- **Funkstille-Alarm bei eigenem Verbindungsabriss.** Riss der Kanal des Betrachters ab, schlug nach drei Minuten für jedes fahrende Fahrzeug Alarm an.

### Security

- Pfad- und Cookie-Eingaben werden streng geprüft (Firmware-Auslieferung, Organisations-Slug; Funde aus dem Code-Scanning).

### Changed

- **SvelteKit 3** (adapter-node 6). Keine Änderung für den Betrieb.

## [2026.8.0] – 2026-10-09

### Wichtig beim Update

- **Jede Instanz baut ihren Routing-Graphen neu.** GraphHopper-Fassung und Abbiegeverbote stehen im Fingerprint. Je nach Region dauert das 45–75 Minuten, in dieser Zeit gibt es keine Routenplanung. Bereits berechnete Routen bleiben erhalten. Die Statusseite und das Admin-Portal zeigen den Aufbau mit Dauer; der Updater tauscht den GraphHopper-Container nicht mitten im Import aus. Wer das Update steuert, legt es außerhalb einer Lage.
- Datenbank-Migrationen `0053` bis `0058` laufen beim Start des Backends.
- Passkeys verlangen ein korrektes `APP_BASE_URL`; mit der Vorlage `https://convoyplan.example.com` lässt sich keiner anlegen.

### Added

- **Firmware-Updates für Tracker kommen von der Instanz.** Die Instanz holt stündlich das Manifest ihres Kanals aus der Firmware-Ablage (`TRACKER_FIRMWARE_URL`, Vorgabe `https://firmware.convoyplan.de`, leer = keine Updates), prüft das Image gegen SHA-256 und Größe aus dem Manifest und bietet es dem Gerät in der Anweisung an — nur, wenn es neuer ist als sein Stand und zu seiner Hardware passt. Geladen wird von der Instanz (`GET /api/geraete/firmware/<kanal>/<version>.bin`, Gerätetoken, `Range` für den Wiederanlauf im Funkloch), nicht aus der Ablage: Ein Tracker braucht nur seine Instanz zu erreichen. Ist die Ablage nicht erreichbar, bleibt der letzte Stand gültig. Der Org-Admin sieht je Gerät, welche Version bereitsteht.

- **Tracker vor Telefon bei der Position — die Meldungen bleiben der Besatzung.** Sendet ein Tracker für ein Fahrzeug (ein Bündel in den letzten fünf Minuten), gehört ihm die Position: Positionsframes vom Telefon für dasselbe Fahrzeug werden verworfen, und nur der Absender erfährt es (`position_abgelehnt`); seine App zeigt „Die Position kommt vom Fahrzeugtracker". Status, Stärke, Betriebsstoff und Quittung gehen weiter vom Telefon — die Belegung bleibt bei ihm. Fällt der Tracker aus, gilt nach fünf Minuten wieder das Telefon, ohne dass jemand neu startet. Die Führung kann den Tracker **übersteuern** (Org-Admin → GPS-Freigaben, oder `PATCH …/vehicles/{id}/positionsquelle`): dann gilt das Telefon, bis sie es zurücknimmt — kein automatischer Rückfall, in der Datenbank, damit ein Neustart die Entscheidung nicht aufhebt. Positionen tragen ihre Quelle (`quelle`), die Fahrzeugliste zeigt TRACKER statt LIVE. Migration `0058`.

- **Tracker: feste Ortungsgeräte im Fahrzeug.** Ein Org-Admin legt unter *Tracker* ein Gerät an, koppelt es mit einem Fahrzeug und bekommt einen Einmal-Code (24 h gültig, nur einmal sichtbar); das Gerät tauscht ihn beim Einrichten gegen sein Token. Danach meldet es die Position von selbst — **nur**, solange das Fahrzeug in einem Konvoi mit Status `active` oder `running` eingeplant ist; sonst sagt die Instanz dem Gerät `schweigen`. Positionen tragen die Messzeit des Geräts, nachgereichte Punkte aus dem Funkloch setzen die Karte nicht zurück, und ein Fahrzeug in Haupt- und Unterkonvoi erscheint in beiden. Kanäle `stable`/`beta`/`nightly` je Gerät, Sperren, Neu-Einrichten, Audit-Log. Geräte-API unter `/api/geraete/` (Protokoll, Firmware und Simulator im Repo ConvoyPlan-Tracker), Migration `0057`. Anwenderdoku: `wiki/Tracker.md`.

- **Anmeldung der Begleit-App über den Browser.** Die ConvoyPlan-App kann sich jetzt über den Browser des Telefons anmelden (OAuth 2.1 mit PKCE, RFC 8252) — mit Passwort, MFA oder Passkey auf der normalen Anmeldeseite der Organisation, ohne eigene Passwortmaske in der App. Fest eingebauter Client `convoyplan-companion` mit genau einer Redirect-URI (`de.convoyplan.companion:/oauth`), keine Freigabeliste, unabhängig vom MCP-Schalter und von der MCP-Richtlinie der Organisation. Bei einer schon bestehenden Browser-Sitzung fragt `/oauth/app` einmal nach. Access-Tokens 15 Minuten mit eigener Audience (`<instanz>/api`), Refresh-Tokens 90 Tage ohne Nutzung, mit Rotation. Abschaltbar mit `APP_OAUTH_ENABLED=false`; die App erkennt den Weg an `convoyplan_app_client_id` in `/.well-known/oauth-authorization-server` (zusätzlich `app_oauth` in `GET /api/version`). Migration `0054`.

- **Passkey im Vorschlagsmenü des E-Mail-Felds.** Auf beiden Anmeldeseiten bietet der Browser vorhandene Passkeys jetzt direkt beim Klick ins E-Mail-Feld an (Conditional Mediation) — auswählen, bestätigen, angemeldet. Der Knopf **Mit Passkey anmelden** bleibt für Browser ohne dieses Menü und für Passkeys auf einem anderen Gerät. Die stille Anfrage wird vor Ablauf der Challenge erneuert und vom Knopf beendet, bevor er seine eigene stellt.

- **Anmelden mit Passkey.** Neben E-Mail und Passwort gibt es auf beiden Anmeldeseiten (Organisation und Superadmin) **Mit Passkey anmelden** — Fingerabdruck, Gesichtserkennung oder Geräte-PIN, ohne Adresse und ohne Passwort. Eingerichtet und entfernt werden Passkeys im eigenen Konto (Planung: *Konto → Passkeys*, Adminportal: *System → Passkeys*); das Einrichten verlangt das aktuelle Passwort. Die Instanz verlangt Benutzerverifikation, deshalb folgt auf eine Passkey-Anmeldung kein TOTP-Schritt. Relying Party ist die Domain aus `APP_BASE_URL` — eine Instanz, die mit `https://convoyplan.example.com` aus der Vorlage läuft, muss den Wert richtig setzen, sonst lässt sich kein Passkey anlegen. Neue Abhängigkeit `webauthn` (py_webauthn), Migration `0053`. Anwenderdoku: `wiki/Sicherheit-und-Datenschutz.md`, „Passkeys".

- **Durchfahrtshöhen entlang der Route.** Das Routing mied Unterführungen unter der Höhe des höchsten Fahrzeugs schon immer, aber still. Jetzt stehen die Höhenbeschränkungen, unter denen die Route hindurchgeht, mit Kilometer, Höhe und Spielraum in der Planungsansicht und im Marschbefehl (Stufen *eng* < 10 cm, *knapp* < 30 cm, *frei*). *Eng* gibt es, weil GraphHopper `max_height` auf 10 cm rundet. Brücken **ohne** Höhenangabe in OSM sucht die Planung auf Knopfdruck entlang der Linie (Overpass), Autobahn und Kraftfahrstraße erst auf Nachfrage. Migrationen `0055` und `0056`. Anwenderdoku: `wiki/Konvoi-Planung.md`, „Durchfahrtshöhen".

- **Die Statusseite sagt, warum eine Funktion gestört ist.** Unter „Nicht verfügbar" steht jetzt ein Grund in Anwendersprache: Kartendaten werden geladen, die Straßenkarte wird neu aufgebaut (mit Dauer), die Region wird gewechselt, eine externe Quelle antwortet nicht. Nur was nicht angekündigt ist, rät zum Melden. `GET /api/status/public` trägt dafür `reason` je Funktion, weiterhin ohne Anbieter- oder Dienstnamen.

- **Graph-Aufbau im Admin-Portal.** Unter **System → Kartenregion** steht, wenn GraphHopper außerhalb eines Regionswechsels baut (nach einem Update, einem Neustart ohne fertigen Graphen), mit Beginn und Dauer. Ein Import, der nach vier Stunden noch nicht fertig ist, erscheint als „Import ohne Abschluss", mit Hinweis auf das Container-Log.

### Changed

- **`/authorize`, `/token`, `/revoke` und die AS-Metadaten bleiben bei abgeschaltetem MCP montiert**, solange die App-Anmeldung an ist. MCP-Clients tauschen dort bei abgeschaltetem MCP weder Codes noch Refresh-Tokens; die Metadaten kündigen dann weder `/register` noch MCP-Scopes an.
- **Ein Passwortwechsel beendet auch MCP-Verbindungen beim nächsten Erneuern.** Refresh-Tokens merken sich die `token_version` des Benutzers; weicht sie ab, ist die Kette zu Ende. Bisher holte sich ein Client nach dem Passwortwechsel mit dem alten Refresh-Token ein frisches Access-Token. Gilt für Tokens ab diesem Release.

- **Der Eintrag für den EventTracker bringt die Instanz mit.** Nach dem Anlegen oder Erneuern einer Aktionsseite steht im Eintrag zusätzlich `"convoyplan":"https://<instanz>"`. Der EventTracker (ab RettTechSolutions/Convoyplan-EventTracker#7) nimmt die Adresse von dort, der Installer fragt nicht mehr nach ihr — ein Eintrag, einmal kopieren. `CONVOYPLAN_URL` im EventTracker darf weiter gesetzt sein und gilt dann vor dem Feld.

- **GraphHopper 10.2.** Mit Abbiegeverboten (siehe *Fixed*) brach der Import von 9.1 an gültigen Relationen mit Via-Weg ab (GraphHopper #3086), und der Container startete in Dauerschleife neu. Anders als unter 2026.7.0 angekündigt bleibt es deshalb nicht bis nach den Weihnachtskonvois bei 9.1. Die Fassung steht jetzt im Graph-Fingerprint, weil sich das Speicherformat ändert. `car` rechnet ohne Contraction Hierarchies: Mit Abbiegeverboten wären sie die teuerste Phase des Imports gewesen, und genutzt hätte sie nur „schnell" ohne Fahrzeughöhe.

- **Kein Regionswechsel mitten in einen Graph-Aufbau.** Ein sofortiger Wechsel wird abgelehnt (409), solange GraphHopper herunterlädt oder importiert. Ein geplanter darf angefordert werden; der Updater startet ihn erst, wenn Termin erreicht **und** Aufbau fertig ist, und das Panel zeigt, dass er wartet. Ein hängender Import hält nichts auf.

### Fixed

- **Zustimmungsschirm für KI-Clients schickte Mitglieder auf die Superadmin-Anmeldung.** Wer ChatGPT & Co. verbinden wollte und nur in seiner Organisation angemeldet war (der Normalfall), landete von `/oauth/consent` auf `/admin` — das Wurzel-Layout kannte die Seite nicht als öffentlich und verlangte eine globale Sitzung, die nur Superadmins haben. Ohne Anmeldung ging zudem der Rücksprung verloren. Die Seite prüft die Anmeldung selbst und steht jetzt in `PUBLIC_ROUTES`.

- **Absagen am Token-Endpunkt kamen als 500.** Der OAuth-Provider warf `TokenError` innerhalb einer Datenbanksitzung; weil das eine eingefrorene Dataclass ist, scheiterte `contextlib` am Zuweisen des Tracebacks. Betroffen war etwa ein deaktiviertes Konto, dessen MCP-Client sein Token erneuern wollte — statt `invalid_grant` gab es einen Serverfehler.

- **Abruf-Adresse der Aktionsseiten beginnt mit `https://`.** Der Org-Admin zeigte `http://…/api/public/aktion/<slug>` (und dasselbe in `CONVOYPLAN_URL` für den EventTracker), obwohl die Instanz nur per HTTPS antwortet. uvicorn nahm `X-Forwarded-Proto` von Caddy nicht an, weil `--forwarded-allow-ips` auf `127.0.0.1` stand und Caddy aus dem Docker-Netz kommt. Wer die Adresse übernahm, lief in die Umleitung auf https; Node fetch verwirft dabei den Authorization-Kopf, der Abruf endete in 404 und die öffentliche Seite blieb leer. Die Compose-Datei setzt jetzt `FORWARDED_ALLOW_IPS=*` für das Backend — vertretbar, weil es keinen Port veröffentlicht und nur Caddy es erreicht —, der Entrypoint reicht den Wert an uvicorn durch. Bereits angelegte Seiten brauchen nichts: die Adresse wird bei jeder Anzeige neu gebaut; im EventTracker eingetragene `http://`-Adressen auf `https://` umstellen.

- **Abbiegeverbote aus OSM werden beachtet.** `car` und `truck` liefen ohne `turn_costs`, GraphHopper ignorierte damit jedes `type=restriction`. Gemeldet an der B 472 bei Peißenberg (Anschluss WM 15): Die Route nahm die Auffahrt hinauf und bog an ihrer Spitze per Haarnadel in die Gegenrichtung ab, über ein `only_right_turn` hinweg.

- **Ein `docker compose pull` von Hand warf eine Instanz auf Stable zurück.** Den Update-Kanal setzte der Updater nur in seiner eigenen Umgebung durch; die `.env` des Hosts blieb auf dem `:latest` des Installers. Eine Nightly- oder Beta-Instanz tauschte so still auf das ältere Stable-Image zurück, samt Neuaufbau des Routing-Graphen. Der Updater schreibt die fünf `*_IMAGE`-Zeilen jetzt beim Start und nach jedem Kanalwechsel in die `.env` zurück; Mirror, Digest und Zeilen in Anführungszeichen bleiben stehen.

- **Gültige Lizenzschlüssel galten an manchen Tagen als abgelaufen.** Seit Python 3.11 liest `date.fromisoformat` auch `YYYYMMDD` und machte aus einer Unix-Zeit in `exp` je nach Ziffernfolge ein Datum im Jahr 1823. Reine Ziffernfolgen gehen jetzt zuerst als Zeitstempel durch.

### Security

- Begründete Ausnahmen in `.trivyignore`: Jackson- und httpcore5-Funde im GraphHopper-JAR (9.1 und 10.2; nur im internen Netz erreichbar, einziger Client ist das Backend) und zwei Go-Stdlib-CVEs in den docker-CLI-Binaries des Updaters (betreffen die Server-Seite, der Updater ist nur Client).
## [2026.7.0] – 2026-10-02

### Added

- **Öffentliche Aktionsseite: Konvois verzögert und vergröbert zeigen.** Eine Organisation kann Konvois öffentlich verfolgen lassen — für Hilfskonvois, Presse oder den Bildschirm bei einer Veranstaltung. Ausgeliefert wird die Seite nicht von der Instanz, sondern von der eigenen Anwendung **Convoyplan-EventTracker**, die einmal pro Minute `GET /api/public/aktion/{slug}` mit ihrem Abruf-Token holt. Die Instanz gibt nur Positionen heraus, die mindestens 60 Minuten alt sind; steht ein Konvoi, zeigt sie nur noch eine Rasterzelle von etwa 10 km, und die Linie endet davor. Was hinausgeht, legt eine Positivliste fest — kein interner Name, keine Kennung, nichts aus dem Fahrzeug. Unbekannt, abgeschaltet, abgelaufen oder falsches Token ergeben dieselbe 404. Verwaltet wird im Org-Admin unter **Aktionsseiten** (Titel, Konvois mit Anzeigename und Farbe, Verzögerung, Laufzeit, Vorschau, Token erneuern). Für Konvois an einer aktiven Seite entsteht ein ausgedünnter Positionsverlauf (`vehicle_position_trail`, Migration `0052`), den die Retention nach `RETENTION_POSITION_TRAIL_DAYS` (Standard 45) löscht. Anwenderdoku: `wiki/Aktionsseite.md`.

- **Pläne je Organisation und eine Organisationsgrenze im Lizenzschlüssel.** Schlüssel ab Payload v2 tragen `max_orgs`; die Grenze greift nur beim Anlegen einer Organisation, nie im Betrieb, und alte Schlüssel bleiben unbegrenzt. Auf einer gemeinsamen Hosting-Instanz setzt der Superadmin je Organisation einen Plan (Adminportal → **Pläne**, Migration `0051`). Grenzen für Fahrzeuge und Planer sind weich: gemeldet, nie abgewiesen. Hart ist nur der Ablauf — danach 14 Tage Kulanz, dann nur lesend, im Web wie über MCP.

- **Die Instanz kündigt den Ablauf ihres Lizenzschlüssels an.** Bisher merkte das erst, wer nach dem Ablauf auf den Demo-Banner stieß — mitten im Betrieb und ohne Schreibrecht. Jetzt geht 30 und 7 Tage vorher sowie beim Ablauf je eine Mail an alle Superadmins (`services/lizenz_ablauf.py`, alle 6 Stunden geprüft, `LICENSE_EXPIRY_CHECK_INTERVAL`), mit Instance ID und dem Weg zum neuen Schlüssel. Jede Stufe meldet sich einmal, auch über Neustarts hinweg; ein neuer Schlüssel fängt von vorn an. Superadmins sehen ab 30 Tagen vorher eine Hinweisleiste oben und neben „Gültig bis" eine Plakette. `GET /api/license/status` liefert dafür `expires_in_days` und `expiry_warning`.

- **Eine Organisation kann alle ihre Daten exportieren.** `GET /api/organizations/{id}/export` (Admins der Organisation, unter **Admin → Datenexport**) und `GET /api/admin/organizations/{id}/export` (Superadmin, ⬇ in der Organisationsliste) liefern ein ZIP mit `organisation.json` und den Logos: Mitglieder, Fahrzeuge, Konvois samt Wegpunkten, Routen, Positionen und Tracking-Links, Leitstellen, API-Schlüssel, KI-Freigabe, Aktivität und Audit-Log. Die Felder kommen aus dem Datenmodell, nicht aus einer Liste; ein Test hält fest, dass jede Tabelle mit Bezug zur Organisation entweder exportiert oder bewusst ausgenommen ist. Hashes, MFA-Geheimnisse und die Slugs der Tracking-Links bleiben draußen. Ein API-Key bekommt keinen Export, jeder Export steht als `org.exported` im Audit-Log. Gedacht für die Rückgabe bei Vertragsende und für den Umzug zwischen Installationen.

- **Die Karte lädt ihre Kacheln über die eigene Instanz.** Bisher holte jeder Browser die Kacheln direkt bei tile.openstreetmap.org, und die IP-Adresse jedes Nutzers — auch jedes Fahrers am Tracking-Link — ging an die OSM Foundation. Jetzt laufen sie über `/api/tiles/{z}/{x}/{y}.png`, einen Proxy mit gemeinsamem Plattencache (Volume `tile_cache`, Obergrenze `TILE_CACHE_MAX_MB`, Auffrischung nach `TILE_CACHE_MAX_AGE_DAYS`, bei Ausfall die alte Kachel). Der Kachelserver sieht nur noch die Instanz, eine Kachel wird für alle Nutzer einmal geholt, gleichzeitige Anfragen lösen einen Abruf aus. Der Endpunkt braucht keine Anmeldung (Tracking-Link) und ist je Client-IP begrenzt. Das Vorabladen entlang der Route fällt beim öffentlichen OSM-Server auf Zoom 12–14 und 1.500 Kacheln (vorher 12–16 und 8.000); mit eigenem Kachelserver in `TILE_UPSTREAM_URL` bleibt das volle Profil. Der OSM-Server steht nicht mehr in der CSP.

### Changed

- **Regionswechsel: das Panel sperrt nur noch, was auch der Updater abbräche.** Bisher wertete es den Heap-Bedarf samt 20 % Aufschlag und meldete „reicht nicht", während der Updater gegen den Bedarf ohne Aufschlag prüft und den Wechsel ausgeführt hätte. Jetzt gilt dieselbe Schwelle; passt nur der Aufschlag nicht, heißt es „knapp", mit Hinweis auf den gedeckelten Heap. Die Schätzung des Graphen auf der Platte folgt einer ersten Messung (0,58-fach statt 1,5-fach des Extracts), und der Import schreibt beim Beenden seinen Heap ins Protokoll (`GH_IMPORT_JAVA_OPTS`, Vorgabe `-Xlog:gc+heap+exit`).
- **Regionswechsel: der Wartungsmodus rechnet mit dem, was GraphHopper wirklich belegt.** Panel und Updater schrieben dem pausierten Routing den `-Xmx` des laufenden GraphHopper gut. Seit der Server den Graphen per MMAP einblendet, belegt er davon nur einen Bruchteil. Gemessen wird jetzt der anonyme Speicher seines Containers (Panel über den `dockerproxy`, Updater über die cgroup), `-Xmx` bleibt Obergrenze und Rückfall. Ein Wechsel, der nicht passt, bricht damit vor dem Download ab statt danach.
- **Installer:** `install.sh` fragt wie `install.ps1` Lizenzschlüssel und GitHub-Token ab; eine Neukonfiguration behält mit Enter Lizenz, Token und Region, und `JAVA_OPTS` bekommt nicht bei jedem Lauf eine weitere Schicht Anführungszeichen. Das Wiki beschreibt die Installation über den Installer statt über einen Repository-Klon.

### Fixed

- **Logos erscheinen wieder.** Die Branding-Antwort nannte `/uploads/logos/…`, Caddy reicht aber nur `/api/*` ans Backend durch — jedes Logo landete im 404. Ausgeliefert wird jetzt über `GET /api/branding/logos/{datei}`, SVG mit Sandbox-CSP. Der statische `/uploads`-Mount entfällt; dort lagen auch die Bildschirmfotos aus Meldungen.
- **Lizenzschlüssel im alten `iid`-Format sind an ihre Instanz gebunden.** Die Prüfung las nur `instance_id`; ein Schlüssel der frühen Lizenzmanager-Fassung galt damit auf jeder Installation.
- **Der Fahrer-Link holt die Bildschirmsperre nach einem App-Wechsel zurück.** Der Browser gibt den Wake-Lock ab, sobald die Seite verdeckt ist; zurück im Vordergrund blieb das Display bisher ohne ihn, und das Handy ging während der Fahrt aus.

### Security

- `pip` ist nicht mehr im Backend-Image — es brachte eine ungepatchte `urllib3` in `pip/_vendor` mit und wird nur beim Bau gebraucht. `fast-uri` 3.1.8 und `devalue` 5.9.4 im Frontend. Die Jackson-Funde im GraphHopper-JAR 9.1 sind begründet ausgenommen; GraphHopper bleibt bis nach den Weihnachtskonvois bei 9.1 (Review in `.trivyignore`).

## [2026.6.2] – 2026-09-30

Automatisch nach einer Dependabot-Welle geschnitten (`auto-release.yml`). Weil der für `2026.7.0` vorbereitete Stand zu diesem Zeitpunkt schon auf `main` lag, aber nie getaggt worden war, trägt dieses Fix-Release alles aus dem folgenden Abschnitt „2026.6.2 (vorbereitet als 2026.7.0)" und zusätzlich:

### Added

- **Die Quittung eines Alarms geht an den Server — und die Besatzung sieht sie.** Bisher quittierte jede Ansicht für sich; das Fahrzeug, das einen technischen Halt oder Ausfall gemeldet hatte, erfuhr nie, ob die Führung ihn gesehen hatte. Jetzt schicken Tracking-Ansicht und Fahrer-Link `{"type": "alarm_quittieren", "vehicle_id": …, "alarm_ts": …}` über den Kanal. Der Server speichert die Quittung am Fahrzeug (`convoy_vehicles.alarm_quittiert_at`/`_von`, Migration `0049`) und meldet `alarm_quittiert` an alle Verbindungen mit Gerätekennung. Die Tracking-Nutzlast führt je Fahrzeug `alarm_ts`, `alarm_quittiert_at` und `alarm_quittiert_von`. Die Besatzung sieht unter **Mein Status**, ob und von wem quittiert wurde, andere Führungskräfte sehen es unter der Meldung. Es zählt die erste Quittung, ein neuer Status setzt sie zurück, der eigene Alarm und ein Lese-Link quittieren nicht. `hello` nennt die Fähigkeit als `alarm-quittung`, damit die Companion-App weiß, ob sie senden darf.

- **Die Tracking-Nutzlast führt die Akku-Stammdaten eines E-Fahrzeugs.** `battery_capacity_kwh` und `consumption_kwh_100km` stehen jetzt je Fahrzeug neben `tank_capacity_l` und `fuel_consumption_l100km` in `GET /api/track/{slug}`. Die Companion-App rechnet damit aus dem gemeldeten Ladestand die Reichweite eines E-Fahrzeugs. Bisher kannte sie nur die Literfelder, und die sind beim E-Fahrzeug leer. Die Meldung selbst bleibt, wie sie ist: Beim E-Fahrzeug geht nur der Ladestand in Prozent über den Kanal.
- **Die Führung sieht die Reichweite eines E-Fahrzeugs.** Tracking-Ansicht und Fahrer-Link rechnen sie aus dem gemeldeten Ladestand und den kWh-Stammdaten (Akkukapazität, Verbrauch). Die Fahrzeugzeile zeigt 🔌 statt ⛽, der Tooltip nennt Ladestand, kWh im Akku und Reichweite, in kWh und nicht in Litern. Liter, die in der Meldung eines E-Fahrzeugs stünden, rechnen nicht mit. Der Konvoistatus der MCP-Werkzeuge liefert für E-Fahrzeuge dasselbe unter eigenen Schlüsseln (`akku_kapazitaet_kwh`, `verbrauch_kwh_100km`, `kwh_im_akku`, `reichweite_km`); eine Reichweite nennt er nun auch in der Liste der knappen Fahrzeuge.

- **LTS-Update-Kanal für Installationen mit Wartungsvertrag.** Neben Stable, Beta und Nightly gibt es jetzt **LTS**: eine gehaltene Versionslinie (Branch `lts/<JAHR>.<MASTER>`), die 12 Monate lang nur Sicherheits- und Fehlerkorrekturen bekommt. Wählbar ist der Kanal nur mit einem Lizenzschlüssel, der `lts_until` trägt; `PUT /api/admin/settings/update-channel` lehnt `lts` sonst mit 403 ab, `GET` meldet `lts_available` und `lts_until`. Beide Updater folgen dem neuesten Release der höchsten LTS-Linie und ziehen die Images `:lts`, die `release.yml` für Releases der Linie per `imagetools` auf deren Digests setzt. Ablauf siehe `RELEASING.md` → „LTS Lines“.

### Fixed

- **Wer eine Organisation löscht, löscht auch ihre Konvois.** `convoys.organization_id` zeigte mit `ON DELETE SET NULL` auf die Organisation; beide Lösch-Wege (Superadmin unter `DELETE /api/admin/organizations/{id}`, Inhaber unter `DELETE /api/organizations/{id}`) ließen die Konvois samt Wegpunkten, Route, Positionen und Tracking-Links ohne Zuordnung in der Datenbank zurück — unerreichbar, aber nicht gelöscht. Der Fremdschlüssel kaskadiert jetzt (Migration `0050`), unabhängig davon, auf welchem Weg die Organisation verschwindet. Die Migration löscht außerdem Konvois, die bereits verwaist sind: Jeder Konvoi wird mit Organisation angelegt, einer ohne ist für keinen Nutzer mehr erreichbar.

- **Ein Release auf einer älteren Linie bewegt `:latest` nicht mehr.** Bisher setzte jeder Tag ohne Suffix `:latest` und das GitHub-Label „Latest“ — ein Korrektur-Release `v2026.7.4`, getaggt nachdem `v2026.8.0` erschienen war, hätte `:latest` auf die ältere Linie gesetzt, und die nächste Aktualisierung einer Stable-Installation hätte deren Images gezogen. Jetzt gilt beides nur für die höchste Version (numerisch sortiert, `2026.10` > `2026.9`).

## 2026.6.2 (vorbereitet als 2026.7.0) – 2026-09-23

### Added

- **Fahrzeuge melden ihre Betriebsstofflage, die Konvoiführung sieht Füllstand und Reichweite.** Die Companion-App schickt über den Fahrer-Link Füllstand (%), Verbrauch (l/100 km) und Tankvolumen (l) als neuen Frame `{"type": "betriebsstoff", …}`; der Server prüft die Grenzen (Verbrauch über 0 bis 150, Tank über 0 bis 1500, Füllstand 0–100), verwirft eine unplausible Meldung ganz und sendet `betriebsstoff_update` an alle offenen Ansichten. Eine neue Meldung ersetzt die vorige vollständig; ein leerer Tank ist eine Meldung, „nicht gemeldet" bleibt `null`.

  Die Fahrzeugliste in Tracking-Ansicht und Fahrer-Link zeigt ein ⛽ mit dem Füllstand, ab 25 % hervorgehoben; Reichweite und Einzelwerte stehen im Tooltip. Fehlen Tank oder Verbrauch in der Meldung, rechnet die Anzeige mit den Kraftstoff-Stammdaten des Fahrzeugs — die dafür jetzt auch in der Tracking-Nutzlast stehen — und sagt das dazu. Die Meldung schreibt nie in die Stammdaten zurück; die Tankstopp-Planung bleibt, wie sie war.

  Die Führung trägt eine per Funk durchgegebene Lage in der Tracking-Ansicht nach — im selben ✎-Feld wie die Stärke, über `PATCH /api/convoys/{id}/vehicles/{vehicle_id}/betriebsstoff` (Rolle `fahrer`, dieselben Grenzen, dieselbe Nachricht an alle offenen Ansichten).

  Über den MCP-Server ebenso: `fahrzeug_betriebsstoff_melden` (Scope `fleet:status`, Bereich *Status*) meldet, meist genügt der Füllstand. `konvoi_status` liest je Fahrzeug Füllstand und Reichweite und für den Verband, wer knapp ist und wer nichts gemeldet hat. Der Bereich heißt jetzt *Live-Positionen, Marschstatus, Mannschaftsstärke und Betriebsstoff*.

  Wie Status und Stärke wird auch die Betriebsstoffmeldung dem Absender quittiert, wenn sie eine `client_id` trägt: höchstens einmal verarbeitet, bei einer Ablehnung mit Grund (`invalid-betriebsstoff`, `vehicle-not-in-convoy`, `vehicle-taken` …). Der Server kündigt das eigens an (`hello` mit `"ack-betriebsstoff"` in `features`), damit ein Client gegen einen Server, der nur Status und Stärke quittiert, nicht auf eine Quittung wartet, die nie kommt.

- **Ein Fahrzeug sendet nur noch von einem Gerät.** Bisher ließ sich derselbe Wagen in der Begleit-App und auf der Trackingseite im Browser gleichzeitig wählen; beide schrieben in dieselbe Positionszeile, und die Karte sprang zwischen zwei Standorten. Die Belegung sitzt jetzt am Server und gilt für Fahrer-Link, Begleit-App und angemeldetes Tracking zugleich: Ein Gerät weist sich mit `?client=` aus, belegt beim Wählen, hält die Belegung mit jedem Frame und gibt beim Abwählen frei. Nach fünf Minuten ohne Frame oder per „GPS-Freigabe zurücksetzen" wird das Fahrzeug frei — ein Verbindungsabriss allein gibt nicht frei, das Funkloch ist der Normalfall. Fremde Frames werden verworfen, und nur der Absender erfährt es. Im Web steht ein belegtes Fahrzeug gesperrt mit „belegt" in der Wahl.

  Clients ohne Kennung — App-Fassungen, die noch nicht aktualisiert sind — werden nie abgewiesen und bekommen keine neuen Nachrichtentypen; was sie senden, belegt ein freies Fahrzeug trotzdem für alle anderen.

- **Der Fahrer-Link quittiert Status- und Stärkemeldungen.** Wer „Angekommen" tippt, erfuhr bisher nur über das eigene Echo im Broadcast, dass die Meldung durch war — ohne Absender, ohne Grund bei einer Ablehnung, und ein im Funkloch verlorener Frame sah aus wie einer, auf den die Antwort noch aussteht. Ab Protokoll 2 meldet sich der Server beim Verbinden mit `hello`, und ein Status- oder Stärke-Frame mit `client_id` bekommt eine Quittung nur an den Absender: `ok` mit den übernommenen Werten oder `rejected` mit Grund (`vehicle-taken`, wenn ein anderes Gerät das Fahrzeug hält).

  Eine wiederholte Meldung wird höchstens einmal verarbeitet: Schickt ein Gerät nach einem Abriss denselben technischen Halt noch einmal, bekommt es die Quittung des ersten Durchlaufs, und bei allen Beteiligten geht **kein zweiter Alarm** los. Ohne `client_id` bleibt der Kanal wie bisher — die PWA und ältere Apps merken nichts davon. Die Begleit-App zeigt die Quittung als Zeile über den Statusknöpfen und eine Ablehnung rot mit Grund.

- **Abbiegehinweise im Fahrer-Link.** `/api/track/{slug}` liefert die Anweisungen des Roadbooks als `route_steps` mit dem Meter, an dem das Manöver auf der Linie liegt. Wer über einen Fahrer-Link ein Fahrzeug gewählt hat, sieht oben auf der Karte das nächste Manöver ab der eigenen Position — Pfeil, Entfernung, Hinweis. Der neue Reiter **Route** im Seitenmenü führt alle Hinweise mit Kilometrierung, auch für Beobachter; der Stand bezieht sich dort ausdrücklich auf die Verbandsspitze.

- **Die Abbiegehinweise fahren mit: `/api/track/{slug}` liefert sie als `route_steps`.** Jeder Hinweis trägt den Meter, an dem das Manöver auf der Linie liegt — gemessen entlang der ausgelieferten Geometrie, nicht aus GraphHoppers Teilstrecken aufsummiert, damit ein Empfänger, der seinen Standort auf dieselbe Linie projiziert, auf den Meter genau vergleichen kann. Die ConvoyPlan Companion-App zeigt daraus im Fahrermodus, auf dem Sperrbildschirm und am Autodisplay das nächste Manöver — und die Tracking-Ansicht im Browser ebenso: Wer über einen Fahrer-Link ein Fahrzeug gewählt hat, sieht oben auf der Karte Pfeil, Entfernung und Hinweis ab der eigenen Position, darunter wie bisher den nächsten Streckenpunkt. Beobachter-Links zeigen kein Manöver: gegen die Verbandsspitze gerechnet gälte „In 300 m rechts" für das Schlusslicht nicht. Stattdessen führt das Seitenmenü einen Reiter **Route** mit allen Hinweisen samt Kilometrierung — für alle, die den Link öffnen. Gefahrene Hinweise sind ausgegraut, der nächste ist hervorgehoben und nennt die Entfernung ab der Verbandsspitze; ohne Live-Position steht die Liste ohne Stand da.

  Der Meter wird bei der Routenberechnung mit den Roadbook-Anweisungen gespeichert; eine Migration braucht es nicht. Routen, die vorher berechnet wurden, bekommen ihn ersatzweise aus den Teilstrecken, auf die Linienlänge gestreckt — genauer wird es nach einer Neuberechnung. Importierte Routen haben keine Hinweise.

- **Roadbook: die Route zum Ausdrucken.** Im Export-Tab erzeugt **🧭 Roadbook (PDF)** eine Übersichtskarte mit Start, Ziel und nummerierten Wegpunkten und darunter jede Navigationsanweisung der Route — Richtungspfeil, Abbiegehinweis mit Straßennummer, Kilometrierung ab Start und Strecke bis zur nächsten Anweisung. Wegpunkte stehen mit ihrer Nummer von der Karte, Planzeiten und Haltedauer in der Liste, das Ziel mit der geplanten Ankunft.

  Die Anweisungen entstehen bei der Routenberechnung und werden mit der Route gespeichert (Migration `0047`), damit der Ausdruck genau die geplante Route beschreibt. Bestehende Routen brauchen dafür einmal eine Neuberechnung. Die Karte rendert der Server aus OSM-Kacheln (`ROADBOOK_TILE_URL`); ohne Kachelserver entsteht das Roadbook trotzdem, dann mit der Route auf neutralem Grund.

- **Fahrzeuge melden ihre Mannschaftsstärke, die Konvoiführung liest sie ab.** Im Fahrer-Link stehen unter den Kurz-Stati drei Felder — Führer, Unterführer, Mannschaften; die Gesamtzahl rechnet ConvoyPlan und speichert sie nicht, damit sie nicht von ihren Summanden abweichen kann. Gemeldet wird auf Knopfdruck, nicht beim Tippen.

  In der Tracking-Ansicht steht die Stärke je Fahrzeug in der Notation `0/1/8//9` und darüber die Verbandsstärke. Sie unterscheidet zwei Fälle, die eine Zahl allein verwischt: **nicht gemeldet** (`–/–/–`, zählt nicht in die Summe, wird als offene Meldung ausgewiesen) und **unbesetzt** (`0/0/0//0`, eine Aussage). Wer in der Planung eine **Sollstärke** hinterlegt, sieht Abweichungen hervorgehoben — das Soll ändert dabei nie die Meldung der Besatzung, und die Meldung nie das Soll.

  Gespeichert wird eine Zahl, kein Name: zu keiner Meldung steht in ConvoyPlan, wer an Bord ist.

  Über den MCP-Server geht dasselbe: `fahrzeugstaerke_melden` (Scope `fleet:status`, Bereich *Status*) meldet, `konvoi_status` liest Stärke je Fahrzeug und Verbandsstärke zurück. Auch dort bleibt „nicht gemeldet" `null` und wird nicht zu `0/0/0` — ein Modell, das beides gleich gezeigt bekäme, erzählte es auch gleich weiter.

- **Die Regelbesatzung steht am Fahrzeug und muss nicht in jedem Konvoi neu getippt werden.** Das Fahrzeugformular nimmt sie beim Anlegen *und* beim Bearbeiten entgegen, in derselben Notation wie überall: Führer/Unterführer/Mannschaften, die Gesamtzahl daneben. Sie ist ein Stammdatum — mit wem dieses Fahrzeug üblicherweise ausrückt.

  Beim Hinzufügen zu einem Konvoi wird sie als **Sollstärke** übernommen, und zwar einmalig: Wer die Regelbesatzung später pflegt, schreibt damit keinen fertig geplanten Verband um. Bringt der Aufruf selbst eine der drei Zahlen mit, gilt diese — eine Angabe für *diesen* Marsch wird nicht aus den Stammdaten aufgefüllt.

  Leer heißt „nicht angegeben" und nicht „niemand": ein Fahrzeug ohne Eintrag fährt nicht nachweislich unbesetzt. `0/0/0` ist dagegen eine Aussage. Ein geleertes Feld löscht eine frühere Angabe — bis hierher überging das Bearbeiten jedes geleerte Feld, sodass auch ein einmal eingetragener Funkrufname oder ein Tankvolumen nicht mehr wegzubekommen war.

  Über den MCP-Server ebenso: `fahrzeug_anlegen` und `fahrzeug_aktualisieren` nehmen die drei Zahlen entgegen, `fahrzeuge_auflisten` weist sie aus.

### Changed

- **Die Installation braucht deutlich weniger Speicher und Platz.** Drei Stellen, jede für sich.

  Der Routing-Server hält den fertigen Graphen nicht mehr im Java-Heap, sondern blendet ihn ein (`GH_DATAACCESS=MMAP`, Standard): der Kernel hält ihn im Seitencache und gibt ihn unter Speicherdruck frei, statt dass die JVM bis `-Xmx` wächst und nie wieder etwas zurückgibt. `JAVA_OPTS` bemisst nur noch den Import, der dafür als eigener Schritt vor dem Server läuft (`graphhopper/entrypoint.sh`). Der Server bekommt zusätzlich einen Kollektor, der ungenutzten Heap im Leerlauf zurückgibt, und beendet sich bei `OutOfMemoryError`, statt mit gesundem `/health` nicht mehr zu routen. `GH_DATAACCESS=RAM_STORE` stellt das alte Verhalten her.

  Das Backend-Image kommt ohne `libgdal-dev` aus — kein Import hat es je gebraucht, es zog nur die komplette GDAL/PROJ/HDF5-Kette in das Laufzeitimage. Alle Abhängigkeiten werden als fertige Wheels installiert (`--only-binary`), und die Tests bleiben draußen (`.dockerignore`).

  Das Frontend-Image installiert zur Laufzeit nur noch, was der Server wirklich lädt (`maplibre-gl`, `qrcode`, `svelte-dnd-action`): der PWA-Plugin, `workbox-window` und Typdefinitionen sind Bauzeit-Abhängigkeiten und stehen jetzt auch so in `package.json` — die Laufzeit-`node_modules` schrumpfen von rund 230 MB auf unter 50 MB, und Vite, TypeScript, Babel und esbuild sind aus dem ausgelieferten Image verschwunden.

### Changed

- **Der Region-Job der CI sagt jetzt, warum er umfällt.** Sein Nachweisschritt griff direkt nach dem Regionswechsel per `docker compose exec` auf GraphHopper zu. Startet der Container in genau diesem Moment neu — `restart: unless-stopped` und `-XX:+ExitOnOutOfMemoryError` erlauben das jederzeit —, endet der Zugriff mit `exit 137` und **einer einzigen Zeile Ausgabe**, weil der Schritt an seiner eigenen Fehlerbehandlung vorbei stirbt. Am 2026-09-21 war das so, gleichzeitig auch auf `main`, und es ließ sich nicht entscheiden, ob der Runner schuld war oder der Regionswechsel wirklich kaputt ist.

  Der Zugriff wird jetzt eine Minute lang wiederholt, und wenn er dann immer noch nicht geht, gibt der Job Containerzustand (`OOMKilled`, `ExitCode`, `RestartCount`), Speicherlage und die letzten GraphHopper-Logs aus. Die Zusicherungen selbst bleiben unverändert scharf: geprüft wird weiterhin, dass `.region` auf Berlin zeigt und eine Route herauskommt — eine Wiederholung, die eine falsche Region oder eine tote Route durchwinkt, wäre kein Härten, sondern ein abgeschalteter Test. Genau das hält `.github/workflows/tests/test_region_beleg_diagnose.sh` fest; er schneidet den Schritt aus `ci.yml` heraus und fährt ihn gegen Attrappen, ohne Container und ohne Netz.

### Fixed

- **Ein Fahrzeug sendet jetzt nur noch von einem Gerät gleichzeitig.** Wurde ein Fahrzeug in der Begleit-App gewählt, ließ es sich auf der Tracking-Seite im Browser noch einmal auswählen — beide schrieben in dieselbe Positionszeile, die Karte sprang zwischen zwei Standorten. Der bisherige Schutz im Web („hat schon eine Position = vergeben") kannte nur der Browser, und eine Position blieb liegen, sobald niemand mehr sendete — das Fahrzeug war danach dauerhaft als „belegt" ausgegraut.

  Die Belegung sitzt jetzt am Server und gilt für Fahrer-Link, Begleit-App und angemeldetes Tracking gleichermaßen: Wer ein Fahrzeug wählt, belegt es, alle anderen Geräte sehen sofort „belegt" und können es nicht mehr wählen. Frei wird ein Fahrzeug, sobald das Gerät abwählt, die Seite schließt oder den Konvoi verlässt, nach fünf Minuten ohne Meldung (ein kurzes Funkloch gibt nicht frei) oder sofort über „GPS-Freigabe zurücksetzen" in der Fahrzeugliste. War ein anderes Gerät schneller, nimmt die Ansicht die eigene Wahl zurück und sagt, dass das Fahrzeug bereits von einem anderen Gerät sendet.

- **Das Backend-Image bringt die Schriften für PDF-Exporte wieder selbst mit.** Marschbefehl, Systembericht und jetzt das Roadbook laden DejaVu aus `/usr/share/fonts`. Das Slim-Image hat keine Schriften — sie kamen bisher unbemerkt über `libgdal-dev` → `fontconfig` mit, und das ist mit #521 entfallen. `fonts-dejavu-core` steht jetzt ausdrücklich im Dockerfile, und der Bau bricht ab, wenn die Dateien fehlen, statt dass erst der erste Export mit einem Serverfehler endet.

- **In der Fahrzeugliste der Tracking-Ansicht lagen die Angaben am Telefon übereinander.** Das „LIVE"-Abzeichen stand mitten in der Mannschaftsstärke, der Fahrzeugname war auf einen Strich zusammengeschoben — betroffen waren die Tracking-Ansicht und der Fahrer-Link gleichermaßen.

  Die Zeile durfte nicht umbrechen. In der Schublade am Telefon (`min(320px, 85vw)`) passen Name, Funkrufname, Sonderfunktion, „LIVE", Stärke und Status nicht nebeneinander; schrumpfen durfte aber allein der Name, alles dahinter lief über und legte sich über die rechte Hälfte. Jetzt rutscht die rechte Gruppe als Ganzes in eine zweite Zeile, statt einzelne Abzeichen abzuschneiden — im Einsatz ist die halbe Stärkeangabe schlimmer als eine Zeile mehr.

  Dazu ist die Schublade am Telefon breiter geworden — `min(400px, 90vw)` statt 320 px, 300 px und 88 vw: ein Wert für Tracking-Ansicht, Fahrer-Link **und** Planung, wo vorher drei standen. Die Leiste ist dort die Arbeitsfläche; die Karte dahinter braucht nur so viel Rand, dass ein Tippen darauf die Schublade wieder schließt.

  `frontend/e2e/fahrzeugzeile-passt-in-die-leiste.spec.ts` misst dafür Kästen statt Text: dass zwei Angaben sich überdecken, sieht ein `toContainText` nicht, und ein Bildschirmfoto nur, wenn jemand hinschaut.

- **Der Demo-Einstieg landete auf der Anmeldemaske.** Wer `/demo` aufrief, wurde nach `/admin` umgeleitet — auf die eine Seite, an der er sich mangels Zugang gerade nicht anmelden kann. Der Wächter im Wurzel-Layout schickt jeden nicht angemeldeten Aufruf eines nicht-öffentlichen Pfades dorthin, und `/demo` stand nicht auf der Liste der öffentlichen Pfade. Dasselbe traf den Abmeldelink aus der Nachfrage-E-Mail (`/demo/abmelden`): Wer abbestellt, hat keine Sitzung mehr — das ist dort der Normalfall.

  Die Demo-Seite selbst war nie defekt, sie wurde nur nicht erreicht. Sichtbar wird so ein Fehler erst im Zusammenspiel mit dem Layout darüber; `frontend/e2e/demo-einstieg.spec.ts` ruft die Seiten deshalb als echten Seitenaufbau ohne Sitzung auf und hält fest, dass keine davon auf `/admin` führt.

- **Ein Umsortieren der Wegpunkte änderte die Route nicht und war nach der Berechnung wieder weg.** Die Reihenfolge ließ sich ziehen und wurde auch gespeichert — die Routenberechnung ignorierte sie und schrieb sie anschließend zurück auf den alten Stand.

  Der Grund war ein Kreis: Die Berechnung sortierte die Wegpunkte für die Anfrage nach ihrer Lage entlang der **vorherigen** Route und leitete danach den `order_index` wieder aus der **neuen** Route ab. Die neue konnte deshalb gar nicht anders aussehen als die alte, und die von Hand gezogene Reihenfolge ging zweimal verloren: einmal auf dem Hinweg, einmal auf dem Rückweg. Was von Hand sortiert wurde, gilt jetzt — gefahren wird die Liste, nicht umgekehrt.

  Die Projektion auf die vorherige Route bleibt dort, wofür sie gedacht war: Die automatisch vorgeschlagenen **Technischen Halte und Tankstopps** hängt die Oberfläche ans Listenende, obwohl sie in der Mitte liegen. Sie werden einmal eingeordnet — danach stehen sie in der Liste und lassen sich verschieben wie jeder andere Wegpunkt. Der Umweg von mehreren hundert Kilometern, gegen den die Projektion eingeführt wurde, kommt damit nicht zurück.

  Welcher Wegpunkt eingeordnet wird, entscheidet dabei seine **Herkunft** und nicht seine Position: Ein Vorschlag der Anwendung wird beim Anlegen als „noch nicht einsortiert" vermerkt, und der Vermerk verfällt, sobald er einen Platz hat — durch die Berechnung, durch Ziehen in der Liste oder durch ein ausdrücklich gesetztes Ziel. Ein Technischer Halt, den jemand bewusst als **letzten** Wegpunkt setzt, bleibt damit auch dort. Bestehende Konvois behalten bei der ersten Berechnung nach dem Update genau das bisherige Verhalten (Migration `0046`).

  Der Zeitplan rechnet weiter mit der tatsächlichen Kilometrierung, nur sortiert sie nichts mehr um. Fährt die Route ein Stück doppelt, steigt sie trotzdem monoton, statt eine negative Teilstrecke und damit eine rückwärts laufende Ankunftszeit zu ergeben.

- **Die Tracking-Ansicht zeigte „Getrennt", obwohl nichts getrennt war.** Zwei Ursachen, die sich zu einer Anzeige addierten.

  Erstens hing der Live-Kanal am Erstabruf: Konvoi, Route und Positionen standen in **einem** `Promise.all`, und erst danach wurde die WebSocket aufgebaut. Blieb eine der drei Anfragen hängen — `fetch` kennt von sich aus kein Zeitlimit —, passierte gar nichts mehr: keine Fahrzeugliste, kein Kanal, dauerhaft „Laden…" und daneben „Getrennt", obwohl noch kein einziger Verbindungsversuch gelaufen war. Die drei Abrufe scheitern jetzt jeder für sich, haben ein Zeitlimit und eine Schaltfläche *Erneut laden* samt Begründung — und der Kanal baut sich vor ihnen auf, unabhängig von ihrem Ausgang.

  Zweitens kannte die Anzeige nur „verbunden" und „getrennt". Damit stand „Getrennt" auch während des Aufbaus und in jeder Sekunde einer Wiederverbindung da, also genau dann, wenn sie nichts aussagt. Jetzt unterscheidet sie **Live**, **Still** (Verbindung steht, nur nichts los), **Verbindet…** und **Getrennt** — letzteres erst, wenn der Aufbau zehn Sekunden lang nicht klappt. Dieselben Begriffe benutzt die Begleit-App.

- **Der öffentliche Tracking-Link verband sich nach einem Abriss nie wieder.** Ein Tunnel, ein Netzwechsel, ein gesperrtes Telefon — und die Karte fror ein, bis jemand die Seite neu lud. Der Kanal baut sich jetzt selbst wieder auf (wachsender Abstand, sofort bei zurückkehrendem Netz oder beim Zurückholen der Seite) und erkennt tote Verbindungen an ausbleibenden Meldungen. Ein widerrufener Link führt zu einem Hinweis statt zu endlosen Versuchen, ein abgelaufener Passwortlink zurück zur Passwortabfrage.

- **Zwei der drei Ansichten in ChatGPT blieben leer.** Der Rahmen zeichnet, sobald die Werkzeugantwort da ist — und ChatGPT setzt sie, bevor das Dokument läuft. Das Widget stand im HTML aber **hinter** dem Rahmen und war zu diesem Zeitpunkt noch nicht geladen; der erste Zeichenversuch lief deshalb ins Leere. Dass überhaupt etwas zu sehen war, lag daran, dass ChatGPT die Globals manchmal noch einmal nachmeldet. Das Widget steht jetzt vorne.

  Unabhängig davon rief die Statusansicht eine Hilfsfunktion auf, die nur in der Konvoi-Übersicht stand — in ihrer eigenen Datei gab es sie nicht, und sie scheiterte damit bei **jedem** Aufruf. Beide Ansichten benutzen jetzt dieselbe Abbildung aus `rahmen.html`.

  Beides blieb unbemerkt, weil der Rahmen die Ausnahme abfängt und eine ruhige Fläche hinterlässt statt einer Fehlermeldung — und weil die Tests bis jetzt nur geprüft haben, ob eine Zeichenfunktion *vorhanden* ist, nicht ob sie *durchläuft*. Zwei Tests halten jetzt beides fest.

- **ChatGPT brach die Verbindung nach dem Zustimmen ab.** Die Instanz wies sich im Metadatendokument als `https://<domain>/` aus, hängte an die Weiterleitung nach der Zustimmung aber `iss=https://<domain>` — ohne Schrägstrich. RFC 9207 verlangt vom Programm, diesen Wert **zeichengenau** gegen den Aussteller aus der Metadata zu halten und sonst abzubrechen; ConvoyPlan kündigt ausdrücklich an, dass man sich darauf verlassen kann.

  Nachsichtige Programme wie Claude Desktop haben die Abweichung übersehen, ChatGPT nicht — und von außen sah beides gleich aus: eine Verbindung, die mit „Es ist ein Problem aufgetreten" endet. Der Aussteller entsteht jetzt an einer Stelle und in einer Schreibweise.

  Der bisherige Test hat die Abweichung mit einem `rstrip("/")` weggeschnitten und damit genau das verdeckt, worauf es ankommt. Zwei Tests halten jetzt fest, dass Metadata und `iss`-Parameter identisch sind — nicht gleichbedeutend.

  **Bestehende Zugriffstokens werden dadurch ungültig** (sie tragen den alten Aussteller). Verbundene Programme holen sich binnen 15 Minuten selbständig ein neues; niemand muss etwas neu erteilen.

### Added

- **Fehler melden und Funktionen vorschlagen — aus der Anwendung heraus, mit Bildschirmfoto.** In der Planungsansicht sitzt unten links neben *Hilfe* ein **Melden**-Knopf, im Org-Admin oben rechts. Der Dialog kennt zwei Arten, *Fehler* und *Wunsch*, und nimmt mit, was zur Einordnung nötig ist: Seite, Browser, Fassung, Fenstergröße, Konto und Organisation.

  Der wertvollste Teil ist das **Bildschirmfoto**, und es gibt es auf drei Wegen: **aufnehmen** über die Bildschirmfreigabe des Browsers (der Dialog blendet sich dafür selbst aus — sonst zeigte das Bild den Dialog statt des Fehlers), **einfügen** mit Strg+V, oder als **Datei wählen**. Keine Fremdbibliothek: Nachzeichner wie `html2canvas` malen das DOM nach, und gerade bei dem, worüber sich jemand beschwert — Karte, Schriften, überlagerte Ebenen — kommt dabei etwas anderes heraus als auf dem Schirm stand. Ein Bildschirmfoto, das etwas anderes zeigt als der Bildschirm, ist schlimmer als keines.

  **Was mitgeht, steht im Dialog** — ausklappbar, mit den tatsächlichen Werten, statt still im Hintergrund. Genau das hält `frontend/e2e/feedback-melden.spec.ts` fest: der abgeschickte Aufruf enthält die genannten Felder und **kein Feld mehr**.

  Im Adminportal gibt es dafür den Reiter **Meldungen**: Kennzahlen (offen, Fehler, Wünsche, kritisch, neu in sieben Tagen), Filter nach Art und Status, links die Liste, rechts die Meldung mit Beschreibung, Bildschirmfoto, Umgebung und interner Notiz. Status und Priorität setzt der Betreiber; **die Einschätzung des Melders bleibt daneben stehen** und wird nicht überschrieben — sie sagt, wie schlimm es sich im Einsatz angefühlt hat. Am Reiter hängt die Zahl der offenen Meldungen, schon bevor jemand hineinsieht: ein Rückmeldekanal, in den man erst hineinsehen muss, um zu merken, dass etwas darin liegt, schläft ein.

  Zwei Entscheidungen, die man sonst für Nachlässigkeit halten könnte: Das Melden ist **von der Lizenzprüfung ausgenommen** — der Demo-Modus ist der Zustand, in dem am ehesten jemand melden will, und „Bitte Lizenz eingeben" wäre darauf die unbrauchbarste Antwort. Und **Demo-Sitzungen dürfen melden**: sie laufen als erste in das, was noch nicht rund ist.

  Gelesen wird das alles **nur vom Betreiber der Instanz**. Bildschirmfotos liegen nicht unter einem ratbaren Pfad in `/uploads`, sondern hinter `GET /api/admin/feedback/{id}/screenshot`; auf einem Bild aus dem Einsatz stehen Einsatzdaten. Eine gelöschte Organisation reißt keine offene Fehlermeldung mit — Verweise stehen auf `SET NULL`, Name und Kürzel daneben als Textkopie. Anwenderdoku: `wiki/Meldungen.md`.

- **Der QR-Code eines Tracking-Links lässt sich wieder anzeigen, herunterladen und drucken.** Bisher gab es ihn genau einmal: direkt nach dem Anlegen, zum Abfotografieren vom Bildschirm. Wer den Dialog schloss, hatte den Link zwar noch in der Liste, aber keinen Code mehr — beim nächsten Fahrer blieb nur Abtippen. Jede aktive Zeile hat jetzt einen **QR**-Knopf, und sowohl dort als auch beim frisch erstellten Link stehen **PNG herunterladen** und **Drucken** bereit.

  Der Ausdruck ist ein eigenes Blatt — Konvoi, Rolle des Links, QR-Code, Adresse — und nicht die Planungsseite mit Karte und Listen. Es hängt dafür am `body` und der Rest der Seite wird im Druck ausgenommen; bliebe er nur unsichtbar, stünde sein Layout weiter im Dokument und hinge als leere Folgeseiten hinterher. Kein zweites Fenster, das ein Popup-Blocker abfangen könnte.

  Dieselbe Anzeige gibt es **in der Tracking-Ansicht selbst** unter **📱 Link weitergeben (QR)** — bei einem Fahrer-Link **Link für Mitfahrer**. Wer den Link offen hat, reicht ihn weiter, ohne acht Zeichen über den Fahrzeuginnenraum zu diktieren. Was der Code bedeutet, hängt an der Rolle und steht daneben: Der Fahrer-Link gibt Schreibzugriff weiter, der Viewer-Link nur den Blick auf den Verband. Der QR trägt dabei nur `…/track/<slug>`, nie das Sitzungstoken aus dem `sessionStorage`.

  Gespeichert wird dafür nichts, und der Server liefert nichts Neues aus: Die Adresse steht ohnehin schon in der Liste — beim Fahrer sogar in der Adresszeile. **Ein Passwort ist nirgends davon zu sehen** — nicht im QR-Code, nicht auf dem Ausdruck. Es bleibt bei der einen Anzeige unmittelbar nach dem Anlegen; der Ausdruck sagt stattdessen, dass es getrennt mitgeteilt wird, und der Dialog sagt bei einem geschützten Link ausdrücklich, dass es hier nicht zu holen ist. Widerrufene Links bekommen keinen Knopf.

- **Verwaiste MCP-Registrierungen werden aufgeräumt.** Bei Selbstregistrierung legt *jeder* Verbindungsversuch eine Zeile an — auch der abgebrochene, und Programme, die sich bei jedem Anlauf neu registrieren, hinterlassen entsprechend viele. Die Liste im Admin-Portal bestand dadurch nach kurzer Zeit überwiegend aus Karteileichen, in denen die eine Registrierung, die tatsächlich etwas trägt, nicht mehr zu finden war.

  Solche Zeilen sind jetzt als **verwaist** gekennzeichnet und lassen sich mit einem Knopf entfernen; unabhängig davon räumt der nächtliche Durchgang sie nach `RETENTION_OAUTH_CLIENTS_DAYS` (Standard 7 Tage) weg. Verwaist heißt: keine Tokens, keine Autorisierungscodes, älter als die Karenzzeit. Was eine Verbindung trägt, bleibt stehen — auch gesperrt, auch alt. Das ist kein Zugangsentzug mit anderem Namen: eine Registrierung *ist* kein Zugang, und ein laufender Verbindungsversuch überlebt das Aufräumen.

  Der Zeitpunkt ist dabei kein Detail: die toten Refresh-Tokens stehen absichtlich ihre Karenzzeit lang herum, damit die Wiederverwendungserkennung ein gestohlenes Token als Diebstahl erkennt. Ein Client mit solchen Zeilen wird deshalb *nicht* gelöscht — `ON DELETE CASCADE` nähme sie mit und entwertete genau diesen Schutz.

- **Anleitung: ConvoyPlan in ChatGPT verbinden** (`wiki/ChatGPT-verbinden.md`, im Wiki verlinkt). Der Weg dorthin heißt Developer Mode und nicht App-Verzeichnis — ein Verzeichniseintrag könnte immer nur auf *eine* Adresse zeigen und wäre für jede andere Instanz wertlos.

  Die Seite nennt die drei Stolpersteine beim Namen, an denen die Anbindung sonst scheitert: das fehlende `/mcp` am Ende der Adresse, die Verbindung, die **je Unterhaltung** eingeschaltet werden muss, und der **Haken bei den Schreibrechten** beim Zustimmen — den ChatGPT später nicht nachfordern kann, anders als andere Programme. Dazu eine Fehlersuchtabelle, was schreibende Aktionen bedeuten und was es heißt, dass gelesene Daten die Instanz verlassen.

- **Nutzungsbedingungen unter `/terms`.** Die Instanz lieferte Datenschutz und Kontakt aus, aber keine Nutzungsbedingungen — die fragt jede App-Einreichung ab, und für ein Werkzeug, das Einsatzfahrten plant, gehört der Gewährleistungsausschluss ohnehin sichtbar hin. Die Seite fasst die Lizenzlage aus `LICENSE` und `COMMERCIAL_LICENSE.md` zusammen, trennt Hersteller- von Betreiberpflichten und ordnet die KI-Schnittstelle ein. Wie die übrigen Informationsseiten mit Markdown-Zwilling (`/terms.md`), in Sitemap und `llms.txt`.

  Sie ersetzt keine juristische Prüfung und sagt das selbst: verbindlich sind die Lizenztexte, der Hersteller und der Betreiber der jeweiligen Instanz.

- **Nachweis der Domain für eine ChatGPT-App-Einreichung.** Wer diese Instanz bei OpenAI einreicht, muss belegen, dass ihm die Domain gehört. Das Token aus der Einreichungsmaske kommt in `OPENAI_APPS_CHALLENGE` und liegt dann unter `/.well-known/openai-apps-challenge` bereit. Ohne Eintrag existiert der Pfad nicht — kein Platzhalter, keine leere Antwort.

- **Alle MCP-Werkzeuge sagen jetzt, wie sie sich verhalten** (`readOnlyHint`, `destructiveHint`, `openWorldHint`, dazu ein sprechender Titel). Die Zusage, auf die es ankommt: **kein Werkzeug ist als zerstörend markiert**, weil keines etwas löscht. Drei Tests halten das fest — unter anderem, dass `read_only_hint` mit der Positivliste der schreibenden Werkzeuge übereinstimmt, damit ein Umbau die Annotation nicht still falsch stehen lässt.

- **ChatGPT zeigt ConvoyPlan-Daten jetzt als Ansicht statt als Textblock.** Drei Oberflächen kommen mit: die **Konvoi-Liste** (Abmarschzeit, Umfang, Status), die **Konvoi-Übersicht** (Marschbefehl und Fahrzeuge in Marschordnung) und der **Marschstatus** (Zusammenfassung und Status je Fahrzeug, Ausfälle zuerst).

  Der Server funktioniert ohne sie unverändert — ein Programm, das keine Oberflächen kennt, bekommt dieselbe Antwort wie bisher. Die Ansichten laden **nichts** von außen nach: kein Skript, kein Zeichensatz, kein Bild. Das Fenster spannt ChatGPT auf und die Daten darin gehören einer BOS-Organisation; was dort nachgeladen würde, säße als dritte Partei in genau dieser Sichtlinie. Dieselbe Zusage steht als Test.

  Damit die Ansichten überhaupt Daten bekommen, antworten **alle** Werkzeuge jetzt zusätzlich strukturiert (`structuredContent`) statt nur als Text. Davon hat auch jedes andere Programm etwas: die Felder sind benannt, statt aus einem Textblock gefischt zu werden. Der Textteil bleibt daneben bestehen.

- **Der Ausweis per Metadatendokument (CIMD) lässt sich im Portal schalten.** Bisher ging das nur über `MCP_ALLOW_CIMD` in der `.env` und einen Neustart. Der Schalter sitzt jetzt unter **System → KI-Schnittstelle** direkt unter dem Hauptschalter und wirkt sofort; die Umgebungsvariable ist nur noch der Ausgangswert.

  Das ist der Ausweisweg, den **ChatGPT bevorzugt** — ohne ihn fällt es auf die Selbstregistrierung zurück. Standardmäßig bleibt er trotzdem aus: eingeschaltet ruft die Instanz eine Adresse ab, die der Anfragende bestimmt. Zudrehen wirkt sofort und auch gegen einen bereits gefüllten Zwischenspeicher, weil die Prüfung davor steht.

- **Die KI-Schnittstelle lässt sich jetzt auch von ChatGPT sinnvoll benutzen.** Bisher hätte eine Verbindung aus ChatGPT für immer nur lesen können: Die Instanz wies als verfügbare Berechtigung ausschließlich `convoy:read` aus, weil ein Programm Schreibrechte bei Bedarf nachfordern können soll. ChatGPT fragt aber einmalig beim Verbinden und danach nicht mehr — „Füge Fahrzeug XY dem Konvoi hinzu" wäre dort also stets an einem Rechtefehler gescheitert, ohne einen Weg, das zu ändern.

  Der **Zustimmungsbildschirm zeigt die Rechte deshalb jetzt als Ankreuzfelder**: vorausgewählt ist, was das Programm verlangt hat; darunter steht ankreuzbar, was die eigene Rolle darüber hinaus hergibt. Abwählen geht ebenso. Die Rolle bleibt dabei die Obergrenze — ein *beobachter* bekommt Schreibrechte auch durch Ankreuzen nicht.

- **`konvois_auflisten` filtert nach Zeitraum, Status und Name.** „Welche Konvois stehen nächste Woche an?" ist damit eine Abfrage statt eines Komplettabzugs, den ein Modell selbst durchsieht. Ein abgeschnittenes Ergebnis sagt außerdem, dass es abgeschnitten ist.

- **Neues Werkzeug `organisation_details`.** Sagt, für welche Organisation eine Verbindung gilt, welche Rolle der angemeldete Benutzer dort hat und welche Werkzeuge mit den erteilten Rechten tatsächlich durchgehen — bisher war beides nur durch Ausprobieren zu klären.

- **Die Instanz sagt jetzt selbst, was sie ist — für Suchmaschinen und KI-Agenten.** Wer `https://<DOMAIN>/` abrief, bekam bis hierher ein Logo, ein Eingabefeld und einen Knopf: rund 40 Zeichen Text im ausgelieferten HTML. Für einen Menschen reicht das, für ein Sprachmodell ist es eine leere Seite — und genau dort entscheidet sich, ob ConvoyPlan überhaupt als Antwort in Frage kommt, wenn jemand seine KI nach einer Konvoiplanung fragt.

  Neu unter der eigenen Domain jeder Instanz: **`/llms.txt`** als Einstieg (samt der Aussage, wann ein Agent ConvoyPlan aufrufen soll **und wann nicht**), **`/agents.md`**, **`/auth.md`** und **`/api.md`** als Anleitung, **`/openapi.json`** als maschinenlesbare Beschreibung der anmeldefreien Endpunkte, eine **Sitemap**, eine **robots.txt** mit ausdrücklicher Erlaubnis für die großen KI-Crawler, die **Well-Known-Dokumente** (A2A Agent Card, Agent Skills, ARD-Katalog, MCP Server Card, API-Katalog nach RFC 9727, Resource-Metadaten nach RFC 9728) und **`/ask`**, das Fragen über ConvoyPlan mit passenden Seiten beantwortet — auf Wunsch als Stream.

  Dazu sechs neue Seiten, die es vorher nur auf der Marketing-Website gab: **`/about`**, **`/pricing`**, **`/developers`**, **`/docs`**, **`/contact`** und **`/privacy`**. Jede davon hat eine Markdown-Fassung, erreichbar mit angehängtem `.md`, über `Accept: text/markdown` oder mit `?mode=agent`. HTML und Markdown entstehen aus **derselben Quelle** und können deshalb nicht auseinanderlaufen. Die Startseite trägt endlich eine Überschrift — die fehlte bis hierher auch der Barrierefreiheit.

  Zwei Entscheidungen sind wichtiger als die Liste:

  **Es wird nichts angekündigt, was es auf der Instanz nicht gibt.** Die Dokumente entstehen je Anfrage aus der tatsächlichen Lage: unter welcher Domain die Instanz läuft, ob die KI-Schnittstelle montiert ist, ob ein Demo-Zugang freigeschaltet wurde. Eine Instanz unter `feuerwehr.example` verweist nicht auf `convoyplan.de`, und ein Server-Card, das einen abgeschalteten `/mcp` bewirbt, wäre schlechter als gar keines.

  **Ein Crawler bekommt dieselbe Seite wie ein Mensch.** Markdown gibt es, wer danach fragt — nicht, wer sich als Bot zu erkennen gibt. Das wäre Cloaking, und seit die Seiten ihren Inhalt serverseitig ausliefern, hätte ein Bot davon ohnehin nichts.

  Abschaltbar mit **`AGENT_DISCOVERY=false`**: dann gibt es keinen dieser Pfade, und die Startseite zeigt wieder nur die Anmeldung. Für eine Instanz, die ausschließlich intern läuft und nichts über sich erzählen soll.

- **Eine öffentliche OpenAPI-Beschreibung, ohne die Docs aufzumachen.** `/docs`, `/redoc` und die vollständige Beschreibung bleiben in Produktion abgeschaltet und per `DOCS_API_KEY` geschützt — daran ändert sich nichts. Veröffentlicht wird stattdessen unter **`/openapi.json`** eine kuratierte Teilmenge: ausschließlich Endpunkte, die ohnehin ohne Anmeldung erreichbar sind, dazu die Sicherheitsschemata, damit ein Programm erfährt, wie es an ein Token kommt.

  Die Beschreibungen darin sind **eigens geschrieben** und stammen nicht aus den Docstrings des Quelltexts. Die erklären in diesem Projekt Entscheidungen — welcher Fehler dahinterstand, welche Enumeration erschwert werden soll —, und das gehört nicht in ein Dokument, das ohne Anmeldung ausgeliefert wird. Aus demselben Grund steht dort nur die Release-Version und nicht der genaue Build: `/api/version` hält den vor anonymen Aufrufern zurück, und ein offenes Dokument darf ihn nicht hintenherum nachreichen.

  Struktur (Parameter, Antwortschemata) kommt weiterhin aus der laufenden App und kann deshalb nicht veralten. Ein Test prüft die Liste in beide Richtungen: jeder Eintrag existiert noch, und keiner davon hängt an einem Guard — ein vergessener Guard würde den Endpunkt sonst nicht nur offen lassen, sondern ihn auch noch veröffentlichen.

- **`GET /api/status/capabilities`** sagt ohne Anmeldung, welche Schnittstellen eine Instanz anbietet: ob der MCP-Server montiert ist, ob ein Demo-Zugang besteht, wo die maschinenlesbaren Beschreibungen liegen. Der richtige erste Aufruf für ein Programm, das die Instanz noch nicht kennt — beobachtbar war das ohnehin, nur eben erst nach mehreren Fehlversuchen.

- **Resource-Metadaten nach RFC 9728 für die REST-API** unter `/.well-known/oauth-protected-resource`, unabhängig von der KI-Schnittstelle. Bei abgeschaltetem MCP bleibt `authorization_servers` leer, statt auf einen Autorisierungsserver zu zeigen, den es dann nicht gibt.


### Fixed

- **Der Zustimmungsbildschirm der KI-Schnittstelle war unbenutzbar — gleich doppelt.** Wer einen MCP-Client verbinden wollte, kam bis zur Anmeldung und dort nicht weiter. Zwei unabhängige Ursachen, jede für sich schon ausreichend:

  **Der Schalter wurde am Bildschirm nicht gelesen.** Die Zustimmungsstrecke prüfte weiterhin die Umgebungsvariable `MCP_ENABLED` statt den Schalter im Portal — sie hängt als eigener Router in der Anwendung und hat den Wechsel auf die Datenbank nicht mitbekommen. Auf einer Instanz mit `MCP_ENABLED=false` in der `.env` und dem Schalter auf „an" zeigte das Portal einen aktiven MCP-Server, während der Bildschirm mit 404 antwortete. Für alle Benutzer, auch Superadmins. Jetzt gilt auch hier: Portal schlägt `.env`, in beide Richtungen.

  **Nur Superadmins kamen überhaupt an den Bildschirm.** Er liegt unter `/oauth/consent` und damit außerhalb jeder Organisation, schickt also keine Angabe mit, welche Organisationssitzung gemeint ist. Die Anfrage fiel damit auf die *globale* Sitzung zurück — und die bekommt nur, wer sich ohne Organisation anmeldet, also ein Superadmin. Ein gewöhnliches Mitglied stand mit gültiger Anmeldung vor „nicht angemeldet".

  Das war auch im Ansatz verkehrt herum: Die Organisation wird auf genau diesem Bildschirm erst *ausgewählt*. Ihn vorher an eine zu binden hieße, die Antwort vor der Frage zu verlangen. Er erkennt jetzt die **Person**, unabhängig von der Organisation, und bietet danach alle Organisationen zur Auswahl an, in denen sie Mitglied ist. Sind im selben Browser **verschiedene Personen** angemeldet, wird nicht geraten, sondern nachgefragt — eine geratene Zustimmung wäre schlimmer als eine Rückfrage. Der CSRF-Schutz gilt auf dem neuen Weg unverändert.

- **Nach der Anmeldung ging der angefangene Vorgang verloren.** Wer nicht angemeldet auf einer Seite landete, wurde zur Startseite geschickt — mitsamt einem Vermerk, wohin es danach zurückgehen sollte. Gelesen hat den Vermerk nur nie jemand: weder die Startseite noch die Organisationsanmeldung werteten ihn aus. Nach dem Anmelden landete man in der App, und der angefangene Vorgang war weg; beim MCP-Verbinden hieß das: von vorn im Client beginnen.

  Das Ziel wird jetzt durch die Anmeldekette durchgereicht. Es darf dabei nur auf diese Instanz zeigen — ein Anmeldeformular, das auf eine fremde Domain weiterleitet, wäre eine Open-Redirect-Lücke (CWE-601).

- **Der Schalter für die KI-Schnittstelle kümmert sich jetzt auch um den Reverse Proxy.** Bisher tat er nur das halbe Ding: er schaltete die Routen im Backend frei, ans Weiterleiten von außen kam er nicht heran. Bei einer Installation, die von vor dieser Schnittstelle stammt, kennt der Proxy die Pfade nicht — das Portal zeigte dann **„An" samt Verbindungsadresse, und ein Aufruf von außen landete beim Frontend**. Sichtbar war davon nirgends etwas; man musste sich per SSH auf den Server schalten, um das überhaupt zu bemerken.

  Der Reiter **System → KI-Schnittstelle** prüft den Proxy jetzt mit und sagt im Klartext, was fehlt. Der neue Knopf **Proxy reparieren** stellt die Weiterleitung her — er schreibt eine dauerhafte Proxy-Konfiguration und lädt sie sofort nach, ohne Neustart und ohne Serverzugriff. Beim Einschalten läuft die Auffrischung ohnehin automatisch mit.

  Geprüft wird die **laufende** Konfiguration, nicht eine Datei auf der Platte. Das ist der Unterschied, der den Fehler überhaupt erst sichtbar macht: die Datei kann längst stimmen, während der Proxy-Container noch mit der alten Konfiguration läuft — genau dieser Fall lag vor.

  Zwei Grenzen benennt das Portal statt sie zu verschweigen: ohne hinterlegte Setup-Werte lässt sich keine Konfiguration erzeugen (dann erscheint der Knopf gar nicht), und wenn die Verwaltungsschnittstelle des Proxys nicht antwortet, ist der Zustand **unbekannt** — das steht dann so da und wird nicht als Fehler ausgegeben.

- **„Proxy reparieren" scheiterte auf gewachsenen Installationen mit „Permission denied".** Bei Instanzen, deren Daten-Volume aus der Zeit stammt, als das Backend noch als `root` lief, gehört das gemeinsame Verzeichnis `/certs` weiterhin `root`: Docker überträgt die Besitzrechte aus dem Abbild nur beim allerersten Mount eines leeren Volumes. Das Backend läuft längst als eigener Benutzer und kam dort nicht mehr zum Schreiben — lautlos bei jedem Start, und sichtbar als roter Balken, sobald jemand den Knopf drückte. Betroffen war davon auch der Zertifikats-Upload des Setup-Assistenten, aus demselben Grund.

  Drei Dinge ändern sich. **Erstens** ersetzt das Backend die Konfigurationsdatei jetzt, statt sie zu überschreiben — damit genügt Schreibrecht auf das Verzeichnis, und eine Datei, die noch einem früheren Benutzer gehört, steht nicht mehr im Weg. Nebenbei kann ein abgebrochener Schreibvorgang kein halbes Caddyfile mehr hinterlassen, mit dem der Proxy beim nächsten Start nicht hochkäme.

  **Zweitens** gibt der Knopf nicht mehr auf, wenn das Schreiben scheitert: die Routen landen trotzdem im laufenden Proxy, denn dafür braucht es keine Datei. Die Schnittstelle ist danach von außen erreichbar. Das Portal sagt allerdings klar, dass ein Neustart des Proxy-Containers sie wieder verliert, und bietet den Knopf weiter an — statt einen grünen Haken zu zeigen, der nur die halbe Wahrheit wäre.

  **Drittens** rückt der Proxy-Container die Besitzrechte auf `/certs` beim Start selbst gerade. Er ist der einzige Prozess an diesem Volume, der die nötigen Rechte hat. Damit heilt sich das Problem **mit dem nächsten Update von allein** — ohne SSH-Zugriff auf den Server.

  Die Fehlermeldung stellt außerdem keine Rückfrage mehr („Läuft der Backend-Container mit Schreibrecht auf /certs?"), die sich ohne Serverzugang gar nicht beantworten ließ, sondern nennt die Ursache und was die Instanz selbst dagegen tut.

### Fixed

- **Die Kurve „aktive Nutzer" in der Systemübersicht stand seit der Cookie-Umstellung auf null.** Die Middleware, die Portalnutzung mitschreibt, zog sich die Anmeldung selbst aus dem `Authorization`-Header — und den schickt das Portal seit der Umstellung nicht mehr. Jeder Aufruf wurde damit als anonym gezählt: die Last- und Fehlerkurven stimmten weiter, die Nutzerzahlen zeigten dauerhaft niemanden. Die Middleware liest die Sitzung jetzt aus derselben Quelle wie der Rest der Anwendung, also Header **oder** Cookie.

  Das ist derselbe Fehler, der zuvor schon die lesenden Endpunkte der Systemübersicht getroffen hatte — dieselbe Ursache, eine andere Stelle. Deshalb prüft ein Test jetzt nicht mehr nur den Einzelfall, sondern die **Klasse**: er durchsucht den Backend-Code und schlägt fehl, sobald sich irgendwo wieder jemand die Anmeldung selbst aus dem Header holt, statt den gemeinsamen Weg zu nehmen. Ein Test für den Einzelfall hätte den zweiten Vorfall nicht verhindert.

- **Werkzeugaufrufe der KI-Schnittstelle zählten als Portalnutzung.** MCP-Tokens sind mit demselben Schlüssel signiert und tragen eine Benutzer-ID; die Middleware nahm sie deshalb für eine Anmeldung im Portal. Ein Modell, das im Minutentakt Werkzeuge aufruft, stand damit in der Kurve „aktive Nutzer" — die Menschen zählen soll. Gilt auch für die kurzlebigen Tickets, mit denen Live-Karte und Fortschrittsanzeige ihre Verbindung aufbauen.
### Added

- **Die KI-Schnittstelle lässt sich jetzt im Admin-Portal ein- und ausschalten** — unter **System → KI-Schnittstelle**, ohne Neustart. Bisher ging das nur über `MCP_ENABLED` in der `.env`, also nur mit Zugriff auf den Server und einem Neustart des Backends.

  Das war kein Versäumnis, sondern eine bewusste Entscheidung: Solange der Schalter eine Umgebungsvariable war, wurde bei abgeschaltetem MCP **gar kein Endpunkt montiert** — es gab schlicht nichts, was versehentlich offenstehen konnte. Ein Knopf im Portal heißt in solchen Fällen üblicherweise: alles ist immer da und antwortet nur mit einer Fehlerseite. Das wäre eine stillschweigende Aufweichung einer öffentlich gemachten Zusage gewesen.

  **Die Zusage gilt deshalb unverändert weiter.** Der Schalter entfernt die Routen tatsächlich, statt sie zu verstecken: ausgeschaltet gibt es weder `/mcp` noch die Discovery-Dokumente — nicht als 404 eines Handlers, sondern weil keine Route passt. Ein Test prüft dafür die Routentabelle der Anwendung selbst und nicht nur den Statuscode; ein Schalter, der bloß 404 zurückgäbe, bestünde ihn nicht.

  Neben dem Schalter steht, was das Ausschalten **nicht** tut: bereits ausgestellte Zugriffstoken werden nicht ungültig, sie laufen nur ins Leere, weil der Endpunkt fehlt. Wer sie wirklich entziehen will, trennt die Verbindungen im Reiter **MCP**. Steht der Schalter anders als die `.env`, sagt das Portal auch das — sonst wundert sich beim nächsten Neustart jemand.

  `MCP_ENABLED` bleibt als Ausgangswert bestehen; die Einstellung im Portal hat Vorrang. Dasselbe Muster wie beim Demo-Modus und beim GitHub-Token.

### Security

- **Die Anmeldung liegt nicht mehr im Browserspeicher, sondern in einem HttpOnly-Cookie.** Das Zugriffstoken stand bisher im `localStorage` und wurde von der Oberfläche in jeden API-Aufruf geschrieben. Bequem — aber lesen konnte es damit **jedes** Stück JavaScript auf der Seite. Ein einziges Cross-Site-Scripting, in einer Abhängigkeit oder in einem eingebetteten Namen, hätte gereicht; das Token ist sieben Tage gültig (`JWT_EXPIRE_MINUTES`) und von jedem Rechner der Welt einlösbar. Gestohlen war es eine Woche lang eine vollwertige Anmeldung.

  Jetzt setzt der Server die Sitzung als `HttpOnly`-Cookie, und der Browser schickt sie von sich aus mit. Skripte kommen an den Wert nicht mehr heran.

  **Was das nicht leistet, steht dazu:** läuft fremder Code auf der Seite, kann er weiterhin im Namen des Angemeldeten Anfragen stellen — das Cookie geht ja automatisch mit. Was er nicht mehr kann, ist das Token *mitnehmen*. Ein Angriff endet damit mit der Sitzung im Browser, statt eine Woche lang von einem fremden Rechner aus weiterzulaufen. Das ist der Gewinn, und es ist kein Freibrief.

  Weil man sich in ConvoyPlan pro Organisation getrennt anmeldet und in zwei Tabs in zwei Organisationen arbeiten kann, gibt es ein Cookie je Organisation; welche gemeint ist, sagt die Oberfläche über einen Kopf mit dem Slug — der steht ohnehin in der URL und ist kein Geheimnis.

  Dazu kommt **CSRF-Schutz**, den es vorher nicht brauchte: ein Cookie schickt der Browser auch dann mit, wenn eine fremde Seite die Anfrage auslöst. Alle ändernden Aufrufe verlangen deshalb einen festen Zusatzkopf, den fremdes JavaScript nur nach einer Freigabe setzen könnte, die diese Instanz nur dem eigenen Ursprung erteilt — und den ein Formular von außen gar nicht setzen kann.

  **Für API-Clients ändert sich nichts.** Der Weg über `Authorization: Bearer` bleibt bestehen, das `access_token` steht weiterhin in der Login-Antwort. Der Bearer-Weg war nie das Problem; das Problem war, das Token dafür im Browser zu lagern. Skripte, API-Keys und der MCP-Server sind unberührt.

  **Beim ersten Laden nach dem Update wird einmal neu angemeldet.** Die alte Ablage wird nicht mehr gelesen, sondern aufgeräumt — liegenlassen hieße, das gerade aus der Reichweite von Skripten geholte Token noch bis zu sieben Tage daneben liegen zu lassen.

- **Das Cookie der API-Dokumentation trug nie `Secure`.** Es leitete das Flag aus dem Schema der eingehenden Anfrage ab — hinter dem Reverse Proxy spricht das Backend aber unverschlüsselt, das Schema war in Produktion also immer „http". Beide Cookies leiten es jetzt aus `APP_BASE_URL` ab.

### Fixed

- **Die Systemübersicht im Admin-Portal zeigte „Not authenticated" statt Messwerten.** Beim Umzug der Anmeldung in das HttpOnly-Cookie ist eine Stelle liegengeblieben: die Zugangsprüfung der Systemübersicht las weiterhin ausschließlich den `Authorization`-Kopf — den das Portal seither nicht mehr schickt. Alle sieben lesenden Endpunkte (Live-Zustand, Verlauf, Container, Portalnutzung, Monatsberichte) antworteten dem angemeldeten Superadmin deshalb mit 401; die Seite blieb leer, Diagramme meldeten „Noch keine Messwerte". Gemessen und geschrieben wurde dabei die ganze Zeit korrekt — die Daten waren da, nur unerreichbar.

  Die Prüfung nimmt jetzt dieselbe Quelle wie alle anderen: Kopf **oder** Cookie. Der Zugang per System-API-Key (Monitoring, PRTG) und per `Authorization: Bearer` war nie betroffen und bleibt unverändert.

  Nicht aufgefallen ist es, weil die Endpunkt-Tests genau diese Prüfung durch eine Attrappe ersetzen — sie hätten den Fehler nie sehen können. Der neue Test fährt deshalb den vollen Weg ab: echtes Cookie, echter ASGI-Stack, echte Zugangsprüfung.

### Changed

- **Rolle und Organisation kommen jetzt vom Server statt aus dem Token.** Die Oberfläche hat diese Angaben bisher selbst aus dem JWT gelesen. Da sie im Cookie nicht mehr lesbar sind, fragt sie den Server (neu: `GET /api/auth/me`) — und bekommt damit den Stand von eben statt den vom Anmeldezeitpunkt. Wem die Rolle heruntergestuft oder die Mitgliedschaft entzogen wurde, merkt das jetzt beim nächsten Laden statt in bis zu sieben Tagen. Neu ist außerdem `POST /api/auth/logout`: ein HttpOnly-Cookie kann sich die Oberfläche nicht selbst wegnehmen, das muss der Server tun.

- **Anleitung: was passiert, wenn eine ChatGPT-Registrierung wegfällt.** Wird die Registrierung im Portal gesperrt oder als verwaist entfernt, meldet die Anmeldung `Client ID … not found`. Andere Programme registrieren sich an dieser Stelle neu; ChatGPT nicht — es bleibt bei seiner gespeicherten Kennung, und auch das Bearbeiten der Verbindung ändert daran nichts. Die Fehlertabelle in `wiki/ChatGPT-verbinden.md` nennt beides samt Abhilfe (Verbindung löschen und neu anlegen), `wiki/MCP-Server.md` verweist von der Aufräumfunktion dorthin.


## [2026.6.0] – 2026-09-16

### Added

- **Ein KI-Programm kann jetzt an einem Konvoi „dranbleiben", statt ihn abzufragen.** Wer eine Marschkolonne begleitet, wollte bislang im Sekundentakt nach den Positionen fragen — das kostet Kontingent, Kontext und Nerven. Neu lässt sich ein Konvoi **abonnieren**: der Server meldet sich, sobald sich dort etwas bewegt. Übertragen wird dabei nur der Anstoß „hier gibt es Neues"; die Daten holt das Programm anschließend selbst, und dabei greift dieselbe Prüfung wie bei jedem anderen Zugriff. Voraussetzung ist ein Programm, das die MCP-Revision 2026-07-28 spricht.

  Die Adresse eines Abonnements trägt die **Organisation in sich**. Das ist kein Schönheitsfehler, sondern die Trennung selbst: das verwendete MCP-SDK nimmt jede angefragte Adresse ohne Rückfrage an, ein Programm könnte also die Adresse eines fremden Konvois einfach behaupten. Es bekäme dessen Daten zwar nie zu sehen — aber die Nachricht, *dass* sich dort gerade etwas tut, und im Einsatz ist schon das eine Auskunft. Weil die Organisation in der Adresse steht, passt eine fremde Adresse schlicht nicht, und zwar ohne Nachschlagen und ohne Zeitfenster, in dem die Prüfung danebenliegen könnte. Zwei Tests halten das fest: einer fährt den echten Abo-Weg ab, ein zweiter nagelt das ungeprüfte Annehmen des SDK fest, damit es auffällt, wenn es sich ändert.

- **Reicht das Recht eines Zugangs nicht, sagt der Server jetzt, welches fehlt.** Bisher scheiterte ein Schreibversuch mit einem Lese-Zugang an einer Fehlermeldung, die das Programm nicht verwerten konnte — der Benutzer musste die Verbindung von Hand neu einrichten. Jetzt antwortet der Server protokollgerecht mit der Angabe, welches Recht gebraucht wird; ein Programm fordert es daraufhin von sich aus nach, und der Benutzer bestätigt einmal im Browser. Was dabei erteilt werden kann, deckelt weiterhin die Rolle: ein *beobachter* bekommt Schreibrechte auch dann nicht, wenn das Programm danach fragt.

- **Programme können sich über eine hinterlegte Steckbrief-Adresse ausweisen, statt sich selbst einzutragen** (`MCP_ALLOW_CIMD`, standardmäßig aus). Bei der Selbstregistrierung kann sich jedes Programm eintragen, das die Instanz erreicht, und sich dabei nennen wie es will — deshalb steht der Name auf dem Zustimmungsbildschirm als *ungeprüft*. Beim neuen Verfahren nennt ein Programm als Kennung eine HTTPS-Adresse, unter der sein Steckbrief liegt; die Kennung ist damit selbst überprüfbar.

  Eingeschaltet ruft der Server damit eine Adresse ab, **die der Client bestimmt** — die klassische Zutat für einen Angriff auf das interne Netz. Der Abrufer lässt deshalb nur HTTPS zu, folgt keiner Weiterleitung, bricht bei Zeit- und Größenüberschreitung ab und prüft **jede** aufgelöste Adresse, nicht nur die erste. Dabei ist eine Lücke im bisherigen Muster des Projekts aufgefallen: der Adressbereich `100.64.0.0/10` (Carrier-Grade NAT) gilt in Python nicht als „privat" und wäre durchgerutscht; ein Test hält diese Annahme jetzt fest. Standardmäßig bleibt das Verfahren trotzdem aus — das ist eine Entscheidung des Betreibers.

- **Die KI-Schnittstelle lässt sich jetzt im Admin-Portal verwalten — und erteilte Zugänge dort auch wieder entziehen.** Bislang gab es den MCP-Server, aber keine Stelle, an der man sah, wer eigentlich verbunden ist. Ein Widerruf ging nur über den OAuth-Endpunkt `/revoke`, also nur mit dem Client in der Hand — genau dann nicht, wenn man ihn braucht. Der neue Reiter **MCP** zeigt den Zustand der Schnittstelle, die Adresse zum Kopieren, die registrierten Programme und die aktiven Verbindungen. Zwei Knöpfe: **Verbindung trennen** entzieht einem Benutzer den Zugang für ein bestimmtes Programm, **Programm sperren** trennt alle seine Verbindungen und verhindert eine neue Autorisierung. Beides zusammen ist wichtig: ein gesperrtes Programm, dessen Tokens weiterleben, behielte seinen Zugang bis zu deren Ablauf — die Sperre wäre eine Attrappe. Ein Test hält fest, dass ein getrenntes Token sich tatsächlich nicht mehr einlösen lässt.

  In beiden Listen ist der **Name des Programms als ungeprüft gekennzeichnet** und die überprüfte Zieladresse daneben als geprüft — dieselbe Unterscheidung wie auf dem Zustimmungsbildschirm. Bei Selbstregistrierung kann sich jedes Programm eintragen, das die Instanz erreicht, und sich dabei nennen wie es will.

  Der Reiter nennt außerdem das **Zeitfenster beim Widerruf**: die Verbindung ist sofort weg, ein bereits ausgestelltes Zugriffstoken bleibt aber bis zu 15 Minuten gültig (`MCP_ACCESS_TOKEN_TTL_MINUTES`). Das ist der Preis zustandsloser Tokens, und der Bestätigungsdialog sagt es vor dem Klick statt danach.

  Neu ist auch die Anwenderdokumentation: **[MCP-Server](https://github.com/RettTechSolutions/ConvoyPlan/wiki/MCP-Server)** im Wiki beschreibt, was die Schnittstelle kann und was ausdrücklich nicht, wie man ein Programm Schritt für Schritt verbindet, welche Rolle welche Rechte erteilt, wie man einen Zugang wieder entzieht — und ordnet den Datenschutz ein: was ein Modell liest, verlässt die Instanz und geht an den Anbieter des KI-Programms. Für ein BOS-Produkt ist das der Punkt, an dem Kunden zuerst nachfragen, und er steht deshalb ausformuliert da statt zwischen den Zeilen.

- **Der MCP-Server kann jetzt auch schreiben — Konvois planen, Fahrzeuge zuordnen, Wegpunkte setzen, Routen berechnen, Marschstatus melden.** Zwölf neue Werkzeuge ergänzen die neun lesenden aus der ersten Ausbaustufe: Konvoi und Fahrzeug anlegen und ändern, Fahrzeuge zuordnen und die Marschfolge setzen, Wegpunkte anlegen, ändern und umsortieren, Route berechnen, Fahrzeugstatus melden. Dazu drei Resources (Marschbefehl als PDF, Route als GPX, Konvoi als JSON) und eine Prompt-Vorlage, die durch das Ausfüllen eines Marschbefehls führt.

  **Gelöscht wird weiterhin nichts.** Die einzige Ausnahme von der Anlegen-und-Ändern-Regel ist `fahrzeug_aus_konvoi_entfernen`, und die löst nur die Zuordnung: Fahrzeug und Konvoi bleiben bestehen, die Antwort sagt ausdrücklich welches Fahrzeug aus welchem Konvoi gelöst wurde und womit sich das rückgängig machen lässt. Die Positivliste der Werkzeugnamen deckt jetzt beide Ausbaustufen ab.

  **Die Schreiblogik existiert genau einmal.** Die Werkzeuge rufen dieselben Funktionen auf, die hinter der REST-API stehen — direkt, nicht über HTTP. Nachgebaut liefen die beiden Kopien beim ersten Fehler auseinander, den jemand nur an einer Stelle behebt, und in den Routen steckt Logik, die man beim Nachbauen nicht errät: die lückenlose Marschposition beim Zuordnen, das Umsortieren der Wegpunkte entlang der vorher berechneten Route. Die Werkzeugschicht steuert bei, was die Route nicht wissen kann.

  **Jeder Schreibaufruf hinterlässt eine Spur.** Ein Audit-Eintrag mit Benutzer, Organisation, Werkzeugname, Parametern und der `client_id` des MCP-Clients, gekennzeichnet als Quelle `mcp`. Wer später nachvollziehen muss, wie eine Marschkolonne zu ihrem Auftrag kam, sieht damit, ob ein Mensch im Portal oder ein Modell über die Schnittstelle gehandelt hat. Lesende Aufrufe schreiben bewusst nichts — sonst wäre das Log nach einer Woche Modellbetrieb unlesbar.

  **Ohne gültige Lizenz erscheinen die schreibenden Werkzeuge gar nicht.** Der MCP-Server verhält sich damit wie die REST-API im Demo-Modus (lesen ja, schreiben nein), zeigt die Werkzeuge aber erst gar nicht an, statt sie anzubieten und beim Aufruf abzulehnen — ein Modell, das ein Werkzeug sieht, probiert es aus. Geprüft wird bei jeder Auflistung, nicht einmalig beim Start: eine im Admin-Portal hinterlegte Lizenz wirkt ohne Neustart.

  **Kontingente greifen auch hier.** `route_berechnen` kostet Rechenzeit auf dem Routing-Dienst und zählt gegen dieselbe `QUOTA_ROUTING_PER_HOUR`-Einstellung wie die REST-API — zwei Zahlenwelten für dasselbe Kontingent wären eine Einladung zum Auseinanderlaufen. Zusätzlich begrenzt `MCP_TOOL_CALLS_PER_MINUTE` (Standard 120) die Aufrufe je Verbindung: ein Modell in einer Schleife ist ein realistisches Lastprofil, und anders als ein Mensch merkt es nicht von selbst, dass es sich im Kreis dreht. Beide Meldungen sagen dem Modell im Klartext, was zu tun ist.

- **ConvoyPlan kann jetzt als MCP-Server angebunden werden — KI-Clients lesen Konvois, Fahrzeuge, Wegpunkte, Routen und Status direkt aus der eigenen Instanz.** Unter `https://<domain>/mcp` läuft ein Model-Context-Protocol-Server, den Claude Desktop, Claude Code oder claude.ai als Remote-Server eintragen können. Er liefert neun lesende Werkzeuge: Konvois und Unterkonvois auflisten, Konvoi-Details samt aller sieben Abschnitte des Marschbefehls, Fahrzeugbestand und Einzelfahrzeug, Wegpunkte in Marschreihenfolge, die gespeicherte Route, die zuletzt gemeldeten Positionen und den Marschstatus je Fahrzeug. **Gelöscht werden kann über die Schnittstelle nichts** — es existiert kein einziges Werkzeug dafür, und ein Test vergleicht die registrierte Werkzeugliste gegen eine Positivliste, damit das so bleibt. Der Server läuft im bestehenden Backend-Container; ein eigenes Deployment-Artefakt kommt nicht dazu.

  **Standardmäßig aus** (`MCP_ENABLED=false`). Eine Bestandsinstallation, die nichts konfiguriert, bekommt keinen einzigen neuen Endpunkt — weder `/mcp` noch die Well-Known-Dokumente. Das Einschalten öffnet Einsatzdaten für einen externen Modellanbieter, und diese Entscheidung gehört dem Betreiber, nicht dem Auslieferungszustand.

  **Zugriff bekommt niemand allein durch das Einschalten.** ConvoyPlan ist hier sein eigener OAuth-2.1-Authorization-Server — eine On-Prem-Installation hat keinen externen Identitätsanbieter, und Benutzer, MFA, Organisationen und Rollen liegen ohnehin in der eigenen Datenbank. Ein Client registriert sich (Dynamic Client Registration, abschaltbar über `MCP_ALLOW_DCR`), wird aber auf den Consent-Screen unter `/oauth/consent` geschickt: dort muss sich ein Benutzer anmelden (inklusive MFA), eine Organisation wählen und ausdrücklich zustimmen. Erst daraus entsteht ein Autorisierungscode. Weil sich bei DCR jeder registrieren darf, ist der vom Client angegebene Name auf dem Screen als **ungeprüft** gekennzeichnet und die tatsächlich überprüfte Zieladresse daneben als **geprüft** — sonst wäre der Bildschirm eine Einladung für ein Programm, das sich „ConvoyPlan Desktop" nennt.

  **Scopes sind eine Projektion der bestehenden Rollenhierarchie, keine zweite Berechtigungslogik.** `convoy:read` ab *beobachter*, `fleet:status` ab *fahrer*, `convoy:write` ab *planer*; ein Token kann nie mehr, als die Mitgliedschaft hergibt. Die Prüfung läuft bei jedem Aufruf frisch gegen die Datenbank: eine entzogene Mitgliedschaft oder eine herabgestufte Rolle wirkt sofort, nicht erst beim Ablauf des Tokens. Ein Token gilt für genau **eine** Organisation — auch wenn der Benutzer in mehreren Mitglied ist.

  **MCP-Tokens und ConvoyPlan-Tokens sind strukturell getrennt.** Erstere tragen `typ="mcp"` und sind an der REST-API wertlos, weil `deps._decode_token` nur `access` und `stream` akzeptiert; umgekehrt weist der MCP-Verifier alles zurück, was nicht `typ="mcp"` ist. Beide Richtungen hängen an einer Prüfung, nicht an einer Konvention, und beide haben einen Test. Jedes Token ist zusätzlich per `aud` an die eigene Instanz gebunden (RFC 8707) — ein Token von Instanz A ist an Instanz B wertlos.

  **Refresh-Tokens rotieren und erkennen Diebstahl.** Jeder Einlöseversuch gibt ein neues aus; taucht ein bereits rotiertes Token erneut auf, stirbt die ganze Familie. Dasselbe gilt für einen zweimal eingelösten Autorisierungscode. Access-Tokens sind zustandslose JWTs und laufen deshalb nach 15 Minuten ab (`MCP_ACCESS_TOKEN_TTL_MINUTES`) — ein Widerruf trifft die Refresh-Familie sofort, ein bereits ausgegebenes Access-Token bleibt höchstens diese Spanne gültig. Das ist der Preis zustandsloser Tokens und hier ausdrücklich genannt statt verschwiegen. Client-Secrets liegen Fernet-verschlüsselt statt gehasht, weil sie im Klartext zurückgebraucht werden — dasselbe Muster wie bei den MFA-Geheimnissen.

  Umgesetzt nach der MCP-Revision **2026-07-28**: Protected Resource Metadata (RFC 9728) an der Wurzel, PKCE nur mit S256, Resource Indicators (RFC 8707) und der `iss`-Parameter in jeder Autorisierungsantwort (RFC 9207) — auch in der Absage, denn ein Client muss den Absender einer Fehlermeldung genauso prüfen können wie den eines Codes. Caddy leitet `/mcp` und die OAuth-Pfade ans Backend; **bestehende Installationen mit persistiertem Caddyfile rüsten das beim nächsten Backend-Start automatisch nach**, über denselben Mechanismus, der schon die Sicherheits-Header nachgetragen hat. Die Routen sind dabei immer gesetzt, auch bei abgeschaltetem MCP — ein späteres Einschalten braucht damit keine Proxy-Änderung.

- **Die Nachfrage-Mail lässt sich jetzt bearbeiten und zur Probe verschicken.** Ihr Wortlaut stand bislang fest im Code — wer ihn ändern wollte, brauchte einen Fork. Der Demo-Reiter bekommt deshalb unten einen Editor für Betreff und HTML, mit **Vorschau** (Musterexemplar im neuen Tab) und **Testmail an mich**. Der Testversand nimmt denselben Weg wie der Betrieb: dieselbe Vorlage, dasselbe Rendering, derselbe SMTP-Versand — kommt die Testmail an, kommt auch die echte an. Er geht **ausschließlich** an die Adresse des angemeldeten Superadmins; ein frei wählbarer Empfänger machte aus dem Admin-Portal einen Versender für beliebige Adressen, mit dem Absender und dem Ruf der Installation im Rücken. Ohne konfiguriertes SMTP sagt der Knopf genau das, statt undurchsichtig zu scheitern; lehnt der Mailserver ab, steht dessen eigene Begründung („535 Authentifizierung fehlgeschlagen") in der Meldung — das ist die eigentliche Fehlersuche. Welche Platzhalter eine Vorlage kennt, liefert jetzt das Backend statt einer von Hand gepflegten Tabelle in der Oberfläche; ein unbekannter Name bleibt wörtlich stehen, ein Tippfehler verschluckt den Text also nicht.


- **Der Demo-Bereich hat jetzt einen eigenen Reiter samt Übersicht.** Bislang lag alles zur Demo im Reiter **System**, verstreut zwischen Lizenz, Update-Kanal, GitHub-Token und MFA — und die Kennzahlen gab es gar nicht: Wer wissen wollte, wie viele Interessenten in der letzten Woche dazugekommen sind oder ob die Nachfrage-Mails tatsächlich rausgehen, musste die Listen selbst abzählen. Der neue Reiter **Demo** fasst alles zusammen und sortiert es nach dem, wonach man üblicherweise sucht: Übersicht, Demo-Modus, offene Sitzungen, Interessenten, Zugangssteuerung (IP-Sperren und dauerhafte Ausnahmen). Obenauf acht Kacheln — offene Sitzungen samt derer, die in 24 Stunden ablaufen; in Demos angelegte Marschverbände als Anhaltspunkt, ob wirklich gearbeitet oder nur geschaut wurde; Interessenten gesamt mit den letzten 7 und 30 Tagen; versandte Nachfragen samt der noch folgenden; ausstehende und aufgegebene Nachfragen; Abbestellungen; gesperrte Adressen. Gezählt wird in SQL statt aus den darunter stehenden Listen: Die Interessentenliste zeigt die letzten 100 Einträge, die Übersicht soll aber auch bei mehr die richtige Zahl nennen. Die Kacheln „ausstehend" und „aufgegeben" heben sich nur dann hervor, wenn sie über 0 stehen — im Normalbetrieb sind sie leer, und eine Hervorhebung, die immer leuchtet, nimmt nach einer Woche niemand mehr wahr. Steht „ausstehend" still, nennt die Kachel auch gleich den Grund (Nachfrage abgeschaltet, kein SMTP hinterlegt).


- **Die Demo weiß jetzt, wer sie startet — und fragt nach, wenn sie vorbei ist.** Bislang war jede Demo-Sitzung anonym: eine Organisation namens „Demo A3F9C2", dazu eine grobe Herkunft aus der IP. Wer da gerade testete, ließ sich nicht sagen, und nach Ablauf war der Kontakt weg. Der Demo-Knopf führt deshalb auf ein kurzes Formular unter `/demo`: **E-Mail-Adresse ist Pflicht, Vor- und Nachname sind freiwillig** — ohne Adresse lässt sich weder zuordnen noch nachfragen, alles darüber hinaus kostet nur Abbrüche auf dem Weg in die Demo. Die Angabe landet in der neuen Tabelle `demo_leads` und **nicht** als Kennung des Demo-Benutzers; dort steht weiterhin die interne `demo-<hex>@demo.local`, sonst kollidierte der Demo-Zugang mit einem bestehenden Konto derselben Adresse. Die Kontaktzeile liegt außerhalb der Demo-Organisation, weil sie diese überleben muss: Ist die Sitzung abgelaufen, verschickt der Retention-Durchgang **einmalig** eine Nachfrage — hat alles so funktioniert wie erwartet, ist eine Frage offen geblieben, soll man sich das gemeinsam in einer Session ansehen — zu einem Zeitpunkt, an dem die Umgebung längst gelöscht ist. Ausgelöst wird sie über den in der Kontaktzeile gespiegelten Ablaufzeitpunkt, nicht über die Organisation; „+24 h" und „✕ Beenden" im Admin-Portal ziehen ihn mit. Ohne konfiguriertes SMTP unterbleibt der Versand, ohne einen Fehlversuch zu verbrauchen; ein unzustellbares Postfach hält den Durchgang nicht auf und ruht nach drei Versuchen. Statt eines Opt-in-Häkchens beim Start weist das Formular auf die einmalige Nachfrage hin, und jede Mail trägt im Fußbereich einen Abmeldelink (`/demo/abmelden`) — der Widerspruch gilt der Adresse, nicht der einzelnen Sitzung, und ein späterer Demo-Start hebt ihn nicht auf. Im Admin-Portal zeigt die Sitzungsliste jetzt den Kontakt, ein neuer Abschnitt **Interessenten aus der Demo** die Kontakte samt Stand der Nachfrage, dazu ein Schalter für die Nachfrage und ein Löschknopf je Kontakt (Löschersuchen nach DSGVO Art. 17). Aufbewahrung: `RETENTION_DEMO_LEADS_DAYS`, Standard 180 Tage.

- **Der Kartenwechsel kann GraphHopper für den Import anhalten und sich auf einen Zeitpunkt legen lassen.** Ein Wechsel auf DACH+Italien+Balkan starb nach zwölf Minuten Import am OutOfMemoryError — und das Panel hatte vorher grünes Licht gegeben: Es schrieb den Heap des laufenden GraphHopper immer gut, mit der Begründung, der Updater verkleinere ihn während des Imports. Das tat er nie, denn GraphHopper wird erst *nach* dem Import gestoppt, und eine JVM gibt reservierten Heap ohnehin nicht zurück. Panel und Updater nannten damit verschiedene Zahlen. Der Bonus zählt jetzt nur noch im neuen **Wartungsmodus**, wo er wahr wird: Dort hält der Updater GraphHopper an, *bevor* er den Graph baut — das Routing pausiert für die Dauer des Imports, dafür werden große kombinierte Karten auf knappem Speicher überhaupt erst baubar. Der freigegebene Speicher wird dabei gemessen statt gerechnet, sonst liefe der Import in den OOM-Killer statt in einen sauberen Java-Fehler. Weil das Routing dabei ausfällt, lässt sich ein Wechsel außerdem auf einen **Zeitpunkt** legen (höchstens 30 Tage voraus, ein Abbruch sticht den Termin). Und die Speicherprüfung sitzt jetzt wie die Plattenplatzprüfung vor dem Download statt zwölf Minuten später.

### Changed

- **Die Endpunkte der E-Mail-Vorlagen tragen eine Kennung im Pfad.** Bis auf die Zugangsdaten-Mail gab es nichts zu verwalten, entsprechend hieß es schlicht `/api/admin/email-template`. Mit der Nachfrage-Mail sind es zwei und weitere werden folgen — aus `…/email-template` wird deshalb `…/email-templates/{kind}` (`password`, `demo_followup`), dazu ein Verzeichnis unter `…/email-templates`. Ein zweites Modul mit denselben vier Endpunkten wäre die Alternative gewesen. Betrifft nur das Admin-Portal, das im selben Image ausgeliefert wird; die hinterlegten Vorlagen bestehender Installationen bleiben unangetastet — die Zugangsdaten-Mail behält bewusst ihre historischen Schlüsselnamen in `system_settings`, ein Umbenennen hätte angepasste Vorlagen stillschweigend auf den Standard zurückgesetzt.


- **Routine-Abhängigkeitsprüfung: `sqlalchemy[asyncio]` 2.0.52 → 2.0.53, `maplibre-gl` 6.9.0 → 6.9.1.** Keine Sicherheitsmeldungen betroffen — die OSV-Prüfung war für alle gepinnten Backend- und Frontend-Pakete sauber, die beiden genannten lagen lediglich einen Patch-Release im Rückstand.
- **Routine-Abhängigkeitsprüfung: `uvicorn` 0.52.4 → 0.53.0, `svelte` 5.56.10 → 5.57.0, `vite` 8.2.2 → 8.3.0, `@types/node` 26.5.0 → 26.5.1.** Keine Sicherheitsmeldungen betroffen — die OSV-Prüfung war für alle gepinnten Backend- und Frontend-Pakete sauber, die genannten vier lagen lediglich einen Patch- bzw. Minor-Release im Rückstand.


- **Routine-Aktualisierung der Frontend-Abhängigkeiten:** `@types/node` `26.4.1` → `26.5.0`. Keine Sicherheitsmeldungen betroffen — die Prüfung war für alle gepinnten Pakete sauber, `@types/node` lag lediglich einen Patch-Release im Rückstand.


- **Das Admin-Panel nennt jetzt die Bestandteile einer zusammengesetzten Kartenregion.** Bisher stand dort nur der Dateiname, und der lautet bei einer kombinierten Karte `merged-<hash>.osm.pbf` — er identifiziert die Zusammensetzung, nennt sie aber nicht. Wer nach einem Wechsel wissen wollte, welche Länder tatsächlich geladen sind, stand vor einer Prüfsumme; im Betrieb steckten hinter `merged-53e53d81.osm.pbf` sechs Extracts (DACH, Italien, Slowenien, Kroatien, Montenegro, Albanien). Die Angabe lag im Backend längst vor (`OSM_SOURCES` in `.region`) und wird von `GET /api/admin/region` jetzt als Liste ausgeliefert — in derselben Form wie in der Vorab-Rechnung, auch bei einer einzelnen Region mit genau einem Eintrag.

### Fixed

- **Eine abgelehnte Dokumentenanfrage über die KI-Schnittstelle nennt wieder den Grund.** Die Absage („kein Konvoi mit dieser ID in dieser Organisation", „ohne gültige Lizenz nur lesend") wurde vom MCP-SDK verschluckt und durch ein nacktes „Error creating resource from template …" ersetzt, während im Log ein Absturz mit Traceback stand — für eine ganz normale Zugriffsprüfung. Betroffen waren die drei Dokumente (Marschbefehl-PDF, Route-GPX, Konvoi-JSON); an den Werkzeugen war die Meldung immer korrekt. Der Zugriffsschutz selbst war nie betroffen: abgelehnt wurde in jedem Fall.

- **Der Reiterbalken im Admin-Portal lief auf schmalen Bildschirmen über.** Mit dem achten Reiter passen die Beschriftungen auf einem Telefon nicht mehr nebeneinander; sie wurden gestaucht, bis sie unleserlich waren. Der Balken scrollt jetzt seitlich, wie es breite Tabellen in den Karten ohnehin tun — ein Umbruch in eine zweite Zeile hätte die Unterkante zerrissen, an der die aktive Lasche hängt.


- **Eine Störung bei Geofabrik sah im Panel aus, als sei die Kartenregion kaputt.** Über der Kartenregion stand „Extract nicht abrufbar (HTTP 502)." als roter Alarm — dabei fehlte der geladenen Karte nichts, das Routing lief weiter. Die Meldung stammte aus der Vorab-Rechnung: Das Panel fragt für die aktive Region die Extract-Größe bei Geofabrik ab, und diese Abfrage hing am selben `catch` wie das Auslesen der aktiven Region selbst. Beides ist jetzt getrennt — `.region` liegt lokal und ergibt bei einem Fehler weiterhin den roten Balken, die Größenabfrage bei einem fremden Server dagegen nur einen Hinweis in Fließtext samt Knopf zum erneuten Versuch. Die aktive Region bleibt in beiden Fällen sichtbar.


- **Schwarze Keile quer über die Karte, nachdem die Maske der Region folgte.** Der Umriss stimmte nach dem vorigen Fix, aber über Adria und Balkan lagen große schwarze Dreiecke. Ursache war eine falsche Annahme in genau diesem Fix: Die äußeren Ringe der Bestandteile wurden nur aneinandergehängt, weil überlappende Löcher angeblich dieselbe Aussparung ergeben wie ein vereinigtes Polygon. Das stimmt nicht — MapLibre trianguliert Flächen mit earcut, und earcut setzt voraus, dass die Löcher eines Polygons einander nicht schneiden. Mit earcut selbst nachgemessen (`deviation()`, 0 = korrekt): disjunkte Löcher `0.000e+0`, überlappende `5.381e-2`. Bei hunderten Ringen echter Landesumrisse zerfällt die Triangulierung entsprechend.

  Überlappung ist dabei kein Sonderfall: Geofabrik schneidet seine Extracts mit einem Puffer über die Verwaltungsgrenze hinaus, damit Wege an der Grenze nicht zerrissen werden — benachbarte Regionen greifen deshalb immer ineinander, und `europe/dach` deckt sich großflächig mit `europe/germany`, `europe/austria` und `europe/switzerland`. Der Umriss wird jetzt serverseitig zu **einer überschneidungsfreien Fläche vereinigt** (shapely, im Backend ohnehin vorhanden); ungültige Eingaben werden vorher repariert, damit eine Selbstberührung im vereinfachten Umriss nicht die ganze Maske kostet.

- **Nach einem Regionswechsel zeigte die Karte weiterhin den alten Umriss.** Die Maske, die alles außerhalb des routbaren Gebiets abdunkelt, kam aus einer im Frontend mitgelieferten Datei (`static/geo/dach.geojson`) — die bekam vom Regionswechsel im Admin-Panel nichts mit. Die Karte behauptete also DACH, während GraphHopper längst etwas anderes geladen hatte. Sichtbar wurde es an einer Route bis Bologna: Sie rechnete sauber, verlief aber quer durch den abgedunkelten Bereich. Umgekehrt war es genauso irreführend — eine kleinere Region wurde als größer dargestellt, als sie routen kann.

  Der Umriss kommt jetzt zur Laufzeit vom Backend (`GET /api/region/outline`), das ihn aus der aktiven Region in `.region` und den Geometrien des Geofabrik-Index ableitet — also aus genau dem Extract, das GraphHopper geladen hat. Zusammengesetzte Regionen (mehrere Bestandteile in `OSM_SOURCES`) ergeben einen Umriss aus allen Teilen. Der Endpunkt ist bewusst **nicht** admin-geschützt: Dieselbe Maske gehört auf die Tracking- und Freigabekarten, die ohne Anmeldung laufen. Ist der Geofabrik-Index nicht erreichbar, bleibt die Karte wie bisher ohne Maske voll bedienbar — das ist der ehrlichere Ausgang als eine Maske aus veralteten Daten.

  Damit entfallen `frontend/static/geo/dach.geojson` und `scripts/geo/build_umriss.sh`. Wer bisher beim Regionswechsel die Datei von Hand tauschen musste (so stand es in der Doku), braucht das nicht mehr.

### Security

- **`aiosmtplib` und `docker-socket-proxy` auf die aktuellen Patch-Versionen angehoben.** `aiosmtplib` 5.1.2 → 5.1.3 schließt einen Nachfolge-Bypass von CVE-2026-53533 (GHSA-v3q9-hj7j-63hq): Der 5.1.1-Fix wies CR/LF in SMTP-Adressen ab, 5.1.3 weist zusätzlich Leerzeichen- und Spitzklammer-Schmuggel in ESMTP-Parametern von `mail()`/`rcpt()`/`sendmail()` ab. `ghcr.io/tecnativa/docker-socket-proxy` 0.3.0 → v0.5.0 wechselt die Basis von `haproxy:2.2-alpine` (seit 2025-Q2 ohne Sicherheits-Backports, u. a. betroffen von CVE-2023-45539) auf `haproxy:3.4-alpine` (LTS bis 2030-Q2) — gleiche Umgebungsvariablen, gleiches Startverhalten, reiner Austausch.

## [2026.5.2] – 2026-09-05

### Fixed

- **Der Wechsel auf jede Region über 2 GB scheiterte an „Extract nicht abrufbar" — obwohl die Datei einwandfrei erreichbar war.** Betroffen war unter anderem **DACH**, also die Standardregion der Installation. Der Updater fragt die Größe des Extracts per HTTP-HEAD ab und wertete die Antwort mit `awk 'printf "%d"'` aus. Sein Image ist Alpine, also busybox-awk — und dessen `printf "%d"` castet den intern als `double` gehaltenen Wert auf `int`, also **32 Bit** (`editors/awk.c`, `awk_printf`: `xasprintf(s, (int)d)`, mit TODO an genau dieser Stelle). DACH ist 6.215.032.253 Bytes groß und liegt damit über 2³¹. Der Cast ist in C undefiniert: Auf x86-64 liefert er −2.147.483.648, womit die Prüfung „Größe > 0" fehlschlug; auf ARM sättigt er auf 2.147.483.647, womit der Wechsel mit einer um zwei Drittel zu kleinen Größe weitergelaufen und Stunden später auf der vollen Platte gelandet wäre.

  Warum das niemandem auffiel: **Jede in CI geprüfte Region liegt unter 2 GB** (Berlin 99 MB, Sachsen 200 MB). Die Größe wird jetzt als roher String durchgereicht; gerechnet wird ausschließlich in der Shell, die 64 Bit nutzt. Der neue Regressionstest läuft im echten Basisimage des Updaters — unter dem awk eines Entwicklungsrechners oder eines CI-Runners wäre auch die alte Fassung grün gewesen und der Test damit wertlos.

- **Das Live-Log im Panel zeigte denselben Abschnitt vielfach, teils ineinander verschachtelt.** Zwei Ursachen. Serverseitig lieferte der Strom halbe Zeilen aus: Liest er die Logdatei, während der Updater gerade hineinschreibt, endet der Block mitten in einer Zeile — das Fragment ging als vollständige Zeile hinaus und der Rest als zweite. Es wird jetzt bis zum letzten Zeilenumbruch ausgeliefert, der Rest gepuffert; die letzte Zeile eines Laufs ohne abschließenden Umbruch wird am Ende nachgereicht. Clientseitig konnten mehrere Ströme gleichzeitig leben: Während auf das Stream-Ticket gewartet wurde, sah der Statuspoll „kein Strom vorhanden" und startete einen weiteren; alle lasen ab Byte 0 und hängten an dieselbe Liste an.


## [2026.5.1] – 2026-09-05

### Fixed

- **Nach dem Auslösen eines Regionswechsels sah man nicht, dass einer läuft.** Wer im Admin-Panel auf „Wechseln" klickte, bekam anschließend gar keine Rückmeldung — keine Phasenanzeige, kein Live-Log. Hatte zuvor schon einmal ein Wechsel stattgefunden, war es schlimmer als nichts: Die Karte zeigte dessen altes „Abgeschlossen" über einem gerade erst angestoßenen Wechsel.

  Ursache waren zwei Dinge, die zusammenwirkten. Der Fortschritt kommt aus der Statusdatei, die der **Updater** schreibt — und die entsteht erst, wenn er die Anforderung aufgreift. Bis dahin meldete der Endpunkt `idle`, woraufhin das Panel Phasenkarte und Terminal ausblendete. Und dieses „bis dahin" konnte lange dauern: Der Updater wachte zwischen zwei Zyklen zwar alle 10 Sekunden für den manuellen Update-Trigger auf, für eine Regionsanforderung aber nicht — sie lag deshalb bis zu `UPDATE_INTERVAL` (Standard **5 Minuten**) unbearbeitet im Volume.

  Beides ist behoben. Das Backend leitet den Wartezustand jetzt aus der Anforderung selbst ab und meldet die Phase **„Angefordert — wartet auf den Updater"**, sobald die Anforderung geschrieben ist; die Anzeige beginnt also mit dem Klick statt Minuten später. Der Updater wacht für eine Regionsanforderung genauso schnell auf wie für den Update-Trigger. Der Wechsel ist auch in diesem Zustand schon abbrechbar.

### Changed

- **Die Shell-Testsuiten laufen jetzt in CI.** Die Prüfungen für `switch-region.sh`, `merge-extracts.sh`, den GraphHopper-Entrypoint und die Updater-Schleife existierten zwar, wurden aber von keinem automatischen Lauf gestartet — ausgeführt hat sie, wer daran dachte. Gerade diese Suiten haben die schwerwiegendsten Fehler des Regionswechsels gefunden; ein Test, den niemand startet, altert still.


## [2026.5.0] – 2026-09-05

### Added

- **Die Kartenregion darf jetzt aus mehreren Ländern bestehen.** Bisher war es genau eine Geofabrik-Region: Wer Konvois nach Polen oder Tschechien plante, musste sich zwischen einer Karte entscheiden, die das Nachbarland gar nicht kennt, und einer, die halb Europa mitlädt. Im Reiter **System** lassen sich in der Karte „Kartenregion" jetzt **beliebig viele der 555 Regionen** gleichzeitig auswählen; der Updater lädt jedes Extract einzeln, führt sie mit `osmium merge` zu **einer** Karte zusammen und baut daraus einen Graphen.

  **Der Grund für das Zusammenführen statt zweier getrennter Karten ist das Routing über die Grenze.** Zwei separat importierte Extracts ergäben zwei getrennte Graphkomponenten — Routen enden dann genau dort, wo sie gebraucht werden. `osmium merge` führt die Objekte über ihre OSM-IDs zusammen; ein Machbarkeitstest an Sachsen und Niederschlesien maß **294.181 zusammengeführte Knoten (0,67 %)** im Grenzstreifen, und Görlitz → Zgorzelec (2,30 km) sowie Dresden → Wrocław (268 km) routeten anschließend durch. Ein CI-Job fährt genau diesen Nachweis bei jeder Änderung nach, samt Kontrollroute innerhalb Sachsens — ohne sie unterschiede der Test nicht zwischen „Grenze kaputt" und „Graph generell kaputt".

  Die Vorabschätzung rechnet auf der gesamten Auswahl: Summe der Extracts, Spitzenbedarf auf der Platte während des Wechsels (Quelldateien, zusammengeführte Datei, neuer Graph und alter Bestand liegen gleichzeitig dort), Arbeitsspeicher und Dauer. Überlappende Auswahlen — ein Land zusammen mit seinen eigenen Unterregionen — werden als Hinweis angezeigt: erlaubt und korrekt, aber Download und Wartezeit doppelt. Der Wechsel bleibt ein Alles-oder-nichts: **scheitert einer von N Downloads oder das Zusammenführen, läuft die bisherige Region unverändert weiter.** Eine Karte, der ein Land fehlt, wäre schlimmer als kein Wechsel — sie liefert stillschweigend falsche Routen, statt sichtbar zu fehlen.

### Changed

- **Routine-Aktualisierung der Frontend-Abhängigkeiten** (#435): `maplibre-gl` `6.5` → `6.7`, `@types/node` `26.2` → `26.4`. Keine Sicherheitsmeldungen betroffen — die Prüfung über OSV.dev war für alle gepinnten Pakete sauber. `typescript` bleibt bewusst auf `6.x`; der Sprung auf `7.0` bringt einen neuen, in Go geschriebenen Compiler und gehört nicht in eine Routine-Welle.

### Security

- **Zwei Wege, auf denen eine Karte still ein Gebiet hätte verlieren können, sind geschlossen.** Beide hätten eine formal gültige Datei erzeugt, die importiert, startet und ausgerechnet in der fehlenden Gegend keine Route liefert — der gefährlichste denkbare Ausgang, weil nichts davon sichtbar gewesen wäre.

  Der erste steckte in den Dateinamen: Die geladenen Bestandteile hießen nach dem letzten Pfadbestandteil, und über alle 555 Geofabrik-Regionen geprüft gibt es dafür **genau einen** Konflikt — `europe/georgia` und `north-america/us/georgia` ergeben beide `georgia-latest.osm.pbf`. Beide sind im Panel frei wählbar; zusammen ausgewählt hätte der zweite Download den ersten überschrieben und `osmium` Georgien mit sich selbst zusammengeführt. Die Bestandteile tragen jetzt ihren vollen Pfad im Dateinamen. Der zweite: Dieselbe Region zweimal in der Auswahl wurde nirgends entdoppelt und hätte denselben Effekt gehabt.

  Erkannt werden solche Verluste nicht mehr über die Größe der Ergebnisdatei. Diese Prüfung bleibt, aber sie kann einen legitimen Merge von einem verstümmelten grundsätzlich nicht trennen: Wählt jemand Deutschland zusammen mit der DACH-Region, ist das Ergebnis **bitgleich** zu einem Merge, bei dem Deutschland verlorenging. Fällt ein fehlender Bestandteil an der Größe nicht auf, war sein Inhalt ohnehin enthalten — und ist der Verlust schädlich, ist der Fehlbetrag zwar groß, aber nicht im Voraus bekannt. Statt einer Schwelle tragen jetzt strukturelle Zusicherungen: kollisionsfreie Dateinamen, paarweise verschiedene Quellen (im Updater und im Merge-Skript getrennt geprüft), ein Abgleich der Zahl geladener Dateien gegen die Zahl angeforderter Bestandteile, Entdopplung schon im Backend — und der Umstand, dass `osmium merge` bei einer unlesbaren Datei mit Fehler abbricht, statt sie zu überspringen.

- **Das Zusammenführen läuft nicht mehr in einem neun Jahre alten Fremdimage.** Der naheliegende fertige Kandidat vom Docker Hub stammt vom 19.12.2017, ist 492 MB groß, läuft als root, trägt die komplette Build-Toolchain mit sich und existiert nur unter `latest` — es gibt also nicht einmal einen Tag, auf den sich pinnen ließe. Für einen Container mit Schreibzugriff auf die Kartendaten ist das die falsche Grundlage. Stattdessen wird ein eigenes, schlankes Image aus diesem Repo gebaut (`docker/osmium`, Debian trixie mit `osmium-tool` 1.18), das wie die übrigen vier Images versioniert und mit auf die Release-Version umgetaggt wird — sonst liefe eine auf eine Version gepinnte Installation beim Regionswechsel gegen ein beliebig neueres osmium. Der Merge-Container startet ohne Netzwerkzugang; er liest und schreibt ausschließlich im Volume.


## [2026.4.1] – 2026-09-04

### Fixed

- **Kartenregion-Vorabschätzung im Admin-Panel funktionierte für keine einzige Region.** Die Karte „Kartenregion" (siehe `2026.4.0`) meldete für jede Region „Extract nicht abrufbar (HTTP 302)"; Extract-Größe und freier Plattenplatz blieben leer. Ursache: Geofabrik beantwortet `-latest.osm.pbf`-URLs grundsätzlich mit `302` auf die tagesaktuelle, datierte Datei — bei größeren Regionen sogar auf einen Spiegelserver (z. B. `ftp5.gwdg.de`) statt auf `download.geofabrik.de` selbst. Die Größenabfrage folgte bewusst keinen Weiterleitungen (Ergebnis einer früheren Sicherheitsrunde) und wertete daher jede reale Anfrage als Fehler. `head_size_bytes` folgt Weiterleitungen jetzt kontrolliert: höchstens 5 Sprünge, jeder davon zwingend `https`; das Zielhost darf wechseln (Geofabrik wählt den Spiegelserver, nicht der Nutzer), aus der Antwort wird ausschließlich `Content-Length` gelesen. Die an den Updater weitergereichte URL bleibt unverändert die aus geprüften Bestandteilen rekonstruierte `https://download.geofabrik.de/…`-Adresse — der Umleitungsweg verlässt die Funktion an keiner Stelle.

## [2026.4.0] – 2026-09-04

### Added

- **Die Kartenregion lässt sich jetzt im Admin-Panel wechseln — ohne SSH und ohne stundenlangen Routing-Ausfall.** Bisher ging das nur, indem man auf dem Host die Umgebungsvariablen des GraphHopper-Containers bearbeitete und ihn neu startete; wer keinen Serverzugang hatte, konnte die Region gar nicht ändern. Im Reiter **System** steht dafür jetzt die Karte „Kartenregion": Auswahl aus allen **555 Geofabrik-Regionen** über ein Suchfeld mit Pfadanzeige („Europe › Germany › Bayern"), die vier Installer-Regionen als Schnellauswahl obenauf.

  **Vor dem Klick steht die Rechnung, nicht danach die Überraschung.** Zu jeder gewählten Region zeigt das Panel, was sie kostet: Größe des Extracts (per HTTP-HEAD ermittelt, nicht geschätzt), benötigter Arbeitsspeicher gegen verfügbaren, benötigter Plattenplatz gegen freien, und die zu erwartende Dauer. Beim Arbeitsspeicher werden **zwei** Zahlen ausgewiesen — der freie und der „zurückgewinnbare", also der Heap des laufenden GraphHopper, den der Updater während des Imports verkleinert. Ohne diese Unterscheidung würde das Panel ausgerechnet der Region, die gerade läuft, bescheinigen, sie passe nicht. Reicht es nicht, bleibt der Knopf gesperrt und daneben steht im Klartext, was fehlt.

  **Der Wechsel kostet Sekunden Ausfall statt Stunden.** Der neue Graph wird in einem Wegwerf-Container gebaut, während der laufende GraphHopper unangetastet weiterroutet; erst der fertige Graph erfordert einen kurzen Neustart. Fünf Phasen (Prüfen, Laden, Importieren, Schwenken, Aufräumen) mit Live-Ausgabe im Panel, abbrechbar bis zum Schwenk. **Scheitert etwas vor dem Schwenk — Extract nicht erreichbar, Prüfsumme falsch, Platte voll, Import-OOM —, läuft die bisherige Region unverändert weiter; verloren sind nur Zeit und Plattenplatz.** Wird der neue Container nicht gesund, wandert der alte Graph zurück. Die Karte sagt das im Fehlerfall ausdrücklich, statt es der Erschließung zu überlassen.

  **Die Vertrauensgrenze bleibt, wo sie war.** Das Backend bekommt weiterhin **keinen** Docker-Socket — Socket-Zugriff ist faktisch Root auf dem Host, und ein von außen erreichbarer Container darf ihn nicht haben. Es legt stattdessen eine Absichtsdatei im geteilten Volume ab, die der Updater-Container abarbeitet: derselbe Weg, den der bestehende Update-Trigger schon nimmt, keine neue Berechtigung. Die Ziel-URL ist beidseitig auf `https://download.geofabrik.de/…-latest.osm.pbf` eingegrenzt und wird aus geprüften Bestandteilen neu zusammengesetzt, statt roh durchgereicht zu werden. Regionswechsel und Software-Update schließen sich gegenseitig aus; die aktive Region überlebt ein `docker compose up`, weil sie im Volume liegt statt in der Host-`.env`.

### Security

- **Regionswechsel und Software-Update können nicht mehr gleichzeitig laufen.** Beide fassen denselben Compose-Stack an. Anforderungs- und Trigger-Datei werden jetzt **exklusiv** angelegt; ein zweiter Versuch scheitert mit `409` statt die erste Anforderung zu überschreiben. Der Updater überspringt reguläre Updates, solange ein Wechsel läuft — auch beim manuell ausgelösten Update, das den Trigger dann liegen lässt und nach dem Wechsel nachholt.

---

## [2026.3.0] – 2026-09-03

### Added

- **Die Passwortmaske eines Tracking-Links nennt jetzt die Rolle.** Ein Freigabelink wird entweder nur lesend (`track`) oder als Fahrer-Link (`driver`) angelegt — wer ihn öffnet, erfuhr das bisher aber erst **nach** der Passworteingabe, weil die Gate-Antwort nur `requires_password` und den Konvoinamen trug. Für die Anmeldemaske ist das zu spät: Ein Fahrer, der sein Fahrzeug übernehmen soll, sah dieselbe Maske wie ein Beobachter und konnte vor dem Absenden nicht erkennen, ob er überhaupt am richtigen Link ist. `GET /api/track/{slug}` liefert im Gate deshalb zusätzlich das Feld `scope`, und die Tracking-Ansicht beschriftet die Maske entsprechend („Fahrer-Anmeldung – dieser Link ist passwortgeschützt."). Rückwärtskompatibel: Das Feld kommt hinzu, bestehende Clients ignorieren es, und es ist **keine** Sicherheitsänderung — welche Rechte ein Link hat, entscheidet weiterhin allein der Server (ein Lese-Link kann auch mit Kenntnis des Scopes keine Position senden, eingehende WebSocket-Frames werden dort verworfen). Vor dem Passwort gibt die Antwort weiterhin nichts über den Konvoi preis außer seinem Namen.

- **Leitstellen-Gebiete gibt es jetzt für den ganzen DACH-Raum — und die Verkehrsfeeds von AT und CH lassen sich anschließen.** Die Routenplanung reichte seit der DACH-Umstellung bis Genf und zum Neusiedler See, die Gebietsauswahl im Leitstellen-Dialog aber nur bis zur deutschen Grenze: Die Maske zeigte Österreich und die Schweiz, klickbar war dort nichts. Auswählbar sind jetzt **521 Gebiete** — 400 deutsche Landkreise und kreisfreie Städte, 94 österreichische politische Bezirke, 26 Schweizer Kantone und Liechtenstein. Die Ebenen sind bewusst nicht einheitlich: In Deutschland und Österreich hängt die Zuständigkeit an der Kreis- bzw. Bezirksebene, in der Schweiz am Kanton — Schweizer Bezirke wären zu klein und gibt es in mehreren Kantonen gar nicht. Der Tooltip nennt jetzt neben dem Namen auch Bundesland bzw. Land, weil „Zürich" allein nicht verrät, ob gerade ein Kanton oder ein Kreis unter dem Zeiger liegt; die Übersichtstabelle gruppiert weiterhin nach Bundesland und stellt Schweizer sowie Liechtensteiner Leitstellen unter den Landesnamen.

  **Gebietsschlüssel tragen jetzt ein Länderpräfix** ("DE-08115", "AT-322", "CH-040"). Ohne das kollidieren die Nummernkreise — eine dreistellige österreichische Bezirkskennziffer ist vom Anfang eines deutschen AGS nicht zu unterscheiden. Bestehende Zuordnungen werden mit Migration `0039` umgestellt; sie ist idempotent, lässt leere und nicht gesetzte Gebiete unangetastet und vervollständigt auch teilmigrierte Zeilen. Das API-Schema weist unpräfixierte Schlüssel jetzt ab, statt sie stillschweigend zu speichern.

  **Der Kartenumriss kommt jetzt aus denselben Daten wie die Auswahl** (`gebiete.geojson` → `dach.geojson`) statt aus einer eigenen Quelle. Vorher konnten Gebiete sichtbar über den Maskenrand hinausragen, weil Umriss und Kreisgrenzen aus verschiedenen Datensätzen stammten. Beide Dateien werden von Skripten unter `scripts/geo/` erzeugt und nicht mehr von Hand gepflegt; die Prüfungen darin (Gebietszahl je Land, Flächenabgleich gegen die amtlichen Werte) brechen ab, wenn eine Quelle ihre Struktur ändert. Nebeneffekt: Der Umriss enthält jetzt Exklaven und Inseln, die vorher weggefiltert waren.

  **Verkehrsdaten für AT und CH** lassen sich ohne Codeänderung anschließen: ASFINAG und opentransportdata.swiss sprechen DATEX II, also dasselbe Format wie die mobilithek. Beide wollen ihre Kennung aber im HTTP-Header statt als Client-Zertifikat — dafür gibt es die neue Variable `OPENDATA_TRAFFIC_API_KEYS` (`host|Header-Name:Wert`). Bewusst getrennt von der Feed-Liste, damit die ohne Geheimnisse weitergegeben werden kann; der Header geht nur an genau den angegebenen Host, nicht an andere Feeds und nicht über einen Redirect hinweg. Ohne dieses Setup bleibt es in AT/CH bei Overpass und der Live-Verkehrslage — die Autobahn-API der Autobahn GmbH bleibt naturgemäß deutsch.

- **Routenplanung deckt jetzt den DACH-Raum ab statt nur Deutschland.** GraphHopper lud bisher das Geofabrik-Extract `europe/germany`; jede Route, die über die Grenze führte, scheiterte an „Point is out of bounds" — für grenznahe Verbände und Fahrten nach Österreich oder in die Schweiz war die Planung damit unbrauchbar. Standard ist jetzt das Extract `europe/dach` (Deutschland, Österreich, Schweiz, Liechtenstein, ~5,5 GB); Kartenmaske, Startausschnitt der Karten und der Ortsbezug der Adresssuche ziehen mit. Die Installer bieten DACH als neue erste Option an, Deutschland und die kleineren Regionen bleiben wählbar — wer eine kleinere Region fährt, spart Speicher und Startzeit. Der Arbeitsspeicher-Richtwert steigt entsprechend auf `-Xmx8g` (nur Deutschland: `-Xmx6g`).

  Bei bestehenden Installationen wird der Routing-Graph beim Regionswechsel **automatisch neu gebaut** — das dauert je nach Region bis zu zwei Stunden, passiert aber nur einmal. Bisher wurde nur eine Änderung der Encoded Values erkannt: Wer die OSM-Datei tauschte, bekam stillschweigend weiter Routen aus der alten Region, weil GraphHopper einen vorhandenen Graphen kommentarlos weiterverwendet. Der Abgleich umfasst jetzt auch die Kartendatei. Installationen, die bei ihrer bisherigen Region bleiben, bauen **nicht** neu.

- **Karten zeigen den Regionsfokus und folgen dem Hell-/Dunkel-Design.** Die Routenberechnung ist auf das geladene Kartengebiet begrenzt (DACH, siehe oben), die Karte sah aber überall gleich aus — ein Ziel jenseits der Grenze war erst an der fehlgeschlagenen Berechnung zu erkennen. Alles außerhalb der Region wird deshalb jetzt abgedunkelt bzw. ausgegraut und die Außengrenze selbst als feine Linie gezogen; das Umland bleibt als Orientierung sichtbar, tritt aber deutlich zurück. Gleichzeitig richtet sich die Karte nach dem gewählten Design: im Dunkelmodus werden die Kacheln getönt, damit die Karte nicht mehr als heller Block in der dunklen Oberfläche steht — Route, Sperrungen, Verkehrslage und Fahrzeug-Marker behalten ihre volle Leuchtkraft. Umgeschaltet wird ohne Neuladen der Karte. Gilt für die Planungs- und Tracking-Karte ebenso wie für die Leitstellen-Übersicht und die Gebietsauswahl im Admin-Portal. Der Regionsumriss (`static/geo/dach.geojson`, ~54 kB) wird aus den wählbaren Zuständigkeitsgebieten abgeleitet (siehe Eintrag oben) — kein zusätzlicher Kartendienst. Lässt er sich nicht laden, bleibt die Karte ohne Maske voll bedienbar.

### Security

- **`cryptography` auf 50.0.1 angehoben.** Die Wheels sind gegen OpenSSL 4.0.2 neu gebaut und schließen damit zehn CVEs im statisch gelinkten OpenSSL (CVE-2026-63072, CVE-2026-63074 bis -63076, CVE-2026-14456, CVE-2026-14457, CVE-2026-54874, CVE-2026-54876, CVE-2026-18798, CVE-2026-75803). Reiner Patch-Bump ohne API-Änderung.

- **`fast-uri` und `browserslist` im Frontend gepatcht.** `fast-uri` 3.1.5 (transitiv über `ajv`) war von vier High-CVEs zu SSRF und Host-Confusion betroffen (CVE-2026-75931, -75975, -75899, -76172); der Override steht jetzt auf `^3.1.6`. `browserslist` 4.28.2 war über zwei DoS-Advisories angreifbar (CVE-2026-73088 Prototype-Write, CVE-2026-73089 unbegrenztes Cache-Wachstum) und ist auf `^4.28.7` gepinnt. `npm audit` meldet danach null Schwachstellen.

- **`util-linux` im Backend-Image gepatcht.** CVE-2026-53615 (Integer-Overflow in libblkid) betraf die gesamte util-linux-Paketfamilie im `python:3.14-slim`-Basisimage. Debian hatte den Fix bereits ausgeliefert; das Build zieht ihn jetzt per `apt-get upgrade` nach.

- **`setuptools`-Floor auf 83.0.0 angehoben.** CVE-2026-59890 erlaubt es, MANIFEST.in-Ausschlüsse über eine NFC/NFD-Unicode-Kollision zu umgehen. Praktisch nicht ausnutzbar, weil dieses Image nur installiert und ausführt statt sdists zu bauen — der Pin folgt trotzdem der tatsächlich gepatchten Version, damit die VEX-Begründung für die Restkopie im Basisimage stimmig bleibt.

- **Scan-Suppressions des Updater-Images aktualisiert.** Neue Funde aus den `docker:cli`-Rebuilds sind mit Erreichbarkeitsbewertung dokumentiert (VEX: not_affected) statt stillschweigend zu blockieren — zuletzt CVE-2026-56854 (`x/crypto/ssh`, rein serverseitig) und CVE-2026-84304 (gRPC-Go OOM über fragmentierte HTTP/2-Frames). Beide stecken ausschließlich in den upstream mitgelieferten `docker-buildx`- und `docker-compose`-Binaries; der Updater betreibt weder SSH-Server noch gRPC-Listener.

---

## [2026.1.1 – 2026.2.2] – 2026-07-09 bis 2026-08-26

> **Sammelabschnitt.** Diese Änderungen wurden über 18 Tags ausgeliefert
> (`v2026.1.23` bis `v2026.2.2`), ohne dass der CHANGELOG je Release
> fortgeschrieben wurde. Sie sind hier gebündelt statt einzeln zugeordnet —
> die Aufschlüsselung je Tag steht noch aus.

### Added

- **Öffentliche Statusseite unter `/status`.** Ob eine Instanz gerade arbeitet, war bisher nur *innerhalb* des Portals zu sehen — über die Status-Pille in der Planungsansicht, also erst nach der Anmeldung. Wer nicht hineinkam, hatte keine Möglichkeit zu unterscheiden, ob das Portal steht oder das eigene Passwort klemmt. Die neue Seite `/status` ist ohne Anmeldung erreichbar und beantwortet genau diese Frage: eine große Gesamtaussage („Alle Systeme betriebsbereit" / „Eingeschränkter Betrieb" / „Störung") und darunter je eine Kachel für **Portal & Anmeldung**, **Konvoi-Daten**, **Routenplanung**, **Live-Tracking**, **Verkehr & Sperrungen** und **Wetterdaten** — jeweils mit einem Satz, was die Funktion tut, und einem, was der Zustand praktisch bedeutet. Die Seite lädt sich alle 30 Sekunden selbst nach; antwortet der Server gar nicht, ist das die Aussage („Portal nicht erreichbar"), und der zuletzt bekannte Stand bleibt sichtbar. Gestaltung, Farben und Hell-/Dunkelumschaltung kommen aus dem Portal; der Link steht in der Fußzeile der Anmeldeseiten.

  Bewusst **grobkörnig**: Die Seite ist öffentlich, deshalb nennt sie nur Funktionen und deren Zustand — keine Latenzen, keine Anbieternamen, keine Kartenausschnitte, keine Container- oder Versionsangaben. Diese Details bleiben im angemeldeten Bereich (`GET /api/status`, Reiter Systemübersicht). Datenquelle ist der neue Endpunkt `GET /api/status/public`, dessen Ergebnis 15 Sekunden gecacht wird, damit häufiges Neuladen nicht auf die geprüften Dienste durchschlägt. Zusatzdienste ziehen die Gesamtaussage nicht mit ins Rot: Fällt Wetter oder Verkehr aus, gilt die Instanz als eingeschränkt, nicht als gestört — als Störung zählt nur der Ausfall einer Kernfunktion. Die Zustandsfarben sind fest verdrahtet und **nicht** an das Branding gekoppelt, damit eine Organisation mit grünem Primärton keine grün eingefärbten Störungsmeldungen bekommt. Neu ist außerdem ein leichter, 60 Sekunden gecachter Erreichbarkeitscheck für die Wetter-API (analog zu Overpass und Autobahn) — bisher stand dort „unbekannt", solange niemand Wetter abgerufen hatte.

- **Systemkennzahlen direkt als PRTG-Sensor.** Die Zahlen der Systemübersicht waren über `/api/admin/system/overview` zwar schon ohne Login abrufbar (System-API-Key), kamen aber als fachlich verschachteltes JSON — PRTG erwartet eine flache Kanalliste und hätte auf der Probe ein Skript oder ein Mapping-Template gebraucht. Der neue Endpunkt `GET /api/admin/system/prtg` liefert dieselbe Momentaufnahme direkt im Format des Sensortyps **HTTP Data Advanced**: Kanäle für CPU und Load, Arbeitsspeicher inkl. Swap, Plattenbelegung und Durchsatz, PSI-Druck auf CPU, Speicher und I/O, Container (gesamt/laufend/gestört), Datenbankgröße und -verbindungen sowie Portalnutzung und Antwortzeit. In PRTG genügt damit ein Sensor ohne Zusatzwerk: URL eintragen und unter *Custom HTTP Headers* die Zeile `X-API-Key: cvp_…` hinterlegen. Warn- und Fehlergrenzen zu Auslastung, Druck und gestörten Containern kommen als Startwerte mit; eigene Grenzen in den Kanaleinstellungen bleiben erhalten. Ein zusätzlicher Kanal meldet das **Alter der letzten Stichprobe** — ein stehengebliebener Collector fiel bisher nicht auf, weil die Live-Werte weiterlaufen und nur der Verlauf einfriert. Kennwerte, die der Host nicht messen kann (PSI ohne passenden Kernel, Container ohne erreichbare Docker-API), werden weggelassen statt als Null gemeldet, damit PRTG die Kanäle nicht falsch zuordnet und aus fehlender Auskunft kein toter Stack wird. Schlägt die Messung fehl, antwortet der Endpunkt mit dem Fehlerformat des Sensors statt mit HTTP 500, sodass am Sensor der Grund steht und nicht „Server Error". Zugang wie bei den übrigen lesenden Endpunkten: Superadmin-Token oder System-API-Key, ein Org-Key bleibt ausgeschlossen.

- **Zurück in die laufende Demo statt Absage — und die Absage nennt jetzt den genauen Zeitpunkt.** Die Karenzzeit je IP (Standard 24 h) ist deutlich länger als eine Demo-Sitzung (Standard 2 h). Wer die Demo startete und danach den Tab schloss, den Rechner wechselte oder den Browserspeicher leerte, verlor sein Token und stand vor der Sperre — obwohl **seine eigene** Sitzung noch lief und die dort angelegten Konvois noch da waren. `POST /api/auth/demo-session` prüft deshalb vor der Absage, ob zu dieser Adresse noch eine gültige Sitzung existiert, und gibt sie mit einem frischen Token zurück (`resumed: true`, Audit-Eintrag `demo.session.resumed`); das Banner in der App sagt „Demo-Sitzung fortgesetzt". Der Wiedereinstieg hängt an derselben IP-Adresse wie die Karenzzeit — hinter einem gemeinsamen Anschluss (Büro-NAT, Mobilfunk-CGNAT) teilen sich Besucher damit eine Demo-Umgebung; wo das nicht erwünscht ist, gehört der Anschluss auf die Liste der dauerhaft freigestellten Adressen, dort wird weiterhin jedes Mal frisch angelegt. Ist die Sitzung tatsächlich abgelaufen, bleibt es bei der 429-Absage — die nennt jetzt aber den **genauen Zeitpunkt** der Wiederfreigabe („Wieder möglich ab Donnerstag, 14.08.2026 um 09:35 Uhr") statt nur „in 24 Stunden". Das Backend liefert ihn als ISO-Zeitstempel (`retry_at`, zusätzlich zu `Retry-After`), der Browser zeigt ihn in der Zeitzone des Besuchers an.

- **Upstream-Kontingente sind jetzt pro Aufrufer gedeckelt.** `POST /api/auth/demo-session` gibt jedem eine gültige Sitzung — das ist so gewollt (öffentliche Demo) und beim Erstellen bereits pro IP limitiert. Die **Sitzung selbst** war es bisher nicht: Mit einem einzigen Demo-Token ließen sich beliebig viele Aufrufe auf die Endpunkte fahren, die echtes Budget kosten (HERE-/TomTom-Verkehrslage, HERE-Adresssuche) oder CPU auf dem eigenen GraphHopper binden — die Kontingente der ganzen Instanz leerzufahren kostete also genau eine Anfrage. `POST /api/convoys/{id}/calculate-route`, `GET /api/geocode/search`, `GET /api/traffic/flow` und `POST /api/traffic/flow/route` haben jetzt ein Stundenbudget je Aufrufer (429 mit `Retry-After`, wenn erschöpft): gezählt wird **pro Benutzer** (ein Aufrufer kann also nicht das Budget aller anderen verbrauchen, und Nutzer hinter demselben NAT teilen sich keinen Zähler) und bei Demo-Sitzungen **zusätzlich pro IP**, damit das Durchwechseln frischer Demo-Token das Budget nicht zurücksetzt. Demo-Sitzungen bekommen bewusst das kleinere Budget, weil ihre Zugangsdaten frei zu bekommen sind. Alle Grenzen sind über `QUOTA_*`-Variablen einstellbar (`0` schaltet die jeweilige Drossel ab), siehe `.env.example`.

- **Dauerhafte Ausnahmen von der Demo-IP-Sperre.** Die Karenzzeit je IP-Adresse trifft auch die Anschlüsse, hinter denen planmäßig viele verschiedene Interessenten sitzen: Firmenanschluss, Messe- oder Schulungs-WLAN, der eigene Vertrieb. Bisher blieb dort nur, nach jeder Vorführung von Hand zu entsperren. Der neue Abschnitt **Admin → Demo-Modus → „Dauerhaft freigestellte Adressen"** nimmt solche Anschlüsse dauerhaft aus: eingetragen wird eine einzelne Adresse (`203.0.113.7`) oder ein ganzes Netz in CIDR-Schreibweise (`203.0.113.0/24`, ebenso IPv6) samt Notiz, wozu die Ausnahme gehört. Beim Anlegen wird eine bereits laufende Sperre für diese Adresse mit aufgehoben — wer freistellt, will jetzt freigeschaltet haben und nicht erst nach Ablauf der Karenzzeit. Freigestellte Adressen werden zudem gar nicht erst mitgeschrieben und tauchen in der Sperrliste nicht auf. Hostbits werden verworfen (`203.0.113.7/24` → `203.0.113.0/24`), damit ein Eintrag bedeutet, was dort steht; `0.0.0.0/0` wird abgelehnt, weil das die Karenzzeit stillschweigend für alle abschalten würde (dafür gibt es die Einstellung „Karenzzeit 0"). Neue Tabelle `demo_ip_allowlist` (Migration `0038`), neue Endpunkte `GET`/`POST`/`DELETE /api/admin/demo-ip-allowlist`; Anlegen und Entfernen stehen im Audit-Log.

- **`JWT_ALGORITHM` wird beim Start validiert.** ConvoyPlan signiert Tokens symmetrisch mit `JWT_SECRET`; die Durchsetzung der Claims (`is_superadmin`, `role`, `org_id`) sitzt serverseitig, die Signatur ist also die einzige Schranke. Ein versehentliches `JWT_ALGORITHM=none` hätte die Signaturprüfung komplett abgeschaltet — jeder hätte sich dann selbst ein `is_superadmin: true` ausstellen können. Das Backend akzeptiert jetzt nur noch `HS256`/`HS384`/`HS512` und verweigert sonst den Start, und zwar in **jeder** Umgebung (auch Entwicklung), weil es keinen Fall gibt, in dem `none` richtig ist.

- **Neuer Admin-Reiter „Systemübersicht" — Zustand, Verlauf und Monatsberichte der Instanz.** Bisher endete die Sicht auf den Betrieb bei „Dienst erreichbar ja/nein"; wie viel Luft die Maschine unter ConvoyPlan noch hat und wie stark das Portal genutzt wird, war nur über den Host selbst zu ermitteln. Der neue Reiter beantwortet beides — im Admin-Portal und, identisch, über die API:
  - **Live-Zustand:** CPU-Auslastung und Load, Arbeitsspeicher inkl. Swap, Belegung je Mountpoint, Lese-/Schreibdurchsatz sowie der **Druck auf Platte, CPU und Speicher** (PSI, Linux ≥ 4.20) — der Kennwert, der eine ausgelastete von einer überlasteten Platte unterscheidet. Dazu Datenbankgröße und -verbindungen, Host-Laufzeit und die Zahl der gerade im Portal aktiven Benutzer.
  - **Docker-Health:** Zustand und Healthcheck jedes Containers samt CPU-/RAM-Verbrauch. Das Backend bekommt dafür bewusst **keinen** Docker-Socket (der wäre gleichbedeutend mit Root auf dem Host, und das Backend ist von außen erreichbar), sondern spricht mit dem neuen, nur lesenden Sidecar `dockerproxy`; schreibende Aufrufe sind gesperrt. Fällt er aus, bleiben alle übrigen Kennzahlen verfügbar.
  - **Historie:** Ein Collector im Backend schreibt alle 5 Minuten eine Stichprobe (90 Tage aufbewahrt) und verdichtet jeden abgeschlossenen Tag zu einer Tageszeile (3 Jahre). Die Verlaufsdiagramme wählen die Auflösung automatisch zum Zeitraum (Rohdaten → Stundenmittel → Tageswerte), sodass „1 Stunde" wie „1 Jahr" zügig lädt.
  - **Portalnutzung:** Wie viele Benutzer gleichzeitig aktiv waren, wie viele es je Tag eindeutig waren, dazu Anmeldungen, Requests, Serverfehler und Antwortzeit. Erfasst wird je Benutzer und Tag genau eine Zeile (ID, Organisation, erster/letzter Zugriff, Request-Zahl) — keine aufgerufenen Seiten, keine IP-Adressen; wer was getan hat, steht weiterhin ausschließlich im Audit-Log.
  - **Monatsberichte:** Kennzahlen eines Monats als JSON, CSV (Semikolon + Dezimalkomma, öffnet sich in Excel ohne Nacharbeit) oder PDF (Querformat mit Zusammenfassung und Tagestabelle). Da die Berichte auf den Tageswerten aufsetzen, funktionieren sie auch dann noch, wenn die Rohdaten des Monats längst gelöscht sind.
  - Neue Endpunkte unter `/api/admin/system/*` (Superadmin), in Swagger unter dem Tag `system-metrics` dokumentiert; neue Migration `0034`. Abschaltbar über `SYSTEM_METRICS_ENABLED=false` bzw. `DOCKER_METRICS_ENABLED=false`; Taktung und Aufbewahrung sind konfigurierbar (siehe `.env.example` und Wiki-Seite „Systemübersicht").
- **Selbstheilung bei fehlgeschlagenen Deployments (kein stiller Totalausfall mehr).** Bislang konnte ein Backend-Image, das älter als der DB-Migrationsstand ist (z. B. ein versehentliches Downgrade auf ein `:beta`-Image, das eine bereits angewendete Migration nicht kennt), die gesamte API lautlos lahmlegen: Der Boot-Befehl `alembic upgrade head && uvicorn` brach mit „Can't locate revision" ab, uvicorn startete nie, der Container geriet in einen Restart-Loop und Caddy lieferte auf **alle** `/api/*`-Routen 502 — auch auf harmlose wie `/api/version`. Vier neue Schutzebenen verhindern das:
  - **Healthcheck:** Der `backend`-Dienst hat jetzt einen Docker-Healthcheck auf `/health`. Docker und der Updater erkennen dadurch einen crashenden Backend-Container, statt „Container gestartet" als Erfolg zu werten.
  - **Robuster Boot-Entrypoint** (`backend/docker-entrypoint.sh`): erkennt den Fall „Image älter als DB-Schema", schreibt eine klare, umsetzbare Diagnose ins Log, hinterlegt einen Alert-Marker und bricht bewusst *fail-closed* ab (keine App gegen ein unbekannt-neueres Schema).
  - **Automatischer Rollback:** Der Updater merkt sich vor jedem Deploy das laufende Backend-Image (per Image-ID, damit ein verschobenes Tag den Rollback nicht aushebelt), wartet nach dem Deploy auf `healthy` und stellt bei Fehlschlag automatisch die vorherige, funktionierende Version wieder her. Betrifft beide Updater-Varianten (`update-images.sh` und `update.sh`).
  - **Alert an Superadmins:** Der (wieder gesunde) Backend-Container liest den Marker und benachrichtigt alle Superadmins per E-Mail über den fehlgeschlagenen Deploy, den Rollback bzw. den abgebrochenen Start — genau einmal pro Ereignis.

### Fixed

- **Die abgelehnte Demo nennt jetzt den Grund.** Das Backend begründet eine Absage bereits im Klartext — „Pro IP-Adresse ist alle 24 Stunden eine Demo-Sitzung möglich, bitte in 23 Stunden erneut versuchen", oder dass der Demo-Modus abgeschaltet ist. Startseite und `/demo` verwarfen diese Begründung und zeigten stattdessen pauschal „Demo konnte nicht gestartet werden. Bitte später nochmal versuchen." Bei einer 24-Stunden-Karenzzeit ist das ein Rat, der ins Leere läuft: Der Besucher sieht keinen Unterschied zwischen „in einer Minute wieder" und „morgen wieder" und probiert es gegen eine Sperre, die noch stundenlang hält. Der API-Client reicht Statuscode und `detail` jetzt als `ApiError` durch, beide Demo-Einstiege zeigen die Begründung des Backends an. Durchgereicht wird ausschließlich Text, der wirklich aus einer Antwort des Backends stammt — ein Netzwerkfehler landet weiterhin beim allgemeinen Hinweis. Die 503-Absage bei abgeschaltetem Demo-Modus wurde von „Demo nicht verfügbar" auf einen Satz umgestellt, der als Antwort an den Besucher taugt.
- **Leitstellen-Grenzen, Routenlinien und die Landkreis-Auswahl sind wieder auf der Karte sichtbar.** Seit dem Sprung auf maplibre-gl 6 wurden in produktiven Builds ausschließlich die Hintergrundkacheln gezeichnet — jede eingezeichnete Fläche und Linie fehlte: die Leitstellen-Übersicht im Admin- und Org-Portal blieb leer, ebenso die berechnete Route in der Planung und die Landkreis-Auswahl beim Anlegen einer Leitstelle. Ursache war der Karten-Worker: maplibre-gl 6 lädt ihn aus einer eigenen Datei, deren Adresse es zur Laufzeit zusammensetzt (`new URL(\`./${name}\`, import.meta.url)`). Weil dieser Ausdruck dynamisch ist, konnte der Bundler ihn nicht erkennen — die Worker-Datei landete nicht im Build und der Browser bekam beim Start der Karte eine 404. Rasterkacheln werden im Hauptthread geladen und waren deshalb unauffällig; alle GeoJSON-Daten werden dagegen im Worker aufbereitet und blieben leer, ohne sichtbare Fehlermeldung. Der Worker wird jetzt beim Bauen ausdrücklich mitgeliefert und der Karte über einen gemeinsamen Einstiegspunkt (`$lib/map/maplibre`) vorgegeben. Die ausgelieferte Content-Security-Policy deckt die neue Adresse ab (`worker-src 'self'`), am Betrieb ändert sich nichts.

- **Eine Demo je IP-Adresse und Tag — die Sperre greift jetzt wirklich.** Die Demo war bislang nur durch den prozessinternen Ratenzähler gebremst (10 Starts pro Stunde und IP). Der war für den vorgesehenen Zweck zu großzügig — hintereinander ließen sich mehrere Sitzungen öffnen — und verlor seinen Zustand bei jedem Backend-Neustart, also bei jedem Update. Der Gate sitzt jetzt in der Datenbank (neue Tabelle `demo_origins`, Migration `0035`): je Client-IP wird der letzte Demo-Start festgehalten, ein zweiter Versuch innerhalb der Karenzzeit wird mit `429` und `Retry-After` abgewiesen. Die Sperre überdauert bewusst die Demo-Organisation selbst — bei kurzer Sitzungslaufzeit ist die Org längst vom Retention-Job gelöscht, während die Karenzzeit noch läuft. Standard sind 24 Stunden, einstellbar im Admin-Portal (Demo-Modus → „Karenzzeit je IP", `0` schaltet sie ab) bzw. über `DEMO_IP_COOLDOWN_HOURS`. Beim Update werden laufende Demo-Sitzungen als Startbestand übernommen. Für den Fall, dass hinter einer Adresse mehrere Interessenten sitzen (Firmenanschluss, Messe-WLAN), listet das Admin-Portal die aktuell gesperrten IP-Adressen und hebt einzelne Sperren auf einen Klick auf. Der Retention-Job löscht abgelaufene Einträge, die Adressen werden also nicht länger als nötig gespeichert.

- **Portalnutzung trennt jetzt Kunden, Demo-Besucher und Administration.** In „Eindeutige Benutzer je Tag" zählte jeder Token gleich viel — eine Demo-Sitzung legt aber je Aufruf ein neues Wegwerfkonto an, und der Superadmin im Admin-Portal ist der Betreiber selbst. Fünf Probeklicks sahen damit aus wie fünf neue Nutzer, und die Kennzahl beantwortete nicht mehr die Frage, für die sie da ist. Die Tagesaktivität führt die Nutzergruppe (`member` / `demo` / `admin`) jetzt als Teil ihres Schlüssels (Migration `0036`, Bestand wird bestmöglich nachgetragen): „Portalnutzer" meint ausschließlich reguläre Nutzer in Organisationen, Demo-Besucher und Administration stehen als eigene Linien daneben — in der Übersichtskachel, im Tagesverlauf, in `/api/admin/system/usage` und in den Monatsberichten (JSON, CSV, PDF). Meldet sich ein Superadmin zusätzlich an einer Organisation an, zählt diese Arbeit korrekt als reguläre Nutzung, weil das Org-Token keine Superadmin-Kennung trägt.

- **`nanoid` auf 3.3.17+ angehoben (GHSA-2v37-7h3g-55p8, high).** Transitive Frontend-Abhängigkeit: Eigene Generatoren konnten bei `size = 0` in eine Endlosschleife laufen. Reiner Lockfile-Bump, keine API-Änderung.
- **Security-Header erreichen jetzt auch bestehende Installationen.** Der Setup-Wizard schreibt beim Einrichten eine Caddyfile nach `/certs/Caddyfile`, und Caddys Entrypoint bevorzugt diese Datei ab dann dauerhaft gegenüber seiner env-basierten Variante. Da sie nur **einmal** geschrieben wurde, fror sie die Proxy-Konfiguration der Instanz ein: Eine Installation, die vor Einführung des Header-Blocks eingerichtet wurde, lieferte auch nach beliebig vielen Image-Updates weiterhin Antworten **ohne** HSTS, CSP, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` und `Permissions-Policy` — die Clickjacking-/MIME-Sniffing-Grundabsicherung fehlte dort also komplett. Das Backend prüft die persistierte Caddyfile jetzt bei **jedem Start** gegen die aktuelle Header-Baseline und erzeugt sie bei Bedarf aus den gespeicherten Setup-Werten (Domain, TLS-Modus, ACME-Mail) neu — inklusive Live-Reload über Caddys Admin-API, ohne erneuten Durchlauf des Setup-Wizards. Der Check ist fail-open: Schlägt er fehl, startet das Backend trotzdem. Caddys Entrypoint protokolliert eine veraltete Datei zusätzlich als Warnung. Die Caddyfile-Erzeugung liegt dafür jetzt zentral in `backend/app/services/caddy_config.py` (bisher im Setup-Router); neue Header dort ergänzen rollt sie beim nächsten Start automatisch auf Bestandsinstallationen aus.
- **`/api/version` verrät den exakten Build nicht mehr an Unangemeldete.** `settings.app_version` ist ein `git describe`-String und lautet zwischen zwei Tags z. B. `2026.1.1-4-g37b9dad` — zusammen mit der ausgelieferten Commit-SHA konnte damit jeder unangemeldete Besucher ablesen, dass die Instanz unveröffentlichten Code fährt und welchen Commit genau. Anonyme Aufrufer bekommen jetzt nur noch die Release-Version (`2026.1.1`) und keine SHA; angemeldete Benutzer erhalten unverändert den präzisen Build, den Support und Admin-Bereich brauchen. Der Endpunkt bleibt öffentlich (Login-Seite und Update-Hinweis nutzen ihn) und akzeptiert ein ungültiges Token weiterhin ohne Fehler — er antwortet dann eben anonym.

- **Login per E-Mail ist jetzt unabhängig von Groß-/Kleinschreibung.** E-Mail-Adressen wurden bisher wörtlich gespeichert und verglichen — `Max@x.de` konnte sich nicht als `max@x.de` anmelden, und trotz Unique-Constraint ließen sich zwei Konten anlegen, die sich nur in der Schreibweise unterschieden. Alle Stellen, die eine Login-Adresse speichern oder nachschlagen (Registrierung, Admin-Anlage/-Bearbeitung, Org-Einladung, Org-Mitglied hinzufügen, Passwort-Reset, Setup, Login selbst), normalisieren die Adresse jetzt einheitlich (getrimmt, klein geschrieben). Migration `0033` schreibt bestehende Zeilen entsprechend um und ergänzt einen case-insensitiven Unique-Index (`lower(email)`); bei einer bereits vorhandenen Kollision bricht die Migration mit den betroffenen Adressen ab, statt Konten stillschweigend zusammenzuführen oder zu löschen.
- **Login-Link in Zugangsdaten-E-Mails führt nicht mehr ins Leere.** Wurde ein Benutzer ohne Organisationszuordnung angelegt und per „Anlegen & Einladen" eingeladen, verwies der „Jetzt anmelden"-Knopf in der E-Mail auf `…/login` — eine Route, die es gar nicht gibt (Org-Mitglieder melden sich unter `/o/<slug>/login`, Superadmins unter `/admin` an). Der Login-Link wird jetzt zentral aufgebaut: Org-Mitglieder bekommen ihren Org-Login (`/o/<slug>/login`), Superadmins den Admin-Login (`/admin`), und alle übrigen die Startseite mit der Organisations-Code-Eingabe (`/`) — nie mehr die tote `/login`-Adresse. Betrifft sowohl die Admin-Einladung als auch die öffentliche Passwort-zurücksetzen-Mail.
- **Zeitplan-Zeiten werden nicht mehr um den Zeitzonen-Offset verschoben.** Die geplanten Wegpunkt-Zeiten (`planned_arrival`/`planned_departure`) lagen weiterhin in `timestamptz`-Spalten — dasselbe Problem, das Migration `0029` für die Konvoi-Startzeit behoben hatte: asyncpg gab die als UTC getaggte Wall-Clock zurück, und das Frontend interpretierte sie per `new Date(...)` in der lokalen Zeitzone neu, wodurch der gesamte Zeitplan um den lokalen Offset verrutschte (z. B. Abmarsch 06:00 → 08:00 in CEST). Migration `0030` stellt die Spalten auf `timestamp without time zone` um (wie `0029`), und der Zeitplan wird jetzt durchgängig in naiver Wall-Clock berechnet und ausgeliefert — die angezeigten Zeiten entsprechen wieder exakt der eingegebenen Startzeit.
- **Wegpunkt-Ankunftszeiten folgen jetzt der echten Streckenlage statt einer Gleichverteilung.** Der Zeitplan teilte die gesamte Fahrzeit bisher **gleichmäßig** auf die Anzahl der Abschnitte auf (`Fahrzeit ÷ (Wegpunkte + 1)`) — ein einzelner Wegpunkt bei 40 % der Strecke wurde dadurch auf 50 % der Fahrzeit terminiert (bei Abmarsch 06:00 z. B. Ankunft 08:36 statt der tatsächlichen Streckenlage). Die Ankunftszeiten werden jetzt **distanzproportional** berechnet: Jeder Wegpunkt wird auf die Routengeometrie projiziert, und seine Fahrzeit ergibt sich aus seinem Anteil an der Gesamtstrecke. Ein Wegpunkt bei 40 % der Strecke wird damit auch nach 40 % der Fahrzeit erreicht. Haltezeiten (`hold_duration_min`) werden weiterhin kumulativ auf alle nachfolgenden Ankünfte aufgeschlagen. (Die Gesamtfahrzeit selbst richtet sich unverändert nach der eingestellten Marschgeschwindigkeit des Verbands — bewusst niedriger als reine Pkw-Routing-Zeiten wie bei Google Maps.)
- **Zeitplan zeigt jetzt Abmarsch- und Ziel-Ankunftszeit.** Die Zeitplan-Tabelle listete nur die Wegpunkte samt Haltezeiten, aber nicht die geplante Gesamt-Ankunft am Ziel. Sie enthält jetzt zusätzlich eine **Abmarsch**-Zeile (Startzeit) und eine **Ziel**-Zeile mit der berechneten Ankunft (Abmarsch + gesamte Fahrzeit + alle Haltezeiten). Beide Zeiten werden auf derselben Zeitbasis wie die Wegpunkt-Zeiten berechnet (`GET`/`POST …/route` liefern `planned_departure` und `planned_arrival`), sodass der Zeitplan durchgängig konsistent bleibt.
- **Sperrdaten werden jetzt entlang der gesamten Route abgefragt.** Bisher wurden Sperrungen/Baustellen nur in einem festen Radius um den Startpunkt (bzw. die Kartenmitte) abgefragt — Sperrungen weiter entlang der Route wurden nie gefunden. Der neue Endpunkt `POST /api/overpass/closures/route` fragt stattdessen einen 2-km-Korridor entlang der gesamten Routen-Geometrie ab (die Route wird serverseitig auf max. ~150 Stützpunkte ausgedünnt, damit die Anfrage kompakt bleibt); ohne berechnete Route greift weiterhin Punkt+Radius als Fallback. Zusätzlich gibt es jetzt einen Fallback auf Overpass-Mirrors (`kumi.systems`, `private.coffee`), falls der primäre Server (`overpass-api.de`) überlastet ist.
- **Marschbefehl-Modal-Layout repariert.** Das generische Modal-Stylesheet (max. 420px breit, 2rem Padding, Label-Spalten-Layout) stand später im CSS und überschrieb die Befehl-Modal-Styles: Das Modal wurde auf 420px gequetscht, der Pflichtfeld-Stern rutschte in eine eigene Zeile, und der Hinweistext war auf hellem Grund unsichtbar (falsche Theme-Variable). Behoben durch eigene, höher priorisierte Selektoren für das Befehl-Modal (720px breit) sowie einen überarbeiteten Footer (Abbrechen links, Aktionen rechts; unter 560px gestapelte Buttons in voller Breite).
- **Schwarze/weiße Streifen auf Mobile-Browsern beseitigt.** iOS Safari füllt die Flächen hinter Statusleiste und Toolbar mit der Hintergrundfarbe von `html`/`body` — die war bisher nicht gesetzt, wodurch auf Login-, Demo- und Setup-Seiten je nach Theme schwarze bzw. weiße Streifen oben und unten erschienen. Hintergrundfarbe und die `theme-color`-Meta folgen jetzt dem aktiven Theme; zentrierte Vollhöhen-Seiten nutzen `100dvh` (mit `100vh`-Fallback) plus Safe-Area-Insets als Padding.
- **Kanalwechsel zeigen jetzt korrekte An- und Abmeldepunkte je Leitstelle.** Bisher erzeugte jeder Schnittpunkt der Route mit einer Leitstellen-Grenze einen eigenen Eintrag — pendelte die Route an einer Gebietsgrenze hin und her (z. B. Autobahn entlang einer Landkreisgrenze), erschienen im Zeitplan und Marschbefehl viele doppelte „Wechsel" mit identischen Kilometerangaben. Die Berechnung ermittelt jetzt je Leitstelle die tatsächlich durchfahrenen Routenabschnitte und bildet daraus eine sequenzielle Übergabekette: Der Verband ist immer bei genau einer Leitstelle angemeldet — bei jedem Wechsel wird **erst bei der alten Leitstelle abgemeldet, dann bei der neuen angemeldet**; überlappen sich Gebiete (Grenz-Pendelei), liegt der Übergabepunkt in der Mitte des gemeinsamen Korridors. Der erste Eintrag der Kette ist die **„Convoy Anmeldung"** bei der Start-Leitstelle (km 0) mit ihrer Anrufgruppe. Zeitplan, Marschbefehl-Formular und PDF-Export zeigen die neue Spalte „Aktion" (Convoy Anmeldung/Anmelden/Abmelden).

- **Kein automatisches Downgrade beim Wechsel von Beta zurück auf Stable.** Eine Instanz, die im Beta-Kanal lief, ist neuer als das letzte Release — die Statusanzeige meldete dann im Stable-Kanal fälschlich „Update verfügbar", und der Auto-Updater hätte ein Downgrade aufs ältere Release gefahren (riskant bei bereits angewendeten DB-Migrationen). Jetzt prüfen Backend und Updater die Ancestry (GitHub-Compare bzw. `git merge-base`): Ist der installierte Stand gleich oder neuer als das Release, zeigt die UI „Neuer als letztes Release (Beta-Stand) ✓" und der Updater wartet, bis ein neueres Release den Stand überholt. Der manuelle „Jetzt updaten"-Knopf setzt weiterhin bewusst auf das Release zurück (Rollback-Weg).
- **Beta-Kanal funktioniert jetzt auch bei image-basierten Installationen.** Der Update-Kanal „Beta" versprach „jeder Commit auf `main` wird installiert" — bei Standard-Installationen (`install.sh`, image-basierter Updater) wurden aber immer nur die `:latest`-Images gezogen, die ausschließlich beim Release-Tag gebaut werden. Ergebnis: Status dauerhaft „Update verfügbar", aber „Jetzt updaten" installierte nichts Neues. Jetzt baut der neue Workflow `beta-images.yml` bei jedem Push auf `main` zusätzlich `:beta`-Images (durch die Merge Queue ist jeder `main`-Commit getestet), und der Updater zieht im Beta-Kanal diese Images und folgt dem `main`-HEAD. Ein Kanalwechsel im Admin-Panel löst beim nächsten Check (≤ `UPDATE_INTERVAL`) automatisch ein Update auf das jeweilige Kanal-Ziel aus — auch zurück auf Stable. Als Beta-Ziel gilt dabei der Commit des **letzten erfolgreichen Beta-Image-Builds** (nicht der `main`-HEAD): Direkt nach einem Merge — solange die Images noch gebaut werden — zeigt der Admin-Bereich also kein verfrühtes „Update verfügbar" mehr an, und der Updater zieht keine veralteten Images.
- **Auto-Updater installiert neue Releases jetzt wirklich automatisch.** Der image-basierte Updater (`update-images.sh`, Standard bei Installationen über `install.sh`) reagierte bisher nur auf den manuellen „Jetzt aktualisieren"-Trigger aus dem Admin-Bereich — die UI zeigte zwar „Update verfügbar", installiert wurde von selbst aber nie. Der Updater prüft jetzt alle `UPDATE_INTERVAL` Sekunden (Standard: 300) das neueste veröffentlichte GitHub-Release und zieht bei einem neuen Tag automatisch die Images und startet die Dienste neu. Zusätzlich startet sich der Updater-Container nur noch dann selbst neu, wenn sich sein Image oder die Stack-Datei tatsächlich geändert hat (vorher: nach jedem Update).
- **Updater-Absturz bei GitHub-Ausfall behoben.** War die GitHub-API nicht erreichbar (oder existierte noch kein Release), beendete ein Pipeline-Fehler unter `set -euo pipefail` das komplette Updater-Skript — der Container geriet in eine Restart-Schleife. Betroffen waren beide Varianten (`update.sh` und `update-images.sh`); die Release-Abfrage schlägt jetzt sauber fehl und versucht es im nächsten Intervall erneut.

### Changed

- **E-Mail-Benachrichtigung bei Org-Berechtigung.** Wird ein bestehender Benutzer über `POST /organizations/{id}/members` einer Organisation hinzugefügt, erhält er jetzt automatisch eine E-Mail mit dem Namen der Organisation, seiner neuen Rolle und dem organisationsspezifischen Login-Link (`/o/<slug>/login`), damit klar ist, wo eine Anmeldung möglich ist. Der Versand läuft fire-and-forget mit eigener DB-Session (wie beim Passwort-Reset), sodass das Berechtigen selbst nie an einem SMTP-Ausfall scheitert.
- **Benutzeranlage ohne Passwortvergabe, dafür mit direkter Organisationszuordnung.** Beim Anlegen eines Benutzers (Admin-Panel) wird **kein Passwort mehr manuell vergeben** — das Passwort-Feld ist entfallen. „Anlegen & ✉ Einladen" generiert automatisch ein sicheres Passwort und schickt es dem Benutzer per E-Mail mit; „Anlegen" allein legt den Benutzer mit einem serverseitig generierten Passwort an (das per „Passwort senden"/„Zurücksetzen" nachträglich kommuniziert werden kann). Zusätzlich lässt sich schon bei der Anlage eine **Organisation samt Rolle** (Beobachter/Fahrer/Planer/Admin) zuordnen, sodass der Login-Link in der Einladungs-E-Mail direkt auf die richtige Org-Anmeldung (`/o/<slug>/login`) zeigt und der Benutzer sofort weiß, unter welchem Slug er sich anmeldet. Das Feld `password` in `POST /api/admin/users` ist jetzt optional; neue optionale Felder `org_id` und `org_role` legen die Mitgliedschaft in derselben Transaktion mit an.
- **Dritter Update-Kanal „Nightly" — Beta bedeutet jetzt nummerierte Vorabversionen.** Der Update-Kanal (Admin → Software-Update) kennt jetzt drei Stufen: **Stable** (veröffentlichte Releases, `:latest`), **Beta** (nummerierte Vorabversionen / Release-Kandidaten wie `v2026.2.1-beta.1`, als GitHub-Prerelease geführt, Images `:beta`) und **Nightly** (jeder Commit auf `main`, Images `:nightly`). Das bisherige „Beta = jeder Commit"-Verhalten heißt nun **Nightly** — bestehende Beta-Instanzen werden per Migration automatisch auf „Nightly" umgestellt (Migration `0028`), sodass ihr jeder-Commit-Verhalten erhalten bleibt. Der Prerelease-Workflow baut versionierte Images plus den `:beta`-Tag und veröffentlicht ein GitHub-Prerelease, **ohne** `:latest`/Stable zu berühren (GitHubs `/releases/latest` blendet Prereleases aus). Beide Updater-Varianten (image- und git-basiert) sowie die „Update verfügbar"-Erkennung im Backend kennen alle drei Kanäle. Der frühere `beta-images.yml`-Workflow heißt jetzt `nightly-images.yml`. Hinweis für den Rollout: Instanzen, die den Kanal nur per `UPDATE_CHANNEL`-Env wählen, müssen von `beta` auf `nightly` umgestellt werden (siehe `RELEASING.md`).
- **Versionsschema auf `YYYY.MASTER.FIX` (CalVer) umgestellt.** ConvoyPlan nutzt statt der semantischen Versionierung (`MAJOR.MINOR.PATCH`) jetzt ein kalenderbasiertes Schema: `YYYY` (Jahreszahl) . `MASTER` (Master-Release des Jahres) . `FIX` (Fix-/Beta-Release). Der Wechsel erfolgt nach `1.0.2`; das erste Release im neuen Schema ist `2026.1.1`. Die „Update verfügbar"-Erkennung vergleicht die Versionskomponenten weiterhin rein numerisch, sodass die Reihenfolge über den Wechsel hinweg erhalten bleibt (`2026.1.1` liegt über `1.0.2`). `auto-release.yml` erhöht bei Dependabot-Wellen automatisch die `FIX`-Komponente; Jahr und Master-Release werden bewusst manuell beim Schneiden eines Master-Releases gesetzt.
- **Dependabot-PRs laufen jetzt durch eine Merge Queue und lösen automatisch ein Patch-Release aus.** Bisher blockierten sich gleichzeitige Dependabot-PRs gegenseitig: Nach jedem Merge war der nächste PR „behind" und musste von Hand aktualisiert werden. Das Ruleset erzwingt jetzt GitHubs native Merge Queue — PRs werden seriell von unten nach oben abgearbeitet (temporärer Merge-Branch mit aktuellem `main` → Checks → Squash-Merge → nächster PR), ganz ohne manuelles „Update branch". Sobald die Welle abgearbeitet ist, erstellt der neue Workflow `auto-release.yml` automatisch den nächsten Patch-Tag und stößt den Release-Build an (nur bei Dependabot-Merges; menschliche Merges bleiben Tag-getrieben). Einmalige Admin-Aktion nötig: Ruleset aus `.github/rulesets/main.json` neu importieren (siehe `.github/repo-setup-checklist.md`).

### Added

- **Vor- und Nachname bei der Benutzeranlage.** Benutzer bekommen optionale Felder für Vor- und Nachname: im Admin-Panel (und Org-Admin-Panel analog) beim Anlegen und im Bearbeiten-Modal editierbar, als eigene Spalte in der Benutzertabelle sichtbar und Teil des DSGVO-Datenexports. Einladungs- und Passwort-E-Mails nutzen den Namen jetzt in der Anrede (vorher immer leer).
- **Geführte Onboarding-Tour als Spotlight direkt in der UI.** Die Tour erklärt die App nicht mehr über einen zentrierten Modal-Dialog, sondern führt direkt durch die Bedienoberfläche: Pro Schritt wird das echte Element (Verband-Auswahl, Karten-Buttons, Route berechnen, Tabs, Admin-Link, …) per Spotlight hervorgehoben, die Erklärkarte dockt daneben an und folgt dem Ziel auch bei Tab-Wechsel, Scrollen, Resize und einfahrender mobiler Seitenleiste. Ohne passendes Zielelement (z. B. Willkommensschritt) erscheint weiterhin der zentrierte Fallback.
- **Verkehrsdaten-Konfiguration im Docker-Compose durchgereicht.** Damit die neuen Einstellungen über die `.env` tatsächlich im Backend-Container ankommen, reicht `docker-compose.yml` sie jetzt explizit durch (`HERE_TRAFFIC_API_KEY`, `TOMTOM_TRAFFIC_API_KEY`, `TRAFFIC_FLOW_PROVIDER`, `OPENDATA_TRAFFIC_ENABLED`, `OPENDATA_TRAFFIC_FEEDS` mit BW+Berlin als Default, `OPENDATA_TRAFFIC_CLIENT_CERT`, `OPENDATA_TRAFFIC_CA_CERT`). Zusätzlich wird der Host-Ordner `./secrets` read-only nach `/secrets` gemountet — dort liegen mobilithek-Client-Zertifikat und CA-Kette (per `.gitignore` vom Repo ausgeschlossen).
- **DATEX-II-Unterstützung für bundesweite Baustellendaten (mobilithek).** Der Open-Data-Dienst kann jetzt zusätzlich Feeds im europäischen **DATEX II v2**-Standard einlesen (Format `datex2`) — damit lassen sich die Länder-Feeds aus der **mobilithek** anbinden, die abseits der Autobahn bundesweit Baustellen und Sperrungen abdecken. Der Parser wandelt DATEX-II-`SituationRecords` (Construction-/Maintenance-Works, Straßensperrungen) in Kartenobjekte: Geometrie aus `gmlLineString`/`posList` (sonst `locationForDisplay`-Punkt), Titel/Beschreibung aus den Meldungstexten, Sperrungserkennung über `roadOrCarriagewayOrLaneManagementType` (`roadClosed`/`carriagewayClosures`), Gültigkeit über `overallEndTime` (Abgelaufenes wird ausgeblendet). Große Feeds werden speicherschonend per Streaming geparst. Ist ein Feed per **mTLS** geschützt (mobilithek-Broker), lässt sich über `OPENDATA_TRAFFIC_CLIENT_CERT` das eigene Client-Zertifikat (PEM) und über `OPENDATA_TRAFFIC_CA_CERT` die private Broker-CA-Kette (mobilithek-M2M, `prod-mdp.m2m.de`) zum Verifizieren des Servers hinterlegen. Konfiguration wie gehabt über `OPENDATA_TRAFFIC_FEEDS` als `datex2|<url>`.
- **Offene Baustellenfeeds um Berlin erweitert (Multi-Format-Framework).** Die Open-Data-Quelle liest jetzt Feeds in mehreren Schemata: neben **MobiData BW** (Baden-Württemberg, CIFS-Stil) auch die **Berliner Verkehrsinformationszentrale (VIZ)** — beide standardmäßig aktiv und ohne API-Key/Registrierung. Da jede Region ihr eigenes GeoJSON-Schema nutzt, gibt es pro Format einen kleinen Adapter (`mobidata_bw`, `berlin_viz`); Berlins GeometryCollections werden in einzelne Linien/Punkte zerlegt, abweichende Zeit-/Sperrungsfelder normalisiert. Weitere Regionen lassen sich über `OPENDATA_TRAFFIC_FEEDS` als `format|url` ergänzen. Für eine wirklich bundesweite Abdeckung abseits der Autobahn bleibt die mobilithek (DATEX II) die offizielle Aggregation — deren maschineller Zugang erfordert allerdings Registrierung und Client-Zertifikat.
- **HERE-/TomTom-Keys im Superadmin-Bereich hinterlegbar.** Die API-Keys für die Live-Verkehrslage müssen nicht mehr per Umgebungsvariable gesetzt werden: Unter Admin → „Live-Verkehrslage (Stau)" können Superadmins den HERE- bzw. TomTom-Key direkt eintragen, den bevorzugten Anbieter wählen und den Status sehen (gesetzt via Datenbank/Umgebungsvariable, aktiver Anbieter). Die Werte liegen in `system_settings` und **überschreiben** die ENV-Konfiguration; das Feld zeigt nie den gespeicherten Key im Klartext. Sobald ein Key hinterlegt ist, ist die Verkehrslage **bundesweit** verfügbar (HERE/TomTom decken ganz Deutschland ab — anders als die regionalen Open-Data-Baustellenfeeds). Neue Endpunkte `GET`/`PUT /api/admin/settings/traffic-keys`.
- **Live-Verkehrslage (Stau) optional über HERE/TomTom — vorbereitet eingebunden.** Die App kann jetzt die Echtzeit-Verkehrslage (Fließgeschwindigkeit/Stau, grün→gelb→rot) entlang der Route anzeigen — wie man es von Google Maps kennt. Da es dafür keine kostenlose offene Quelle mit Stadtabdeckung gibt, ist die Anbindung an die kommerziellen Anbieter **HERE** und **TomTom** vollständig verdrahtet, aber **standardmäßig inaktiv**: Erst wenn eine Installation ihren eigenen API-Key hinterlegt (`HERE_TRAFFIC_API_KEY` bzw. `TOMTOM_TRAFFIC_API_KEY`, beide mit kostenlosem Kontingent), erscheint im Export-Tab der Schalter „Verkehrslage laden" und die Ebene wird über die Karte gelegt. Ohne Key bleibt alles unverändert (kein Schalter, keine Anfragen). Die Verkehrsdaten werden als JSON abgerufen und **selbst als farbige Linien gerendert** (keine fremden Kartenkacheln); die Quelle ist per `TRAFFIC_FLOW_PROVIDER` wählbar (Standard: HERE bevorzugt). Neue Endpunkte `GET /api/traffic/flow/status`, `GET /api/traffic/flow`, `POST /api/traffic/flow/route`. Hinweis: Die Anzeige von HERE-/TomTom-Verkehrsdaten auf der OSM-Basiskarte kann lizenzpflichtig sein — die Nutzungsbedingungen des Anbieters sind vor Produktivbetrieb zu prüfen (Verantwortung der jeweiligen Installation).
- **Dritte Verkehrsdatenquelle: offene regionale Baustellen-/Sperrungs-Feeds (Open Data).** Neben Overpass und der Autobahn-API werden jetzt auch lizenzfreie, offene GeoJSON-Feeds im MobiData-BW-/CIFS-Stil eingelesen und in dieselbe Kartenebene gemischt — damit werden Baustellen/Sperrungen auch abseits der Autobahn (Bundes-, Landes-, Kreisstraßen) erfasst, sofern eine Region ihre Daten offen bereitstellt. Vorkonfiguriert ist **MobiData BW** (Baden-Württemberg). Die Feed-Liste ist über `OPENDATA_TRAFFIC_FEEDS` (kommaseparierte URLs) **pro Installation** erweiterbar, ohne Code-Änderung; abgelaufene Ereignisse werden anhand ihres Endzeitpunkts ausgeblendet, aktive/künftige auf Routenkorridor bzw. Radius gefiltert und für 5 Minuten gecacht. Die Quelle ist optional und ausfalltolerant (kein Key, kein harter Fehler bei Nichterreichbarkeit); per `OPENDATA_TRAFFIC_ENABLED=false` abschaltbar.
- **Zweite Verkehrsdatenquelle: Autobahn-API (bund.dev) zusätzlich zu Overpass.** Baustellen, Sperrungen und Hindernisse wurden bisher nur aus OpenStreetMap/Overpass geladen — kurzfristige Sperrungen, Unfälle und Hindernisse auf Bundesautobahnen fehlten dort häufig. Ab sofort werden die Daten aus **Overpass und der offiziellen Autobahn-API** (`autobahn.api.bund.dev`: `roadworks`, `warning`, `closure`) zusammengeführt und in einer gemeinsamen Kartenebene angezeigt („in einen Topf"). Der bundesweite Autobahn-Datensatz wird gebündelt geholt, für 5 Minuten gecacht und lokal auf den Routenkorridor bzw. Radius gefiltert; doppelte Meldungen (dieselbe Baustelle an mehreren Autobahnkreuzen) werden entfernt. Fällt eine Quelle aus, liefert die andere weiterhin Ergebnisse — nur wenn beide scheitern, gibt es einen Fehler. Auf der Karte werden die Sperrungen jetzt nach Schweregrad eingefärbt (rot = Voll-/Sperrung, gelb = Verkehrswarnung/Hindernis, orange = Baustelle), und die Statusanzeige zeigt einen eigenen Punkt für die Erreichbarkeit der Autobahn-API.
- **Zusatzkanäle der Leitstellen direkt im Kanalwechsel-Plan.** Die bei einer Leitstelle hinterlegten weiteren Funkgruppen (z. B. Führungskanal) werden jetzt mit den Kanalwechseln mitgeliefert: In Zeitplan und Marschbefehl-Formular lässt sich jede Anmelde-Zeile per Tipp/Klick aufklappen (funktioniert damit auch am Smartphone, wo es kein Hover gibt); das Marschbefehl-PDF listet die Zusatzkanäle als Zusatzzeile unter der jeweiligen Leitstelle.
- **Live-Tracking meldet Wegpunkte und Leitstellenwechsel anhand der Konvoi-Position.** Die Tracking-Ansicht (intern und über Tracking-Links, inkl. Fahrer-Links) projiziert alle sendenden Fahrzeuge auf die Route und kennt damit Spitze und Schluss des Verbands. Oben auf der Karte zeigt eine Leiste den nächsten Punkt voraus („In 2,4 km: Leitstellenwechsel → ILS FFB"); erreicht die Spitze einen Übergabepunkt oder Wegpunkt, erscheint eine Meldung mit Ton und Vibration — bei Leitstellenwechseln inklusive Abmelde-/Anmelde-Info und Anrufgruppe. Solange der Verband den Punkt passiert, zählt die Meldung mit („3/5 Fahrzeuge passiert") und bestätigt grün, sobald auch das letzte Fahrzeug durch ist.
- **Optionale E-Mail nach automatischen Updates.** Im Update-Modus „Automatisch" lässt sich unter Admin → Software-Update jetzt zusätzlich ankreuzen, dass alle aktiven Superadmins per E-Mail informiert werden, **nachdem** ein Update automatisch installiert wurde (erkannt am Wechsel der installierten Version; genau eine Mail pro Stand, SMTP-Konfiguration erforderlich). Standardmäßig aus; gespeichert in `system_settings` (`update.notify_on_auto`), vorkonfigurierbar per `UPDATE_NOTIFY_ON_AUTO`.
- **Update-Modus „Automatisch" / „Benachrichtigen" im Admin-Bereich.** Neben dem Update-Kanal lässt sich unter Admin → Software-Update jetzt der Update-Modus wählen. **Automatisch** (Standard) installiert verfügbare Updates im gewählten Kanal ohne weiteres Zutun. **Benachrichtigen** deaktiviert die automatische Installation: Sobald im gewählten Kanal ein Update verfügbar ist, erhalten alle aktiven Superadmins einmalig eine E-Mail (pro Update-Ziel; SMTP-Konfiguration erforderlich) und installieren dann bewusst über „Jetzt updaten". Der Modus wird in `system_settings` (`update.mode`) gespeichert, an den Updater-Container gereicht (`/update_status/mode`) und ist per `UPDATE_MODE` als Fallback vorkonfigurierbar (neue Endpunkte `GET`/`PUT /api/admin/settings/update-mode`, Prüfintervall via `UPDATE_NOTIFY_INTERVAL`).

- **Update-Kanal „Stable" / „Beta" im Admin-Bereich.** Unter Admin → Software-Update lässt sich jetzt der Update-Kanal umschalten. **Stable** (Standard) meldet und installiert nur **veröffentlichte GitHub-Releases** – ein einzelner Commit auf `main` löst kein Update mehr aus und wird auch nicht mehr fälschlich als „Update verfügbar" angezeigt. **Beta** verfolgt weiterhin jeden Commit auf `main` (für Tests/Vorab-Versionen, v. a. bei quellbasierten Installationen). Die Statusanzeige vergleicht im Stable-Kanal gegen das neueste Release (Tag + Commit) statt gegen die Spitze von `main`; gibt es noch kein Release, wird das sauber als „noch kein Release veröffentlicht" ausgewiesen. Der gewählte Kanal wird in `system_settings` (`update.channel`) gespeichert, an den Updater-Container gereicht und ist per `UPDATE_CHANNEL` als Fallback vorkonfigurierbar (neue Endpunkte `GET`/`PUT /api/admin/settings/update-channel`).
- **Changelog-Hinweis nach Versionswechsel.** Nach einem Update auf eine neue Version wird den Nutzern einmalig ein „Neue Version"-Dialog mit den Release-Notes angezeigt – live aus dem GitHub-Release der laufenden Version geladen (neuer öffentlicher Endpunkt `GET /api/version/changelog`, gecacht). Ausschlaggebend ist ausschließlich der Wechsel der **Version** (x.y.z), nicht des Commits: Build-Metadaten (`+sha`) und `git describe`-Suffixe werden ignoriert, und die zuletzt gesehene Version wird pro Gerät gemerkt. Beim allerersten Start wird der aktuelle Stand still vermerkt, ohne den Dialog anzuzeigen.
- **Adress-Eingabe direkt bei „Punkt setzen".** In der Routen-Erstellung kann der aktive Punkt (Start, Ziel oder Wegpunkt) jetzt nicht nur per Kartenklick, sondern auch oben in der Hinweis-Leiste direkt per Adress-Suche gesetzt werden.

### Changed

- **Offline-Erkennung im Live-Tracking deutlich schneller.** Die Tracking-Verbindung nutzt jetzt einen Anwendungs-Heartbeat (Ping/Pong über die WebSocket): Bricht das Mobilfunknetz weg, bleibt der TCP-Socket oft minutenlang scheinbar „offen" – der Heartbeat erkennt den toten Link nun innerhalb weniger Sekunden, zeigt die „Du bist offline"-Meldung sofort an und stößt automatisch einen Reconnect an.
- **Karten-Tiles der Route werden zuverlässiger vorgeladen.** Die Offline-Vorbereitung schreibt die Tiles des Routen-Korridors jetzt direkt in den Tile-Cache (statt nur auf die Service-Worker-Interception zu setzen) – das funktioniert auch beim ersten Aufruf, bevor der Service Worker die Seite kontrolliert. Zusätzlich werden auch die Nah-Zoomstufe (Zoom 16) abgedeckt und das Cache-Budget erhöht, sodass die Route auch ohne Netz sichtbar bleibt.
- **Querformat auf Smartphones: größere, besser lesbare Karten-Bedienelemente.** Im kurzen Querformat werden die Karten-Knöpfe (Route, Norden, Fahrtrichtung, …) nicht mehr stark verkleinert, sondern in einer umbrechenden Reihe mit fingerfreundlicher Größe angeordnet.

- **Live-Tracking: überarbeitete Fahrzeug-Stati & eigener „Status"-Reiter.** Die Kurz-Stati zur Kommunikation zwischen Fahrzeugen und Konvoiführung liegen jetzt in einem eigenen Reiter „Status" (neben „Fahrzeuge" und „Zeitplan"). Neue Statuswerte mit fester Farbcodierung: **Geplant** (grau, Standard), **Unterwegs** (blau – wird automatisch gesetzt, sobald ein Fahrzeug gewählt wird bzw. sendet), **Angekommen** (grün – automatisch beim Eintreffen im Zielradius oder manuell), **Technischer Halt** (gelb – mit Dringlichkeit Standard/Dringend/Sehr dringend) und **Ausfall/Technische Störung** (rot – Stufen „Totalausfall, sofort halten" und „eingeschränkt, in Sicherheit fahren"). Die Fahrzeug-Kennzeichnung in der Liste bleibt erhalten, spiegelt aber die neuen Status-Farben wider; auch die Kartenmarker färben sich entsprechend. Migration `0025`.
- **In-App-Alarm bei Technischem Halt & Ausfall.** Fordert ein Fahrzeug einen technischen Halt an oder meldet einen Ausfall, erhalten alle verbundenen Tracking-Clients (insb. die Konvoiführung) sofort einen Alarm-Banner mit Fahrzeug, Dringlichkeit/Schweregrad und optionalem Grund – inklusive Signalton und Vibration. Im „Status"-Reiter werden die Meldungen gesammelt und können quittiert werden.
- **Drehbare Karte & Fahrtrichtungs-Pfeile.** Die Karte lässt sich frei drehen; ein „Norden"-Knopf richtet sie wieder nach Norden aus, „Fahrtrichtung" dreht die Karte beim Verfolgen des eigenen Fahrzeugs in Fahrtrichtung (Heading-up). Die Fahrzeug-Pfeile zeigen jetzt die echte Fahrtrichtung – auch bei gedrehter Karte – statt fest an einer Himmelsrichtung zu kleben.
- **Zeitplan mit Verspätungs-Prognose.** Der Zeitplan-Reiter schätzt aus der Position des vordersten Fahrzeugs entlang der Route die aktuelle Verspätung des Konvois und zeigt je Wegpunkt eine Live-Prognose (pünktlich / +X Min / Vorsprung).
- **Querformat & einklappbares Seitenmenü.** Auf Handys und Tablets greift der einklappbare Menü-Modus jetzt auch im Querformat; zusätzlich lässt sich das Seitenmenü auf Desktop/Tablet zu einer schmalen Leiste einklappen, um die Karte zu maximieren.
- **Fahrer-Freigabe-Links (ohne Login Position senden).** Beim Teilen lässt sich jetzt wählen, ob ein Tracking-Link **„Nur ansehen" (Viewer)** oder **„Fahrer"** ist. Über einen Fahrer-Link können Empfänger ohne Anmeldung ein Fahrzeug auswählen und dessen GPS-Position sowie Status (inkl. Technischer Halt / Ausfall mit Alarm an die Konvoiführung) senden – ideal für Fahrer ohne eigenen Account. Die Position wird per WebSocket übertragen (Fallback: Position per Karten-Tippen), ein gewähltes Fahrzeug springt automatisch auf „Unterwegs". Fahrer-Links sind über den Slug autorisiert; ein Passwortschutz wird empfohlen und ist im Teilen-Dialog wählbar. Die Link-Liste zeigt Typ (Viewer/Fahrer) je Link.

---

## [1.0.0] – 2026-06-09

Erste stabile Veröffentlichung für die breite Verteilung. Diese Version bündelt
die seit 0.8.5 hinzugekommene Sicherheits- und Datenschutz-Härtung
(Audit-Log, Brute-Force-Schutz, Passwort-Policy mit Breach-Check,
JWT-Revocation, MFA-Verschlüsselung at-rest, CSP, Security-Header,
CORS-Lockdown), das org-fähige Leitstellen- und Vorschlags-System, die
DSGVO-Funktionen (Datenexport/-löschung, Retention-Container,
Backup/Restore-Skripte) sowie zahlreiche Updater- und Stabilitäts-Fixes zu
einem produktionsreifen Stand.

### Fixed

- **Updater – Selbst-Neustart-Race-Condition behoben.** Der Updater rief intern `docker compose up -d updater` auf, um sich nach jedem Update neu zu erstellen — der orchestrierende Compose-Client wurde dabei beim eigenen Stopp gekillt, sodass der neue Container in `Created` hängen blieb (`<hex>_<project>-updater-1`). Stattdessen startet jetzt ein detachter Helper-Container (`docker:24-cli`) den Recreate, der den Tod des alten Updaters überlebt.
- **Updater – Stack-Datei wird wieder zurückgeschrieben.** `_update_stack_file` nutzte `docker cp $self:/tmp/foo $HOST_PATH`, was im CLIENT-Dateisystem (= im Updater-Container) endete, wo der Host-Pfad nicht existiert; Schreibversuch verlief still im Sand. Schreibt jetzt direkt zum Bind-Mount `/stack/docker-compose.yml`, mit Sidecar-Container als Fallback. Der `:ro`-Flag auf dem Bind-Mount in `docker-compose.yml` wurde entfernt.
- **Updater – pullt sich jetzt selbst.** Bisher wurden alle Service-Images außer dem Updater gepullt — neue Updater-Image-Versionen kamen so nie an. `do_update` pullt jetzt alle Services inkl. Updater; nur das Recreate des Updaters bleibt dem Helper überlassen. Damit verteilen sich zukünftige Updater-Bugfixes automatisch.
- **Updater-Image auf aktuelles `docker:cli` gehoben.** Das Basis-Image war auf dem EOL-Stand `docker:24-cli` gepinnt, dessen mitgeliefertes Docker-CLI-Binary mit einer alten Go-Runtime gebaut war und fixbare HIGH/CRITICAL-Go-CVEs enthielt — der neue Trivy-Container-Scan (T10) blockierte dadurch `main`. `FROM docker:cli` zieht das aktuelle, mit gepatchtem Go gebaute Image.

### Added

- **Audit-Log erweitert (Konvoi & Share-Links).** Das Security-Audit-Log erfasst jetzt zusätzlich **Konvoi-/Marschbefehl-Änderungen** (Anlegen, Ändern – inkl. Liste der geänderten Felder –, Löschen, auch Teilverbände) sowie **Share-Link-Erstellung und -Widerruf** (Slug, Scope, ob passwortgeschützt; ohne das Passwort selbst). Damit sind operative Planungsänderungen lückenlos nachvollziehbar (ISO 27001 A.8.15, T1).
- **Container-Image-Scanning (Trivy).** Neuer blockierender CI-Job `container-scan` prüft die gebauten Backend-, Frontend- und Updater-Images mit Trivy auf HIGH/CRITICAL-Schwachstellen mit verfügbarem Fix (`--ignore-unfixed`). Zusammen mit dem bereits blockierenden `dependency-audit` (`pip-audit`/`npm audit`) und einem in `SECURITY.md` dokumentierten **Patch-SLA** je Schweregrad schließt das ISO-27001-Control A.8.8 (T10).
- **Leitstellen-Tabelle: Suche, Sortierung & Bundesland-Gruppierung.** Über der Leitstellen-Tabelle (beide Portale) gibt es jetzt ein Suchfeld (Name/Anrufgruppe/Organisation/Status/Bundesland) und sortierbare Spaltenköpfe. Standardmäßig sind die Einträge nach **Bundesland** gruppiert (ein-/ausklappbar) — abgeleitet aus den Kreisschlüsseln (AGS) der Leitstelle —, damit die Liste auch bei vielen Leitstellen übersichtlich bleibt. Umgesetzt als wiederverwendbare Komponente `LeitstellenTable`.
- **Org-eigene Leitstellen & Vorschlags-Workflow.** Leitstellen sind jetzt org-fähig: Vom Superadmin angelegte Leitstellen sind **global** für alle Organisationen sichtbar; Organisationen (Org-Admins) können zusätzlich **eigene** Leitstellen anlegen, die zunächst nur für die eigene Organisation sichtbar sind und in deren Routen/Kanalwechsel einfließen. Über einen **„Senden"**-Button reicht ein Org-Admin eine Leitstelle als Vorschlag ein; der Superadmin sieht offene Vorschläge im Leitstellen-Reiter und kann sie **freigeben** (wird global & superadmin-verwaltet, Herkunft bleibt gespeichert), **ablehnen** (mit optionalem Grund, bleibt org-lokal) oder **bearbeiten**. Neue org-scoped API unter `/api/org/leitstellen`, Status-Workflow (`global`/`local`/`pending`/`rejected`) und Migration `0022`. Die Kanalwechsel-Berechnung berücksichtigt pro Route nur globale plus die org-eigenen Leitstellen.
- **Leitstellen-Übersichtskarte.** Im Leitstellen-Reiter (Superadmin- und Org-Portal) zeigt eine Übersichtskarte alle sichtbaren Leitstellengebiete (blau = global, rot = org-eigen) mit Hover-Infos zu Name/Anrufgruppe.
- **Bereits vergebene Landkreise markiert.** In der Landkreis-Auswahl werden Kreise, die schon einer anderen Leitstelle zugeordnet sind, grau markiert (Tooltip „bereits vergeben an …"); sie bleiben anklickbar. Die ausgewählten Kreis-Schlüssel werden je Leitstelle gespeichert.
- **Leitstellen-Gebiet per Landkreis-Klick.** Im Dialog „Neue Leitstelle / Leitstelle bearbeiten" lässt sich das Zuständigkeitsgebiet jetzt zusätzlich zum freien Polygon-Zeichnen auch durch Anklicken ganzer Landkreise/kreisfreier Städte definieren (Button „🗺 Landkreis wählen"). Mehrere Kreise können kombiniert werden und werden serverseitig zu einem zusammenhängenden Gebiet verschmolzen (innere Grenzen verschwinden — wichtig für die Kanalwechsel-Berechnung). Die Kreisgrenzen werden offline aus einer gebündelten, vereinfachten GeoJSON-Datei geladen (`frontend/static/geo/landkreise.geojson`, Daten © GeoBasis-DE / BKG, dl-de/by-2-0). Der GeoJSON-/KML-Import dissolviert nun ebenfalls mehrere Polygone in einer Datei.
- **Backup-/Restore-Skripte.** `scripts/backup.sh` (PostgreSQL-Dump + Upload-/TLS-Volumes + Prüfsummen + Retention) und `scripts/restore.sh`; dokumentiert in `docs/backup-restore.md` inkl. Verschlüsselung-at-rest-Leitfaden (LUKS/Cloud-Volumes, Backup-Verschlüsselung, Schlüsselverwaltung).
- **Content-Security-Policy.** MapLibre-/OpenStreetMap-taugliche CSP in beiden Caddyfile-Quellen (Env-Modus + Setup-Wizard), zusätzlich zu den bestehenden Security-Headern. Standardmäßig **Report-Only** (bricht die Karten-UI nicht); per `CSP_ENFORCE=true` erzwingbar.
- **Security-Audit-Log.** Append-only Protokoll sicherheitsrelevanter Ereignisse (Login-Erfolg/-Fehlschlag, MFA-Aktivierung/-Deaktivierung, Passwortänderung/-Reset, Benutzer-/Org-Anlage und -Löschung, Lizenzaktivierung) inkl. Akteur, Ziel, IP und User-Agent. Einsehbar für Superadmins unter `GET /api/admin/audit-log` (Filter nach Aktion). Neue Migration `0018`.
- **Brute-Force-Schutz.** In-Process-Rate-Limiting auf `/api/auth/login`, `/api/auth/mfa/verify` und `/api/auth/password-reset` (HTTP 429 mit `Retry-After`). Login/MFA zählen nur Fehlversuche, sodass erfolgreiche Logins nicht bestraft werden.
- **Einheitliche Passwort-Policy + Breach-Check.** Mindestens 10 Zeichen sowie Buchstaben und Ziffern; zusätzlich Abgleich gegen die Have-Ich-Been-Pwned-Range-API (k-Anonymity, fail-open bei fehlender Netzanbindung). Konsistent in Registrierung, Passwortänderung und Admin-Benutzerverwaltung. Abschaltbar über `PASSWORD_BREACH_CHECK_ENABLED=false`.
- **Dependency-Scanning.** `.github/dependabot.yml` (pip/npm/GitHub-Actions/Docker) sowie ein CI-Job `dependency-audit` (`pip-audit` + `npm audit`), zunächst advisory.
- **Datenaufbewahrung (Retention).** Neuer `retention`-Container purgt periodisch Live-Positionen (>24 h), Audit-Log-Einträge (>365 Tage) und widerrufene Share-Links (>30 Tage); Fristen über `RETENTION_*` konfigurierbar, jeder Lauf wird im Audit-Log vermerkt (`services/retention.py`, `app.jobs.retention`).
- **Betroffenenrechte (DSGVO Art. 15/17).** `GET /api/admin/users/{id}/export` liefert alle personenbezogenen Daten als JSON (ohne Geheimnisse); `DELETE /api/admin/users/{id}/data` löscht den Benutzer samt abhängiger Daten und **pseudonymisiert** den Audit-Trail (statt ihn zu löschen). Im Admin-Portal (Benutzer bearbeiten → „Datenschutz") als Buttons **Daten exportieren** / **Daten löschen** verfügbar.
- **Detailplan Retention & Betroffenenrechte.** `docs/iso-t5-retention-plan.md` (T5/T5b).
- **Security-Header (Caddy).** `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` und `Permissions-Policy` werden ausgeliefert; `Server`-Header entfernt.
- **`security.txt` & `SECURITY.md`.** Vulnerability-Disclosure-Kontakt unter `/.well-known/security.txt`.
- **ISO-Zertifizierungs-Bewertung.** `docs/iso-certifications-review.md` mit Normen-Priorisierung und code-gestützter Gap-Analyse.
- **Host-Watchdog (systemd-Timer).** `scripts/install.sh` installiert einen `convoyplan-updater-watchdog.timer`, der alle 2 Minuten verwaiste Updater-Container aufräumt und einen fehlenden/abgestürzten Updater neu startet. Defense-in-Depth gegen zukünftige Self-Restart-Probleme. Wird auf Systemen ohne systemd übersprungen.

### Changed

- **Superadmin-Login in `/admin` integriert.** Die separate Route `/login` wurde entfernt; `/admin` ist jetzt self-gated: nicht angemeldete Aufrufe zeigen direkt die Anmeldemaske (inkl. MFA und Passwort-vergessen) und leiten nach erfolgreichem Login ohne Umweg ins Portal durch. Im Superadmin-Portal gibt es jetzt einen **Abmelden**-Button.

### Security

- **JWT-Revocation (Sitzungsentzug).** Tokens tragen eine `token_version`, die gegen den DB-Stand geprüft wird. Bei Passwortänderung, Passwort-Reset (Self & Admin) und MFA-Reset wird die Version erhöht — alle bestehenden Tokens der betroffenen Person werden dadurch ungültig. Die Selbstbedienungs-Passwortänderung erhält automatisch ein frisches Token, bleibt also eingeloggt.
- **MFA-Secret verschlüsselt at-rest.** TOTP-Secrets werden mit Fernet verschlüsselt gespeichert (Schlüssel aus `MFA_ENCRYPTION_KEY` oder aus `JWT_SECRET` abgeleitet). Bestehende Klartext-Secrets bleiben lesbar und werden bei der nächsten MFA-Einrichtung verschlüsselt.
- **Fail-Closed bei unsicherem `JWT_SECRET`.** Im Produktionsmodus (`APP_ENV=production`, Default) verweigert das Backend den Start, wenn `JWT_SECRET` leer, der Platzhalter-Default oder kürzer als 32 Zeichen ist. Für lokale Entwicklung mit `APP_ENV=development` deaktivierbar. Von den Installern generierte Secrets (`openssl rand -hex 32`) erfüllen die Anforderung bereits.
- **CORS-Lockdown in Produktion.** Statt `*` fällt CORS in Produktion auf die eigene App-Origin (`APP_BASE_URL`) zurück; eine explizite Allowlist ist über `CORS_ORIGINS` setzbar. `*` nur in Entwicklung bzw. bei expliziter Konfiguration (mit Warnung).

### Migration

Bestehende Installationen mit alter, kaputter Updater-Version können sich nicht selbst auf die fixe Version aktualisieren (der kaputte Code ist der Code, der das Update macht). Einmalig zur Recovery auf dem Host ausführen:

```bash
curl -fsSL https://convoyplan.de/install.sh | bash
```

Das ruft den Update-Modus auf: räumt verwaiste Updater-Container auf, zieht alle Images (inkl. Updater), recreatet den Stack mit der neuen Compose-Datei und installiert den systemd-Watchdog. Danach läuft alles automatisch.

---

## [0.8.5] – 2026-05-28

### Added

- **Multi-Tenancy / Org-System** – vollständige Mandantenfähigkeit: jede Organisation erhält einen kurzen HiOrg-Code (4–8 Zeichen) als URL-Slug (`/[org-code]/`); Org-Guard-Layout schützt alle org-spezifischen Routen; org-spezifische Login-Seite mit eigenem Branding; `orgStore` mit persistentem Slug und org-bewusstem API-Client.
- **Superadmin: Org anlegen** – Superadmins können direkt im Admin-Panel neue Organisationen erstellen und Benutzer Organisationen zuweisen; Org-Zuordnung im Benutzer-Bearbeiten-Modal.
- **Org-Admin-Panel** – neuer Bereich `/[org-code]/admin/` mit Mitglieder-Tab (Rollen verwalten, Mitglieder einladen) und Export-Tab in der Hauptnavigation.
- **MFA (TOTP)** – Zwei-Faktor-Authentifizierung per TOTP (z. B. Google Authenticator); Einrichtung und Verwaltung im Org-Admin-Panel; SSE-Reconnect mit exponentialem Backoff.
- **SMTP-Service & Passwort per E-Mail** – integrierter SMTP-Dienst; Passwörter können direkt per E-Mail an Benutzer versandt werden; separate Schaltflächen „Passwort generieren" und „E-Mail senden" pro Benutzer im Admin-Panel.
- **GitHub-Token im Superadmin-Panel** – `GITHUB_TOKEN` für authentifizierten Update-Fetch direkt in der Admin-UI konfigurierbar, kein Neustart erforderlich.
- **Live-Update-Log-Terminal** – Echtzeit-Ausgabe des Updater-Prozesses im Browser via SSE; sofortiges Feedback nach Update-Trigger; SSE-Endpoint mit Caddy `flush_interval -1` für verlustfreies Streaming.
- **GIT_SHA im Backend** – der aktuell installierte Commit-SHA wird beim Build eingebettet und in der Updater-Statusanzeige angezeigt.

### Changed

- Plan-Routen und Admin-Routen vollständig unter den Org-Scope verschoben (`/[org-code]/plan/…`, `/[org-code]/admin/`); alte Pfade `/plan` und `/admin` leiten automatisch um.
- Startseite (`/`) ist jetzt öffentlich zugänglich; zeigt einen Org-Code-Hinweis für bestehende Benutzer.
- Setup-Wizard Schritt „Erste Organisation" legt slug-basierte Org beim Erststart an.
- Fahrzeug-Datenbankmodell direkt über `org_id`-Spalte an Org gebunden statt über Benutzer-Join (schnellere Queries, korrekte Isolation).
- Org-Login-Seite und Org-Code-Startseite verwenden das jeweilige Org-Branding.

### Fixed

- **Updater – `STACK_FILE_PATH` nie in `.env` geschrieben** – der Updater konnte den Stack nicht neu starten, weil die Variable fehlte; wird jetzt beim Start via Docker-Labels exportiert und korrekt in die Umgebung übergeben.
- **Updater – Self-Healing** – der Updater erkennt fehlgeschlagene Starts und fährt den Stack kontrolliert neu hoch; Installer unterstützt jetzt auch Update-Mode für bestehende Installs.
- **install.ps1** – falsche Image-Namen und fehlende Updater-Umgebungsvariablen korrigiert; Updater-Image in Release-Workflow und CI-Build-Check aufgenommen.
- **SSE-Streaming hinter Caddy** – `flush_interval -1` am Update-Log-Endpoint gesetzt; Terminal gibt innerhalb von 10 Sekunden nach Trigger erstes Feedback.
- **Org-Isolation bei Fahrzeugen** – Cross-Org-Vehicle-Assignment durch Rollen-Enum-Validierung verhindert; Single-Query-Isolation wiederhergestellt.
- **Superadmin-Panel** – `/admin` nach Multi-Tenancy-Merge wieder erreichbar; Login-Redirect-Logik korrigiert.
- **SSR-Guards** – `orgStore` localStorage-Methoden mit SSR-Guards abgesichert.
- Migration 0013 mit Guards gegen Teilausführung und korrigierter Revision-ID.
- Tabellenlayout im Admin-Panel nach Spaltenänderungen korrigiert.
- Doppelter Tagline auf der Login-Seite entfernt.

---

## [0.5.3] – 2026-05-26

### Fixed

- **Lizenzvalidierung schlug immer fehl** – der Lizenzmanager kodiert das Ablaufdatum als `"exp"` (JWT-Konvention); das Backend las nur `"expires"` → leerer String → Lizenz galt immer als abgelaufen. Beide Feldnamen werden jetzt akzeptiert; Fallback auf Unix-Timestamp (integer) ergänzt.

---

## [0.5.2] – 2026-05-26

### Fixed

- **Leitstellen konnten nicht geladen werden** – `GET /api/leitstellen` (ohne Trailing Slash) löste einen FastAPI-307-Redirect aus; hinter Caddy enthielt der `Location`-Header `http://` statt `https://`, was der Browser als Mixed Content blockierte. Frontend-API-Calls auf `/api/leitstellen/` und `/api/leitstellen/` (POST) korrigiert.

---

## [0.5.1] – 2026-05-24

### Added

- **Demo-Modus** – ohne gültigen Lizenzschlüssel startet die App im Demo-Modus: Lesezugriffe (GET) sind uneingeschränkt möglich, schreibende Operationen (POST/PUT/PATCH/DELETE) werden mit HTTP 402 abgewiesen.
- **Lizenzaktivierung über Admin-UI** – neuer Abschnitt im Admin-Tab „System": zeigt die Instanz-UUID (mit Kopieren-Button) und ein Eingabefeld für den Lizenzschlüssel; nach erfolgreicher Aktivierung wird der Middleware-Cache ohne Serverneustart zurückgesetzt.
- **Lizenzschlüssel-Persistenz in DB** – der eingegebene Schlüssel wird in `system_settings` (`license.key`) gespeichert und überlebt Neustarts; Auflösung in der Reihenfolge: Env-Variable `LICENSE_KEY` → DB-Eintrag.
- **`POST /api/license/activate`** – neuer Superadmin-Endpoint: validiert, speichert und setzt den Middleware-Cache atomar.
- **`GET /api/license/status`** – gibt jetzt zusätzlich `demo_mode` und `key_source` zurück.

### Added (continued)

- **Installer-Scripts** – interaktive One-liner-Installatoren für Linux (`install.sh`) und Windows (`install.ps1`); prüfen Voraussetzungen, fragen Domain/E-Mail/Datenbankpasswort/OSM-Region, generieren `JWT_SECRET` automatisch und starten den Stack.
- **Lizenzmodell (AGPL-3.0 + Dual-Lizenz)** – Demo-Modus und eine Produktivinstallation dauerhaft kostenlos; `COMMERCIAL_LICENSE.md` und `CLA.md` dokumentieren kommerzielle Optionen und Contributor-Bedingungen.
- **CLAUDE.md** – Cross-Repo-Sync-Anweisungen für Installer-Scripts zwischen App- und Website-Repo.

### Fixed

- Backend- und Frontend-Versionsstring auf `0.5.0` korrigiert (war irrtümlich auf `0.4.0` bzw. `0.0.1` geblieben).
- CI-Lizenzschlüssel-Abhängigkeit entkoppelt: `conftest.py` setzt den Middleware-Cache vor Testbeginn, damit Tests nach Keypair-Rotation nicht fehlschlagen.

---

## [0.5.0] – 2026-05-18

### Added

- **Organisations-Rollenmodell** – feingranulare Zugriffskontrolle auf Konvoi- und Fahrzeugendpoints (`get_convoy_access`, `get_vehicle_access`). Lesen ab Beobachter-Rolle, Schreiben ab Fahrer- bzw. Planer-Rolle; WebSocket-Handler prüft Konvoi-Zugehörigkeit und Fahrer-Rolle für Positionsschreibzugriff.
- **GPX/GeoJSON-Import** – Parser-Service für GPX-Tracks und GeoJSON-FeatureCollections; REST-Endpunkte `POST /api/convoys/{id}/import/gpx` und `.../geojson`; Import-UI im Export-Tab der Planungsseite mit Datei-Upload und Reset.
- **Leitstellen** – vollständiges CRUD-Datenmodell (`Leitstelle`, GeoJSON/KML-Grenzimport); Admin-Tab mit Polygon-Zeichnung direkt auf der Karte; automatische Berechnung von Kanalwechseln beim Routingdurchlauf; Anzeige im Zeitplan-Tab, Marschbefehl-Modal und PDF-Export.
- **Branding-System** – CSS Custom Properties für alle Markenfarben; Branding-API (`GET/PUT /api/admin/branding`) mit Logo-Upload und persistentem `BrandingConfig`-JSON; Branding-Tab im Admin-Panel mit Live-Vorschau; Branding-Schritt (Schritt 3) im Setup-Wizard.
- **Design-Token-System und Dark/Light-Theme** – vollständiges Token-Set (Farben, Typografie, Abstände, Radien, Schatten) mit CSS-Variablen; `ThemeStore` mit `localStorage`-Persistenz und SSR-Guard; Theme-Toggle in der Seitenleiste; Token-Migration für Plan-, Admin-, Tracking-, Login- und Share-Seiten.
- **Auto-Updater** – separater Docker-Container `updater` mit Git-Poll-Schleife (5-Minuten-Intervall); authentifizierter Fetch via `GITHUB_TOKEN`; `git reset --hard` für saubere Deploys; schreibt `status.json` auf gemeinsames Volume; reagiert auf manuelles Trigger-Flag.
- **Update-Status-Admin-UI** – neuer Tab "System" im Admin-Panel zeigt letzten Check-Zeitstempel, aktuellen und verfügbaren Commit-SHA sowie Update-Status; Schaltfläche zum manuellen Auslösen eines Updates via `POST /api/admin/trigger-update`.
- **Konvoi-Einstellungen bearbeiten** – bestehende Konvois können nach der Erstellung vollständig editiert werden (Name, Beschreibung, Start-/Endzeit, Geschwindigkeitsprofile).

### Changed

- Fahrzeugliste zeigt alle Org-Mitglieder (nicht nur Owner); Lese- und Schreibzugriff durch Rollen-Guards gesteuert.
- Seitenleiste der Planungsseite komplett auf Design-Tokens umgestellt; theme-bewusste Hintergrundfarbe.
- Tracking-Ansicht auto-zoomt beim Laden auf die berechnete Route.
- `docker-compose.yml`: `updater`-Service mit `update_status`-Volume; `GITHUB_TOKEN` wird an Backend weitergegeben.
- Backend-Version auf `0.5.0` erhöht.

### Fixed

- Backend-Bind-Mount entfernt; Code läuft im Produktionsbetrieb ausschließlich aus dem gebauten Image.
- `toggleTheme` mit SSR-Guard für `localStorage`-Zugriff abgesichert.
- Kanalwechsel-Geometrie-Binding und MultiPolygon-Handling korrigiert.
- Branding-Response-Typ korrekt gecastet.
- `mapMode` in MapView-Click-Handler via `get()` für Svelte-5-Kompatibilität gelesen.
- CSS-Variablen beim Tab-Wechsel wiederhergestellt; Branding-Formular nach Speichern synchronisiert.
- Expliziten Compose-Projektnamen gesetzt, um Workspace/marschplan-Namenskonflikt zu vermeiden.
- `git safe.directory` für gemounteten Workspace im Updater-Container gesetzt.
- Updater-Skript gegen Self-Kill bei laufendem Compose-Neustart abgesichert.

---

## [0.4.0] – 2026-05-07

### Added

- **First-run Setup Wizard** – browser-based wizard at `/setup` creates the superadmin account, configures the server domain and SSL mode (Let's Encrypt, custom certificate, or internal self-signed) in three steps. Setup is only accessible before any superadmin exists; the app redirects automatically on first start.
- **Caddy reverse proxy** – Caddy 2 replaces plain HTTP serving. Handles TLS termination, automatic Let's Encrypt certificates, and WebSocket proxying. Admin API at `:2019` enables live config reload without container restarts.
- **SSL certificate upload** – custom PEM certificates can be uploaded directly in the setup wizard via file picker; stored on a named Docker volume shared with Caddy.
- **Live Caddy reload** – `POST /api/setup` writes the Caddyfile and reloads Caddy via its admin API immediately, no container restart required. Config persists across restarts via the shared volume.
- **Admin API** – `GET/PATCH /api/admin/users` for superadmin user management including activation, deactivation, and role changes.
- **Self-demotion guard** – superadmins cannot remove their own superadmin status or deactivate themselves.
- **Setup atomicity** – PostgreSQL advisory lock prevents concurrent setup requests from creating duplicate superadmins.
- **Three-tier RBAC** – superadmin / org-admin / user roles with consistent `_get_org_admin` helper used across all organisation endpoints.
- **`system_settings` table** – migration `0008_settings` stores domain, TLS mode, and ACME email from the setup wizard.
- **`stack.yml`** – production Compose file with all services including Caddy and shared certificate volume.
- **`.env.example`** – complete reference for all production environment variables.

### Changed

- Superadmin account is now created via the setup wizard instead of environment variables (`SUPERADMIN_EMAIL` / `SUPERADMIN_PASSWORD` removed).
- WebSocket URL in tracking store uses `window.location.host` instead of hardcoded `:8000`, routing correctly through Caddy in production.
- `docker-compose.yml`: `cert_uploads` named volume replaces `${CERT_DIR}` bind-mount for Caddy; `caddy` service added with environment-variable-based Caddyfile generation as fallback on first start.
- Layout redirect sequences setup-status check before auth redirect, eliminating flash of `/login` on fresh installs.
- Backend version bumped to `0.4.0`.

### Fixed

- Organisation invite form initialisation: `orgInviteForm` initialised in `toggleOrgExpand` instead of inline assignment-as-expression in `bind:value`.
- Invite error cleared on successful invite submission.
- `organizations.py` `invite_member` now uses `_get_org_admin` for consistent owner-level check.
- `key.pem` written with `chmod 0o600` for correct file permissions.
- Caddy `adapt` response correctly unwraps `{"result": ..., "warnings": [...]}` envelope before posting to `/load`.
- `SystemSetting.value` uses `server_default=""` (not `default=""`) for correct DB-level default.

---

## [0.3.0] – 2026-05-06

### Added

- **Dashboard overlays** – weather widget, Overpass road-closure overlay, and status bar shown directly on the planning map.
- **Responsive layout** – mobile-first sidebar and map layout with collapsible panels.
- **Routing improvements** – via-point reordering via drag-and-drop, route recalculation on waypoint changes.
- **Waypoint management** – full CRUD for waypoints including stop type, dwell time, and notes; reorderable list.

### Changed

- Convoy planning page reorganised into a tabbed sidebar layout.

---

## [0.2.0] – 2026-05-05

### Added

- **Convoy wizard** – step-by-step wizard for creating a new convoy: name, vehicles, start/end points, waypoints, speed settings.
- **Rebrand to MarschPlan / ConvoyPlan** – updated branding, logo, and colour scheme across frontend and documentation.
- **Sub-convoy support** – convoys can have a parent convoy for multi-echelon march planning.
- **Share tokens** – read-only public link for convoy routes without login.

---

## [0.1.0] – initial

### Added

- FastAPI backend with SQLAlchemy async + Alembic migrations (PostgreSQL 15 + PostGIS).
- SvelteKit frontend with Svelte 5 runes (`$state`, `$effect`, `$derived`).
- JWT authentication (register, login, token refresh).
- Vehicle CRUD with callsign, plate, dimensions, weight, fuel type.
- Convoy CRUD with vehicle assignment.
- GraphHopper routing engine (self-hosted, OSM-based).
- Waypoint types: start, stop, checkpoint, fuel stop.
- Automatic schedule calculation (departure/arrival times, speed-dependent).
- Route export: GPX, JSON, PDF (march order).
- Live tracking via WebSocket + browser Geolocation API.
- Vehicle status: planned, en route, arrived, delayed.
- GeoJSON Lage layers (upload, display, manage).
- Weather integration (Open-Meteo, no API key required).
- Overpass API integration for road closures and construction.
- Organisation / tenancy model with role-based membership.
- PWA manifest + Workbox service worker for offline tile caching.
- Capacitor configuration for Android/iOS native wrapper.
- Docker Compose setup with GraphHopper OSM pre-download.

[Unreleased]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.38...HEAD
[2026.12.38]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.37...v2026.12.38
[2026.12.37]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.36...v2026.12.37
[2026.12.36]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.35...v2026.12.36
[2026.12.35]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.34...v2026.12.35
[2026.12.34]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.33...v2026.12.34
[2026.12.33]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.32...v2026.12.33
[2026.12.32]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.31...v2026.12.32
[2026.12.31]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.30...v2026.12.31
[2026.12.30]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.29...v2026.12.30
[2026.12.29]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.28...v2026.12.29
[2026.12.28]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.27...v2026.12.28
[2026.12.27]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.26...v2026.12.27
[2026.12.26]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.25...v2026.12.26
[2026.12.25]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.24...v2026.12.25
[2026.12.24]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.23...v2026.12.24
[2026.12.23]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.22...v2026.12.23
[2026.12.22]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.21...v2026.12.22
[2026.12.21]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.20...v2026.12.21
[2026.12.20]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.19...v2026.12.20
[2026.12.19]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.18...v2026.12.19
[2026.12.18]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.17...v2026.12.18
[2026.12.17]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.16...v2026.12.17
[2026.12.16]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.15...v2026.12.16
[2026.12.15]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.14...v2026.12.15
[2026.12.14]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.13...v2026.12.14
[2026.12.13]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.12...v2026.12.13
[2026.12.12]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.11...v2026.12.12
[2026.12.11]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.10...v2026.12.11
[2026.12.10]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.9...v2026.12.10
[2026.12.9]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.8...v2026.12.9
[2026.12.8]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.7...v2026.12.8
[2026.12.7]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.6...v2026.12.7
[2026.12.6]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.5...v2026.12.6
[2026.12.5]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.4...v2026.12.5
[2026.12.4]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.3...v2026.12.4
[2026.12.3]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.1...v2026.12.3
[2026.12.2]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.1...v2026.12.2
[2026.12.1]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.12.0...v2026.12.1
[2026.12.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.11.5...v2026.12.0
[2026.11.5]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.11.4...v2026.11.5
[2026.11.4]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.11.1...v2026.11.4
[2026.11.1]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.11.0...v2026.11.1
[2026.11.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.10.0...v2026.11.0
[2026.10.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.9.0...v2026.10.0
[2026.9.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.8.0...v2026.9.0
[2026.8.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.7.3...v2026.8.0
[2026.7.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.6.2...v2026.7.0
[2026.6.2]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.6.1...v2026.6.2
[2026.6.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.5.2...v2026.6.0
[2026.5.2]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.5.1...v2026.5.2
[2026.5.1]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.5.0...v2026.5.1
[2026.5.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.4.1...v2026.5.0
[2026.4.1]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.4.0...v2026.4.1
[2026.4.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.3.0...v2026.4.0
[2026.3.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v2026.2.2...v2026.3.0
[2026.1.1 – 2026.2.2]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v1.0.0...v2026.2.2
[1.0.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.8.5...v1.0.0
[0.8.5]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.5.3...v0.8.5
[0.5.3]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.5.2...v0.5.3
[0.5.2]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.5.1...v0.5.2
[0.5.1]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/RettTechSolutions/ConvoyPlan/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/RettTechSolutions/ConvoyPlan/releases/tag/v0.1.0
