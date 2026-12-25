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
eigene Instanz.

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
- Keine Videos in der ersten Stufe (siehe „Zweite Stufe“) und keine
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
- Bis 10 Fotos werden ein Beitrag (`BILDER_JE_BEITRAG`). Mehr lassen sich nicht
  auf einmal auswählen, die Seite sagt das.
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

### Zeit

`taken_at` ist der **Eingang am Server**, nie EXIF und nie eine Angabe des
Browsers. Verzögerung und Schutz am Halt hängen daran: Mit einer frei wählbaren
Zeit ließe sich ein Foto von jetzt als fünf Stunden altes ausgeben und erschiene
sofort nach der Freigabe.

Der Preis: Wer abends alles hochlädt oder lange im Funkloch steht, dessen Fotos
liegen am Ort des Sendens. Die Seite sagt deshalb „Am besten gleich unterwegs
schicken“.

### Hochladen

- **Im Browser verkleinert** auf 1600 px lange Kante als JPEG. Das spart
  Datenvolumen, und GPS samt übrigen Metadaten verlassen das Telefon nicht. Kann
  der Browser ein Bild nicht lesen (etwa HEIC auf manchen Geräten), sagt er das
  je Bild, die übrigen gehen.
- **Der Server verlässt sich darauf nicht**: Jedes Bild läuft durch
  `aktionsseite_bild.verarbeiten`, in einem Thread und höchstens zwei zugleich.
- **Ein Beitrag ist eine Anfrage** (`multipart/form-data`), ganz oder gar nicht.
  So kann nach der Freigabe kein Bild mehr dazukommen. Verkleinert sind zehn
  Fotos grob 5 MB (Schätzung, nicht gemessen).
- **Wiederholbar**: Der Browser vergibt je Beitrag eine Kennung (UUID). Kommt
  dieselbe noch einmal, weil die Antwort verloren ging, antwortet der Server wie
  beim ersten Mal und legt nichts an.
- **Wiederholt wird** bei Netzfehler, 429 und 5xx, nach 5, 15, 30 und dann alle
  60 s, sofort bei `online`. Andere 4xx sind endgültig.

### Grenzen

- Höchstens 10 Bilder und 30 MB je Anfrage, geprüft beim Lesen und nicht nur am
  `Content-Length`. Je Bild gelten die Grenzen aus `aktionsseite_bild`.
- `BILDER_JE_TAG` (300) je Konvoi für diesen Kanal. Ein missbrauchter Link nimmt
  Telegram und WhatsApp nichts weg.
- 30 Beiträge je Adresse in 10 Minuten, großzügig, weil sich Fahrer im Mobilfunk
  eine Adresse teilen können. Falsche Token zählen wie beim Presse-Link.
- Antworten mit `no-store` und `noindex`, keine fremden Ressourcen.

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

**`public_tracker_posts`**: CHECK auf `quelle` um `foto_link` erweitert. Neu
`foto_link_id` (FK, SET NULL) und `upload_id` (UUID), zusammen partiell unique.

- Links verschwinden 30 Tage nach Sperre oder Ablauf, wie Presse-Links.
  Beiträge verfallen wie bisher.
- Export: Tabelle in `NICHT_EXPORTIERT`, beide Spalten in `_GEHEIM`.
- Adressen und Gerätedaten der Fahrer werden nicht am Beitrag gespeichert.
- Audit: `org.aktionsseite.foto_link_angelegt` und `…_gesperrt`.

## Routen

- Org-Admin (`require_modul`, Rolle `admin`, vor `org_router` eingehängt):
  `GET/POST /api/org/aktionsseiten/{tracker_id}/foto-links`,
  `DELETE …/foto-links/{id}` (sperrt).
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
- **Schutz**: `taken_at` ist die Serverzeit, auch bei anderslautendem EXIF. GPS
  ist nach der Verarbeitung weg. `test_aktionsseite_felder.py` bleibt
  unverändert grün.
- **Hinweiszeile**: kommt für `foto_link` ohne WhatsApp, nennt keinen Inhalt.
- **E2E** (`foto-link.spec.ts`): auswählen und senden, offline und wieder online,
  „angekommen“ erst nach der Antwort, Token in keiner Adresse einer Anfrage,
  Bedienung am Telefon. Dazu Anlegen, Drucken und Sperren im Org-Admin.
- Kamera und Galerie am echten iPhone und Android prüft vor dem Release ein
  Mensch. Der virtuelle Browser belegt das nicht.

## Dokumentation

Wiki-Seite *Fotos per Link posten* (Fahrer), Ergänzungen in `Aktionsseite`,
`Presse-Link`, `Telegram-Presse-Freigabe` und `Sicherheit-und-Datenschutz`,
Abschnitt in `CLAUDE.md`, Eintrag im CHANGELOG.

## Zweite Stufe: Videos

Eigener PR nach den Fotos. Der Browser verkleinert Videos nicht, und
`aktionsseite_video.MAX_EINGANG` liegt bei 20 MB. Ein 60-Sekunden-Video vom
Telefon ist oft größer. Dafür braucht es eine höhere Grenze im Medien-Container
und ein Hochladen in Stücken, das einen Abbruch übersteht. Bis dahin nimmt die
Seite nur Bilder an.
