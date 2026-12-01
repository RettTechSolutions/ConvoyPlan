# Skalierung: mehrere Docker-Server zu einer Instanz zusammenschalten

Stand: Plan, nicht umgesetzt. Ziel ist der Hosting-Server (`INSTANCE_MODE=hosting`).
Selbst gehostete Instanzen bleiben ein Server mit einer Compose-Datei — und zwar mit
**demselben** Code (siehe „Betriebsart" in `CLAUDE.md`: keine zweite Codebasis).

## Ausgangslage, ehrlich

ConvoyPlan ist heute eine **Ein-Prozess-, Ein-Host-Anwendung**. Das ist keine
Nachlässigkeit, sondern an vielen Stellen bewusst so entschieden und dokumentiert
(„im Speicher, nicht in der Datenbank"). Ein zweiter Backend-Container hinter einem
Load-Balancer wäre deshalb nicht „doppelt so schnell", sondern **falsch**:

- Ein Fahrer auf Knoten A sieht die Position eines Fahrzeugs nicht, das über Knoten B
  sendet (`tracking_manager` verteilt nur an die eigenen WebSockets).
- Dasselbe Fahrzeug ließe sich auf A und B gleichzeitig belegen (`belegung.belegungen`).
- Eine Passkey-Challenge von A wäre auf B unbekannt — Anmeldung scheitert zufällig.
- Der Updater hielte auf A ein Update zurück, auf B nicht (`anwesenheit` zählt lokal).
- Mehrere Backends starten gleichzeitig Migrationen (`docker-entrypoint.sh`, kein Lock).

Bevor gebaut wird, muss deshalb klar sein, **wofür** skaliert wird. Drei Gründe, drei
verschiedene Antworten:

| Grund | Was hilft | Aufwand |
|---|---|---|
| RAM/CPU knapp (meist: GraphHopper, Import) | Dienste auf eigene Hosts auslagern — Phase 1 | klein |
| Viele gleichzeitige Nutzer/WebSockets | Backend-Replikate mit gemeinsamem Zustand — Phase 2 | groß |
| Ausfallsicherheit (ein Host darf sterben) | Phase 2 + Datenbank-HA + Routing doppelt — Phase 3 | groß |

**Empfehlung:** Zuerst messen (Systemübersicht hat die Zahlen: `SYSTEM_METRICS_*`,
Container-Stats). Ein Backend-Prozess mit asyncio trägt bei diesem Lastprofil sehr
viel; der Engpass ist erfahrungsgemäß GraphHopper (Import 10 GB Heap für Österreich,
DACH deutlich mehr). Phase 1 löst das ohne Eingriff in die Anwendungslogik. Phase 2
erst, wenn die Messung sagt, dass das Backend selbst limitiert — oder wenn
Ausfallsicherheit vertraglich zugesagt werden soll.

## Zielbild

```
                Internet
                   │
            ┌──────┴──────┐
            │ Edge (Caddy)│  TLS, Load-Balancing, sticky für WS optional
            └──┬───────┬──┘
   WireGuard   │       │
   ┌───────────┴┐    ┌─┴──────────┐
   │ app-1      │    │ app-2      │  backend, frontend (je n Replikate)
   └─────┬──────┘    └─────┬──────┘
         │  Valkey (Zustand, Pub/Sub)
   ┌─────┴─────────────────┴─────┐
   │ db: PostGIS (+ Replika)     │
   └─────────────────────────────┘
   ┌─────────────┐  ┌───────────┐  ┌──────────────┐
   │ routing-1/2 │  │ medien    │  │ overpass     │  zustandslose HTTP-Dienste
   │ GraphHopper │  │ ffmpeg    │  │ (optional)   │
   └─────────────┘  └───────────┘  └──────────────┘
```

Rollen statt Hosts: jeder Server bekommt per Compose-Profil eine oder mehrere Rollen
(`app`, `db`, `routing`, `medien`, `edge`). Ein Server mit allen Rollen ist exakt die
heutige Installation.

### Warum nicht Swarm oder Kubernetes

Geprüft, abgelehnt für den Anfang:

- **Updater, Installer, Regionswechsel, Graph-Deploy** sind auf `docker compose` und
  den lokalen Docker-Socket gebaut (`docker/updater/`, `switch-region.sh`,
  `graphhopper-deploy.sh`). Swarm ändert `depends_on`, Healthcheck-Semantik und
  Volume-Verhalten — all das ist mit Tests abgesichert, die neu geschrieben werden
  müssten.
- **Kubernetes** ist für einen Hosting-Server mit einer Handvoll Hosts Betriebsaufwand
  ohne Gegenwert, und es bricht mit der Zusage, dass Hosting und Selfhost derselbe
  Stack sind.

Stattdessen: **Compose je Host, Rollen per Profil, verbunden über WireGuard**, Edge-Caddy
verteilt. Wenn das später nicht reicht, ist der Schritt zu Swarm/K8s kleiner, weil der
Zustand dann schon aus dem Prozess heraus ist (Phase 2). Die Phase-2-Arbeit ist also
in keinem Fall verloren.

## Phase 0 — Messen und Vorbereiten (ohne Verteilung)

1. **Lastprofil festhalten**: Spitzen bei WebSockets (`tracking_manager`), Routing-Dauer,
   Heap von GraphHopper, DB-Verbindungen. Grundlage ist die Systemübersicht; fehlt eine
   Zahl (z. B. offene WebSockets je Knoten), kommt sie als Kennzahl dazu.
2. **Migrations-Lock**: `alembic/env.py` nimmt vor `run_migrations` ein
   `pg_advisory_lock` (fester Schlüssel). Schadet im Einzelbetrieb nicht und ist
   Voraussetzung für alles Weitere. Test: zwei parallele `alembic upgrade head` gegen
   eine Datenbank, einer wartet.
3. **Knotenkennung**: `NODE_ID` (Standard: Hostname) in `config.py`, in Logs,
   Systemübersicht und `/health`. Ohne sie ist jeder Fehler im Verbund unauffindbar.

## Phase 1 — Dienste auslagern (Anwendung bleibt ein Prozess)

Ein Backend, eine Datenbank, aber schwere Dienste auf eigenen Hosts. Das bringt den
größten Gewinn für den kleinsten Eingriff.

### 1a Netz

- **WireGuard** zwischen allen Hosts, eigenes Subnetz. Keine Dienstports ins Internet
  (heute: `db` nur an `127.0.0.1`, Backend gar nicht veröffentlicht — so bleibt es,
  nur eben am WireGuard-Interface).
- Dienste werden über feste interne Adressen angesprochen; die Variablen gibt es schon:
  `GRAPHHOPPER_URL`, `MEDIEN_URL`, `OVERPASS_URLS`, `DATABASE_URL`.
- Installer bekommt einen Modus `--rolle <rollen>` und `--verbund <wg-config>`.

### 1b GraphHopper auf eigenem Host

Das ist der eigentliche Hebel — und der heikelste Teil, weil heute vier Stellen über
**gemeinsame Volumes** auf demselben Host zusammenarbeiten:

- Backend liest `osm_data`/`gh_graph` lesend (`graph_aufbau.py`: läuft ein Neuaufbau?
  `region.py`: Plattenplatz für die Vorschau).
- Updater (`graphhopper-deploy.sh`, `region-hook.sh`, `switch-region.sh`) liest
  Fingerprint, `edges`, `.lm_vorbereitung` und startet Container.

Lösung: **Der Routing-Host bekommt einen eigenen Updater** (Rolle `routing`), der nur
`graphhopper` und `osmium` verwaltet. Der Zustand, den das Backend bisher vom Volume
liest, kommt stattdessen als kleine **Statusdatei über HTTP**: ein Sidecar am
Routing-Host (oder der Updater selbst) liefert `GET /graph/zustand` mit Fingerprint-
Zeit, `edges` ja/nein, `.lm_vorbereitung` ja/nein, freiem Platz. `graph_aufbau.py`
und die Plattenabfrage in `region.py` lesen aus einer Quelle-Abstraktion:
Volume (Einzelhost, Standard) oder URL (`GRAPH_STATUS_URL`).

Die Regeln aus `CLAUDE.md` („Der Routing-Graph und der Deploy") gelten unverändert —
sie werden nur an anderer Stelle ausgewertet. `test_graph_aufbau.py` bekommt die
URL-Quelle als zweiten Fall; die Entscheidung selbst bleibt dieselbe Funktion.

Regionswechsel: das Backend schreibt den Wunsch heute nach `/update_status`. Im
Verbund geht er an den Updater des Routing-Hosts (dieselbe Datei auf dessen Volume,
geschrieben über einen authentifizierten Endpunkt des Sidecars). **Nicht** das
Volume per NFS teilen: GraphHopper per MMAP über NFS ist langsam und bei
Verbindungsabbruch ein `SIGBUS`.

### 1c Medien und Overpass

- `medien` ist zustandslos — Host wechseln, `MEDIEN_URL` setzen, fertig. **Aber**: das
  Video landet heute unter `/uploads/aktionsseite/videos/` auf dem Backend-Host; der
  Medien-Container gibt Bytes zurück, das passt.
- Eigene Overpass-Instanz (Plan `2026-10-09-eigene-overpass-instanz.md`) gehört auf
  denselben oder einen eigenen Host; das entschärft auch das Zwei-Slot-Limit.

### 1d Datenbank auf eigenem Host

- PostGIS auf eigenem Host oder Managed (Hetzner/IONOS/… mit PostGIS-Unterstützung
  prüfen). `retention` läuft weiter genau einmal, als Container beim Backend.
- Backups: heute Sache der Installation; im Verbund ein eigener Punkt (pgBackRest
  oder Snapshot des Anbieters), mit Wiederherstellungsprobe.

**Ergebnis Phase 1:** Backend und Frontend auf einem Host, Routing/Medien/DB
woanders. Keine Änderung an Tracking, Belegung, Anmeldung. Für die meisten
Lastprobleme genügt das.

## Phase 2 — Mehrere Backend-Replikate

Erst hier wird es teuer. Voraussetzung: **jeder** prozesslokale Zustand ist
eingeordnet. Bestandsaufnahme vom 2026-12-01 (`grep` über `backend/app`):

### A — muss geteilt werden (sonst falsche Ergebnisse)

| Zustand | Ort | Geteilt über |
|---|---|---|
| WebSocket-Broadcast Tracking | `tracking.tracking_manager` | Pub/Sub je Konvoi |
| Quittungs-Dedupe (`client_id`), „Position gelöscht"-Sperre | `tracking_manager._acks/_cleared` | Key mit TTL |
| Fahrzeugbelegung, letzter Halter (Nahfunk-Schlüssel!) | `belegung.belegungen` | Key mit TTL, atomar (`SET NX`) |
| Positionsquelle (Tracker hat Vorrang) | `positionsquelle.positionsquellen` | Key mit TTL |
| Passkey-Challenges | `passkey._offen` | Key mit TTL, `GETDEL` (einmalig!) |
| Rate-Limit Anmeldung | `rate_limit` | Zähler mit Fenster |
| Kontingente Routing/Geocode/Verkehr | `api/quota.py` | Zähler mit Fenster |
| Aktivität, Fahrer-Links, Online-Anzeige | `activity`, `anwesenheit.fahrer_links`, `users._connections` | Hash je Knoten + Summe |
| MCP-Subscriptions | `mcp/subscriptions._bus` | hängt am Tracking-Pub/Sub |
| Overpass-Slots (2 je **Ausgangs-IP**) | `overpass._SLOTS` | verteilte Semaphore — nur nötig, wenn Knoten sich eine IP teilen |

### B — darf lokal bleiben, braucht aber Invalidierung im Verbund

| Zustand | Ort | Auslöser |
|---|---|---|
| Antwort der Aktionsseite | `api/routes/aktionsseite._cache` | Freigabe/Zurückziehen, Modul-Entzug (`org_module`) |
| Aktive Konvois für Positionsverlauf | `positionsverlauf._aktiv` | Seite an/aus |

Ein Kanal `invalidieren:<name>` per Pub/Sub; jeder Knoten leert lokal. Wichtig, weil
`CLAUDE.md` zusagt, dass ein Entzug **sofort** wirkt.

### C — bleibt lokal (Cache, Ergebnis identisch)

Overpass-Antworten, Kacheln (`tile_proxy`, `tile_cache`-Volume), `static_map`,
Versions-/Changelog-Cache, CIMD-Cache, Regionsumrisse. Kostet je Knoten einen
Abruf mehr, sonst nichts. Firmware-Image: jeder Knoten lädt einmal selbst.

### Der gemeinsame Speicher: Valkey

Entscheidung: **Valkey** (Redis-kompatibel, BSD-lizenziert, Linux Foundation). Redis
selbst wäre als getrennter Dienst lizenzrechtlich auch tragbar (seit 8.0 wieder AGPL
als Option), hat aber 2024 schon einmal die Lizenz gewechselt — für ein Produkt, das
auch kommerziell lizenziert wird, ist BSD die ruhigere Abhängigkeit.

Erwogen und verworfen: **Postgres `LISTEN/NOTIFY`** für alles. Charmant (keine neue
Komponente), aber: 8000 Byte Nutzlast, je Knoten eine dauerhaft gehaltene Verbindung
außerhalb des Pools, keine TTL-Keys — Belegung und Challenges würden zu Tabellen mit
Aufräumschleifen. Für die Positionsfrequenz von Trackern und Fahrer-Links das falsche
Werkzeug.

Umsetzung als **Schnittstelle mit zwei Implementierungen**, gewählt über
`CLUSTER_STORE_URL`:

- leer (Standard, Selfhost): die heutigen In-Memory-Klassen, unverändert.
- `redis://…`: Valkey-Implementierung.

Damit bleibt der Selbsthoster bei einem Container weniger und die bestehenden Tests
laufen gegen die In-Memory-Fassung weiter. Jede Klasse aus Tabelle A bekommt einen
**gemeinsamen Vertragstest**, der gegen beide Implementierungen läuft
(`tests/test_cluster_store_vertrag.py`, Valkey als Service im Backend-Job). Die
Logik (`Belegungen`, `FahrerLinks`, …) bleibt rein und ohne Netz testbar, wie heute —
nur der Speicher darunter wird austauschbar.

Fallstricke, die man vorher kennen muss:

- **Belegung ist ein Konflikt, kein Cache.** Zwei Geräte auf zwei Knoten, dasselbe
  Fahrzeug, dieselbe Millisekunde: nur `SET NX PX` (bzw. Lua-Skript für „halten oder
  übernehmen") ist richtig. Ein Lesen-dann-Schreiben ist es nicht.
- **Ausfall von Valkey**: Positionen werden trotzdem geschrieben (Datenbank), nur der
  Live-Broadcast fehlt. Lieber verzögert als gar nicht — Rückfall: Clients holen die
  letzte Position per REST nach (prüfen, welche Ansichten das schon können). Belegung fällt bei Ausfall
  **offen** (niemand wird abgewiesen), wie „Clients ohne `client`" heute.
- **Reihenfolge**: Pub/Sub garantiert sie je Kanal, nicht über Kanäle. Positionen
  tragen Zeitstempel; das `where recorded_at < excluded.recorded_at` in der
  Datenbank bleibt die Wahrheit.

### Hintergrundschleifen: genau einmal im Verbund

`main._lifespan` startet heute je Prozess sieben Schleifen. Im Verbund:

| Schleife | Verhalten |
|---|---|
| `telegram_schleife` | schon richtig (`pg_try_advisory_lock` je Bot) |
| `update_notify_loop`, `deploy_alert_loop`, `lizenz_ablauf_loop`, `weiterleitung_loop` | **einmal**: Leader per `pg_try_advisory_lock` (Muster aus Telegram übernehmen, als Hilfsfunktion `nur_einmal(name)`) |
| `metrics_collector_loop` | **je Knoten**, mit `NODE_ID` in der Zeile — es sind Host-Kennzahlen |
| `anwesenheit_loop` | **je Knoten** schreiben (jeder Host hat seinen Updater), aber die **Summe aller Knoten** — aus Valkey |
| `retention`-Container | genau einer im Verbund (Rolle `app` auf *einem* Host, oder Leader-Lock im Job) |

**PgBouncer-Falle:** Session-Advisory-Locks funktionieren nicht über PgBouncer im
Transaction-Modus, und asyncpg-Prepared-Statements ebenso wenig ohne
`statement_cache_size=0`. Entweder kein PgBouncer (Pools je Knoten klein halten,
`max_connections` rechnen: Knoten × Pool × Prozesse) oder Session-Modus. Empfehlung
für den Anfang: **kein PgBouncer**.

### Dateien

`/uploads` (Logos, Videos der Aktionsseite, Bildschirmfotos der Meldungen) und
`/certs` müssen alle App-Knoten sehen. Zwei Wege:

- **S3-kompatibler Speicher** (MinIO selbst oder Anbieter) hinter einer kleinen
  Schnittstelle `ablage.lesen/schreiben/loeschen`. Sauber, aber jede Stelle, die heute
  einen Pfad öffnet, muss umgestellt werden; der Organisations-Export (ZIP mit Videos)
  und `aufraeumen` (Videos ohne Zeile, älter als 30 min) inklusive.
- **NFS/Hetzner Storage Box** gemountet als `/uploads`. Null Codeänderung, aber ein
  weiterer Single Point of Failure und langsam bei vielen kleinen Dateien.

Empfehlung: **NFS für den Start**, die Schnittstelle trotzdem einziehen, wenn ohnehin
an der Stelle gearbeitet wird. Bilder der Aktionsseite liegen als `bytea` in der
Datenbank und sind nicht betroffen.

### Edge und WebSockets

- Caddy am Edge mit `reverse_proxy` auf alle App-Knoten, `health_uri /health`,
  `lb_policy least_conn`. WebSockets brauchen **kein** Sticky, sobald der Broadcast
  über Valkey läuft; ein Abriss beim Knotenwechsel ist für die Clients ein Funkloch,
  und das ist der Normalfall (Belegung gibt bei Abriss nicht frei).
- `FORWARDED_ALLOW_IPS` von `*` auf die WireGuard-Adresse des Edge-Caddy setzen —
  sobald das Backend auf einem Interface lauscht, das nicht nur Caddy erreicht, ist
  `*` nicht mehr vertretbar (Kommentar in `docker-compose.yml` sagt genau das).
- `/mcp` (Streamable HTTP mit Sitzung) prüfen: hält das SDK Sitzungszustand im
  Prozess, braucht `/mcp` Sticky-Routing per Kopfzeile `Mcp-Session-Id`.

### Updates im Verbund

Das ist der Punkt, an dem Phase 2 am ehesten scheitert, wenn man ihn unterschätzt.

- **Rollierend, nicht gleichzeitig**: Updater je Host, aber ein Koordinator (Lock in
  Valkey oder Datenbank) lässt immer nur einen App-Knoten zugleich tauschen. Sonst ist
  der Dienst für die Dauer des Starts weg.
- **Schema-Kompatibilität**: `docker-entrypoint.sh` bricht ab, wenn das Image älter als
  das Schema ist. Beim rollierenden Update laufen alte Knoten gegen das neue Schema
  weiter (ok), aber ein **Neustart** eines alten Knotens während des Rollouts scheitert.
  Daraus folgt eine Regel für Migrationen: **expand/contract** — eine Migration fügt
  hinzu, ein späteres Release entfernt. Spalte umbenennen oder `NOT NULL` ohne Standard
  in einem Schritt geht im Verbund nicht mehr. Das muss in `CLAUDE.md` und als
  CI-Prüfung (z. B. alter Backend-Stand gegen neues Schema, Smoke-Test) landen.
- **Rückhalt bei Anwesenheit** (`anwesenheit.sh`) wird verbundweit: die Zahlen kommen
  aus der Summe, die Entscheidung trifft der Koordinator.

## Phase 3 — Ausfallsicherheit

Nur, wenn sie zugesagt wird. Dann:

- **PostGIS-HA**: Patroni mit etcd (3 Knoten) oder Managed mit Failover. Streaming-
  Replika allein ist Datensicherung, keine Hochverfügbarkeit.
- **Valkey**: Sentinel (3) oder akzeptieren, dass sein Ausfall nur Live-Broadcast und
  Belegung trifft (siehe Rückfall oben). Für den Anfang: Letzteres.
- **Routing doppelt**: zwei GraphHopper-Hosts. Den Graphen **nicht** auf jedem bauen
  (Stunden, 10+ GB Heap), sondern einmal bauen und das fertige Verzeichnis verteilen —
  das Format ist bei MMAP und RAM_STORE identisch, und der Fingerprint sagt, ob es
  passt. Ein Regionswechsel wird damit verbundweit: bauen, verteilen, nacheinander
  tauschen. Das berührt `switch-region.sh` und die Fälle in `test_switch_region.sh`
  grundlegend und ist ein eigener Plan.
- **Edge doppelt**: zwei Caddy mit Floating-IP oder DNS-Failover; Zertifikate in
  gemeinsamem Speicher (Caddy unterstützt Storage-Module, sonst NFS für `caddy_data`).

## Reihenfolge und grober Aufwand

| Schritt | Inhalt | Risiko |
|---|---|---|
| 0 | Messen, Migrations-Lock, `NODE_ID` | gering, nützt sofort |
| 1a/1d | WireGuard, DB auslagern | gering |
| 1b | GraphHopper-Host, Graph-Status über HTTP, Updater-Rolle `routing` | mittel — vier Stellen mit eigenen Tests |
| 1c | Medien, Overpass | gering |
| 2.1 | Store-Schnittstelle + Vertragstests, In-Memory-Fassung (keine Verhaltensänderung) | gering |
| 2.2 | Valkey-Fassung, Tracking-Pub/Sub, Belegung, Challenges | hoch — Kern des Live-Betriebs |
| 2.3 | Leader-Lock für Schleifen, Anwesenheit verbundweit | mittel |
| 2.4 | `/uploads` geteilt, Edge-Caddy, `FORWARDED_ALLOW_IPS` | mittel |
| 2.5 | Rollierende Updates, expand/contract als Regel und CI-Prüfung | hoch |
| 3 | HA für DB, Routing, Edge | hoch, nur bei Bedarf |

## Tests, die es dafür braucht

- **Vertragstests** je geteiltem Zustand gegen In-Memory und Valkey (s. o.).
- **Zwei-Knoten-Test in der CI** (neuer Job, Compose mit 2 × Backend, Valkey,
  PostGIS, Caddy): Position über Knoten A, WebSocket an Knoten B bekommt sie; Belegung
  auf A, zweites Gerät auf B wird abgewiesen; Passkey-Optionen von A, Anmeldung über B;
  Aktionsseite freigeben über A, Antwort von B sofort ohne den Beitrag-Cache-Stand.
- **Migrations-Lock**: zwei gleichzeitige Starts, ein Upgrade.
- **Graph-Status über HTTP**: dieselben Fälle wie `test_graph_aufbau.py`, Quelle URL.
- **Schema-Rückwärtskompatibilität**: Image `n-1` startet gegen Schema `n`.

## Offene Entscheidungen (Hersteller, nicht Code)

1. Wird Ausfallsicherheit verkauft? Davon hängt ab, ob Phase 3 überhaupt kommt.
2. Datenstandort: Alle Knoten in Deutschland/EU, ein Anbieter oder verteilt? Bestimmt
   Latenz zwischen DB und App (Ziel < 2 ms, also ein Rechenzentrum).
3. Managed-Datenbank oder selbst betrieben? Managed nimmt Phase 3 für die DB ab,
   kostet aber PostGIS-Version und Erweiterungen als Abhängigkeit.
4. Bleibt Auto-Update im Verbund an, oder wird dort von Hand ausgerollt? Für den
   Hosting-Server spricht viel für Letzteres, solange 2.5 nicht steht.
