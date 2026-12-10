# Presse-Link und WhatsApp als zweiter Eingang für Beiträge

## Wozu

Fotos von unterwegs kommen heute nur aus Telegram-Gruppen
(`2026-10-13-fotos-auf-der-aktionsseite.md`). Viele Fahrer haben kein Telegram,
aber alle WhatsApp. Sie sollen Fotos, Videos und Links genauso einfach
beisteuern können, ohne eine App zu installieren oder ein Konto anzulegen.

WhatsApp bietet keinen Ablauf wie die Telegram-Gruppe mit Karte und Knöpfen
(siehe „Warum keine Gruppe“). Freigegeben wird deshalb im Browser. Das dürfen
heute nur Org-Admins (`_require_admin` in `beitrag_aendern`), die Presse hat
aber oft kein ConvoyPlan-Konto. Daraus ergeben sich zwei Bausteine, gebaut in
dieser Reihenfolge:

1. **Presse-Link**: eine Freigabeansicht im Browser ohne Konto, mit einem
   E-Mail-Hinweis, wenn Beiträge warten. Der Link ist unabhängig vom Kanal und
   nützt auch Telegram-Seiten.
2. **WhatsApp-Eingang**: Fahrer schreiben einzeln an die Business-Nummer der
   Organisation. Ihre Beiträge landen in derselben Pipeline wie die aus
   Telegram.

Am EventTracker ändert sich nichts. Er bekommt weiter nur `posts`, und die
Quelle eines Beitrags geht nicht hinaus.

## Ziele

- Ein Fahrer ohne Telegram verbindet sich mit einem Tipp und schickt danach
  einfach Fotos, Videos oder Links an eine Nummer.
- Die Presse gibt im Browser frei, am Telefon wie am Schreibtisch, ohne Konto.
  Sie kann alles, was heute die Knöpfe in Telegram können: freigeben, ablehnen,
  zurückziehen, Text ändern, „ab“ setzen.
- Die Presse erfährt per E-Mail, dass Beiträge warten.
- Beiträge aus WhatsApp durchlaufen dieselbe Verarbeitung wie die aus Telegram:
  Bilder neu kodiert, Videos durch den Medien-Container, Links bereinigt,
  Tagesgrenzen, Verzögerung und Platzierung.

## Nicht-Ziele

- Kein Ersatz für Telegram. Beide Kanäle laufen nebeneinander, auch innerhalb
  einer Aktionsseite und sogar eines Konvois.
- Keine WhatsApp-Gruppen, keine Freigabe in WhatsApp, keine Karten.
- Keine eigene Presse-Rolle mit ConvoyPlan-Konto.
- Kein Zwischenanbieter (360dialog, Twilio). Die Cloud API von Meta wird
  direkt angesprochen.
- Keine kostenpflichtigen Vorlagen-Nachrichten. ConvoyPlan schreibt Fahrern
  nur innerhalb des kostenlosen 24-h-Fensters nach deren letzter Nachricht.
- Kein Relay für Instanzen ohne öffentliche Adresse. Wer WhatsApp nutzt,
  braucht eine von außen erreichbare Instanz (Cloudflare-Tunnel o. ä.).

## Anti-Ziele

Das wäre ein Fehlschlag, auch wenn es technisch funktioniert:

- **Ein Beitrag erscheint früher oder an einem genaueren Ort** als die Karte
  daneben. Die Regeln aus § 1 bis § 4 des Fotos-Plans gelten unverändert. Der
  Presse-Link kann nichts früher zeigen, genau wie die Admin-Ansicht heute.
- **Eine Telefonnummer gelangt nach außen**: in Logs, in den Export, an den
  EventTracker oder in die Presse-Ansicht. Die Presse sieht höchstens den
  Profilnamen, und nur bei `show_sender`.
- **Ein Presse-Link wirkt weiter, nachdem er gesperrt wurde oder abgelaufen
  ist**, oder er gibt Beiträge einer anderen Seite heraus.
- **Ein gefälschter Webhook legt Beiträge an.** Ohne gültige Signatur wird
  nichts angenommen.
- **Fahrer werden zugeschüttet**: mehr als eine Bestätigung je Schwung Fotos.
- **Der Telegram-Ablauf ändert sich spürbar.** Die Extraktion des gemeinsamen
  Teils hält alle Telegram-Tests grün, ohne Testanpassung außer Importen.

## Ansätze

**A) Eigenes Modul neben Telegram, mit herausgezogenem gemeinsamen Teil
(gewählt).** `services/aktionsseite_whatsapp.py` nimmt den Webhook an,
verbindet und legt Beiträge an. Aus `aktionsseite_telegram.py` wandert nur
der Schritt „Bild, Video oder Link wird Beitrag“ samt Tagesgrenzen in ein
neues `services/aktionsseite_beitrag.py`. Beide Kanäle rufen ihn auf. Telegram
bleibt sonst unberührt.

**B) Kanal-Abstraktion.** Telegram wird auf eine gemeinsame Schnittstelle
(Eingang, Bestätigung, Benachrichtigung) umgebaut, WhatsApp ist der zweite
Adapter. Verworfen: Das hieße, 1.588 Zeilen samt rund 15 Testdateien
umzubauen, und die Abläufe sind zu verschieden (Gruppe mit Karten hier,
Einzelchat ohne Freigabe dort), als dass eine Schnittstelle viel trüge. Ein
Nutzen zeigte sich erst beim dritten Kanal.

Für die Freigabe wurden außerdem erwogen: **Org-Admins geben frei** (zu grob,
Presse bekäme Rechte über die ganze Organisation) und **eine eigene
Presse-Rolle mit Konto** (sauber, aber Rollenmodell und Einladungen für
Leute, die nur ein paar Tage freigeben). Gewählt wurde der **Presse-Link
ohne Konto**, das Gegenstück zum Presse-Code in Telegram.

## Warum keine Gruppe

- Die Groups API der Cloud API erlaubt höchstens 8 Teilnehmer, Beitritt nur
  über Einladungslink mit Bestätigung durch das Unternehmen.
- Interaktive Knöpfe gibt es höchstens drei, und nur innerhalb von 24 h nach
  der letzten Nachricht der Person. Gesendete Nachrichten lassen sich nicht
  bearbeiten, eine Karte, die ihren Zustand zeigt, geht also nicht.
- WhatsApp liefert nur per Webhook, Polling gibt es nicht.

---

## Teil 1: Presse-Link

### Was die Presse bekommt

Der Org-Admin legt unter *Aktionsseiten → Fotos von unterwegs* einen
Presse-Link an: Name (z. B. „Pressestelle Kreisverband“), Ablauf, optional
E-Mail-Adressen für den Hinweis. ConvoyPlan zeigt den Link **einmal** (wie
das Abruf-Token) und dazu einen QR-Code.

```
https://<instanz>/presse/<token>
```

Der Link öffnet eine Ansicht nur für diese Aktionsseite:

```
Grenzkonvoi Ukraine 2026 · Presse                       3 warten
───────────────────────────────────────────────────────────────
[wartend ▾]  [alle Konvois ▾]

┌─────────────────────────────────────────────────────────────┐
│ [Bild] [Bild] [Bild]   Konvoi Albanien · 14:03 · WhatsApp     │
│                         von Jonas                              │
│ „Grenze nach Kroatien geschafft“                [✏️ Text]       │
│ ⏳ wartet auf Presse · frühestens 16:03                         │
│ [✅ Freigeben]  [❌ Ablehnen]  [🕓 Ab …]                         │
└─────────────────────────────────────────────────────────────┘
```

- Inhalt und Aktionen wie die Admin-Ansicht `FotosVonUnterwegs.svelte`
  (`GET …/beitraege`, `PUT …/beitraege/{id}` mit `aktion`, `text_public`,
  `not_before`), für alle Beiträge der Seite, gleich aus welchem Kanal.
- Die Hinweise vor dem Freigeben aus `wiki/Telegram-Presse-Freigabe.md`
  („Vor dem Freigeben: kurze Prüfung“) stehen eingeklappt oben, beim ersten
  Öffnen ausgeklappt.
- Für Telefone gebaut: eine Spalte, große Knöpfe, Videos mit `controls`,
  ohne Autoplay.

### Regeln

- **Token**: 32 Byte Zufall (`secrets.token_urlsafe(32)`), gespeichert nur als
  SHA-256, wie Abruf-Token und Codes. Vergleich in konstanter Zeit.
- **Gültigkeit**: Der Link wirkt nur, solange er nicht gesperrt und nicht
  abgelaufen ist, die Seite existiert und die Organisation das Modul
  Aktionsseiten hat. Ist die Seite abgeschaltet oder abgelaufen, wirkt er
  weiter, damit die Presse nach der Aktion noch zurückziehen kann. Ablauf
  wählbar, höchstens `valid_until` der Seite plus 7 Tage (fehlt der,
  höchstens 90 Tage). Geprüft wird bei jedem Aufruf, nicht beim Laden der
  Seite. *(Entscheidung von Claude.)*
- **Sperren** im Org-Admin wirkt sofort. Mehrere Links je Seite sind erlaubt,
  damit sich einzelne Empfänger sperren lassen.
- **Zuordnung**: Jede Entscheidung vermerkt den Link
  (`reviewed_by_presse_link_id`), die Admin-Ansicht zeigt dessen Namen.
  `reviewed_by_telegram_id` und `reviewed_by_user_id` werden dabei geleert,
  wie heute umgekehrt.
- **Nur diese Seite**: Jede Route lädt Beitrag, Bild und Video über die
  `tracker_id` des Links. Eine fremde Kennung gibt 404, nicht 403.
- **Nichts für Suchmaschinen und Dritte**: `noindex`, `Referrer-Policy:
  no-referrer`, `Cache-Control: no-store` für die Antworten, Bilder `private`.
  Keine fremden Ressourcen.
- **Drosselung** je Adresse wie die übrigen öffentlichen Routen. Fehlgeschlagene
  Token-Prüfungen werden gezählt, damit Raten auffällt.
- Was die Presse sieht, ist dasselbe wie in der Admin-Ansicht, aber **ohne**
  Telegram-Kennungen und **ohne** Telefonnummern. Den Absendernamen gibt es nur
  bei `show_sender`.

### E-Mail-Hinweis

- Empfänger sind die Adressen am Link, versandt über `_send_html_email`, also
  mit Sperrliste und SMTP der Instanz. Ohne eingerichtetes SMTP erscheint das
  Feld im Dialog gar nicht, mit einem Hinweis.
- Ausgelöst wird er, sobald ein Beitrag neu auf `wartet` steht. Gebündelt:
  höchstens eine Mail je Link und `PRESSE_HINWEIS_PAUSE` (Vorschlag 15 min).
  Die Mail nennt die Zahl wartender Beiträge je Konvoi.
- **Die Mail enthält den Link nicht.** *(Entscheidung von Claude, zur Prüfung:
  Ein Token in Mails liegt für immer in Postfächern und Weiterleitungen. Die
  Presse hat den Link als Lesezeichen oder QR-Code. Kostet einen Schritt am
  Telefon. Wenn euch das zu umständlich ist, kann die Mail den Link
  mitschicken, dann mit kürzerem Ablauf.)*
- Kein Hinweis, wenn alles schon entschieden ist, bevor die Pause abläuft.
- Abmelden: Die Mail nennt, dass der Org-Admin die Adresse entfernt. Ein
  Abmeldelink entfällt, weil er ein zweites Geheimnis bräuchte.

### Daten

Neue Tabelle `public_tracker_presse_links`: `id`, `tracker_id` (FK, CASCADE),
`name`, `token_hash` (unique), `expires_at`, `revoked_at`, `emails`
(Liste, ≤ 5), `hinweis_at` (letzte Mail), `created_by_id`, `created_at`.
`public_tracker_posts` bekommt `reviewed_by_presse_link_id` (FK, SET NULL).
Export: Links bleiben draußen (`NICHT_EXPORTIERT`), wie Presse und Codes.

### Routen

- Org-Admin: `GET/POST …/{tracker_id}/presse-links`,
  `DELETE …/presse-links/{id}` (sperrt; gelöscht wird beim Aufräumen).
- Öffentlich, ohne Anmeldung, nur mit Token im Pfad:
  `GET /api/presse/{token}` (Seite, Konvois, Zähler),
  `GET /api/presse/{token}/beitraege`,
  `GET /api/presse/{token}/bilder/{photo_id}/{groesse}.webp`,
  `GET /api/presse/{token}/videos/{video_id}.mp4` (mit Teilabrufen),
  `PUT /api/presse/{token}/beitraege/{post_id}`.
- Die Übergänge kommen aus `UEBERGAENGE`, und Freigeben und Zurückziehen
  leeren den Zwischenspeicher der Seite wie heute.
  Freigeben über Link oder Admin-Ansicht aktualisiert eine vorhandene
  Telegram-Karte, wie heute schon die Admin-Ansicht.
  `beitrag_aendern` und die Presse-Route teilen sich die Logik, damit Admin,
  Telegram und Link nie auseinanderlaufen.
- Frontend: Route `/presse/[token]` außerhalb des angemeldeten Bereichs.

---

## Teil 2: WhatsApp-Eingang

### Ablauf für den Fahrer

1. Der Org-Admin zeigt je Konvoi einen **QR-Code** oder schickt den **Link**
   `https://wa.me/<nummer>?text=verbinden%20K7Q2XM`. Der Code ist ein
   eigener WhatsApp-Code (`PublicTrackerCode`, neue `art = 'whatsapp'` mit
   Konvoi, CHECK entsprechend erweitern): **24 h gültig und mehrfach
   nutzbar**, weil ein QR-Code für alle Fahrer eines Konvois reicht. Der
   Telegram-Code (`verbinden`, 15 min, einmalig) bleibt unverändert und gilt
   in WhatsApp nicht. *(Entscheidung von Claude: Eine Gruppe zu binden ist
   heikler als eine Nummer, deren Beiträge ohnehin durch die Presse gehen.
   Und `_verbinden` bleibt unangetastet.)*
2. Der Fahrer tippt, WhatsApp öffnet sich mit dem Text, er drückt Senden.
3. ConvoyPlan antwortet: „Du bist mit *Konvoi Albanien* (Aktionsseite *…*)
   verbunden. Schick einfach Fotos, Videos oder Links hierher. Die Presse
   schaut drüber, erscheinen tut alles erst mit Verzögerung.“ Dazu eine kurze
   Anleitung (Kurzfassung einer neuen Wiki-Seite).
4. Danach schickt er einfach. Je Schwung kommt **eine** Bestätigung („3 Fotos
   angekommen, warten auf Presse“).
5. Wird ein Beitrag öffentlich und liegt die letzte Nachricht des Fahrers
   weniger als 24 h zurück, sagt ConvoyPlan es ihm, wie
   `absender_benachrichtigen`. Sonst schweigt es (keine Vorlagen).
6. `stopp` trennt die Verbindung. Ein neuer `verbinden`-Code ersetzt die alte.

Befehle werden ohne Schrägstrich, ohne Rücksicht auf Groß- und
Kleinschreibung und auch mit `/` davor verstanden: `verbinden CODE`, `stopp`,
`hilfe`.

### Regeln

- **Eine Nummer gehört zu höchstens einem Konvoi** zur Zeit. Fällt der Konvoi
  aus der Seite, fällt die Verbindung mit (CASCADE über
  `public_tracker_convoys`, wie die Telegram-Chats).
- **Unbekannte Nummern** bekommen auf alles außer `verbinden` höchstens einmal
  je 24 h die Antwort „Bitte zuerst über den Link deines Konvois verbinden“.
  Gemerkt wird das nur im Speicher (wie `_willkommen`), nie in der Datenbank:
  Nach einem Neustart kommt höchstens eine Antwort zu viel. Medien von ihnen
  werden nicht heruntergeladen.
- **Aufbewahrung**: Eine Verbindung (`public_tracker_wa_absender`) endet mit
  `stopp`, wenn der Konvoi aus der Seite fällt (CASCADE), wenn die Seite
  gelöscht wird, und spätestens 14 Tage nach der letzten Nachricht
  (Aufräumen in der Schleife). Beiträge verweisen auf die Verbindung nur
  per `sender_wa_id` (FK, SET NULL), also ohne eigene Kopie der Nummer.
  Beiträge selbst verfallen wie bisher. *(Entscheidung von Claude.)*
- **Seite nicht aktiv, Tagesgrenze**: dieselben Grenzen wie Telegram
  (`BILDER_JE_TAG`, `VIDEOS_JE_TAG`, `LINKS_JE_TAG`), gezählt je
  **Konvoi und Kanal**. Angesagt einmal je Grund und 24 h je Nummer.
- **Weitergeleitetes** (`context.forwarded` oder `frequently_forwarded`) wird
  verworfen, wie in Telegram: Zeit und Ort passen nicht.
- **Zeitpunkt** ist der `timestamp` der Nachricht, nie EXIF.
- **Alben**: WhatsApp liefert jedes Bild einzeln. Bilder derselben Nummer, die
  innerhalb von `ALBUM_FENSTER` (Vorschlag 30 s) nacheinander eintreffen,
  werden **ein** Beitrag (bis `BILDER_JE_BEITRAG`). Die Bildunterschrift ist
  die erste, die im Schwung kommt. *(Entscheidung von Claude: So gibt die
  Presse zehn Fotos von einer Übergabe mit einem Klick frei, wie bei
  Telegram-Alben.)*
- **Bearbeiten und Löschen** in WhatsApp werden nicht ausgewertet. Zurückziehen
  ist Sache der Presse, wie in Telegram.
- **Absendername** ist `contacts[].profile.name` aus dem Webhook, gesetzt über
  `_absender` (also nur bei `show_sender`).

### Gemischte Konvois: Hinweis in der Telegram-Gruppe

Ein Konvoi kann eine Telegram-Gruppe **und** WhatsApp-Absender haben, und die
Presse arbeitet gemischt: ein Teil in Telegram, ein Teil im Browser.
WhatsApp-Beiträge werden **nur im Browser** freigegeben (Admin-Ansicht oder
Presse-Link) und bekommen keine Karte in Telegram. Damit die Telegram-Presse
sie trotzdem bemerkt:

- Hat der Konvoi eine verbundene Telegram-Gruppe (oder ein Thema), schreibt
  der Bot dorthin eine Zeile, sobald WhatsApp-Beiträge auf `wartet` stehen:

  ```
  📱 2 Beiträge per WhatsApp warten auf Presse — freigeben im Presse-Link.
  ```

- **Kein Foto, kein Text des Beitrags, kein Absendername, keine Knöpfe.** Die
  Gruppe sieht nichts Unfreigegebenes, und ein Absender, der nicht in der
  Gruppe ist, wird dort nicht genannt. Ebenso kein Presse-Link: Die Gruppe ist
  größer als die Presse.
- Gebündelt und gedrosselt: höchstens eine solche Zeile je Gruppe und
  `PRESSE_HINWEIS_PAUSE`, mit eigenem Zeitpunkt `public_tracker_chats.wa_hinweis_at`
  *(Abweichung vom ersten Entwurf: nicht über `ansage_grund`/`ansage_at` — eine
  WhatsApp-Zeile würde sonst eine anstehende Telegram-Ansage wie „Seite zu“
  unterdrücken)*. Die Zeile kommt nur, wenn seit der letzten etwas Neues wartet.
  Bei Telegram-Drosselung (429) entfällt die Zeile, ohne Nachholen. Die E-Mail an die Presse-Links
  kommt unabhängig davon.
- Am Karten-Code (`_karte_senden`, `karte_aktualisieren`) ändert sich nichts.
  Die Zeile geht über die vorhandene Bot-API (`TelegramApi`) aus der
  WhatsApp-Schleife, mit dem Bot der Organisation. Hat sie keinen Bot, gibt es
  keine Zeile.
- Wortlaut im Ton der Bot-Texte und in `wiki/Telegram-Presse-Freigabe.md`
  erklärt („Beiträge per WhatsApp gebt ihr im Presse-Link frei“).

*(Entscheidung des Auftraggebers, Variante C: Freigabe im Browser, Hinweis in
Telegram. Verworfen: volle Karte in Telegram, weil die Gruppe dann
unfreigegebene Fotos und fremde Namen sähe und der Karten-Code umgebaut werden
müsste.)*

### Webhook

- `GET` beantwortet Metas Prüfung (`hub.mode`, `hub.verify_token`,
  `hub.challenge`), `POST` nimmt Ereignisse an, beide unter der Adresse unten.
- **Eine Adresse je Organisation**: `/api/whatsapp/webhook/{schluessel}`, der
  Schlüssel ist zufällig und wird beim Einrichten erzeugt (kein Geheimnis,
  nur Zuordnung). So steht das App-Geheimnis vor dem Parsen fest, und jede
  Organisation darf ihre eigene Meta-App haben. *(Entscheidung von Claude.)*
- **Signatur**: `X-Hub-Signature-256` (HMAC-SHA256 über den rohen Körper mit
  dem App-Geheimnis dieser Organisation) wird vor jedem Parsen geprüft. Ohne
  passende Signatur folgen 401 und ein Logeintrag ohne Körper. Unbekannter
  Schlüssel: 404.
- `metadata.phone_number_id` muss zur Organisation passen. Sonst wird mit 200
  quittiert und verworfen, damit Meta nicht wiederholt.
- **Schnell quittieren, später verarbeiten**: Die Route prüft Signatur und
  Größe, schreibt die Nachrichten in die Tabelle `public_tracker_wa_eingang`
  (unique auf `wamid`, also keine Dubletten bei Metas Wiederholungen) und
  antwortet 200. Eine Schleife im `_lifespan` (wie `telegram_schleife`, mit
  `pg_try_advisory_lock` je Organisation, damit im Cluster nur ein Knoten
  arbeitet) lädt Medien, legt Beiträge an und schickt Bestätigungen.
  Verarbeitete Einträge werden gelöscht, fehlgeschlagene nach drei Versuchen
  mit Grund im Log.
- **Statusmeldungen** (`statuses`) von Meta werden quittiert und verworfen.
- Die Instanz-Adresse kennt danach auch Meta. Das ist der Preis des Webhooks
  und mit dem Cloudflare-Tunnel ohnehin der Fall.

### Medien

- `GET /{media-id}` liefert eine Adresse, die nur wenige Minuten gilt. Abgeholt
  wird sofort in der Schleife, mit Token und ohne Weiterleitung auf fremde
  Hosts. Vorher werden Größe und MIME-Typ geprüft.
- Bilder (`image`, `document` mit Bild-MIME) gehen durch `aktionsseite_bild`,
  Videos durch `aktionsseite_video` (Grenzen wie bisher, `MAX_SEKUNDEN`),
  Links aus `text.body` durch `aktionsseite_link`. Sticker, Audio, Standort und
  Kontakte werden nicht übernommen und bekommen einmal je 24 h den Hinweis,
  was geht.

### Einrichtung im Org-Admin

Neue Karte *WhatsApp* neben `TelegramBotKarte.svelte`:

- Felder: Telefonnummern-ID, WABA-ID, dauerhafter Zugriffstoken
  (Systemnutzer), App-Geheimnis. Token und Geheimnis werden mit
  `encrypt_secret` gespeichert und nie wieder angezeigt.
- ConvoyPlan zeigt die **Webhook-Adresse** und erzeugt den **Prüftoken**, beides
  zum Eintragen bei Meta. Dazu eine Schritt-für-Schritt-Anleitung (Meta-App,
  Feld `messages` abonnieren).
- „Prüfen“ fragt die Nummer bei der Graph API ab und zeigt Status und Fehler
  wie beim Telegram-Bot (`status`, `last_error`, `checked_at`).
- Je Konvoi der Aktionsseite: „WhatsApp-Link“ erzeugt Code, Link und QR-Code
  (24 h gültig, mehrfach nutzbar, wie der Telegram-Code). Daneben die Zahl
  verbundener Nummern, nie die Nummern selbst, und „alle trennen“.

### Daten

- `public_tracker_whatsapp` (je Organisation, wie `public_tracker_telegram`):
  `phone_number_id` (unique), `webhook_schluessel` (unique), `waba_id`,
  `token_enc`, `app_secret_enc`,
  `verify_token_hash`, `status`, `last_error`, `checked_at`, `created_at`.
- `public_tracker_wa_absender`: `tracker_id`, `convoy_id` (FK auf
  `public_tracker_convoys`, CASCADE), `organization_id`, `wa_hash`
  (HMAC-SHA256 der Nummer mit Instanz-Geheimnis, unique je Organisation),
  `wa_enc` (verschlüsselt, zum Antworten), `profil_name`, `letzte_nachricht_at`
  (für das 24-h-Fenster), `ansage_grund`, `ansage_at`, `created_at`.
- `public_tracker_wa_eingang`: `wamid` (unique), `organization_id`,
  `nutzlast` (JSONB, eine Nachricht samt Kontakt), `versuche`, `created_at`.
  Lebt Sekunden bis Minuten. Wird mit dem Aufräumen nach 24 h gelöscht, falls
  etwas hängt.
- `public_tracker_posts`: `quelle` bekommt einen CHECK auf
  `('telegram', 'whatsapp')`. Neu: `wa_message_id` (Text, unique partiell),
  `sender_wa_id` (FK auf `public_tracker_wa_absender`, SET NULL).
  Telegram-Spalten bleiben, für WhatsApp leer.
- Export: `wa_message_id`, `sender_wa_id` und `reviewed_by_presse_link_id` in
  `_GEHEIM` (sie zeigen auf nicht exportierte Tabellen), die neuen Tabellen in
  `NICHT_EXPORTIERT`.
- Telefonnummern stehen nie im Klartext in der Datenbank oder in Logs. Geloggt
  wird höchstens `wa_hash[:8]`.

### Gemeinsamer Teil (`services/aktionsseite_beitrag.py`)

Aus `aktionsseite_telegram.py` herausgezogen: das Anlegen eines Beitrags aus
Bild, Video oder Link samt Album-Anhängen, Tagesgrenzen, `_absender`,
`kuerzen`. Die Benachrichtigung der Presse-Links bei neuen wartenden Beiträgen
gehört nicht dazu: Sie steckt in `presse_hinweis_schleife`
(`services/aktionsseite_presse.py`) und fragt kanalunabhängig nach wartenden
Beiträgen, statt beim Anlegen ausgelöst zu werden. Was Telegram-spezifisch ist (Karten, `media_group_id`, Themen,
Ansage in der Gruppe), bleibt dort. Ziel ist, dass alle Telegram-Tests
unverändert grün laufen.

### Dokumentation

- Wiki: neue Seiten *WhatsApp: Fotos posten* (Fahrer), *Presse-Link:
  Beiträge freigeben* (Presse), *WhatsApp einrichten* (Org-Admin, Meta-Seite
  mit Bildschirmfotos). `Telegram-Presse-Freigabe.md` verweist auf den
  Presse-Link als Alternative.
- Die Bot-Antworten auf `verbinden` und `hilfe` sind Kurzfassungen der
  Fahrer-Seite. Ein Test hält fest, was sie sagen müssen (wie
  `test_aktionsseite_gruppe_einrichten.py`).
- `Sicherheit-und-Datenschutz.md`: Meta als Auftragsverarbeiter,
  Telefonnummern (gehasht und verschlüsselt), Fristen.
- CLAUDE.md: Abschnitt zu Presse-Link und WhatsApp neben dem zu Telegram.
- CHANGELOG `[Unreleased]`.

### Tests

- Presse-Link: Ablauf, Sperre, fremde Seite (404), kein Token im Log, keine
  Telegram-Kennung oder Nummer in Antworten, Übergänge identisch mit Admin,
  Zwischenspeicher geleert, E-Mail gebündelt und ohne Link.
- WhatsApp gegen eine gestellte Graph API: Signatur (gültig, falsch, fehlend),
  Prüfanfrage, Dubletten (`wamid`), Verbinden mit Telegram-Code, `stopp`,
  unbekannte Nummer, Weitergeleitetes, Album-Fenster, Tagesgrenzen je Kanal,
  Hinweiszeile in der Telegram-Gruppe (gebündelt, ohne Foto und Namen, keine
  ohne Gruppe oder Bot),
  24-h-Fenster bei der Benachrichtigung, Medien zu groß oder falscher Typ,
  Nummer nie im Klartext in DB und Log.
- E2E: Presse-Link am Telefon (Freigeben, Text ändern), wie
  `frontend/e2e/aktionsseite-fotos.spec.ts`.
- Bestehende Telegram-Tests unverändert grün.

## Dem Bauenden überlassen

- Schnitt und Namen in `aktionsseite_beitrag.py`, sofern Telegram-Tests
  unverändert bleiben.
- Gestaltung der Presse-Ansicht im Rahmen der Skizze, Wiederverwendung von
  Teilen aus `FotosVonUnterwegs.svelte`.
- Genaue Werte für `PRESSE_HINWEIS_PAUSE` und `ALBUM_FENSTER`.
- Wortlaut der Antworten an Fahrer, im Ton der Telegram-Texte.
- Migrationsnummern und Reihenfolge innerhalb eines Teils.
