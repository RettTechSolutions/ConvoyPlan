"""Ein Halt über seine Abfahrtszeit statt über Minuten.

Die Zusagen:

- „weiter um 07:00“ bleibt 07:00, wenn sich die Ankunft verschiebt; die
  Haltezeit folgt daraus, und alles dahinter samt Ziel richtet sich danach;
- wer zu spät ankommt, fährt ohne Halt weiter, die feste Abfahrt bleibt stehen;
- ein anderer Marschtag nimmt die Abfahrt mit, eine andere Uhrzeit nicht;
- eine geänderte Haltezeit steht sofort im Zeitplan, nicht erst nach der
  nächsten Routenberechnung;
- eine Tagesruhe, die dadurch unter 11 h fällt, wird wieder empfohlen.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.api.deps import get_org_context, get_token_data
from app.main import app
from app.services import routing as routing_svc
from app.services import schedule, zeitplan
from tests.test_halte_neu_verteilen import (  # noqa: F401 — Fixtures
    COORDS,
    DAUER_S,
    ROUTE_M,
    _bei,
    _client,
    reset_db_engine,
    verband,
)

ABMARSCH = datetime(2026, 12, 23, 8, 0)


def _wp(halt=0, fest=None):
    return SimpleNamespace(id="x", hold_duration_min=halt, abfahrt_fest=fest,
                           planned_arrival=None, planned_departure=None)


def _rechnen(*wps_stunden, abmarsch=ABMARSCH):
    punkte = [(wp, _bei(h)) for wp, h in wps_stunden]
    zeitplan.setzen(punkte, abmarsch, COORDS, ROUTE_M, DAUER_S, None)
    return [wp for wp, _ in punkte]


def _nahe(ist, soll):
    if isinstance(ist, str):
        ist = datetime.fromisoformat(ist)
    assert abs(ist - soll) < timedelta(minutes=2), (ist, soll)


# ── Die Regel, ohne Datenbank ────────────────────────────────────────────────


def test_haltezeit_folgt_aus_der_ankunft():
    fest = datetime(2026, 12, 24, 7, 0)
    ruhe, danach = _rechnen((_wp(660, fest), 6), (_wp(), 8))
    _nahe(ruhe.planned_arrival, datetime(2026, 12, 23, 14, 0))
    assert ruhe.planned_departure == fest
    assert ruhe.hold_duration_min == pytest.approx(17 * 60, abs=2)
    _nahe(danach.planned_arrival, datetime(2026, 12, 24, 9, 0))


def test_ziel_rechnet_mit_der_genauen_abfahrt():
    """Die Minuten sind gerundet; die Ankunft am Ziel darf davon nichts merken."""
    fest = datetime(2026, 12, 24, 7, 0)
    wps = _rechnen((_wp(0, fest), 6), (_wp(15), 8))
    ziel = schedule.destination_arrival(ABMARSCH, DAUER_S, wps)
    gefahren = wps[0].planned_arrival - ABMARSCH
    assert ziel == fest + timedelta(seconds=DAUER_S) - gefahren + timedelta(minutes=15)


def test_zu_spaet_heisst_ohne_halt_weiter():
    fest = datetime(2026, 12, 23, 13, 0)
    [wp] = _rechnen((_wp(30, fest), 6))
    assert wp.hold_duration_min == 0
    assert wp.planned_departure == wp.planned_arrival > fest
    assert wp.abfahrt_fest == fest


@pytest.mark.parametrize("neu, tage", [
    (datetime(2026, 12, 23, 23, 0), 0),   # nur die Uhrzeit
    (datetime(2026, 12, 25, 8, 0), 2),
    (datetime(2026, 12, 24, 6, 0), 1),    # 22 h, aber der nächste Marschtag
    (datetime(2026, 12, 16, 8, 0), -7),
])
def test_marschtag_verschoben(neu, tage):
    assert zeitplan.tage_verschoben(ABMARSCH, neu) == tage


def test_ueber_mitternacht_ist_kein_marschtag():
    assert zeitplan.tage_verschoben(datetime(2026, 12, 23, 22, 0), datetime(2026, 12, 24, 1, 0)) == 0
    assert zeitplan.tage_verschoben(None, ABMARSCH) == 0


# ── Durch die App ────────────────────────────────────────────────────────────


async def _wegpunkt(client, cid, stunden, name, **kw):
    lat, lon = _bei(stunden)
    r = await client.post(f"/api/convoys/{cid}/waypoints",
                          json={"name": name, "type": "stop", "lat": lat, "lon": lon, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def _stand(client, cid):
    wps = {w["name"]: w for w in (await client.get(f"/api/convoys/{cid}/waypoints")).json()}
    return wps, (await client.get(f"/api/convoys/{cid}/route")).json()


@pytest.fixture
async def marsch(verband):  # noqa: F811
    """Zwei Halte nach 6 und 8 h, Abmarsch 23.12. 08:00, Route gespeichert."""
    nutzer = SimpleNamespace(id=verband.user_id, email="hv@test.invalid", is_superadmin=False)
    app.dependency_overrides[get_org_context] = lambda: (nutzer, SimpleNamespace(id=verband.org_id), "planer")
    async with _client() as client:
        cid = verband.convoy_id
        a = await _wegpunkt(client, cid, 6, "Ruhe", order_index=0, hold_duration_min=660)
        b = await _wegpunkt(client, cid, 8, "Danach", order_index=1)
        r = await client.put(f"/api/convoys/{cid}", json={"start_time": ABMARSCH.isoformat()})
        assert r.status_code == 200, r.text
        yield SimpleNamespace(client=client, cid=cid, ruhe=f"/api/convoys/{cid}/waypoints/{a['id']}",
                              danach=f"/api/convoys/{cid}/waypoints/{b['id']}")


async def test_haltezeit_wirkt_sofort_im_zeitplan(marsch):
    wps, _ = await _stand(marsch.client, marsch.cid)
    _nahe(wps["Danach"]["planned_arrival"], datetime(2026, 12, 24, 3, 0))
    r = await marsch.client.put(marsch.ruhe, json={"hold_duration_min": 60})
    _nahe(r.json()["planned_departure"], datetime(2026, 12, 23, 15, 0))
    wps, route = await _stand(marsch.client, marsch.cid)
    _nahe(wps["Danach"]["planned_arrival"], datetime(2026, 12, 23, 17, 0))
    _nahe(route["planned_arrival"], datetime(2026, 12, 23, 19, 0))


async def test_feste_abfahrt_bleibt_bei_anderer_ankunft(marsch):
    c = marsch.client
    r = await c.put(marsch.ruhe, json={"abfahrt_fest": "2026-12-24T07:00"})
    assert r.status_code == 200, r.text
    assert r.json()["planned_departure"] == "2026-12-24T07:00:00"
    assert r.json()["hold_duration_min"] == pytest.approx(17 * 60, abs=2)

    # Zwei Stunden später los: gleiche Abfahrt, kürzerer Halt.
    await c.put(f"/api/convoys/{marsch.cid}", json={"start_time": "2026-12-23T10:00"})
    wps, route = await _stand(c, marsch.cid)
    assert wps["Ruhe"]["planned_departure"] == "2026-12-24T07:00:00"
    assert wps["Ruhe"]["hold_duration_min"] == pytest.approx(15 * 60, abs=2)
    _nahe(route["planned_arrival"], datetime(2026, 12, 24, 11, 0))

    # Zwei Tage später: die Abfahrt wandert mit.
    await c.put(f"/api/convoys/{marsch.cid}", json={"start_time": "2026-12-25T10:00"})
    wps, _ = await _stand(c, marsch.cid)
    assert wps["Ruhe"]["abfahrt_fest"] == wps["Ruhe"]["planned_departure"] == "2026-12-26T07:00:00"


async def test_zu_kurze_tagesruhe_wird_wieder_empfohlen(marsch):
    async def ruhe_empfohlen():
        _, route = await _stand(marsch.client, marsch.cid)
        return "daily_rest" in [h["kind"] for h in route["fuel_analysis"]["duration_halts"]]

    await marsch.client.put(marsch.ruhe, json={"abfahrt_fest": "2026-12-24T02:00"})
    assert not await ruhe_empfohlen()
    await marsch.client.put(marsch.ruhe, json={"abfahrt_fest": "2026-12-23T22:00"})
    assert await ruhe_empfohlen()


async def test_zurueck_zur_haltezeit(marsch):
    c = marsch.client
    halt = (await c.put(marsch.ruhe, json={"abfahrt_fest": "2026-12-24T07:00"})).json()["hold_duration_min"]
    # Andere Felder und die unveränderte Haltezeit lassen die Abfahrt stehen.
    r = await c.put(marsch.ruhe, json={"notes": "Halle 3", "hold_duration_min": halt})
    assert r.json()["abfahrt_fest"] == "2026-12-24T07:00:00"
    # Ein Client ohne das Feld setzt eine neue Haltezeit.
    r = await c.put(marsch.ruhe, json={"hold_duration_min": 90})
    assert (r.json()["abfahrt_fest"], r.json()["hold_duration_min"]) == (None, 90)
    # Ausdrücklich zurück.
    await c.put(marsch.ruhe, json={"abfahrt_fest": "2026-12-24T07:00"})
    r = await c.put(marsch.ruhe, json={"abfahrt_fest": None, "hold_duration_min": 660})
    assert (r.json()["abfahrt_fest"], r.json()["hold_duration_min"]) == (None, 660)


async def test_neuer_wegpunkt_wartet_auf_die_berechnung(marsch):
    """Noch in keiner Route: keine erfundene Ankunft, die anderen bleiben."""
    vorher, _ = await _stand(marsch.client, marsch.cid)
    await _wegpunkt(marsch.client, marsch.cid, 3, "Neu", order_index=2, abfahrt_fest="2026-12-23T12:00")
    await marsch.client.put(marsch.danach, json={"hold_duration_min": 5})
    wps, _ = await _stand(marsch.client, marsch.cid)
    assert wps["Neu"]["planned_arrival"] is None
    assert wps["Neu"]["abfahrt_fest"] == "2026-12-23T12:00:00"
    assert wps["Danach"]["planned_arrival"] == vorher["Danach"]["planned_arrival"]


async def test_geloeschter_halt_faellt_aus_dem_zeitplan(marsch):
    assert (await marsch.client.delete(marsch.ruhe)).status_code == 204
    wps, _ = await _stand(marsch.client, marsch.cid)
    _nahe(wps["Danach"]["planned_arrival"], datetime(2026, 12, 23, 16, 0))


async def test_routenberechnung_haelt_die_abfahrt(marsch, monkeypatch):
    class _Client:
        def __init__(self, *a, **k): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def post(self, url, json):
            return SimpleNamespace(status_code=200, is_success=True, json=lambda: {"paths": [{
                "distance": ROUTE_M, "time": DAUER_S * 1000, "instructions": [],
                "points": {"type": "LineString", "coordinates": COORDS},
                "details": {"road_class": [[0, len(COORDS) - 1, "primary"]]},
            }]})

    monkeypatch.setattr(routing_svc, "httpx", SimpleNamespace(AsyncClient=_Client))
    app.dependency_overrides[get_token_data] = lambda: SimpleNamespace(user_id="x", is_demo=False)
    await marsch.client.put(marsch.ruhe, json={"abfahrt_fest": "2026-12-24T07:00"})
    r = await marsch.client.post(f"/api/convoys/{marsch.cid}/calculate-route")
    assert r.status_code == 200, r.text
    wps, route = await _stand(marsch.client, marsch.cid)
    assert wps["Ruhe"]["planned_departure"] == "2026-12-24T07:00:00"
    an = datetime.fromisoformat(wps["Ruhe"]["planned_arrival"])
    assert wps["Ruhe"]["hold_duration_min"] == round((datetime(2026, 12, 24, 7) - an).total_seconds() / 60)
    assert route["planned_arrival"] == r.json()["planned_arrival"]


async def test_unsinnige_abfahrt_ist_422(marsch):
    r = await marsch.client.put(marsch.ruhe, json={"abfahrt_fest": "9999-12-24T07:00"})
    assert r.status_code == 422
