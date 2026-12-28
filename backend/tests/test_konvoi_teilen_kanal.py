"""Geteilter Konvoi am Live-Kanal: Meldungen folgen dem Fahrzeug in seine Gruppe.

Der Fahrer-Link, die offene Tracking-Ansicht und das Lesezeichen der Führung nennen nach
dem Teilen weiter den Stamm. Geschrieben und verteilt wird trotzdem dort, wo das Fahrzeug
heute steht — auch wenn die Meldung mitten in das Teilen fällt.
"""
import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import delete, event, select, update

from app.api.routes import track as track_module
from app.api.routes import tracking as tracking_module
from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.ortungsgeraet import Ortungsgeraet
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.vehicle_position import VehiclePosition
from app.services import belegung as belegung_modul
from app.services import alarm_quittung, gruppen, konvoi_teilen
from app.services import positionsquelle as pq
from app.services.belegung import Belegungen
from app.services.tracking import tracking_manager
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import _setzen, _verschieben, _zeilen, stamm  # noqa: F401
from tests.test_konvoi_teilen import _gruppe as _teilen
from tests.test_track_ws_ack import FakeSocket
from tests.test_tracker_geraete import _einloesen, _fix, ohne_lizenz  # noqa: F401
from tests.test_ueberfahrt import COORDS, _faehre

APP = "geraet-app-01"
FUEHRUNG = "geraet-elw-01"


@pytest.fixture
def raeume(monkeypatch):
    """Was in welchen Raum ginge, in der Reihenfolge des Sendens."""
    gesendet: list[tuple[uuid.UUID, dict]] = []

    async def _senden(convoy_id, payload):
        gesendet.append((uuid.UUID(convoy_id), payload))

    monkeypatch.setattr(tracking_manager, "broadcast", _senden)
    monkeypatch.setattr(tracking_manager, "broadcast_neu", _senden)
    return gesendet


@pytest.fixture
async def verband(stamm, monkeypatch):  # noqa: F811
    """Der Stamm mit Fahrer- und Lese-Link; Belegung und Quellen frisch."""
    monkeypatch.setattr(belegung_modul, "belegungen", Belegungen())
    monkeypatch.setattr(pq, "positionsquellen", pq.Positionsquellen(stamm=gruppen.stamm))
    monkeypatch.setattr(tracking_manager, "_cleared", {})
    monkeypatch.setattr(tracking_manager, "_acks", {})
    a = stamm
    async with AsyncSessionLocal() as db:
        await db.execute(delete(VehiclePosition).where(VehiclePosition.convoy_id == a.convoy_id))
        for scope in ("driver", "track"):
            slug = f"g{uuid.uuid4().hex[:7]}"
            db.add(ConvoyShareLink(convoy_id=a.convoy_id, slug=slug, scope=scope, created_by_id=a.users[0]))
            setattr(a, scope, slug)
        await db.commit()
    yield a
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.convoy_id == a.convoy_id))
        await db.execute(delete(Ortungsgeraet).where(Ortungsgeraet.organization_id == a.org_id))
        await db.commit()


@pytest.fixture
async def geteilt(client, verband, raeume):  # noqa: F811
    verband.gruppe = await _teilen(client, verband, verband.schluss)
    raeume.clear()
    return verband


async def _link(slug, *frames, client=APP) -> FakeSocket:
    ws = FakeSocket(list(frames))
    await track_module.track_ws(slug, ws, token=None, client=client)
    return ws


async def _ansicht(a, *frames, client=APP) -> FakeSocket:
    ws = FakeSocket(list(frames))
    await tracking_module.tracking_ws(str(a.convoy_id), ws, token=a.fahrer, client=client)
    return ws


def _pos(fahrzeug, lon=11.9) -> dict:
    return {"vehicle_id": str(fahrzeug), "lat": 48.1, "lon": lon}


def _meldung(art, fahrzeug, client_id="c1") -> dict:
    felder = {
        "status": {"vehicle_status": "breakdown", "status_level": "total"},
        "staerke": {"fuehrer": 0, "unterfuehrer": 1, "mannschaften": 5},
        "betriebsstoff": {"fuellstand": 70},
    }[art]
    return {"type": art, "vehicle_id": str(fahrzeug), "client_id": client_id, **felder}


async def _cv(konvoi, fahrzeug) -> ConvoyVehicle | None:
    async with AsyncSessionLocal() as db:
        return await db.get(ConvoyVehicle, (konvoi, fahrzeug))


GEMELDET = {
    "status": ("vehicle_status", "breakdown"),
    "staerke": ("staerke_ist_mannschaften", 5),
    "betriebsstoff": ("betriebsstoff_fuellstand", 70),
}


async def _senden(weg, client, a, fahrzeug, lon=11.9):  # noqa: F811
    if weg == "link":
        await _link(a.driver, _pos(fahrzeug, lon))
    elif weg == "ansicht":
        await _ansicht(a, _pos(fahrzeug, lon))
    else:
        r = await client.post(f"/api/convoys/{a.convoy_id}/positions", json=_pos(fahrzeug, lon), headers=h(a.fahrer))
        assert r.status_code == 200, r.text


async def _tracker(client, a, fahrzeug) -> dict:  # noqa: F811
    r = await client.post("/api/org/geraete", json={"name": "T", "vehicle_id": str(fahrzeug)}, headers=h(a.admin))
    assert r.status_code == 201, r.text
    return h((await _einloesen(client, r.json()["code"]))["token"])


async def _buendel(client, kopf, lon=11.9):  # noqa: F811
    r = await client.post("/api/geraete/positionen", json={"fixes": [_fix(2, lon)]}, headers=kopf)
    assert r.status_code == 200, r.text
    return r.json()


# ── Position ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("weg", ["link", "ansicht", "rest"])
async def test_position_ueber_alten_link_landet_in_der_gruppe(client, geteilt, raeume, weg):  # noqa: F811
    await _senden(weg, client, geteilt, geteilt.schluss)
    (pos,) = await _zeilen(VehiclePosition, geteilt.gruppe)
    assert (pos.vehicle_id, pos.lon) == (geteilt.schluss, 11.9)
    assert await _zeilen(VehiclePosition, geteilt.convoy_id) == []
    assert [k for k, _ in raeume] == [geteilt.gruppe]
    # Die übrigen bleiben, wo sie sind.
    await _senden(weg, client, geteilt, geteilt.spitze)
    assert [p.vehicle_id for p in await _zeilen(VehiclePosition, geteilt.convoy_id)] == [geteilt.spitze]
    assert {k for k, _ in raeume[1:]} == {geteilt.convoy_id}


async def test_tracker_buendel_landet_in_der_gruppe(client, geteilt, raeume):  # noqa: F811
    antwort = await _buendel(client, await _tracker(client, geteilt, geteilt.schluss))
    assert (antwort["modus"], antwort["angenommen"]) == ("senden", 1)
    assert len(await _zeilen(VehiclePosition, geteilt.gruppe)) == 1
    assert await _zeilen(VehiclePosition, geteilt.convoy_id) == []
    assert [k for k, _ in raeume] == [geteilt.gruppe]


async def test_nach_dem_zurueckschieben_wieder_im_stamm(client, geteilt, raeume):  # noqa: F811
    r = await _verschieben(client, geteilt, geteilt.gruppe, geteilt.schluss, geteilt.convoy_id)
    assert r.status_code == 200, r.text
    await _link(geteilt.driver, _pos(geteilt.schluss))
    assert await _zeilen(VehiclePosition, geteilt.gruppe) == []
    assert len(await _zeilen(VehiclePosition, geteilt.convoy_id)) == 1


async def test_client_ohne_kennung_sendet_weiter(client, geteilt, raeume):  # noqa: F811
    ws = await _link(geteilt.driver, _pos(geteilt.schluss), _meldung("status", geteilt.schluss, None), client=None)
    assert len(await _zeilen(VehiclePosition, geteilt.gruppe)) == 1
    assert (await _cv(geteilt.gruppe, geteilt.schluss)).vehicle_status == "breakdown"
    assert ws.sent == []


async def test_lese_link_sendet_weiter_nicht(client, geteilt, raeume):  # noqa: F811
    ws = await _link(geteilt.track, _pos(geteilt.schluss), _meldung("status", geteilt.schluss))
    assert ws.acks()[0]["reason"] == "read-only"
    assert raeume == [] and await _zeilen(VehiclePosition, geteilt.gruppe) == []


async def test_tracker_hat_auch_ueber_den_alten_link_vorrang(client, geteilt, raeume):  # noqa: F811
    await _buendel(client, await _tracker(client, geteilt, geteilt.schluss), lon=11.5)
    for weg in ("link", "ansicht", "rest"):
        await _senden(weg, client, geteilt, geteilt.schluss)
    (pos,) = await _zeilen(VehiclePosition, geteilt.gruppe)
    assert (pos.lon, pos.quelle) == (11.5, "tracker")


async def test_vorrang_des_trackers_ueberlebt_das_teilen(client, verband, raeume):  # noqa: F811
    """Sonst schriebe das Telefon bis zum nächsten Bündel dazwischen und die Karte spränge."""
    await _buendel(client, await _tracker(client, verband, verband.schluss), lon=11.5)
    gruppe = await _teilen(client, verband, verband.schluss)
    await _link(verband.driver, _pos(verband.schluss))
    assert [p.lon for p in await _zeilen(VehiclePosition, gruppe)] == [11.5]


# ── Meldungen ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("weg", ["link", "rest", "tracker"])
@pytest.mark.parametrize("art", ["status", "staerke", "betriebsstoff"])
async def test_meldung_landet_in_der_gruppe(client, geteilt, raeume, art, weg):  # noqa: F811
    a, frame = geteilt, _meldung(art, geteilt.schluss)
    if weg == "link":
        assert (await _link(a.driver, frame)).acks()[0]["result"] == "ok"
    elif weg == "rest":
        koerper = {k: v for k, v in frame.items() if k not in ("type", "vehicle_id", "client_id")}
        r = await client.patch(f"/api/convoys/{a.convoy_id}/vehicles/{a.schluss}/{art}", json=koerper,
                               headers=h(a.fahrer))
        assert r.status_code == 200, r.text
    else:
        kopf = await _tracker(client, a, a.schluss)
        r = await client.post("/api/geraete/meldungen", headers=kopf,
                              json={"meldungen": [{"client_id": "c1", "frame": frame}]})
        assert [e["ergebnis"] for e in r.json()["ergebnisse"]] == ["ok"], r.text
    feld, wert = GEMELDET[art]
    assert getattr(await _cv(a.gruppe, a.schluss), feld) == wert
    # Je Meldung einmal, beim Ausfall dazu genau ein Alarm — alles im Raum der Gruppe.
    assert [m["type"] for _, m in raeume] == [f"{art}_update"] + ["alert"] * (art == "status")
    assert {k for k, _ in raeume} == {a.gruppe}


async def test_dieselbe_meldung_ueber_link_und_tracker_alarmiert_einmal(client, geteilt, raeume):  # noqa: F811
    """Die App wiederholt über den Tracker, was am alten Link ohne Quittung blieb."""
    frame = _meldung("status", geteilt.schluss)
    await _link(geteilt.driver, frame)
    r = await client.post("/api/geraete/meldungen", headers=await _tracker(client, geteilt, geteilt.schluss),
                          json={"meldungen": [{"client_id": "c1", "frame": frame}]})
    assert [e["ergebnis"] for e in r.json()["ergebnisse"]] == ["ok"], r.text
    assert [m["type"] for _, m in raeume].count("alert") == 1


async def test_fahrzeug_eines_anderen_unterkonvois_bleibt_unerreichbar(client, geteilt, raeume):  # noqa: F811
    r = await client.post(f"/api/convoys/{geteilt.convoy_id}/sub-convoys", json={"name": "Unter"},
                          headers=h(geteilt.planer))
    unter = uuid.UUID(r.json()["id"])
    await _setzen(ConvoyVehicle, ConvoyVehicle.vehicle_id == geteilt.dritter, convoy_id=unter)

    ws = await _link(geteilt.driver, _pos(geteilt.dritter), _meldung("status", geteilt.dritter))
    assert [a["reason"] for a in ws.acks()] == ["vehicle-not-in-convoy"]
    await _ansicht(geteilt, _pos(geteilt.dritter))
    basis = f"/api/convoys/{geteilt.convoy_id}"
    r = await client.post(f"{basis}/positions", json=_pos(geteilt.dritter), headers=h(geteilt.fahrer))
    assert r.status_code == 404
    r = await client.patch(f"{basis}/vehicles/{geteilt.dritter}/staerke", json={}, headers=h(geteilt.fahrer))
    assert r.status_code == 404
    assert raeume == [] and await _zeilen(VehiclePosition, unter) == []
    assert (await _cv(unter, geteilt.dritter)).vehicle_status != "breakdown"


async def test_recht_am_zielkonvoi_entscheidet(client, geteilt, raeume):  # noqa: F811
    """Geprüft wird der Konvoi, in den geschrieben wird, nicht der in der Adresse."""
    await _setzen(Convoy, Convoy.id == geteilt.gruppe, organization_id=None)
    basis, kopf = f"/api/convoys/{geteilt.convoy_id}", h(geteilt.fahrer)
    fahrzeug = f"{basis}/vehicles/{geteilt.schluss}"
    try:
        for r in (
            await client.post(f"{basis}/positions", json=_pos(geteilt.schluss), headers=kopf),
            await client.patch(f"{fahrzeug}/status", json={"vehicle_status": "arrived"}, headers=kopf),
            await client.delete(f"{fahrzeug}/position", headers=kopf),
        ):
            assert r.status_code == 403
        ws = await _ansicht(geteilt, _pos(geteilt.schluss))
        assert ws.closed == 4403
        assert raeume == [] and await _zeilen(VehiclePosition, geteilt.gruppe) == []
    finally:
        await _setzen(Convoy, Convoy.id == geteilt.gruppe, organization_id=geteilt.org_id)


# ── Mitten im Teilen ──────────────────────────────────────────────────────


@pytest.mark.parametrize("weg", ["link", "ansicht", "rest", "tracker"])
async def test_position_waehrend_des_teilens(client, verband, raeume, weg):  # noqa: F811
    a = verband
    kopf = await _tracker(client, a, a.schluss) if weg == "tracker" else None
    async with AsyncSessionLocal() as db:
        ergebnis = await konvoi_teilen.teilen(
            db, a.convoy_id, name="Ost", ziel=(48.5, 13.0), vehicle_ids=[a.schluss], wegpunkt_ids=[],
        )
        sendet = asyncio.create_task(
            _buendel(client, kopf) if kopf else _senden(weg, client, a, a.schluss)
        )
        await asyncio.sleep(0.4)
        assert not sendet.done()
        await db.commit()
    await asyncio.wait_for(sendet, 5)
    async with AsyncSessionLocal() as db:
        zeilen = (await db.execute(
            select(VehiclePosition).where(VehiclePosition.vehicle_id == a.schluss)
        )).scalars().all()
    assert [(z.convoy_id, z.lon) for z in zeilen] == [(ergebnis.konvoi_id, 11.9)]
    assert {k for k, _ in raeume} == {ergebnis.konvoi_id}


async def test_tracker_in_zwei_konvois_waehrend_des_teilens(client, verband, raeume):  # noqa: F811
    """Der zweite Konvoi ist gefunden, der geteilte fehlte dann unbemerkt."""
    a = verband
    kopf = await _tracker(client, a, a.schluss)
    async with AsyncSessionLocal() as db:
        zweiter = Convoy(name="Zweiter", owner_id=a.users[0], organization_id=a.org_id, status="running")
        db.add(zweiter)
        await db.flush()
        db.add(ConvoyVehicle(convoy_id=zweiter.id, vehicle_id=a.schluss, position=0))
        await db.commit()
    try:
        async with AsyncSessionLocal() as db:
            ergebnis = await konvoi_teilen.teilen(
                db, a.convoy_id, name="Ost", ziel=(48.5, 13.0), vehicle_ids=[a.schluss], wegpunkt_ids=[],
            )
            sendet = asyncio.create_task(_buendel(client, kopf))
            await asyncio.sleep(0.4)
            await db.commit()
        await asyncio.wait_for(sendet, 5)
        assert {k for k, _ in raeume} == {ergebnis.konvoi_id, zweiter.id}
    finally:
        await _setzen(Convoy, Convoy.id == zweiter.id, parent_convoy_id=a.convoy_id)  # räumt die Fixture ab


@pytest.mark.parametrize("weg", ["link", "tracker"])
async def test_teilen_wartet_auf_die_laufende_position(client, verband, raeume, weg, monkeypatch):  # noqa: F811
    """Die Meldung hält ihr Fahrzeug, bevor sie die Position schreibt. Andersherum hielte sie
    die Position und wartete auf das Teilen, das auf die Position wartet."""
    a = verband
    kopf = await _tracker(client, a, a.schluss) if weg == "tracker" else None
    mitten, weiter = asyncio.Event(), asyncio.Event()

    async def bremse(*_, **__):
        mitten.set()
        await weiter.wait()
        return False

    monkeypatch.setattr("app.services.positionsverlauf.aufzeichnen", bremse)
    sendet = asyncio.create_task(_buendel(client, kopf) if kopf else _senden(weg, client, a, a.schluss))
    try:
        await asyncio.wait_for(mitten.wait(), 5)
        teilt = asyncio.create_task(_teilen(client, a, a.schluss))
        await asyncio.sleep(0.4)
        assert not teilt.done()
    finally:
        weiter.set()  # sonst hält ein Fehlschlag die Sperre bis ins Aufräumen
    await asyncio.wait_for(sendet, 5)
    gruppe = await asyncio.wait_for(teilt, 5)
    assert [p.lon for p in await _zeilen(VehiclePosition, gruppe)] == [11.9]
    assert await _zeilen(VehiclePosition, a.convoy_id) == []


# ── Quittung und Führung ──────────────────────────────────────────────────


async def _ausfall(a) -> str:
    ws = await _link(a.driver, _meldung("status", a.schluss))
    return ws.acks()[0]["ts"]


@pytest.mark.parametrize("weg", ["link", "ansicht"])
async def test_alarm_quittieren_in_der_gruppe(client, geteilt, raeume, weg):  # noqa: F811
    ts = await _ausfall(geteilt)
    raeume.clear()
    frame = {"type": "alarm_quittieren", "vehicle_id": str(geteilt.schluss), "alarm_ts": ts, "client_id": "q"}
    ws = await (_link(geteilt.driver, frame, client=FUEHRUNG) if weg == "link"
                else _ansicht(geteilt, frame, client=FUEHRUNG))
    assert ws.acks()[0]["result"] == "ok"
    assert (await _cv(geteilt.gruppe, geteilt.schluss)).alarm_quittiert_at is not None
    assert [(k, m["type"]) for k, m in raeume] == [(geteilt.gruppe, "alarm_quittiert")]


async def test_die_erste_quittung_zaehlt_auch_gleichzeitig(client, geteilt, raeume):  # noqa: F811
    ts = await _ausfall(geteilt)
    raeume.clear()
    async with AsyncSessionLocal() as db:
        # Die Quittung eines anderen Geräts, noch nicht festgeschrieben.
        await db.execute(update(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == geteilt.schluss).values(
            alarm_quittiert_at=datetime.now(timezone.utc), alarm_quittiert_von="Erste",
        ))
        zweite = asyncio.create_task(alarm_quittung.quittieren(
            geteilt.convoy_id, {"vehicle_id": str(geteilt.schluss), "alarm_ts": ts}, "Zweite",
        ))
        await asyncio.sleep(0.3)
        assert not zweite.done()
        await db.commit()
    assert (await zweite)["applied"]["quittiert_von"] == "Erste"
    assert raeume == []


async def test_gps_zuruecksetzen_wirkt_in_der_gruppe(client, geteilt, raeume):  # noqa: F811
    kopf = await _tracker(client, geteilt, geteilt.schluss)
    await _buendel(client, kopf)
    raeume.clear()
    url = f"/api/convoys/{geteilt.convoy_id}/vehicles/{geteilt.schluss}/position"
    assert (await client.delete(url, headers=h(geteilt.fahrer))).status_code == 200
    assert [(k, m["type"]) for k, m in raeume] == [(geteilt.gruppe, "position_cleared")]
    # Was noch unterwegs war, legt die Position nicht wieder an — egal, über welchen Konvoi es kommt.
    await _buendel(client, kopf)
    for weg in ("ansicht", "rest"):
        await _senden(weg, client, geteilt, geteilt.schluss)
    assert await _zeilen(VehiclePosition, geteilt.gruppe) == []


async def test_gps_zuruecksetzen_nach_dem_ausplanen(client, geteilt, raeume):  # noqa: F811
    """Wer aus dem Konvoi genommen wurde, lässt seine Position liegen; weg soll sie trotzdem."""
    await _senden("rest", client, geteilt, geteilt.spitze)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == geteilt.spitze))
        await db.commit()
    url = f"/api/convoys/{geteilt.convoy_id}/vehicles/{geteilt.spitze}/position"
    assert (await client.delete(url, headers=h(geteilt.fahrer))).status_code == 200
    assert await _zeilen(VehiclePosition, geteilt.convoy_id) == []


async def test_tracker_uebersteuern_wirkt_in_der_gruppe(client, geteilt, raeume):  # noqa: F811
    await _buendel(client, await _tracker(client, geteilt, geteilt.schluss), lon=11.5)
    raeume.clear()
    r = await client.patch(
        f"/api/convoys/{geteilt.convoy_id}/vehicles/{geteilt.schluss}/positionsquelle",
        json={"tracker_uebersteuern": True}, headers=h(geteilt.planer),
    )
    assert r.status_code == 200, r.text
    assert (await _cv(geteilt.gruppe, geteilt.schluss)).tracker_uebersteuert_at is not None
    assert [k for k, _ in raeume] == [geteilt.gruppe]
    await _link(geteilt.driver, _pos(geteilt.schluss))
    assert [p.lon for p in await _zeilen(VehiclePosition, geteilt.gruppe)] == [11.9]


@pytest.mark.parametrize("in_der_gruppe", [True, False])
async def test_an_bord_wirkt_in_der_gruppe(client, geteilt, raeume, in_der_gruppe):  # noqa: F811
    """Die Nummer der Überfahrt gilt für die angezeigte Route. Fährt die Gruppe diese Fähre
    nicht, wäre „an Bord“ eine Angabe ohne Wirkung."""
    linie = "SRID=4326;LINESTRING(" + ", ".join(f"{c[0]} {c[1]}" for c in COORDS) + ")"
    await _setzen(Route, Route.convoy_id == geteilt.convoy_id, geometry=linie, faehren=[_faehre()])
    if in_der_gruppe:
        async with AsyncSessionLocal() as db:
            db.add(Route(convoy_id=geteilt.gruppe, distance_m=1, geometry=linie, faehren=[_faehre()]))
            await db.commit()
    r = await client.put(
        f"/api/convoys/{geteilt.convoy_id}/vehicles/{geteilt.schluss}/ueberfahrt",
        json={"nr": 0, "an_bord": True, "ab": "2026-12-28T08:00:00"}, headers=h(geteilt.planer),
    )
    assert r.status_code == (200 if in_der_gruppe else 409), r.text
    assert ((await _cv(geteilt.gruppe, geteilt.schluss)).ueberfahrt is not None) is in_der_gruppe


async def test_angemeldete_ansicht_belegt_ein_umgezogenes_fahrzeug(client, geteilt, raeume):  # noqa: F811
    await _ansicht(geteilt, {"type": "belegen", "vehicle_id": str(geteilt.schluss)})
    assert belegung_modul.belegungen.belegte(str(geteilt.convoy_id)) == [str(geteilt.schluss)]


# ── Kosten ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("weg,hoechstens", [("link", 1), ("ansicht", 1), ("rest", 0), ("tracker", 1)])
async def test_je_meldung_hoechstens_eine_abfrage_mehr(client, geteilt, raeume, weg, hoechstens):  # noqa: F811
    """Gegen die Zahl der Abfragen, bevor Konvois geteilt werden konnten (gemessen, zweiter Frame)."""
    vorher = {"link": 3, "ansicht": 5, "rest": 6, "tracker": 15}[weg]
    kopf = await _tracker(client, geteilt, geteilt.schluss) if weg == "tracker" else None
    frames: list[int] = []
    zaehler = [0]

    def zaehlen(*_):
        zaehler[0] += 1

    async def einmal():
        zaehler[0] = 0
        if kopf:
            await _buendel(client, kopf)
        elif weg == "rest":
            await _senden(weg, client, geteilt, geteilt.schluss)
        else:
            # Aufbau abziehen: einmal ohne, einmal mit Frame.
            oeffnen = (lambda *f: _link(geteilt.driver, *f)) if weg == "link" else (lambda *f: _ansicht(geteilt, *f))
            await oeffnen()
            aufbau = zaehler[0]
            await oeffnen(_pos(geteilt.schluss))
            zaehler[0] -= 2 * aufbau
        frames.append(zaehler[0])

    event.listen(engine.sync_engine, "before_cursor_execute", zaehlen)
    try:
        await einmal()
        await einmal()  # die Zwischenspeicher sind gefüllt
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", zaehlen)
    assert frames[-1] <= vorher + hoechstens, frames
