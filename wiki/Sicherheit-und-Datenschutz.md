# Sicherheit und Datenschutz

Diese Seite fasst die Sicherheits-Härtung, das Audit-Log, die DSGVO-Werkzeuge sowie Backup/Restore und Datenaufbewahrung zusammen.

---

## Härtung im Überblick

| Bereich | Umsetzung |
|---|---|
| **Fail-Closed JWT** | In Produktion (`APP_ENV=production`) startet das Backend nicht, wenn `JWT_SECRET` leer, Platzhalter oder < 32 Zeichen ist |
| **Brute-Force-Schutz** | Rate-Limiting auf Login, Passkey-Anmeldung, MFA-Verify und Passwort-Reset (HTTP 429) |
| **Kontingent-Drosselung** | Stundenbudget je Aufrufer auf Routing, Adresssuche und Verkehrslage (HTTP 429 mit `Retry-After`); Demo-Sitzungen mit kleinerem Budget und zusätzlich pro IP gezählt |
| **Passwort-Policy** | Mind. 10 Zeichen mit Buchstaben + Ziffern, Abgleich gegen Have-I-Been-Pwned (k-Anonymity, fail-open) |
| **E-Mail-Normalisierung** | Login-Adressen werden getrimmt und klein geschrieben gespeichert/verglichen — Login ist case-insensitive, doppelte Konten mit nur abweichender Groß-/Kleinschreibung sind ausgeschlossen (`lower(email)`-Unique-Index) |
| **Sitzung im HttpOnly-Cookie** | Das Zugriffstoken liegt nicht mehr im `localStorage`, sondern in einem `HttpOnly`-Cookie — JavaScript im Browser kommt nicht mehr an den Wert (siehe unten) |
| **CSRF-Schutz** | Cookie-Anmeldungen brauchen bei ändernden Methoden den Kopf `X-Requested-With: ConvoyPlan`; zusätzlich `SameSite=Lax` |
| **JWT-Revocation** | `token_version` entzieht alle Tokens bei Passwort-/MFA-Reset |
| **MFA at-rest** | TOTP-Secrets mit Fernet verschlüsselt gespeichert |
| **Passkeys** | Anmeldung per WebAuthn ohne Passwort, mit Pflicht zur Benutzerverifikation (siehe unten) |
| **CORS-Lockdown** | In Produktion auf die eigene App-Origin beschränkt |
| **CSP & Security-Header** | Content-Security-Policy (Report-Only/Enforce) plus HSTS, X-Content-Type-Options u. a. über Caddy |
| **security.txt** | Vulnerability-Disclosure-Kontakt unter `/.well-known/security.txt` |
| **Dependency-Scanning** | Dependabot + CI-Job (`pip-audit`, `npm audit`) |
| **Update-Integrität** | Alle Images sind mit Sigstore signiert; der Updater prüft die Signatur, bevor er zieht (siehe unten) |

Sicherheitslücken bitte gemäß `SECURITY.md` bzw. `/.well-known/security.txt` melden.

---

## Die Sitzung im Browser

Das Zugriffstoken lag früher im `localStorage` und wurde von der Oberfläche in jeden API-Aufruf geschrieben. Das ist bequem und hat einen Preis: **jedes** Stück JavaScript auf der Seite konnte es lesen. Ein einziges Cross-Site-Scripting — in einer Abhängigkeit, in einem eingebetteten Namen, in einer Vorschau — hätte genügt, und das Token wäre abgeflossen. Es ist sieben Tage gültig (`JWT_EXPIRE_MINUTES`) und von jedem Rechner der Welt einlösbar; gestohlen ist es eine Woche lang eine vollwertige Anmeldung.

Jetzt liegt es in einem **`HttpOnly`-Cookie**. Der Browser schickt es von sich aus mit, Skripte kommen nicht mehr an den Wert heran.

> **Was das nicht leistet.** Läuft fremder Code auf der Seite, kann er weiterhin im Namen des Angemeldeten Anfragen stellen — das Cookie geht ja automatisch mit. Was er nicht mehr kann, ist das Token *mitnehmen*. Der Unterschied ist erheblich: ein Angriff endet mit der Sitzung im Browser, statt eine Woche lang von einem fremden Rechner aus weiterzulaufen. Er ist aber kein Freibrief, und deshalb steht er hier statt im Kleingedruckten.

**Eine Sitzung je Organisation.** In ConvoyPlan meldet man sich pro Organisation getrennt an, und man kann in zwei Tabs in zwei Organisationen arbeiten. Entsprechend gibt es ein Cookie je Organisation (`cp_session__<slug>`) plus eines für die organisationslose Superadmin-Sitzung (`cp_session`). Welche gemeint ist, sagt die Oberfläche über den Kopf `X-Org-Slug`.

**CSRF.** Ein Cookie schickt der Browser auch dann mit, wenn eine fremde Seite die Anfrage auslöst — das Problem, das es mit einem `Authorization`-Header nicht gab. Dagegen zwei Dinge: `SameSite=Lax` hält das Cookie bei Unterseiten-Anfragen fremder Ursprünge zu Hause, und alle ändernden Methoden verlangen den festen Kopf `X-Requested-With: ConvoyPlan`. Einen eigenen Header kann fremdes JavaScript nur nach einem CORS-Preflight setzen, und den beantwortet die Instanz nur für den eigenen Ursprung; ein Formular-POST von außen kann ihn gar nicht setzen.

**`Secure`-Flag.** Ob das Cookie nur über HTTPS gesendet wird, leitet sich aus `APP_BASE_URL` ab und **nicht** aus dem Schema der eingehenden Anfrage. Hinter dem Reverse Proxy spricht das Backend unverschlüsselt; eine Ableitung aus der Anfrage ergäbe in Produktion immer „http" und das Cookie nie `Secure`.

**Eine Quelle für die Anmeldung.** Header *oder* Cookie wird an genau einer Stelle entschieden (`deps._credential`, bzw. `deps.credential_from_request` für Aufrufer ohne Dependency-Injection). Das ist keine Formalie: zweimal hat eine Stelle, die sich das Token selbst aus dem `Authorization`-Header zog, nach der Umstellung still aufgehört zu funktionieren — einmal die lesenden Endpunkte der Systemübersicht, einmal die Zählung der aktiven Nutzer. Ein Test durchsucht deshalb den Backend-Code und schlägt fehl, sobald wieder jemand am Header vorbeiliest.

**Für API-Clients ändert sich nichts.** Der Weg über `Authorization: Bearer` bleibt bestehen, inklusive `access_token` in der Login-Antwort. Er war nie das Problem — das Problem war, das Token dafür im Browser zu lagern. Skripte, API-Keys und der MCP-Server sind unberührt.

> Wer schon angemeldet war, wird beim ersten Laden nach dem Update einmal zur Anmeldung geschickt: die alte Ablage wird nicht mehr gelesen, sondern aufgeräumt.

---

## Content-Security-Policy scharfschalten

Die CSP wird standardmäßig im **Report-Only**-Modus ausgeliefert (bricht die Karten-UI nicht, meldet nur Verstöße im Browser-Log). Zum Erzwingen:

1. `CSP_ENFORCE=true` in `.env` setzen.
2. Stack neu starten (`docker compose up -d caddy backend`).
3. Karte, Routing, Live-Tracking und Geocoding-Suche prüfen; bei Verstößen die betroffenen Quellen in der Policy ergänzen.

Die Policy erlaubt out-of-the-box dem eigenen Ursprung für Karten (Kachel-Proxy, siehe unten), `nominatim.openstreetmap.org` und `photon.komoot.io` (Geocoding), MapLibre-Worker (`blob:`) und Same-Origin-WebSockets.

---

## Kartenkacheln über die eigene Instanz

Die Karte lädt ihre Kacheln nicht direkt beim Kachelserver, sondern über den Proxy
der Instanz (`/api/tiles/{z}/{x}/{y}.png`). Der Kachelserver sieht damit nur die
IP-Adresse der Instanz, nicht die der Nutzer — auch nicht die der Fahrer am
Tracking-Link. Die CSP lässt keinen fremden Kachelserver mehr zu.

| Einstellung | Standard | Wirkung |
|---|---|---|
| `TILE_UPSTREAM_URL` | `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | Kachelserver hinter dem Proxy |
| `TILE_CACHE_MAX_MB` | `2048` | Obergrenze des Plattencaches (Volume `tile_cache`); älteste Kacheln gehen zuerst |
| `TILE_CACHE_MAX_AGE_DAYS` | `7` | Danach wird eine Kachel neu geholt; bei Ausfall des Kachelservers kommt die alte |
| `TILE_RATE_LIMIT_PER_MINUTE` | `1200` | Abrufe je Client-IP und Minute — der Endpunkt ist ohne Anmeldung erreichbar |

**Vorabladen entlang der Route.** Damit die Karte im Funkloch nicht leer wird, laden
die Tracking-Ansicht und der Fahrer-Link (nur mit Fahrerrecht, nicht der reine
Lese-Link) den Korridor der Route vorab. Beim öffentlichen OSM-Server nur
Zoom 12–14 und höchstens 1.500 Kacheln — dessen
[Nutzungsregeln](https://operations.osmfoundation.org/policies/tiles/) sehen
Massenabrufe nicht vor. Mit eigenem oder kommerziellem Kachelserver in
`TILE_UPSTREAM_URL` das volle Profil (Zoom 12–16, bis 8.000 Kacheln). Das Profil
liefert `GET /api/tiles/config`.

Der Cache ist nicht im Backup; er füllt sich beim Kartenaufruf von selbst wieder.

---

## Passkeys

Statt mit E-Mail und Passwort kann man sich mit einem **Passkey** anmelden —
Fingerabdruck, Gesichtserkennung oder Geräte-PIN auf dem Telefon, Rechner oder
Sicherheitsschlüssel. Eingerichtet wird er im eigenen Konto: in der Planung unter
**Konto → Passkeys**, im Adminportal unter **System → Passkeys**. Auf der
Anmeldeseite steht dann **Mit Passkey anmelden**; eine E-Mail-Adresse muss man
dafür nicht eingeben.

Einfacher geht es über das **E-Mail-Feld**: wer hineinklickt, bekommt den Passkey
im Vorschlagsmenü des Browsers angeboten, wie ein gespeichertes Passwort. Auswählen,
Fingerabdruck oder PIN — angemeldet, ohne Klick auf *Anmelden*. Das Menü zeigen
Chrome, Edge und Safari; wo es fehlt, bleibt der Knopf der Weg, ebenso für einen
Passkey auf einem anderen Gerät (QR-Code am Telefon).

- **Ersetzt Passwort und Zweitfaktor.** Ein Passkey belegt Besitz (das Gerät)
  und Wissen bzw. Biometrie (PIN, Fingerabdruck) in einem Schritt. Die Instanz
  verlangt diese Benutzerverifikation; ein Gerät, das nur „anwesend" meldet,
  wird abgewiesen. Deshalb folgt auf eine Anmeldung per Passkey **kein**
  TOTP-Code, auch wenn MFA eingeschaltet ist.
- **Einrichten verlangt das Passwort.** Ein Passkey bleibt gültig, wenn das
  Passwort geändert oder zurückgesetzt wird. Wer eine offene Sitzung kurz in die
  Hand bekommt, soll sich darüber keinen eigenen dauerhaften Zugang anlegen
  können.
- **Gilt für die Domain der Instanz.** Maßgeblich ist `APP_BASE_URL`: ihr
  Hostname ist die Relying-Party-ID. Zieht die Instanz auf eine andere Domain um,
  passen bestehende Passkeys dort nicht mehr — sie müssen neu eingerichtet
  werden. Das ist eine Eigenschaft von WebAuthn, keine Einstellung.
- **Dieselben Regeln wie beim Passwort.** Anmelden kann sich nur ein aktives
  Konto, in einer Organisation nur ein Mitglied, ohne Organisation nur ein
  Superadmin. Wer ein Konto deaktiviert, sperrt damit auch dessen Passkeys.
- **Gespeichert wird nur der öffentliche Schlüssel.** Der private verlässt das
  Gerät nie; ein Abzug der Datenbank ist damit, anders als einer der
  Passwort-Hashes, für niemanden eine Anmeldung.
- **Verloren oder gestohlen?** Den Passkey im Konto unter **Entfernen**
  löschen — vom Gerät verschwindet er dadurch nicht, anmelden kann man sich
  damit aber nicht mehr. Ist kein anderer Zugang mehr da, setzt ein Superadmin
  das Passwort zurück; danach lässt sich der Passkey selbst entfernen.

Anlegen und Entfernen landen im Audit-Log (`auth.passkey.added`,
`auth.passkey.removed`), Anmeldungen als `auth.login.success` mit
`"passkey": true`. Die Auskunft nach Art. 15 nennt Name und Zeitpunkte der
Passkeys, nicht aber Kennung und Schlüssel.

### Hinweis auf den zweiten Faktor

Wer sich nur mit einem Passwort anmeldet, also weder einen Passkey noch eine
Authenticator-App (TOTP) eingerichtet hat, bekommt nach der Anmeldung den Dialog
**Konto absichern**. Darin lässt sich beides gleich einrichten: der Passkey
(empfohlen, nur wo der Browser ihn kann) oder die Authenticator-App mit QR-Code.

- **Ein Passkey oder TOTP genügt.** Ist eines von beiden eingerichtet, erscheint
  der Dialog nicht mehr. Wird der letzte Passkey wieder entfernt und ist kein
  TOTP aktiv, kommt er zurück.
- **„Später erinnern"** stellt ihn für **sieben Tage** zurück, und zwar am Konto,
  also auf jedem Gerät. Schließen mit ✕ oder Escape blendet ihn nur auf dieser
  Seite aus; beim nächsten Laden ist er wieder da.
- **Nicht im Einsatz.** Der Dialog erscheint in der Planung, im Org-Admin und im
  Adminportal, nie in der Tracking-Ansicht, im Fahrer-Link oder im Share-Link.
- **Demo-Konten** bekommen ihn nie.

Eine Pflicht gibt es (noch) nicht: wer „Später" wählt, arbeitet ganz normal
weiter.

---

## Anmeldung der Begleit-App

Die ConvoyPlan-App meldet sich — wo die Instanz es anbietet — **über den Browser
des Telefons** an statt mit einer eigenen Passwortmaske: Die App öffnet die
Anmeldeseite der Organisation, man meldet sich dort an wie im Web (Passwort, MFA
oder Passkey), und der Browser gibt die App wieder frei. Technisch ist das OAuth 2.1
mit PKCE nach RFC 8252; der Passkey bleibt bei der Webseite, die App bekommt nur
Zugangstokens.

- **Keine Freigabeliste wie bei der KI-Schnittstelle.** Die App darf, was die Rolle
  in der Organisation hergibt — dieselbe Prüfung wie im Web, bei jedem Aufruf neu.
  Gilt unabhängig davon, ob MCP eingeschaltet ist.
- **Eine Rückfrage bei bestehender Sitzung.** Wer sich in diesem Ablauf frisch
  angemeldet hat, ist sofort zurück in der App. Ist der Browser noch von früher
  angemeldet, fragt die Seite einmal nach („In der ConvoyPlan-App als … anmelden?").
  Nur bestätigen, wenn man die Anmeldung gerade selbst in der App gestartet hat.
- **Nur die eigene Organisation.** Wer nicht Mitglied der Organisation ist, für die
  die App fragt, wird abgewiesen; eine andere wird nicht angeboten.
- **Laufzeiten.** Der Zugang der App gilt 15 Minuten und wird im Hintergrund erneuert.
  Wird die App **90 Tage** nicht benutzt, muss man sich neu anmelden
  (`APP_OAUTH_REFRESH_TOKEN_TTL_DAYS`).
- **Beenden.** Passwort ändern oder zurücksetzen, das Konto deaktivieren oder es aus
  der Organisation entfernen beendet auch die App-Anmeldung. Ganz abschalten lässt
  sich der Weg mit `APP_OAUTH_ENABLED=false`; die App bleibt dann bei ihrer
  Passwortmaske.

Ob eine Instanz den Weg anbietet, liest die App aus
`/.well-known/oauth-authorization-server` (Feld `convoyplan_app_client_id`). Anmeldungen stehen im Audit-Log als `auth.app.granted` bzw.
`auth.app.denied`.

---

## Audit-Log

Ein **append-only** Protokoll erfasst sicherheitsrelevante Ereignisse (Logins, MFA, Passkeys, Passwortänderungen, Benutzer-/Org-Anlage, Lizenzaktivierung) inklusive Akteur, Ziel, IP und User-Agent. Superadmins rufen es über `GET /api/admin/audit-log` (filterbar nach Aktion) ab.

---

## DSGVO-Werkzeuge

| Recht | Endpunkt | Wirkung |
|---|---|---|
| Auskunft (Art. 15) | `GET /api/admin/users/{id}/export` | Liefert alle personenbezogenen Daten als JSON |
| Löschung (Art. 17) | `DELETE /api/admin/users/{id}/data` | Löscht den Benutzer und pseudonymisiert den Audit-Trail |
| Rückgabe / Umzug einer Organisation | `GET /api/organizations/{id}/export` (Org-Admin), `GET /api/admin/organizations/{id}/export` (Superadmin) | ZIP mit allen Daten der Organisation, siehe unten |
| Löschung einer Organisation | `DELETE /api/admin/organizations/{id}` | Löscht die Organisation samt Konvois, Wegpunkten, Routen, Positionen und Tracking-Links |

### Organisations-Export

Gedacht für die Rückgabe der Daten bei Vertragsende (Art. 28 Abs. 3 lit. g DSGVO) und
für einen Umzug, etwa vom Hosting auf die eigene Installation. Admins der Organisation
finden ihn unter **Organisation → Admin → Datenexport**, der Superadmin mit ⬇ in der
Organisationsliste.

- **Inhalt:** ein ZIP mit `organisation.json`, den hochgeladenen Logos unter `logos/`
  und den Fotos der Aktionsseiten unter `beitraege/` (WebP, so wie sie hinausgehen).
  Das JSON enthält Organisation, Mitgliedschaften, Mitglieder, Fahrzeuge, Konvois mit
  Fahrzeugzuordnungen, Wegpunkten, Routen (GeoJSON), letzten Positionen und
  Tracking-Links, Leitstellen, API-Schlüssel, KI-Freigabe, Aktivitätstage, Aktionsseiten
  samt Beiträgen (`beitraege`, `beitrag_bilder`) und das Audit-Log der Organisation.
- **Jede Spalte:** Die Felder werden aus dem Datenmodell gelesen, nicht von Hand
  aufgezählt. Ein Test prüft außerdem, dass jede Tabelle mit Bezug zu einer
  Organisation entweder im Export steht oder bewusst ausgenommen ist.
- **Nicht enthalten:** Passwort- und Schlüssel-Hashes, MFA-Geheimnisse, die Adressen
  (Slugs) der Tracking-Links, OAuth-Tokens sowie Rückmeldungen an den Betreiber und
  Demo-Kontaktdaten. Von den Beiträgen fehlen Absender und alle Telegram-Kennungen
  (Gruppe, Nachrichten, Fahrer, Presse, private Karten) und die WhatsApp-Verbindung — sie gehören
  Dritten; ebenso Bot-Token, WhatsApp-Zugang, Codes, Presse-Links, Foto-Links samt
  Gerätekennungen, die Liste der Presse und die verbundenen Gruppen.
- **Nur mit Anmeldung:** Ein API-Key bekommt keinen Export, auch nicht mit Admin-Rolle.
  Jeder Export steht als `org.exported` im Audit-Log.

---

## WhatsApp: Fotos von unterwegs

Als zweiter Eingang für die [Aktionsseite](Aktionsseite) nimmt ConvoyPlan
Nachrichten über die Cloud API von Meta an
([WhatsApp einrichten](WhatsApp-einrichten)). Was dabei mit Daten geschieht:

- **Meta ist Auftragsverarbeiter** der Organisation für diesen Weg: Nachrichten
  und Medien laufen über Metas Server, die Cloud API wird direkt angesprochen.
  Ein Auftragsverarbeitungsvertrag mit Meta gehört zur Einrichtung der
  Organisation, nicht zu ConvoyPlan. Zwischenanbieter wie Twilio
  oder 360dialog gibt es nicht. Wer das nicht möchte, schaltet WhatsApp ab
  (`WHATSAPP_ENABLED=false`) oder richtet es gar nicht erst ein.
- **Telefonnummern** liegen nie im Klartext in der Datenbank. Zur Zuordnung dient
  ein Hash (HMAC mit dem Instanz-Geheimnis, nur je Organisation eindeutig); zum
  Antworten steht die Nummer **verschlüsselt** da. Logs nennen höchstens die
  ersten acht Zeichen des Hashs. Nummern gehen nie an den EventTracker, in den
  Export oder in die Presse-Ansicht; die Presse sieht höchstens den
  WhatsApp-Namen, und nur, wenn die Seite *Absender auf den Beiträgen nennen* hat.
  Die Org-Admin-Ansicht zeigt nur die **Zahl** verbundener Nummern.
- **Zugang zu Meta:** Systemnutzer-Token und App-Secret sind verschlüsselt
  gespeichert und werden nie wieder angezeigt, das Prüftoken nur einmal.
- **Fristen:**
  - Eine Verbindung endet mit `stopp`, mit dem Entfernen des Konvois aus der Seite
    oder dem Löschen der Seite und spätestens **14 Tage nach der letzten
    Nachricht**.
  - Eingegangene Nachrichten stehen nur Sekunden bis Minuten in einer Zwischentabelle
    (die Nutzlast verschlüsselt) und werden nach der Verarbeitung gelöscht,
    hängende nach 24 Stunden. Ein nicht abholbares Medium wird nach etwa 0, 2
    und 4 Minuten aufgegeben.
  - Abgelaufene WhatsApp-Codes und Presse-Links, die vor mehr als 30 Tagen
    gesperrt wurden oder abgelaufen sind, räumt dieselbe Schleife weg — auch bei
    abgeschaltetem WhatsApp.
  - Beiträge selbst verfallen wie die aus Telegram (siehe [Aktionsseite](Aktionsseite)).
- **Webhook:** Jede Nachricht wird vor dem Parsen an der Signatur
  (`X-Hub-Signature-256`) geprüft; ohne passende Signatur wird nichts
  angenommen. Medien werden nur von Metas Adressen und ohne Weiterleitung auf
  fremde Hosts geholt, Größe und Typ vorher geprüft.
- **Antworten** an Fahrer gehen nur innerhalb von 24 Stunden nach deren letzter
  Nachricht, ohne Vorlagen. Wer unbekannt ist, bekommt höchstens einmal am Tag
  eine Antwort, und von ihm wird nichts heruntergeladen.
- **Export:** Verbindungen, Eingang und Presse-Links bleiben aus dem
  Organisations-Export heraus (sie gehören Dritten bzw. sind Geheimnisse).

Für die Einordnung als Verantwortlicher gilt wie bei Telegram: Wer Fotos von
Menschen öffentlich zeigt, entscheidet vorher, ob sie einverstanden sein dürften
— die Pressestelle prüft jeden Beitrag ([Presse-Link](Presse-Link#vor-dem-freigeben-kurze-prüfung)).

---

## Private Freigabekarten in Telegram

Je Aktionsseite kann die Organisation einschalten, dass die eingetragene Presse wartende
Beiträge aus [Foto-Link](Foto-Link) und [WhatsApp](WhatsApp-Fotos-posten) als
[private Karte](Telegram-Presse-Freigabe#private-karten-foto-link-und-whatsapp) im
Privatchat mit dem Telegram-Bot bekommt. **Von Haus aus ist das aus**; dann geht von
diesen Beiträgen weder Bild noch Text an Telegram.

- **Ist der Schalter an, gehen auch ungeprüfte Fotos an Telegram.** Telegram ist ein
  Dienst außerhalb der Instanz. Ob das zulässig ist, klärt die Organisation, bevor sie
  einschaltet.
- **Was mitgeht:** die neu gespeicherte, verkleinerte Fassung der Bilder (beim Video
  Standbild und, auf Knopfdruck, das Video), Text, Konvoi, Zeit, die Art der
  Ortsbestimmung („Ort aus GPS“), ein Link samt Vorschaubild und der Absendername, wenn
  die Seite Absender nennt.
- **Was nicht mitgeht:** Metadaten der Bilder, Koordinaten, Gerätekennungen,
  Telefonnummern.
- **Nur mit Hinweis:** Verschickt werden nur Beiträge, die nach dem Einschalten
  eingegangen sind und deren Absender den Hinweis vorher bekommen hat (beim Foto-Link
  über dem Absendeknopf, bei WhatsApp in der Antwort auf `verbinden`).
- **Zurückholen geht nur begrenzt.** Bei Ablehnung und Zurückziehen ersetzt der Bot das
  Bild durch ein leeres; antwortet Telegram nicht, kann das bis zu einer Stunde dauern.
  Ebenso bei Austragen, `/karten aus`, ausgeschaltetem Schalter und gelöschtem Beitrag.
  Stehen bleiben kann ein Bild trotzdem: wenn die Person den Bot blockiert hat (bis sie
  wieder schreibt), wenn der Bot entfernt oder ersetzt oder die Organisation gelöscht wird
  und Telegram dabei nicht antwortet, wenn nach „Alle zeigen“ oder „Video zeigen“ die
  Antwort von Telegram ausbleibt (dann kennt der Bot die Nachrichten nicht), oder solange
  der Bot nicht läuft (Modul gesperrt, `TELEGRAM_ENABLED=false`).
  **Telegram kann Kopien behalten**, und Bildschirmfotos sind möglich. Weiterleiten und
  Speichern sperrt der Bot bei den Bildern.
- **In ConvoyPlan** steht je Karte nur die Telegram-Kennung der Person, die Nummer der
  Nachricht und der Stand. Die Karten sind nicht im Organisations-Export.

---

## Foto-Link: Fotos von unterwegs

Über den [Foto-Link](Foto-Link) laden Fahrer Fotos und Videos im Browser hoch, direkt zur eigenen
Instanz. Ein Messenger oder ein anderer Dienst ist nur beteiligt, wenn die Organisation
die [privaten Freigabekarten](#private-freigabekarten-in-telegram) eingeschaltet hat.

- **Ort und Uhrzeit aus dem Foto** liest der Browser, nicht der Server. Er schickt nur
  die Koordinate und das Alter des Fotos mit. ConvoyPlan sucht damit die passende Stelle
  der gefahrenen Strecke und verwirft die Koordinate. Sie steht in keiner Datenbank, in
  keinem Log und in keiner Antwort. Gespeichert werden der Zeitpunkt auf der Strecke und
  die Angabe, woher er kommt (GPS, Aufnahmezeit, Sendezeit oder von Hand).
- **Metadaten:** Der Browser verkleinert die Fotos und kodiert sie dabei neu, der Server
  tut es noch einmal. EXIF-Daten wie GPS, Gerät und Aufnahmezeit sind danach weg, das
  Original wird nicht aufbewahrt. Der Dateiname bleibt auf dem Telefon.
- **Videos** kann der Browser nicht neu kodieren. Das Original kommt deshalb **mit** seinen
  Metadaten (Ort, Gerät, Aufnahmezeit) auf dem Server an. Dort wird es neu kodiert, danach
  sind sie weg, und das Original wird sofort gelöscht. Abgebrochene Uploads verfallen nach
  24 Stunden. Beides liegt im Cache-Volume und kommt nicht ins Backup; ausgeliefert wird es
  nie. Der **Ton** bleibt erhalten, die Presse muss ihn vor der Freigabe anhören.
- **Der Foto-Link zeigt, wo der Konvoi ist.** Auf der Karte zum Ort wählen steht die
  gefahrene Strecke bis jetzt, ohne die Verzögerung und Vergröberung der Aktionsseite,
  damit Fahrer die Stelle ihrer Fotos wiederfinden. Behandelt den QR-Code deshalb wie
  einen Zugang: nicht offen aushängen, bei Verlust **Ersetzen**. Die Karte gibt es nur,
  solange der Link Fotos annimmt, und nicht für gesperrte Geräte. Zu sehen sind alle
  Konvois der Aktionsseite mit ihrem öffentlichen Namen; Fahrzeuge und Uhrzeiten der
  Strecke stehen nicht darin.
- **Der Presse-Link zeigt es ebenso.** „Ort ändern“ zeigt der Pressestelle die gefahrenen
  Strecken bis jetzt, solange die Seite läuft, danach nur bis zum Stand der Seite. Wer den
  Link hat, kann die Konvois damit orten: nur an Vertraute geben, bei Verlust **sperren**.
- **Karte zum Ort wählen:** Sie öffnet sich nur auf Knopfdruck und lädt ihre Kacheln
  über die eigene Instanz ([siehe oben](#kartenkacheln-über-die-eigene-instanz)). In
  deren Zugriffsprotokoll steht deshalb wie bei jeder Karte in ConvoyPlan, welcher
  Kartenausschnitt mit welcher IP-Adresse abgerufen wurde, umso genauer, je weiter jemand
  hineinzoomt. Die gewählte Stelle selbst steht dort nicht. *Mein Standort* fragt der
  Browser erst nach dem Antippen ab.
- **Gerätekennung:** Beim ersten Abschicken oder Öffnen der Karte legt der Browser eine zufällige Kennung im
  `localStorage` ab (`convoyplan-foto-geraet`). Damit lässt sich ein störendes Telefon
  sperren, ohne die übrigen zu treffen. Sie sagt nichts über Person oder Modell. Auf dem
  Server steht nur ihr SHA-256, und Presse und Org-Admin sehen sie nie. Wer die
  Browserdaten löscht, ist sie los.
- **IP-Adressen** speichert ConvoyPlan weder am Beitrag noch am Gerät. Für die Drosselung
  werden sie im Arbeitsspeicher gezählt; im Zugriffsprotokoll des Servers stehen sie wie
  bei jedem Aufruf.
- **Der Link** ist in der Datenbank nur als SHA-256 gespeichert. In der Adresse steht das
  Geheimnis hinter dem `#`. Diesen Teil senden Browser nicht mit, er landet also in keinem
  Zugriffsprotokoll, auch nicht bei einem Proxy oder CDN davor.
- **Name:** freiwillig, und nur gefragt, wenn die Seite *Absender auf den Beiträgen
  nennen* hat. Presse und Org-Admin sehen ihn, die Öffentlichkeit nie.
- **Fristen:**
  - Beiträge verfallen wie die aus den anderen Kanälen: nie bearbeitete nach 30 Tagen,
    abgelehnte und zurückgezogene nach 7, alle übrigen mit dem Positionsverlauf
    (`RETENTION_POSITION_TRAIL_DAYS`, 45 Tage). Ausgenommen sind Fotos in einer
    [Bilanz](#bilanz-der-aktionsseite).
  - Links und die Kennungen ihrer Geräte werden 30 Tage nach Sperre oder Ablauf gelöscht.
    Wird die Seite gelöscht oder der Konvoi von ihr genommen, sind sie sofort weg.
- **Audit-Log:** Anlegen, Sperren und Ersetzen eines Links, jede Entscheidung über einen
  Beitrag, Sperren und Entsperren eines Geräts. Weder der Link selbst noch die Kennung
  stehen darin.

---

## Bilanz der Aktionsseite

Veröffentlicht ein Org-Admin die [Bilanz](Aktionsseite#bilanz-nach-der-rückkehr), speichert
ConvoyPlan eine eigene Fassung, die nicht mit dem Positionsverlauf verfällt:

- **Was bleibt:** je Konvoi die Strecke, wie sie auf der Aktionsseite stand (Halte geschützt),
  Kilometer, Zahl der Lkw und Länder, dazu Tage, eigene Zahlen, Dank und die ausgewählten Fotos.
- **Was nicht öffentlich wird:** einzelne Fahrzeuge, Halte sowie Lenk- und Pausenzeiten.
- **Wie lange:** bis die Bilanz zurückgenommen oder die Seite gelöscht wird; mit einem
  gelöschten Konvoi verschwindet sein Teil. Endet die Seite
  („Sichtbar bis“), ist die Bilanz nicht mehr öffentlich, aber noch gespeichert. Ein Foto, das
  die Presse zurückzieht, fällt aus der Bilanz und wird nach 7 Tagen gelöscht.
- **Positionsverlauf:** Er wird wie sonst nach 45 Tagen gelöscht. Neue Positionen zeichnet
  ConvoyPlan für eine Seite mit veröffentlichter Bilanz nicht mehr auf.
- **Audit-Log:** Veröffentlichen, Ändern und Zurücknehmen.

---

## KI-Schnittstelle (MCP)

Standardmäßig **abgeschaltet**. Ohne `MCP_ENABLED=true` existiert weder `/mcp` noch ein
Discovery-Dokument.

Eingeschaltet gilt: Zugriff entsteht erst durch die ausdrückliche Zustimmung eines
angemeldeten Benutzers (inklusive MFA), gilt für genau eine Organisation und ist durch
dessen Rolle gedeckelt. Jeder schreibende Aufruf landet im Audit-Log mit Quelle `mcp` und
dem auslösenden Programm. Gelöscht werden kann über die Schnittstelle nichts.

Was ein Modell liest, verlässt dabei die Instanz und geht an den Anbieter des
KI-Programms — das ist der Zweck der Schnittstelle. Die datenschutzrechtliche Einordnung,
das Zeitfenster beim Widerruf und die Einstellungen stehen in
[MCP-Server](MCP-Server).

---

## Datenaufbewahrung (Retention)

Der `retention`-Container purgt periodisch abgelaufene Daten:

| Variable | Standard | Wirkung |
|---|---|---|
| `RETENTION_ENABLED` | `true` | Retention-Läufe aktiv |
| `RETENTION_INTERVAL` | `3600` | Sekunden zwischen den Läufen |
| `RETENTION_POSITIONS_HOURS` | `24` | Live-Positionen älter als … löschen |
| `RETENTION_AUDIT_DAYS` | `365` | Audit-Log-Einträge älter als … löschen |
| `RETENTION_SHARE_LINKS_DAYS` | `30` | Widerrufene Share-Links älter als … löschen |
| `RETENTION_POSITION_TRAIL_DAYS` | `45` | Positionsverlauf und freigegebene Beiträge der Aktionsseiten älter als … löschen (Ausnahme: [Bilanz](#bilanz-der-aktionsseite)) |
| `RETENTION_VERBINDUNG_DAYS` | `14` | [Verbindungsprotokoll](#verbindungsprotokoll) älter als … löschen |
| `RETENTION_DEMO_LEADS_DAYS` | `180` | Kontaktangaben aus dem Demo-Start älter als … löschen |
| `RETENTION_EMAIL_SPERREN_DAYS` | `365` | Nach Rückläufern gesperrte Adressen … nach dem letzten Rückläufer wieder freigeben ([E-Mail-Versand](E-Mail-Versand)) |
| `RETENTION_FEEDBACK_DAYS` | `365` | Abgeschlossene [Meldungen](Meldungen) samt Bild … nach der letzten Bearbeitung löschen (`0` = nie; läuft im Backend, weil nur dort die Bilder liegen) |
| `RETENTION_OAUTH_TOKENS_GRACE_DAYS` | `30` | Rotierte und widerrufene MCP-Refresh-Tokens älter als … löschen |
| `RETENTION_OAUTH_CLIENTS_DAYS` | `7` | Verwaiste MCP-Registrierungen älter als … löschen |

Im selben Durchgang liest die Instanz das Absenderpostfach nach Rückläufern,
sofern ein IMAP-Zugang eingerichtet ist (siehe [E-Mail-Versand](E-Mail-Versand)).
Außerdem laufen zwei Aufgaben ohne eigene Variable: Abgelaufene
Demo-Sitzungen samt ihrer Daten werden gelöscht (Frist im Admin-Portal), und
für abgelaufene Sitzungen geht die einmalige Nachfrage-Mail raus (siehe
[Lizenz und Demo-Modus](Lizenz-und-Demo-Modus#nachfrage-nach-ablauf-der-sitzung)).
Die Kontaktangabe hält bewusst länger als die Sitzung — daran hängen Nachfrage
und ein etwaiges Vertriebsgespräch —, aber nicht dauerhaft; einzelne Kontakte
lassen sich im Admin-Bereich sofort löschen.

---

## Fahrtaufzeichnung

Optional und je Konvoi: Ein Planer oder Admin schaltet **Fahrt aufzeichnen** ein ([Konvoi-Planung](Konvoi-Planung#gefahrene-strecke-aufzeichnen)). Ohne diesen Schalter wird nichts gespeichert, und wer fährt, sieht den Hinweis „Fahrt wird aufgezeichnet" – eine stille Aufzeichnung gibt es nicht. Ein- und Ausschalten (auch über die KI-Schnittstelle, dann mit Quelle `mcp`), Löschen und eine geänderte Löschfrist stehen im Audit-Log. Ausgeschaltet wirkt es auf jedem Server der Instanz spätestens nach etwa einer Minute; Positionen, die in dieser Zeit ankommen, können noch gespeichert werden.

- **Was gespeichert wird:** je Fahrzeug Zeit, Breite und Länge (ausgedünnt: etwa alle 50 m oder bei einer Kursänderung, im Stand alle fünf Minuten), dazu Fahrzeugname und -farbe, ob die Position vom Tracker oder vom Telefon kam, und eine Kopie der geplanten Route samt Wegpunkten zum Zeitpunkt der Fahrt. Gespeichert wird nur, solange der Konvoi aktiv oder laufend ist (nachgereichte Tracker-Positionen noch bis 24 Stunden nach dem Abschluss).
- **Wie lange:** nach der Frist der Organisation (Org-Admin → GPS-Freigaben, 7 bis 730 Tage, Vorgabe 90), gezählt ab dem letzten Punkt der Fahrt. Admins können eine Aufzeichnung jederzeit löschen. Sie liegt in der Datenbank und damit im Backup und im Organisations-Export.
- **Wer sie sieht:** nur *Admin* und *Planer* der Organisation – in der Karte, als GPX und als PDF-Fahrtbericht. Beobachter, Fahrer, Fahrer-, Lese- und Share-Links sowie die KI-Schnittstelle kommen nicht an die Strecke heran. Die öffentliche Aktionsseite ist davon unabhängig (verzögert und vergröbert).

---

## Verbindungsprotokoll

Zur Fehlersuche hält die Instanz fest, warum von einem Fahrzeug keine Position kam ([Live-Tracking](Live-Tracking#verbindungsprotokoll-warum-keine-position-kam)). Es läuft immer mit, sobald ein Gerät über einen Fahrer-Link sendet.

- **Was gespeichert wird:** je Fahrzeug Zeitpunkt, Dauer und Stichwort (verbunden, getrennt, Lücke; von der Begleit-App: Übertragung begonnen oder beendet, App vorn oder im Hintergrund, App beendet, Ortung stumm, Freigabe fehlt), Betriebssystem und Fassung der App und ein Kürzel, das zwei Geräte im selben Konvoi unterscheidet. **Keine Koordinaten, kein Tempo, keine Angaben zu anderen Apps.**
- **Wie lange:** 14 Tage (`RETENTION_VERBINDUNG_DAYS`), mit dem Konvoi oder Fahrzeug früher. Es liegt im Backup und ohne das Gerätekürzel im Organisations-Export.
- **Wer es sieht:** nur *Admin* und *Planer* der Organisation. Beobachter, Fahrer, Links und die KI-Schnittstelle nicht.

> Aus den Einträgen lässt sich mittelbar ablesen, wann jemand die App offen hatte. Wer Beschäftigte oder Helfer damit fahren lässt, nennt das Protokoll in seiner Datenschutzinformation und nutzt es nur zur Fehlersuche, nicht zur Kontrolle.

---

## Backup & Restore

### Was gesichert werden muss

| Komponente | Volume | Inhalt |
|---|---|---|
| PostgreSQL | `…_postgres_data` | Benutzer, Orgs, Konvois, Fahrzeuge, Audit-Log, Einstellungen |
| Uploads | `…_logo_uploads` | Hochgeladene Branding-Logos |
| TLS / Caddyfile | `…_cert_uploads` | Persistierte Caddyfile + ggf. eigene Zertifikate |

> Nicht sicherungsbedürftig: `osm_data`, `gh_graph` (wird neu gebaut), `caddy_data` (ACME-Zertifikate werden neu ausgestellt).

### Backup

```bash
scripts/backup.sh
```

Erzeugt unter `./backups/<YYYYMMDD-HHMMSS>/` einen komprimierten `pg_dump`, die Volumes als `.tar.gz`, eine Kopie der Compose-Datei und `SHA256SUMS`. Konfiguration über `BACKUP_DIR` und `BACKUP_RETENTION_DAYS`.

**Cron (täglich 03:00):**

```cron
0 3 * * * /opt/convoyplan/scripts/backup.sh >> /var/log/convoyplan-backup.log 2>&1
```

> **Off-site:** Backups gehören zusätzlich verschlüsselt an einen zweiten Ort (`rsync`/`rclone`).

### Restore

```bash
scripts/restore.sh ./backups/20260603-030000
docker compose restart backend caddy
```

Das Skript ist **destruktiv** und verlangt zur Bestätigung die Eingabe `RESTORE`. Restore regelmäßig (z. B. vierteljährlich) auf einer separaten Instanz testen.

---

## Meldung an den Hersteller

Ist die Instanz online, meldet sie dem Lizenzserver des Herstellers Fassung,
Lizenz (nur Prüfsumme und ID) und je Organisation Name und Zahlen — **keine**
Personen, Positionen, Konvoi-, Fahrzeug- oder Ortsnamen, Demo-Organisationen nur
als Zahl. Was genau hinausging, steht unter **Admin** → **System** → **Lizenz**.
Abschalten und Einzelheiten: [Lizenz und Demo-Modus](Lizenz-und-Demo-Modus#meldung-an-den-hersteller).

Die Meldung ist mit einem Schlüsselpaar der Instanz signiert. Der private Teil
liegt verschlüsselt in `system_settings` (wie die MFA-Geheimnisse, also mit
`MFA_ENCRYPTION_KEY` bzw. `JWT_SECRET`). Nach einem Restore ohne die passende `.env`
ist er nicht lesbar. Er bleibt dann unverändert liegen, aber bis die richtige `.env`
da ist, gilt keine an ihn gebundene Lizenz, und die Instanz meldet sich nicht.
Sichern Sie die `.env` mit dem Backup.

---

## Verschlüsselung at-rest

ConvoyPlan verschlüsselt Anwendungsgeheimnisse selektiv (MFA-TOTP-Secrets via Fernet). Die **vollständige** Verschlüsselung im Ruhezustand erfolgt auf Infrastruktur-Ebene:

- **LUKS (Linux):** `/var/lib/docker` bzw. die darunterliegende Partition auf einem LUKS-Container ablegen — schützt alle Volumes transparent.
- **Cloud:** verschlüsselte Block-Volumes des Hosters nutzen.
- **Backups:** Zielverzeichnis auf verschlüsseltem Volume ablegen oder Archive vor Off-site-Transfer verschlüsseln (`age`/`gpg`).

Schlüsselverwaltung: `.env` enthält Klartext-Geheimnisse → Dateirechte `chmod 600`, LUKS-Passphrase nicht neben den Daten ablegen. `MFA_ENCRYPTION_KEY` wird aus `JWT_SECRET` abgeleitet, falls nicht gesetzt — bei Rotation von `JWT_SECRET` ohne eigenen Schlüssel werden bestehende MFA-Secrets unlesbar.

---

## Update-Integrität

Der Updater-Container ist die mächtigste Komponente der Installation: Er hält
den **Docker-Socket mit Schreibrecht** — anders lässt sich ein Container nicht
austauschen. Was er zieht und startet, läuft damit als root auf dem Host.

Bis zur Signaturprüfung entschied darüber allein ein **Tag** auf ghcr.io. Ein Tag
sagt nur: irgendjemand mit Schreibrecht auf die Registry hat ihn dorthin gesetzt.
Ein kompromittierter GitHub-Account oder ein gestohlenes Write-Token hätte damit
gereicht, um auf jeder Installation mit Auto-Update root zu bekommen.

### Wie es abgesichert ist

1. **Signiert in der CI.** `release.yml` und `nightly-images.yml` signieren jedes
   der sechs Images (`backend`, `frontend`, `graphhopper`, `updater`, `osmium`, `medien`)
   **keyless** mit [Sigstore/cosign](https://docs.sigstore.dev/). Die Identität
   ist der Workflow selbst — GitHub stellt ein OIDC-Token aus, Fulcio tauscht es
   gegen ein kurzlebiges Zertifikat. **Es gibt keinen privaten Schlüssel**, weder
   im Repository noch in einem Secret noch auf einem Rechner. Signiert wird der
   Digest, nicht der Tag.

2. **Geprüft vor dem Pull.** Der Updater ruft für jedes Ziel-Image
   `cosign verify` auf, bevor `docker compose pull` überhaupt startet. Akzeptiert
   wird nur eine Signatur, deren Zertifikat auf einen Workflow dieses
   Repositories und auf GitHubs OIDC-Aussteller zeigt.

3. **Fehlschlag heißt Stillstand, nicht Warnung.** Lässt sich auch nur ein Image
   nicht verifizieren, wird **nichts** gezogen und **nichts** neu gestartet. Die
   Installation läuft unverändert auf dem alten Stand weiter, und die Superadmins
   bekommen eine E-Mail („Update abgebrochen: Image-Signatur nicht
   verifizierbar"). Dasselbe gilt, wenn `cosign` im Updater-Image fehlt — es gibt
   keinen stillen Rückfall auf ungeprüftes Ziehen.

### Selbst nachprüfen

```bash
cosign verify \
  --certificate-identity-regexp '^https://github.com/RettTechSolutions/ConvoyPlan/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  ghcr.io/retttechsolutions/convoyplan/backend:latest
```

### Air-Gapped-Installationen

`cosign verify` braucht Zugang zu **Rekor** und **Fulcio** (sigstore.dev). Ohne
Internet kann die Signatur nicht geprüft werden. Dafür gibt es den Schalter:

```env
UPDATE_VERIFY_SIGNATURES=false
```

Das ist eine bewusste Entscheidung des Betreibers, kein automatischer Fallback:
Der Updater protokolliert bei jedem Lauf, dass er ungeprüft zieht. In einer
abgeschotteten Umgebung ist das vertretbar, weil die Images dort ohnehin nicht
von ghcr.io kommen — überall sonst gehört der Schalter auf `true`.

Ein Fork mit eigener Registry setzt stattdessen
`UPDATE_SIGNATURE_IDENTITY=^https://github.com/<org>/<repo>/`.

### Was das **nicht** abdeckt

Die Signatur beweist, dass ein Workflow *dieses Repositories* das Image gebaut
hat — nicht, dass der Inhalt gutartig ist. Wer Code nach `main` bringen kann,
bekommt weiterhin ein gültig signiertes Image. Die Signatur schließt den Weg
„Image direkt in die Registry schieben", nicht den Weg „bösartigen Code
mergen". Dagegen helfen Branch-Protection, Review-Pflicht für
`.github/workflows/` und `docker/updater/` sowie 2FA mit Hardware-Key auf der
Organisation.
