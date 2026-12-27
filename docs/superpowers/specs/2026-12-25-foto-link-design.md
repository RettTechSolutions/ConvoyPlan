# Foto-Link: Fotos von unterwegs direkt im Browser hochladen

Vorgänger: `2026-10-13-fotos-auf-der-aktionsseite.md` (Regeln für Beiträge),
`2026-12-10-presse-link-und-whatsapp-design.md` (Presse-Link, gemeinsames
Anlegen). Punkte mit *(Entscheidung von Claude)* waren nicht Teil der
Abstimmung und sind beim Lesen zu prüfen.

## Wozu

Fahrer sollen Fotos zur Aktionsseite beisteuern, ohne Telegram und ohne sonst
etwas einzurichten. WhatsApp gibt es als zweiten Weg, er verlangt von der
Organisation aber ein Meta-Konto, eine Business-Nummer und Token, und die
Bilder laufen über Meta. Der Foto-Link braucht nur einen Browser und die
eigene Instanz. (Ausnahme seit dem 26. Dezember, je Seite zuschaltbar: Die
Presse sieht wartende Fotos auch in Telegram, siehe
`2026-12-26-private-presse-karte-design.md`.)

## Ziele

- Der Fahrer scannt einen QR-Code, wählt Fotos und schickt sie ab. Keine App,
  kein Konto, keine Telefonnummer.
- Der Org-Admin erzeugt den Link je Konvoi mit einem Klick und druckt ihn aus.
- Die Fotos durchlaufen dieselbe Verarbeitung wie die aus Telegram und
  WhatsApp: neu kodiert, Freigabe, Verzögerung, Platzierung.
- Ein Foto geht bei schlechtem Netz nicht verloren, solange die Seite offen ist.

## Nicht-Ziele

- Kein Ersatz: Telegram und WhatsApp laufen unverändert weiter.
- **Keine Beiträge aus Begleit-App oder Fahrer-Link.** Die Trennung von Einsatz
  und Öffentlichkeit (entschieden am 14. Oktober) bleibt. Der Foto-Link ist
  eine eigene Seite, zu der von dort kein Weg führt.
- Keine Videos in der ersten Stufe (inzwischen umgesetzt, siehe „Zweite Stufe“) und keine
  Link-Beiträge.
- Kein Senden im Hintergrund. Wer die Seite schließt, bricht Ausstehendes ab.
- Kein Zugriff auf schon gesendete Fotos über den Link. Zurückziehen ist Sache
  der Presse.
- Keine Änderung am EventTracker. Die Herkunft eines Beitrags geht nicht hinaus.

## Anti-Ziele

- **Ein Foto erscheint früher oder genauer verortet** als die Karte daneben.
- **Ein Foto wird mit freigegeben, das die Presse nicht gesehen hat.**
- **Der Link verrät etwas**: interne Konvoinamen, Positionen, andere Beiträge.
- **Das Token steht in einem Zugriffsprotokoll.**
- **Der Fahrer glaubt, ein Foto sei angekommen, und es ist nicht da.**

## Ansätze

**A) Eigene Seite mit eigenem Link je Konvoi (gewählt).** Eigene Tabelle, eigene
Routen, gemeinsames Anlegen über `services/aktionsseite_beitrag.py`. Ein Link
lässt sich sperren, ohne etwas anderes zu treffen, und kann nur hochladen.

**B) Knopf im Fahrer-Link.** Kein zweiter QR-Code. Verworfen: vermischt Einsatz
und Öffentlichkeit, und ein weitergegebener Foto-Link gäbe zugleich das Tracking
preis.

**C) Upload beim EventTracker.** Verworfen: Er ist absichtlich harmlos und holt
nur ab. Er müsste unfreigegebene Bilder halten und an ConvoyPlan zurückgeben.

## Ablauf

### Org-Admin

*Aktionsseiten → Fotos von unterwegs*, je Konvoi **Foto-Link**:

- **Anlegen** mit optionalem Namen („Fahrzeug 3“, sonst „Foto-Link“). Ein Link
  reicht für alle Fahrer. Mehrere sind erlaubt, damit sich einer sperren lässt.
- Der Link erscheint **einmal**, mit QR-Code, *Kopieren* und *Drucken*. Der
  Ausdruck nennt den öffentlichen Konvoinamen und eine Zeile Anleitung.
  Verloren heißt: neuen anlegen, alten sperren.
- Liste mit Name, Ablauf, Zahl der Beiträge und *Sperren*.

### Fahrer

```
┌──────────────────────────────────┐
│ Grenzkonvoi 2026                 │
│ Konvoi Albanien                  │
│                                  │
│ [ 📷  Foto aufnehmen ]           │
│ [ 🖼   Aus Galerie wählen ]      │
│                                  │
│ [Bild ✕] [Bild ✕] [Bild ✕]       │
│ Text (optional) ________________ │
│ Name (optional) ________________ │
│ [ 3 Fotos abschicken ]           │
│                                  │
│ Die Pressestelle prüft jedes     │
│ Foto. Öffentlich wird es         │
│ frühestens nach 2 Stunden.       │
│ Schick nur, was alle sehen       │
│ dürfen.                          │
└──────────────────────────────────┘
```

Zustände nach dem Abschicken:

| Zustand | Anzeige |
|---|---|
| lädt | „Wird gesendet … Seite offen lassen“ |
| kein Netz | „Kein Netz. Ich versuche es weiter, Seite offen lassen.“ und *Jetzt versuchen* |
| angekommen | „3 Fotos angekommen, liegen bei der Presse“ und *Weitere schicken* |
| abgelehnt | Grund im Klartext, die Auswahl bleibt stehen |

- „Angekommen“ erscheint erst nach der Bestätigung des Servers.
- Beim Schließen mit Ausstehendem warnt der Browser (`beforeunload`; auf iOS
  nicht verlässlich, deshalb steht der Hinweis auch auf der Seite).
- Bis 30 Fotos auf einmal. Die Seite **teilt sie nach Aufnahmezeit** in Beiträge:
  ein neuer beginnt nach mehr als 15 Minuten Abstand oder nach 10 Bildern
  (`BILDER_JE_BEITRAG`). Sonst lägen die Fotos eines ganzen Tages an einer
  Stelle. Jede Gruppe hat ihr eigenes Textfeld und geht als eigene Anfrage. Ihren
  Ort bestimmt das erste Foto mit GPS, sonst das erste mit Aufnahmezeit.
  *(Entscheidung von Claude.)*
- Das Namensfeld gibt es nur, wenn die Seite Absender zeigt (`show_sender`).

## Regeln

### Link

- **Token**: `secrets.token_urlsafe(32)`, gespeichert nur als SHA-256.
- **Im Fragment, nicht im Pfad**: `https://<instanz>/foto#<token>`. Browser
  senden das Fragment nicht mit, es landet daher in keinem Protokoll von Proxy
  oder CDN. Die API bekommt es als `Authorization: Bearer`. Die Schwärzung, die
  der Presse-Link braucht, entfällt. *(Entscheidung von Claude.)*
- **Wirksam** bei jedem Aufruf nur, solange er nicht gesperrt und nicht
  abgelaufen ist, das Modul Aktionsseiten frei ist und der Konvoi an der Seite
  hängt. Unbekannt, gesperrt und abgelaufen ergeben dieselbe 404.
- **Ablauf**: `valid_until` der Seite, ohne Angabe 90 Tage. Wird die Seite
  verlängert, gilt der alte Ablauf weiter, und es braucht einen neuen Link.
  *(Entscheidung von Claude: Ein ausgedruckter Code soll nicht still
  weiterleben.)*
- **Seite nicht aktiv** (`ist_aktiv`): Der Link öffnet, nimmt aber nichts an und
  sagt es.
- **Konvoi noch in Planung**: ebenso, mit „Fotos gehen ab der Abfahrt“. Ohne
  Verlauf hätte das Foto keinen Platz auf der Karte und erschiene nie.
  *(Entscheidung von Claude.)*

### Ort und Zeit: wohin ein Foto gelegt wird

*Vorgabe des Auftraggebers: immer nach Aufnahmezeit oder GPS-Position, wenn
verfügbar, an die Route.* Alles läuft auf **einen Zeitpunkt der gefahrenen
Strecke** hinaus (`taken_at`), denn daraus bestimmt `beitrag_position` schon
heute den Ort. In dieser Reihenfolge:

1. **GPS im Foto**: der nächste Punkt des Positionsverlaufs, höchstens 2 km
   entfernt. Dessen Zeit wird `taken_at`. Fuhr der Konvoi dort mehrmals vorbei,
   entscheidet die Aufnahmezeit, ohne sie die letzte Vorbeifahrt.
2. **Aufnahmezeit**, wenn der Verlauf im Abstand von `BEITRAG_NAEHE` (15 min)
   einen Punkt hat.
3. **Eingang am Server**, wenn beides fehlt oder nicht passt.

- **Gelesen wird im Browser vor dem Verkleinern**, denn danach sind die
  Metadaten weg: `GPSLatitude`/`GPSLongitude` und `DateTimeOriginal` mit
  `OffsetTimeOriginal`, ohne Angabe in der Zeitzone des Telefons. Bei „Foto
  aufnehmen“ gilt ohne EXIF der Moment der Aufnahme.
- Der Browser schickt das **Alter** des Fotos beim Senden, keine Uhrzeit. Eine
  falsch gestellte Telefonuhr hebt sich so auf, und ein Funkloch verschiebt
  nichts.
- **GPS wählt nur die Stelle auf der Strecke.** Die Koordinate wird weder
  gespeichert noch geloggt noch ausgeliefert. Am Halt liegt das Foto wie jedes
  andere auf dessen Parkplatz.
- Fotos von **vor der Abfahrt** (`aktiv_seit`), aus der Zukunft oder älter als
  der Verlauf (14 Tage) werden mit Begründung abgelehnt. Das Foto vom Hof soll
  nicht mitten auf der Strecke liegen.
- **Presse und Admin sehen, woher der Ort kommt**: „Ort aus GPS“, „aus
  Aufnahmezeit“ oder „aus Sendezeit, bitte prüfen“.

**Der Fahrer sieht und ändert, was erkannt wurde.** *Vorgabe des Auftraggebers
vom 26. Dezember.* Jede Gruppe zeigt nach dem Laden zwei Zeilen:

```
🕐 26.12., 14:50 Uhr · aus dem Foto            [Ändern]
📍 Ort im Foto gefunden                 [Karte ansehen]
```

Fehlt der Ort, heißt der Knopf „Ort wählen“.

| Lage | Uhrzeit | Ort |
|---|---|---|
| im Foto | „… Uhr · aus dem Foto“ | „Ort im Foto gefunden“ |
| gerade aufgenommen | „… Uhr · gerade aufgenommen“ | wie „fehlt“ |
| von Hand | „… Uhr · von dir gesetzt“ | „Ort von dir gesetzt“ |
| fehlt | „Uhrzeit fehlt. Es gilt der Moment des Abschickens.“ | „Kein Ort im Foto. Wir nehmen die Stelle, an der der Konvoi zu dieser Zeit war.“ |

- **Uhrzeit** ist ein `datetime-local`, höchstens jetzt, mindestens vor 14 Tagen.
- *Karte überholt am 27. Dezember: Nadel statt Antippen, und die Karte zeigt die echte
  Strecke. Siehe `2026-12-27-foto-ort-karte-design.md`.*
- **Ort** wird auf einer Karte angetippt. Sie öffnet sich erst auf Knopfdruck und
  zeigt den Ort aus dem Foto oder, auf Wunsch, den eigenen Standort. Kacheln
  kommen wie überall über `/api/tiles` von der eigenen Instanz.
- **Die Karte zeigt weder Route noch Konvoi**, und der Server sagt dem Fahrer
  nicht, ob der gewählte Ort an der Strecke liegt. Sonst könnte jeder mit dem Link
  abfragen, wo der Konvoi gerade ist. Die Seite sagt deshalb nur, was sie aus
  dem Foto gelesen hat und was gesetzt wurde. *(Entscheidung von Claude.)*
- Beides lässt sich zurücksetzen auf das, was im Foto steht.
- Von Hand geht vor EXIF, sonst gelten dieselben Regeln (2 km, 15 min). Die
  Presse sieht dann „Ort von Hand gesetzt“ (`ort_quelle` `hand`).

**Der Schutz hängt nicht an diesen Angaben.** Sie kommen vom Telefon und können
falsch sein. Ein Foto vom jetzigen Halt mit falscher Zeit erschiene sonst sofort
nach der Freigabe. Deshalb muss für den Foto-Link `beitrag_sichtbar` **zweimal**
gelten: für `taken_at` und für den Eingang (`created_at`). Kein Foto erscheint
damit früher als nach der bisherigen Regel.

Der Preis: Wer abends am Halt die Fotos des Tages hochlädt, sieht sie an den
richtigen Stellen, aber erst, wenn der Konvoi weitergefahren und die Verzögerung
vorbei ist. *(Entscheidung von Claude.)*

**Telegram und WhatsApp bleiben bei der Sendezeit.** Als Foto verschickte Bilder
kommen dort ohne EXIF an, es gibt also nichts auszulesen.

### Hochladen

- **Im Browser verkleinert** auf 1600 px lange Kante als JPEG. Das spart
  Datenvolumen. Von den Metadaten gehen nur Alter und GPS mit, als eigene Felder
  und nur an die eigene Instanz. Kann
  der Browser ein Bild nicht lesen (etwa HEIC auf manchen Geräten), sagt er das
  je Bild, die übrigen gehen.
- **Der Server verlässt sich darauf nicht**: Jedes Bild läuft durch
  `aktionsseite_bild.verarbeiten`, in einem Thread und höchstens zwei zugleich.
- **Ein Beitrag ist eine Anfrage** (`multipart/form-data`), ganz oder gar nicht.
  So kann nach der Freigabe kein Bild mehr dazukommen. Verkleinert sind zehn
  Fotos grob 5 MB (Schätzung, nicht gemessen).
- **Wiederholbar**: Der Browser vergibt je Beitrag eine Kennung (UUID, Kopf
  `X-Foto-Upload`). Kommt
  dieselbe noch einmal, weil die Antwort verloren ging, antwortet der Server wie
  beim ersten Mal und legt nichts an.
- **Wiederholt wird** bei Netzfehler, 429 und 5xx, nach 5, 15, 30 und dann alle
  60 s, sofort bei `online`. Andere 4xx sind endgültig.

### Grenzen

- Höchstens 10 Bilder und 30 MB je Anfrage, geprüft beim Lesen und nicht nur am
  `Content-Length`. Je Bild gelten die Grenzen aus `aktionsseite_bild`.
- `BILDER_JE_TAG` (300) je Konvoi für diesen Kanal, in zwei Töpfen: Bekannte
  Geräte zählen nur Bilder bekannter Geräte, neue Geräte alle Bilder des Kanals.
  Höchstens also 600 am Tag, und ein Störer sperrt keinen Fahrer aus. Telegram und
  WhatsApp nimmt ein missbrauchter Link nichts weg.
- 30 Beiträge je Link und Gerät in 10 Minuten, dazu 300 je Link und Adresse. Die
  Adresse allein taugt nicht: Hinter einem Tunnel haben alle Fahrer dieselbe.
- Falsche, gesperrte und abgelaufene Token bekommen immer dieselbe 404, ohne
  Drossel. Bei 256 Bit lohnt Raten nicht, und eine 429 ließe die Seite weiter
  versuchen, statt „Dieser Link gilt nicht mehr“ zu sagen.
- Offene Sendungen: 40 je Prozess, 20 je Link. Eine Sendung darf 10 Minuten dauern
  und 60 Sekunden ohne Bytes bleiben, dann kommt 408, und der Browser versucht es
  erneut. Er selbst bricht einen Versuch erst nach 11 Minuten ab, damit er keinen
  beendet, der noch gelingen könnte.
- Antworten mit `no-store` und `noindex`, keine fremden Ressourcen.

### Schutz vor Missbrauch

Angenommen wird der ungünstige Fall: Der QR-Code wurde abfotografiert, und
Fremde haben den Link. **Hinaus kommt auch dann nichts ohne Freigabe.** Zu
schützen sind die Presse vor Flut und Zumutung und die Fahrer davor, dass ein
Störer ihren Link lahmlegt. *(Die Maßnahmen sind Entscheidungen von Claude.)*

- **Jedes Gerät bekommt eine Kennung**: beim ersten Besuch im
  Browser zufällig erzeugt, im `localStorage`, in der Datenbank nur als SHA-256.
  (Nicht vom Server: Ginge dessen erste Antwort verloren, zählte die Wiederholung
  als zweites Gerät.) Sie
  sagt nichts über Person oder Telefon.
- **Neue Geräte haben wenig Spielraum.** Bis zur ersten Freigabe dürfen
  höchstens **2 Beiträge** eines Geräts warten, danach gelten die normalen
  Grenzen. Der Fahrer liest: „Deine ersten Fotos liegen bei der Presse. Sobald
  eins freigegeben ist, kannst du mehr schicken.“
- **Deckel je Link**: Höchstens **20 wartende Beiträge neuer Geräte**. Darüber
  nimmt der Link von neuen Geräten nichts mehr an, bis die Presse aufgeräumt
  hat. Das hilft auch gegen jemanden, der seine Kennung ständig löscht. Schon
  freigegebene Geräte senden weiter. Admin und Presse sehen einen Hinweis.
- **Gerät sperren**, in Presse- und Admin-Ansicht am Beitrag: lehnt alles
  Wartende dieses Geräts ab und nimmt nichts mehr an. Die übrigen Fahrer merken
  nichts. Das Gerät bekommt eine ehrliche Absage, keine vorgetäuschte Annahme.
  Entsperren kann der Org-Admin.
- **Link ersetzen**, für den Org-Admin: sperrt den alten Link, lehnt auf Wunsch
  alles Wartende neuer Geräte ab und zeigt den neuen QR-Code.
- **Bilder neuer Geräte sind verdeckt**, bis die Presse sie antippt, mit dem
  Abzeichen „neues Gerät“. Niemand soll unvorbereitet ein Schockbild sehen.
- **Kein automatisches Freigeben**, auch nicht für bekannte Geräte.

Was das nicht leistet: Wer den Link hat, kann den Deckel für neue Geräte füllen,
bis der Link ersetzt ist. Und zur Strafverfolgung taugt die Kennung nicht, denn
Adressen speichert ConvoyPlan am Beitrag bewusst nicht. Erwogen und
weggelassen: ein Zahlencode zusätzlich zum QR-Code. Er hielte Fremde besser ab,
wäre aber für jeden Fahrer ein Schritt mehr und landete erfahrungsgemäß neben
dem QR-Code. Er lässt sich später ergänzen.

## Freigabe

- Beiträge erscheinen in Admin-Ansicht und Presse-Link mit dem Abzeichen
  „Foto-Link“. Die E-Mail an die Presse kommt ohne Änderung, sie fragt nicht
  nach dem Kanal.
- **Telegram-Gruppe**: Die Hinweiszeile, dass Beiträge im Browser warten, kommt
  heute nur für WhatsApp und nur mit `WHATSAPP_ENABLED`. Sie zählt künftig beide
  Kanäle und läuft unabhängig von diesem Schalter: „📷 2 Beiträge warten auf
  Presse, freigeben im Presse-Link.“ Weiter ohne Inhalt, Drosselung wie bisher
  über `wa_hinweis_at`.

## Daten (Migration `0101`, Nummer beim Mergen prüfen)

**Neu `public_tracker_foto_links`**: `id`, `tracker_id` + `convoy_id` (FK auf
`public_tracker_convoys`, CASCADE), `name`, `token_hash` (unique), `expires_at`,
`revoked_at`, `created_by_id`, `created_at`.

**Neu `public_tracker_foto_geraete`**: `id`, `link_id` (FK, CASCADE),
`kennung_hash` (unique je Link), `freigegeben_at` (erste Freigabe),
`gesperrt_at`, `created_at`. Gesetzt wird `freigegeben_at` nur in
`aktionsseite_freigabe.aendern`, dem einen Weg für Admin und Presse.

**`public_tracker_posts`**: CHECK auf `quelle` um `foto_link` erweitert. Neu
`foto_link_id` (FK, SET NULL) und `upload_id` (UUID), zusammen partiell unique,
`foto_geraet_id` (FK, SET NULL) sowie `ort_quelle` (`gps`, `aufnahme`, `eingang`, `hand`, sonst NULL).

- Links verschwinden 30 Tage nach Sperre oder Ablauf, wie Presse-Links.
  Beiträge verfallen wie bisher.
- Export: beide Tabellen in `NICHT_EXPORTIERT`, die Verweise und `upload_id` in
  `_GEHEIM`.
- IP-Adressen und Angaben zum Telefon werden nicht am Beitrag gespeichert.
- Audit: `org.aktionsseite.foto_link_angelegt` und `…_gesperrt`.

## Routen

- Org-Admin (`require_modul`, Rolle `admin`, vor `org_router` eingehängt):
  `GET/POST /api/org/aktionsseiten/{tracker_id}/foto-links`,
  `DELETE …/foto-links/{id}` (sperrt), `POST …/foto-links/{id}/ersetzen`.
- Gerät sperren über den Beitrag, im Org-Admin und unter `/api/presse/{token}`,
  Entsperren nur im Org-Admin.
- Öffentlich mit Token im Kopf: `GET /api/foto` liefert Seitentitel,
  öffentlichen Konvoinamen, Verzögerung, `show_sender`, ob angenommen wird und
  sonst den Grund, mehr nicht. `POST /api/foto/beitraege` antwortet mit der Zahl
  der Bilder.
- Frontend: `/foto`, in `PUBLIC_ROUTES`, ohne Saison-Design.

Neuer Code in `services/aktionsseite_foto_link.py` und
`api/routes/aktionsseite_foto_link.py`. Angelegt wird nur über
`aktionsseite_beitrag`.

## Tests

- **Link**: Ablauf, Sperre, entferntes Modul, Konvoi aus der Seite genommen,
  fremde Seite, alles 404. Token nur als Hash, nicht im Audit.
- **Annahme**: Planung und inaktive Seite nehmen nichts an, Tagesgrenze je Kanal,
  zu groß auch ohne `Content-Length`, kaputtes Bild legt nichts an, gleiche
  Kennung ergibt einen Beitrag, auch bei zwei gleichzeitigen Anfragen.
- **Ort**: GPS an der Strecke, daneben, doppelt befahren; nur Aufnahmezeit; nichts
  von beidem; vor der Abfahrt; falsche Telefonuhr.
- **Schutz**: Ein als alt ausgegebenes Foto erscheint nicht vor Eingang plus
  Verzögerung und nicht, solange der Konvoi am Halt des Eingangs steht. Die
  Koordinate steht in keiner Zeile, keinem Log und keiner Antwort. `test_aktionsseite_felder.py` bleibt
  unverändert grün.
- **Missbrauch**: dritter wartender Beitrag eines neuen Geräts, Deckel je Link
  auch bei gleichzeitigen Anfragen, bekannte Geräte trotz vollem Deckel, Sperre
  trifft nur dieses Gerät, Presse-Link sperrt kein Gerät einer fremden Seite,
  Kennung in keiner Antwort an die Presse.
- **Hinweiszeile**: kommt für `foto_link` ohne WhatsApp, nennt keinen Inhalt.
- **E2E** (`foto-link.spec.ts`): auswählen und senden, offline und wieder online,
  „angekommen“ erst nach der Antwort, Token in keiner Adresse einer Anfrage,
  Bedienung am Telefon. Dazu Anlegen, Drucken und Sperren im Org-Admin.
- **Am echten iPhone und Android zuerst**, vor dem übrigen Bau: Welche Metadaten
  gibt der Browser aus Kamera und Galerie heraus? Mobile Browser entfernen GPS
  teils aus Datenschutzgründen. Dann greift die Aufnahmezeit, und bleibt auch
  die aus, die Sendezeit. Der virtuelle Browser belegt das nicht.

  Ergebnis der Probe am 25. Dezember 2026:

  | Gerät | Quelle | Aufnahmezeit | GPS | Format |
  |---|---|---|---|---|
  | iPhone, iOS 18.7 (WebKit in der Claude-App) | Galerie | ja, mit Zeitzone | ja | JPEG |
  | iPhone, iOS 18.7 (WebKit in der Claude-App) | Kamera | nein, es gilt der Moment der Aufnahme | nein | JPEG |
  | Android, Chrome | | offen, vor dem Release nachzuholen | | |

## Dokumentation

Wiki-Seite *Fotos per Link posten* (Fahrer), Ergänzungen in `Aktionsseite`,
`Presse-Link`, `Telegram-Presse-Freigabe` und `Sicherheit-und-Datenschutz`,
Abschnitt in `CLAUDE.md`, Eintrag im CHANGELOG.

## Zweite Stufe: Videos (umgesetzt am 26. Dezember 2026)

Der Browser verkleinert Videos nicht, ein 60-Sekunden-Video vom Telefon ist oft
größer als 20 MB. Deshalb 200 MB Obergrenze und Hochladen in Stücken
(`services/aktionsseite_foto_video.py`, `$lib/foto/video.ts`).

- **`PUT /api/foto/videos/stueck`** hängt ein Stück (2 MB) ab `X-Foto-Stelle` an.
  Der Stand ist die Länge der Datei; passt die Stelle nicht, wird nichts
  geschrieben und der richtige Stand kommt zurück. Ein leeres Stück fragt nur nach.
- **`POST /api/foto/videos/fertig`** mit den Angaben startet das Umwandeln und
  antwortet 202, bis der Beitrag steht (201). Der Browser fragt alle drei Sekunden
  nach. Eine offene Anfrage überlebte das Umwandeln nicht: Proxys brechen vorher ab.
- **Keine Tabelle.** Aufträge stehen im Speicher; nach einem Neustart beginnt die
  nächste Nachfrage von vorn. Wer die Seite vor „angekommen“ schließt, kann bei
  einem Neustart in diesem Moment sein Video verlieren.
- **Originale im Cache-Volume**, nicht unter `/uploads`: Das geht ins Backup, und
  `tar` scheiterte an Dateien, die sich beim Packen ändern.
- **Eingang ist der Moment, in dem der Beitrag entsteht**, also nach dem Umwandeln.
- **Länge, Zeit und Ort** liest der Browser aus `moov`. Zu Langes und zu Großes sagt
  er vor dem ersten Byte.
- **Grenzen gegen Fremde mit QR-Code**: zwei angefangene Videos je Gerät, fünf je Link
  für neue Geräte zusammen, 4 GB für alle, 2 GB bleiben frei; was ruht, weicht.
