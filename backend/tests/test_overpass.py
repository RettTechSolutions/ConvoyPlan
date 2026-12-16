"""Tests für den Overpass-Service (Sperrungen entlang der Route)."""
import httpx
import pytest

from app.services import overpass as overpass_svc
from app.services.overpass import (
    _closures_query,
    _sample_route,
    get_closures_along_route,
)


# ── _sample_route ────────────────────────────────────────────────────


def test_sample_route_keeps_short_routes():
    coords = [(48.0, 11.0), (48.1, 11.1)]
    assert _sample_route(coords) == coords


def test_sample_route_keeps_endpoints():
    # 500 Punkte entlang eines Längengrads (~111 km)
    coords = [(48.0 + i * 0.002, 11.0) for i in range(500)]
    sampled = _sample_route(coords, max_points=150)
    assert sampled[0] == coords[0]
    assert sampled[-1] == coords[-1]
    assert len(sampled) <= 152


def test_sample_route_reduces_dense_polyline():
    # 2000 dicht liegende Punkte (~22 km) müssen deutlich reduziert werden
    coords = [(48.0 + i * 0.0001, 11.0) for i in range(2000)]
    sampled = _sample_route(coords, max_points=150)
    assert len(sampled) < 100
    assert sampled[0] == coords[0]
    assert sampled[-1] == coords[-1]


# ── Query-Bau ────────────────────────────────────────────────────────


def test_closures_query_contains_filters():
    q = _closures_query("around:2000,48.00000,11.00000")
    assert 'way["highway"="construction"](around:2000,48.00000,11.00000);' in q
    assert 'node["hazard"="construction"](around:2000,48.00000,11.00000);' in q
    assert "out geom;" in q


# ── get_closures_along_route ─────────────────────────────────────────


class _MockClient:
    """httpx.AsyncClient-Ersatz, der die Query aufzeichnet."""

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, data=None, headers=None):
        _MockClient.last_query = data["data"]
        return httpx.Response(
            200,
            json={"elements": [
                {"type": "node", "id": 1, "lat": 48.05, "lon": 11.05,
                 "tags": {"highway": "construction"}},
            ]},
            request=httpx.Request("POST", url),
        )


@pytest.mark.asyncio
async def test_get_closures_along_route_builds_polyline_query(monkeypatch):
    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _MockClient)
    # GeoJSON-Reihenfolge [lon, lat]
    coords = [(11.0, 48.0), (11.1, 48.1), (11.2, 48.2)]
    result = await get_closures_along_route(coords, corridor_m=1500)

    # Query nutzt Polyline-around mit lat,lon-Reihenfolge und Korridor
    assert "around:1500,48.00000,11.00000" in _MockClient.last_query
    assert "48.20000,11.20000" in _MockClient.last_query

    assert result["type"] == "FeatureCollection"
    assert len(result["features"]) == 1
    assert result["features"][0]["geometry"]["type"] == "Point"


class _FailingThenOkClient(_MockClient):
    calls: list[str] = []

    async def post(self, url, data=None, headers=None):
        _FailingThenOkClient.calls.append(url)
        if len(_FailingThenOkClient.calls) == 1:
            raise httpx.ConnectTimeout("timeout")
        return await super().post(url, data=data, headers=headers)


_ZWEI = ["https://erster.example/api/interpreter", "https://zweiter.example/api/interpreter"]


@pytest.mark.asyncio
async def test_overpass_falls_back_to_mirror(monkeypatch):
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", _ZWEI)
    _FailingThenOkClient.calls = []
    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _FailingThenOkClient)
    result = await get_closures_along_route([(11.0, 48.0), (11.1, 48.1)])
    assert len(_FailingThenOkClient.calls) == 2
    assert _FailingThenOkClient.calls[0] != _FailingThenOkClient.calls[1]
    assert result["type"] == "FeatureCollection"


class _AlwaysFailingClient(_MockClient):
    async def post(self, url, data=None, headers=None):
        raise httpx.ConnectTimeout("timeout")


@pytest.mark.asyncio
async def test_overpass_raises_when_all_mirrors_fail(monkeypatch):
    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _AlwaysFailingClient)
    with pytest.raises(httpx.ConnectTimeout):
        await get_closures_along_route([(11.0, 48.0), (11.1, 48.1)])


# ── Besetzter Server, Teilergebnis, gleichzeitige Abfragen ───────────


class _SkriptClient(_MockClient):
    """Antwortet der Reihe nach mit ``antworten`` (Statuscode, JSON)."""

    antworten: list[tuple[int, dict]] = []
    calls: list[str] = []

    async def post(self, url, data=None, headers=None):
        _SkriptClient.calls.append(url)
        status, body = _SkriptClient.antworten.pop(0)
        return httpx.Response(status, json=body, request=httpx.Request("POST", url))


@pytest.fixture
def skript(monkeypatch):
    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _SkriptClient)
    monkeypatch.setattr(overpass_svc, "_WARTEN_S", (0.0, 0.0))
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", _ZWEI)
    _SkriptClient.calls = []
    return _SkriptClient


@pytest.mark.asyncio
async def test_besetzter_server_wird_erneut_gefragt_statt_zum_spiegel(skript):
    """429 heißt „beide Slots belegt" — kurz warten, dann derselbe Server."""
    skript.antworten = [(429, {}), (200, {"elements": [{"id": 7}]})]
    data = await overpass_svc._post_overpass("q")
    assert data["elements"] == [{"id": 7}]
    assert skript.calls == [_ZWEI[0]] * 2


@pytest.mark.asyncio
async def test_bad_gateway_wird_erneut_gefragt(skript):
    """502 kommt vom Lastverteiler vor overpass-api.de, wenn kein Backend antwortet —
    ein Augenblick, keine Ablehnung der Abfrage. Gemeldet beim Rastplatz-Import:
    „abgelehnt (HTTP 502) — Abschnitt 1 von 12", ohne einen zweiten Versuch."""
    skript.antworten = [(502, {}), (200, {"elements": [{"id": 7}]})]
    data = await overpass_svc._post_overpass("q")
    assert data["elements"] == [{"id": 7}]
    assert skript.calls == [_ZWEI[0]] * 2


@pytest.mark.asyncio
async def test_dauerhaft_besetzt_geht_zum_naechsten_spiegel(skript):
    skript.antworten = [(429, {})] * 3 + [(200, {"elements": []})]
    await overpass_svc._post_overpass("q")
    assert skript.calls[:3] == [_ZWEI[0]] * 3
    assert skript.calls[3] == _ZWEI[1]


@pytest.mark.asyncio
async def test_abbruch_mit_teilergebnis_ist_ein_fehler(skript):
    """Ein Timeout liefert HTTP 200 mit halber Liste — das wäre „keine Brücke gefunden"."""
    halb = {"elements": [{"id": 1}], "remark": 'runtime error: Query timed out in "query" at line 3 after 91 seconds.'}
    skript.antworten = [(200, halb)] * len(overpass_svc.OVERPASS_MIRRORS)
    with pytest.raises(overpass_svc.OverpassUnvollstaendig):
        await overpass_svc.bruecken_entlang([[11.0, 48.0], [11.1, 48.1]])


@pytest.mark.asyncio
async def test_hoechstens_zwei_abfragen_gleichzeitig(monkeypatch):
    """overpass-api.de gibt je IP zwei Slots; die Instanz teilt sich eine IP."""
    import asyncio

    laufend = 0
    hoechstens = 0

    class _Langsam(_MockClient):
        async def post(self, url, data=None, headers=None):
            nonlocal laufend, hoechstens
            laufend += 1
            hoechstens = max(hoechstens, laufend)
            await asyncio.sleep(0.01)
            laufend -= 1
            return httpx.Response(200, json={"elements": []}, request=httpx.Request("POST", url))

    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _Langsam)
    monkeypatch.setattr(overpass_svc, "_SLOTS", asyncio.Semaphore(2))
    await asyncio.gather(*(overpass_svc._post_overpass("q") for _ in range(5)))
    assert hoechstens == 2


def test_liste_kommt_aus_der_einstellung(monkeypatch):
    """OVERPASS_URLS, kommagetrennt; Leerzeichen und leere Einträge fallen weg."""
    import importlib

    from app.config import settings

    monkeypatch.setattr(settings, "overpass_urls", " https://a.example/i , ,https://b.example/i")
    try:
        mod = importlib.reload(overpass_svc)
        assert mod.OVERPASS_MIRRORS == ["https://a.example/i", "https://b.example/i"]
        assert mod.OVERPASS_URL == "https://a.example/i"
    finally:
        monkeypatch.undo()
        importlib.reload(overpass_svc)


# ── Statusprobe ──────────────────────────────────────────────────────


def _probe_mit(monkeypatch, antworten: dict[str, int | Exception]) -> list[str]:
    """Probe gegen gestellte Spiegel; gibt die gefragten Adressen zurück."""
    gefragt: list[str] = []

    class _Client:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kw):
            gefragt.append(url)
            a = antworten[url]
            if isinstance(a, Exception):
                raise a
            return httpx.Response(a, json={"elements": []}, request=httpx.Request("POST", url))

    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(overpass_svc, "OVERPASS_MIRRORS", list(antworten))
    monkeypatch.setattr(
        overpass_svc, "_last_check", {"status": "unknown", "latency_ms": None, "checked_at": None}
    )
    return gefragt


async def test_probe_belegter_slot_ist_ausgelastet_nicht_ausgefallen(monkeypatch):
    """Ein 429 heißt: der Server lebt, die zwei Slots dieser IP sind belegt.
    Echte Abfragen warten und kommen durch — „error" wäre falsch."""
    _probe_mit(monkeypatch, {"https://a.example/i": 429})
    check = await overpass_svc.probe()
    assert check["status"] == "busy"
    assert check["detail"] == "HTTP 429"


async def test_probe_bad_gateway_ist_ausgelastet(monkeypatch):
    _probe_mit(monkeypatch, {"https://a.example/i": 502})
    check = await overpass_svc.probe()
    assert check["status"] == "busy"
    assert check["detail"] == "HTTP 502"


async def test_probe_fragt_den_spiegel_wie_die_abfragen(monkeypatch):
    gefragt = _probe_mit(
        monkeypatch, {"https://a.example/i": httpx.ReadTimeout("x"), "https://b.example/i": 200}
    )
    check = await overpass_svc.probe()
    assert check["status"] == "ok"
    assert gefragt == ["https://a.example/i", "https://b.example/i"]


async def test_probe_ausfall_nennt_den_grund(monkeypatch):
    _probe_mit(monkeypatch, {"https://a.example/i": httpx.ConnectError("x")})
    check = await overpass_svc.probe()
    assert check["status"] == "error"
    assert check["detail"] == "ConnectError"


# ── Zwischenspeicher ─────────────────────────────────────────────────


class _ZaehlClient(_MockClient):
    """Zählt die Anfragen ans Netz; antwortet wie ``_MockClient``."""

    anfragen = 0
    status = 200
    bremse: "asyncio.Event | None" = None

    async def post(self, url, data=None, headers=None):
        _ZaehlClient.anfragen += 1
        if _ZaehlClient.bremse is not None:
            await _ZaehlClient.bremse.wait()
        if _ZaehlClient.status != 200:
            return httpx.Response(_ZaehlClient.status, request=httpx.Request("POST", url))
        return await super().post(url, data=data, headers=headers)


@pytest.fixture
def zaehler(monkeypatch):
    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _ZaehlClient)
    monkeypatch.setattr(overpass_svc, "_WARTEN_S", ())
    _ZaehlClient.anfragen = 0
    _ZaehlClient.status = 200
    _ZaehlClient.bremse = None
    return _ZaehlClient


_ROUTE = [(11.0, 48.0), (11.1, 48.1)]


async def test_gleiche_route_fragt_overpass_nur_einmal(zaehler):
    erste = await get_closures_along_route(_ROUTE)
    zweite = await get_closures_along_route(_ROUTE)
    assert zaehler.anfragen == 1
    assert zweite == erste


async def test_treffer_ist_eine_eigene_kopie(zaehler):
    """traffic._overpass_features schreibt in die Features — ein geteiltes
    Objekt trüge das in den nächsten Treffer."""
    erste = await get_closures_along_route(_ROUTE)
    erste["features"][0]["properties"]["source"] = "verändert"
    zweite = await get_closures_along_route(_ROUTE)
    assert "source" not in zweite["features"][0]["properties"]


async def test_andere_route_fragt_neu(zaehler):
    await get_closures_along_route(_ROUTE)
    await get_closures_along_route([(11.0, 48.0), (11.2, 48.2)])
    assert zaehler.anfragen == 2


async def test_fehler_wird_nicht_gespeichert(zaehler):
    zaehler.status = 429
    with pytest.raises(httpx.HTTPStatusError):
        await get_closures_along_route(_ROUTE)
    assert overpass_svc.last_check()["status"] == "busy"
    zaehler.status = 200
    await get_closures_along_route(_ROUTE)
    assert zaehler.anfragen == 2


async def test_abgelaufener_eintrag_fragt_neu(zaehler, monkeypatch):
    jetzt = [1000.0]
    monkeypatch.setattr(overpass_svc.time, "monotonic", lambda: jetzt[0])
    await get_closures_along_route(_ROUTE)
    jetzt[0] += overpass_svc.CACHE_SPERRUNGEN_S + 1
    await get_closures_along_route(_ROUTE)
    assert zaehler.anfragen == 2


async def test_gleichzeitige_gleiche_abfragen_teilen_sich_einen_slot(zaehler):
    import asyncio

    zaehler.bremse = asyncio.Event()
    a = asyncio.create_task(get_closures_along_route(_ROUTE))
    b = asyncio.create_task(get_closures_along_route(_ROUTE))
    await asyncio.sleep(0.01)
    zaehler.bremse.set()
    ra, rb = await asyncio.gather(a, b)
    assert zaehler.anfragen == 1
    assert ra == rb
    assert ra is not rb


async def test_abbruch_eines_wartenden_laesst_die_abfrage_weiterlaufen(zaehler):
    import asyncio

    zaehler.bremse = asyncio.Event()
    a = asyncio.create_task(get_closures_along_route(_ROUTE))
    await asyncio.sleep(0.01)
    a.cancel()
    zaehler.bremse.set()
    await asyncio.sleep(0.01)
    await get_closures_along_route(_ROUTE)
    assert zaehler.anfragen == 1


async def test_treffer_aendert_den_status_nicht(zaehler):
    """Ein Treffer sagt nichts über den Server — sonst stünde „ok, 0 ms" da."""
    await get_closures_along_route(_ROUTE)
    vorher = overpass_svc.last_check()
    await get_closures_along_route(_ROUTE)
    assert overpass_svc.last_check() == vorher


async def test_tankstellen_ein_paar_meter_weiter_treffen_den_speicher(zaehler):
    await overpass_svc.find_fuel_stations(48.123401, 11.5)
    await overpass_svc.find_fuel_stations(48.123419, 11.5)
    assert zaehler.anfragen == 1


def test_speicher_ist_gedeckelt(monkeypatch):
    monkeypatch.setattr(overpass_svc, "_CACHE_MAX_BYTES", 100)
    for i in range(10):
        overpass_svc._cache_schreiben(f"k{i}", b"x" * 20, 60)
    assert overpass_svc._cache_bytes <= 100
    assert "k9" in overpass_svc._cache and "k0" not in overpass_svc._cache


# ── Lange Routen in Abschnitten ──────────────────────────────────────


def test_abschnitte_ueberlappen_um_einen_punkt():
    assert overpass_svc.abschnitte([1, 2, 3], 5) == [[1, 2, 3]]
    assert overpass_svc.abschnitte(list(range(7)), 3) == [[0, 1, 2, 3], [3, 4, 5, 6]]
    assert overpass_svc.abschnitte(list(range(8)), 3) == [[0, 1, 2, 3], [3, 4, 5, 6], [6, 7]]


class _AbschnittClient(_MockClient):
    """Merkt sich jede Abfrage und wie viele gleichzeitig liefen; jede Antwort
    enthält dasselbe Element — es liegt im Überlapp."""

    abfragen: list[str] = []
    laufend = 0
    hoechstens = 0
    scheitern_bei: int | None = None

    async def post(self, url, data=None, headers=None):
        import asyncio

        cls = _AbschnittClient
        cls.abfragen.append(data["data"])
        cls.laufend += 1
        cls.hoechstens = max(cls.hoechstens, cls.laufend)
        await asyncio.sleep(0)
        cls.laufend -= 1
        if cls.scheitern_bei == len(cls.abfragen):
            raise httpx.ConnectTimeout("timeout")
        return httpx.Response(
            200,
            json={"elements": [
                {"type": "way", "id": 7, "geometry": [{"lat": 48.0, "lon": 11.0}, {"lat": 48.1, "lon": 11.1}],
                 "tags": {"bridge": "yes"}},
                {"type": "way", "id": 100 + len(cls.abfragen),
                 "geometry": [{"lat": 48.0, "lon": 11.0}, {"lat": 48.1, "lon": 11.1}],
                 "tags": {"bridge": "yes"}},
            ]},
            request=httpx.Request("POST", url),
        )


@pytest.fixture
def abschnitt(monkeypatch):
    monkeypatch.setattr(overpass_svc.httpx, "AsyncClient", _AbschnittClient)
    _AbschnittClient.abfragen = []
    _AbschnittClient.laufend = _AbschnittClient.hoechstens = 0
    _AbschnittClient.scheitern_bei = None
    return _AbschnittClient


# ~330 km Nord-Süd: _sample_route lässt ~150 Punkte übrig, also drei Abschnitte.
_LANG = [(11.0, 47.0 + i * 0.003) for i in range(1000)]


async def test_lange_route_fragt_sperrungen_in_abschnitten_mit_kurzem_timeout(abschnitt):
    fc = await get_closures_along_route(_LANG)
    assert len(abschnitt.abfragen) == 3
    assert all(f"[timeout:{overpass_svc.SPERRUNGEN_TIMEOUT_S}]" in q for q in abschnitt.abfragen)
    ids = [f["properties"]["osm_id"] for f in fc["features"]]
    assert ids.count(7) == 1  # im Überlapp gefunden, einmal gezählt
    assert len(ids) == 4


async def test_abschnitte_laufen_nacheinander(abschnitt):
    """Der zweite Slot der IP bleibt für Tankstellen und Sperrungen frei."""
    await overpass_svc.bruecken_entlang([[11.0 + (i % 2) * 0.001, 47.0 + i * 0.001] for i in range(1000)])
    assert len(abschnitt.abfragen) == 3
    assert abschnitt.hoechstens == 1


async def test_scheitert_ein_abschnitt_scheitert_die_suche(abschnitt, monkeypatch):
    """Eine halbe Liste sähe aus wie „keine Brücke" auf dem Rest der Strecke."""
    monkeypatch.setattr(overpass_svc, "_WARTEN_S", ())
    abschnitt.scheitern_bei = 2
    with pytest.raises(httpx.ConnectTimeout):
        await overpass_svc.bruecken_entlang([[11.0 + (i % 2) * 0.001, 47.0 + i * 0.001] for i in range(1000)])


async def test_gescheiterter_abschnitt_kostet_beim_naechsten_versuch_nur_sich_selbst(abschnitt, monkeypatch):
    monkeypatch.setattr(overpass_svc, "_WARTEN_S", ())
    route = [[11.0 + (i % 2) * 0.001, 47.0 + i * 0.001] for i in range(1000)]
    abschnitt.scheitern_bei = 2
    with pytest.raises(httpx.ConnectTimeout):
        await overpass_svc.bruecken_entlang(route)
    abschnitt.scheitern_bei = None
    vorher = len(abschnitt.abfragen)
    await overpass_svc.bruecken_entlang(route)
    assert len(abschnitt.abfragen) - vorher == 2  # der erste kam aus dem Zwischenspeicher
