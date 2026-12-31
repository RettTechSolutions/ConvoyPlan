# API-Dokumentation

Die vollständige OpenAPI-Dokumentation wird automatisch von FastAPI bereitgestellt:

- **Swagger UI:** `/docs`
- **ReDoc:** `/redoc`
- **OpenAPI JSON:** `/openapi.json`

Lokal (Dev) sind sie unter `http://localhost:8000/docs` erreichbar.

> **Produktion:** `/docs`, `/redoc` und `/openapi.json` sind standardmäßig **deaktiviert (404)**.
> Mit `DOCS_API_KEY=<geheim>` lassen sie sich per API-Key absichern; mit `ENABLE_DOCS=true`
> werden sie offen freigegeben (nur für Dev/intern).
>
> **Anmeldung im Browser:** `/docs/login` aufrufen, Key eingeben, absenden. Das Backend setzt
> ein HttpOnly-Cookie (8 Stunden), danach laden `/docs`, `/redoc` und `/openapi.json` nahtlos.
> Wer `/docs` ohne gültiges Cookie aufruft, bekommt `401` mit demselben Formular im Rumpf.
>
> **Programmatisch:** Header `X-API-Key: <geheim>`.
>
> Ein `?key=…` im Query-String wird **nicht** akzeptiert (401). Query-Parameter landen im
> Access-Log des Reverse Proxy, in der Browser-History und ggf. im `Referer` — für ein
> Geheimnis der falsche Transportweg.

---

## Zugangswege im Überblick

ConvoyPlan kennt **vier voneinander unabhängige Credentials**. Welches du brauchst,
hängt vom Endpunkt ab — die Tabelle nennt jeweils den kürzesten Weg.

| Zugangsweg | Wie mitgeben | Gilt für | Woher |
|---|---|---|---|
| **Bearer-Token (JWT)** | `Authorization: Bearer <token>` | alle geschützten Endpunkte | `POST /api/auth/login` |
| **Org-API-Key** | `X-API-Key: cvp_…` | organisationsbezogene Endpunkte (siehe [Matrix](#welche-endpunkte-akzeptieren-einen-org-api-key)) | Superadmin-Portal → Reiter **API-Keys** |
| **System-API-Key** | `X-API-Key: cvp_…` | nur lesende Endpunkte der [Systemübersicht](#systemübersicht-superadmin) | Superadmin-Portal → **API-Keys** → Geltungsbereich *System* |
| **Freigabe-Token** | Teil der URL | `/api/convoys/share/{token}`, `/api/track/{slug}` | Freigabelink je Konvoi |
| **Docs-Key** | `X-API-Key: <DOCS_API_KEY>` oder Anmeldung über `/docs/login` | nur `/docs`, `/redoc`, `/openapi.json` | Umgebungsvariable `DOCS_API_KEY` |
| **MCP-Zugang (OAuth 2.1)** | `Authorization: Bearer <token>` | ausschließlich `/mcp` | Zustimmung eines Benutzers, siehe [MCP-Server](MCP-Server) |

> ⚠️ **MCP-Zugang ≠ Bearer-Token.** Beide reisen als `Authorization: Bearer …`, sind
> aber strikt getrennt: Ein MCP-Token trägt einen eigenen Typ und wird an jedem
> REST-Endpunkt abgewiesen — und umgekehrt öffnet ein Login-Token `/mcp` nicht.
> Die Schnittstelle ist standardmäßig abgeschaltet; siehe [MCP-Server](MCP-Server).

> ⚠️ **Docs-Key ≠ Org-API-Key.** Beide reisen im Header `X-API-Key`, haben aber nichts
> miteinander zu tun: Der Docs-Key ist eine Instanz-Umgebungsvariable und öffnet
> ausschließlich die Swagger-/ReDoc-Oberfläche. Ein Org-API-Key funktioniert dort nicht —
> und umgekehrt öffnet der Docs-Key keinen einzigen Datenendpunkt.

Ohne Credential erreichbar sind nur: `GET /health`, `GET /api/version`,
`GET /api/status`, `GET /api/status/public`, `GET /api/setup/status`,
`GET /api/license/mode`, `GET /api/branding/org/{slug}` sowie die
Freigabe-/Track-Routen.

---

## Authentifizierung mit Bearer-Token

### Token erhalten

```http
POST /api/auth/login
Content-Type: application/json

{
  "email": "benutzer@example.com",
  "password": "passwort",
  "org_slug": "jpbg"
}
```

`org_slug` steuert den Geltungsbereich des Tokens:

- **mit `org_slug`** → Token gilt *innerhalb dieser Organisation*, mit der Rolle aus der
  Mitgliedschaft. Das ist der Normalfall für Kolonnen, Fahrzeuge und Tracking.
- **ohne `org_slug`** → Superadmin-Token ohne Org-Bindung. Nur damit erreichst du
  `/api/admin/**` inklusive der [Systemübersicht](#systemübersicht-superadmin).

Antwort:

```json
{
  "access_token": "eyJ...",
  "token_type": "bearer"
}
```

Der Token läuft nach `JWT_EXPIRE_MINUTES` ab (Standard: **7 Tage**). Er wird ungültig,
sobald das Passwort geändert oder das Konto zurückgesetzt wird (Token-Versionierung).

### Mit aktivierter MFA

Ist für das Konto TOTP aktiv, liefert `/api/auth/login` **kein** `access_token`, sondern
eine Zwischenstufe:

```json
{ "mfa_required": true, "mfa_token": "eyJ..." }
```

Diese gegen `POST /api/auth/mfa/verify` mit `{"mfa_token": "…", "code": "123456"}`
eintauschen — erst diese Antwort enthält das `access_token`. Der `mfa_token` allein
öffnet keinen einzigen Endpunkt.

```bash
TOKEN=$(curl -s -X POST https://web.convoyplan.de/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"…"}' | jq -r .access_token)

curl -H "Authorization: Bearer $TOKEN" https://web.convoyplan.de/api/admin/system/overview
```

---

## Authentifizierung mit Org-API-Key

API-Keys sind für **Fremdsysteme** gedacht, die dauerhaft und ohne Benutzerkonto auf die
Daten *einer* Organisation zugreifen — Leitstellen-Anbindung, Dashboard, Skript.

Anlegen im Superadmin-Portal unter **Admin → API-Keys**: Organisation wählen, Name,
Rolle und optionales Ablaufdatum vergeben. Der Klartext wird **genau einmal** angezeigt
(gespeichert wird nur ein bcrypt-Hash) — geht er verloren, muss ein neuer Key her.

**Format:** `cvp_<prefix>_<secret>` — der `prefix` (8 Hex-Zeichen) ist der öffentliche
Nachschlage-Teil und taucht in Portal und Audit-Log auf, das `secret` nie.

```bash
curl -H "X-API-Key: cvp_a1b2c3d4_xxxxxxxx" https://web.convoyplan.de/api/convoys/
```

Eigenschaften:

- Der Key handelt **im Namen des Org-Eigentümers**, aber **immer mit seiner konfigurierten
  Rolle** — auch auf Objekten, die dem Eigentümer selbst gehören. Ein `beobachter`-Key
  kann also nichts ändern, egal wem die Kolonne gehört.
- Wird gleichzeitig ein Bearer-Token gesendet, **gewinnt der API-Key**.
- `last_used_at` wird höchstens alle 5 Minuten fortgeschrieben (ein Schreibzugriff pro
  Request wäre zu teuer) — der Wert ist also grob, nicht sekundengenau.
- Widerrufen wirkt sofort; abgelaufene und widerrufene Keys liefern `401`.

### Welche Endpunkte akzeptieren einen Org-API-Key?

| Bereich | `X-API-Key` | Anmerkung |
|---|---|---|
| `/api/convoys/` — Kolonnen, Fahrzeugzuordnung, Wegpunkte, Teilverbände | ✅ | Rolle des Keys wird durchgesetzt |
| `/api/vehicles/**` | ✅ | ab `planer` schreibend |
| `/api/org/leitstellen/**` | ✅ | |
| `/api/org/branding` | ✅ | |
| Routing, Export/Import, Tankstellen (`/calculate-route`, `/export/*`, …) | ❌ | nur Bearer-Token |
| Tracking und Positionen (`/positions`, `/status`) | ❌ | nur Bearer-Token |
| Freigabelinks (`/share-links`) | ❌ | nur Bearer-Token |
| `/api/organizations/**`, `/api/users/**` | ❌ | nur Bearer-Token |
| `/api/admin/**` inkl. Systemübersicht | ❌ | nur Superadmin-Token |

Ein Org-API-Key auf einem Endpunkt, der keinen akzeptiert, führt zu `401` — nicht zu
einem stillen Fallback auf anonymen Zugriff.

---

## Authentifizierung mit System-API-Key

Ein **System-API-Key** gehört keiner Organisation. Er öffnet ausschließlich die
**lesenden** Endpunkte der Systemübersicht (`GET /api/admin/system/…`) und sonst nichts —
gedacht für Monitoring, Dashboards oder ein Skript, das die Kennzahlen dauerhaft abholen
soll, ohne dass ein Benutzer-Token nach sieben Tagen abläuft.

Anlegen im Superadmin-Portal unter **Admin → API-Keys**, im Auswahlfeld
**Geltungsbereich** den Eintrag *System (instanzweit, nur lesen)* wählen. Format,
einmalige Klartext-Anzeige, Ablauf und Widerruf verhalten sich wie bei Org-Keys; eine
Rolle gibt es nicht, weil es nichts zu schreiben gibt.

```bash
curl -H "X-API-Key: cvp_a1b2c3d4_xxxxxxxx" \
  https://web.convoyplan.de/api/admin/system/overview
```

Die Trennung gilt in beide Richtungen und ist bewusst hart:

- Ein **Org-Key** auf `/api/admin/system/…` → `403`. Die Kennzahlen umfassen die ganze
  Instanz, also alle Mandanten — ein Key, der einer Organisation gehört, darf sie nicht
  sehen.
- Ein **System-Key** auf Kolonnen, Fahrzeuge oder anderen Organisationsdaten → `403`.
- `POST /api/admin/system/sample` verändert den Zustand und bleibt Superadmins
  vorbehalten — ein System-Key erhält dort `401`.
- Alle übrigen `/api/admin/**`-Endpunkte bleiben ebenfalls Superadmins vorbehalten.

Verwaltet werden die Keys über diese Endpunkte (Superadmin-Token erforderlich):

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/admin/system-api-keys` | System-Keys auflisten |
| `POST` | `/api/admin/system-api-keys` | System-Key anlegen (`name`, optional `expires_at`) |
| `DELETE` | `/api/admin/system-api-keys/{key_id}` | System-Key widerrufen |

---

## Rollen im API-Kontext

Dieselbe Hierarchie gilt für Benutzer-Mitgliedschaften und für API-Keys:

| Rolle | Lesen | Position/Status melden | Anlegen & Ändern | Löschen |
|---|---|---|---|---|
| `beobachter` | ✅ | ❌ | ❌ | ❌ |
| `fahrer` | ✅ | ✅ | ❌ | ❌ |
| `planer` | ✅ | ✅ | ✅ | ❌ |
| `admin` | ✅ | ✅ | ✅ | ✅ |

Reicht die Rolle nicht, antwortet die API mit `403` und dem Text
`Insufficient role: requires <rolle>`. Ausführlich: **[Rollen & Berechtigungen](Rollen)**.

---

## Statuscodes und Fehler

| Code | Bedeutung | Typische Ursache |
|---|---|---|
| `401` | nicht authentifiziert | Token fehlt/abgelaufen, Key ungültig, widerrufen oder abgelaufen; auch: Credential am falschen Endpunkt |
| `402` | Demo-Modus | schreibender Zugriff ohne gültige Lizenz (siehe unten) |
| `403` | authentifiziert, aber nicht berechtigt | Rolle zu niedrig, keine Org-Mitgliedschaft, Superadmin nötig, Konto deaktiviert |
| `404` | nicht gefunden | Objekt existiert nicht — oder gehört einer anderen Organisation |
| `422` | Validierungsfehler | fehlende/ungültige Felder (FastAPI-Standardformat) |
| `429` | Drosselung | Rate-Limit oder Stundenkontingent erschöpft — `Retry-After` beachten |

Fehlerantworten haben durchgängig die Form `{"detail": "…"}`; im Demo-Fall zusätzlich
`"demo_mode": true`.

### Drosselung im Detail

**Rate-Limits** (pro IP, gleitendes Fenster) schützen die Anmeldung:
Login und alle MFA-Endpunkte 10 Versuche / 5 Minuten, Passwort-Reset 5 / 15 Minuten,
Tracking-Auth 5 / 5 Minuten, Demo-Sitzungen 10 / Stunde.

**Stundenkontingente** (pro Benutzer) begrenzen Endpunkte, die fremde Dienste oder CPU
kosten — Standardwerte, über `QUOTA_*` konfigurierbar:

| Bereich | Regulär | Demo-Sitzung |
|---|---|---|
| Routenberechnung | 240/h | 40/h |
| Adresssuche (Geocoding) | 600/h | 100/h |
| Live-Verkehrslage | 600/h | 100/h |

Beide Zähler liegen **im Prozessspeicher**: Sie gelten je Worker und werden bei einem
Neustart zurückgesetzt. Als erste Verteidigungslinie gedacht, nicht als harte Abrechnung.

### Demo-Modus (HTTP 402)

Ohne gültigen Lizenzschlüssel läuft die Instanz im Demo-Modus: **GET immer erlaubt**,
`POST`/`PUT`/`PATCH`/`DELETE` auf geschützten Pfaden mit `402` abgewiesen. Ausgenommen
sind `/health`, `/api/auth/login`, `/api/license/*`, `/api/setup` und `/api/track/*`.
Lesende Integrationen funktionieren also auch unlizenziert.

### Endpunkte

| Methode | Endpunkt | Beschreibung | Auth |
|---|---|---|---|
| `POST` | `/api/auth/register` | Account erstellen | Nein |
| `POST` | `/api/auth/login` | Login, JWT erhalten (optional `org_slug`) | Nein |
| `GET` | `/api/auth/org-lookup` | Organisation zu einem Org-Code auflösen (Login-Maske) | Nein |
| `POST` | `/api/auth/password` | Eigenes Passwort ändern (liefert frisches Token) | Ja |
| `POST` | `/api/auth/password-reset` | Passwort-Reset anstoßen | Nein |
| `POST` | `/api/auth/stream-ticket` | Kurzlebiges Ticket für SSE/WebSocket lösen | Ja |

> SSE- und WebSocket-Verbindungen können keinen `Authorization`-Header setzen. Statt den
> Zugangstoken in die URL zu schreiben, holt man sich über `/api/auth/stream-ticket` ein
> kurzlebiges Ticket und hängt dieses als Query-Parameter an.

### MFA / TOTP

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/auth/mfa/status` | Ist MFA für das eigene Konto aktiv? |
| `POST` | `/api/auth/mfa/setup` | TOTP-Einrichtung starten (QR-Code generieren) |
| `POST` | `/api/auth/mfa/confirm` | TOTP-Einrichtung bestätigen und aktivieren |
| `POST` | `/api/auth/mfa/verify` | `mfa_token` + TOTP-Code gegen vollwertiges JWT tauschen |
| `POST` | `/api/auth/mfa/disable` | MFA deaktivieren |

### Demo-Sitzungen (öffentlich)

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/auth/demo-status` | Ist der öffentliche Demo-Modus aktiviert? |
| `GET` | `/api/auth/demo-session/info` | Rahmendaten einer Demo-Sitzung (Laufzeit) |
| `POST` | `/api/auth/demo-session` | Befristete Demo-Organisation samt Token erzeugen — oder die noch laufende Sitzung dieser IP fortsetzen (`resumed: true`) |
| `POST` | `/api/auth/demo-followup/unsubscribe` | Nachfrage-Mails für eine Adresse abbestellen (Token aus dem Abmeldelink) |

> **Kontaktangabe:** `POST /api/auth/demo-session` erwartet einen Körper mit
> `email` (Pflicht, wird normalisiert) sowie optional `first_name` und
> `last_name`; ohne gültige Adresse antwortet der Endpunkt mit `422`. Die
> Angabe landet in `demo_leads` und **nicht** als Kennung des Demo-Benutzers —
> dort steht weiterhin die interne `demo-<hex>@demo.local`. Beim Fortsetzen
> einer Sitzung ersetzt die neue Angabe die alte.
>
> ```json
> {"email": "name@organisation.de", "first_name": "Max", "last_name": "Mustermann"}
> ```

---

## Ersteinrichtung (Setup-Wizard)

| Methode | Endpunkt | Beschreibung | Auth |
|---|---|---|---|
| `GET` | `/api/setup/status` | Prüft ob Setup noch erforderlich ist | Nein |
| `POST` | `/api/setup` | Superadmin anlegen, Domain und TLS konfigurieren | Nein |

---

## Superadmin-Verwaltung

Nur für Benutzer mit Superadmin-Rolle zugänglich.

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET/POST` | `/api/admin/users` | Benutzer auflisten oder anlegen (`password` optional — ohne Angabe wird eines generiert; optionale `org_id`/`org_role` legen die Org-Mitgliedschaft in derselben Transaktion mit an) |
| `PATCH/DELETE` | `/api/admin/users/{user_id}` | Benutzer aktivieren/deaktivieren, Rolle setzen, löschen |
| `GET/POST` | `/api/admin/organizations` | Organisationen auflisten oder anlegen |
| `POST/DELETE` | `/api/admin/users/{user_id}/orgs` | Benutzer einer Organisation zuweisen oder entfernen |
| `GET/POST/DELETE` | `/api/admin/organizations/{org_id}/api-keys` | Org-gebundene API-Schlüssel verwalten |
| `GET/POST/DELETE` | `/api/admin/system-api-keys` | Instanzweite System-API-Schlüssel verwalten (nur lesend, siehe [oben](#authentifizierung-mit-system-api-key)) |
| `GET` | `/api/branding` | Aktuelles (globales) Branding abrufen |
| `PUT` | `/api/branding` | Globales Branding (Farben, App-Name) aktualisieren |
| `POST` | `/api/branding/logo/{slot}` | Globales Logo hochladen (`slot`: `main` oder `horizontal`) |
| `POST` | `/api/admin/trigger-update` | Auto-Update manuell anstoßen |
| `GET` | `/api/admin/update-status` / `/api/admin/update-log` | Deploy-Stand bzw. Live-Update-Log (SSE) |
| `GET/PUT` | `/api/admin/settings/update-channel` | Update-Kanal (Stable/Beta/Nightly) lesen/setzen |
| `GET/PUT` | `/api/admin/settings/update-mode` | Update-Modus (Automatisch/Benachrichtigen) lesen/setzen |
| `GET/PUT` | `/api/admin/settings/smtp` | SMTP-Konfiguration lesen/setzen |
| `GET/PUT` | `/api/admin/settings/traffic-keys` | HERE-/TomTom-API-Keys lesen (ohne Klartext) und setzen |
| `GET` | `/api/admin/funktionen` | Welche Betreiberfunktionen diese Instanz zeigt: `betriebsart`, `plaene` (nur bei `INSTANCE_MODE=hosting`), `module` und `kartengebiet` (bei `hosting` oder ab der zweiten Organisation); `hosting_hinweis` nennt den Grund, wenn `INSTANCE_MODE=hosting` gesetzt ist, die Lizenz das Modul *hosting* aber nicht (mehr) erlaubt; `hosting_erlaubt` sagt, ob der Hosting-Betrieb gilt |

### Gepflegte Datensätze und Rastplätze

Datenstände und Datenbezug gibt es nur auf dem Hosting-Server (sonst 404). Rastplätze sind selbst gehostet nur lesbar und kommen dort als signierter Stand vom Hosting-Server.

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/admin/datenstaende` | Registrierte Datensätze mit aktueller Version |
| `GET` | `/api/admin/datenstaende/{datensatz}` | Veröffentlichte Stände, Änderungen gegenüber dem letzten Stand, Signatur eingerichtet? |
| `POST` | `/api/admin/datenstaende/{datensatz}` | Jetzigen Bestand als neuen Stand veröffentlichen (ohne Änderung keine neue Version) |
| `GET` | `/api/admin/datenbezug` | Abrufe je Lizenz der letzten 30 Tage, letzte Ablehnungen, Sperren |
| `POST` | `/api/admin/datenbezug/sperren` | Lizenz (Fingerabdruck) oder Instanz vom Datenbezug ausschließen |
| `DELETE` | `/api/admin/datenbezug/sperren/{id}` | Sperre aufheben |
| `GET/POST` | `/api/admin/rastplaetze` | Rastplätze auflisten bzw. anlegen (Schreiben nur auf dem Hosting-Server, sonst 409) |
| `PUT/DELETE` | `/api/admin/rastplaetze/{id}` | Rastplatz ändern bzw. löschen |
| `POST` | `/api/admin/rastplaetze/import` | GeoJSON-Punkte importieren; näher als 150 m an einem vorhandenen wird ausgelassen |
| `GET` | `/api/admin/rastplaetze/osm/laender` | Länder für den Import aus OpenStreetMap |
| `POST` | `/api/admin/rastplaetze/osm/vorschau` | Vorschau starten: was ein OSM-Import für ein Land ändern würde, ohne zu schreiben (202, Hintergrundauftrag) |
| `POST` | `/api/admin/rastplaetze/osm/uebernehmen` | OSM-Import für ein Land starten (202, Hintergrundauftrag; der Server rechnet den Plan selbst neu) |
| `GET` | `/api/admin/rastplaetze/osm/auftrag` | Stand des letzten Import-Auftrags (`laeuft`, `fertig` mit `ergebnis`, `fehler` mit Grund); einer je Instanz, ein zweiter anderer gibt 409 |
| `POST` | `/api/admin/rastplaetze/abgleich` | Selbst gehostet: signierten Stand jetzt holen und übernehmen |

### E-Mail-Vorlagen

Betreff und HTML der verschickten Mails sind vom Superadmin anpassbar und liegen in `system_settings`. `{kind}` ist derzeit `password` (Zugangsdaten), `demo_followup` (Nachfrage nach der Demo) oder `feedback_status` (Stand einer Meldung, an den Melder).

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/admin/email-templates` | Verzeichnis: welche Vorlagen es gibt und welche angepasst wurden |
| `GET` | `/api/admin/email-templates/{kind}` | Betreff, HTML, `is_custom` und die erlaubten Platzhalter |
| `PUT` | `/api/admin/email-templates/{kind}` | Eigene Fassung hinterlegen |
| `POST` | `/api/admin/email-templates/{kind}/reset` | Eigene Fassung verwerfen — es gilt wieder die mitgelieferte |
| `GET` | `/api/admin/email-templates/{kind}/preview` | Musterexemplar als HTML |
| `POST` | `/api/admin/email-templates/{kind}/test` | Musterexemplar an die Adresse des Aufrufers schicken |

> Platzhalter werden als bloßes `{wort}` ersetzt, ohne die Mächtigkeit von Python-Formatstrings (kein `{x.attr}`) — auf einer vom Superadmin editierbaren Vorlage wäre das eine serverseitige Template-Injection (CWE-1336). Ein unbekannter Name bleibt wörtlich stehen, statt den Text zu verschlucken. Welche Namen eine Vorlage kennt, liefert `placeholders` mit.

> Der Testversand geht **ausschließlich** an die Adresse des angemeldeten Superadmins. Ein frei wählbarer Empfänger machte aus dem Admin-Portal einen Versender für beliebige Adressen — mit dem Absender und dem Ruf der Installation im Rücken. Ohne konfiguriertes SMTP antwortet der Endpunkt mit `400`, ein ablehnender Mailserver mit `502` samt dessen eigener Begründung.

### Demo-Sitzungen

Jede Demo-Nutzung läuft als eigene, befristete Organisation (`is_demo=true`). Diese Endpunkte verwalten offene Sitzungen im Admin-Bereich.

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET/PUT` | `/api/admin/settings/demo` | Demo-Modus an/aus, Sitzungsdauer, Karenzzeit je IP (Stunden) und Nachfrage-Mail konfigurieren |
| `GET` | `/api/admin/demo-sessions` | Offene Demo-Sitzungen auflisten (Ablaufzeit, Konvoi-Anzahl, Herkunft, Kontakt) |
| `POST` | `/api/admin/demo-sessions/{org_id}/extend` | Ablaufzeit einer Demo-Sitzung verlängern |
| `DELETE` | `/api/admin/demo-sessions/{org_id}` | Demo-Sitzung sofort beenden (Konvois, Org und Demo-Nutzer löschen) |
| `GET` | `/api/admin/demo-ip-locks` | Aktuell gesperrte IP-Adressen mit Restlaufzeit auflisten |
| `DELETE` | `/api/admin/demo-ip-locks/{ip}` | Sperre einer IP-Adresse aufheben |
| `GET` | `/api/admin/demo-ip-allowlist` | Dauerhaft freigestellte Adressen und Netze auflisten |
| `POST` | `/api/admin/demo-ip-allowlist` | Adresse (`203.0.113.7`) oder Netz (`203.0.113.0/24`) dauerhaft freistellen; hebt eine laufende Sperre mit auf |
| `DELETE` | `/api/admin/demo-ip-allowlist/{entry_id}` | Ausnahme zurücknehmen — ab dann gilt wieder die Karenzzeit |
| `GET` | `/api/admin/demo-stats` | Kennzahlen für die Übersicht im Demo-Reiter (Sitzungen, Interessenten, Stand der Nachfrage, Sperren) |
| `GET` | `/api/admin/demo-leads` | Interessenten aus dem Demo-Start auflisten (Kontakt, Sitzung, Stand der Nachfrage) |
| `DELETE` | `/api/admin/demo-leads/{lead_id}` | Kontaktangabe vorzeitig löschen (Löschersuchen nach DSGVO Art. 17) |

> **Karenzzeit je IP:** `POST /api/auth/demo-session` erlaubt je Client-IP eine Sitzung pro Karenzzeit (Standard 24 h, `DEMO_IP_COOLDOWN_HOURS` bzw. Admin-Portal; `0` schaltet sie ab). Läuft die Karenzzeit noch, **die Sitzung dieser Adresse aber ebenfalls**, wird sie mit einem frischen Token fortgesetzt: Antwort `200` mit `resumed: true` (Audit-Eintrag `demo.session.resumed`) — sonst sperrte die Karenzzeit den Besucher aus seiner eigenen Demo aus, sobald er den Tab schließt. Ist keine Sitzung mehr da, antwortet der Endpunkt mit `429`, `Retry-After` und einem strukturierten `detail`:
>
> ```json
> {"detail": {"message": "Pro IP-Adresse ist alle 24 Stunden …", "reason": "ip_cooldown",
>              "retry_at": "2026-08-14T07:35:12+00:00", "retry_after": 79512, "cooldown_hours": 24}}
> ```
>
> `retry_at` ist der genaue Zeitpunkt der Wiederfreigabe (ISO-8601, UTC) — die Oberfläche zeigt ihn in der Zeitzone des Besuchers an. Die Sperre liegt in der Datenbank (`demo_origins`), übersteht damit einen Neustart und gilt auch dann noch, wenn die Demo-Organisation längst abgelaufen und gelöscht ist. Der Retention-Job entfernt abgelaufene Einträge.

> **Nachfrage nach Sitzungsende:** Der Retention-Durchgang verschickt einmalig eine E-Mail an die beim Start angegebene Adresse, sobald `session_expires_at` der Kontaktzeile erreicht ist — hat alles gepasst, sind Fragen offen, wird eine gemeinsame Session gebraucht. Abschaltbar über den Schalter im Admin-Portal bzw. `DEMO_FOLLOWUP_ENABLED`; ohne konfiguriertes SMTP unterbleibt der Versand, ohne einen Fehlversuch zu verbrauchen. Nach drei Fehlversuchen ruht eine Adresse. Der Abmeldelink im Fußbereich der Mail vermerkt den Widerspruch für die Adresse, nicht für die einzelne Sitzung. Siehe [Lizenz und Demo-Modus](Lizenz-und-Demo-Modus#nachfrage-nach-ablauf-der-sitzung).

> Die Herkunftsfelder (`created_ip`, `created_location`) werden beim Start der Sitzung aus der Client-IP ermittelt und per Hintergrund-Geolokation (ipapi.co) um Stadt/Region/Land ergänzt — siehe [Lizenz und Demo-Modus](Lizenz-und-Demo-Modus#offene-demo-sitzungen-verwalten-admin).

---

## Sicherheit und Datenschutz

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `POST` | `/api/admin/users/{user_id}/reset-password` | Passwort als Superadmin zurücksetzen |
| `POST` | `/api/admin/users/{user_id}/reset-mfa` | MFA eines Benutzers zurücksetzen |
| `GET` | `/api/admin/audit-log` | Security-Audit-Log (Filter nach Aktion) |
| `GET` | `/api/admin/users/{user_id}/export` | Personenbezogene Daten exportieren (DSGVO Art. 15) |
| `DELETE` | `/api/admin/users/{user_id}/data` | Benutzerdaten löschen, Audit-Trail pseudonymisieren (Art. 17) |
| `GET` | `/api/admin/organizations/{org_id}/export` | Alle Daten einer Organisation als ZIP |

---

## Lizenz

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/license/instance-id` | Instanz-UUID abfragen (für Lizenzbeantragung) |
| `GET` | `/api/license/status` | Lizenzstatus, `demo_mode` und `key_source`; `instanzschluessel_neu` meldet einen neu erzeugten Instanzschlüssel (Zeitpunkt, Ursache, `lizenz_betroffen`), `instanzschluessel_nicht_lesbar` einen nicht entschlüsselbaren (Meldung, Hinweis auf die `.env`, `lizenz_betroffen`) |
| `POST` | `/api/license/instanzschluessel/neu` | Einen **nicht lesbaren** Instanzschlüssel bewusst ersetzen (Körper `{"bestaetigung": "NEU ERZEUGEN"}`, sonst 422; bei lesbarem 409). Der alte Wert bleibt gespeichert, im Audit-Log `license.instanzschluessel_neu` |
| `DELETE` | `/api/license/instanzschluessel-hinweis` | Hinweis auf den neu erzeugten Instanzschlüssel quittieren („Verstanden“); verschwindet sonst von selbst, sobald eine an den neuen Schlüssel gebundene Lizenz ankommt |
| `POST` | `/api/license/activate` | Lizenzschlüssel validieren, speichern und Cache zurücksetzen |
| `DELETE` | `/api/license/` | Gespeicherten Lizenzschlüssel entfernen (zurück in den Demo-Modus) |
| `GET` | `/api/license/mode` | Öffentlich: nur `{demo_mode}` für den Hinweis im Frontend |
| `GET` | `/api/license/aktivierung` | Stand der Aktivierung per Code; ist eine Anfrage offen, wird dabei beim Lizenzserver nachgefragt |
| `POST` | `/api/license/aktivierung` | Aktivierungscode beim Lizenzserver einlösen (signiert mit dem Instanzschlüssel); die Lizenz wird danach automatisch abgeholt |
| `DELETE` | `/api/license/aktivierung` | Anzeige der letzten Aktivierung leeren (ändert beim Lizenzserver nichts) |
| `POST` | `/api/license/aktivierungsdatei` | Dieselbe Anfrage als signierte Datei — für Instanzen ohne Internet, Code optional |
| `GET` | `/api/license/meldung` | Stand der Meldung an den Lizenzserver samt zuletzt gesendeter Nutzlast |
| `POST` | `/api/license/meldung/jetzt` | Sofort melden statt auf den nächsten Durchgang zu warten |
| `GET` | `/api/license/meldedatei` | Meldung als signierte Datei — für Instanzen ohne Internet |

Alle Endpunkte außer `mode` erfordern die Superadmin-Rolle. Aktivieren, Abholen, Speichern und Entfernen einer Lizenz stoßen die Meldung an den Lizenzserver gleich an, nicht erst beim nächsten Tagesdurchgang. Vom Aktivierungscode werden nur die letzten vier Zeichen gespeichert; eine Lizenz wird nur übernommen, wenn sie für diese Instanz gilt. Siehe **[Lizenz und Demo-Modus](Lizenz-und-Demo-Modus)**.

> Im Demo-Modus (kein gültiger Lizenzschlüssel) sind alle schreibenden Operationen (POST/PUT/PATCH/DELETE) mit **HTTP 402** gesperrt.

---

## Fahrzeuge

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/vehicles/` | Alle Fahrzeuge auflisten |
| `POST` | `/api/vehicles/` | Neues Fahrzeug anlegen |
| `GET` | `/api/vehicles/{vehicle_id}` | Fahrzeug abrufen |
| `PUT` | `/api/vehicles/{vehicle_id}` | Fahrzeug aktualisieren |
| `DELETE` | `/api/vehicles/{vehicle_id}` | Fahrzeug löschen |

**Fahrzeug-Felder:**

| Feld | Typ | Beschreibung |
|---|---|---|
| `name` | string | Bezeichnung (Pflicht beim Anlegen) |
| `callsign` | string | Funkrufname |
| `license_plate` | string | Kennzeichen |
| `height_cm` | int | Höhe in Zentimetern |
| `width_cm` | int | Breite mit Spiegeln in Zentimetern (höchstens 500) |
| `length_cm` | int | Länge in Zentimetern |
| `weight_kg` | int | Gewicht in Kilogramm |
| `axle_load_kg` | int | Größte Achslast in Kilogramm |
| `propulsion` | string | Antriebsart: `combustion` (Standard) oder `electric` |
| `tank_capacity_l`, `fuel_consumption_l100km`, `current_fuel_l` | float | Verbrenner: Tankvolumen, Verbrauch je 100 km, Füllstand (Liter) |
| `battery_capacity_kwh`, `consumption_kwh_100km`, `current_charge_kwh` | float | E-Fahrzeug: Akkukapazität, Verbrauch je 100 km, Ladestand (kWh) |
| `staerke_soll_fuehrer`, `staerke_soll_unterfuehrer`, `staerke_soll_mannschaften` | int | Regelbesatzung |

---

## Marschverbände (Convoys)

### Grundlegende Verwaltung

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/convoys/` | Alle Marschverbände auflisten |
| `POST` | `/api/convoys/` | Neuen Marschverband anlegen |
| `GET` | `/api/convoys/{convoy_id}` | Marschverband abrufen |
| `PUT` | `/api/convoys/{convoy_id}` | Marschverband bearbeiten |
| `DELETE` | `/api/convoys/{convoy_id}` | Marschverband löschen |

### Fahrzeuge zuordnen

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `POST` | `/api/convoys/{convoy_id}/vehicles` | Fahrzeug dem Konvoi zuordnen |
| `DELETE` | `/api/convoys/{convoy_id}/vehicles/{vehicle_id}` | Fahrzeug aus Konvoi entfernen |

### Wegpunkte

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/convoys/{convoy_id}/waypoints` | Wegpunkte abrufen |
| `POST` | `/api/convoys/{convoy_id}/waypoints` | Wegpunkt hinzufügen |
| `PUT` | `/api/convoys/{convoy_id}/waypoints/{waypoint_id}` | Wegpunkt aktualisieren |
| `DELETE` | `/api/convoys/{convoy_id}/waypoints/{waypoint_id}` | Wegpunkt entfernen |

**Wegpunkt-Typen:** `waypoint`, `stop`, `checkpoint`, `technical_stop`

> Ein Halt ist über `hold_duration_min` (Minuten) oder über `abfahrt_fest` festgelegt (feste Abfahrt, Ortszeit ohne Zeitzone, z. B. `2026-12-24T07:00:00`; eine mitgeschickte Zone wird ignoriert). Mit `abfahrt_fest` leitet der Server `hold_duration_min` aus der Ankunft ab, sobald der Konvoi eine Startzeit und eine berechnete Route hat. Liegt `planned_departure` nach `abfahrt_fest`, kommt der Verband zu spät an; die Haltezeit ist dann 0.
>
> Beim Aktualisieren löst `abfahrt_fest: null` die feste Abfahrt. Eine geänderte `hold_duration_min` ohne das Feld `abfahrt_fest` löst sie ebenfalls.
>
> `planned_arrival` und `planned_departure` rechnet der Server nach einer geänderten Haltezeit, Abfahrt oder Startzeit des Konvois und nach dem Löschen eines Wegpunkts sofort neu, ohne neue Routenberechnung. Ein neu angelegter Wegpunkt bekommt seine Zeiten erst mit der nächsten Berechnung. Verschiebt sich die Startzeit auf einen anderen Tag, wandern feste Abfahrten mit — siehe [Konvoi-Planung → Wegpunkte hinzufügen](Konvoi-Planung#wegpunkte-hinzufügen).

### Routing

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `POST` | `/api/convoys/{convoy_id}/calculate-route` | Route und Zeitplan berechnen |
| `POST` | `/api/convoys/{convoy_id}/route/baustellen` | Autobahnbaustellen und -sperrungen auf der Route prüfen (Rolle Planer oder Admin, wiederholbar) |

> Die Fahrzeit je Wegpunkt wird streckenproportional zur Gesamtroute berechnet; die Antwort enthält zusätzlich `planned_departure` (Abmarsch) und `planned_arrival` des Ziels — siehe [Konvoi-Planung → Automatische Zeitplanung](Konvoi-Planung#automatische-zeitplanung).

> Findet GraphHopper keine Verbindung, antwortet die Berechnung mit **422**. Konnte die Ursache bestimmt werden, ist `detail` ein Objekt `{message, diagnose: {punkte, abschnitte}}` mit dem unerreichbaren Punkt, der Sperrklasse, der Stelle, einem `vorschlag` für eine Ausweichstelle und `ausnahme_moeglich`; sonst bleibt `detail` ein Text. Eine Ausnahme setzt `zufahrt_ausnahme: true` am Wegpunkt (`PUT …/waypoints/{waypoint_id}`) bzw. `start_zufahrt_ausnahme`/`ziel_zufahrt_ausnahme` am Konvoi (`PUT /api/convoys/{convoy_id}`) — siehe [Konvoi-Planung → Keine Route gefunden](Konvoi-Planung#keine-route-gefunden-punkt-nicht-erreichbar).
>
> Die Route trägt `linksabbieger` (Stellen, an denen sie über Gegenverkehr links auf eine Hauptstraße abbiegt; `null` = nicht ermittelt, `[]` = keine). Zu meidende Kreuzungen setzt `gemiedene_kreuzungen` am Konvoi (`PUT /api/convoys/{convoy_id}`, höchstens 50 Punkte, `[]` leert) — siehe [Konvoi-Planung → Linksabbiegen über Gegenverkehr](Konvoi-Planung#linksabbiegen-über-gegenverkehr).
>
> `POST …/route/baustellen` speichert sein Ergebnis an der Route (`baustellen`; `null` = nicht geprüft, jede Neuberechnung setzt es zurück). `eintraege` nennt je Stelle `art` (`baustelle`, `sperrung`, `auffahrt`, `abfahrt`, `rampe`), `stufe` (`gesperrt`, `zeit`, `pruefen`, `knapp`, `unbekannt`, `frei`), Kilometer, zulässige Breite und Gewicht sowie den Zeitraum in Ortszeit; `ausgefallen` nennt Autobahnen, deren Meldungen fehlten. **404** ohne Route, **409**, wenn sie inzwischen neu berechnet wurde, **502**, wenn die Autobahn-API nicht antwortet (das alte Ergebnis bleibt) — siehe [Konvoi-Planung → Autobahn: Baustellen und Sperrungen](Konvoi-Planung#autobahn-baustellen-und-sperrungen).

### Teilverbände

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/convoys/{convoy_id}/sub-convoys` | Teilverbände abrufen |
| `POST` | `/api/convoys/{convoy_id}/sub-convoys` | Neuen Teilverband erstellen |
| `POST` | `/api/convoys/{convoy_id}/teilen/vorschlag` | Gemeinsame Wegpunkte für die gewählten Fahrzeuge vorschlagen (Rolle `admin`/`planer`) |
| `GET` | `/api/convoys/{convoy_id}/teilen/seiten` | Aktionsseiten, auf denen der Konvoi steht (Rolle `admin`) |
| `POST` | `/api/convoys/{convoy_id}/teilen` | Konvoi teilen: neue Gruppe mit Ziel, Fahrzeugen und gemeinsamen Wegpunkten (Rolle `admin`/`planer`; `aktionsseiten` nur `admin`) |
| `POST` | `/api/convoys/{convoy_id}/vehicles/{vehicle_id}/verschieben` | Fahrzeug in eine andere Gruppe desselben geteilten Konvois verschieben (Rolle `admin`/`planer`) |
| `POST` | `/api/convoys/{gruppe_id}/zusammenfuehren` | Gruppe zurück in den ursprünglichen Konvoi holen (Rolle `admin`/`planer`) |
| `POST` | `/api/convoys/{gruppe_id}/zusammenfuehren/rueckgaengig` | Zusammenführen zurücknehmen, eine Stunde lang (Rolle `admin`/`planer`) |
| `GET` | `/api/convoys/{convoy_id}/teilungen` | Geplante Teilungen des Konvois, an einer Gruppe die eigene |
| `POST` | `/api/convoys/{convoy_id}/teilungen` | Teilung planen (Rolle `admin`/`planer`) |
| `PUT` | `/api/convoys/{convoy_id}/teilungen/{plan_id}` | Geplante Teilung ändern (Rolle `admin`/`planer`) |
| `DELETE` | `/api/convoys/{convoy_id}/teilungen/{plan_id}` | Geplante Teilung samt vorbereiteter Gruppe entfernen (Rolle `admin`/`planer`) |
| `POST` | `/api/convoys/{convoy_id}/teilungen/{plan_id}/teilen` | Geplante Teilung jetzt ausführen (Rolle `admin`/`planer`; `aktionsseiten` nur `admin`) |
| `POST` | `/api/convoys/{convoy_id}/teilungen/{plan_id}/rueckgaengig` | Ausgeführte Teilung zurücknehmen, eine Stunde lang (Rolle `admin`/`planer`) |
| `GET` | `/api/convoys/teilungen/erreicht` | Erreichte Teilungs- und Treffpunkte der Organisation, dazu automatisch Ausgeführtes (Rolle `admin`/`planer`) |

**Zusammenführen:** `vehicle_ids` (weglassen = alle Fahrzeuge der Gruppe), `treffpunkt` (`name`, `lat`, `lon`), `ziel`
(`"start"`, eine Koordinate oder weglassen = unverändert) und `marschfolge` (`hinten` oder `vorher`). Die Antwort nennt den
ursprünglichen Konvoi und `hinweise`.

**Teilung planen:** `wegpunkt_id` (nur beim Anlegen), `name`, `fahrzeuge`, `ziel` (`name`, `lat`, `lon`) und `treffpunkt`:
die ID eines späteren Wegpunkts, ein neuer Ort (`name`, `lat`, `lon`) oder `null`. `auto_teilen` schaltet das automatische
Teilen und Zusammenführen für den ganzen Konvoi, auch über `PUT /api/convoys/{convoy_id}`. Anlegen, Ändern und Entfernen
antworten mit der ganzen Liste. Was die Regeln verbieten, wird mit einem Grund in `detail` abgelehnt. Siehe
[Konvoi-Planung → Konvoi teilen](Konvoi-Planung#konvoi-teilen).

### Export und Import

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/convoys/{convoy_id}/export/gpx` | Route als GPX exportieren |
| `GET` | `/api/convoys/{convoy_id}/export/json` | Route als JSON exportieren |
| `GET` | `/api/convoys/{convoy_id}/export/pdf` | Marschbefehl als PDF exportieren |
| `GET` | `/api/convoys/{convoy_id}/export/roadbook` | Roadbook (Karte + Navigationsanweisungen) als PDF |
| `GET` | `/api/convoys/{convoy_id}/export/fahrt.gpx` | Gefahrene Strecke je Fahrzeug samt geplanter Fassungen als GPX (Rolle `admin`/`planer`) |
| `GET` | `/api/convoys/{convoy_id}/export/fahrtbericht.pdf` | Fahrtbericht als PDF: Karte, Fahrzeuge, Abweichungen, Halte, Lücken (Rolle `admin`/`planer`) |
| `POST` | `/api/convoys/{convoy_id}/import/gpx` | GPX-Track importieren |
| `POST` | `/api/convoys/{convoy_id}/import/geojson` | GeoJSON-Route importieren |

### Zusatzfunktionen

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/convoys/{convoy_id}/fuel-stations` | Tankstellen entlang der Route |
| `GET` | `/api/convoys/{convoy_id}/fahrt` | Fahrtaufzeichnung: gefahrene Strecken, Planfassungen und Auswertung (Abweichungen, Halte, Lücken), beim Abruf berechnet (Rolle `admin`/`planer`) |
| `DELETE` | `/api/convoys/{convoy_id}/fahrt` | Aufzeichnung des Konvois löschen (nur `admin`) |

Eingeschaltet wird die Aufzeichnung über das Feld `fahrt_aufzeichnen` beim Aktualisieren des Konvois (`PUT /api/convoys/{convoy_id}`, auch per MCP `konvoi_aktualisieren`). Siehe [Konvoi-Planung](Konvoi-Planung#gefahrene-strecke-aufzeichnen).

Mit `auto_aktivieren` (Anlegen, Aktualisieren, MCP `konvoi_aktualisieren`) aktiviert der Server den Konvoi zur Startzeit. Ohne Startzeit in der Zukunft antwortet er 422. Siehe [Konvoi-Planung](Konvoi-Planung#konvoi-aktivieren-und-abschließen).

---

## Freigabelinks und Tracking-App

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET/POST/DELETE` | `/api/convoys/{convoy_id}/share-links` | Widerrufbare Freigabelinks pro Konvoi |
| `GET` | `/api/convoys/share/{token}` | Öffentliche Routenansicht (kein Login) |
| `GET/POST` | `/api/track/{slug}` | Öffentliche Tracking-App: Status abrufen / Position senden |
| `POST` | `/api/track/{slug}/feedback` | Fehler oder Wunsch aus der Begleit-App melden, ohne Konto; bei Passwort-Links mit `X-Track-Token` (siehe [Meldungen](Meldungen)) |
| `GET` | `/api/track/{slug}/ueberfahrten` | Fähren und Autozüge samt Fahrzeugen an Bord, geschätzt nach Fahrplan; nur lesend, für Fahrer- und Lese-Link |
| `GET` | `/api/track/{slug}/gruppe?fahrzeug={id}` | Geteilter Konvoi, nur Fahrer-Link: Gruppe des Fahrzeugs und deren Positionen |
| `WS` | `/api/ws/track/{slug}` | WebSocket der Tracking-App |

**Fahrhinweise:** `GET /api/track/{slug}` liefert neben Route und Kanalwechseln
`route_steps` — die Abbiegehinweise der Route, nach `m` aufsteigend. Je Eintrag:
`m` (Meter ab Start entlang der ausgelieferten `geojson`-Linie, Haversine über
die Stützpunkte), `sign` (GraphHopper-Vorzeichen: −3…3 abbiegen, 0 geradeaus,
4 Ziel, 5 Zwischenziel, 6 Kreisverkehr, ±7 halten, ±8/−98 wenden), `text`,
`street_name` (ersatzweise die Straßennummer) und `exit_number`. Leer bei
importierten Routen. Wer den eigenen Standort auf dieselbe Linie projiziert,
kann `m` direkt vergleichen — so nutzt es die ConvoyPlan Companion-App.

---

## Live-Tracking

### REST

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/convoys/{convoy_id}/positions` | Aktuelle Positionen aller Fahrzeuge |
| `POST` | `/api/convoys/{convoy_id}/positions` | Eigene Position aktualisieren |
| `PATCH` | `/api/convoys/{convoy_id}/vehicles/{vehicle_id}/status` | Fahrzeugstatus setzen |
| `GET` | `/api/convoys/{convoy_id}/ueberfahrten` | Fähren und Autozüge der Route samt Fahrzeugen an Bord, geschätzt nach Fahrplan |
| `PUT` | `/api/convoys/{convoy_id}/ueberfahrten` | Angaben je Überfahrt eintragen: Liste mit `nr`, `art`, `name`, `schiff`, `mmsi`, `ab`, `an` (Rolle `admin`/`planer`) |
| `PUT` | `/api/convoys/{convoy_id}/vehicles/{vehicle_id}/ueberfahrt` | Fahrzeug an Bord (`an_bord`: `true`), nicht an Bord (`false`) oder automatisch (`null`), mit `nr` und `ab` (Rolle `admin`/`planer`) |
| `GET` | `/api/convoys/{convoy_id}/verbindung` | [Verbindungsprotokoll](Live-Tracking#verbindungsprotokoll-warum-keine-position-kam): je Fahrzeug die neuesten 200 Ereignisse mit `zeit`, `art`, `grund`, `dauer_s`, `geraet` und `app`, dazu `aufbewahrung_tage`; ohne Koordinaten (Rolle `admin`/`planer`) |

**Fahrzeugstatus-Werte:** `planned`, `en_route`, `arrived`, `delayed`

### WebSocket

```
WS /ws/tracking/{convoy_id}?token=<jwt>
```

Position senden:

```json
{
  "type": "position_update",
  "vehicle_id": 42,
  "lat": 48.1374,
  "lon": 11.5755
}
```

Eingehende Updates vom Server:

```json
{
  "type": "positions",
  "data": [
    {
      "vehicle_id": 42,
      "callsign": "RTW 1-1",
      "lat": 48.1374,
      "lon": 11.5755,
      "status": "en_route",
      "timestamp": "2026-05-18T14:30:00Z"
    }
  ]
}
```

---

## Organisationen

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/organizations/` | Eigene Organisationen auflisten |
| `POST` | `/api/organizations/` | Neue Organisation anlegen |
| `DELETE` | `/api/organizations/{org_id}` | Organisation löschen |
| `GET` | `/api/organizations/{org_id}/export` | Alle Daten der Organisation als ZIP (Org-Admin, nur mit Anmeldung, nicht per API-Key) |
| `POST` | `/api/organizations/{org_id}/members` | Bestehenden Benutzer per E-Mail zur Org hinzufügen (Org-Admin-Rolle erforderlich) — löst eine Benachrichtigungs-Mail mit Org-Login-Link an den neuen Mitglied aus |
| `GET` | `/api/org/fahrtaufzeichnung` | Löschfrist der Fahrtaufzeichnung (`aufbewahrung_tage`, Org-Admin) |
| `PUT` | `/api/org/fahrtaufzeichnung` | Löschfrist setzen, 7–730 Tage (Org-Admin) |
| `GET` | `/api/org/funktionen` | Welche Betreiberfunktionen der Org-Admin sieht (`plaene`, `module`, `kartengebiet`; ohne Betriebsart) |

> Siehe auch **[Multi-Tenancy](Multi-Tenancy)**.

### Org-Branding

Org-Admin-Rolle erforderlich (außer dem öffentlichen Slug-Endpunkt). Die Overrides gelten nur innerhalb `/o/[slug]`; das globale `/api/branding` (Superadmin, siehe oben) bleibt davon unberührt.

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/org/branding` | Effektives Branding der eigenen Org abrufen (Plattform-Branding + Org-Overrides zusammengeführt) |
| `PUT` | `/api/org/branding` | Branding-Overrides (Farben, App-Name) der eigenen Org setzen |
| `POST` | `/api/org/branding/logo/{slot}` | Logo hochladen (`slot`: `main` oder `horizontal`), PNG/JPG/SVG, max. 2 MB |
| `DELETE` | `/api/org/branding` | Alle Overrides entfernen — Org fällt zurück auf das Plattform-Branding |
| `GET` | `/api/branding/org/{slug}` | **Öffentlich:** effektives Branding einer Org per Slug (für die Org-Login-Seite, kein Login nötig) |
| `GET` | `/api/branding/logos/{datei}` | **Öffentlich:** ein hochgeladenes Logo. Die URL samt `?v=` steht in `logo_main_url`/`logo_horizontal_url` der Branding-Antworten |

---

## Leitstellen

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET/POST/PUT/DELETE` | `/api/leitstellen/` | Globale (superadmin-gepflegte) Leitstellen verwalten |
| `GET/POST/PUT/DELETE` | `/api/org/leitstellen/` | Org-eigene Leitstellen verwalten |
| `POST` | `/api/org/leitstellen/{id}/submit` | Org-Leitstelle als globalen Vorschlag einreichen |
| `GET` | `/api/org/leitstellen/geojson` | Sichtbare Leitstellengebiete als GeoJSON (Übersichtskarte) |

### Leitstellen-Katalog und Datenstände zwischen Instanzen

Der Hosting-Server (`INSTANCE_MODE=hosting`) liefert den gepflegten Bestand an selbst gehostete Instanzen aus; die Instanz holt ihn mit ihrem Lizenzschlüssel. Ohne gültige, an die anfragende Instanz gebundene Lizenz mit laufendem Wartungsvertrag (plus 14 Tage) antworten Katalog, Stand und Eingang mit **403**, bei überschrittener Stundengrenze mit **429** — jeweils mit `detail.grund` und `detail.meldung`.

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/daten/{datensatz}/stand` | Nur Hosting-Server: veröffentlichter Stand eines Datensatzes (`leitstellen`, `rastplaetze`), signiert für die anfragende Instanz; 404, solange nichts veröffentlicht ist |
| `GET` | `/api/leitstellen/katalog` | Nur Hosting-Server: Leitstellen-Katalog samt Stand der eigenen Einreichungen (älterer Weg, bis zum ersten Veröffentlichen live) |
| `POST` | `/api/leitstellen/eingang` | Nur Hosting-Server: Leitstelle einer Instanz als Vorschlag annehmen |
| `GET/POST` | `/api/leitstellen/abgleich` | Nur selbst gehostet, Superadmin: Stand des Abgleichs bzw. „Jetzt abgleichen“ |
| `POST` | `/api/leitstellen/{id}/zentral-uebernehmen` | Konflikt auflösen: zentralen Stand übernehmen |
| `POST` | `/api/leitstellen/{id}/zentral-behalten` | Konflikt auflösen: eigenen Stand behalten |
| `POST` | `/api/leitstellen/{id}/zentral-einreichen` | Globale Leitstelle beim Hersteller einreichen (nur mit Lizenz) |

Hintergrund: [Benutzerhandbuch](Benutzerhandbuch#zentraler-leitstellen-katalog-selbst-gehostete-instanzen).

---

## Wetter, Sperrungen und Verkehrslage

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/weather/?lat=48.13&lon=11.57` | Wetterdaten (Open-Meteo) |
| `GET` | `/api/overpass/closures?lat=..&lon=..` | Sperrungen/Baustellen im Radius um einen Punkt (Overpass, Autobahn-API, offene Feeds, DATEX-II) |
| `POST` | `/api/overpass/closures/route` | Sperrungen/Baustellen im Korridor entlang einer Routen-Geometrie |
| `GET` | `/api/traffic/flow/status` | Konfigurierten Verkehrslage-Anbieter (HERE/TomTom) abfragen |
| `GET` | `/api/traffic/flow` | Live-Verkehrslage im Radius um einen Punkt |
| `POST` | `/api/traffic/flow/route` | Live-Verkehrslage entlang einer Routen-Geometrie |

> Einrichtung der optionalen Quellen: **[Verkehrsdaten](Verkehrsdaten)**.

---

## System

| Methode | Endpunkt | Beschreibung |
|---|---|---|
| `GET` | `/api/version` | Build-Version, Commit-SHA und Update-Hinweis |
| `GET` | `/api/version/changelog` | Release-Notes der laufenden Version (gecacht) |
| `GET` | `/api/version/app` | Neueste Fassung der Begleit-App je Plattform, für deren Update-Hinweis; ohne Anmeldung |
| `GET` | `/health` | Health-Check mit Versionsangabe |
| `GET` | `/api/status` | Technischer Dienststatus inkl. Latenzen und Kartenausschnitt |
| `GET` | `/api/status/public` | Funktionsstatus für die öffentliche Statusseite `/status` |

`GET /api/status/public` ist die Datenquelle der öffentlichen Statusseite und bewusst
grobkörnig: je Funktion (Portal, Konvoi-Daten, Routenplanung, Live-Tracking, Verkehr &
Sperrungen, Wetter) nur `operational`, `degraded`, `down` oder `unknown` — **keine**
Latenzen, Anbieternamen, Kartenausschnitte oder Versionsangaben. Ist eine Funktion
nicht betriebsbereit, nennt `reason` den Grund in Anwendersprache (etwa „Die
Kartenregion wird gerade gewechselt"); sonst ist das Feld `null`. Das Ergebnis ist
15 Sekunden gecacht, damit häufiges Neuladen der Seite nicht auf die geprüften Dienste
durchschlägt. Wer die technischen Details braucht, nutzt `GET /api/status`.

---

## Systemübersicht (Superadmin)

Hardware-, Container- und Nutzungskennzahlen der Instanz — dieselbe Datenbasis,
die der Reiter **Systemübersicht** im Admin-Portal anzeigt. Details siehe
[Systemübersicht](Systemuebersicht).

Die lesenden Endpunkte akzeptieren **entweder** einen Superadmin-Token **oder** einen
[System-API-Key](#authentifizierung-mit-system-api-key). Das Erfassen einer Stichprobe
verändert den Zustand und erfordert einen Superadmin-Token.

| Methode | Endpunkt | Zugang | Beschreibung |
|---|---|---|---|
| `GET` | `/api/admin/system/overview` | Token **oder** System-Key | Live-Zustand: CPU, RAM, Platten, PSI-Druck, Container, Datenbank, aktive Benutzer |
| `GET` | `/api/admin/system/prtg` | Token **oder** System-Key | Derselbe Live-Zustand im Kanalformat von [PRTG](#anbindung-an-prtg) |
| `GET` | `/api/admin/system/containers` | Token **oder** System-Key | Container-Zustände inkl. Healthcheck und CPU/RAM je Container (`with_stats=true\|false`) |
| `GET` | `/api/admin/system/history` | Token **oder** System-Key | Verlauf (`range=1h…365d` oder `from`/`to`, `resolution=auto\|raw\|hour\|day`, `format=json\|csv`) |
| `GET` | `/api/admin/system/usage` | Token **oder** System-Key | Portalnutzung je Tag (`days=1…1095`) |
| `GET` | `/api/admin/system/reports/months` | Token **oder** System-Key | Monate mit verfügbarem Bericht |
| `GET` | `/api/admin/system/reports/monthly` | Token **oder** System-Key | Monatsbericht (`month=JJJJ-MM`, `format=json\|csv\|pdf`) |
| `POST` | `/api/admin/system/sample` | nur Superadmin-Token | Stichprobe sofort erfassen |

Beispiel — Monatsbericht als PDF holen:

```bash
curl -H "Authorization: Bearer $TOKEN" \
  "https://web.convoyplan.de/api/admin/system/reports/monthly?month=2026-07&format=pdf" \
  -o systembericht-2026-07.pdf
```

Beispiel — Auslastung der letzten 30 Tage für ein Monitoring-System, ohne Login:

```bash
curl -H "X-API-Key: cvp_a1b2c3d4_xxxxxxxx" \
  "https://web.convoyplan.de/api/admin/system/history?range=30d&resolution=hour"
```

Beispiel — CPU-Auslastung als einzelner Wert für einen Uptime-/Metrik-Check:

```bash
curl -sH "X-API-Key: $CVP_SYSTEM_KEY" \
  https://web.convoyplan.de/api/admin/system/overview | jq '.host.cpu_percent'
```

Verlaufsdaten reichen so weit zurück, wie die Aufbewahrung erlaubt: Rohstichproben
90 Tage, verdichtete Tageswerte standardmäßig 3 Jahre. `resolution=auto` wählt
selbstständig zwischen Roh-, Stunden- und Tageswerten, damit die Antwort handlich bleibt.

### Anbindung an PRTG

`GET /api/admin/system/prtg` liefert dieselbe Momentaufnahme wie `/overview`, nur im
Kanalformat des PRTG-Sensortyps **HTTP Data Advanced**. Ein Skript oder ein
Mapping-Template auf der Probe ist dadurch nicht nötig.

Einrichtung in PRTG:

1. Im Superadmin-Portal unter **Admin → API-Keys** einen Key mit Geltungsbereich
   *System* anlegen. Der Klartext wird nur einmal angezeigt.
2. Neuen Sensor **HTTP Data Advanced** an dem Gerät anlegen, das die Instanz vertritt.
3. **URL:** `https://web.convoyplan.de/api/admin/system/prtg`
4. **Custom HTTP Headers:** `X-API-Key: cvp_a1b2c3d4_xxxxxxxx`
5. Abfrageintervall auf 60 s oder mehr stellen — die Momentaufnahme misst die
   CPU-Last über ein kurzes Messfenster und kostet dabei etwas Zeit.

Die Antwort lässt sich vorab prüfen:

```bash
curl -sH "X-API-Key: $CVP_SYSTEM_KEY" \
  https://web.convoyplan.de/api/admin/system/prtg | jq '.prtg.result[].channel'
```

Kanäle der Antwort:

| Bereich | Kanäle |
|---|---|
| Host | CPU-Auslastung, Load 1 min, Load 5 min, Arbeitsspeicher belegt, Arbeitsspeicher verfügbar, Swap belegt, Plattenbelegung, Platte frei, Lese-/Schreibrate, Laufzeit |
| Druck (PSI) | CPU-Druck, Speicher-Druck, I/O-Druck |
| Container | Container gesamt, Container laufend, Container gestört |
| Datenbank | Datenbankgröße, Datenbankverbindungen |
| Nutzung | Aktive Benutzer, Aktive Demo-Besucher, Eindeutige Benutzer heute, Anmeldungen 24 h, Antwortzeit Ø |
| Erfassung | Alter der letzten Stichprobe |

Zu Auslastung, Druck und gestörten Containern liefert die Antwort Warn- und
Fehlergrenzen mit. PRTG übernimmt sie beim Anlegen der Kanäle; wer sie danach in den
Kanaleinstellungen ändert, behält seine eigenen Werte.

Nicht jeder Kanal erscheint auf jeder Instanz:

- **PSI-Kanäle** fehlen, wenn der Kernel keine Druckwerte liefert.
- **Container-Kanäle** fehlen, solange die Docker-API nicht erreichbar ist — statt
  dreier Nullen, die wie ein toter Stack aussähen, steht der Grund im Sensortext.
- **Alter der letzten Stichprobe** fehlt, solange der Collector abgeschaltet ist
  (`SYSTEM_METRICS_ENABLED=false`) oder noch nie gemessen hat.

Ein Kennwert, den der Host grundsätzlich nicht messen kann, fehlt dauerhaft — das ist
Absicht: PRTG erkennt Kanäle am Namen, und Kanäle, die kommen und gehen, zerreißen den
Verlauf.

Lässt sich überhaupt nichts messen, antwortet der Endpunkt mit dem Fehlerformat des
Sensors (`{"prtg": {"error": 1, "text": "…"}}`) statt mit HTTP 500, damit in PRTG der
Grund und nicht nur „Server Error" am Sensor steht. Ein falscher oder fehlender Key
bleibt ein `401`, ein Org-Key ein `403`.

Für einen reinen Erreichbarkeitscheck genügt ohne Key ein HTTP-Sensor auf `/health`
oder `/api/status`.

---

## Datenmodell

```
User
├── Vehicles
├── Convoys
└── UserOrganizations

Organization
├── org_code                # Kurzer URL-Slug (4–8 Zeichen), eindeutig
├── branding                # JSON-Override, überlagert das globale Plattform-Branding
└── UserOrganizations

Convoy
├── parent_convoy_id        # Teilverband / Sub-Convoy
├── geteilt_at              # gesetzt, wenn durch Teilen entstanden
├── zusammengefuehrt_at     # gesetzt, wenn die Gruppe zurück im ursprünglichen Konvoi ist
├── GeplanteTeilungen       # Teilungs- und Treffpunkt, vorgemerkte Fahrzeuge
├── organization_id         # Mandant / Organisation
├── ConvoyVehicles          # Fahrzeugzuordnung inkl. Status
├── Waypoints               # Wegpunkte, Kontrollpunkte, Halte
├── Route                   # Geometrie, Distanz, Dauer, GPX, Kanalwechsel
└── VehiclePositions        # Live-Tracking-Positionen

Leitstelle
└── boundary                # GeoJSON/KML-Zuständigkeitsgebiet
```
