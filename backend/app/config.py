from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://convoyplan:convoyplan@localhost:5432/convoyplan"
    jwt_secret: str = "changeme-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 days
    graphhopper_url: str = "http://localhost:8989"
    # Wie lange eine Routenanfrage an GraphHopper dauern darf. Ohne CH (siehe
    # graphhopper/entrypoint.sh) läuft jede Anfrage flexibel, und eine lange
    # Route über mehrere Länder braucht dann deutlich mehr als die 30 s, die
    # hier bis 2026-10 fest standen — gemeldet: Bayern–Albanien, 3.250 km,
    # jedes Mal „Routing-Dienst nicht verfügbar" nach 30 s.
    graphhopper_timeout_s: float = 180.0
    # Overpass-Server für Sperrungen, Tankstellen und Brücken (services/
    # overpass.py), kommagetrennt, in dieser Reihenfolge versucht. Nur Server
    # mit weltweiten Daten — ein regionaler wie overpass.osm.ch antwortet
    # außerhalb seiner Region mit einer leeren Liste, und die sähe aus wie
    # „keine Brücke gefunden".
    overpass_urls: str = "https://overpass-api.de/api/interpreter"
    # Eigene Overpass-Instanz (docker/overpass, services/overpass_lokal.py):
    # Eine URL in OVERPASS_URLS mit diesem Host gilt als eigene. Sie wird nur
    # gefragt, wenn ihre Region die dieser Installation ist (status.json,
    # lesend gemountet), und darf mehr Abfragen zugleich als die öffentliche.
    overpass_lokal_host: str = "overpass"
    overpass_status_path: str = "/data/overpass/status.json"
    overpass_local_slots: int = 8
    # Kacheln für die Übersichtskarte im Roadbook-PDF (services/static_map.py).
    # Dieselbe Quelle wie die Karte im Frontend. Leer = ohne Kartenhintergrund,
    # nur die Route (für Instanzen ohne Internetzugang).
    roadbook_tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    # Kachel-Proxy (services/tile_proxy.py): Die Karte lädt ihre Kacheln über
    # /api/tiles, damit die IP-Adressen der Nutzer nicht beim Kachelserver
    # landen. {z}/{x}/{y} werden ersetzt. Ein eigener oder kommerzieller
    # Kachelserver schaltet außerdem das volle Vorabladen entlang der Route frei.
    tile_upstream_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    tile_cache_dir: str = "/tile_cache"
    tile_cache_max_mb: int = 2048
    # Nach so vielen Tagen wird eine Kachel neu geholt; ist der Kachelserver
    # dann nicht erreichbar, kommt die alte.
    tile_cache_max_age_days: int = 7
    # Je Client-IP und Minute. Eine Kartenansicht braucht 20–60 Kacheln, das
    # Vorabladen über den OSM-Server höchstens 1500 — verteilt über Minuten.
    tile_rate_limit_per_minute: int = 1200
    caddy_admin_url: str = "http://caddy:2019"
    github_token: str = ""
    github_repo: str = "RettTechSolutions/ConvoyPlan"

    # Human-readable build version, injected at image build time from the git
    # tag (ARG/ENV APP_VERSION). The scheme is YYYY.MASTER.FIX, e.g. "2026.1.1"
    # (or "2026.1.1-3-g37b9dad" for builds ahead of the last tag). Falls back to
    # a dev placeholder for local runs.
    app_version: str = "0.0.0-dev"

    # Name dieses Knotens im Verbund mehrerer Server (app/services/knoten.py).
    # Leer = Hostname, im Container also die Container-ID. Auf einer
    # Einzelinstanz egal; im Verbund fest setzen, sonst heißt der Knoten nach
    # jedem Neuanlegen des Containers anders.
    node_id: str = ""

    # Periodically check the GitHub releases API for a newer version so the UI
    # can show an "update available" hint. Fails open (no hint) when GitHub is
    # unreachable, so it is safe in offline/air-gapped deployments. Disabled in
    # tests so the version endpoint never hits the network.
    update_check_enabled: bool = True

    # Release channel for the self-updater:
    #   "stable"  — only deploys published GitHub *releases* (a normal push to
    #               main no longer triggers an update).
    #   "beta"    — tracks numbered GitHub *pre-releases* (release candidates,
    #               e.g. v2026.2.1-beta.1) via the floating :beta images.
    #   "nightly" — tracks every commit on main via the :nightly images (this is
    #               what "beta" meant before the 3-channel split).
    # The admin-panel toggle (system_settings: "update.channel") takes priority;
    # this env value is only the fallback when no DB setting exists. NOTE: the
    # DB migration that renames the old "beta" (every-commit) channel to
    # "nightly" only touches the DB row — installs that select the channel purely
    # via this env var must set UPDATE_CHANNEL=nightly to keep every-commit
    # behaviour (UPDATE_CHANNEL=beta now means pre-releases only).
    update_channel: str = "stable"

    # Update mode for the self-updater. "auto" installs channel updates
    # automatically; "notify" disables automatic installs and emails the
    # superadmins instead (they update manually via the admin panel).
    # The admin-panel toggle (system_settings: "update.mode") takes priority;
    # this env value is only the fallback when no DB setting exists.
    update_mode: str = "auto"
    # How often the backend checks whether an update notification is due
    # (seconds). Relevant for mode "notify" and for notify_on_auto.
    update_notify_interval: int = 1800
    # How often the backend checks whether the license key is about to expire
    # and the superadmins should be told (seconds). Each warning stage is
    # emailed once per key, so the interval only bounds the delay.
    license_expiry_check_interval: int = 21600
    # Optional: also email the superadmins AFTER an update was installed
    # automatically (mode "auto"). The admin-panel checkbox
    # (system_settings: "update.notify_on_auto") takes priority; this env
    # value is only the fallback when no DB setting exists.
    update_notify_on_auto: bool = False

    license_key: str = ""
    app_base_url: str = "https://convoyplan.example.com"
    # Weitere Namen, unter denen die Instanz erreichbar sein soll (IP, .local,
    # zweiter DNS-Eintrag), Komma oder Leerzeichen getrennt. Caddy bekommt dafür
    # eigene Site-Blöcke (services/caddy_config.py), CORS und CSP nehmen sie mit.
    # Passkeys und Links (QR-Codes, Mails) bleiben bei app_base_url.
    additional_hosts: str = ""
    # Betriebsart (services/betriebsart.py): "selfhost" für eine Instanz, die
    # eine Organisation für sich betreibt, "hosting" für den Server, der viele
    # Organisationen trägt. Entscheidet über Standards, nicht über Funktionen.
    # Unbekannte Werte gelten als "selfhost".
    instance_mode: str = "selfhost"
    # Privater Ed25519-Schlüssel (32 Bytes, base64), mit dem der Hosting-Server
    # Datenstände je Empfänger signiert (services/datenstand.py). Nur dort gesetzt;
    # erzeugt mit scripts/datenschluessel-erzeugen.py. Der öffentliche steht im Code.
    datenstand_signaturschluessel: str = ""
    # Was der Installer abgefragt hat, als Vorschlag für den Setup-Assistenten
    # (GET /api/setup/status). Ohne sie tippte man die Domain zweimal, und wer im
    # Installer die interne CA gewählt hatte, bekam im Assistenten Let's Encrypt
    # vorausgewählt — auf einem Server ohne Erreichbarkeit aus dem Internet heißt
    # das: kein Zertifikat.
    setup_domain: str = ""
    setup_acme_email: str = ""
    setup_tls_mode: str = ""
    # Der zentrale Server des Herstellers. Selbst gehostete Instanzen leiten
    # Meldungen aus der Anwendung dorthin weiter (services/feedback_weiterleitung.py).
    # Leer = keine Weiterleitung (Instanz ohne Verbindung nach außen).
    central_url: str = "https://web.convoyplan.de"
    # Lizenzserver des Herstellers (services/lizenz_meldung_lauf.py): Die Instanz
    # meldet dort, wenn sie online ist, Fassung, Lizenz und Zahlen je
    # Organisation — keine Personen, keine Positionen. Offline läuft sie
    # unverändert weiter. Leer = nie melden.
    lizenzserver_url: str = "https://lizenz.convoyplan.de"
    # Meldung ohne gültige Lizenz abschalten (E9 im Lizenzserver-Plan). Mit
    # Lizenz gehört die Meldung zum Vertrag und gilt trotzdem.
    lizenz_meldung: bool = True
    # Firmware-Ablage für Tracker (services/firmware_angebot.py): ein statisches
    # HTTPS-Verzeichnis je Kanal mit manifest.json. Leer = keine Updates anbieten.
    tracker_firmware_url: str = "https://firmware.convoyplan.de"
    # Neueste Fassung der Begleit-App (services/app_fassung.py). Die App fragt nur
    # ihre Instanz. Leer = kein Update-Hinweis in der App.
    companion_fassung_url: str = (
        "https://raw.githubusercontent.com/RettTechSolutions/ConvoyPlan/app-fassung/companion.json"
    )
    # Bot-API für die Beiträge der Aktionsseiten (Fotos aus Telegram). Nur in
    # Tests anders; ein eigener Bot-API-Server ginge auch.
    telegram_api_url: str = "https://api.telegram.org"
    # Abholen von Telegram an/aus. Aus heißt: Bots bleiben eingetragen, es wird
    # nur nicht gefragt (für Instanzen ohne Ausgang nach api.telegram.org).
    telegram_enabled: bool = True
    # Graph-API von Meta für den WhatsApp-Eingang (services/whatsapp.py). Nur in
    # Tests anders.
    whatsapp_api_url: str = "https://graph.facebook.com/v26.0"
    # WhatsApp an/aus. Aus heißt: Webhook und Versand ruhen, Verbindungen bleiben
    # eingetragen (für Instanzen ohne Ausgang nach graph.facebook.com).
    whatsapp_enabled: bool = True
    # Vorschaubilder für Link-Beiträge (YouTube, TikTok) beim Eingang holen
    # (services/aktionsseite_vorschau.py). Aus: Links bleiben ohne Bild.
    link_vorschau_enabled: bool = True
    # Medien-Container (docker/medien), der Videos der Aktionsseite neu kodiert
    # (services/aktionsseite_video.py). Leer = Videos werden nicht angenommen.
    medien_url: str = "http://medien:8090"
    # Wurzelzertifikate, die die Instanz an ihre Tracker verteilt
    # (services/tracker_wurzeln.py): Pfad zu einer PEM-Datei mit höchstens drei
    # CA-Zertifikaten. Leer = die Instanz verwaltet keine Wurzeln.
    tracker_wurzeln: str = ""

    # Deployment environment. In "production" the app refuses to start with an
    # insecure JWT secret (fail-closed). Set APP_ENV=development to relax this
    # for local work; tests bypass the check (lifespan is not triggered there).
    app_env: str = "production"

    # Brute-force protection for authentication endpoints. Disabled in tests.
    # Also gates the upstream-quota throttles below.
    rate_limit_enabled: bool = True

    # Hourly per-caller budgets for the endpoints that spend a metered upstream
    # quota (see app/api/quota.py). Demo sessions get the smaller budget because
    # anyone can mint one via POST /api/auth/demo-session — without this, a
    # single free session could drain the instance's HERE/TomTom credits or pin
    # GraphHopper's CPU. Set a value to 0 to disable that throttle.
    quota_routing_per_hour: int = 240        # GraphHopper route calculations
    quota_routing_demo_per_hour: int = 40
    quota_geocode_per_hour: int = 600        # HERE / Photon address search
    quota_geocode_demo_per_hour: int = 100
    quota_traffic_per_hour: int = 600        # HERE / TomTom live traffic flow
    quota_traffic_demo_per_hour: int = 100

    # Check new passwords against the Have I Been Pwned k-anonymity range API.
    # Fails open (allows the password) if the service is unreachable, so it is
    # safe in offline/air-gapped deployments. Disabled in tests.
    password_breach_check_enabled: bool = True

    # Comma-separated list of allowed CORS origins, or "*". When unset in
    # production the app falls back to its own origin (see main.py); "*" in
    # development only.
    cors_origins: str = ""

    # Fernet key (urlsafe-base64, 32 bytes) used to encrypt MFA secrets at rest.
    # When empty, a key is derived deterministically from jwt_secret.
    mfa_encryption_key: str = ""

    # Ephemeral demo sessions. The superadmin toggle in the admin panel (stored
    # in system_settings under "demo.enabled") takes priority; DEMO_ENABLED is
    # the fallback when no DB setting exists.
    demo_enabled: bool = False
    # Lifetime of new demo sessions. Like demo_enabled, the admin-panel setting
    # (system_settings: "demo.session_hours") takes priority over this fallback.
    demo_session_hours: int = 24
    # Cooldown between two demo sessions from the same client IP. Enforced
    # against the `demo_origins` table, so it survives a backend restart (the
    # in-process rate limiter does not). 0 disables the cooldown. The
    # admin-panel setting (system_settings: "demo.ip_cooldown_hours") wins.
    demo_ip_cooldown_hours: int = 24
    # Nachfrage-Mail nach Ablauf einer Demo-Sitzung ("hat alles gepasst?").
    # Wie demo_enabled: die Einstellung im Admin-Portal
    # (system_settings: "demo.followup_enabled") geht vor, das hier ist der
    # Rückfall. Ohne konfiguriertes SMTP passiert ohnehin nichts.
    demo_followup_enabled: bool = True
    # Ziel der beiden Schaltflächen in der Nachfrage-Mail (Fragen stellen /
    # gemeinsame Sitzung vereinbaren).
    demo_followup_contact_url: str = "https://convoyplan.de/#kontakt"
    # Plausibilitätsprüfung der Adresse beim Demo-Start und vor der
    # Nachfrage-Mail (services/email_plausibel.py): Platzhalter, Wegwerf-
    # adressen, Tippfehler bei großen Anbietern, Domain ohne Mailserver (DNS).
    # Abschalten nur, wenn die Instanz kein DNS nach außen hat.
    email_plausibility_check: bool = True

    # Data retention (DSGVO Art. 5(1)(e)). Run by the `retention` cron container.
    retention_enabled: bool = True
    retention_positions_hours: int = 24      # live positions older than this are purged
    retention_audit_days: int = 365          # audit-log entries older than this are purged
    retention_share_links_days: int = 30     # revoked share links older than this are purged
    # Positionsverlauf der Aktionsseiten. Eine Fahrt dauert Tage; danach bleibt
    # der Verlauf noch einen Monat für Rückfragen und geht dann.
    retention_position_trail_days: int = 45
    # Verbindungsprotokoll der Fahrzeuge (services/verbindungsprotokoll.py).
    retention_verbindung_days: int = 14
    # Kontaktangaben aus dem Demo-Start (demo_leads). Länger als die Sitzung,
    # weil daran die Nachfrage und ein etwaiges Vertriebsgespräch hängen — aber
    # nicht dauerhaft.
    retention_demo_leads_days: int = 180
    # Gesperrte Adressen nach Rückläufern (services/bounces.py): so lange nach
    # dem letzten Rückläufer, dann wird die Adresse wieder angeschrieben.
    retention_email_sperren_days: int = 365
    # Abgeschlossene Meldungen samt Bild, ab der letzten Bearbeitung
    # (services/feedback_aufbewahrung.py, läuft im Backend). 0 = nie löschen.
    retention_feedback_days: int = 365
    retention_wiederherstellung_days: int = 14  # Wiederherstellungspunkte; der jüngste je Organisation bleibt
    # Rotierte und widerrufene Refresh-Tokens des MCP-Servers. Sie bleiben
    # absichtlich eine Weile stehen, nachdem sie tot sind: nur solange erkennt
    # die Wiederverwendungserkennung ein gestohlenes Token als Diebstahlsignal
    # statt es bloß als unbekannt abzulehnen.
    retention_oauth_tokens_grace_days: int = 30
    # Verwaiste Client-Registrierungen des MCP-Servers. Bei
    # Selbstregistrierung (DCR) legt *jeder* Verbindungsversuch eine Zeile an,
    # auch der abgebrochene — und die bliebe sonst für immer stehen. Gelöscht
    # wird nur, was keine Tokens und keine Codes mehr trägt; eine benutzte
    # Registrierung fällt erst darunter, wenn auch ihre Tokens weg sind.
    retention_oauth_clients_days: int = 7

    # ── MCP-Server ────────────────────────────────────────────────────────
    # Stellt die Fachdaten der Organisation als Model-Context-Protocol-Server
    # unter /mcp bereit, damit KI-Clients (Claude Desktop, Claude Code,
    # claude.ai) nach einem OAuth-2.1-Login darauf zugreifen können.
    #
    # Standardmäßig AUS. Das ist Absicht und keine Bequemlichkeit: der
    # Endpunkt öffnet Einsatzdaten für einen externen Modellanbieter, und
    # diese Entscheidung gehört dem Betreiber, nicht dem Auslieferungszustand.
    # Solange der Schalter aus ist, existieren weder /mcp noch die
    # Well-Known-Dokumente — eine Bestandsinstallation verhält sich unverändert.
    mcp_enabled: bool = False
    # Kanonische Resource-URI im Sinne von RFC 8707. Leer = aus app_base_url
    # abgeleitet (+ "/mcp"). Ohne abschließenden Schrägstrich, sonst passt sie
    # nicht mehr zur aud-Claim der ausgestellten Tokens.
    mcp_public_url: str = ""
    # Access-Tokens sind zustandslose JWTs und damit nicht einzeln widerrufbar.
    # Die kurze Laufzeit ist der Ersatz dafür: nach einem Widerruf bleibt ein
    # bereits ausgegebenes Token höchstens so lange gültig.
    mcp_access_token_ttl_minutes: int = 15
    mcp_refresh_token_ttl_days: int = 30
    # Dynamic Client Registration (RFC 7591). In der MCP-Revision 2026-07-28
    # nur noch MAY und als deprecated markiert, aber der einzige Weg, den
    # heutige Clients beherrschen. Wer den offenen Registrierungsendpunkt
    # nicht möchte, schaltet ihn ab und trägt Clients von Hand ein.
    mcp_allow_dcr: bool = True
    # Gültigkeit einer angefangenen Autorisierung: die Spanne, die der Benutzer
    # zum Anmelden und Zustimmen hat.
    mcp_authorize_request_ttl_minutes: int = 15
    # Gültigkeit des Autorisierungscodes zwischen Zustimmung und Token-Tausch.
    # Kurz, weil der Client ihn sofort einlöst (OAuth 2.1 empfiehlt <= 1 min).
    mcp_code_ttl_seconds: int = 60

    # Der fest eingebaute OAuth-Client der Begleit-App (``services/app_client.py``).
    # Die App meldet sich über den Browser des Systems an (RFC 8252), der Passkey
    # bleibt bei der Webseite. Unabhängig vom MCP-Schalter: mit ihm aus hängen
    # ``/authorize``, ``/token`` und ``/revoke`` nur noch an diesem Client.
    app_oauth_enabled: bool = True
    # Access-Tokens der App: kurz, aus demselben Grund wie bei MCP — sie stehen
    # in keiner Tabelle und lassen sich nicht einzeln zurückholen.
    app_oauth_access_token_ttl_minutes: int = 15
    # So lange lebt ein Refresh-Token der App **ohne Nutzung**: jede Nutzung
    # rotiert es und stellt ein neues mit voller Laufzeit aus. 90 statt der 30
    # von MCP, weil ein Planer die App oft nur zu Einsätzen öffnet.
    app_oauth_refresh_token_ttl_days: int = 90
    # Obergrenze für Werkzeugaufrufe je Verbindung und Minute. Ein Modell in
    # einer Schleife ist ein realistisches Lastprofil, kein Sonderfall — und
    # anders als ein Mensch merkt es nicht von selbst, dass es sich im Kreis
    # dreht. Greift für lesende wie schreibende Aufrufe.
    mcp_tool_calls_per_minute: int = 120
    # Client ID Metadata Documents (draft-ietf-oauth-client-id-metadata-
    # document-00). In der MCP-Revision 2026-07-28 der vorgesehene Nachfolger
    # der dynamischen Registrierung: die client_id ist dann eine HTTPS-URL,
    # unter der das Programm seine Angaben selbst veröffentlicht.
    #
    # STANDARDMÄSSIG AUS. Eingeschaltet ruft der Server eine Adresse ab, die
    # der Anfragende bestimmt — also genau die Form, aus der SSRF entsteht.
    # app/services/safe_fetch.py schränkt das hart ein (nur HTTPS, keine
    # privaten, Loopback-, Link-local- oder reservierten Adressen, keine
    # Weiterleitungen, kurze Zeitgrenzen, Größenlimit), aber DNS-Rebinding
    # bleibt als Restrisiko und ist dort benannt. Wer das nicht tragen will,
    # lässt den Schalter aus und bleibt bei MCP_ALLOW_DCR.
    mcp_allow_cimd: bool = False
    # Wie lange ein abgerufenes Metadatendokument als gültig gilt. Kurz genug,
    # dass eine zurückgezogene Registrierung zeitnah wirkt; lang genug, dass
    # nicht jede Autorisierung einen Abruf auslöst.
    mcp_cimd_cache_minutes: int = 60
    # Interactive API docs (Swagger UI at /docs, ReDoc at /redoc, schema at
    # /openapi.json). Always available in development environments. In
    # production they are disabled by default so the API surface is not exposed
    # publicly; set ENABLE_DOCS=true to opt back in (e.g. behind reverse-proxy
    # auth or on an internal network).
    enable_docs: bool = False

    # Offene, lizenzfreie Verkehrsdaten-Feeds (Baustellen/Sperrungen). Jeder
    # Eintrag ist "format|url" (oder nur "url" → Standardformat "mobidata_bw");
    # mehrere Einträge kommasepariert. Unterstützte Formate:
    #   - "mobidata_bw"  MobiData-BW-/CIFS-GeoJSON (Baden-Württemberg)
    #   - "berlin_viz"   Berliner Verkehrsinformationszentrale (GeoJSON)
    #   - "datex2"       DATEX II v2 (europäischer Standard) — z. B. Länder-Feeds
    #                    aus der mobilithek für bundesweite Abdeckung.
    # Weitere Regionen lassen sich hier ergänzen. Leeren String → deaktiviert.
    opendata_traffic_enabled: bool = True
    opendata_traffic_feeds: str = (
        "mobidata_bw|https://api.mobidata-bw.de/datasets/traffic/roadworks/roadworks_geojson.json,"
        "berlin_viz|https://api.viz.berlin.de/daten/baustellen_sperrungen_viz.json"
    )
    # Zugangsdaten für Feeds, die einen API-Key/Token im HTTP-Header erwarten —
    # etwa ASFINAG (AT) oder opentransportdata.swiss (CH). Bewusst getrennt von
    # opendata_traffic_feeds, damit die Feed-Liste keine Geheimnisse enthält und
    # unverändert weitergegeben werden kann.
    # Ein Eintrag ist "host|Header-Name:Wert", mehrere kommasepariert:
    #   api.opentransportdata.swiss|Authorization:Bearer eyJ...
    # Der Header wird nur an Anfragen an genau diesen Host gehängt. Header-Werte
    # dürfen deshalb kein Komma enthalten.
    opendata_traffic_api_keys: str = ""
    # Client-Zertifikat (PEM mit Zertifikat + privatem Schlüssel) für DATEX-II-
    # Feeds, die per mTLS geschützt sind — insbesondere der mobilithek-Broker.
    # Pfad zur PEM-Datei; nur nötig für zugangsbeschränkte "datex2"-Feeds.
    opendata_traffic_client_cert: str = ""
    # CA-/Vertrauenskette (PEM) zum Verifizieren des Broker-Servers — NUR nötig,
    # wenn der Broker eine wirklich private CA nutzt. Leer = öffentlicher
    # Trust-Store (Standard). Achtung: Der mobilithek-Broker (mobilithek.info:8443)
    # nutzt ein öffentliches Telekom-Serverzertifikat — hier NICHT setzen, sonst
    # scheitert die TLS-Verifikation ("self-signed cert in chain").
    opendata_traffic_ca_cert: str = ""

    # Stellplatz-Informationsdienst (SID) von Toll Collect, statische Daten: die
    # HTTPS-Abruf-URL des Abonnements in der Mobilithek ("…/subscription/<ID>/
    # clientPullService?subscriptionID=<ID>"). Nur auf dem Hosting-Server, für den
    # Rastplatz-Import (services/rastplatz_sid_lauf.py). Authentifiziert wird mit
    # demselben Client-Zertifikat wie die Baustellen-Feeds
    # (opendata_traffic_client_cert). Leer = Import nicht verfügbar.
    sid_statisch_url: str = ""

    # Live-Verkehrslage (Fließgeschwindigkeit/Stau) von kommerziellen Anbietern.
    # Vollständig vorbereitet, aber inaktiv, solange kein Key gesetzt ist —
    # sobald eine Installation einen eigenen API-Key hinterlegt, fließt die
    # Verkehrslage automatisch in die Karte. Kein Key ⇒ Feature einfach aus.
    # Hinweis: Die Anzeige von HERE-/TomTom-Verkehrsdaten auf einer
    # OSM-Basiskarte kann lizenzpflichtig sein — vor produktivem Einsatz die
    # Nutzungsbedingungen des jeweiligen Anbieters prüfen (Verantwortung der
    # jeweiligen Installation).
    here_traffic_api_key: str = ""
    tomtom_traffic_api_key: str = ""
    # Bei mehreren gesetzten Keys die Quelle erzwingen ("here"/"tomtom");
    # leer = automatisch (HERE bevorzugt).
    traffic_flow_provider: str = ""

    # HERE-API-Key für die Adresssuche (Geocoding & Search). Ist er gesetzt,
    # läuft die Adresssuche über HERE (serverseitig proxied, der Key verlässt
    # den Server nie); sonst fällt sie auf das offene Photon (komoot) zurück.
    # HERE gibt EINEN Key für alle Produkte aus — ist hier keiner gesetzt, wird
    # automatisch der HERE-Traffic-Key (ENV oder Admin-Panel) mitbenutzt, sodass
    # der Key nur einmal hinterlegt werden muss.
    here_api_key: str = ""

    # Kostendeckel für die HERE-Adresssuche: maximal so viele HERE-Anfragen pro
    # Kalendermonat. Ist der Deckel erreicht, fällt die Adresssuche für den Rest
    # des Monats automatisch auf das kostenlose Photon zurück (kein Ausfall,
    # keine Kosten). Zählt nur echte HERE-Aufrufe; Photon-Anfragen sind gratis
    # und zählen nicht. HEREs Base-Plan enthält 30.000 Transaktionen/Monat
    # gratis — der Standard 25.000 lässt bewusst Puffer, damit nie abgerechnet
    # wird. 0 = kein App-Deckel (dann greift nur HEREs eigenes Kontingent).
    here_monthly_limit: int = 25000

    # ── Systemüberwachung (Admin → Systemübersicht) ──────────────────────────
    # Der Collector läuft im Backend-Prozess und schreibt im Sampling-Intervall
    # eine Zeile mit Hardware-, Container- und Nutzungskennzahlen. Rohdaten
    # tragen die Detailcharts, die daraus verdichteten Tagesaggregate die
    # Monatsberichte (und überleben die Rohdaten-Aufbewahrung deutlich).
    system_metrics_enabled: bool = True
    system_metrics_interval: int = 300            # Sekunden zwischen zwei Stichproben
    system_metrics_retention_days: int = 90       # Aufbewahrung der Rohstichproben
    system_metrics_daily_retention_days: int = 1095   # Aufbewahrung der Tagesaggregate
    # Pfade, deren Belegung erfasst wird. "/" liegt auf dem Docker-Dateisystem
    # des Hosts, die übrigen sind die Volumes der Instanz. Pfade auf demselben
    # Dateisystem werden automatisch zusammengefasst.
    system_metrics_disk_paths: str = "/,/uploads,/update_status"

    # Container-Zustand über die Docker-Engine-API. Standardweg ist der
    # Sidecar `dockerproxy` (docker-socket-proxy), der nur lesende Aufrufe
    # durchlässt — der rohe Docker-Socket im von außen erreichbaren Backend
    # wäre gleichbedeutend mit Root auf dem Host. Alternativ direkt:
    # DOCKER_API_URL=unix:///var/run/docker.sock (Socket dann selbst mounten).
    docker_metrics_enabled: bool = True
    docker_api_url: str = "http://dockerproxy:2375"
    # Zusätzlich CPU/RAM je Container abfragen (ein Extra-Aufruf pro Container).
    docker_stats_enabled: bool = True

    # Optional API key that protects the interactive docs. When set, the docs
    # are served (no ENABLE_DOCS needed) but require the key: sign in once via
    # the form at /docs/login (the result is an HttpOnly session cookie), or
    # send the key as the X-API-Key header. Deliberately NOT accepted as a
    # ?key=... query parameter — that would put it in proxy access logs, the
    # browser history and possibly the Referer. Recommended when the host is
    # reachable externally. Leave empty to serve the docs unprotected (dev
    # convenience). See app/api/docs_ui.py.
    docs_api_key: str = ""

    # JVM-Optionen des GraphHopper-Containers (siehe docker-compose.yml),
    # dem Backend zusaetzlich durchgereicht. Der Preview-Endpunkt fuer den
    # Regionswechsel (app/api/routes/region.py) liest daraus den aktiven
    # -Xmx-Wert: Dieser Heap ist waehrend eines Imports "zurueckgewinnbar",
    # weil der Updater den laufenden GraphHopper darauf verkleinert.
    java_opts: str = "-Xmx8g -Xms1g -XX:+UseG1GC"

    # Region des Installers (dieselben Werte wie beim GraphHopper-Container).
    # Gilt, solange es keine `.region` gibt — also bis zum ersten Wechsel im
    # Admin-Portal. Leer = Werkseinstellung DACH (alte Compose-Datei).
    osm_download_url: str = ""
    osm_filename: str = ""

    class Config:
        env_file = ".env"


settings = Settings()
