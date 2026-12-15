# Lizenz und Demo-Modus

ConvoyPlan läuft ohne gültigen Lizenzschlüssel im **Demo-Modus**. Lesezugriffe sind uneingeschränkt möglich; alle schreibenden Operationen sind gesperrt.

---

## Demo-Modus

| Aspekt | Verhalten |
|---|---|
| Lesezugriffe (GET) | uneingeschränkt |
| Schreibzugriffe (POST/PUT/PATCH/DELETE) | mit **HTTP 402** gesperrt |
| Tracker | melden sich weiter, hören aber `schweigen` und senden keine Positionen; neue Tracker einrichten geht nicht |
| Eignung | Tests und Evaluierung — **nicht** für den Einsatzbetrieb |

---

## Der Demo-Bereich im Admin-Portal

Alles zur Demo steht in einem eigenen Reiter **Demo** — vorher lag es verstreut
unter **System**, zwischen Lizenz, Updates und MFA. Der Reiter ist in fünf
Abschnitte gegliedert, in der Reihenfolge, in der man sie üblicherweise
braucht:

1. **Übersicht** — Kennzahlen auf einen Blick (siehe unten).
2. **Demo-Modus** — an/aus, Sitzungslaufzeit, Karenzzeit je IP, Nachfrage-Mail.
3. **Offene Demo-Sitzungen** — wer gerade testet, verlängern und beenden.
4. **Interessenten aus der Demo** — die Kontakte samt Stand der Nachfrage.
5. **Gesperrte IP-Adressen** und **Dauerhaft freigestellte Adressen** — die
   Zugangssteuerung.
6. **E-Mail-Vorlage: Nachfrage nach der Demo** — der Wortlaut der Mail, samt
   Vorschau und Testversand.

### Die Kennzahlen

Gezählt wird in der Datenbank, nicht aus den darunter stehenden Listen: Die
Interessentenliste zeigt die letzten 100 Einträge, die Übersicht soll aber auch
bei mehr die richtige Zahl nennen.

| Kachel | Bedeutung |
|---|---|
| **Offene Sitzungen** | Laufende Demo-Organisationen, dazu wie viele davon in den nächsten 24 Stunden ablaufen |
| **Marschverbände** | In laufenden Sitzungen angelegte Konvois — der Anhaltspunkt dafür, ob tatsächlich gearbeitet oder nur geschaut wurde |
| **Interessenten** | Alle Kontaktangaben in der Aufbewahrungsfrist, dazu die letzten 7 und 30 Tage |
| **Nachfragen versandt** | Bereits verschickte Nachfragen, dazu wie viele nach Sitzungsende noch folgen |
| **Nachfragen ausstehend** | Sitzung abgelaufen, Mail steht im nächsten Retention-Durchgang an. Bleibt die Zahl stehen, nennt die Kachel den Grund (Nachfrage abgeschaltet, kein SMTP) |
| **Nachfragen aufgegeben** | Nach drei Fehlversuchen liegen gelassen — in der Regel eine unzustellbare Adresse |
| **Abbestellt** | Adressen mit Widerspruch |
| **Gesperrte IPs** | Aktuell blockierte Adressen, dazu die Zahl der dauerhaften Ausnahmen |

Die beiden Kacheln **ausstehend** und **aufgegeben** heben sich farblich hervor,
sobald sie über 0 stehen. Im Normalbetrieb sind sie leer — deshalb ist eine Zahl
dort ein Hinweis und kein Dauerzustand, den man nach einer Woche nicht mehr
wahrnimmt.

---

## Kontaktangabe beim Demo-Start

Der Demo-Knopf auf der Startseite führt auf `/demo`, wo vor dem Start eine
**E-Mail-Adresse** abgefragt wird; **Vor- und Nachname sind freiwillig**. Ohne
Adresse lässt sich weder auseinanderhalten, wer gerade in welcher Demo sitzt,
noch nach Ablauf nachfragen — ein Name allein leistet beides nicht. Alles
darüber hinaus kostet nur Abbrüche auf dem Weg in die Demo, deshalb bleibt es
bei diesem einen Pflichtfeld.

Die Angabe landet in der Tabelle `demo_leads`, **nicht** als Kennung des
Demo-Benutzers: Dort steht weiterhin die interne `demo-<hex>@demo.local`. Sonst
kollidierte der Demo-Zugang mit einem bestehenden Konto derselben Adresse
(Unique-Constraint), und ein Demo-Zugang wäre plötzlich unter einer echten
Kennung anmeldbar.

Die Kontaktzeile liegt außerhalb der Demo-Organisation, weil sie diese
überleben muss — die Nachfrage-Mail geht erst raus, wenn die Umgebung bereits
gelöscht ist. Beim Aufräumen der Organisation fällt lediglich der Verweis
(`org_id`) auf NULL; der Code der Sitzung (`org_slug`) bleibt als Text stehen.

Aufbewahrung: `RETENTION_DEMO_LEADS_DAYS`, Standard **180 Tage**. Danach löscht
der Retention-Job die Zeile. Einzelne Kontakte lassen sich im Admin-Bereich
vorzeitig löschen (Löschersuchen nach DSGVO Art. 17).

---

## Nachfrage nach Ablauf der Sitzung

Ist eine Demo-Sitzung abgelaufen, geht **einmalig** eine E-Mail an die beim
Start angegebene Adresse: Hat alles so funktioniert wie erwartet? Ist eine Frage
offen geblieben? Soll man sich das Ganze gemeinsam in einer Session ansehen? Die
Mail enthält einen Knopf auf die Kontaktseite (`DEMO_FOLLOWUP_CONTACT_URL`) und
lässt sich schlicht beantworten.

Verschickt wird sie vom **Retention-Durchgang** (stündlich, `RETENTION_INTERVAL`),
nicht von einem eigenen Dienst. Ausgelöst wird sie über den in der Kontaktzeile
gespiegelten Ablaufzeitpunkt (`session_expires_at`) — der Abgleich funktioniert
also unabhängig davon, ob die Organisation noch existiert. Verlängert oder
beendet ein Superadmin eine Sitzung, wird dieser Zeitpunkt mitgeführt: Nach
„+24 h" kommt die Nachfrage entsprechend später, nach „✕ Beenden" beim nächsten
Durchgang.

| Bedingung | Verhalten |
|---|---|
| Schalter **Admin** → **Demo** → „Nachfrage nach Sitzungsende" aus (bzw. `DEMO_FOLLOWUP_ENABLED=false`) | kein Versand |
| Kein SMTP konfiguriert | kein Versand, kein gezählter Versuch |
| Domain nimmt sicher keine Mail an (kein Mailserver, Beispiel- oder Wegwerfdomain) | kein Versuch; die Adresse ruht sofort (Vermerk „nicht zustellbar: …") |
| Adresse nach einem Rückläufer gesperrt ([E-Mail-Versand](E-Mail-Versand#rückläufer-imap-unzustellbare-adressen-sperren)) | kein Versuch; die Adresse ruht sofort |
| Postfach unzustellbar | Fehler wird vermerkt, Durchgang läuft weiter; nach **3** Versuchen ruht die Adresse |
| Adresse hat abbestellt | kein Versand — auch nicht nach einer späteren Demo |

**Plausibilitätsprüfung der Adresse.** Schon beim Demo-Start weist das
Formular Adressen ab, an die die Nachfrage nie ankäme — sonst landet sie Tage
später als „Undelivered Mail Returned to Sender" im Absenderpostfach:

- **Beispieldomains** (`example.com`, `test.de`, `.local`, …) und **Wegwerfdienste**
  (Mailinator, Trashmail, …), dazu `noreply@…`;
- **Tippfehler bei großen Anbietern** (`gmial.com`, `gmx.dee`, `tonline.de`):
  das Formular fragt „Meintest du …?" — übernehmen oder mit „Nein, stimmt so"
  ausschlagen, denn auch eine ähnlich klingende Domain kann echt sein;
- **Domains ohne Mailserver** (kein MX-Eintrag und keine Adresse im DNS).

Ob das Postfach selbst existiert, lässt sich von außen nicht verlässlich prüfen;
ein Tippfehler *vor* dem `@` kann weiter bouncen. Bei einer DNS-Störung geht die
Adresse durch — niemandem wird die Demo verweigert, weil ein Resolver hängt. Vor
dem Versand wird erneut geprüft, so dass auch ältere Kontakte keinen Bounce mehr
erzeugen. Abschalten (nur für Instanzen ohne DNS nach außen):
`EMAIL_PLAUSIBILITY_CHECK=false`.

**Einwilligung und Widerspruch.** Es gibt kein Opt-in-Häkchen beim Start; das
Formular weist stattdessen auf die einmalige Nachfrage hin. Dafür trägt jede
Mail im Fußbereich einen Abmeldelink (`/demo/abmelden?token=…`). Ein Klick
darauf vermerkt den Widerspruch für **die Adresse**, nicht für die einzelne
Sitzung — ein späterer Demo-Start hebt ihn nicht wieder auf.

**Wortlaut ändern.** Ganz unten im Reiter steht der Abschnitt **E-Mail-Vorlage: Nachfrage nach der Demo**: Betreff und HTML lassen sich dort bearbeiten, mit **Vorschau** (öffnet ein Musterexemplar im neuen Tab), **Testmail an mich** (schickt dasselbe Musterexemplar an die eigene Adresse — der Weg dahin ist derselbe wie im Betrieb, kommt sie an, kommt auch die echte an) und **Auf Standard zurücksetzen**. Welche Platzhalter erlaubt sind, steht aufgeklappt unter „Verfügbare Variablen"; alles andere in geschweiften Klammern bleibt unverändert stehen, ein Tippfehler verschluckt den Text also nicht.

**Interessentenliste.** Der Abschnitt **Interessenten aus der Demo**
(Admin → Demo) listet die Kontakte mit Sitzungscode, Startzeitpunkt und
Stand der Nachfrage (ausstehend / versandt / fehlgeschlagen / abbestellt /
aufgegeben). Er überdauert die Sitzung selbst — genau dafür ist er da.

---

## Offene Demo-Sitzungen verwalten (Admin)

Jede Demo-Nutzung läuft als eigene, befristete Organisation. Der Reiter **Admin** → **Demo** listet im Abschnitt **Offene Demo-Sitzungen** alle offenen Sitzungen mit Name, **Kontakt** (die beim Start angegebene Adresse), Ablaufzeit, Anzahl angelegter Konvois und **Herkunft**.

Die Herkunft (Stadt/Region/Land) wird beim Start der Sitzung aus der Client-IP ermittelt und per Hintergrund-Geolokation (ipapi.co) angereichert — ein langsamer oder nicht erreichbarer Geo-Dienst verzögert den Demo-Start nie, die Anfrage läuft als Background-Task nach der Antwort. Private oder ungültige IPs (z. B. lokale Entwicklung) werden nicht abgefragt und bleiben ohne Herkunftsangabe. Die Daten helfen, Demo-Sitzungen Interessenten zuzuordnen.

Sitzungen lassen sich hier verlängern oder sofort beenden. Herkunftsdaten (`created_ip`, `created_location`) werden zusammen mit der Demo-Organisation vom bestehenden Retention-Job gelöscht — es gibt keine gesonderte Aufbewahrungsfrist dafür.

### Eine Demo je IP-Adresse (Karenzzeit)

Damit die Demo eine Vorführung bleibt und nicht als Dauerbetrieb genutzt wird, kann je Client-IP nur **eine** Sitzung pro Karenzzeit gestartet werden — Standard **24 Stunden**, einstellbar unter **Admin** → **Demo** → „Karenzzeit je IP" (`0` schaltet die Sperre ab) bzw. über `DEMO_IP_COOLDOWN_HOURS`. Ein weiterer Versuch innerhalb des Fensters wird mit **HTTP 429** und `Retry-After` abgewiesen.

Der Besucher sieht dabei den Grund der Absage, nicht nur die Absage: Startseite und `/demo` zeigen die Begründung des Backends unverändert an — welche Karenzzeit gilt, wann der nächste Versuch möglich ist, oder dass der Demo-Modus gerade abgeschaltet ist. Nur wenn keine Antwort des Backends vorliegt (Netzwerkfehler), erscheint der allgemeine Hinweis „Bitte später nochmal versuchen".

Dazu nennt die Absage den **genauen Zeitpunkt** der Wiederfreigabe („Wieder möglich ab Donnerstag, 14.08.2026 um 09:35 Uhr"), nicht nur die verbleibende Dauer. Das Backend liefert ihn als ISO-Zeitstempel (`retry_at` im Antwortkörper, zusätzlich zu `Retry-After`); der Browser rechnet ihn in die Zeitzone des Besuchers um, sodass die Angabe auch außerhalb Mitteleuropas stimmt.

### Wiedereinstieg in die laufende Sitzung

Karenzzeit und Sitzungslaufzeit sind zwei verschiedene Fristen — die Karenzzeit (Standard 24 h) ist üblicherweise länger als die Laufzeit einer Sitzung (Standard 2 h). Wer die Demo startet und danach den Tab schließt, den Rechner wechselt oder den Browserspeicher leert, verliert sein Token und stand bislang vor der Sperre, obwohl **seine eigene** Sitzung noch lief.

Deshalb wird vor der Absage geprüft, ob zu dieser IP-Adresse noch eine gültige Demo-Sitzung existiert. Wenn ja, gibt `POST /api/auth/demo-session` sie mit einem frischen Token zurück (`resumed: true`) statt einer 429-Absage — der Besucher landet wieder in seiner Umgebung samt allem, was er dort angelegt hat, und das Banner oben sagt „Demo-Sitzung fortgesetzt". Erst wenn die Sitzung abgelaufen ist, folgt die Absage mit dem Zeitpunkt der Wiederfreigabe.

Der Wiedereinstieg hängt allein an der IP-Adresse — demselben Merkmal, an dem auch die Karenzzeit hängt. Hinter einem gemeinsamen Anschluss (Büro-NAT, Mobilfunk-CGNAT) landen mehrere Besucher damit in derselben Demo-Umgebung; bislang bekam der zweite dort gar keine. Wo das nicht erwünscht ist, gehört der Anschluss auf die Liste der **dauerhaft freigestellten Adressen** (siehe unten): dort wird jedes Mal frisch angelegt und nie fortgesetzt. Der Wiedereinstieg wird im Audit-Log als `demo.session.resumed` vermerkt; die Karenzzeit selbst verlängert er nicht.

Die Sperre wird in der Datenbank geführt (Tabelle `demo_origins`) und hat damit zwei Eigenschaften, die ein reiner Zähler im Arbeitsspeicher nicht hätte: Sie übersteht einen **Neustart des Backends** (also jedes Update), und sie gilt auch dann noch, wenn die Demo-Organisation längst abgelaufen und gelöscht ist — bei kurzer Sitzungslaufzeit ist das der Normalfall.

Hinter einem Firmenanschluss oder einem Messe-WLAN teilen sich alle Besucher eine Adresse. Für diesen Fall listet der Abschnitt **Gesperrte IP-Adressen** die aktuell blockierten Adressen mit Zeitpunkt der letzten Demo, Freigabezeitpunkt und Gesamtzahl der Sitzungen — einzelne Sperren lassen sich dort direkt aufheben. Abgelaufene Einträge löscht der Retention-Job; die Adressen werden also nicht länger gespeichert als die Sperre gilt.

### Dauerhaft freigestellte Adressen

Manche Anschlüsse sollen gar nicht erst gesperrt werden: der eigene Vertrieb, ein Firmenanschluss beim Interessenten, das WLAN auf einer Messe oder in einer Schulung. Dort einzeln zu entsperren wäre nach jeder Vorführung erneut nötig. Der Abschnitt **Dauerhaft freigestellte Adressen** (Admin → Demo) nimmt solche Anschlüsse dauerhaft von der Karenzzeit aus.

Eingetragen wird entweder eine einzelne Adresse (`203.0.113.7`) oder ein ganzes Netz in CIDR-Schreibweise (`203.0.113.0/24`, ebenso IPv6: `2001:db8::/32`) — Letzteres, weil ein Firmenanschluss selten auf eine feste Adresse festgelegt ist. Dazu gehört eine Notiz, damit in einem Jahr noch nachvollziehbar ist, warum ausgerechnet dieses Netz freigestellt ist.

Zwei Dinge geschehen dabei automatisch:

- **Eine laufende Sperre für die Adresse wird mit aufgehoben.** Wer einen Anschluss freistellt, will ihn jetzt freigeschaltet haben und nicht erst nach Ablauf der Karenzzeit.
- **Freigestellte Adressen werden nicht mehr mitgeschrieben.** Sie tauchen in der Liste der gesperrten Adressen also gar nicht erst auf.

Hostbits werden beim Speichern verworfen: Aus `203.0.113.7/24` wird `203.0.113.0/24`, damit der Eintrag das bedeutet, was dort steht. Ein Netz ohne Präfixlänge (`0.0.0.0/0`) wird abgelehnt — das würde die Karenzzeit stillschweigend für alle abschalten; dafür gibt es die Einstellung „Karenzzeit 0". Anlegen und Entfernen werden im Audit-Log vermerkt.

> 📖 Endpunkte: siehe [API-Dokumentation → Demo-Sitzungen](API-Dokumentation#demo-sitzungen).

---

## Lizenz beantragen und aktivieren

Lizenzen kommen vom Lizenzserver des Herstellers. Gebunden sind sie an die Instanz-UUID
**und** an den Instanzschlüssel, der beim ersten Start entsteht — eine Lizenz lässt sich
deshalb nicht auf eine andere Installation kopieren.

### Mit Aktivierungscode (online)

1. Der Hersteller schickt einen **Aktivierungscode**: 16 Zeichen in vier Gruppen,
   z. B. `ABCD-EFGH-JKMN-PQRS`. Er ist einmal einlösbar und 30 Tage gültig. Die Zeichen 0, 1,
   I, L und O kommen nicht vor.
2. Admin-Bereich → **System** → **Mit Aktivierungscode aktivieren**: Code eingeben, Betreiber
   prüfen (vorgeschlagen ist der Name der ersten Organisation) und **Aktivieren**.
3. Die Lizenz kommt von selbst, meist binnen einer Minute. Die Seite muss dafür nicht offen
   bleiben; die Instanz fragt im Hintergrund jede Minute nach, höchstens eine Woche lang.

Mitgesendet werden Instanz-UUID, der öffentliche Instanzschlüssel, die Fassung und der
Betreiber, signiert mit dem Instanzschlüssel. Gespeichert wird vom Code nur das letzte
Viertel; eingelöst ist eingelöst.

Per API:

```http
POST /api/license/aktivierung
{ "code": "ABCD-EFGH-JKMN-PQRS", "betreiber": "FF Musterstadt" }

GET /api/license/aktivierung      # Stand; fragt nach, solange die Anfrage offen ist
```

| Meldung | Bedeutung |
|---|---|
| „kennt diesen Code nicht, oder er ist abgelaufen oder zurückgezogen“ | Der Server unterscheidet das absichtlich nicht. Code prüfen, sonst beim Hersteller nachfragen. |
| „schon von einer anderen Instanz eingelöst“ | Codes gelten für genau eine Instanz. |
| „Die ausgestellte Lizenz gilt hier nicht“ | Die Lizenz kam an, passt aber nicht zu dieser Instanz (z. B. für einen anderen Instanzschlüssel ausgestellt). Sie wird nicht gespeichert. |
| „Instanzschlüssel nicht lesbar“ | Dem Backend fehlt die passende `.env` ([siehe oben](#instanzschlüssel-nicht-lesbar)). Aktivieren geht erst danach; eine schon ausgestellte Lizenz wird dann abgeholt. |

### Ohne Internet (Aktivierungsdatei)

1. **Aktivierungsdatei herunterladen** — mit Code, wenn einer vorliegt, sonst ohne.
2. Datei per Mail oder Stick an den Hersteller schicken. Sie ist signiert; ändern lässt sie
   sich nicht unbemerkt.
3. Die Lizenz kommt als Textdatei zurück: unter **Lizenzschlüssel** mit **Datei…** laden und
   **Aktivieren**.

```http
POST /api/license/aktivierungsdatei
{ "code": "ABCD-EFGH-JKMN-PQRS", "betreiber": "FF Musterstadt" }   # beides freiwillig
```

### Schlüssel direkt eintragen

Ältere Schlüssel aus dem Lizenzmanager (`eyJ…`) und Lizenzdateien (`CPL3.…`) gehen weiterhin
über das Feld **Lizenzschlüssel** oder per API:

```http
POST /api/license/activate
{ "license_key": "<lizenzschlüssel>" }
```

Der Schlüssel wird geprüft, gespeichert und der Lizenz-Cache ohne Neustart zurückgesetzt.

### Verlängern

Läuft eine Lizenz aus, signiert der Lizenzserver die Verlängerung 60 Tage vorher. Eine Instanz,
die sich meldet, bekommt sie mit der nächsten Meldung und spielt sie selbst ein. Ohne Netz:
**Meldedatei herunterladen** und schicken; die Verlängerung kommt als Datei zurück.

> Lizenzen v3 gelten erst, wenn die Wurzelschlüssel des Herstellers in dieser Fassung
> eingetragen sind. Bis dahin läuft die Aktivierung durch, endet aber mit „gilt hier nicht“.

---

## Ablauf ankündigen

Nach dem Ablaufdatum fällt die Instanz in den Demo-Modus — dann ist sie nur
noch lesbar. Damit das nicht mitten im Betrieb passiert, kündigt die Instanz den
Ablauf selbst an. Sie braucht dafür keine Verbindung nach außen: das Datum steht
im Schlüssel.

| Wann | Mail an alle Superadmins | Im Portal |
|---|---|---|
| 30 Tage vorher | einmal | Hinweisleiste oben (gelb) und Plakette neben „Gültig bis" unter **Admin** → **System** → **Lizenz** |
| 7 Tage vorher | einmal | Hinweisleiste wird orange |
| nach dem Ablauf | einmal (nur in den ersten 30 Tagen danach) | der bekannte Demo-Banner |

- **Jede Stufe genau einmal** je Schlüssel, auch über Neustarts hinweg. Wer
  erst in der letzten Woche aktualisiert, bekommt nur die 7-Tage-Mail, nicht
  beide.
- **Ein neuer Schlüssel fängt von vorn an** — mit ihm verschwindet auch die
  Hinweisleiste, ohne Neuladen.
- **Ohne SMTP** geht keine Mail hinaus; Hinweisleiste und Plakette erscheinen
  trotzdem. Sobald SMTP eingerichtet ist, holt der nächste Durchgang die
  fällige Mail nach.
- **Nur Superadmins** sehen die Hinweisleiste, denn nur sie können einen
  Schlüssel eintragen. Auf den Fahrer-Seiten (`/track`) erscheint sie nicht.
- Die Mail nennt die **Instance ID** — die braucht der Anbieter für den
  neuen Schlüssel. Steht der Schlüssel in `LICENSE_KEY`, sagt die Mail, dass er
  dort zu ersetzen ist; ein Eintrag im Portal bliebe dann wirkungslos.

Geprüft wird alle 6 Stunden (`LICENSE_EXPIRY_CHECK_INTERVAL`, Sekunden).
`GET /api/license/status` liefert dazu `expires_in_days` (0 = heute letzter
gültiger Tag, negativ = abgelaufen) und `expiry_warning`.

---

## Schlüsselquelle: Env vs. Datenbank

Der Lizenzschlüssel kann auf zwei Wegen gesetzt werden:

| Quelle | Setzen über | Persistenz |
|---|---|---|
| `LICENSE_KEY` | Umgebungsvariable | im Container-Env |
| Admin-UI | Admin → System → Lizenz | in der Datenbank |

`GET /api/license/status` liefert `demo_mode`, den aktuellen Status und `key_source` (woher der aktive Schlüssel stammt).

---

## Meldung an den Hersteller

Ist die Instanz online, meldet sie sich beim Lizenzserver des Herstellers
(`https://lizenz.convoyplan.de`) — kurz nach jedem Start und danach etwa einmal
am Tag. So weiß der Hersteller, welche Fassungen im Einsatz sind und welche
Lizenz wo läuft. **Offline ist der Normalfall, kein Fehler:** Ohne Verbindung
läuft die Instanz unverändert weiter, nichts wird gesperrt, weil eine Meldung
ausbleibt.

**Was gemeldet wird** (und nichts sonst):

| Feld | Inhalt |
|---|---|
| Instanz | Instanz-UUID und öffentlicher Instanzschlüssel |
| Lizenz | SHA-256 des Schlüssels und seine ID — nie der Schlüssel selbst |
| Fassung | Version, Update-Kanal, Commit |
| Betrieb | Betriebsart, Demo-Modus ja/nein, Regionspfad der Karte |
| Je Organisation | Name, Zahl der Fahrzeuge, Planer, Mitglieder, aktiven Tracker, Konvois der letzten 30 Tage, freigegebene Module |
| Summen | dieselben Zahlen über alle Organisationen, dazu die Zahl der Demo-Organisationen |

**Nicht** gemeldet werden Personen (Namen, Mail-Adressen), Positionen, Konvoi-,
Fahrzeug- und Ortsnamen. Demo-Organisationen erscheinen nur als Zahl, nicht mit
Namen. Was zuletzt wirklich hinausging, zeigt **Admin** → **System** →
**Lizenz** → **Was gemeldet wird**, Feld für Feld.

Jede Meldung ist mit dem Schlüssel der Instanz signiert (erzeugt beim ersten
Start, verschlüsselt in der Datenbank abgelegt). Die Antwort des Lizenzservers
ist ebenfalls signiert; die Instanz prüft sie gegen die im Code eingebauten
Wurzelschlüssel des Herstellers, bevor sie etwas bewirkt:

- **Hinweise** des Herstellers (etwa „diese Fassung hat eine Sicherheitslücke")
  erscheinen unter **Admin** → **System** → **Lizenz**.
- **Widerruf:** Eine Lizenz, die der Hersteller ausdrücklich für diese Instanz
  widerrufen hat, gilt nicht mehr — die Instanz fällt in den Demo-Modus, und das
  Portal sagt „widerrufen", nicht „ungültig". Hebt der Hersteller den Widerruf
  auf, gilt sie mit der nächsten Meldung wieder. Ein neuer Schlüssel gilt sofort.
- **Gesperrte Aussteller:** Schlüssel, die der Hersteller nicht mehr anerkennt,
  merkt sich die Instanz dauerhaft.
- **Neue Lizenz:** Eine Verlängerung kann mit der Antwort kommen und gilt sofort.
  Steht der Schlüssel in `LICENSE_KEY`, bleibt die neue gespeichert, bis die
  Umgebung nachgezogen ist — das Portal sagt es.

**Ohne Verbindung nach außen** lässt sich die Meldung als Datei schicken:
**Meldedatei herunterladen** unter **Admin** → **System** → **Lizenz**, per
Mail oder Stick an den Hersteller. Sie ist signiert wie die Meldung online.

**Abschalten:** `LIZENZSERVER_URL=` (leer) meldet nie. Ohne gültige Lizenz
schaltet auch `LIZENZ_MELDUNG=false` die Meldung ab; mit Lizenz gehört sie zum
Vertrag und läuft weiter.

| Variable | Standard | Wirkung |
|---|---|---|
| `LIZENZSERVER_URL` | `https://lizenz.convoyplan.de` | Gegenstelle; leer = nie melden |
| `LIZENZ_MELDUNG` | `true` | `false` = ohne Lizenz nicht melden |

API (nur Superadmins): `GET /api/license/meldung` (Stand, zuletzt gesendete
Nutzlast, Vorschau der nächsten), `POST /api/license/meldung/jetzt`,
`GET /api/license/meldedatei`.

---

## Was ein Lizenzschlüssel erlaubt

Ein Schlüssel schaltet den Demo-Modus ab. Funktionen schaltet er nicht frei —
jede lizenzierte Instanz kann dasselbe. Seit dem Lizenzmanager mit Vorlagen
(Payload v2) trägt er zusätzlich:

| Feld | Bedeutung |
|---|---|
| `contract` | Vertragsart: `free` (Self-hosted kostenlos), `wartung_basis`, `wartung_plus`, `hosting`, `individuell` — nur zur Anzeige |
| `max_orgs` | Wie viele Organisationen auf der Instanz **angelegt** werden dürfen; `0` = unbegrenzt |
| `contract_until` | Ende des Wartungs- bzw. Hostingvertrags (optional) |

Die Grenze für Organisationen greift ausschließlich beim **Anlegen** — über das
Admin-Portal, über `POST /api/organizations/` und bei der Ersteinrichtung. Ist
sie erreicht, antwortet das Backend mit **HTTP 402** und einer Erklärung.
Bestehende Organisationen laufen in jedem Fall weiter. Demo-Organisationen
zählen nicht mit.

Nach `contract_until` bleibt die Instanz lizenziert; nur für **neue**
Organisationen gilt dann wieder die kostenlose Stufe (eine). Nichts wird
abgeschaltet.

**Ältere Schlüssel** (ohne Versionsfeld) bleiben gültig und behalten, was sie
erlaubt haben: beliebig viele Organisationen. Im Admin-Portal erscheinen sie als
„Altschlüssel".

Im Admin-Portal unter **System → Lizenz** stehen Vertrag, Vertragsende und die
Belegung („2 von 5 Organisationen"). `GET /api/license/status` liefert dafür
`contract`, `contract_until`, `contract_ended`, `max_orgs`, `orgs_limit` (was
fürs Anlegen gerade gilt) und `orgs_count`.

---

## Was eine selbst betriebene Instanz nicht zeigt

Derselbe Code läuft beim Selbstbetreiber und auf dem Hosting-Server. Einiges davon
ist Geschäft des Hosting-Betreibers und stünde auf einer eigenen Instanz nur im Weg:

| Funktion | Hosting-Server | Selbst betrieben, eine Organisation | Selbst betrieben, mehrere Organisationen |
|---|---|---|---|
| **Pläne** (Pakete, Kontingente, Laufzeit) | ja | nein | nein |
| **Module je Organisation** | ja | nein – alles frei | ja |
| **Kartengebiet je Organisation** | ja | nein – ganze Region | ja |

Mehrere Organisationen auf einer eigenen Instanz erlaubt der Lizenzschlüssel
(siehe [Was ein Lizenzschlüssel erlaubt](#was-ein-lizenzschlüssel-erlaubt)). Sobald
es die zweite gibt, erscheinen Module und Kartengebiet im Admin-Portal. Ein Plan,
der auf einer eigenen Instanz trotzdem in der Datenbank steht (etwa aus einer
eingespielten Sicherung des Hosting-Servers), sperrt dort niemanden.

## Hosting-Server nur mit Lizenz

Als Hosting-Server läuft eine Instanz nur, wenn **beides** stimmt:

1. `INSTANCE_MODE=hosting` steht in der `.env` (genau so, ohne Leerzeichen und ohne `#`),
2. die eingespielte Lizenz ist eine Lizenz v3 mit dem Modul **`hosting`** und an genau
   diese Instanz gebunden (Instanz-UUID **und** Instanzschlüssel). Das Modul stellt nur
   der Hersteller aus.

Fehlt eins davon, läuft die Instanz als selbst gehostet weiter. Oben im Admin-Portal
steht dann, warum, und unter **System → Lizenz** steht die Zeile „Hosting-Server“.
Ein Ablauf der Lizenz nimmt die Erlaubnis **nicht** weg (das Portal warnt), ein
Widerruf durch den Hersteller schon. Geprüft wird beim Start, nach jeder Änderung an
der Lizenz und alle fünf Minuten.

Achtung beim Instanzschlüssel: Er liegt verschlüsselt in der Datenbank, mit
`MFA_ENCRYPTION_KEY` bzw. `JWT_SECRET`. Nach dem Aktivieren meldet sich die Instanz
gleich beim Lizenzserver, nicht erst am nächsten Tag.

### Instanzschlüssel nicht lesbar

Passt die `.env` des Backends nicht zum gespeicherten Schlüssel, steht unter
**System → Lizenz** „Instanzschlüssel nicht lesbar“. Fast immer fehlt dem Backend die
`.env` der Installation, etwa nach einem Update, das es ohne sie neu erzeugt hat. Der
Schlüssel bleibt dann **unverändert** in der Datenbank (bis 2026.12.11 entstand stattdessen
ein neuer). Bis zur Abhilfe gilt eine Lizenz v3 nicht, weil sie sich ohne den Schlüssel nicht
prüfen lässt. Hosting fällt auf selbst gehostet zurück, die Instanz meldet sich nicht beim
Lizenzserver, und Aktivieren geht nicht. Abhilfe: das Backend mit der richtigen `.env`
neu starten:

```bash
cd /opt/convoyplan && docker compose --env-file .env up -d backend
```

Danach gilt **dieselbe** Lizenz wieder, ohne Neuausstellung. Nicht neu aktivieren.

Ist die passende `.env` wirklich verloren, zuerst eine Sicherung von vor dem Vorfall samt
der dazu passenden `.env` prüfen, getrennt von der laufenden Instanz und ohne die Datenbank
zurückzuspielen. Nur wenn das nicht hilft: Unter dem Hinweis **Die richtige .env ist
verloren?** lässt sich der Schlüssel bewusst ersetzen (Bestätigung `NEU ERZEUGEN`, im
Audit-Log). Der alte Wert bleibt in der Datenbank liegen. Eine gebundene Lizenz muss der
Hersteller dann neu ausstellen. Das Portal zeigt danach den Hinweis „Instanzschlüssel neu
erzeugt“; er verschwindet mit „Verstanden“ oder sobald eine an den neuen Schlüssel gebundene
Lizenz da ist.

## Pläne je Organisation (Hosting)

Nur auf dem Hosting-Server (`INSTANCE_MODE=hosting`).

Betreibt jemand eine Instanz für mehrere Organisationen, gilt der Schlüssel für
die ganze Instanz — gebuchte Pakete unterscheiden sich aber je Organisation.
Dafür gibt es im Admin-Portal den Reiter **Pläne**. Dort setzt der Superadmin je
Organisation ein Paket (Hosting S/M/L, Einsatz-Paket oder individuell); die
Grenzen kommen aus dem Katalog und lassen sich je Organisation anpassen.

- **Ohne Plan keine Grenzen.** Das ist der Normalfall jeder eigenen
  Installation; ein Update ändert daran nichts.
- **Grenzen sind weich.** Gezählt werden Fahrzeuge, Planerzugänge (Rollen
  *Admin* und *Planer*) und Tracker; Fahrer und Beobachter zählen nie, ein
  gesperrter Tracker auch nicht. Tracker sind in keinem Paket des Katalogs
  begrenzt, eine Grenze setzt der Superadmin je Organisation. Wer mehr nutzt als
  gebucht, wird **nicht** abgewiesen — Anlegen klappt immer. Planer und Admins
  der Organisation sehen einen Hinweis, der Betreiber die Überschreitung in der
  Übersicht.
- **Ablauf mit Kulanz.** Hat ein Plan ein Ablaufdatum (beim Einsatz-Paket
  automatisch 30 Tage), laufen danach noch **14 Tage** weiter wie gehabt, mit
  Hinweis an alle Mitglieder. Danach ist die Organisation **nur noch lesbar** —
  wie der Demo-Modus, aber nur für diese Organisation: schreibende Aufrufe
  (REST und KI-Schnittstelle) antworten mit **HTTP 402**, Lesen und Fahrer-Links
  funktionieren weiter, nichts wird gelöscht. Verlängern oder den Plan
  entfernen hebt die Sperre sofort auf.

| Endpunkt | Zweck |
|---|---|
| `GET /api/admin/plans/catalog` | Pakete mit Ausgangswerten (Superadmin) |
| `GET /api/admin/plans/organizations` | Alle Organisationen mit Plan und Nutzung, Auffälliges zuerst (Superadmin) |
| `PUT /api/admin/plans/organizations/{id}` | Plan setzen; fehlt ein Grenzwert, gilt der Katalog, `null` heißt unbegrenzt (Superadmin) |
| `DELETE /api/admin/plans/organizations/{id}` | Plan entfernen (Superadmin) |
| `GET /api/org/plan` | Plan, Nutzung und Hinweise der eigenen Organisation (jedes Mitglied) |

Setzen und Entfernen stehen im Audit-Log (`admin.org.plan_set`,
`admin.org.plan_removed`).

---

## Module je Organisation

Einige Bereiche schaltet der Superadmin je Organisation frei: **Tracker**,
**Aktionsseiten**, **Branding** und **KI-Zugriff**. Das geht im Admin-Portal unter
**Organisationen**, Spalte *Module* — ein Klick auf ein Modul schaltet es frei
(✓) oder sperrt es (🔒). Mitglieder, Leitstellen, GPS-Freigaben und der
Datenexport sind keine Module und stehen jeder Organisation zu.

- **Standard nach Betriebsart.** Auf einer selbst betriebenen Instanz
  (`INSTANCE_MODE=selfhost`) sind alle Module frei, auf dem Hosting-Server
  (`INSTANCE_MODE=hosting`) bekommt eine **neue** Organisation zunächst keines.
  Demo-Organisationen haben immer alle.
- **Ein Update nimmt nichts weg.** Jede Organisation, die es vor der Einführung
  schon gab, hat alle Module ausdrücklich freigeschaltet — auch auf dem
  Hosting-Server.
- **Im Org-Admin** bleibt ein gesperrtes Modul als ausgegrauter Reiter mit 🔒
  sichtbar; wer ihn öffnet, liest, dass der Betreiber es freischalten kann.
- **Gesperrt heißt gesperrt, nicht versteckt.** Die Verwaltung antwortet mit
  HTTP 403. Tracker bekommen *schweigen* und senden nicht; die Konvoi-Ansicht
  zeigt keine Tracker. Aktionsseiten sind nicht mehr abrufbar (404) und
  zeichnen keinen Verlauf auf. Statt des eigenen Brandings erscheint das der
  Plattform. Die KI-Schnittstelle gilt für die Organisation als abgeschaltet,
  bestehende Verbindungen kommen nicht mehr weiter.
- **Gelöscht wird nichts.** Geräte, Seiten, Logos und die KI-Richtlinie bleiben
  gespeichert und gelten wieder, sobald das Modul freigeschaltet ist.

| Endpunkt | Zweck |
|---|---|
| `GET /api/admin/modules/catalog` | Module, Standard und Betriebsart (Superadmin) |
| `GET /api/admin/modules/organizations` | Alle Organisationen mit ihren Modulen (Superadmin) |
| `PUT /api/admin/modules/organizations/{id}` | Module setzen, z. B. `{"tracker": true}`; nur die genannten ändern sich (Superadmin) |
| `GET /api/org/modules` | Module der eigenen Organisation (jedes Mitglied) |

Jede Änderung steht im Audit-Log (`admin.org.modules_set`).

## Kartengebiet je Organisation

Der Routing-Graph umfasst die ganze Region, die der Betreiber geladen hat (z. B.
DACH plus Italien und Balkan). **In welchen Ländern davon eine Organisation planen
darf**, legt der Superadmin im Admin-Portal unter **Organisationen**, Spalte
*Kartengebiet*, fest: Standard dieser Instanz, ganze Region oder eine Auswahl von
Ländern. Zur Auswahl stehen die Länder der geladenen Region; die Liste holt die
Instanz beim Öffnen des Dialogs aus dem Geofabrik-Index.

- **Standard nach Betriebsart.** Auf dem Hosting-Server (`INSTANCE_MODE=hosting`)
  gilt ohne Entscheidung **Deutschland** — auch für Organisationen, die es vor der
  Einführung schon gab. Selbst gehostet gilt die ganze Region.
  Demo-Organisationen planen immer in der ganzen Region.
- **Streng: Punkte und Strecke.** Start, Ziel und Wegpunkte außerhalb des
  Gebiets werden abgelehnt (HTTP 422 mit dem Namen des Punkts), schon beim
  Setzen. Die Route selbst verlässt das Gebiet nicht: Freiburg → Konstanz führt
  um die Schweiz herum, solange die Schweiz nicht freigeschaltet ist, und nah an
  der Grenze kann es keine Route geben. Die Fehlermeldung nennt dann das
  Kartengebiet als Grund.
- **Die Adresssuche** zeigt nur Treffer im Kartengebiet. Wurden welche
  ausgeblendet, steht das unter der Liste („2 Treffer außerhalb des
  Kartengebiets (Deutschland) ausgeblendet") — sonst sähe ein Ort im
  Nachbarland aus, als gäbe es ihn nicht.
- **Im Org-Admin** zeigt der Reiter **Kartengebiet**, welche Länder gelten und ob
  das der Standard der Instanz ist oder eine Festlegung des Betreibers. Ändern
  kann es dort niemand.
- **Leitstellen:** Liste und Übersichtskarte im Org-Admin zeigen nur globale
  Leitstellen, deren Gebiet zu mindestens 20 % im Kartengebiet liegt — eine, die nur
  über die Grenze hineinragt, nicht. Eigene Leitstellen und solche ohne Gebiet stehen
  immer da.
- **Die Planungskarte** dunkelt alles außerhalb des Kartengebiets ab. Live-Tracking,
  Fahrer-Link und Share-Link zeigen weiter die ganze Region — ein Fahrzeug darf
  überall fahren und bleibt auch dann auf der Karte, wenn es sich verfährt.
- **Ländergrenzen** stammen aus dem Geofabrik-Index (mit dem üblichen Puffer
  von wenigen Kilometern über die Grenze) und werden beim ersten Abruf in der
  Datenbank abgelegt. Ist Geofabrik nicht erreichbar und eine Grenze noch nie
  abgerufen worden, rechnet die Instanz keine Route (HTTP 503), statt ungeprüft
  zu rechnen.
- Bestehende Konvois bleiben unangetastet; nur eine Neuberechnung mit Punkten
  außerhalb wird abgelehnt.

| Endpunkt | Zweck |
|---|---|
| `GET /api/admin/kartengebiete/auswahl` | Länder der geladenen Region und Standard (Superadmin) |
| `GET /api/admin/kartengebiete/organizations` | Kartengebiet aller Organisationen (Superadmin) |
| `PUT /api/admin/kartengebiete/organizations/{id}` | `{"laender": ["europe/germany", …]}`, `{"laender": null}` = ganze Region, `{"standard": true}` = zurück auf den Standard (Superadmin) |
| `GET /api/org/kartengebiet` | Kartengebiet der eigenen Organisation samt Umriss (jedes Mitglied) |

Jede Änderung steht im Audit-Log (`admin.org.kartengebiet_set`).

---

## Lizenzmodell des Quellcodes

Der Quellcode selbst steht unter einem **Dual-Lizenz-Modell** (AGPL-3.0 bzw. kommerzielle Lizenz) — das betrifft die Nutzung/Weitergabe des Codes und ist unabhängig vom obigen Laufzeit-Lizenzschlüssel. Siehe `LICENSE`, `COMMERCIAL_LICENSE.md` und `CLA.md` im Repository.
