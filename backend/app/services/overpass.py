import asyncio
import hashlib
import json
import logging
import math
import time
from collections import OrderedDict

from datetime import datetime, timezone

from urllib.parse import urlsplit

import httpx

from app.config import settings
from app.services import overpass_lokal
from app.services.overpass_lokal import NichtBereit as OverpassNichtBereit  # noqa: F401

# In dieser Reihenfolge versucht (OVERPASS_URLS). overpass.kumi.systems und
# overpass.private.coffee standen hier als Ersatz und antworteten im Oktober
# 2026 nur noch mit 500 — ein toter Spiegel kostet bei jedem Ausfall des
# ersten Servers Zeit und bringt nichts.
OVERPASS_MIRRORS = [u.strip() for u in settings.overpass_urls.split(",") if u.strip()] or [
    "https://overpass-api.de/api/interpreter"
]
OVERPASS_URL = OVERPASS_MIRRORS[0]
log = logging.getLogger(__name__)
_HEADERS = {"Accept": "*/*", "User-Agent": "ConvoyPlan/1.0"}

_last_check: dict = {"status": "unknown", "latency_ms": None, "checked_at": None}


def last_check() -> dict:
    return dict(_last_check)


async def probe() -> dict:
    """Lightweight reachability check, cached for 60 s to avoid hammering Overpass.

    Fragt die Spiegel in derselben Reihenfolge wie die echten Abfragen. Ein
    besetzter Server (429/502/503/504) ist ``busy``, nicht ``error``: overpass-api.de
    gibt je IP zwei Slots, und die Probe konkurriert mit den Abfragen dieser
    Instanz. Echte Abfragen warten in dem Fall und kommen durch — die Probe
    meldete bis dahin jeden belegten Slot als Ausfall. ``detail`` nennt den
    Grund des letzten Fehlschlags.
    """
    if _last_check["checked_at"] is not None:
        last = datetime.fromisoformat(_last_check["checked_at"])
        if (datetime.now(timezone.utc) - last).total_seconds() < 60:
            return dict(_last_check)

    query = "[out:json][timeout:5];node(51.505,-0.09,51.51,-0.08);out 1;"
    besetzt = False
    detail: str | None = None
    nicht_bereit: str | None = None
    async with httpx.AsyncClient(timeout=8.0) as client:
        for url in OVERPASS_MIRRORS:
            if overpass_lokal.ist_lokal(url):
                zustand = overpass_lokal.zustand()
                if not zustand.verfuegbar:
                    # Baut sie oder hat sie eine andere Region, fragen auch die
                    # echten Abfragen sie nicht — die Probe auch nicht.
                    nicht_bereit = nicht_bereit or zustand.grund
                    continue
            t0 = time.monotonic()
            try:
                resp = await client.post(url, data={"data": query}, headers=_HEADERS)
            except Exception as exc:
                detail = type(exc).__name__
                log.warning("Overpass-Probe %s: %s", url, detail)
                continue
            if resp.is_success:
                _vermerken("ok", latency_ms=round((time.monotonic() - t0) * 1000), quelle=_quelle_name(url))
                return dict(_last_check)
            detail = f"HTTP {resp.status_code}"
            besetzt = besetzt or resp.status_code in _BESETZT
            log.warning("Overpass-Probe %s: %s", url, detail)

    if detail is None and nicht_bereit is not None:
        # Nur die eigene Instanz, und die ist noch nicht so weit: ein Neuaufbau
        # ist eine Pause wie beim Graphen, kein Ausfall.
        status = "building" if nicht_bereit == overpass_lokal.GRUND_IMPORT else "error"
        _vermerken(status, detail=overpass_lokal.MELDUNG[nicht_bereit], quelle="eigene")
        return dict(_last_check)
    _vermerken("busy" if besetzt else "error", detail=detail)
    return dict(_last_check)


# overpass-api.de gibt je IP zwei Slots, und die ganze Instanz teilt sich eine.
# Nach einer Routenberechnung starten Sperrungen, Tankstellen und Brücken
# gleichzeitig — die dritte Abfrage bekam 429, die Spiegel dahinter waren
# ebenfalls nicht zu haben, und die Brückensuche meldete „nicht erreichbar".
# Deshalb höchstens zwei gleichzeitig, und ein besetzter Server wird nach einer
# Pause noch einmal gefragt, bevor es zum nächsten Spiegel geht.
#
# 502 gehört dazu: overpass-api.de steht hinter einem Lastverteiler, und der
# antwortet 502, wenn gerade kein Backend annimmt (Neustart, Überlast). Das ist
# ein Augenblick, keine Ablehnung der Abfrage. Ohne Wiederholung brach der
# Rastplatz-Import an der ersten Kachel mit „abgelehnt (HTTP 502)" ab, und die
# Statusanzeige stand auf Ausfall.
#
# Die Grenze gilt je Server, nicht für alle zusammen: jeder öffentliche Server
# zählt seine Slots selbst. Die eigene Instanz (docker/overpass) hat keine
# fremde Grenze; dort gilt OVERPASS_LOCAL_SLOTS (= OVERPASS_RATE_LIMIT des
# Dienstes), sonst stünden Abfragen im Backend Schlange, die der Dienst
# längst angenommen hätte.
OEFFENTLICH_SLOTS = 2
_slots: dict[str, asyncio.Semaphore] = {}
_BESETZT = {429, 502, 503, 504}
_WARTEN_S = (5.0, 15.0)
_WARTEN_MAX_S = 30.0


class OverpassUnvollstaendig(Exception):
    """Overpass hat abgebrochen (Zeit, Speicher) und nur einen Teil geliefert."""


def _wartezeit(resp: httpx.Response, standard: float) -> float:
    try:
        return min(float(resp.headers.get("Retry-After", "")), _WARTEN_MAX_S)
    except ValueError:
        return standard


# ── Zwischenspeicher ─────────────────────────────────────────────────
# Dieselbe Abfrage kommt oft mehrmals: eine Route wird neu berechnet, mehrere
# Leute öffnen denselben Konvoi, ein Tankstopp liegt nach einer Umplanung ein
# paar Meter weiter. Jede davon kostet einen der zwei Slots dieser IP. Der
# Schlüssel ist die Abfrage selbst (SHA-256) — gleiche Route, gleiche Abfrage.
#
# Gespeichert werden die rohen Bytes, nicht das geparste JSON: Aufrufer ändern
# die Ergebnisse (``traffic._overpass_features`` setzt ``source``), und ein
# geteiltes Objekt trüge das in den nächsten Treffer. Fehler und Abbrüche mit
# Teilergebnis werden nie gespeichert.
#
# Wie lange, hängt davon ab, wie schnell sich die Daten ändern: Baustellen in
# OSM werden eingetragen und beendet, Tankstellen und Brücken praktisch nie.
# Im Speicher je Prozess, wie ``rate_limit`` — ein Neustart fängt leer an.
CACHE_SPERRUNGEN_S = 15 * 60
CACHE_TANKSTELLEN_S = 6 * 3600
CACHE_BRUECKEN_S = 24 * 3600
_CACHE_MAX_BYTES = 64 * 1024 * 1024

_cache: OrderedDict[str, tuple[float, bytes]] = OrderedDict()
_cache_bytes = 0
# Läuft dieselbe Abfrage schon, warten weitere Aufrufer auf sie statt einen
# zweiten Slot zu belegen.
_laufend: dict[str, asyncio.Task] = {}


def cache_leeren() -> None:
    global _cache_bytes
    _cache.clear()
    _cache_bytes = 0
    _laufend.clear()
    _slots.clear()


def _quelle_name(url: str) -> str:
    if overpass_lokal.ist_lokal(url):
        return "eigene"
    return urlsplit(url).hostname or url


def _slot(url: str) -> asyncio.Semaphore:
    name = _quelle_name(url)
    sem = _slots.get(name)
    if sem is None:
        anzahl = settings.overpass_local_slots if name == "eigene" else OEFFENTLICH_SLOTS
        sem = _slots[name] = asyncio.Semaphore(max(1, anzahl))
    return sem


def _quelle(lokal_erlaubt: bool) -> tuple[str, dict[str, overpass_lokal.Zustand]]:
    """Wer zuerst gefragt würde, und der Zustand der eigenen Instanz.

    Die Kennung geht in den Schlüssel des Zwischenspeichers: Eine Antwort der
    eigenen Instanz gilt nur für deren Region und Datenstand. Nach einem
    Regionswechsel fände eine alte Antwort sonst ihren Weg zurück — für die
    neue Region sähe sie aus wie „nichts gefunden".
    """
    zustaende: dict[str, overpass_lokal.Zustand] = {}
    for url in OVERPASS_MIRRORS:
        if not overpass_lokal.ist_lokal(url):
            return "oeffentlich", zustaende
        if not lokal_erlaubt:
            continue
        zustand = zustaende.setdefault("eigene", overpass_lokal.zustand())
        if zustand.verfuegbar:
            return zustand.kennung, zustaende
    return "keine", zustaende


def _cache_lesen(schluessel: str) -> bytes | None:
    global _cache_bytes
    eintrag = _cache.get(schluessel)
    if eintrag is None:
        return None
    ablauf, roh = eintrag
    if ablauf <= time.monotonic():
        del _cache[schluessel]
        _cache_bytes -= len(roh)
        return None
    _cache.move_to_end(schluessel)
    return roh


def _cache_schreiben(schluessel: str, roh: bytes, dauer_s: float) -> None:
    global _cache_bytes
    if len(roh) > _CACHE_MAX_BYTES // 4:
        return  # ein Riese verdrängte alles andere
    alt = _cache.pop(schluessel, None)
    if alt is not None:
        _cache_bytes -= len(alt[1])
    _cache[schluessel] = (time.monotonic() + dauer_s, roh)
    _cache_bytes += len(roh)
    while _cache_bytes > _CACHE_MAX_BYTES and _cache:
        _, (_, verdraengt) = _cache.popitem(last=False)
        _cache_bytes -= len(verdraengt)


async def _post_overpass(
    query: str, timeout: float = 40.0, cache_s: float = 0, lokal_erlaubt: bool = True
) -> dict:
    """POST a query to Overpass, falling back through the mirror list.

    Eine Antwort mit ``remark: runtime error …`` ist ein Abbruch mit
    Teilergebnis (HTTP 200). Sie gilt als Fehler: eine halbe Brückenliste
    sähe aus wie „keine Brücke gefunden".

    Mit ``cache_s`` wird eine erfolgreiche Antwort so lange aufbewahrt; eine
    gleiche Abfrage, die gerade läuft, wird mitbenutzt.

    ``lokal_erlaubt=False`` lässt die eigene Instanz aus — für Abfragen, die
    über ihre Region hinausgehen können (Rastplatz-Import eines Landes, das
    nicht ganz in der Region liegt). Bleibt
    kein Server übrig, kommt :class:`OverpassNichtBereit` mit Grund.
    """
    kennung, zustaende = _quelle(lokal_erlaubt)
    if not cache_s:
        return json.loads(await _abrufen(query, timeout, lokal_erlaubt, zustaende))

    schluessel = hashlib.sha256(f"{kennung}\n{query}".encode()).hexdigest()
    roh = _cache_lesen(schluessel)
    if roh is not None:
        return json.loads(roh)

    aufgabe = _laufend.get(schluessel)
    if aufgabe is None:
        aufgabe = asyncio.ensure_future(_abrufen(query, timeout, lokal_erlaubt, zustaende))
        _laufend[schluessel] = aufgabe

        def _fertig(t: asyncio.Task) -> None:
            if _laufend.get(schluessel) is t:
                del _laufend[schluessel]
            if t.cancelled():
                return
            if t.exception() is None:  # liest die Ausnahme auch ab, falls niemand mehr wartet
                _cache_schreiben(schluessel, t.result(), cache_s)

        aufgabe.add_done_callback(_fertig)
    # shield: bricht ein Aufrufer ab (Browser geschlossen), läuft die Abfrage
    # für die anderen und für den Zwischenspeicher weiter.
    return json.loads(await asyncio.shield(aufgabe))


async def _abrufen(
    query: str,
    timeout: float,
    lokal_erlaubt: bool = True,
    zustaende: dict[str, overpass_lokal.Zustand] | None = None,
) -> bytes:
    """Eine Abfrage über die Spiegel; gibt den geprüften Antwortkörper zurück.

    Vermerkt das Ergebnis für die Statusanzeige — hier und nicht beim Aufrufer,
    denn ein Treffer im Zwischenspeicher sagt nichts über den Server.

    Die eigene Instanz wird nur gefragt, wenn ihre Region passt
    (``overpass_lokal``); sonst geht es zum nächsten Server. Der Slot wird je
    Server genommen, nicht für die ganze Schleife — wer auf die eigene Instanz
    wartet, soll keinen Slot von overpass-api.de blockieren und umgekehrt.
    """
    zustaende = dict(zustaende or {})
    last_exc: Exception | None = None
    nicht_bereit: str | None = None
    t0 = time.monotonic()
    async with httpx.AsyncClient(timeout=timeout) as client:
        for url in OVERPASS_MIRRORS:
            if overpass_lokal.ist_lokal(url):
                if not lokal_erlaubt:
                    nicht_bereit = nicht_bereit or overpass_lokal.GRUND_AUSSERHALB
                    continue
                zustand = zustaende.setdefault("eigene", overpass_lokal.zustand())
                if not zustand.verfuegbar:
                    nicht_bereit = nicht_bereit or zustand.grund
                    continue
            async with _slot(url):
                for versuch in range(len(_WARTEN_S) + 1):
                    try:
                        resp = await client.post(url, data={"data": query}, headers=_HEADERS)
                        if resp.status_code in _BESETZT and versuch < len(_WARTEN_S):
                            await asyncio.sleep(_wartezeit(resp, _WARTEN_S[versuch]))
                            continue
                        resp.raise_for_status()
                        data = resp.json()
                        remark = str(data.get("remark") or "")
                        if remark.startswith("runtime error"):
                            raise OverpassUnvollstaendig(remark)
                        _vermerken(
                            "ok",
                            latency_ms=round((time.monotonic() - t0) * 1000),
                            quelle=_quelle_name(url),
                        )
                        return resp.content
                    except Exception as exc:
                        last_exc = exc
                    break
    if last_exc is None:
        # Niemand gefragt: nur die eigene Instanz eingetragen, und die darf nicht.
        grund = nicht_bereit or overpass_lokal.GRUND_AUS
        if grund == overpass_lokal.GRUND_IMPORT:
            _vermerken("building", detail=overpass_lokal.MELDUNG[grund], quelle="eigene")
        raise overpass_lokal.NichtBereit(grund)
    besetzt = (
        isinstance(last_exc, httpx.HTTPStatusError)
        and last_exc.response.status_code in _BESETZT
    )
    _vermerken("busy" if besetzt else "error", detail=_grund(last_exc))
    raise last_exc  # type: ignore[misc]


def _grund(exc: Exception | None) -> str | None:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__ if exc else None


def _vermerken(
    status: str, latency_ms: int | None = None, detail: str | None = None, quelle: str | None = None
) -> None:
    global _last_check
    _last_check = {
        "status": status,
        "latency_ms": latency_ms,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    if detail:
        _last_check["detail"] = detail
    if quelle:
        # „eigene" oder der Host des öffentlichen Servers — nie die ganze Adresse.
        _last_check["quelle"] = quelle


def _closures_query(around_filter: str, timeout_s: int = 25) -> str:
    # Focused only on actual construction/road-works — access=no is far too broad
    return f"""
[out:json][timeout:{timeout_s}];
(
  way["highway"="construction"]({around_filter});
  way["highway"]["construction"~"."]({around_filter});
  node["highway"="road_works"]({around_filter});
  node["highway"="construction"]({around_filter});
  node["hazard"="construction"]({around_filter});
);
out geom;
"""


def _build_query(lat: float, lon: float, radius_m: int = 15000) -> str:
    return _closures_query(f"around:{radius_m},{lat},{lon}")


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _sample_route(coords: list[tuple[float, float]], max_points: int = 150) -> list[tuple[float, float]]:
    """Thin out a [(lat, lon), ...] polyline so the Overpass query stays small.

    Keeps the first and last point and drops intermediate points closer than a
    distance threshold derived from the route length and ``max_points``.
    """
    if len(coords) <= 2:
        return coords

    total_m = sum(
        _haversine_m(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1])
        for i in range(len(coords) - 1)
    )
    min_gap_m = max(300.0, total_m / max_points)

    sampled = [coords[0]]
    acc = 0.0
    for i in range(1, len(coords) - 1):
        acc += _haversine_m(coords[i - 1][0], coords[i - 1][1], coords[i][0], coords[i][1])
        if acc >= min_gap_m:
            sampled.append(coords[i])
            acc = 0.0
    sampled.append(coords[-1])
    return sampled


def _to_geojson(elements: list) -> dict:
    features = []
    for el in elements:
        props = {k: v for k, v in el.get("tags", {}).items()}
        props["osm_type"] = el.get("type")
        props["osm_id"] = el.get("id")

        if el["type"] == "node":
            geometry = {"type": "Point", "coordinates": [el["lon"], el["lat"]]}
        elif el["type"] == "way" and "geometry" in el:
            coords = [[g["lon"], g["lat"]] for g in el["geometry"]]
            geometry = {"type": "LineString", "coordinates": coords}
        else:
            continue

        features.append({"type": "Feature", "geometry": geometry, "properties": props})

    return {"type": "FeatureCollection", "features": features}


async def find_fuel_stations(lat: float, lon: float, radius_m: int = 3000) -> list[dict]:
    """Return nearby fuel stations sorted by distance from (lat, lon)."""
    # Auf ~10 m gerundet: ein Tankstopp, der nach einer Umplanung ein paar
    # Meter weiter liegt, trifft so denselben Eintrag im Zwischenspeicher.
    # Die Entfernungen unten rechnen weiter vom genauen Punkt.
    query = f"""
[out:json][timeout:15];
node["amenity"="fuel"](around:{radius_m},{lat:.4f},{lon:.4f});
out body;
"""
    data = await _post_overpass(query, timeout=20.0, cache_s=CACHE_TANKSTELLEN_S)

    import math

    def _dist(a_lat, a_lon):
        dlat = math.radians(a_lat - lat)
        dlon = math.radians(a_lon - lon)
        a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat)) * math.cos(math.radians(a_lat)) * math.sin(dlon / 2) ** 2
        return 6_371_000 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    stations = []
    for el in data.get("elements", []):
        if el.get("type") != "node":
            continue
        tags = el.get("tags", {})
        stations.append({
            "osm_id": el["id"],
            "lat": el["lat"],
            "lon": el["lon"],
            "name": tags.get("name") or tags.get("brand") or "Tankstelle",
            "brand": tags.get("brand"),
            "operator": tags.get("operator"),
            "opening_hours": tags.get("opening_hours"),
            "distance_m": round(_dist(el["lat"], el["lon"])),
        })

    stations.sort(key=lambda s: s["distance_m"])
    return stations[:10]


async def _run_closures_query(query: str) -> dict:
    data = await _post_overpass(query, timeout=35.0, cache_s=CACHE_SPERRUNGEN_S)
    return _to_geojson(data.get("elements", []))


async def get_closures(lat: float, lon: float, radius_m: int = 15000) -> dict:
    return await _run_closures_query(_build_query(lat, lon, radius_m))


# ── Lange Routen in Abschnitten ──────────────────────────────────────
# Eine einzige Abfrage über die ganze Route musste ein großes Timeout ansagen
# (Brücken 90 s), und nach dem angesagten Timeout reserviert Overpass vorab:
# unter Last wird so eine Abfrage zuerst abgewiesen, auch wenn sie schnell
# gewesen wäre. Abschnitte mit kurzem Timeout kommen eher durch, landen je
# einzeln im Zwischenspeicher und laufen nacheinander — so bleibt der zweite
# Slot der IP für Sperrungen und Tankstellen frei.
SPERRUNGEN_PUNKTE_JE_ABSCHNITT = 50
SPERRUNGEN_TIMEOUT_S = 20


def abschnitte(punkte: list, je: int) -> list[list]:
    """``punkte`` in Stücke zu höchstens ``je + 1`` Punkten, je einer Überlappung.

    Die Überlappung schließt die Lücke zwischen zwei Abschnitten; was dort
    liegt, steht in beiden Antworten und wird beim Zusammenführen einmal gezählt.
    """
    if len(punkte) <= je + 1:
        return [punkte]
    return [punkte[i:i + je + 1] for i in range(0, len(punkte) - 1, je)]


def _ohne_doppelte(elemente: list[dict]) -> list[dict]:
    gesehen: set[tuple] = set()
    out = []
    for el in elemente:
        schluessel = (el.get("type"), el.get("id"))
        if schluessel in gesehen:
            continue
        gesehen.add(schluessel)
        out.append(el)
    return out


async def get_closures_along_route(
    coordinates: list[tuple[float, float]], corridor_m: int = 2000
) -> dict:
    """Closures within ``corridor_m`` of a route given as [(lon, lat), ...] (GeoJSON order).

    Scheitert ein Abschnitt, scheitert die Abfrage: eine halbe Liste sähe aus
    wie „keine Sperrung" auf dem Rest der Strecke.
    """
    latlon = [(lat, lon) for lon, lat in coordinates]
    sampled = _sample_route(latlon)
    elemente: list[dict] = []
    for stueck in abschnitte(sampled, SPERRUNGEN_PUNKTE_JE_ABSCHNITT):
        coord_str = ",".join(f"{lat:.5f},{lon:.5f}" for lat, lon in stueck)
        query = _closures_query(f"around:{corridor_m},{coord_str}", SPERRUNGEN_TIMEOUT_S)
        data = await _post_overpass(
            query, timeout=SPERRUNGEN_TIMEOUT_S + 10.0, cache_s=CACHE_SPERRUNGEN_S
        )
        elemente.extend(data.get("elements", []))
    return _to_geojson(_ohne_doppelte(elemente))


async def bruecken_entlang(coordinates: list) -> list[dict]:
    """Brückenwege im schmalen Korridor um die Route ``[[lon, lat], …]``.

    Die Abfragen baut ``services/bruecken.py`` (eine je Abschnitt); hier werden
    sie nacheinander geholt und zusammengeführt. Scheitert ein Abschnitt,
    scheitert die Suche — eine halbe Brückenliste sähe aus wie „keine Brücke".
    """
    from app.services import bruecken as bruecken_svc

    elemente: list[dict] = []
    for query in bruecken_svc.abfragen(coordinates):
        data = await _post_overpass(
            query, timeout=bruecken_svc.TIMEOUT_S + 10.0, cache_s=CACHE_BRUECKEN_S
        )
        elemente.extend(data.get("elements", []))
    return _ohne_doppelte(elemente)
