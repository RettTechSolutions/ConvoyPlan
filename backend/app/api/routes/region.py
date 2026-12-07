"""Regionswechsel im Admin-Panel: Vorab-Rechnung, Auslösen, Status, Abbruch.

Zwei Router in diesem Modul: `router` (Prefix `/admin/region`, Singular) fuer
`preview`, das Ausloesen selbst, `status`, `log`, `cancel` und die aktuell
aktive Region; `admin_router` (Prefix `/admin`) fuer die Plural-Route
`GET /admin/regions` (Liste verfuegbarer Regionen). Ein einzelner Router mit
Prefix `/admin/region` koennte `/admin/regions` nicht bedienen — der Plural
liegt ausserhalb dieses Prefix.

`preview` hat keine Nebenwirkung: es schreibt nichts (kein Aufruf von
`region_switch.write_request`) und loest keinen Import aus. Es beantwortet
nur die Frage, ob eine Region auf diese Maschine passt, bevor der Operator
einen stundenlangen Graph-Bau anstoesst. `switch_region` loest den echten
Wechsel aus (schreibt eine Anforderung ins geteilte Volume, die der Updater
abholt) und ist deshalb strikt gegen einen bereits laufenden Regionswechsel
oder ein bereits laufendes normales Update verriegelt (siehe dort).
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import decode_stream_token, get_db, require_superadmin
from app.config import settings
from app.models.user import User
from app.services import (
    audit, docker_stats, geofabrik, graph_aufbau, host_metrics, region_compose, region_estimate,
    region_switch,
)
from app.services import region_outline as region_outline_geom

router = APIRouter(prefix="/admin/region", tags=["admin"])
admin_router = APIRouter(prefix="/admin", tags=["admin"])
# Dritter Router, OHNE Admin-Prefix und OHNE require_superadmin: der
# Regionsumriss ist Kartenzubehoer, keine Administration. Ihn hinter
# `require_superadmin` zu legen hiesse, dass die Maske ausgerechnet dort fehlt,
# wo sie am meisten hilft — auf den oeffentlichen Tracking- und Freigabekarten
# (`/track/[slug]`, `/share/[token]`), die dieselbe MapView benutzen.
# Preisgegeben wird dabei nur, welche Geofabrik-Region diese Instanz geladen
# hat; die Geometrie selbst ist ein oeffentlicher Geofabrik-Datensatz.
public_router = APIRouter(prefix="/region", tags=["region"])

# Von der GraphHopper-Region geschrieben (Task 6/7), hier nur lesend
# gemountet (OSM_PATH, read-only siehe docker-compose.yml). Fehlt die Datei
# (noch kein Wechsel seit der Installation durchgefuehrt), gilt die Region aus
# der .env (OSM_DOWNLOAD_URL/OSM_FILENAME, vom Installer gewaehlt und dem
# Backend wie GraphHopper durchgereicht), sonst die Werkseinstellung (DACH).
_REGION_FILE_NAME = ".region"
_DEFAULT_REGION_URL = "https://download.geofabrik.de/europe/dach/dach-latest.osm.pbf"
_DEFAULT_REGION_FILENAME = "dach-latest.osm.pbf"

# Read-only in docker-compose.yml gemountet (siehe dort) — das Backend
# schreibt hier nichts, `df` auf dem Mount meldet das darunterliegende
# Dateisystem, also genau die Kapazitaet, die Extract und Graph tatsaechlich
# zur Verfuegung steht.
OSM_PATH = "/data/osm"
GRAPH_PATH = "/data/graph"


class RegionUrls(BaseModel):
    """Eine oder mehrere Geofabrik-URLs.

    Mehrere Eintraege werden vom Updater zu EINER Karte zusammengefuehrt
    (siehe 2026-09-04-mehrere-regionen-design.md). Genau ein Eintrag ist der
    bisherige Pfad und verhaelt sich unveraendert.
    """
    urls: list[str]
    # Wartungsmodus: GraphHopper wird VOR dem Import angehalten, statt
    # waehrenddessen weiterzulaufen. Das Routing faellt fuer die Dauer des
    # Imports aus — dafuer steht dessen Heap dem Import zur Verfuegung. Ohne
    # diesen Modus ist eine grosse zusammengesetzte Karte auf einer Maschine
    # mit knappem Speicher nicht baubar (siehe _reclaimable_heap_bytes).
    pause_routing: bool = False
    # Zeitpunkt, zu dem der Updater den Wechsel starten soll. Ohne Angabe
    # laeuft er, sobald der Updater die Anforderung sieht. Vor allem fuer den
    # Wartungsmodus gedacht: Einen Routing-Ausfall legt man in die Nacht.
    # `preview` ignoriert das Feld — es aendert an der Schaetzung nichts.
    scheduled_for: datetime | None = None


def _xmx_bytes() -> int:
    """`-Xmx` des laufenden GraphHopper in Bytes, 0 wenn nicht lesbar.

    Herkunft: `JAVA_OPTS` der *aktiven* Region (app/config.py,
    `settings.java_opts`, aus derselben Env-Variable wie der
    GraphHopper-Container in docker-compose.yml). Kann der Wert nicht geparst
    werden (z. B. leeres `JAVA_OPTS`), wird konservativ 0 zurueckgegeben statt
    zu raten.
    """
    for token in settings.java_opts.split():
        if not token.startswith("-Xmx"):
            continue
        value = token[len("-Xmx"):].strip().lower()
        unit = value[-1] if value and value[-1].isalpha() else ""
        number = value[:-1] if unit else value
        try:
            amount = float(number)
        except ValueError:
            return 0
        multiplier = {"g": 1024**3, "m": 1024**2, "k": 1024, "": 1}.get(unit)
        if multiplier is None:
            return 0
        return int(amount * multiplier)
    return 0


async def _reclaimable_heap_bytes(pause_routing: bool) -> tuple[int, bool]:
    """Speicher des laufenden GraphHopper, den der WARTUNGSMODUS fuer den
    Import frei macht — sonst 0. Zweiter Wert: ob gemessen (True) oder aus
    `-Xmx` abgeleitet (False).

    Gemessen wird der anonyme Speicher des Containers (docker_stats,
    `service_anon_bytes`), dieselbe Groesse, die der Updater in Phase 1 aus
    memory.stat liest (`_running_gh_heap_mb` in switch-region.sh). Der
    Seitencache der eingeblendeten Graphdateien steckt schon in
    MemAvailable und zaehlt deshalb nicht noch einmal.

    Bis 2026-10 war die Gutschrift der `-Xmx`. Das stimmte, solange der Server
    den Graphen im Heap hielt; seit er ihn per MMAP einblendet, belegt er nur
    einen Bruchteil davon — auf der gehosteten Instanz 320 MB bei gut 13 GB
    `-Xmx`. Das Panel versprach mit Wartungsmodus Speicher, den es nicht gab,
    und der Updater merkte es erst nach dem Download.
    `-Xmx` bleibt Obergrenze und Rueckfall, wenn sich nicht messen laesst.

    Die Messung geht lesend ueber den dockerproxy-Sidecar, wie die
    Systemuebersicht. Frueher war eine Docker-Abfrage hier ausdruecklich
    verworfen — damals hatte das Backend noch keinen Weg zur Engine.

    Vorgeschichte des `pause_routing`-Parameters, er korrigiert einen
    Rechenfehler: Diese Funktion hat den Betrag frueher IMMER gutgeschrieben,
    mit der Begruendung, der Updater verkleinere GraphHopper waehrend des
    Imports. Das tat er nie. `_stop_graphhopper` laeuft in Phase 4, also NACH
    dem Import; waehrend des Imports haelt die JVM ihren `-Xmx` unveraendert
    (genau das ist die Zusage "Routing bleibt aktiv"), und reservierten Heap
    gibt eine JVM nicht zurueck. Das Panel rechnete damit mit Speicher, den
    der Updater nicht hatte: Es meldete "knapp", waehrend `_capped_java_opts`
    gegen den wirklich freien Speicher deckelte. Am 16.09.2026 wurden aus
    angeforderten -Xmx14g so 7075m — der Wechsel lud sechs Extracts, baute 20
    Minuten und starb an OutOfMemoryError. Panel und Updater muessen dieselbe
    Zahl nennen; beim Plattenplatz ist das seit jeher so.

    Erst der Wartungsmodus macht die Gutschrift wahr: Dort haelt der Updater
    GraphHopper VOR dem Import an, und der Speicher wird tatsaechlich frei.
    """
    if not pause_routing:
        return 0, False
    xmx = _xmx_bytes()
    measured = await docker_stats.service_anon_bytes("graphhopper")
    if measured is None:
        return xmx, False
    return (min(measured, xmx) if xmx else measured), True


@router.post("/preview")
async def preview(body: RegionUrls, _: User = Depends(require_superadmin)):
    """Schaetzt Ressourcenbedarf und -verfuegbarkeit fuer einen Regionswechsel.

    Reine Lesefunktion: validiert nur die URL, fragt per HTTP-HEAD die
    Extract-Groesse ab und liest lokale Hardware-Kennzahlen — es wird nichts
    heruntergeladen, geschrieben oder an den Updater gemeldet.
    """
    try:
        # Genau eine validierte URL im Umlauf (Altlast behoben, Task 5): vorher
        # wurde validate_region_url() aufgerufen und ihr Rueckgabewert verworfen,
        # bevor head_size_bytes() intern erneut (und mit dem rohen body.url)
        # validierte — zwei parallele URL-Werte, von denen nur der zweite
        # tatsaechlich verwendet wurde. Jetzt wird ausschliesslich das rekon-
        # struierte Ergebnis von validate_region_url() weiterverwendet.
        if not body.urls:
            raise ValueError("Keine Region ausgewählt.")
        # Jeder Bestandteil einzeln durch die Allowlist — die Sicherheitsgrenze
        # gilt pro URL, nicht fuer die Liste als Ganzes.
        # Entdoppelt: Dieselbe Region zweimal ausgewaehlt ergaebe sonst eine
        # "zusammengesetzte" Region aus einem einzigen Extract, das der Updater
        # zweimal unter demselben Namen laedt und mit sich selbst verschmilzt.
        # Nach der Validierung entdoppeln, damit zwei Schreibweisen derselben
        # URL zusammenfallen — validate_region_url() rekonstruiert sie kanonisch.
        urls = list(dict.fromkeys(geofabrik.validate_region_url(u) for u in body.urls))
        # Gleichzeitig statt nacheinander (siehe geofabrik.head_sizes): bei
        # sechs Bestandteilen summierten sich sonst sechs Zeitlimits, und
        # das Panel wartete eine halbe Minute auf eine Vorab-Rechnung.
        sizes = await geofabrik.head_sizes(urls)
        extract = region_estimate.sum_extract_bytes(sizes)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ConnectionError as exc:
        # Netzwerkfehler (Timeout, Verbindungsabbruch) sind kein Problem der
        # Eingabe des Nutzers, sondern der Erreichbarkeit von Geofabrik —
        # 503 statt 400, mit einer Meldung, die zum erneuten Versuch anleitet
        # (Fix-Runde 1, Important 2).
        raise HTTPException(503, str(exc)) from exc

    graph = region_estimate.estimate_graph_bytes(extract)
    ram_needed = region_estimate.estimate_ram_bytes(extract)

    mem = host_metrics.read_memory()
    ram_available = mem.available_bytes if mem else 0
    # Zusaetzlich zum ohnehin freien Speicher zurueckgewinnbar, wenn der
    # Updater den laufenden GraphHopper vor dem Import anhaelt (Details siehe
    # _reclaimable_heap_bytes). Getrennt ausgewiesen statt in
    # `ram_available_bytes` eingerechnet, damit das Panel zeigen kann, dass
    # die Routenplanung waehrend des Imports mit weniger Speicher auskommen
    # muss. Einmal gemessen, auch ohne Wartungsmodus: die Begruendung nennt
    # dann, was er brachte.
    pause_credit, credit_measured = await _reclaimable_heap_bytes(True)
    credit_note = "gemessen" if credit_measured else "laut -Xmx, nicht gemessen"
    ram_reclaimable = pause_credit if body.pause_routing else 0
    ram_effective_available = ram_available + ram_reclaimable

    disks = host_metrics.disk_usage([OSM_PATH, GRAPH_PATH])
    disk_free = sum(d.free_bytes for d in disks) if disks else 0
    # Waehrend des Wechsels liegen altes und neues Extract plus beide Graphen
    # gleichzeitig auf der Platte — deshalb die doppelte Rechnung.
    #
    # Bei einer ZUSAMMENGESETZTEN Region kommen die N Quelldateien und die
    # daraus verschmolzene Datei hinzu; dafuer gibt es eine eigene, groessere
    # Formel. Fuer genau eine Region bleibt es bei der bisherigen Rechnung —
    # die neue Formel faellt dort hoeher aus und wuerde bestehende Urteile
    # verschieben, ohne dass sich am Ablauf etwas geaendert haette.
    if len(sizes) > 1:
        disk_needed = region_estimate.estimate_disk_during_switch(sizes)
    else:
        disk_needed = extract + graph

    # Dieselbe Schwelle wie der Updater: Rohbedarf gegen freien Speicher minus
    # Reserve. Der Aufschlag entscheidet nur zwischen "ok" und "knapp" —
    # Begruendung in region_estimate (Abschnitt "Ein Import am Rand des
    # Aufschlags").
    ram_verdict = region_estimate.ram_verdict(extract, ram_effective_available)
    disk_verdict = region_estimate.verdict(disk_needed, disk_free)
    worst = "reicht nicht" if "reicht nicht" in (ram_verdict, disk_verdict) else (
        "knapp" if "knapp" in (ram_verdict, disk_verdict) else "ok"
    )

    def gb(n: int) -> str:
        return f"{n / (1024 ** 3):.1f} GB"

    if body.pause_routing:
        ram_reason = (
            f"Import braucht ~{gb(ram_needed)} Heap. Frei sind {gb(ram_available)}, "
            f"dazu {gb(ram_reclaimable)} aus dem angehaltenen GraphHopper ({credit_note}; "
            f"effektiv {gb(ram_effective_available)}) — das Routing pausiert dafuer "
            f"waehrend des Imports."
        )
    else:
        ram_reason = (
            f"Import braucht ~{gb(ram_needed)} Heap. Frei sind {gb(ram_available)} — "
            f"der laufende GraphHopper haelt seinen Speicher waehrend des Imports. "
            f"Mit pausiertem Routing kaemen {gb(pause_credit)} dazu ({credit_note})."
        )
    ram_raw = region_estimate.estimate_ram_raw_bytes(extract)
    ram_usable = ram_effective_available - region_estimate.HEAP_RESERVE_BYTES
    if ram_raw <= ram_usable < ram_needed:
        # Der Fall, den das Panel frueher gesperrt hat, obwohl der Updater ihn
        # ausfuehrt. Er bleibt erlaubt, aber nicht kommentarlos.
        ram_reason += (
            f" Ohne den Sicherheitsaufschlag von 20 % braucht der Import ~{gb(ram_raw)}; "
            f"das passt, der Heap wird aber auf ~{gb(ram_usable)} gedeckelt."
        )
        if not body.pause_routing and pause_credit > 0:
            ram_reason += (
                f" Routing pausieren gibt ihm die {gb(pause_credit)} des laufenden GraphHopper dazu."
            )
    reason = (
        f"{ram_reason} "
        f"Auf der Platte werden ~{gb(disk_needed)} benoetigt, frei sind {gb(disk_free)}."
    )
    paths = [region_compose.path_from_url(u) for u in urls]
    return {
        "sources": paths,
        "composed": len(paths) > 1,
        "overlapping": region_compose.overlapping(paths),
        "extract_bytes": extract,
        "graph_bytes": graph,
        "ram_needed_bytes": ram_needed,
        "ram_available_bytes": ram_available,
        "ram_reclaimable_bytes": ram_reclaimable,
        "ram_effective_available_bytes": ram_effective_available,
        "disk_needed_bytes": disk_needed,
        "disk_free_bytes": disk_free,
        "duration_minutes": list(region_estimate.estimate_duration_minutes(extract)),
        "verdict": worst,
        "reason": reason,
    }


def _read_active_region() -> dict:
    """Liest die aktuell aktive Region aus `.region` (siehe Modul-Docstring).

    Existiert die Datei nicht oder ist sie nicht lesbar, gilt die Region aus
    der .env (`settings.osm_download_url`), ohne sie die Werkseinstellung
    aus docker-compose.yml — kein Fehler, sondern
    der Normalzustand direkt nach der Installation, bevor je ein Wechsel
    stattgefunden hat.
    """
    values: dict[str, str] = {}
    try:
        with open(os.path.join(OSM_PATH, _REGION_FILE_NAME)) as f:
            for line in f:
                if "=" in line:
                    key, _, value = line.strip().partition("=")
                    values[key] = value
    except OSError:
        # Siehe Docstring: Datei fehlt oder ist unlesbar = Normalzustand vor
        # dem ersten Regionswechsel. `values` bleibt leer, der Aufrufer
        # bemerkt nichts weiter ausser den unten greifenden Factory-Defaults
        # — kein Fehlerfall, den man weiterreichen muesste.
        pass
    return {
        "url": values.get("OSM_DOWNLOAD_URL", settings.osm_download_url or _DEFAULT_REGION_URL),
        "filename": values.get("OSM_FILENAME", settings.osm_filename or _DEFAULT_REGION_FILENAME),
        "java_opts": values.get("JAVA_OPTS", settings.java_opts),
        # Nur bei einer zusammengesetzten Region gesetzt (siehe
        # `region_compose`): die kanonische, "|"-getrennte Liste der
        # Bestandteile. Bei einer einzelnen Region leer — dort ist
        # OSM_DOWNLOAD_URL die vollstaendige Auskunft.
        "sources": values.get("OSM_SOURCES", ""),
    }


def _active_region_paths() -> list[str]:
    """Die Bestandteile der aktiven Region als Geofabrik-Pfade.

    Eine zusammengesetzte Region nennt sie in OSM_SOURCES; eine einzelne
    Region hat kein OSM_SOURCES, dort ist die Download-URL die Quelle. Das
    Ergebnis ist in beiden Faellen dieselbe Form — eine Liste von Pfaden wie
    `["europe/dach"]` oder `["europe/austria", "europe/italy"]`.
    """
    active = _read_active_region()
    paths = region_compose.parse_sources(active["sources"])
    if paths:
        return paths
    return [region_compose.path_from_url(active["url"])]


async def _audit_switch_rejected(
    db: AsyncSession, request: Request, user: User, url: str, reason: str
) -> None:
    """Protokolliert einen abgelehnten Auslöseversuch (400/409/503).

    Fix-Runde 1 (Kleinigkeit): vorher wurde nur der Erfolgsfall auditiert —
    wer wiederholt ungültige URLs einwirft oder gegen eine laufende Sperre
    rennt, blieb unsichtbar. Sicherheitsrelevante Admin-Aktionen gehören
    unabhängig vom Ausgang in die Spur.
    """
    await audit.record(
        db,
        "region.switch_rejected",
        request=request,
        actor_id=user.id,
        actor_email=user.email,
        target_type="region",
        detail={"url": url, "reason": reason},
    )


# Wie weit im Voraus ein Wechsel geplant werden darf. Die Anforderungsdatei
# belegt den Wechselkanal, solange sie liegt (region_switch.is_busy) — ein
# Termin in ferner Zukunft sperrte das Panel entsprechend lange.
MAX_SCHEDULE_AHEAD = timedelta(days=30)
# Wieviel Rueckstand ein Termin haben darf, ohne als Vertipper zu gelten.
# Zwischen Auswahl im Panel und Ankunft hier vergehen Sekunden, und die Uhren
# von Browser und Server gehen selten exakt gleich.
MAX_SCHEDULE_LAG = timedelta(minutes=5)


def _validated_schedule(value: datetime | None) -> datetime | None:
    """Prueft den gewuenschten Zeitpunkt und normalisiert ihn auf UTC.

    Ein Zeitstempel ohne Zeitzone wird als UTC gelesen statt als Ortszeit des
    Servers: Der Updater rechnet in Epoch-Sekunden, und eine stillschweigend
    angenommene Ortszeit verschoebe einen naechtlichen Wartungslauf je nach
    Serverzeitzone um Stunden — im Wartungsmodus mitten in den Betrieb.
    """
    if value is None:
        return None
    when = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    when = when.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if when < now - MAX_SCHEDULE_LAG:
        raise HTTPException(
            400, "Der gewählte Zeitpunkt liegt in der Vergangenheit."
        )
    if when > now + MAX_SCHEDULE_AHEAD:
        raise HTTPException(
            400,
            f"Der Zeitpunkt liegt mehr als {MAX_SCHEDULE_AHEAD.days} Tage in der "
            f"Zukunft — so lange bliebe der Regionswechsel blockiert.",
        )
    # Ein Termin, der gerade eben verstrichen ist (innerhalb der Toleranz),
    # wird nicht als Termin weitergereicht: Der Updater soll ihn sofort
    # abarbeiten, statt ihn als "geplant" im Panel stehen zu lassen.
    return when if when > now else None


@router.post("", status_code=202)
async def switch_region(
    body: RegionUrls,
    request: Request,
    user: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Loest einen Regionswechsel aus.

    Schreibt (anders als `preview`) tatsaechlich eine Anforderung ins
    geteilte Volume, die der Updater abholt — der eigentliche Import- und
    Umschalt-Vorgang laeuft danach ausserhalb dieses Requests weiter.

    Nebenlaeufigkeit (Fix-Runde 1 zu Task 5 — vorherige Fassung hatte hier
    eine echte TOCTOU-Lücke): die Konfliktprüfung (`TRIGGER_FILE` aus
    admin.py existiert, oder `region_switch.is_busy()`) lief vorher VOR dem
    bis zu 15 s dauernden HTTP-HEAD-Request in `geofabrik.head_size_bytes()`.
    In diesem mehrsekündigen Fenster hätte eine zweite, praktisch
    gleichzeitige Anfrage denselben "nicht beschäftigt"-Zustand gesehen und
    wäre ebenfalls durchgekommen — bei mehreren Uvicorn-Workern keine
    theoretische Sorge. Die Prüfung steht deshalb jetzt unmittelbar vor dem
    Schreiben, nicht davor; der teure, nebenwirkungsfreie HEAD-Request darf
    weiterhin zuerst laufen. Die eigentliche Garantie liefert aber nicht
    dieser Vorab-Check (der bleibt nur ein schneller Fail-Fast-Pfad), sondern
    dass `region_switch.write_request()` die Anforderungsdatei EXKLUSIV
    anlegt (`FileExistsError`, wenn eine zweite Anfrage im verbleibenden,
    winzigen Fenster zwischen Prüfung und Schreiben gewinnt) — siehe dort.
    Der bestehende `trigger-update`-Endpunkt (admin.py) legt `TRIGGER_FILE`
    aus demselben Grund jetzt ebenfalls exklusiv an und prüft spiegelbildlich
    `region_switch.is_busy()`, damit sich beide Operationen gegenseitig
    ausschliessen. Der Import von `TRIGGER_FILE` erfolgt bewusst erst hier
    (Funktionsrumpf), nicht auf Modulebene — admin.py importiert seinerseits
    nichts aus region.py, ein Import auf Modulebene wuerde also zwar nicht
    zirkulaer sein, aber unnoetig eine Abhaengigkeit zwischen zwei sonst
    unabhaengigen Routern erzeugen.
    """
    roh = ", ".join(body.urls) if body.urls else "(leer)"
    try:
        if not body.urls:
            raise ValueError("Keine Region ausgewählt.")
        # Siehe Kommentar in preview(): jeder Bestandteil einzeln durch die
        # Allowlist, nur die rekonstruierten URLs werden weiterverwendet.
        # Entdoppelt: Dieselbe Region zweimal ausgewaehlt ergaebe sonst eine
        # "zusammengesetzte" Region aus einem einzigen Extract, das der Updater
        # zweimal unter demselben Namen laedt und mit sich selbst verschmilzt.
        # Nach der Validierung entdoppeln, damit zwei Schreibweisen derselben
        # URL zusammenfallen — validate_region_url() rekonstruiert sie kanonisch.
        urls = list(dict.fromkeys(geofabrik.validate_region_url(u) for u in body.urls))
        # Gleichzeitig statt nacheinander (siehe geofabrik.head_sizes): bei
        # sechs Bestandteilen summierten sich sonst sechs Zeitlimits, und
        # das Panel wartete eine halbe Minute auf eine Vorab-Rechnung.
        sizes = await geofabrik.head_sizes(urls)
        extract = region_estimate.sum_extract_bytes(sizes)
    except ValueError as exc:
        await _audit_switch_rejected(db, request, user, roh, str(exc))
        raise HTTPException(400, str(exc)) from exc
    except ConnectionError as exc:
        await _audit_switch_rejected(db, request, user, roh, str(exc))
        raise HTTPException(503, str(exc)) from exc

    # Termin pruefen, bevor irgendetwas geschrieben wird. Beide Grenzen sind
    # da, weil die Anforderungsdatei den Wechselkanal belegt, solange sie
    # liegt (is_busy): Ein versehentlich auf 2099 gelegter Wechsel sperrte
    # das Panel bis dahin, ein in der Vergangenheit liegender liefe sofort
    # los — und genau das will niemand, der gerade einen Termin eintippt.
    scheduled = _validated_schedule(body.scheduled_for)

    ram = region_estimate.estimate_ram_bytes(extract)
    # Mindestens 2 GB Heap, aufgerundet auf ganze GB — analog zur
    # Groessenordnung der bestehenden JAVA_OPTS-Defaults (siehe config.py).
    heap_gb = max(2, round(ram / (1024 ** 3)))
    java_opts = f"-Xmx{heap_gb}g -Xms1g -XX:+UseG1GC"

    # Bei genau einer Region bleibt alles wie bisher: der Dateiname kommt aus
    # der URL, OSM_SOURCES bleibt leer. Erst mehrere Bestandteile erzeugen eine
    # zusammengefuehrte Datei, deren Name den Hash der sortierten Liste traegt —
    # daran erkennt entrypoint.sh spaeter einen Wechsel der Zusammensetzung.
    paths = [region_compose.path_from_url(u) for u in urls]
    if len(urls) > 1:
        filename = region_compose.merged_filename(paths)
        sources = region_compose.sources_value(paths)
    else:
        filename = urls[0].rsplit("/", 1)[-1]
        sources = ""
    url = urls[0]

    # Konfliktprüfung unmittelbar vor dem Schreiben (siehe Docstring oben) —
    # nur ein Fail-Fast-Pfad, die verbindliche Sperre ist die exklusive
    # Dateierstellung in write_request().
    from app.api.routes.admin import TRIGGER_FILE

    if os.path.exists(TRIGGER_FILE) or region_switch.is_busy():
        await _audit_switch_rejected(
            db, request, user, url, "Update oder Regionswechsel läuft bereits."
        )
        raise HTTPException(409, "Es läuft bereits ein Update oder Regionswechsel.")

    # Baut GraphHopper gerade selbst (nach einem Update, einem Neustart ohne
    # fertigen Graphen), liefe der Wechsel-Import daneben: zwei Importe um
    # denselben Speicher, und die RAM-Rechnung der Vorschau geht von einem
    # Server aus, nicht von einem zweiten Import. Am Ende tauschte der Wechsel
    # das Graph-Verzeichnis und startete GraphHopper neu — der laufende Import
    # waere ohnehin verloren. Ein *haengender* Import sperrt nicht: dann kann
    # gerade ein Wechsel auf eine kleinere Region der Ausweg sein.
    #
    # Nur der SOFORTIGE Wechsel wird abgewiesen. Ein geplanter darf liegen:
    # Der Updater startet ihn erst, wenn Termin erreicht UND Bau fertig ist
    # (region_graph_building in docker/updater/region-hook.sh).
    if scheduled is None and graph_aufbau.laufender_aufbau() is not None:
        await _audit_switch_rejected(
            db, request, user, url, "GraphHopper baut gerade seinen Routing-Graphen."
        )
        raise HTTPException(
            409,
            "GraphHopper baut gerade seinen Routing-Graphen. Ein Wechsel liefe parallel "
            "dazu und konkurrierte um den Speicher — bitte nach dem Abschluss starten.",
        )

    try:
        region_switch.write_request(
            url, filename, java_opts, user.email, sources=sources,
            pause_routing=body.pause_routing, scheduled_for=scheduled,
        )
    except FileExistsError as exc:
        # Der eigentliche TOCTOU-Schutz: der Vorab-Check oben kann von einer
        # zweiten, fast gleichzeitigen Anfrage im verbleibenden Fenster noch
        # bestanden werden — aber nur eine der beiden kann REQUEST_FILE
        # exklusiv anlegen. Die andere landet hier statt die erste
        # Anforderung stillschweigend zu überschreiben.
        await _audit_switch_rejected(
            db, request, user, url,
            "Wettlauf mit einer gleichzeitigen Anforderung (exklusives Anlegen fehlgeschlagen).",
        )
        raise HTTPException(409, "Es läuft bereits ein Update oder Regionswechsel.") from exc
    except OSError as exc:
        await _audit_switch_rejected(db, request, user, url, f"Volume nicht beschreibbar: {exc}")
        raise HTTPException(
            503,
            "Regionswechsel konnte nicht ausgelöst werden: Das Update-Volume ist "
            "nicht beschreibbar. Der Updater repariert die Rechte automatisch beim "
            "nächsten Lauf — bitte in wenigen Minuten erneut versuchen.",
        ) from exc

    await audit.record(
        db,
        "region.switch_requested",
        request=request,
        actor_id=user.id,
        actor_email=user.email,
        target_type="region",
        detail={"url": url, "filename": filename, "extract_bytes": extract, "java_opts": java_opts},
    )
    return {"status": "requested"}


def _faellig_aber_wartend(status: dict) -> bool:
    """Ob eine Anforderung faellig ist und noch nicht laeuft."""
    if status.get("phase") == "queued":
        return True
    if status.get("phase") != "scheduled":
        return False
    try:
        termin = datetime.fromisoformat(status.get("scheduled_for") or "")
    except ValueError:
        return False
    if termin.tzinfo is None:
        termin = termin.replace(tzinfo=timezone.utc)
    return termin <= datetime.now(timezone.utc)


@router.get("/status")
async def region_status(_: User = Depends(require_superadmin)):
    """Aktueller Fortschritt eines laufenden oder zuletzt beendeten Regionswechsels.

    Liest ausschliesslich `region_switch.read_status()` — die vom Updater
    zuletzt geschriebene Statusdatei. Ruht kein Wechsel, ist das der
    Default-Zustand `{"phase": "idle"}`.

    Dazu `graph_build`, solange GraphHopper ausserhalb eines Wechsels seinen
    Graphen baut (nach einem Update, einem Neustart ohne fertigen Graphen) —
    oder ein solcher Bau ueber die Frist haengt. Nur dann: Ohne Bau bleibt die
    Antwort, was der Updater geschrieben hat.
    """
    status = region_switch.read_status()
    zustand = graph_aufbau.graph_zustand()
    # Liegt eine faellige Anforderung (ohne Termin, oder Termin verstrichen)
    # und baut GraphHopper gerade, haelt der Updater sie zurueck. Ohne diesen
    # Hinweis stuende im Panel weiter „ab 03:00" — um 03:20.
    if (
        zustand is not None
        and zustand.phase != "haengt"
        and _faellig_aber_wartend(status)
    ):
        status["waiting_for_graph"] = True
    if zustand is not None:
        status["graph_build"] = {
            "phase": zustand.phase,
            "since": (
                datetime.fromtimestamp(zustand.seit, timezone.utc).isoformat()
                if zustand.seit is not None
                else None
            ),
            "grace_hours": graph_aufbau.IMPORT_FRIST_S // 3600,
        }
    # Mit „Schließen" quittierter Endstatus: Das Panel blendet ihn aus, statt
    # ihn samt Log bei jedem Seitenaufruf wieder aufzuklappen.
    if region_switch.is_seen(status):
        status["seen"] = True
    return status


class SeenBody(BaseModel):
    """Der Endstatus, den der Bediener geschlossen hat — so, wie er ihn sah."""
    phase: str
    at: str


@router.post("/seen", status_code=204)
async def mark_region_switch_seen(body: SeenBody, _: User = Depends(require_superadmin)):
    """Quittiert einen beendeten Wechsel für alle Superadmins.

    409, wenn der genannte nicht (mehr) der aktuelle Endstatus ist — ein
    inzwischen beendeter oder neu gestarteter Wechsel wird nicht ungesehen
    weggeklickt.
    """
    try:
        ok = region_switch.mark_seen(body.phase, body.at)
    except OSError as exc:
        raise HTTPException(503, "Status-Volume nicht beschreibbar.") from exc
    if not ok:
        raise HTTPException(409, "Dieser Regionswechsel ist nicht mehr der aktuelle.")


async def _require_superadmin_stream_token(token: str, db: AsyncSession) -> None:
    """Prueft ein per Query-Parameter uebergebenes Stream-Ticket.

    Wortgleich zur Absicherung von `GET /api/admin/update-log` (admin.py):
    EventSource kann keinen Authorization-Header setzen, also wandert ein
    kurzlebiges Ticket in die URL. `decode_stream_token` weist
    mfa_pending-Token ab; die Gegenprobe in der Datenbank stellt sicher, dass
    ein gesperrtes, degradiertes oder abgemeldetes Konto nicht weiterstreamen
    kann, nachdem `token_version` erhoeht oder `is_superadmin` entzogen wurde.
    """
    token_data = decode_stream_token(token)
    if not token_data.is_superadmin:
        raise HTTPException(403, "Superadmin required")
    result = await db.execute(select(User).where(User.id == token_data.user_id))
    db_user = result.scalar_one_or_none()
    if not db_user or not db_user.is_active:
        raise HTTPException(401, "Invalid token")
    if not db_user.is_superadmin:
        raise HTTPException(403, "Superadmin required")
    if token_data.token_version != db_user.token_version:
        raise HTTPException(401, "Session expired — please log in again")


# Wie lange ein einzelner Strom offen bleibt (Sekunden). Deutlich groesser als
# beim Update-Log: ein Graph-Bau laeuft je nach Region Stunden, und genau
# dessen Ausgabe ist der Grund fuer diesen Endpunkt. Der Browser verbindet
# nach dem Ende ueber `retry:` von selbst neu und bekommt das Log ab Byte 0
# erneut — es geht also nichts verloren.
_LOG_STREAM_SECONDS = 3600
_LOG_POLL_SECONDS = 0.5
_LOG_KEEPALIVE_SECONDS = 20


@router.get("/log")
async def stream_region_log(
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """SSE-Strom der Live-Ausgabe des Updaters (`region.log`).

    Das Panel zeigte bisher nur die fuenf bis acht Phasenmeldungen aus
    `region_status.json` — bei einem zweistuendigen Import stand dort eine
    einzige Zeile. `region.log` enthaelt dagegen die vollstaendige Ausgabe des
    Import-Containers (switch-region.sh leitet sie live dorthin um).

    Der Strom beginnt immer bei Byte 0: wer das Panel mitten im Import oeffnet
    oder neu laedt, bekommt den bisherigen Verlauf und danach den Zuwachs.
    Beendet wird er, sobald `region_status.json` eine Endphase meldet.
    """
    await _require_superadmin_stream_token(token, db)
    log_file = region_switch.log_path()

    async def log_generator():
        offset = 0
        # Rest einer noch unvollstaendigen Zeile. `f.read()` liefert, was gerade
        # in der Datei steht — schreibt der Updater in diesem Moment, endet der
        # Block mitten in einer Zeile. Ohne Puffer ginge dieses Fragment als
        # vollstaendige `data:`-Zeile hinaus und der Rest kaeme als zweite; im
        # Panel stand dann so etwas wie "[2026-09-05 10" ueber der eigentlichen
        # Zeile. Deshalb wird nur bis zum letzten Zeilenumbruch ausgeliefert.
        pending = b""
        loop = asyncio.get_event_loop()
        deadline = loop.time() + _LOG_STREAM_SECONDS
        last_activity = loop.time()

        yield "retry: 2000\n\n"  # Hinweis an den Browser fuer den Neuaufbau

        while loop.time() < deadline:
            # Bewusst binaer gelesen und selbst dekodiert: `offset` ist eine
            # Byte-Position, und `seek()` auf einem Textstrom erwartet einen
            # undurchsichtigen Cookie aus `tell()`, keine beliebige Zahl.
            try:
                with open(log_file, "rb") as f:
                    f.seek(offset)
                    raw = f.read()
            except OSError:
                raw = b""
            if raw:
                offset += len(raw)
                last_activity = loop.time()
                pending += raw
                complete, sep, pending = pending.rpartition(b"\n")
                if sep:
                    for line in complete.decode("utf-8", errors="replace").split("\n"):
                        if line.strip():
                            yield f"data: {line}\n\n"

            # Endphase erst NACH dem Ausliefern des Zuwachses pruefen, sonst
            # fehlen die letzten Zeilen des Laufs.
            if region_switch.read_status().get("phase") in region_switch.END_PHASES:
                # Eine letzte Zeile ohne abschliessenden Umbruch gehoert noch
                # dazu — der Updater ist fertig, es kommt nichts mehr nach.
                if pending.strip():
                    yield f"data: {pending.decode('utf-8', errors='replace')}\n\n"
                yield "event: done\ndata: \n\n"
                return

            if loop.time() - last_activity > _LOG_KEEPALIVE_SECONDS:
                yield ": keepalive\n\n"
                last_activity = loop.time()

            await asyncio.sleep(_LOG_POLL_SECONDS)

        yield "event: done\ndata: timeout\n\n"

    return StreamingResponse(
        log_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Puffern in Nginx/Caddy abschalten
        },
    )


@router.post("/cancel", status_code=202)
async def cancel_region_switch(_: User = Depends(require_superadmin)):
    """Signalisiert dem Updater, einen laufenden Regionswechsel abzubrechen.

    409, wenn gerade keiner laeuft — es gibt dann nichts abzubrechen.
    """
    if not region_switch.is_busy():
        raise HTTPException(409, "Es läuft kein Regionswechsel.")
    region_switch.request_cancel()
    return {"status": "cancelling"}


@router.get("")
async def current_region(_: User = Depends(require_superadmin)):
    """Aktuell aktive Region (siehe `_read_active_region`).

    `sources` kommt hier als LISTE von Regionspfaden heraus, nicht als roher
    "|"-String wie in `.region` — dieselbe Form wie in `preview`, damit das
    Panel beide gleich behandeln kann. Bei einer einzelnen Region steht genau
    ein Eintrag drin (aus der Download-URL abgeleitet), nicht die leere Liste:
    Fuer den Bediener ist "aus welchen Regionen besteht die Karte" dieselbe
    Frage, egal ob es eine oder sechs sind.

    Der Grund fuer die Angabe: Eine zusammengesetzte Region heisst auf der
    Platte `merged-<hash>.osm.pbf`. Der Name traegt die Zusammensetzung nicht,
    er identifiziert sie nur — im Panel stand damit eine Pruefsumme, aus der
    niemand ablesen kann, welche Laender geladen sind.
    """
    active = _read_active_region()
    return {**active, "sources": _active_region_paths()}


@admin_router.get("/regions")
async def list_regions(_: User = Depends(require_superadmin)):
    """Liste aller bei Geofabrik verfuegbaren Regionen (Kontinente, Laender,
    Teilregionen), fuer die Auswahl im Panel.

    Der Index wird beim ersten Aufruf geholt und danach prozessweit im
    Speicher gecacht (siehe `geofabrik.list_regions`) — 555 Eintraege, ~3,8 MB
    JSON, die sich bei jedem Panel-Aufruf neu zu holen waere unnoetiger
    Traffic fuer eine Liste, die sich praktisch nie aendert.
    """
    try:
        entries = await geofabrik.list_regions()
    except ConnectionError as exc:
        raise HTTPException(503, str(exc)) from exc
    return [
        {"id": e.id, "name": e.name, "path": e.path, "url": e.url}
        for e in entries
    ]


# ── Regionsumriss fuer die Kartenmaske ──────────────────────────────────────
#
# Fertig gebautes Feature, prozessweit gecacht. Schluessel ist die
# Bestandteilsliste der aktiven Region: Ein Regionswechsel aendert sie und
# entwertet den Eintrag damit von selbst — es braucht keine Invalidierung von
# aussen und kein TTL. Mehr als ein Eintrag entsteht nur, wenn waehrend der
# Laufzeit des Prozesses gewechselt wurde; der Graph-Bau danach beendet den
# Prozess ohnehin nicht, also bleibt hoechstens ein verwaister Umriss liegen.
_outline_cache: dict[str, dict] = {}

# Serialisiert das Fuellen des Caches. Ohne ihn wuerde ein Ansturm auf einen
# kalten Cache — etwa wenn nach einem Backend-Neustart viele Zuschauer
# gleichzeitig eine Tracking-Karte oeffnen — fuer JEDEN Aufruf einen eigenen
# 3,8-MB-Download des Geofabrik-Index ausloesen. Der Endpunkt ist oeffentlich,
# die Zahl gleichzeitiger Zuschauer also nicht in unserer Hand. Erst im Lock
# wird der Cache erneut geprueft: Wer waehrend eines laufenden Abrufs wartet,
# findet danach das fertige Ergebnis vor und laedt nichts mehr.
_outline_lock: asyncio.Lock | None = None


def _get_outline_lock() -> asyncio.Lock:
    """Erst beim ersten Aufruf angelegt, damit der Lock an der Event-Loop
    haengt, die ihn auch benutzt — auf Modulebene erzeugt, gehoerte er zu der
    Loop, die beim Import lief (in Tests eine andere als zur Laufzeit)."""
    global _outline_lock
    if _outline_lock is None:
        _outline_lock = asyncio.Lock()
    return _outline_lock


# Ein Umriss ist je nach Region einige zehn bis hundert Kilobyte gross und
# aendert sich nur bei einem Regionswechsel — der Stunden dauert. Ohne
# Cache-Header holt der Browser ihn bei jedem Kartenaufruf neu, und in der App
# wird oft zwischen Karten gewechselt. Fuenf Minuten sind lang genug, um das
# abzustellen, und kurz genug, dass nach einem Wechsel niemand merklich einen
# veralteten Umriss sieht.
_OUTLINE_MAX_AGE = 300


def _outline_response(feature: dict) -> JSONResponse:
    return JSONResponse(
        feature, headers={"Cache-Control": f"public, max-age={_OUTLINE_MAX_AGE}"}
    )


@public_router.get("/outline")
async def region_outline():
    """Umriss der aktiven Kartenregion als GeoJSON-Feature (MultiPolygon).

    Die Karte legt eine Maske ueber alles ausserhalb dieses Umrisses, weil
    ausserhalb keine Route berechenbar ist. Der Umriss MUSS deshalb aus der
    tatsaechlich geladenen Region kommen: Vorher war er eine mitgelieferte
    DACH-Datei im Frontend-Build, die den Regionswechsel im Panel nicht
    mitbekam — nach einem Wechsel behauptete die Karte DACH, waehrend
    GraphHopper laengst etwas anderes geladen hatte. Beobachtet mit einer
    Route bis Bologna, die sauber rechnete, aber im maskierten Bereich lag.

    Mehrere Bestandteile werden VEREINIGT, nicht nur aneinandergehaengt (siehe
    `region_outline.union_coordinates`). Die erste Fassung tat Letzteres, mit
    der Begruendung, ueberlappende Loecher ergaeben dieselbe Aussparung wie ein
    echtes Polygon. Das war falsch: Die Maske stanzt aus dem Weltpolygon jeden
    aeusseren Ring als Loch aus (`buildMask` im Frontend), MapLibre
    trianguliert das mit earcut, und earcut setzt disjunkte Loecher voraus.
    Ueberlappung ist bei Geofabrik-Extracts der Normalfall — im Betrieb ergab
    das schwarze Keile quer ueber die Karte.
    """
    paths = _active_region_paths()
    key = "|".join(paths)
    cached = _outline_cache.get(key)
    if cached is not None:
        return _outline_response(cached)

    async with _get_outline_lock():
        # Zweite Pruefung im Lock: Waehrend des Wartens kann ein anderer
        # Aufruf den Umriss bereits geholt haben.
        cached = _outline_cache.get(key)
        if cached is not None:
            return _outline_response(cached)
        return _outline_response(await _build_outline(paths, key))


def _vereinigen(teile: list[dict]) -> list:
    return region_outline_geom.union_coordinates(
        teile, land=region_outline_geom.landflaeche(teile)
    )


async def _build_outline(paths: list[str], key: str) -> dict:
    """Holt die Geometrien und setzt daraus das Feature zusammen. Nur aus
    `region_outline()` heraus und nur unter dem Lock aufgerufen."""
    try:
        geometries = await geofabrik.region_outlines(paths)
    except ConnectionError as exc:
        # Ohne Umriss zeichnet die Karte keine Maske und bleibt voll nutzbar
        # (siehe `addRegionMask`). Das ist der ehrlichere Ausgang als eine
        # Maske aus veralteten Daten: Sie wuerde einen Routing-Raum
        # behaupten, den niemand geprueft hat.
        raise HTTPException(503, str(exc)) from exc

    teile = []
    for path in paths:
        geometry = geometries.get(path)
        if geometry is None:
            # Einzelner Bestandteil unauffindbar (Region bei Geofabrik
            # umbenannt oder entfallen): Der Umriss waere dann zu klein und
            # wuerde routbares Gebiet als gesperrt darstellen — schlechter als
            # gar keine Maske.
            raise HTTPException(
                503,
                "Der Umriss der aktiven Region ist im Geofabrik-Index nicht "
                f"auffindbar: {path}",
            )
        teile.append(geometry)

    # Im Thread: Das Schliessen der Wasserluecken braucht bei einer Region wie
    # dem halben Balkan knapp eine Sekunde, und das einmal je Region und Prozess.
    coordinates = await asyncio.to_thread(_vereinigen, teile)
    if not coordinates:
        raise HTTPException(503, "Der Umriss der aktiven Region ist leer.")

    feature = {
        "type": "Feature",
        # Die Namensnennung steht bewusst NICHT hier, sondern als Konstante im
        # Frontend (`REGION_ATTRIBUTION`): MapLibre nimmt sie nur beim Anlegen
        # der Quelle entgegen, also bevor diese Antwort da ist. Sie haengt
        # ausserdem nicht an der Region — die Quelle ist immer der
        # Geofabrik-Index. Zwei Stellen mit demselben Text wuerden nur
        # auseinanderlaufen.
        "properties": {"name": ", ".join(paths)},
        "geometry": {"type": "MultiPolygon", "coordinates": coordinates},
    }
    _outline_cache[key] = feature
    return feature
