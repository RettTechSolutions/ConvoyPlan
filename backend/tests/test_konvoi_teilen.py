"""Konvoi teilen und Fahrzeuge verschieben (``services/konvoi_teilen.py``), durch die App.

Die Zusagen: Was am Fahrzeug hängt, zieht mit; der Verlauf bleibt im Stamm liegen und
steht zusätzlich in der Gruppe; ein Fahrzeug steht nie in zwei Konvois der Familie —
auch nicht, wenn zwei Leute gleichzeitig klicken.
"""
import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select, text, update

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.models.kartengebiet import OrganizationKartengebiet
from app.models.org_plan import OrganizationPlan
from app.models.organization import Organization
from app.models.public_tracker import PublicTracker, VehiclePositionTrail
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import geometry as geo
from app.services import gruppen, konvoi_teilen, wiederherstellung, wiederherstellung_lauf
from app.services.aktionsseite import strecke
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401

# Route genau nach Osten auf 48° Nord; ein Grad sind dort rund 74,5 km.
LINIE = [(10.0 + i * 0.1, 48.0) for i in range(41)]
ZIEL = {"lat": 48.5, "lon": 13.0}
T0 = datetime(2026, 12, 28, 6, 0, tzinfo=timezone.utc)


async def wartet(aufgabe: asyncio.Task) -> None:
    """Bis die Aufgabe in der Datenbank an einer Sperre hängt; läuft sie durch, schlägt es an."""
    async with AsyncSessionLocal() as db:
        for _ in range(500):
            assert not aufgabe.done(), "lief durch, statt zu warten"
            if await db.scalar(text(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )):
                return
            await db.rollback()  # die Statistik gilt sonst je Transaktion
            await asyncio.sleep(0.01)
    raise AssertionError("wartet nicht")


@pytest.fixture
async def stamm(rollen):  # noqa: F811
    """Laufender Stamm mit drei Fahrzeugen, Route, vier Wegpunkten, Verlauf und Aufzeichnung."""
    gruppen.leeren()
    a = rollen
    async with AsyncSessionLocal() as db:
        besitzer = a.users[0]
        await db.execute(
            update(Vehicle).where(Vehicle.id.in_([a.spitze, a.schluss])).values(org_id=a.org_id)
        )
        dritter = Vehicle(name="LKW 7", owner_id=besitzer, org_id=a.org_id)
        db.add(dritter)
        await db.flush()
        a.dritter = dritter.id
        db.add(ConvoyVehicle(convoy_id=a.convoy_id, vehicle_id=dritter.id, position=2))
        await db.execute(
            update(Convoy).where(Convoy.id == a.convoy_id).values(
                lage="Eisglätte", aktiv_seit=T0, start_time=datetime(2026, 12, 28, 7, 0),
                fahrt_aufzeichnen=True, ziel_zufahrt_ausnahme=True,
                start_point=geo.point_to_wkt(48.0, 10.0), end_point=geo.point_to_wkt(48.0, 14.0),
            )
        )
        await db.execute(
            update(ConvoyVehicle)
            .where(ConvoyVehicle.convoy_id == a.convoy_id, ConvoyVehicle.vehicle_id == a.schluss)
            .values(
                vehicle_status="technical_halt", status_level="dringend", status_changed_at=T0,
                staerke_ist_fuehrer=1, staerke_ist_mannschaften=2, betriebsstoff_fuellstand=40,
                alarm_quittiert_at=T0, alarm_quittiert_von="Führung",
            )
        )
        db.add(Route(
            convoy_id=a.convoy_id, distance_m=298000,
            geometry="SRID=4326;LINESTRING(" + ", ".join(f"{x} {y}" for x, y in LINIE) + ")",
        ))
        wps = [
            Waypoint(
                id=uuid.uuid4(), convoy_id=a.convoy_id, name=f"WP {i}", order_index=i, hold_duration_min=10 * i,
                location=geo.point_to_wkt(48.0, lon), planned_arrival=datetime(2026, 12, 28, 8 + i),
            )
            for i, lon in enumerate((10.5, 11.5, 12.5, 13.5))
        ]
        db.add_all(wps)
        db.add(VehiclePosition(
            convoy_id=a.convoy_id, vehicle_id=a.schluss, lat=48.0, lon=12.0, recorded_at=T0, quelle="tracker",
        ))
        for i in range(4):
            t = T0 + timedelta(minutes=i)
            db.add(VehiclePositionTrail(
                convoy_id=a.convoy_id, vehicle_id=a.schluss, recorded_at=t, lat=48.0, lon=11.7 + i / 10,
            ))
            db.add(FahrtPunkt(
                convoy_id=a.convoy_id, vehicle_id=a.schluss, fahrzeug_name="LKW 12",
                recorded_at=t, lat=48.0, lon=11.7 + i / 10, quelle="tracker",
            ))
        db.add(FahrtPlan(
            convoy_id=a.convoy_id, gueltig_ab=T0, wegpunkte=[],
            geojson={"type": "LineString", "coordinates": [[10, 48], [14, 48]]},
        ))
        await db.commit()
        a.wps = [w.id for w in wps]
    yield a
    async with AsyncSessionLocal() as db:
        ids = list((await db.execute(select(Convoy.id).where(Convoy.organization_id == a.org_id))).scalars())
        for modell in (Wiederherstellungspunkt, PublicTracker, OrganizationPlan, OrganizationKartengebiet):
            await db.execute(delete(modell).where(modell.organization_id == a.org_id))
        for modell in (VehiclePosition, ConvoyVehicle, Waypoint, Route):
            await db.execute(delete(modell).where(modell.convoy_id.in_(ids)))
        await db.execute(delete(Convoy).where(Convoy.id.in_(ids), Convoy.parent_convoy_id.is_not(None)))
        await db.execute(delete(Vehicle).where(Vehicle.id == a.dritter))
        await db.commit()
    gruppen.leeren()


def _koerper(*fahrzeuge, wegpunkte=(), name="Ost", ziel=ZIEL):
    return {
        "name": name, "ziel": ziel, "vehicle_ids": [str(f) for f in fahrzeuge],
        "wegpunkt_ids": [str(w) for w in wegpunkte],
    }


async def _teilen(client, a, *fahrzeuge, konvoi=None, token=None, **kw):  # noqa: F811
    return await client.post(
        f"/api/convoys/{konvoi or a.convoy_id}/teilen", json=_koerper(*fahrzeuge, **kw),
        headers=h(token or a.planer),
    )


async def _gruppe(client, a, *fahrzeuge, **kw) -> uuid.UUID:  # noqa: F811
    r = await _teilen(client, a, *(fahrzeuge or (a.schluss,)), **kw)
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["konvoi"]["id"])


async def _verschieben(client, a, von, fahrzeug, nach, token=None):  # noqa: F811
    return await client.post(
        f"/api/convoys/{von}/vehicles/{fahrzeug}/verschieben", json={"nach": str(nach)},
        headers=h(token or a.planer),
    )


async def _zeilen(modell, konvoi, *ordnung):
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(modell).where(modell.convoy_id == konvoi).order_by(*ordnung)
        )).scalars())


async def _marsch(konvoi):
    return [(z.vehicle_id, z.position) for z in await _zeilen(ConvoyVehicle, konvoi, ConvoyVehicle.position)]


async def _konvoi(kid) -> Convoy:
    async with AsyncSessionLocal() as db:
        return await db.get(Convoy, kid)


async def _setzen(modell, bedingung, **werte):
    async with AsyncSessionLocal() as db:
        await db.execute(update(modell).where(bedingung).values(**werte))
        await db.commit()


# ── Teilen ────────────────────────────────────────────────────────────────


async def test_alles_zieht_mit(client, stamm):  # noqa: F811
    punkte_vorher = len(await _zeilen(FahrtPunkt, stamm.convoy_id))
    r = await _teilen(client, stamm, stamm.schluss)
    assert r.status_code == 201, r.text
    assert set(r.json()) == {"konvoi", "hinweise"}
    assert r.json()["konvoi"]["geteilt_at"] is not None
    gruppe = uuid.UUID(r.json()["konvoi"]["id"])

    (cv,) = await _zeilen(ConvoyVehicle, gruppe)
    assert (cv.vehicle_id, cv.vehicle_status, cv.status_level) == (stamm.schluss, "technical_halt", "dringend")
    assert (cv.staerke_ist_fuehrer, cv.staerke_ist_mannschaften, cv.betriebsstoff_fuellstand) == (1, 2, 40)
    assert (cv.alarm_quittiert_at, cv.alarm_quittiert_von) == (T0, "Führung")
    assert cv.umgezogen_at is not None
    (pos,) = await _zeilen(VehiclePosition, gruppe)
    assert (pos.vehicle_id, pos.lon, pos.recorded_at, pos.quelle) == (stamm.schluss, 12.0, T0, "tracker")

    assert stamm.schluss not in {v for v, _ in await _marsch(stamm.convoy_id)}
    assert await _zeilen(VehiclePosition, stamm.convoy_id) == []
    for modell in (VehiclePositionTrail, FahrtPunkt, FahrtPlan):
        assert len(await _zeilen(modell, gruppe)) == len(await _zeilen(modell, stamm.convoy_id)) > 0
    assert len(await _zeilen(FahrtPunkt, stamm.convoy_id)) == punkte_vorher
    assert gruppen.stamm(str(gruppe)) == str(stamm.convoy_id)
    async with AsyncSessionLocal() as db:
        eintrag = (await db.execute(
            select(AuditLog).where(AuditLog.org_id == stamm.org_id, AuditLog.action == "convoy.geteilt")
        )).scalar_one()
    assert eintrag.target_id == str(stamm.convoy_id)
    assert eintrag.detail["gruppe_id"] == str(gruppe)


async def test_marschfolge_lueckenlos(client, stamm):  # noqa: F811
    r = await _teilen(client, stamm, stamm.dritter, stamm.spitze)
    gruppe = r.json()["konvoi"]["id"]
    assert await _marsch(gruppe) == [(stamm.spitze, 0), (stamm.dritter, 1)]
    assert await _marsch(stamm.convoy_id) == [(stamm.schluss, 0)]
    assert any("Spitzenführer" in t for t in r.json()["hinweise"])


async def test_spitzenfuehrer_bleibt_kein_hinweis(client, stamm):  # noqa: F811
    r = await _teilen(client, stamm, stamm.schluss)
    assert r.json()["hinweise"] == []


async def test_marschbefehl_und_zeiten_kommen_mit(client, stamm):  # noqa: F811
    gruppe = await _konvoi(await _gruppe(client, stamm))
    alt = await _konvoi(stamm.convoy_id)
    for feld in ("lage", "aktiv_seit", "start_time", "fahrt_aufzeichnen", "status", "owner_id", "organization_id"):
        assert getattr(gruppe, feld) == getattr(alt, feld), feld
    assert gruppe.lage == "Eisglätte"
    assert geo.wkb_to_point(gruppe.start_point) == geo.wkb_to_point(alt.start_point) == {"lat": 48.0, "lon": 10.0}
    assert geo.wkb_to_point(gruppe.end_point) == ZIEL
    assert gruppe.share_token != alt.share_token
    assert (gruppe.name, gruppe.ziel_zufahrt_ausnahme, gruppe.auto_aktivieren) == ("Ost", False, False)
    assert gruppe.parent_convoy_id == alt.id


async def test_wegpunkte_kopiert_nicht_verschoben(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, wegpunkte=[stamm.wps[2], stamm.wps[0]])
    kopien = await _zeilen(Waypoint, gruppe, Waypoint.order_index)
    assert [(w.name, w.order_index, w.hold_duration_min) for w in kopien] == [("WP 0", 0, 0), ("WP 2", 1, 20)]
    assert kopien[1].planned_arrival == datetime(2026, 12, 28, 10)
    assert geo.waypoint_coords(kopien[1]) == {"lat": 48.0, "lon": 12.5}
    assert [w.id for w in await _zeilen(Waypoint, stamm.convoy_id, Waypoint.order_index)] == stamm.wps


async def test_wartender_vorschlag_bekommt_in_der_gruppe_seinen_platz(client, stamm):  # noqa: F811
    """Die Gruppe hat noch keine Route, an der er sich einordnen ließe — er hinge am Ende."""
    await _setzen(Waypoint, Waypoint.id == stamm.wps[3], location=geo.point_to_wkt(48.0, 11.0),
                  pending_placement=True)
    gruppe = await _gruppe(client, stamm, stamm.schluss, wegpunkte=stamm.wps)
    kopien = await _zeilen(Waypoint, gruppe, Waypoint.order_index)
    assert [w.name for w in kopien] == ["WP 0", "WP 3", "WP 1", "WP 2"]
    assert not any(w.pending_placement for w in kopien)


# ── Vorauswahl ────────────────────────────────────────────────────────────


async def _vorschlag(client, a, *fahrzeuge):  # noqa: F811
    r = await client.post(
        f"/api/convoys/{a.convoy_id}/teilen/vorschlag", json={"vehicle_ids": [str(f) for f in fahrzeuge]},
        headers=h(a.planer),
    )
    assert r.status_code == 200, r.text
    return [uuid.UUID(i) for i in r.json()["wegpunkte"]]


async def test_vorauswahl_bis_zur_position(client, stamm):  # noqa: F811
    assert await _vorschlag(client, stamm, stamm.schluss) == stamm.wps[:2]


async def test_ohne_position_nichts_vorausgewaehlt(client, stamm):  # noqa: F811
    assert await _vorschlag(client, stamm, stamm.dritter) == []
    await _gruppe(client, stamm, stamm.dritter)


async def test_vorauswahl_nachtraeglich(client, stamm):  # noqa: F811
    """Längst abgebogen: 60 km neben der Route zählt der Abzweig, nicht die nächste Stelle."""
    async with AsyncSessionLocal() as db:
        await db.execute(update(VehiclePosition).where(VehiclePosition.convoy_id == stamm.convoy_id)
                         .values(lat=48.54, lon=13.8, recorded_at=T0 + timedelta(hours=2)))
        # Nach dem letzten Punkt an der Route (12.0) geht es schräg weg von ihr.
        for i in range(1, 6):
            db.add(VehiclePositionTrail(
                convoy_id=stamm.convoy_id, vehicle_id=stamm.schluss,
                recorded_at=T0 + timedelta(minutes=10 * i), lat=48.0 + i * 0.1, lon=12.0 + i * 0.35,
            ))
        await db.commit()
    assert await _vorschlag(client, stamm, stamm.schluss) == stamm.wps[:2]


def test_gemeinsame_wegpunkte_hinterste_stelle_zaehlt():
    linie = strecke(LINIE)
    wps = [(uuid.uuid4(), 48.0, lon) for lon in (10.5, 11.5, 12.5)]
    ids = [w[0] for w in wps]
    f = konvoi_teilen.gemeinsame_wegpunkte
    assert f(linie, wps, [[(48.0, 13.0)], [(48.0, 12.0)]]) == ids[:2]
    # Weit daneben und nie an der Route: ohne eigene Stelle, das andere entscheidet.
    assert f(linie, wps, [[(48.0, 12.0)], [(49.0, 13.0)]]) == ids[:2]
    assert f(linie, wps, [[(49.0, 13.0)]]) == []
    assert f(linie, wps, []) == []
    assert f(None, wps, [[(48.0, 12.0)]]) == []


# ── Ablehnungen beim Teilen ───────────────────────────────────────────────


async def test_kein_fahrzeug_gewaehlt_oder_keines_bleibt_422(client, stamm):  # noqa: F811
    assert (await _teilen(client, stamm)).status_code == 422
    r = await _teilen(client, stamm, stamm.spitze, stamm.schluss, stamm.dritter)
    assert r.status_code == 422
    assert len(await _marsch(stamm.convoy_id)) == 3


async def test_fahrzeug_nicht_im_konvoi_409(client, stamm):  # noqa: F811
    assert (await _teilen(client, stamm, uuid.uuid4())).status_code == 409


async def test_wegpunkt_nicht_mehr_im_konvoi_409(client, stamm):  # noqa: F811
    assert (await _teilen(client, stamm, stamm.schluss, wegpunkte=[uuid.uuid4()])).status_code == 409


async def test_abgeschlossener_konvoi_409(client, stamm):  # noqa: F811
    await _setzen(Convoy, Convoy.id == stamm.convoy_id, status="completed")
    assert (await _teilen(client, stamm, stamm.schluss)).status_code == 409


async def test_gruppe_laesst_sich_nicht_teilen_409(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)
    assert (await _teilen(client, stamm, stamm.dritter, konvoi=gruppe)).status_code == 409


async def test_stamm_laesst_sich_mehrmals_teilen(client, stamm):  # noqa: F811
    await _gruppe(client, stamm, stamm.schluss)
    zweite = await _gruppe(client, stamm, stamm.dritter, name="Süd")
    assert await _marsch(zweite) == [(stamm.dritter, 0)]
    assert await _marsch(stamm.convoy_id) == [(stamm.spitze, 0)]


async def _bilanz(client, a, konvoi):  # noqa: F811
    seite = await seite_anlegen(client, a, convoys=[{"convoy_id": str(konvoi), "display_name": "X"}])
    await _setzen(PublicTracker, PublicTracker.id == uuid.UUID(seite["id"]),
                  bilanz_freigegeben_at=datetime.now(timezone.utc))


async def test_freigegebene_bilanz_409(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss)
    await _bilanz(client, stamm, stamm.convoy_id)
    r = await _teilen(client, stamm, stamm.dritter)
    assert r.status_code == 409 and "Bilanz" in r.json()["detail"]
    for von, fahrzeug, nach in (
        (gruppe, stamm.schluss, stamm.convoy_id), (stamm.convoy_id, stamm.dritter, gruppe),
    ):
        r = await _verschieben(client, stamm, von, fahrzeug, nach)
        assert r.status_code == 409 and "Bilanz" in r.json()["detail"]


async def test_abgelaufener_plan_402(client, stamm, monkeypatch):  # noqa: F811
    from app.config import settings

    monkeypatch.setattr(settings, "instance_mode", "hosting")
    async with AsyncSessionLocal() as db:
        db.add(OrganizationPlan(
            organization_id=stamm.org_id, plan="einsatz", valid_until=date.today() - timedelta(days=60),
        ))
        await db.commit()
    assert (await _teilen(client, stamm, stamm.schluss)).status_code == 402


async def test_beobachter_403(client, stamm):  # noqa: F811
    assert (await _teilen(client, stamm, stamm.schluss, token=stamm.beobachter)).status_code == 403
    gruppe = await _gruppe(client, stamm)
    r = await _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id, token=stamm.beobachter)
    assert r.status_code == 403


async def test_doppelter_klick(client, stamm):  # noqa: F811
    antworten = await asyncio.gather(*(_teilen(client, stamm, stamm.schluss) for _ in range(2)))
    assert sorted(r.status_code for r in antworten) == [201, 409], [r.text for r in antworten]
    async with AsyncSessionLocal() as db:
        assert len(await gruppen.familie(db, stamm.convoy_id)) == 2


async def test_laufender_frame_und_teilen_kein_deadlock(client, stamm):  # noqa: F811
    """Der Frame hält sein Fahrzeug und braucht für die Position noch den Stamm."""
    async with AsyncSessionLocal() as db:
        await gruppen.konvoi_des_fahrzeugs(db, stamm.convoy_id, stamm.dritter, sperren=True)
        teilt = asyncio.create_task(_teilen(client, stamm, stamm.dritter))
        await wartet(teilt)
        db.add(VehiclePosition(convoy_id=stamm.convoy_id, vehicle_id=stamm.dritter, lat=48, lon=12, recorded_at=T0))
        await asyncio.wait_for(db.commit(), 5)
    r = await asyncio.wait_for(teilt, 5)
    assert r.status_code == 201, r.text
    assert len(await _zeilen(VehiclePosition, uuid.UUID(r.json()["konvoi"]["id"]))) == 1


async def test_ziel_ausserhalb_des_kartengebiets(client, stamm, monkeypatch):  # noqa: F811
    from app.api.routes import kartengebiet

    geprueft = []

    async def nein(db, org_id, punkte, *, streng):
        from fastapi import HTTPException

        geprueft.extend(name for name, *_ in punkte)
        assert streng is False
        raise HTTPException(422, "Außerhalb")

    monkeypatch.setattr(kartengebiet, "durchsetzen", nein)
    r = await _teilen(client, stamm, stamm.schluss)
    assert (r.status_code, r.json()["detail"]) == (422, "Außerhalb")
    assert geprueft == ["Der Startpunkt", "Das Ziel"]


# ── Verschieben ───────────────────────────────────────────────────────────


async def test_zurueckschieben(client, stamm):  # noqa: F811
    await _setzen(ConvoyVehicle, (ConvoyVehicle.vehicle_id == stamm.schluss), position=2)
    await _setzen(ConvoyVehicle, (ConvoyVehicle.vehicle_id == stamm.dritter), position=1)
    vorher = await _marsch(stamm.convoy_id)
    gruppe = await _gruppe(client, stamm)
    neu = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        db.add(VehiclePositionTrail(convoy_id=gruppe, vehicle_id=stamm.schluss, recorded_at=neu, lat=48.4, lon=12.9))
        db.add(FahrtPunkt(convoy_id=gruppe, vehicle_id=stamm.schluss, fahrzeug_name="LKW 12",
                          recorded_at=neu, lat=48.4, lon=12.9))
        await db.execute(update(VehiclePosition).where(VehiclePosition.convoy_id == gruppe)
                         .values(lat=48.4, recorded_at=neu))
        await db.commit()

    r = await _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id)
    assert r.status_code == 200, r.text
    assert r.json() == {"hinweise": []}
    assert await _marsch(stamm.convoy_id) == vorher
    assert await _marsch(gruppe) == []
    for modell in (VehiclePositionTrail, FahrtPunkt):
        zeiten = [z.recorded_at for z in await _zeilen(modell, stamm.convoy_id, modell.recorded_at)]
        assert len(zeiten) == 5 and zeiten[-1] == neu
    assert len(await _zeilen(FahrtPlan, stamm.convoy_id)) == 1
    (pos,) = await _zeilen(VehiclePosition, stamm.convoy_id)
    assert pos.lat == 48.4
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.org_id == stamm.org_id, AuditLog.action == "convoy.fahrzeug_verschoben",
        )) == 1


@pytest.mark.parametrize("im_ziel_juenger", [True, False])
async def test_verschieben_mit_liegengebliebener_position_im_ziel(client, stamm, im_ziel_juenger):  # noqa: F811
    """Ein aus dem Konvoi genommenes Fahrzeug lässt seine Position liegen — die jüngere gilt."""
    gruppe = await _gruppe(client, stamm)
    alt = T0 + timedelta(hours=1 if im_ziel_juenger else -1)
    async with AsyncSessionLocal() as db:
        db.add(VehiclePosition(convoy_id=stamm.convoy_id, vehicle_id=stamm.schluss, lat=1, lon=1, recorded_at=alt))
        await db.commit()
    r = await _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id)
    assert r.status_code == 200, r.text
    (pos,) = await _zeilen(VehiclePosition, stamm.convoy_id)
    assert pos.recorded_at == max(alt, T0)
    assert await _zeilen(VehiclePosition, gruppe) == []


async def test_verschieben_nennt_spitzenfuehrer(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    r = await _verschieben(client, stamm, stamm.convoy_id, stamm.spitze, gruppe)
    assert any("Spitzenführer" in t for t in r.json()["hinweise"])
    assert await _marsch(stamm.convoy_id) == [(stamm.dritter, 0)]
    assert await _marsch(gruppe) == [(stamm.schluss, 0), (stamm.spitze, 1)]


async def test_verschieben_ausserhalb_der_familie_404(client, stamm):  # noqa: F811
    r = await client.post(f"/api/convoys/{stamm.convoy_id}/sub-convoys", json={"name": "Unter"},
                          headers=h(stamm.planer))
    for nach in (r.json()["id"], uuid.uuid4()):
        r = await _verschieben(client, stamm, stamm.convoy_id, stamm.schluss, nach)
        assert r.status_code == 404


async def test_verschieben_fahrzeug_steht_nicht_mehr_dort_409(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    assert (await _verschieben(client, stamm, stamm.convoy_id, stamm.schluss, gruppe)).status_code == 409


@pytest.mark.parametrize("welcher", ["stamm", "gruppe"])
async def test_verschieben_abgeschlossen_409(client, stamm, welcher):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    zu = stamm.convoy_id if welcher == "stamm" else gruppe
    await _setzen(Convoy, Convoy.id == zu, status="completed")
    r = await _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id)
    assert r.status_code == 409 and "erst wieder aktivieren" in r.json()["detail"]


async def test_ein_zeitpunkt_nach_dem_warten(client, stamm):  # noqa: F811
    """Bis zum Umzug zählt ein Halt zum Stamm (Aktionsseite). Zählte der Beginn der Transaktion,
    fielen die Meldungen, auf die das Teilen wartete, auf die falsche Seite."""
    async def warten_lassen(aufruf):
        async with AsyncSessionLocal() as db:
            await gruppen.sperren(db, stamm.convoy_id)
            laeuft = asyncio.create_task(aufruf)
            await wartet(laeuft)
            frei = datetime.now(timezone.utc)
            await db.commit()
        r = await laeuft
        assert r.status_code < 300, r.text
        return frei, r

    frei, r = await warten_lassen(_teilen(client, stamm, stamm.schluss))
    gruppe = uuid.UUID(r.json()["konvoi"]["id"])
    (cv,) = await _zeilen(ConvoyVehicle, gruppe)
    assert cv.umgezogen_at == (await _konvoi(gruppe)).geteilt_at >= frei

    frei, _ = await warten_lassen(_verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id))
    assert [cv.umgezogen_at >= frei for cv in await _zeilen(ConvoyVehicle, stamm.convoy_id) if cv.umgezogen_at] == [True]


async def test_angaben_aendern_waehrend_des_teilens_404(client, stamm):  # noqa: F811
    async with AsyncSessionLocal() as db:
        await konvoi_teilen.teilen(
            db, stamm.convoy_id, name="Ost", ziel=(48.5, 13.0), vehicle_ids=[stamm.schluss], wegpunkt_ids=[],
        )
        aendern = asyncio.create_task(client.patch(
            f"/api/convoys/{stamm.convoy_id}/vehicles/{stamm.schluss}", json={"mobile_phone": "1"},
            headers=h(stamm.planer),
        ))
        await wartet(aendern)
        await db.commit()
    assert (await aendern).status_code == 404


# ── Ein Fahrzeug, ein Konvoi der Familie ──────────────────────────────────


async def _dazu(client, a, konvoi, fahrzeug):  # noqa: F811
    return await client.post(f"/api/convoys/{konvoi}/vehicles", json={"vehicle_id": str(fahrzeug)},
                             headers=h(a.planer))


async def test_hinzufuegen_was_schon_in_der_familie_steht_409(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    for konvoi, fahrzeug in ((stamm.convoy_id, stamm.schluss), (gruppe, stamm.spitze)):
        r = await _dazu(client, stamm, konvoi, fahrzeug)
        assert r.status_code == 409 and "erschieben" in r.json()["detail"]


async def test_hinzufuegen_in_gewoehnlichen_unterkonvoi_geht_weiter(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    r = await client.post(f"/api/convoys/{gruppe}/sub-convoys", json={"name": "Unter"}, headers=h(stamm.planer))
    assert r.status_code == 201 and r.json()["geteilt_at"] is None
    assert (await _dazu(client, stamm, r.json()["id"], stamm.schluss)).status_code == 201


async def test_hinzufuegen_gleichzeitig_in_stamm_und_gruppe(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == stamm.dritter))
        await db.commit()
    antworten = await asyncio.gather(
        *(_dazu(client, stamm, k, stamm.dritter) for k in (stamm.convoy_id, gruppe, stamm.convoy_id, gruppe))
    )
    assert sorted(r.status_code for r in antworten) == [201, 409, 409, 409]


async def test_hinzufuegen_wartet_auf_das_teilen(client, stamm):  # noqa: F811
    async with AsyncSessionLocal() as db:
        ergebnis = await konvoi_teilen.teilen(
            db, stamm.convoy_id, name="Ost", ziel=(48.5, 13.0), vehicle_ids=[stamm.schluss], wegpunkt_ids=[],
        )
        dazu = asyncio.create_task(_dazu(client, stamm, stamm.convoy_id, stamm.schluss))
        await wartet(dazu)
        await db.commit()
    assert (await dazu).status_code == 409
    assert await _marsch(ergebnis.konvoi_id) == [(stamm.schluss, 0)]


async def _punkt(org_id):
    async with AsyncSessionLocal() as db:
        punkt, _ = await wiederherstellung.punkt_anlegen(
            db, await db.get(Organization, org_id), anlass="manuell", von=None)
        await db.commit()
        return punkt.id


async def _zurueckholen(a, punkt, konvoi=None, fahrzeug=None):
    async with AsyncSessionLocal() as db:
        return await wiederherstellung_lauf.wiederherstellen(
            db, await db.get(Organization, a.org_id), punkt,
            konvois=[k for k in [konvoi] if k], fahrzeuge=[f for f in [fahrzeug] if f],
            admin=await db.get(User, a.users[0]), request=None,
        )


async def test_wiederherstellen_laesst_doppelte_zuordnung_aus(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)
    punkt = await _punkt(stamm.org_id)
    assert (await _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id)).status_code == 200
    r = await client.delete(f"/api/convoys/{gruppe}", headers=h(stamm.admin))
    assert r.status_code == 204, r.text
    assert gruppen.stamm(str(gruppe)) == str(gruppe)

    ergebnis = await _zurueckholen(stamm, punkt, gruppe)
    assert {v for v, _ in await _marsch(gruppe)} == {stamm.dritter}
    assert any("LKW 12" in t and "steht schon" in t for t in ergebnis.hinweise)
    # Wieder eine Gruppe, auch im Speicher (Belegung und Quittungen laufen unter dem Stamm).
    assert gruppen.stamm(str(gruppe)) == str(stamm.convoy_id)


async def test_wiederherstellen_ohne_stamm_ist_keine_gruppe(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _setzen(Convoy, Convoy.organization_id == stamm.org_id, status="planning")
    punkt = await _punkt(stamm.org_id)
    for konvoi in (gruppe, stamm.convoy_id):
        assert (await client.delete(f"/api/convoys/{konvoi}", headers=h(stamm.admin))).status_code == 204
    await _zurueckholen(stamm, punkt, gruppe)
    assert gruppen.stamm(str(gruppe)) == str(gruppe)
    assert (await _konvoi(gruppe)).parent_convoy_id is None
    r = await client.get(f"/api/convoys/{gruppe}", headers=h(stamm.planer))
    assert r.json()["geteilt_at"] is None


async def test_fahrzeug_zurueckholen_wartet_auf_den_zielkonvoi(client, stamm):  # noqa: F811
    """Sonst stünde es doppelt in der Marschfolge oder in zwei Konvois der Familie."""
    await _setzen(Convoy, Convoy.id == stamm.convoy_id, status="planning")
    gruppe = await _gruppe(client, stamm, stamm.schluss)
    assert (await _verschieben(client, stamm, stamm.convoy_id, stamm.dritter, gruppe)).status_code == 200
    punkt = await _punkt(stamm.org_id)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == stamm.dritter))
        await db.execute(delete(Vehicle).where(Vehicle.id == stamm.dritter))
        await db.commit()
    async with AsyncSessionLocal() as db:
        await gruppen.sperren(db, stamm.convoy_id)
        zurueck = asyncio.create_task(_zurueckholen(stamm, punkt, fahrzeug=stamm.dritter))
        await wartet(zurueck)
        await konvoi_teilen.verschieben(db, stamm.convoy_id, stamm.spitze, gruppe)
        await db.commit()
    await asyncio.wait_for(zurueck, 5)
    assert await _marsch(gruppe) == [(stamm.schluss, 0), (stamm.spitze, 1), (stamm.dritter, 2)]


async def test_teilen_waehrend_der_wiederherstellung_kein_deadlock(client, stamm):  # noqa: F811
    """Beide brauchen Stamm und Organisation: die Gruppe anzulegen fasst per Fremdschlüssel
    die Organisationszeile an, die die Wiederherstellung sperrt."""
    gruppe = await _gruppe(client, stamm)
    punkt = await _punkt(stamm.org_id)
    assert (await client.delete(f"/api/convoys/{gruppe}", headers=h(stamm.admin))).status_code == 204
    async with AsyncSessionLocal() as db:
        await gruppen.sperren(db, stamm.convoy_id)
        zurueck = asyncio.create_task(_zurueckholen(stamm, punkt, gruppe))
        await wartet(zurueck)
        await asyncio.wait_for(konvoi_teilen.teilen(
            db, stamm.convoy_id, name="Süd", ziel=(48.5, 13.0), vehicle_ids=[stamm.dritter], wegpunkt_ids=[],
        ), 5)
        await db.commit()
    await asyncio.wait_for(zurueck, 5)


# ── Löschen und Aktionsseite ──────────────────────────────────────────────


@pytest.mark.parametrize("status", ["active", "running"])
async def test_stamm_loeschen_mit_laufender_gruppe_409(client, stamm, status):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _setzen(Convoy, Convoy.id == gruppe, status=status)
    r = await client.delete(f"/api/convoys/{stamm.convoy_id}", headers=h(stamm.admin))
    assert r.status_code == 409 and "Ost" in r.json()["detail"]
    await _setzen(Convoy, Convoy.id == gruppe, status="completed")
    assert (await client.delete(f"/api/convoys/{stamm.convoy_id}", headers=h(stamm.admin))).status_code == 204


async def test_stamm_loeschen_gruppe_auf_aktionsseite_409(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _setzen(Convoy, Convoy.id == gruppe, status="completed")
    await seite_anlegen(client, stamm, convoys=[{"convoy_id": str(gruppe), "display_name": "Ost"}])
    r = await client.delete(f"/api/convoys/{stamm.convoy_id}", headers=h(stamm.admin))
    assert r.status_code == 409 and "Aktionsseite" in r.json()["detail"]


async def test_gruppe_und_stamm_auf_derselben_seite_409(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    seite = await seite_anlegen(client, stamm)
    body = {
        "title": "T", "theme": "neutral", "delay_minutes": 120,
        "convoys": [{"convoy_id": str(k), "display_name": "X"} for k in (stamm.convoy_id, gruppe)],
    }
    assert (await client.put(
        f"/api/org/aktionsseiten/{seite['id']}", json=body, headers=h(stamm.admin))).status_code == 409
    body["convoys"].pop(0)
    assert (await client.post("/api/org/aktionsseiten", json=body, headers=h(stamm.admin))).status_code == 201
