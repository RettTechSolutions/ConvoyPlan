"""Geteilter Konvoi am Live-Kanal: Meldungen folgen dem Fahrzeug in seine Gruppe.

Der Fahrer-Link, die offene Tracking-Ansicht und das Lesezeichen der Führung nennen nach
dem Teilen weiter den Stamm. Geschrieben und verteilt wird trotzdem dort, wo das Fahrzeug
heute steht — auch wenn die Meldung mitten in das Teilen fällt.
"""
import asyncio
import contextlib
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import WebSocketDisconnect
from sqlalchemy import delete, event, select, update

from app.api.routes import track as track_module
from app.api.routes import tracking as tracking_module
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.ortungsgeraet import Ortungsgeraet
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.vehicle_position import VehiclePosition
from app.services import belegung as belegung_modul
from app.services import alarm_quittung, anwesenheit, audit, gruppen, konvoi_teilen
from app.services import positionsquelle as pq
from app.services.belegung import Belegungen
from app.services.tracking import tracking_manager
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import _konvoi, _setzen, _verschieben, _zeilen, stamm, wartet  # noqa: F401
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
    monkeypatch.setattr(belegung_modul, "belegungen", Belegungen(stamm=gruppen.stamm))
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
async def geteilt(client, verband):  # noqa: F811
    verband.gruppe = await _teilen(client, verband, verband.schluss)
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
        await wartet(sendet)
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
            await wartet(sendet)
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
        await wartet(teilt)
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
        await wartet(zweite)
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
    abfragen = [0]

    def zaehlen(*_):
        abfragen[0] += 1

    async def zweiter_frame(senden) -> int:
        # Der erste füllt die Zwischenspeicher und zieht die Verbindung um.
        await senden()
        abfragen[0] = 0
        await senden()
        return abfragen[0]

    event.listen(engine.sync_engine, "before_cursor_execute", zaehlen)
    try:
        if kopf:
            gezaehlt = await zweiter_frame(lambda: _buendel(client, kopf))
        elif weg == "rest":
            gezaehlt = await zweiter_frame(lambda: _senden(weg, client, geteilt, geteilt.schluss))
        else:
            async with _offen(geteilt, weg="fahrer" if weg == "ansicht" else weg) as ws:
                gezaehlt = await zweiter_frame(lambda: ws.sagen(_pos(geteilt.schluss)))
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", zaehlen)
    assert gezaehlt <= vorher + hoechstens


# ── Die Verbindung zieht mit ──────────────────────────────────────────────


class Geraet:
    """Eine offene Verbindung: ``sagen`` kehrt zurück, wenn der Server den Frame verarbeitet hat."""

    def __init__(self):
        self._frames: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed = None

    async def accept(self):
        pass

    async def close(self, code: int = 1000):
        self.closed = code
        self._frames.put_nowait(None)

    async def send_json(self, data):
        self.sent.append(data)

    async def receive_json(self):
        frame = await self._frames.get()
        self._frames.task_done()
        if frame is None:
            raise WebSocketDisconnect()
        return frame

    async def sagen(self, frame):
        self.sent.clear()
        self._frames.put_nowait(frame)
        # Erst der nächste Abruf sagt, dass dieser Frame fertig ist.
        self._frames.put_nowait({"type": "ping", "vehicle_id": None})
        await asyncio.wait_for(self._frames.join(), 5)
        await asyncio.sleep(0)
        self.sent = [f for f in self.sent if f.get("type") != "pong"]
        return self.sent

    def typen(self) -> list[str]:
        return [f.get("type") for f in self.sent]

    @property
    def raum(self) -> uuid.UUID | None:
        raeume = [k for k, v in tracking_manager._connections.items() if self in v]
        assert len(raeume) <= 1
        return uuid.UUID(raeume[0]) if raeume else None


@contextlib.asynccontextmanager
async def _offen(a, kennung=APP, *, weg="link", slug=None, gruppen_frames="1"):
    ws = Geraet()
    if weg == "link":
        lauf = track_module.track_ws(slug or a.driver, ws, token=None, client=kennung)
    else:
        lauf = tracking_module.tracking_ws(
            str(a.convoy_id), ws, token=getattr(a, weg), client=kennung, gruppen_frames=gruppen_frames)
    task = asyncio.create_task(lauf)
    try:
        for _ in range(500):
            if task.done() or ws._frames._getters:
                break
            await asyncio.sleep(0.01)
        yield ws
    finally:
        await ws.close()
        await asyncio.wait_for(task, 5)
        assert ws.raum is None  # nichts bleibt in einem Raum liegen


def _belegen(fahrzeug, **mehr) -> dict:
    return {"type": "belegen", "vehicle_id": str(fahrzeug), **mehr}


async def test_verbindung_zieht_um_und_hoert_nur_noch_die_gruppe(client, verband):  # noqa: F811
    a = verband
    async with _offen(a) as ost, _offen(a, FUEHRUNG) as west:
        await ost.sagen(_belegen(a.schluss))
        await west.sagen(_belegen(a.spitze))
        assert ost.raum == west.raum == a.convoy_id
        ost.sent.clear()
        gruppe = await _teilen(client, a, a.schluss)
        # Beide erfahren, dass es Gruppen gibt; umgezogen wird mit dem nächsten Frame.
        assert ost.typen() == west.typen()[-1:] == ["gruppen_geaendert"]
        assert ost.raum == a.convoy_id

        west.sent.clear()
        await ost.sagen(_pos(a.schluss))
        assert ost.raum == gruppe
        # Erst der Umzug und der Stand der Gruppe, dann der Frame selbst.
        assert ost.typen() == ["gruppe", "belegungen", "fahrt_aufzeichnung", "position"]
        assert ost.sent[0] == {
            "type": "gruppe", "vehicle_id": str(a.schluss),
            "gruppe": {"id": str(gruppe), "name": (await _konvoi(gruppe)).name},
        }
        assert ost.sent[1]["vehicle_ids"] == [str(a.spitze)]
        assert west.sent == []
        await west.sagen(_pos(a.spitze))
        assert west.typen()[0] == "position" and west.raum == a.convoy_id
        assert ost.typen()[-1] == "position" and ost.sent[-1]["vehicle_id"] == str(a.schluss)
        # Einmal umgezogen heißt einmal gemeldet.
        assert (await ost.sagen(_pos(a.schluss, 12.0)))[0]["type"] == "position"


async def test_belegen_allein_zieht_schon_um(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as ws:
        await ws.sagen(_belegen(geteilt.schluss))
        assert ws.typen()[:3] == ["belegung", "gruppe", "belegungen"] and ws.raum == geteilt.gruppe


async def test_alarm_quittieren_zieht_nicht_um(client, geteilt):  # noqa: F811
    ts = await _ausfall(geteilt)
    async with _offen(geteilt, FUEHRUNG) as ws:
        await ws.sagen({"type": "alarm_quittieren", "vehicle_id": str(geteilt.schluss), "alarm_ts": ts,
                        "client_id": "q"})
        assert ws.typen() == ["ack"] and ws.raum == geteilt.convoy_id


async def test_client_ohne_kennung_zieht_still_um(client, geteilt):  # noqa: F811
    async with _offen(geteilt, None) as ws:
        await ws.sagen(_pos(geteilt.schluss))
        assert ws.typen() == ["position"] and ws.raum == geteilt.gruppe


async def test_abgewiesenes_geraet_zieht_nicht_um(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as halter, _offen(geteilt, FUEHRUNG) as fremd:
        await halter.sagen(_belegen(geteilt.schluss))
        await fremd.sagen(_belegen(geteilt.schluss))
        assert fremd.typen() == ["belegung_abgelehnt"] and fremd.raum == geteilt.convoy_id


async def test_geloeschte_gruppe_fuehrt_zurueck_zum_stamm(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as ws, _offen(geteilt, FUEHRUNG) as west:
        await ws.sagen(_belegen(geteilt.schluss))
        ws.sent.clear()
        r = await client.delete(f"/api/convoys/{geteilt.gruppe}", headers=h(geteilt.admin))
        assert r.status_code == 204, r.text
        assert ws.typen() == west.typen()[-1:] == ["gruppen_geaendert"]
        await ws.sagen(_pos(geteilt.schluss))
        assert ws.raum == geteilt.convoy_id and "belegungen" in ws.typen()


async def test_verschieben_meldet_es_der_familie(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as ws, _offen(geteilt, None) as alt:
        await ws.sagen(_belegen(geteilt.schluss))
        ws.sent.clear()
        alt.sent.clear()
        r = await _verschieben(client, geteilt, geteilt.gruppe, geteilt.schluss, geteilt.convoy_id)
        assert r.status_code == 200, r.text
        assert ws.typen() == ["gruppen_geaendert"] and alt.sent == []
        await ws.sagen(_belegen(geteilt.schluss))
        assert ws.sent[0]["gruppe"]["id"] == str(geteilt.convoy_id) and ws.raum == geteilt.convoy_id


async def test_belegung_ueberlebt_das_teilen(client, verband):  # noqa: F811
    a = verband
    async with _offen(a) as ost, _offen(a, FUEHRUNG) as fremd:
        await ost.sagen(_belegen(a.schluss))
        gruppe = await _teilen(client, a, a.schluss)
        for frame in (_belegen(a.schluss), _pos(a.schluss)):
            assert [f["type"] for f in await fremd.sagen(frame)] == ["belegung_abgelehnt"]
        assert await _zeilen(VehiclePosition, gruppe) == []
        # Über einen eigenen Link der Gruppe gilt dieselbe Belegung.
        slug = f"g{uuid.uuid4().hex[:7]}"
        async with AsyncSessionLocal() as db:
            db.add(ConvoyShareLink(convoy_id=gruppe, slug=slug, scope="driver", created_by_id=a.users[0]))
            await db.commit()
        try:
            async with _offen(a, "geraet-neu-01", slug=slug) as neu:
                assert next(f for f in neu.sent if f["type"] == "belegungen")["vehicle_ids"] == [str(a.schluss)]
                assert [f["type"] for f in await neu.sagen(_belegen(a.schluss))] == ["belegung_abgelehnt"]
        finally:
            async with AsyncSessionLocal() as db:
                await db.execute(delete(ConvoyShareLink).where(ConvoyShareLink.slug == slug))
                await db.commit()


async def test_halter_und_reserve_bleiben(client, verband):  # noqa: F811
    a = verband
    async with _offen(a) as erst, _offen(a, FUEHRUNG) as zweit:
        await erst.sagen(_belegen(a.schluss, zweitgeraet=True))
        await erst.sagen(_pos(a.schluss))
        await zweit.sagen(_belegen(a.schluss, zweitgeraet=True))
        gruppe = await _teilen(client, a, a.schluss)
        await zweit.sagen(_pos(a.schluss, 12.5))
        assert {"type": "position_abgelehnt", "vehicle_id": str(a.schluss), "grund": "zweitgeraet"} in zweit.sent
        await erst.sagen(_pos(a.schluss, 11.7))
        assert "position_abgelehnt" not in erst.typen()
        assert [p.lon for p in await _zeilen(VehiclePosition, gruppe)] == [11.7]


async def test_wiederholte_meldung_nach_dem_teilen(client, verband, raeume):  # noqa: F811
    a, frame = verband, _meldung("status", verband.schluss)
    erste = (await _link(a.driver, frame)).acks()
    await _teilen(client, a, a.schluss)
    assert (await _link(a.driver, frame)).acks() == erste
    r = await client.post("/api/geraete/meldungen", headers=await _tracker(client, a, a.schluss),
                          json={"meldungen": [{"client_id": "c1", "frame": frame}]})
    assert [e["ergebnis"] for e in r.json()["ergebnisse"]] == ["ok"], r.text
    assert [m["type"] for _, m in raeume].count("alert") == 1


async def test_belegt_gilt_ueber_die_familie(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as ost:
        await ost.sagen(_belegen(geteilt.schluss))
        async with _offen(geteilt, FUEHRUNG) as west:
            assert next(f for f in west.sent if f["type"] == "belegungen")["vehicle_ids"] == [str(geteilt.schluss)]
            # Und bei Änderungen, über die Räume hinweg in beide Richtungen.
            west.sent.clear()
            await ost.sagen({"type": "freigeben", "vehicle_id": str(geteilt.schluss)})
            assert [(f["type"], f["belegt"]) for f in west.sent] == [("belegung", False)]
            ost.sent.clear()
            await west.sagen(_belegen(geteilt.spitze))
            assert [(f["type"], f["belegt"]) for f in ost.sent] == [("belegung", True)]


async def test_fuehrung_gibt_ueber_die_gruppe_frei(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as ost:
        await ost.sagen(_belegen(geteilt.schluss))
        await client.delete(f"/api/convoys/{geteilt.gruppe}/vehicles/{geteilt.schluss}/position",
                            headers=h(geteilt.fahrer))
        assert belegung_modul.belegungen.belegte(str(geteilt.convoy_id)) == []


@pytest.mark.parametrize("geladen", [True, False])
async def test_neustart_nach_dem_teilen(client, geteilt, geladen):  # noqa: F811
    """Auch wenn das Laden beim Start scheiterte: Die erste Verbindung fragt die Datenbank."""
    gruppen.leeren()
    if geladen:
        async with AsyncSessionLocal() as db:
            await gruppen.laden(db)
    async with _offen(geteilt) as ws:
        assert gruppen.stamm(str(geteilt.gruppe)) == str(geteilt.convoy_id)
        await ws.sagen(_belegen(geteilt.schluss))
        assert ws.raum == geteilt.gruppe


async def test_neustart_der_tracker_kommt_zuerst(client, geteilt):  # noqa: F811
    kopf = await _tracker(client, geteilt, geteilt.schluss)
    gruppen.leeren()
    await _buendel(client, kopf, lon=11.5)
    await _link(geteilt.driver, _pos(geteilt.schluss))
    assert [p.lon for p in await _zeilen(VehiclePosition, geteilt.gruppe)] == [11.5]


async def test_gesperrter_link_trennt_auch_in_der_gruppe(client, geteilt):  # noqa: F811
    async with (
        _offen(geteilt) as ueber_link, _offen(geteilt, "geraet-warte-1") as im_stamm,
        _offen(geteilt, "geraet-lesen-1", slug=geteilt.track) as anderer_link,
        _offen(geteilt, FUEHRUNG, weg="fahrer") as angemeldet,
    ):
        await ueber_link.sagen(_belegen(geteilt.schluss))
        await angemeldet.sagen(_pos(geteilt.dritter))
        async with AsyncSessionLocal() as db:
            link_id = await db.scalar(select(ConvoyShareLink.id).where(ConvoyShareLink.slug == geteilt.driver))
        r = await client.delete(f"/api/convoys/{geteilt.convoy_id}/share-links/{link_id}", headers=h(geteilt.planer))
        assert r.status_code == 204, r.text
        assert ueber_link.closed == im_stamm.closed == 4403
        assert anderer_link.closed is None and angemeldet.closed is None
        assert ueber_link.raum is None and angemeldet.raum == geteilt.convoy_id


async def test_lese_link_bleibt_beim_stamm(client, geteilt):  # noqa: F811
    async with _offen(geteilt, slug=geteilt.track) as ws:
        assert await ws.sagen(_belegen(geteilt.schluss)) == []
        assert ws.raum == geteilt.convoy_id


async def test_angemeldete_ansicht_zieht_mit(client, geteilt):  # noqa: F811
    async with _offen(geteilt, weg="fahrer") as ws, _offen(geteilt, FUEHRUNG, weg="beobachter") as zuschauer:
        await ws.sagen(_pos(geteilt.schluss))
        assert ws.typen() == ["belegung", "gruppe", "belegungen", "fahrt_aufzeichnung", "position"]
        assert ws.raum == geteilt.gruppe
        await zuschauer.sagen(_belegen(geteilt.schluss))
        assert zuschauer.raum == geteilt.convoy_id and "gruppe" not in zuschauer.typen()


async def test_umschalten_waehrend_des_umzugs_der_neuere_stand_gewinnt(client, geteilt, monkeypatch):  # noqa: F811
    """Der Stand der Gruppe entsteht unter derselben Sperre wie der beim Aufbau."""
    from app.services import fahrtaufzeichnung

    async with _offen(geteilt) as ws:
        async with fahrtaufzeichnung.schalter_sperre(str(geteilt.gruppe)):
            ws.sent.clear()
            sagt = asyncio.create_task(ws.sagen(_belegen(geteilt.schluss)))
            for _ in range(500):
                if "belegungen" in ws.typen():
                    break
                await asyncio.sleep(0.01)
            assert ws.typen()[-1] == "belegungen" and not sagt.done()
            await _setzen(Convoy, Convoy.id == geteilt.gruppe, fahrt_aufzeichnen=False)
        await sagt
        assert [f["an"] for f in ws.sent if f["type"] == "fahrt_aufzeichnung"] == [False]


async def test_updater_zaehlt_das_geraet_einmal(client, geteilt, monkeypatch):  # noqa: F811
    links = anwesenheit.FahrerLinks()
    monkeypatch.setattr(anwesenheit, "fahrer_links", links)

    async def zahl():
        return links.anzahl(await anwesenheit.laufende_konvois(links.konvois()))

    async with _offen(geteilt) as ws:
        assert await zahl() == 1
        await ws.sagen(_belegen(geteilt.schluss))
        assert links.konvois() == {str(geteilt.gruppe)} and await zahl() == 1
        # Der Stamm fährt weiter, die Gruppe ist fertig: Das Gerät hält nichts mehr auf.
        await _setzen(Convoy, Convoy.id == geteilt.gruppe, status="completed")
        await ws.sagen(_belegen(geteilt.schluss))
        assert await zahl() == 0
        await _setzen(Convoy, Convoy.id == geteilt.gruppe, status="active")
    assert await zahl() == 1  # Nachlauf


@pytest.mark.parametrize("weg", ["link", "fahrer"])
async def test_haengender_absender_haelt_kein_teilen_auf(client, verband, weg):  # noqa: F811
    """Die Absage geht erst hinaus, wenn die Zuordnung des Fahrzeugs wieder frei ist."""
    a = verband
    await _buendel(client, await _tracker(client, a, a.schluss), lon=11.5)
    async with _offen(a, weg=weg) as ws:
        senden, haengt, weiter = ws.send_json, asyncio.Event(), asyncio.Event()

        async def traege(data):
            if data["type"] == "position_abgelehnt":
                haengt.set()
                await weiter.wait()
            await senden(data)

        ws.send_json = traege
        sagt = asyncio.create_task(ws.sagen(_pos(a.schluss)))
        try:
            await asyncio.wait_for(haengt.wait(), 5)
            async with AsyncSessionLocal() as db:
                await db.execute(select(ConvoyVehicle.vehicle_id).where(
                    ConvoyVehicle.vehicle_id == a.schluss).with_for_update(nowait=True))
        finally:
            weiter.set()
        await sagt
        assert {"type": "position_abgelehnt", "vehicle_id": str(a.schluss), "grund": "tracker"} in ws.sent


async def test_nahfunk_kennt_den_letzten_halter_nach_dem_teilen(client, verband):  # noqa: F811
    """Tracker und App leiten denselben Schlüssel ab, und der hängt am Halter."""
    a = verband
    kopf = await _tracker(client, a, a.schluss)
    async with _offen(a) as ws:
        await ws.sagen(_belegen(a.schluss))
        await _teilen(client, a, a.schluss)
        await ws.sagen(_belegen(a.schluss))
        app = next(f for f in ws.sent if f["type"] == "nahfunk")
        mit_halter = (await _buendel(client, kopf))["nahfunk"]
        assert app["schluessel"] == mit_halter["schluessel"]
        await ws.sagen({"type": "freigeben", "vehicle_id": str(a.schluss)})
        assert (await _buendel(client, kopf))["nahfunk"]["schluessel"] != mit_halter["schluessel"]


async def test_abbruch_beim_umzug_laesst_nichts_liegen(client, geteilt, monkeypatch):  # noqa: F811
    links = anwesenheit.FahrerLinks(nachlauf_s=-1)
    monkeypatch.setattr(anwesenheit, "fahrer_links", links)
    async with _offen(geteilt) as ws:
        async def kaputt(*_):
            raise RuntimeError("Datenbank weg")

        monkeypatch.setattr(belegung_modul, "stand_senden", kaputt)
        ws._frames.put_nowait(_belegen(geteilt.schluss))  # ``_offen`` prüft den Raum am Ende
    assert links.konvois() == set()


async def test_freigeben_fuehrt_zurueck_zum_konvoi_des_links(client, geteilt):  # noqa: F811
    """Ohne Fahrzeug zeigt die Seite wieder den Konvoi des Links, also hört sie auch dort."""
    async with _offen(geteilt) as ws:
        await ws.sagen(_belegen(geteilt.schluss))
        assert ws.raum == geteilt.gruppe
        await ws.sagen({"type": "freigeben", "vehicle_id": str(geteilt.schluss)})
        assert ws.raum == geteilt.convoy_id
        assert ws.typen() == ["belegung", "belegungen", "fahrt_aufzeichnung"]


async def test_freigeben_bleibt_wer_noch_ein_fahrzeug_haelt(client, geteilt):  # noqa: F811
    async with _offen(geteilt) as ws:
        await ws.sagen(_belegen(geteilt.schluss))
        await ws.sagen({"type": "freigeben", "vehicle_id": str(geteilt.spitze)})
        assert ws.raum == geteilt.gruppe


async def test_quittung_kommt_an_auch_wenn_die_gruppe_dabei_verschwindet(geteilt, monkeypatch):  # noqa: F811
    begonnen, weiter = asyncio.Event(), asyncio.Event()

    async def langsam(*_):
        begonnen.set()
        await weiter.wait()
        return {"result": "ok"}

    monkeypatch.setattr(track_module, "_ingest_driver_status", langsam)
    args = (geteilt.gruppe, "status", _meldung("status", geteilt.schluss), "c-weg")
    erste = asyncio.create_task(track_module._ingest_acked(*args))
    await asyncio.wait_for(begonnen.wait(), 5)
    zweite = asyncio.create_task(track_module._ingest_acked(*args))
    await asyncio.sleep(0)  # hängt jetzt an der Quittung der ersten
    gruppen.vergessen(str(geteilt.gruppe))
    weiter.set()
    assert await asyncio.wait_for(erste, 5) == await asyncio.wait_for(zweite, 5)


async def test_angemeldeter_umzug_haelt_keine_sitzung_offen(client, geteilt, monkeypatch):  # noqa: F811
    """Eine hängende Verbindung hielte sonst eine Datenbankverbindung aus dem Vorrat fest."""
    offen, gesehen = [0], {}

    @contextlib.asynccontextmanager
    async def gezaehlt():
        async with AsyncSessionLocal() as db:
            offen[0] += 1
            try:
                yield db
            finally:
                offen[0] -= 1

    def beobachtet(name, original):
        async def ruf(*args):
            gesehen[name] = offen[0]
            return await original(*args)
        return ruf

    monkeypatch.setattr(tracking_module, "umzug_melden", beobachtet("umzug", tracking_module.umzug_melden))
    monkeypatch.setattr(belegung_modul, "pruefen", beobachtet("belegung", belegung_modul.pruefen))
    async with _offen(geteilt, weg="fahrer") as ws:
        monkeypatch.setattr(tracking_module, "AsyncSessionLocal", gezaehlt)
        await ws.sagen(_pos(geteilt.schluss))
        assert ws.raum == geteilt.gruppe and gesehen == {"umzug": 0, "belegung": 0}


AKTIONEN = (audit.CONVOY_GETEILT, audit.CONVOY_FAHRZEUG_VERSCHOBEN, audit.CONVOY_DELETED)


async def test_protokolliert_vor_der_nachricht(client, verband, monkeypatch):  # noqa: F811
    """Eine hängende Verbindung darf den Eintrag im Audit-Log nicht aufhalten."""
    a, stand = verband, []

    async def senden(_, data):
        if data["type"] == "gruppen_geaendert":
            async with AsyncSessionLocal() as db:
                stand.append(set(await db.scalars(select(AuditLog.action).where(
                    AuditLog.target_id.in_([str(k) for k in ziele]), AuditLog.action.in_(AKTIONEN)))))

    ziele = [a.convoy_id]
    monkeypatch.setattr(tracking_manager, "broadcast_familie", senden)
    gruppe = await _teilen(client, a, a.schluss, a.dritter)
    ziele.append(gruppe)
    assert (await _verschieben(client, a, gruppe, a.dritter, a.convoy_id)).status_code == 200
    ziele[:] = [gruppe]
    assert (await client.delete(f"/api/convoys/{gruppe}", headers=h(a.admin))).status_code == 204
    geteilt_, verschoben, geloescht = AKTIONEN
    assert geteilt_ in stand[0] and verschoben in stand[1] and geloescht in stand[2]


@pytest.mark.parametrize("kennt", [None, "1"])
async def test_alte_ansicht_bekommt_keine_gruppenframes(client, verband, kennt):  # noqa: F811
    """Ein vor dem Update geöffneter Tab schickt schon ``client``, liest Unbekanntes aber als
    Position ohne Koordinaten, und die Karte bricht. Die Frames bekommt nur, wer sie anmeldet."""
    a = verband
    async with _offen(a, weg="fahrer", gruppen_frames=kennt) as ws, _offen(a, FUEHRUNG) as link:
        ws.sent.clear()
        gruppe = await _teilen(client, a, a.schluss)
        assert ws.typen() == (["gruppen_geaendert"] if kennt else [])
        assert link.typen()[-1] == "gruppen_geaendert"  # am Fahrer-Link ohne Anmeldung
        await link.sagen(_pos(a.spitze))
        assert str(a.spitze) in [f["vehicle_id"] for f in ws.sent if f["type"] == "position"]

        await ws.sagen(_pos(a.schluss))
        assert ws.raum == gruppe
        erwartet = ["belegung", "gruppe", "belegungen", "fahrt_aufzeichnung", "position"]
        assert ws.typen() == [t for t in erwartet if kennt or t != "gruppe"]
        # Die Anmeldung zieht mit um.
        ws.sent.clear()
        assert (await _verschieben(client, a, gruppe, a.schluss, a.convoy_id)).status_code == 200
        assert ws.typen() == (["gruppen_geaendert"] if kennt else [])
