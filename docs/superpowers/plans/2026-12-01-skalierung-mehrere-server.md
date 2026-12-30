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

**Entschieden (2026-12-01): mehr Last und Ausfallsicherheit.** Damit sind alle drei
Phasen gesetzt, Phase 3 ist kein „bei Bedarf" mehr. Gemessen wird trotzdem zuerst
(Systemübersicht: `SYSTEM_METRICS_*`, Container-Stats) — nicht um zu entscheiden *ob*,
sondern um die Knoten richtig zu bemessen. Der Engpass ist erfahrungsgemäß GraphHopper
(Import 10 GB Heap für Österreich, DACH deutlich mehr), nicht das Backend.

### Was „ausfallsicher" heißt, muss vorher in Zahlen stehen

Ohne Ziel lässt sich nichts dimensionieren. Vorschlag als Ausgangspunkt:

| Ereignis | Ziel |
|---|---|
| Ein beliebiger Host fällt aus | Anmeldung, Planung, Live-Tracking nach ≤ 60 s wieder da; Clients verbinden selbst neu |
| Datenbank-Primary fällt aus | automatisches Failover ≤ 30 s; **kein** Verlust bestätigter Schreibvorgänge (RPO 0) |
| Routing-Host fällt aus | Routing läuft auf dem zweiten weiter, ohne Unterbrechung |
| Update | keine Unterbrechung (rollierend) |
| Rechenzentrum fällt aus | **nicht** abgedeckt — Backup in zweitem Standort, Wiederanlauf in Stunden |

RPO 0 heißt synchrone Replikation (Patroni `synchronous_mode`): jede Transaktion wartet
auf die Replika. Bei < 1 ms zwischen den Hosts unkritisch, zwischen Rechenzentren nicht —
deshalb ist der letzte Punkt bewusst ausgenommen. Wer RZ-Ausfall abdecken will, zahlt
mit Latenz bei jedem Schreiben oder mit RPO > 0.

### Mindestens drei Hosts

Zwei Server sind **keine** Ausfallsicherheit. Fällt bei zweien die Verbindung aus,
kann keiner entscheiden, ob er allein weitermachen darf (Split-Brain): entweder beide
schreiben (Datenverlust beim Zusammenführen) oder keiner (Ausfall). etcd, Patroni und
Valkey-Sentinel brauchen deshalb ein Quorum aus drei. Mindesttopologie:

| Host | Rollen | Bemessung (Anhalt, nach Phase 0 anpassen) |
|---|---|---|
| node-1, node-2, node-3 | `app` (Backend, Frontend, Caddy), Valkey + Sentinel | gleich groß; Größe nach Lastprofil |
| routing-1, routing-2 | `routing` (GraphHopper, osmium) | RAM nach Region: Import-Heap + Seitencache des Graphen |
| — | IONOS DBaaS PostgreSQL (Primary + 2 Standby), Object Storage, Network Load Balancer | gemietet |

Fünf Maschinen plus drei gemietete Dienste. Kleiner geht es nur, wenn GraphHopper auf
node-1/2 mitläuft — dann frisst ein Import dort den RAM, den Backend und Valkey im
Fehlerfall brauchen. Nicht empfohlen. Das Quorum der Datenbank stellt bei IONOS-DBaaS
der Anbieter; das für Valkey-Sentinel braucht weiter drei eigene Knoten.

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

**Umgesetzt (2026-12-01).**

1. **Migrations-Lock**: `alembic/env.py` nimmt in der Migrationstransaktion
   `pg_advisory_xact_lock(knoten.MIGRATIONEN)`. Ein zweiter Lauf wartet und findet danach
   nichts mehr zu tun. Trägt nur, solange alle Migrationen in einer Transaktion laufen
   (kein `autocommit_block`, kein `CREATE INDEX CONCURRENTLY`) — der Test schlägt an,
   sobald eine Migration das bricht. Test: `tests/test_mehrere_knoten_vorbereitung.py`
   startet `alembic upgrade head` als zweiten Prozess, während der Test die Sperre hält.
2. **Knotenkennung**: `NODE_ID` (leer = Hostname) in `config.py`, `services/knoten.py`,
   in `/health` (`node`) und in jeder Stichprobe der Systemübersicht
   (`system_metrics.node_id`, Migration `0081`). **Nicht** in den Logzeilen: die
   bekommen den Host vom Log-Sammler (Loki/Promtail o. ä. setzen ihn als Label), ein
   eigenes Feld wäre doppelt.
3. **Messgröße Live-Verbindungen**: offene Tracking-WebSockets je Knoten
   (`live_connections`, Stunden- und Tagesmaximum), in der Systemübersicht als Kachelzeile
   und Verlauf. Das ist die Zahl, an der sich Phase 2 bemisst.

Offen aus Phase 0: das **Lastprofil** selbst. Es braucht ein paar Wochen Betrieb mit der
neuen Messgröße, idealerweise mit einer großen Übung oder einem Hilfskonvoi darin.
Ohne diese Zahlen sind die Bemessungen unten Schätzungen.

## Anbieter: IONOS Cloud

Entschieden (2026-12-01). Was IONOS fertig liefert und was das am Plan ändert
(Stand der Doku Dezember 2026 — vor der Bestellung am eigenen Vertrag prüfen):

| Baustein | IONOS-Angebot | Folge für den Plan |
|---|---|---|
| Datenbank | **DBaaS PostgreSQL** 14–18, PostGIS 3.5 als Erweiterung, 1 Primary + bis 4 Standby, Replikation „Strictly Synchronous", Backups in Object Storage (1–365 Tage) | Patroni/etcd **entfällt**, RPO 0 über „Strictly Synchronous" |
| Dateien | **Object Storage**, S3-kompatibel, Replikation zwischen Regionen | `/uploads` dorthin, zweite Region als Backup-Ziel |
| Edge | **Managed Network Load Balancer** (redundant; Round Robin, Least Connection, Source IP) | statt eigener Floating-IP; TCP-Modus vor den Caddys |
| Rechner | Cloud-Server in einem Rechenzentrum (z. B. Frankfurt) | node-1..3, routing-1/2 |
| Valkey | Managed In-Memory-Angebot — **nicht geprüft** | sonst selbst auf node-1..3 mit Sentinel |

Prüfpunkte vor dem Umzug der Datenbank:

- **Kein Superuser** auf DBaaS. `0001_initial` ruft `CREATE EXTENSION IF NOT EXISTS
  postgis` — im Cluster vorher anlegen, dann ist die Zeile wirkungslos. Jede künftige
  Migration mit Superuser-Befehlen (`ALTER SYSTEM`, Rollen, weitere Erweiterungen)
  bricht dort; das gehört als Regel neben expand/contract.
- **Advisory Locks** (Migration, Telegram, künftige Leader) gehen an DBaaS ohne
  Weiteres, solange kein Pooler im Transaction-Modus dazwischensitzt.
- **Failover-Verhalten**: Wie schnell der Endpunkt nach einem Primary-Ausfall wieder
  schreibt und ob offene Verbindungen sauber abbrechen, sagt die Doku nicht genau —
  einmal ausprobieren (Primary neu starten lassen) und messen.
- **Datenstandort/AVV**: Rechenzentrum in Deutschland, AV-Vertrag mit IONOS — für
  BOS-Kunden wahrscheinlich Ausschreibungsthema.

Damit schrumpft Phase 3 deutlich: die Datenbank-HA, der schwerste Teil, wird gemietet,
und die Hosts node-1..3 tragen nur noch App und Valkey.

Quellen: [PostgreSQL-Erweiterungen](https://docs.ionos.com/cloud/home/databases/postgresql/overview/activate-extensions),
[PostgreSQL Hochverfügbarkeit](https://docs.ionos.com/cloud/databases/postgresql/overview/high-availability),
[Network Load Balancer](https://cloud.ionos.com/network/network-loadbalancer).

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

- PostGIS gleich als IONOS-DBaaS mit Standby, nicht als Einzelinstanz (Begründung
  in Phase 3) — sonst zieht die Datenbank zweimal um. `retention` läuft weiter genau einmal, als Container beim Backend.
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
| Rate-Limit Anmeldung, Presse- und Foto-Link (am Foto-Link je Link und Gerät sowie je Link und Adresse), Verbindungsprotokoll je Fahrzeug | `rate_limit` | Zähler mit Fenster |
| Kontingente Routing/Geocode/Verkehr | `api/quota.py` | Zähler mit Fenster |
| Aktivität, Fahrer-Links, Online-Anzeige | `activity`, `anwesenheit.fahrer_links`, `users._connections` | Hash je Knoten + Summe |
| MCP-Subscriptions | `mcp/subscriptions._bus` | hängt am Tracking-Pub/Sub |
| Overpass-Slots (2 je **Ausgangs-IP**) | `overpass._SLOTS` | verteilte Semaphore — nur nötig, wenn Knoten sich eine IP teilen |

### B — darf lokal bleiben, braucht aber Invalidierung im Verbund

| Zustand | Ort | Auslöser |
|---|---|---|
| Antwort der Aktionsseite | `api/routes/aktionsseite._cache` | Freigabe/Zurückziehen, Modul-Entzug (`org_module`) |
| Aktive Konvois für Positionsverlauf | `positionsverlauf._aktiv` | Seite an/aus |
| Zustand der Konvois für die Fahrtaufzeichnung (Status, Schalter, Abschluss) | `fahrtaufzeichnung._zustand` | Schalter an/aus, Statuswechsel — sonst zeichnet ein anderer Knoten bis zu 60 s weiter bzw. zu spät auf |
| Welche Gruppe eines geteilten Konvois zu welchem Stamm gehört | `gruppen._staemme` | Teilen, Löschen eines Konvois — sonst führt ein anderer Knoten Belegung und Quittungen einer neuen Gruppe unter ihr statt unter dem Stamm, bis eine Abfrage den Eintrag nachträgt |
| Letzte Position je Fahrzeug fürs Verbindungsprotokoll | `verbindungsprotokoll._zuletzt` | keiner nötig: fehlt der Eintrag, entscheidet die Datenbank; ein alter kostet höchstens eine Abfrage |
| Neueste Fassung der Begleit-App | `app_fassung.quelle` | keiner nötig: Zwischenspeicher einer öffentlichen Datei, jeder Knoten holt sie selbst |

Ein Kanal `invalidieren:<name>` per Pub/Sub; jeder Knoten leert lokal. Wichtig, weil
`CLAUDE.md` zusagt, dass ein Entzug **sofort** wirkt.

### C — bleibt lokal (Cache, Ergebnis identisch)

Overpass-Antworten, Kacheln (`tile_proxy`, `tile_cache`-Volume), `static_map`,
Versions-/Changelog-Cache, CIMD-Cache, Regionsumrisse. Kostet je Knoten einen
Abruf mehr, sonst nichts. Firmware-Image: jeder Knoten lädt einmal selbst.
Ebenso die offenen Sendungen am Foto-Link (`api/routes/aktionsseite_foto_link._offen`,
`_im_speicher`): Sie schützen Speicher und Platte **dieses** Knotens; im Verbund
gelten die 40 je Prozess und 20 je Link eben je Knoten.
Die laufenden Umwandlungen von Videos (`aktionsseite_foto_video._auftraege`) auch: Landet
die Nachfrage auf einem anderen Knoten, wandelt der noch einmal um, und die Kennung der
Sendung verhindert den zweiten Beitrag. Die angefangenen Dateien selbst müssen dagegen alle
Knoten sehen (`tile_cache`, `video-eingang/`) oder die Sitzung am selben Knoten bleiben.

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
| `auto_aktivierung_loop` | darf auf jedem Knoten laufen: das `UPDATE` prüft seine Bedingung selbst |
| `teilung_punkte_loop` | ebenso |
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

Empfehlung: **gleich die Schnittstelle mit Object Storage.** NFS wäre nur ein
Zwischenschritt, und mit Ausfallsicherheit als Ziel (Phase 3) fliegt er wieder raus. Bilder der Aktionsseite liegen als `bytea` in der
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

Gesetzt (siehe Ziele oben). Teile davon ziehen nach vorn, damit nichts zweimal
umgezogen wird:

- **PostGIS-HA**: IONOS DBaaS (siehe oben), „Strictly Synchronous" für RPO 0.
  Rückfall, falls DBaaS nicht trägt: Patroni mit etcd auf node-1..3, `synchronous_mode`. Streaming-Replika allein ist Datensicherung, keine
  Hochverfügbarkeit. **Schon in 1d so aufsetzen** — eine Einzel-DB auslagern und ein
  halbes Jahr später auf Patroni umziehen ist zweimal Datenmigration mit Ausfallfenster.
  Das Backend spricht die DB über die Patroni-REST-Prüfung an (HAProxy auf jedem
  App-Knoten, Port für „Primary"), nicht über eine feste Adresse. Nach dem Failover
  brechen offene Verbindungen ab: der SQLAlchemy-Pool braucht `pool_pre_ping`, und
  die Advisory-Locks (Telegram, Leader) fallen mit der Verbindung — das ist gewollt,
  ein anderer Knoten übernimmt.
- **Valkey**: Sentinel auf node-1..3, Client mit Sentinel-Erkennung. Der Rückfall aus
  Phase 2 (Belegung fällt offen, Positionen landen trotzdem in der DB) bleibt für die
  Sekunden des Failovers nötig.
- **Dateien**: NFS ist ein Single Point of Failure, mit Ausfallsicherheit als Ziel also
  raus. `/uploads` geht in den **Object Storage des Anbieters** (S3-kompatibel,
  intern repliziert); die Schnittstelle `ablage` aus Phase 2 ist damit Pflicht, nicht
  Kür. Betroffen: Logos, Videos der Aktionsseite samt `aufraeumen` und
  Organisations-Export, Bildschirmfotos der Meldungen, Zertifikate (`/certs`).
  Firmware-Images bleiben je Knoten lokal (Cache).
- **Routing doppelt**: zwei GraphHopper-Hosts. Den Graphen **nicht** auf jedem bauen
  (Stunden, 10+ GB Heap), sondern einmal bauen und das fertige Verzeichnis verteilen —
  das Format ist bei MMAP und RAM_STORE identisch, und der Fingerprint sagt, ob es
  passt. Ein Regionswechsel wird damit verbundweit: bauen, verteilen, nacheinander
  tauschen. Das berührt `switch-region.sh` und die Fälle in `test_switch_region.sh`
  grundlegend und ist ein eigener Plan.
  Für den Regelbetrieb heißt das: **beide Routing-Hosts tragen Last** (Caddy oder das
  Backend verteilt über eine Liste in `GRAPHHOPPER_URL`), ein Host im Neuaufbau wird
  aus der Liste genommen — dieselbe Regel wie `graphhopper-deploy.sh`, nur verbundweit.
- **Edge**: Load Balancer des Anbieters im TCP-Modus vor den Caddys auf node-1..3,
  Gesundheitsprüfung auf `/health`. Kein eigener Floating-IP-Bau mit keepalived — der
  LB des Anbieters ist selbst redundant, eigener Bau wäre eine weitere Stelle, die
  ausfallen kann. Die drei Caddys teilen ihren Zertifikatsspeicher (Storage-Modul auf
  Valkey oder S3); Caddy koordiniert ACME dann selbst, nur einer erneuert.
- **Backups trotzdem**: Replikation schützt vor Hardware, nicht vor `DELETE` ohne
  `WHERE`. pgBackRest mit WAL-Archiv in einen zweiten Standort, Wiederherstellung
  vierteljährlich proben — ein nie zurückgespieltes Backup ist eine Hoffnung.
- **Ausfall üben**: Vor Zusage an Kunden einmal je Host hart abschalten (Strom, nicht
  `docker stop`) und die Ziele oben nachmessen.

## Reihenfolge und grober Aufwand

| Schritt | Inhalt | Risiko |
|---|---|---|
| 0 | Migrations-Lock, `NODE_ID`, Messgröße — **erledigt**; Lastprofil sammeln läuft | gering |
| 1a/1d | Privates Netz bei IONOS (WireGuard nur, wo nötig), DB auf DBaaS mit Standby | mittel |
| 1b | GraphHopper-Host, Graph-Status über HTTP, Updater-Rolle `routing` | mittel — vier Stellen mit eigenen Tests |
| 1c | Medien, Overpass | gering |
| 2.1 | Store-Schnittstelle + Vertragstests, In-Memory-Fassung (keine Verhaltensänderung) | gering |
| 2.2 | Valkey-Fassung, Tracking-Pub/Sub, Belegung, Challenges | hoch — Kern des Live-Betriebs |
| 2.3 | Leader-Lock für Schleifen, Anwesenheit verbundweit | mittel |
| 2.4 | `/uploads` geteilt, Edge-Caddy, `FORWARDED_ALLOW_IPS` | mittel |
| 2.5 | Rollierende Updates, expand/contract als Regel und CI-Prüfung | hoch |
| 3 | Valkey-Sentinel, Object Storage, Routing doppelt, Anbieter-LB, Backups, Ausfallprobe | hoch |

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

1. ~~Wird Ausfallsicherheit verkauft?~~ Ja (2026-12-01). Offen bleibt, ob die Ziele
   in der Tabelle oben so passen — sie gehören in den Vertrag, also vorher festlegen.
2. Datenstandort: Alle Knoten in Deutschland/EU, ein Anbieter oder verteilt? Bestimmt
   Latenz zwischen DB und App (Ziel < 2 ms, also ein Rechenzentrum).
3. ~~Managed-Datenbank oder selbst betrieben?~~ IONOS DBaaS (2026-12-01), vorbehaltlich
   der Prüfpunkte im Abschnitt „Anbieter".
4. Bleibt Auto-Update im Verbund an, oder wird dort von Hand ausgerollt? Für den
   Hosting-Server spricht viel für Letzteres, solange 2.5 nicht steht.
