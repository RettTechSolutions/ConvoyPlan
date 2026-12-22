"""Fahrtaufzeichnung: erst die Regeln ohne Datenbank (Annahme und Ausdünnung),
dann der Weg durch die App an allen vier Schreibstellen und der Plan zur Fahrt."""
import asyncio
import math
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, update

from app.api.routes import track as track_module
from app.api.routes import tracking as tracking_module
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.waypoint import Waypoint
from app.services import fahrtaufzeichnung as fa
from app.services import geometry as geo_svc
from app.services import routing as routing_svc
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401 — Fixtures
from tests.test_alarm_quittung import FakeSocket
from tests.test_gewichtsgrenzen import COORDS, _Antwort, _graphhopper, _pfad
from tests.test_tracker_geraete import _eingerichtet, _fix, _position, org  # noqa: F401 — Fixture org

JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
T0 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
LAT, LON = 48.0, 11.0
M_PRO_GRAD_LAT = 111_195.0


def nord(m: float) -> float:
    return LAT + m / M_PRO_GRAD_LAT


def ost(m: float) -> float:
    return LON + m / (M_PRO_GRAD_LAT * math.cos(math.radians(LAT)))


# ── annehmen ───────────────────────────────────────────────────────────────

def test_annehmen_schalter_aus():
    assert not fa.annehmen("active", False, None, JETZT, JETZT)


def test_annehmen_planung_nein_laufend_ja():
    assert not fa.annehmen("planning", True, None, JETZT, JETZT)
    assert fa.annehmen("active", True, None, JETZT, JETZT)
    assert fa.annehmen("running", True, None, JETZT, JETZT)


def test_annehmen_nach_abschluss_nur_fixes_davor():
    ende = JETZT - timedelta(hours=2)
    assert fa.annehmen("completed", True, ende, ende - timedelta(minutes=1), JETZT)
    assert not fa.annehmen("completed", True, ende, ende + timedelta(minutes=1), JETZT)


def test_annehmen_nachlauf_24h():
    ende = JETZT - timedelta(hours=25)
    assert not fa.annehmen("completed", True, ende, ende - timedelta(minutes=1), JETZT)


def test_annehmen_abgeschlossen_ohne_zeitpunkt():
    assert not fa.annehmen("completed", True, None, JETZT, JETZT)


# ── noetig ─────────────────────────────────────────────────────────────────

def test_erster_punkt():
    assert fa.noetig(None, None, T0, LAT, LON)


def test_unter_mindestzeit():
    letzter = (T0, LAT, LON)
    assert not fa.noetig(None, letzter, T0 + timedelta(seconds=4), nord(500), LON)


def test_abstand_grenze():
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=30)
    assert not fa.noetig(None, letzter, t, nord(49), LON)
    assert fa.noetig(None, letzter, t, nord(51), LON)


def test_kursaenderung_loest_aus():
    vorletzter = (T0 - timedelta(seconds=30), nord(-100), LON)
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=10)
    # 20 m, ca. 30° Kursänderung: nach Norden, dann nach Nord-Ost
    lat = nord(20 * math.cos(math.radians(30)))
    lon = ost(20 * math.sin(math.radians(30)))
    assert fa.noetig(vorletzter, letzter, t, lat, lon)


def test_enge_kurve_unter_kurs_ab_m_nicht():
    vorletzter = (T0 - timedelta(seconds=30), nord(-100), LON)
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=10)
    assert not fa.noetig(vorletzter, letzter, t, LAT, ost(10))  # 90°, aber nur 10 m


def test_ohne_vorletzten_keine_kursregel():
    letzter = (T0, LAT, LON)
    t = T0 + timedelta(seconds=10)
    assert not fa.noetig(None, letzter, t, nord(20), LON)


def test_stand_nach_300s():
    letzter = (T0, LAT, LON)
    assert not fa.noetig(None, letzter, T0 + timedelta(seconds=299), nord(5), LON)
    assert fa.noetig(None, letzter, T0 + timedelta(seconds=300), nord(5), LON)


def test_verspaetet_nie_ausgeduennt():
    letzter = (T0, LAT, LON)
    assert fa.noetig(None, letzter, T0 - timedelta(seconds=1), LAT, LON)
    assert fa.noetig(None, letzter, T0, LAT, LON)


# ── Durch die App: alle vier Schreibstellen ────────────────────────────────


@pytest.fixture(autouse=True)
def frischer_zustand():
    fa.vergessen()
    yield
    fa.vergessen()


async def _konvoi(convoy_id, **felder) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == convoy_id).values(**felder))
        await db.commit()
    fa.vergessen()


async def _punkte(convoy_id) -> list[FahrtPunkt]:
    async with AsyncSessionLocal() as db:
        return list(
            (
                await db.execute(
                    select(FahrtPunkt).where(FahrtPunkt.convoy_id == convoy_id).order_by(FahrtPunkt.recorded_at)
                )
            ).scalars().all()
        )


async def _plaene(convoy_id) -> list[FahrtPlan]:
    async with AsyncSessionLocal() as db:
        return list(
            (await db.execute(select(FahrtPlan).where(FahrtPlan.convoy_id == convoy_id))).scalars().all()
        )


async def _zurueckdatieren(convoy_id) -> None:
    """Gespeicherte Punkte eine Minute älter machen — sonst fiele der nächste
    Punkt desselben Fahrzeugs unter ``MIN_S`` und würde weggedünnt."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(FahrtPunkt).where(FahrtPunkt.convoy_id == convoy_id)
            .values(recorded_at=FahrtPunkt.recorded_at - timedelta(minutes=1))
        )
        await db.commit()


async def _rest(client, aktion, vehicle_id, lon: float):
    r = await client.post(
        f"/api/convoys/{aktion.convoy_id}/positions",
        json={"vehicle_id": str(vehicle_id), "lat": 48.5, "lon": lon},
        headers=h(aktion.admin),
    )
    assert r.status_code == 200, r.text


async def test_aus_keine_punkte(aktion, client):
    await _konvoi(aktion.convoy_id, status="running")
    await _rest(client, aktion, aktion.spitze, 12.1)
    assert await _punkte(aktion.convoy_id) == []


async def test_an_planning_keine_punkte(aktion, client):
    await _konvoi(aktion.convoy_id, status="planning", fahrt_aufzeichnen=True)
    await _rest(client, aktion, aktion.spitze, 12.1)
    assert await _punkte(aktion.convoy_id) == []


async def test_umschalten_ueber_die_api_wirkt_sofort(aktion, client):
    """Der Zwischenspeicher wird beim Umschalten geleert, nicht erst nach einer Minute."""
    await _konvoi(aktion.convoy_id, status="running")
    await _rest(client, aktion, aktion.spitze, 12.1)  # füllt den Speicher: aus
    r = await client.put(
        f"/api/convoys/{aktion.convoy_id}", json={"fahrt_aufzeichnen": True}, headers=h(aktion.admin)
    )
    assert r.status_code == 200, r.text
    await _rest(client, aktion, aktion.spitze, 12.2)
    assert len(await _punkte(aktion.convoy_id)) == 1


async def test_an_running_fahrer_link_rest_ws(aktion, client):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    # REST
    await _rest(client, aktion, aktion.spitze, 12.1)
    # WebSocket der angemeldeten Ansicht
    await tracking_module.tracking_ws(
        str(aktion.convoy_id),
        FakeSocket([{"vehicle_id": str(aktion.schluss), "lat": 48.5, "lon": 12.3}]),
        token=aktion.admin,
        client=None,
    )
    # Fahrer-Link: dasselbe Fahrzeug wie über REST, weit weg und eine Minute später
    await _zurueckdatieren(aktion.convoy_id)
    slug = f"f{uuid.uuid4().hex[:7]}"
    async with AsyncSessionLocal() as db:
        db.add(ConvoyShareLink(convoy_id=aktion.convoy_id, slug=slug, scope="driver", created_by_id=aktion.users[0]))
        await db.commit()
    try:
        await track_module.track_ws(
            slug,
            FakeSocket([{"vehicle_id": str(aktion.spitze), "lat": 48.5, "lon": 12.5}]),
            token=None,
            client=None,
        )
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.convoy_id == aktion.convoy_id))
            await db.commit()
    punkte = await _punkte(aktion.convoy_id)
    assert sorted((p.vehicle_id, p.lon, p.quelle) for p in punkte) == sorted([
        (aktion.spitze, 12.1, None),
        (aktion.schluss, 12.3, None),
        (aktion.spitze, 12.5, None),
    ])
    assert {p.fahrzeug_name for p in punkte} == {"LKW 1", "LKW 12"}


async def test_an_running_tracker(client, org):
    await _konvoi(org.konvoi, fahrt_aufzeichnen=True)
    _, kopf = await _eingerichtet(client, org)
    fix = _fix(20, 11.10)
    r = await client.post("/api/geraete/positionen", json={"fixes": [fix]}, headers=kopf)
    assert r.status_code == 200, r.text
    [punkt] = await _punkte(org.konvoi)
    assert punkt.quelle == "tracker"
    assert punkt.recorded_at == datetime.strptime(fix["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert punkt.fahrzeug_name == "HLF 20" and punkt.vehicle_id == org.hlf
    # Der zweite Konvoi des Fahrzeugs ist in Planung: dort nichts.
    assert await _punkte(org.zweiter) == []


async def _route_anlegen(aktion) -> None:
    async with AsyncSessionLocal() as db:
        db.add(Route(
            convoy_id=aktion.convoy_id,
            geometry="SRID=4326;LINESTRING(12.0 48.5, 12.5 48.5, 13.0 48.6)",
            distance_m=80_000, duration_s=3600,
        ))
        db.add_all([
            Waypoint(convoy_id=aktion.convoy_id, name="Start", type="waypoint",
                     location=geo_svc.point_to_wkt(48.5, 12.0), order_index=0),
            Waypoint(convoy_id=aktion.convoy_id, name="Ziel", type="stop",
                     location=geo_svc.point_to_wkt(48.6, 13.0), order_index=1),
        ])
        await db.commit()


async def _wegpunkte_loeschen(aktion) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Waypoint).where(Waypoint.convoy_id == aktion.convoy_id))
        await db.commit()


async def test_erster_punkt_friert_plan_ein(aktion, client):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    await _route_anlegen(aktion)
    try:
        await _rest(client, aktion, aktion.spitze, 12.1)
        [punkt] = await _punkte(aktion.convoy_id)
        [plan] = await _plaene(aktion.convoy_id)
        assert plan.gueltig_ab == punkt.recorded_at
        assert plan.geojson["type"] == "LineString"
        assert plan.geojson["coordinates"][0] == [12.0, 48.5]
        assert (plan.distance_m, plan.duration_s) == (80_000, 3600)
        assert [(w["name"], w["type"], w["lat"], w["lon"], w["order_index"]) for w in plan.wegpunkte] == [
            ("Start", "waypoint", 48.5, 12.0, 0),
            ("Ziel", "stop", 48.6, 13.0, 1),
        ]
        # Weitere Punkte, auch eines anderen Fahrzeugs: kein zweiter Plan.
        await _rest(client, aktion, aktion.schluss, 12.4)
        await _zurueckdatieren(aktion.convoy_id)
        await _rest(client, aktion, aktion.spitze, 12.9)
        assert len(await _punkte(aktion.convoy_id)) == 3
        assert len(await _plaene(aktion.convoy_id)) == 1
    finally:
        await _wegpunkte_loeschen(aktion)


async def test_ohne_route_kein_plan(aktion, client):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    await _rest(client, aktion, aktion.spitze, 12.1)
    assert len(await _punkte(aktion.convoy_id)) == 1
    assert await _plaene(aktion.convoy_id) == []


async def _abschliessen_vor(org, stunden: float) -> datetime:
    abgeschlossen = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=stunden)
    await _konvoi(org.konvoi, status="completed", fahrt_aufzeichnen=True, abgeschlossen_at=abgeschlossen)
    return abgeschlossen


async def test_spaetes_tracker_buendel_nach_abschluss(client, org):
    """Status ``completed`` seit einer Stunde, das Bündel trägt Fixes von davor:
    sie landen in der Aufzeichnung — und nur dort."""
    _, kopf = await _eingerichtet(client, org)
    abgeschlossen = await _abschliessen_vor(org, 1)
    davor = [_fix(3600 + 600 - i * 60, 11.0 + i * 0.01) for i in range(3)]  # 10, 9, 8 min vor Abschluss
    danach = _fix(1800, 11.5)  # nach dem Abschluss: gehört nicht mehr zur Fahrt
    r = await client.post("/api/geraete/positionen", json={"fixes": [*davor, danach]}, headers=kopf)
    assert r.status_code == 200, r.text
    assert r.json()["modus"] == "schweigen"
    punkte = await _punkte(org.konvoi)
    erwartet = [datetime.strptime(f["t"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) for f in davor]
    assert [p.recorded_at for p in punkte] == erwartet
    assert all(p.recorded_at < abgeschlossen and p.quelle == "tracker" for p in punkte)
    # Keine Live-Position, kein Status: der Konvoi ist abgeschlossen.
    assert await _position(org.konvoi, org.hlf) is None
    async with AsyncSessionLocal() as db:
        assert (await db.get(ConvoyVehicle, (org.konvoi, org.hlf))).vehicle_status == "planned"


async def test_spaetes_buendel_nicht_bei_uebersteuertem_tracker(client, org):
    _, kopf = await _eingerichtet(client, org)
    await _abschliessen_vor(org, 1)
    async with AsyncSessionLocal() as db:
        await db.execute(
            update(ConvoyVehicle)
            .where(ConvoyVehicle.convoy_id == org.konvoi, ConvoyVehicle.vehicle_id == org.hlf)
            .values(tracker_uebersteuert_at=datetime.now(timezone.utc))
        )
        await db.commit()
    r = await client.post("/api/geraete/positionen", json={"fixes": [_fix(4200)]}, headers=kopf)
    assert r.status_code == 200, r.text
    assert await _punkte(org.konvoi) == []


async def test_spaetes_buendel_ohne_schalter_nichts(client, org):
    _, kopf = await _eingerichtet(client, org)
    await _abschliessen_vor(org, 1)
    await _konvoi(org.konvoi, fahrt_aufzeichnen=False)
    r = await client.post("/api/geraete/positionen", json={"fixes": [_fix(4200)]}, headers=kopf)
    assert r.status_code == 200, r.text
    assert await _punkte(org.konvoi) == []


async def test_spaetes_buendel_gesperrte_organisation_nichts(client, org):
    """Tracker-Modul entzogen: das Gerät schweigt, und es wird nichts geschrieben —
    auch nicht in die Fahrtaufzeichnung."""
    from app.services import org_module

    _, kopf = await _eingerichtet(client, org)
    await _abschliessen_vor(org, 1)
    async with AsyncSessionLocal() as db:
        await org_module.setzen(db, org.org_id, {org_module.TRACKER: False})
        await db.commit()
    r = await client.post("/api/geraete/positionen", json={"fixes": [_fix(4200)]}, headers=kopf)
    assert r.status_code == 200, r.text
    assert await _punkte(org.konvoi) == []


async def test_spaetes_buendel_nach_25_stunden_nichts(client, org, monkeypatch):
    """Abschluss vor 25 h: nichts mehr. Die Plausibilität verwürfe Fixes über 24 h
    ohnehin; sie wird hier geweitet, damit die Frist der Aufzeichnung selbst greift."""
    from app.services import ortungsgeraet

    monkeypatch.setattr(ortungsgeraet, "VERGANGENHEIT_MAX", timedelta(hours=48))
    _, kopf = await _eingerichtet(client, org)
    await _abschliessen_vor(org, 25)
    r = await client.post("/api/geraete/positionen", json={"fixes": [_fix(26 * 3600)]}, headers=kopf)
    assert r.status_code == 200, r.text
    assert r.json()["angenommen"] == 0
    assert await _punkte(org.konvoi) == []


async def test_erste_plaene_gleichzeitig_nur_einer(aktion):
    """Zwei Fahrzeuge, erster Punkt in zwei Transaktionen zugleich: ein Plan."""
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    await _route_anlegen(aktion)
    try:
        async def erster(vehicle_id, lon):
            async with AsyncSessionLocal() as db:
                await fa.aufzeichnen(db, aktion.convoy_id, vehicle_id, 48.5, lon)
                await asyncio.sleep(0.2)  # Transaktion offen halten
                await db.commit()

        await asyncio.gather(erster(aktion.spitze, 12.1), erster(aktion.schluss, 12.4))
        assert len(await _punkte(aktion.convoy_id)) == 2
        assert len(await _plaene(aktion.convoy_id)) == 1
    finally:
        await _wegpunkte_loeschen(aktion)


async def test_verspaetete_fixes_nicht_weggeduennt(client, org):
    await _konvoi(org.konvoi, fahrt_aufzeichnen=True)
    # Telefon zuerst (Serverzeit T), solange noch kein Tracker sendet.
    r = await client.post(
        f"/api/convoys/{org.konvoi}/positions",
        json={"vehicle_id": str(org.hlf), "lat": 47.8, "lon": 11.0},
        headers=h(org.fahrer),
    )
    assert r.status_code == 200, r.text
    # Dann das Bündel aus dem Funkloch: T−4 min … T−1 min, alle 10 s, kaum bewegt.
    _, kopf = await _eingerichtet(client, org)
    fixes = [_fix(240 - i * 10, 11.0 + i * 0.0001) for i in range(19)]
    r = await client.post("/api/geraete/positionen", json={"fixes": fixes}, headers=kopf)
    assert r.status_code == 200, r.text
    assert r.json()["angenommen"] == 19
    punkte = await _punkte(org.konvoi)
    assert len([p for p in punkte if p.quelle == "tracker"]) == 19
    assert len([p for p in punkte if p.quelle is None]) == 1


async def test_wiederholtes_buendel_nicht_doppelt(client, org):
    """Ging die Antwort verloren, schickt der Tracker dasselbe Bündel noch einmal.
    Die Fix-Zeiten sind nicht neuer als die gespeicherten — ``noetig`` lässt sie
    durch, der eindeutige Index hält sie draußen."""
    await _konvoi(org.konvoi, fahrt_aufzeichnen=True)
    _, kopf = await _eingerichtet(client, org)
    fixes = [_fix(300 - i * 60, 11.0 + i * 0.01) for i in range(5)]
    for _ in range(2):
        r = await client.post("/api/geraete/positionen", json={"fixes": fixes}, headers=kopf)
        assert r.status_code == 200, r.text
    punkte = await _punkte(org.konvoi)
    assert len(punkte) == 5
    assert len({p.recorded_at for p in punkte}) == 5


async def test_ausgeschaltet_kostet_keine_abfrage_je_position(aktion, monkeypatch):
    """Ein Konvoi ohne Aufzeichnung: nach dem ersten Blick nur noch der Zwischenspeicher."""
    await _konvoi(aktion.convoy_id, status="running")
    async with AsyncSessionLocal() as db:
        assert not await fa.aufzeichnen(db, aktion.convoy_id, aktion.spitze, 48.5, 12.1)
        aufrufe = []
        echt = db.execute

        async def zaehlen(*a, **k):
            aufrufe.append(a)
            return await echt(*a, **k)

        monkeypatch.setattr(db, "execute", zaehlen)
        for i in range(5):
            assert not await fa.aufzeichnen(db, aktion.convoy_id, aktion.spitze, 48.5, 12.1 + i)
    assert aufrufe == []


# ── Umplanung im Marsch ───────────────────────────────────────────────────


async def _berechnen(client, aktion, monkeypatch) -> dict:
    """Route über den echten Endpunkt berechnen, GraphHopper gestellt."""
    from geoalchemy2.shape import from_shape
    from shapely.geometry import Point

    async with AsyncSessionLocal() as db:
        await db.execute(
            update(Convoy).where(Convoy.id == aktion.convoy_id).values(
                start_point=from_shape(Point(*COORDS[0]), srid=4326),
                end_point=from_shape(Point(*COORDS[-1]), srid=4326),
            )
        )
        await db.commit()
    monkeypatch.setattr(routing_svc, "httpx", _graphhopper([_Antwort(200, _pfad({}))], []))
    r = await client.post(f"/api/convoys/{aktion.convoy_id}/calculate-route", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()


async def _route_aufraeumen(aktion) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Route).where(Route.convoy_id == aktion.convoy_id))
        await db.commit()


async def test_neuberechnung_waehrend_fahrt_neue_fassung(aktion, client, monkeypatch):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    await _route_anlegen(aktion)
    try:
        await _rest(client, aktion, aktion.spitze, 12.1)
        assert len(await _plaene(aktion.convoy_id)) == 1
        vorher = datetime.now(timezone.utc)
        await _berechnen(client, aktion, monkeypatch)
        plaene = sorted(await _plaene(aktion.convoy_id), key=lambda p: p.gueltig_ab)
        assert len(plaene) == 2
        assert abs((plaene[1].gueltig_ab - vorher).total_seconds()) < 30
        assert plaene[1].gueltig_ab > plaene[0].gueltig_ab
    finally:
        await _wegpunkte_loeschen(aktion)
        await _route_aufraeumen(aktion)


async def test_neuberechnung_nach_abschluss_keine_fassung(aktion, client, monkeypatch):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    await _route_anlegen(aktion)
    try:
        await _rest(client, aktion, aktion.spitze, 12.1)
        await _konvoi(aktion.convoy_id, status="completed", abgeschlossen_at=datetime.now(timezone.utc))
        await _berechnen(client, aktion, monkeypatch)
        assert len(await _plaene(aktion.convoy_id)) == 1
    finally:
        await _wegpunkte_loeschen(aktion)
        await _route_aufraeumen(aktion)


async def test_neuberechnung_vor_erstem_punkt_keine_fassung(aktion, client, monkeypatch):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    try:
        await _berechnen(client, aktion, monkeypatch)
        assert await _plaene(aktion.convoy_id) == []
    finally:
        await _route_aufraeumen(aktion)


async def test_neuberechnung_mit_schalter_aus_keine_fassung(aktion, client, monkeypatch):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=False)
    await _route_anlegen(aktion)
    try:
        await _berechnen(client, aktion, monkeypatch)
        assert await _plaene(aktion.convoy_id) == []
    finally:
        await _wegpunkte_loeschen(aktion)
        await _route_aufraeumen(aktion)


async def test_neuberechnung_nach_erstem_punkt_ohne_route_legt_ersten_plan_an(aktion, client, monkeypatch):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    try:
        await _rest(client, aktion, aktion.spitze, 12.1)
        assert len(await _punkte(aktion.convoy_id)) == 1
        assert await _plaene(aktion.convoy_id) == []
        await _berechnen(client, aktion, monkeypatch)
        [plan] = await _plaene(aktion.convoy_id)
        assert plan.geojson["type"] == "LineString"
    finally:
        await _route_aufraeumen(aktion)


async def test_fehler_in_der_plan_fassung_laesst_berechnung_nicht_scheitern(aktion, client, monkeypatch):
    await _konvoi(aktion.convoy_id, status="running", fahrt_aufzeichnen=True)
    await _route_anlegen(aktion)

    async def kaputt(db, convoy_id, gueltig_ab):
        raise RuntimeError("kaputt")

    try:
        await _rest(client, aktion, aktion.spitze, 12.1)
        monkeypatch.setattr(fa, "plan_einfrieren", kaputt)
        antwort = await _berechnen(client, aktion, monkeypatch)
        assert antwort["distance_m"] > 0 and antwort["routing_params"] is not None
        assert "fuel_analysis" in antwort and antwort["geojson"]
        assert len(await _plaene(aktion.convoy_id)) == 1
    finally:
        await _wegpunkte_loeschen(aktion)
        await _route_aufraeumen(aktion)
