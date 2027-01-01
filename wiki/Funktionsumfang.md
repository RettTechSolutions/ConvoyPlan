# Funktionsumfang

Vollständige Feature-Übersicht von ConvoyPlan mit Umsetzungsstatus. Eine kompakte Zusammenfassung findet sich auf der [Startseite](Home); die Bedienung einzelner Funktionen ist im [Benutzerhandbuch](Benutzerhandbuch) beschrieben.

---

## 🗺️ Planung und Routing

| Funktion | Beschreibung | Status |
|---|---|---:|
| Karte | Interaktive OSM-Karte mit Planungsansicht, konfigurierbarer Kartenregion (Standard DACH-Fokusmaske: Deutschland, Österreich, Schweiz, Liechtenstein) und Hell-/Dunkel-Kartendesign | ✅ |
| Wegpunkte | Start, Ziel, Wegpunkte, Kontrollpunkte und technische Halte; jeder Punkt lässt sich per Knopf 🗺 oder Kontextmenü in einer Karten-App öffnen (auch Apple Maps), die Infoblase auf der Karte zeigt Art, Zeiten, Haltedauer und Halte-Vermerk ([Details](Konvoi-Planung#infoblase-am-wegpunkt)) | ✅ |
| Feste Abfahrtszeit | Einen Halt statt über Minuten über „weiter um 07:00“ festlegen; die Abfahrt bleibt stehen, die Haltezeit folgt aus der Ankunft, eine Ankunft danach steht als „zu spät“ in Liste und Zeitplan ([Details](Konvoi-Planung#wegpunkte-hinzufügen)) | ✅ |
| Abmarschzeit | Ist die Startzeit erreicht und der Konvoi noch in Planung, erinnert ein Hinweis Admins und Planer ans Aktivieren; je Konvoi zuschaltbar (Standard aus) aktiviert ihn der Server zur Startzeit selbst ([Details](Konvoi-Planung#konvoi-aktivieren-und-abschließen)) | ✅ |
| Punkte und Route ziehen | Wegpunkte, Start und Ziel auf der Karte verschieben; die Route wird danach neu berechnet, die Reihenfolge bleibt ([Details](Konvoi-Planung#wegpunkte-start-und-ziel-auf-der-karte-verschieben)) | ✅ |
| Rastplätze für Großfahrzeuge | Zu jedem empfohlenen Halt bis zu drei Autohöfe, Rastanlagen oder Lkw-Parkplätze auf den 30 km davor, an der Strecke und in Fahrtrichtung; „Hier halten“ legt den Halt an ([Details](Konvoi-Planung#rastplätze-für-großfahrzeuge)) | ✅ |
| Routenberechnung | GraphHopper-Routing über selbst gehosteten Dienst | ✅ |
| Durchfahrtsbeschränkungen | Unterführungen, Gewichts- und Achslastgrenzen sowie Lkw-Verbote (`hgv`, ab 3,5 t) und Zufahrtsbeschränkungen (`road_access`, Anlieger frei) werden nach dem größten Fahrzeug im Verband gemieden; was die Route trotzdem befährt, steht als Liste in Planung und Marschbefehl ([Details](Konvoi-Planung#lkw-verbote-und-zufahrtsbeschränkungen)) | ✅ |
| Unerreichbare Punkte | Findet das Routing keine Verbindung, nennt die Planung den Punkt, die Ursache (Höhe, Gewicht, Lkw-Verbot, Zufahrt, Kartengebiet) und eine Ausweichstelle; mit Sondergenehmigung lässt sich eine Ausnahme setzen, die nur die kürzeste Zufahrt freigibt ([Details](Konvoi-Planung#keine-route-gefunden-punkt-nicht-erreichbar)) | ✅ |
| Linksabbiegen über Gegenverkehr | Hinweis auf Stellen, an denen die Route von einer Nebenstraße links auf eine Hauptstraße abbiegt; einzelne Kreuzungen lassen sich gezielt meiden ([Details](Konvoi-Planung#linksabbiegen-über-gegenverkehr)) | ✅ |
| Autobahnbaustellen und -sperrungen | Nach jeder Routenberechnung werden die Meldungen der Autobahn GmbH gegen das breiteste und schwerste Fahrzeug und die geplante Durchfahrtszeit geprüft: zu enge Baustellen, gesperrte Fahrbahnen, Auf- und Abfahrten. Nur eine Warnung, die Route weicht nicht von selbst aus; steht auch in Marschbefehl und Roadbook ([Details](Konvoi-Planung#autobahn-baustellen-und-sperrungen)) | ✅ |
| Zeitplan | Automatische Ankunfts- und Abfahrtszeiten | ✅ |
| Marschgeschwindigkeiten | Separate innerörtliche und außerörtliche Geschwindigkeit | ✅ |
| Kraftstoffplanung | Fahrzeugdaten und Tankstellenabfrage entlang der Route | ✅ |

---

## 👥 Verwaltung und Zusammenarbeit

| Funktion | Beschreibung | Status |
|---|---|---:|
| Login | Registrierung und JWT-basierte Authentifizierung | ✅ |
| Onboarding-Tour | Geführte Spotlight-Tour hebt reale Bedienelemente direkt in der App hervor | ✅ |
| Fahrzeuge | CRUD für Einsatzfahrzeuge und Konvoirollen; Vorlagen mit Richtwerten für Pkw, Mini-Bus, 7,5 t, 16 t und 40 t ([Details](Fahrzeuge#vorlagen)) | ✅ |
| Marschverbände | CRUD für Konvois und zugeordnete Fahrzeuge | ✅ |
| Teilverbände | Sub-Convoys mit Parent-Konvoi | ✅ |
| Konvoi teilen | Unterwegs oder nachträglich in Gruppen mit eigenem Ziel, der Fahrer-Link gilt weiter ([Details](Konvoi-Planung#konvoi-teilen)) | ✅ |
| Gruppen zusammenführen | Eine Gruppe in einem Schritt zurückholen, auch während der Fahrt: mit Treffpunkt, neuem Ziel und wahlweise der alten Marschfolge; eine Stunde lang rückgängig zu machen ([Details](Konvoi-Planung#gruppen-wieder-zusammenführen)) | ✅ |
| Teilungen planen | Teilungs- und Treffpunkt vor der Abfahrt festlegen, mit Strecke und Zeitplan je Gruppe samt Wartezeit am Treffpunkt; unterwegs fragt ConvoyPlan nach oder teilt und führt zusammen auf Wunsch automatisch (je Konvoi, Standard aus) ([Details](Konvoi-Planung#teilungen-schon-vor-der-abfahrt-planen)) | ✅ |
| Mandanten | Organisationen mit Mitgliederverwaltung | ✅ |
| Multi-Tenancy | Org-Code-Slug, org-spezifische Login-Seite, Branding und Datenisolation pro Org | ✅ |
| Rollen | Admin, Planer, Fahrer und Beobachter | ✅ |
| MFA / TOTP | Zwei-Faktor-Authentifizierung per TOTP, einrichtbar in Planung (Konto), Org-Admin und Admin-Portal | ✅ |
| Passkeys | Anmeldung per WebAuthn (Fingerabdruck, Gesichtserkennung, Geräte-PIN, Sicherheitsschlüssel) ohne Passwort | ✅ |
| Hinweis auf den zweiten Faktor | Konten ohne Passkey und ohne TOTP bekommen nach dem Login den Dialog „Konto absichern“; „Später erinnern“ stellt ihn für sieben Tage zurück, nie im Einsatz und nie bei Demo-Konten ([Details](Sicherheit-und-Datenschutz#hinweis-auf-den-zweiten-faktor)) | ✅ |
| SMTP-Dienst | Passwort-E-Mails direkt aus dem Admin-Panel versenden | ✅ |
| E-Mail-Prüfung | Adressen werden beim Anlegen von Konten, bei Einladungen und beim Demo-Start auf Zustellbarkeit geprüft (Tippfehler-Vorschlag, Wegwerf-/Beispieldomains, Domain ohne Mailserver); Rückläufer werden per IMAP gelesen und die Adresse gesperrt ([Details](E-Mail-Versand)) | ✅ |
| Tracking-Links | Freigabe ohne Login als **Viewer** (nur ansehen) oder **Fahrer** (darf ohne Konto ein Fahrzeug wählen und Position/Status senden), optional passwortgeschützt, einzeln widerrufbar mit Zugriffszähler, als QR-Code anzeigbar/druckbar zur Weitergabe an Mitfahrer | ✅ |
| Branding | Eigenes App-Logo, Farben und Name über Admin-UI konfigurierbar | ✅ |
| Leitstellen | Leitstellen und Kanalwechselpunkte entlang der Route | ✅ |
| Org-Leitstellen | Org-eigene Leitstellen und Anpassungen globaler (Rufgruppen, Gebiet) mit Vorschlags-/Freigabe-Workflow, Übersichtskarte und Auswahl fertiger Verwaltungsgrenzen (Kreise/kreisfreie Städte in DE, Bezirke in AT, Kantone in CH/LI) | ✅ |
| Leitstellen-Katalog | Selbst gehostete Instanzen holen den gepflegten Leitstellenbestand vom Hosting-Server (täglich oder auf Knopfdruck), melden Konflikte statt sie still aufzulösen und reichen eigene Leitstellen als Vorschlag ein; nur mit gültiger, an die Instanz gebundener Lizenz, jeder Stand signiert und vor der Übernahme geprüft ([Details](Benutzerhandbuch#zentraler-leitstellen-katalog-selbst-gehostete-instanzen)) | ✅ |
| Kartengebiet je Organisation | Der Superadmin schaltet je Organisation die Länder frei, in denen sie planen darf; Routen, Wegpunkte, Adresssuche und Leitstellenliste bleiben im Gebiet, der Org-Admin sieht es im Reiter *Kartengebiet* ([Details](Lizenz-und-Demo-Modus#kartengebiet-je-organisation)) | ✅ |
| Aktive Nutzer | Anzeige in der Planung, wer aus der eigenen Organisation gerade online ist (ohne Superadmins, in der Demo ausgeblendet) | ✅ |
| API-Schlüssel | Org-gebundene API-Keys für programmatischen Zugriff (Admin-Panel) | ✅ |

---

## 📡 Live und Export

| Funktion | Beschreibung | Status |
|---|---|---:|
| Live-Tracking | Positionsupdates per REST und WebSocket | ✅ |
| Fahrzeugstatus | Geplant, unterwegs, angekommen, technischer Halt (drei Dringlichkeitsstufen) und Ausfall/Störung (zwei Schweregrade), je mit optionaler Bemerkung | ✅ |
| Mannschaftsstärke | Besatzung meldet Führer/Unterführer/Mannschaften je Fahrzeug (Notation 0/1/8//9), die Führung trägt auch Funkmeldungen nach; Verbandsstärke als Summe, Abgleich mit geplanter Sollstärke ([Details](Live-Tracking)) | ✅ |
| Betriebsstofflage | Besatzung meldet Füllstand, Verbrauch und Tankvolumen (bei E-Fahrzeugen Ladestand und kWh-Reichweite), die Führung trägt auch Funkmeldungen nach; Anzeige mit Reichweite je Fahrzeug, ab 25 % hervorgehoben ([Details](Live-Tracking)) | ✅ |
| Alarmierung | Technischer Halt und Ausfall lösen bei allen verbundenen Clients Banner, Ton und Vibration aus, auch im Fahrer-Link; Signal (Ton, Vibration, aus) je Gerät wählbar, Systembenachrichtigung bei verdeckter Seite, Alarmprotokoll der letzten Meldungen. Die Quittung läuft über den Server, sodass auch die meldende Besatzung sieht, ob und von wem quittiert wurde ([Details](Live-Tracking#alarme-einschalten)) | ✅ |
| Streckenmeldungen | Erreichte Wegpunkte und Leitstellenwechsel werden aus der auf die Route projizierten Konvoiposition angekündigt (Spitze erreicht / Verband vollständig passiert) | ✅ |
| Abbiegehinweise | Nächstes Manöver ab der eigenen Position im Fahrer-Link, alle Anweisungen mit Kilometrierung im Seitenmenü-Reiter „Route" (Stand ab Verbandsspitze) | ✅ |
| Fahrzeugbelegung | Ein Fahrzeug sendet je Konvoi nur von einem Gerät gleichzeitig — serverseitig durchgesetzt für Fahrer-Link, Begleit-App und angemeldetes Tracking; die Begleit-App kann ein zweites Telefon als GPS-Reserve anmelden („belegt (2 Geräte)") ([Details](Live-Tracking#ein-fahrzeug-ein-gerät)) | ✅ |
| Restroute | Live-Karten zeigen nur die Strecke, die noch vor dem eigenen Fahrzeug (sonst vor dem Schluss des Verbands) liegt; im Fahrer-Link wahlweise nur bis zum nächsten Wegpunkt ([Details](Live-Tracking#nur-die-strecke-die-noch-vor-einem-liegt)) | ✅ |
| Fahrtaufzeichnung | Pro Konvoi zuschaltbar: gefahrene Strecke jedes Fahrzeugs als Kartenebene neben der Route, die zur Fahrt galt, mit Abweichungen, Halten und Lücken; Export als GPX und PDF-Fahrtbericht, Löschfrist je Organisation (Vorgabe 90 Tage) ([Details](Konvoi-Planung#gefahrene-strecke-aufzeichnen)) | ✅ |
| Kartenansicht der Begleit-App | Reiter „Karte“ in der Begleit-App, nur lesend über `/track/<slug>/karte` – belegt kein Fahrzeug und sendet nichts; Wegpunkte, Fahrzeuge und jede andere Stelle lassen sich in Apple Karten oder Google Maps öffnen ([Details](Live-Tracking#die-karte-in-der-begleit-app)) | ✅ |
| Update-Hinweis in der Begleit-App | Die App weist auf eine neuere Fassung hin, nie während einer Übertragung; sie fragt dafür nur ihre Instanz, abschaltbar mit leerem `COMPANION_FASSUNG_URL` ([Details](Live-Tracking#update-hinweis-in-der-begleit-app)) | ✅ |
| Fähre und Autozug | Ohne GPS an Bord zeigen Tracking-Ansicht, Fahrer- und Lese-Link sowie die Karte der Begleit-App die Fahrzeuge geschätzt nach Fahrplan; keine Funkstille an Bord, Hinweis bei überfälliger Ankunft ([Details](Live-Tracking#auf-fähre-und-autozug)) | ✅ |
| Verspätungsprognose | Der Zeitplan rechnet ab der Position des vordersten Fahrzeugs weiter, mit Haltezeiten, festen Abfahrten und Fähren, und nennt je Wegpunkt und fürs Ziel eine eigene Ankunftszeit ([Details](Live-Tracking#zeitplan-und-verspätungsprognose)) | ✅ |
| Verbindungsüberwachung | Anwendungs-Heartbeat erkennt eine still abgerissene Mobilfunkverbindung binnen Sekunden und meldet sie im Klartext | ✅ |
| Verbindungsprotokoll | Admins und Planer sehen je Fahrzeug, wann es über den Fahrer-Link verbunden war, wann Positionen ausblieben und warum; Angaben vom Telefon selbst liefert die Begleit-App in einer aktuellen Fassung. Ohne Orte, nach 14 Tagen gelöscht ([Details](Live-Tracking#verbindungsprotokoll-warum-keine-position-kam)) | ✅ |
| Kartenbedienung | Frei drehbare Karte mit Norden-Rückstellung, Fahrtrichtungs-Modus und Folgen des eigenen Fahrzeugs; Richtungspfeile bleiben zur echten Fahrtrichtung ausgerichtet | ✅ |
| Wetter | Integration über Open-Meteo ohne API-Key | ✅ |
| Sperrungen | Sperrungen und Baustellen aus Overpass API (lange Routen abschnittsweise, Antworten zwischengespeichert), Autobahn-API (bund.dev), offenen regionalen Feeds (MobiData BW, Berlin VIZ) und optional DATEX-II/mobilithek, entlang der gesamten Route | ✅ |
| Verkehrslage | Live-Fließgeschwindigkeit/Stau über HERE oder TomTom entlang der Route (optionaler API-Key pro Installation) | ✅ |
| PDF | Marschbefehl als PDF | ✅ |
| Roadbook | Übersichtskarte und alle Navigationsanweisungen mit Kilometrierung und Planzeiten als PDF zum Ausdrucken | ✅ |
| GPX / JSON | Export und Import für Navigation, Dokumentation und Weiterverarbeitung | ✅ |
| Aktionsseite | Konvois öffentlich zeigen, mindestens eine Stunde verzögert und an Halten versetzt, erst ab dem Aktivieren des Konvois; Fotos und Videos von unterwegs per QR-Code im Browser ([Foto-Link](Foto-Link)), dazu Links per Telegram oder WhatsApp ([Details](Aktionsseite)) | ✅ |
| Bilanz der Aktionsseite | Nach der Rückkehr zeigt dieselbe Adresse Kilometer, Lkw, Länder, Tage, eigene Zahlen und ausgewählte Fotos; ConvoyPlan schlägt vor, der Org-Admin prüft und veröffentlicht ([Details](Aktionsseite#bilanz-nach-der-rückkehr)) | ✅ |
| Private Freigabekarten | Je Aktionsseite zuschaltbar (Standard aus): Die Presse bekommt wartende Beiträge aus Foto-Link und WhatsApp als Karte mit Bild und Knöpfen im Privatchat mit dem Telegram-Bot ([Details](Telegram-Presse-Freigabe#private-karten-foto-link-und-whatsapp)) | ✅ |
| Presse-Link | Die Pressestelle gibt Beiträge im Browser frei, verschiebt sie frei auf der gefahrenen Strecke und löscht einzelne Bilder — ohne Konto und ohne Telegram; Hinweis per Mail ohne den Link selbst ([Details](Presse-Link)) | ✅ |
| PWA | Installierbare Web-App mit Tile-Caching | ✅ |
| Native Wrapper | Capacitor-Konfiguration für Android und iOS | ✅ |

---

## ⚙️ Betrieb und Administration

| Funktion | Beschreibung | Status |
|---|---|---:|
| Setup-Wizard | Ersteinrichtung per Browser ohne SSH-Zugang (4 Schritte inkl. Branding) | ✅ |
| Admin-Bereich | Benutzer- (inkl. optionalem Vor-/Nachname), Leitstellen- und Branding-Verwaltung | ✅ |
| Auto-Updater | Git-Polling-Container aktualisiert die Instanz automatisch bei neuem Commit | ✅ |
| Update-Status | Admin-UI zeigt Deploy-SHA und GitHub-Stand; manueller Trigger per Button | ✅ |
| Update-Kanal | Umschaltbar zwischen „Stable" (nur veröffentlichte Releases), „Beta" (nummerierte Vorabversionen / Release-Kandidaten) und „Nightly" (jeder Commit auf `main`) im Admin-Bereich — auch bei image-basierten Installationen | ✅ |
| Update-Modus | „Automatisch" installiert Updates selbstständig; „Benachrichtigen" verschickt nur eine E-Mail an Superadmins, Installation erfolgt manuell; optionale Bestätigungs-Mail nach automatischer Installation | ✅ |
| Live-Update-Log | Echtzeit-Ausgabe des Updater-Prozesses im Browser via SSE | ✅ |
| GitHub-Token in UI | Optionaler `GITHUB_TOKEN` gegen das Rate-Limit der GitHub-API, in der Admin-UI ohne Neustart setzbar | ✅ |
| Kartenregion wechseln | Kartenregion im laufenden Betrieb wechseln (Admin → System) mit Vorabschätzung von Speicher-, Platten- und Zeitbedarf und Live-Fortschritt, ohne nennenswerten Routing-Ausfall; seit `2026.5.0` mehrere Geofabrik-Regionen zu einer Karte kombinierbar, damit Routen auch über Landesgrenzen funktionieren | ✅ |
| Demo-Modus | Ohne Lizenzschlüssel: Lesezugriff uneingeschränkt, Schreibzugriff gesperrt (HTTP 402) | ✅ |
| Lizenzaktivierung | Schlüsseleingabe und Instanz-UUID im Admin-Bereich „System"; Cache-Reset ohne Neustart | ✅ |
| Backup / Restore | `scripts/backup.sh` und `scripts/restore.sh` für DB-Dump und Volumes inkl. Prüfsummen und Retention | ✅ |
| Sicherung im Portal | Karte „Sicherung“ unter Admin → System: letzter Lauf, Zustand und „Jetzt sichern“; Sicherung einbinden, Verzeichnis wechseln, Uhrzeit und Aufbewahrung festlegen und Skripte aktualisieren ohne Terminal. Ein Update wartet, bis ein laufendes Backup fertig ist. Kein Download und keine Wiederherstellung im Portal — das bleibt `restore.sh` auf dem Host ([Details](Installation-und-Setup#sicherung-im-portal-einrichten)) | ✅ |
| Wiederherstellungspunkte | Nächtlicher Stand je Organisation (Konvois, Wegpunkte, Routen, Fahrzeuge, 14 Tage); Org-Admins holen im Reiter *Wiederherstellung* gelöschte Konvois und Fahrzeuge zurück, ohne Bestehendes anzufassen ([Details](Benutzerhandbuch)) | ✅ |
| HTTPS-Zertifikat | TLS-Modus (Let's Encrypt oder interne CA) im Portal unter Admin → System änderbar; die Karte zeigt das tatsächlich ausgelieferte Zertifikat | ✅ |
| Weitere Namen | Instanz zusätzlich unter IP, `.local`-Namen oder zweiter Domain erreichbar (`ADDITIONAL_HOSTS`, `--additional-hosts`) | ✅ |
| Kopie außer Haus | Jede fertige Sicherung verschlüsselt (rclone crypt) an ein oder mehrere Ziele — 29 Vorlagen, u. a. S3 (mit Object Lock unlöschbar für die Sperrfrist), Backblaze B2, Google Cloud Storage, Azure Blob, Google Drive, Dropbox, OneDrive (auch ohne Firmenkonto per Token), Box, pCloud, MEGA, WebDAV, SFTP, SMB und FTP. Angelegt, pausiert und geändert im Portal oder mit `scripts/offsite-einrichten.sh` am Server; Änderungen an Zugangsdaten verlangen erneutes Anmelden, greifen erst nach 24 h und gehen per Mail an alle Superadmins ([Details](Installation-und-Setup#kopie-außer-haus)) | ✅ |
| Deinstallation | `uninstall.sh` / `uninstall.ps1` räumen ab, was der Installer anlegt; Daten und Backups bleiben ohne ausdrückliche Option | ✅ |
| Host-Watchdog | systemd-Timer räumt verwaiste Updater-Container auf und startet einen fehlenden oder beendeten Updater neu | ✅ |
| Image-Aufräumer | systemd-Timer entfernt täglich ungenutzte Docker-Images, die älter als 7 Tage sind | ✅ |
| Systemübersicht | Admin-Reiter mit Hardware-, Container-, Platten- und Portalnutzungskennzahlen sowie offenen Live-Verbindungen, live und im Verlauf; jede Stichprobe trägt die Kennung des Servers (`NODE_ID`) | ✅ |
| System-API-Keys | Nicht ablaufende, nur lesende API-Keys für eigenes Monitoring (Admin → API-Keys, Geltungsbereich *System*) | ✅ |
| PRTG-Anbindung | `GET /api/admin/system/prtg` liefert die Systemkennzahlen im Kanalformat des Sensortyps „HTTP Data Advanced" | ✅ |
| Öffentliche Statusseite | `/status` ohne Login: grobkörniger Funktionsstatus je Kernbereich, aktualisiert sich automatisch | ✅ |
| Fehler- und Wunschmeldungen | Melde-Knopf in der Anwendung (Planung und Org-Admin) mit Bildschirmfoto — aufnehmen, einfügen oder Datei wählen; Auswertung im Adminportal unter *Meldungen* mit Kennzahlen, Filtern, Status und Priorität; auch aus der Begleit-App ohne Konto. Abgeschlossene Meldungen werden nach zwölf Monaten samt Bild gelöscht ([Details](Meldungen)) | ✅ |
| KI-Schnittstelle (MCP) | Konvois, Fahrzeuge, Wegpunkte, Routen und Status über einen Model-Context-Protocol-Server für KI-Programme; standardmäßig aus, Zugriff nur nach ausdrücklicher Zustimmung eines Benutzers, gedeckelt durch dessen Rolle, ohne jede Löschmöglichkeit ([Details](MCP-Server)) | ✅ |

---

## 🔐 Sicherheit und Datenschutz

| Funktion | Beschreibung | Status |
|---|---|---:|
| Brute-Force-Schutz | Rate-Limiting auf Login, MFA-Verify und Passwort-Reset (HTTP 429) | ✅ |
| Passwort-Policy | Mind. 10 Zeichen mit Buchstaben + Ziffern, Abgleich gegen Have-I-Been-Pwned | ✅ |
| JWT-Revocation | `token_version` entzieht alle Tokens bei Passwort-/MFA-Reset | ✅ |
| MFA at-rest | TOTP-Secrets mit Fernet verschlüsselt gespeichert | ✅ |
| CORS-Lockdown | In Produktion auf die eigene App-Origin beschränkt | ✅ |
| CSP & Security-Header | Content-Security-Policy (Report-Only/Enforce) plus HSTS, X-Content-Type-Options u. a. über Caddy | ✅ |
| Audit-Log | Append-only Protokoll sicherheitsrelevanter Ereignisse für Superadmins | ✅ |
| Datenexport (DSGVO Art. 15) | `GET /api/admin/users/{id}/export` liefert alle personenbezogenen Daten als JSON | ✅ |
| Datenlöschung (DSGVO Art. 17) | Löscht den Benutzer und pseudonymisiert den Audit-Trail | ✅ |
| Retention | `retention`-Container purgt Live-Positionen, Audit-Log und Share-Links nach Frist | ✅ |
| security.txt | Vulnerability-Disclosure-Kontakt unter `/.well-known/security.txt` | ✅ |
| Dependency-Scanning | Dependabot + CI-Job (`pip-audit`, `npm audit`) | ✅ |

> Details zu Härtung, Audit-Log, DSGVO und Backup/Restore: **[Sicherheit und Datenschutz](Sicherheit-und-Datenschutz)**.

---

## Roadmap-Ideen

Bereits umgesetzt:

- ~~Import vorhandener GPX-/GeoJSON-Routen~~ ✅ (seit 0.5.0)
- ~~CI-Pipeline für Backend-Tests, Frontend-Checks und Docker-Builds~~ ✅ (seit 0.4.0)
- ~~Demo-Modus und Lizenzaktivierung über Admin-UI~~ ✅ (seit 0.5.1)
- ~~Multi-Tenancy mit Org-Code-Slug und org-spezifischem Branding~~ ✅ (seit 0.8.5)
- ~~MFA / TOTP-Zwei-Faktor-Authentifizierung~~ ✅ (seit 0.8.5)
- ~~SMTP-Dienst für Passwort-E-Mails~~ ✅ (seit 0.8.5)
- ~~Security-Härtung (Brute-Force-Schutz, Passwort-Policy, JWT-Revocation, CSP)~~ ✅ (seit 1.0.0)
- ~~Security-Audit-Log sicherheitsrelevanter Ereignisse~~ ✅ (seit 1.0.0)
- ~~DSGVO-Werkzeuge (Datenexport/-löschung) und Datenaufbewahrung~~ ✅ (seit 1.0.0)
- ~~Backup-/Restore-Skripte~~ ✅ (seit 1.0.0)
- ~~Org-eigene Leitstellen mit Vorschlags-Workflow~~ ✅ (seit 1.0.0)
- ~~Benachrichtigungen bei Verzögerungen und beim Erreichen von Wegpunkten/Leitstellenwechseln~~ ✅ (seit `2026.1.1`)
- ~~Verkehrsdaten aus mehreren Quellen inkl. Live-Verkehrslage~~ ✅ (`2026.1.1` – `2026.2.2`)
- ~~Kartenregion im laufenden Betrieb wechseln und aus mehreren Regionen zusammensetzen~~ ✅ (seit `2026.4.0` / `2026.5.0`)

Geplant:

- Audit-Log für fachliche Änderungen an Marschbefehlen und Konvois.
- Offline-First-Synchronisation für mobile Nutzung.
- Erweiterte Einsatzdokumentation und Einsatznachbereitung.
