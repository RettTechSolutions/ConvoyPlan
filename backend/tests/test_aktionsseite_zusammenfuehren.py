"""Aktionsseite nach dem Zusammenführen: Nichts kippt, was schon gezeigt war.

Der Fall aus dem Dezember: gemeinsam bis zum Abzweig, die Spitze fährt mit der Gruppe nach
Norden, der Rest zum Ziel im Osten; sie treffen sich wieder am Abzweig.
"""
import uuid

import pytest
from sqlalchemy import delete, select, update

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy, PublicTrackerPost, VehiclePositionTrail
from app.models.route import Route
from app.models.zusammenfuehrung import GruppenFahrt, Zusammenfuehrung
from app.services import aktionsseite as a
from app.services import aktionsseite_korrektur, konvoi_zusammenfuehren
from app.services import geometry as geo
from app.services.positionsverlauf import abstand_m
from tests.aktionsseite_bilanz_fixtures import beitrag
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_aktionsseite_teilung import (  # noqa: F401
    START,
    _seite,
    _sql,
    fahrt,
    halt,
    m,
    nachtragen,
    nutz,
    orte,
    teilen,
    verlauf,
    weg,
)
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401

ABZWEIG, OSTEN, NORDEN = (48.0, 12.0), (48.0, 13.0), (48.5, 12.0)
ROUTE_NORD = [(10.0, 48.0), (12.0, 48.0), (12.0, 48.5)]
GETEILT, TREFF, WANN, WEITER = 200, 520, 560, 600


async def zusammen(f, minuten, gruppe, **wie):
    async with AsyncSessionLocal() as db:
        await konvoi_zusammenfuehren.zusammenfuehren(db, gruppe, **wie)
        await db.commit()
    w = m(minuten)
    neu = select(Zusammenfuehrung.id).where(Zusammenfuehrung.gruppe_id == gruppe).order_by(
        Zusammenfuehrung.wann.desc()).limit(1).scalar_subquery()
    zurueck = select(GruppenFahrt.vehicle_id).where(GruppenFahrt.zusammenfuehrung_id == neu)
    await _sql(
        update(ConvoyVehicle).where(
            ConvoyVehicle.convoy_id == f.convoy_id, ConvoyVehicle.vehicle_id.in_(zurueck)).values(umgezogen_at=w),
        update(GruppenFahrt).where(GruppenFahrt.zusammenfuehrung_id == neu).values(bis=w),
        update(Convoy).where(Convoy.id == gruppe, Convoy.zusammengefuehrt_at.is_not(None))
        .values(zusammengefuehrt_at=w, abgeschlossen_at=w),
        update(Zusammenfuehrung).where(Zusammenfuehrung.id == neu).values(wann=w)
        .execution_options(synchronize_session=False),
    )


async def neue_route(f, *punkte):
    await _sql(update(Route).where(Route.convoy_id == f.convoy_id).values(
        distance_m=700_000,
        geometry="SRID=4326;LINESTRING(" + ", ".join(f"{lon} {lat}" for lat, lon in punkte) + ")",
    ))


def gemeinsam(f):
    """Alle drei bis zum Abzweig, einer hinter dem anderen."""
    return [p for i, v in enumerate((f.spitze, f.schluss, f.dritter)) for p in weg(v, 10 + i, START, ABZWEIG)]


def nach_norden(v, i=0):
    """Ab dem Abzweig (Minute 159) nach Norden, dort bis 440, zurück zum Abzweig bis ``WEITER``."""
    return (weg(v, 161 + i, ABZWEIG, NORDEN) + halt(v, 218 + i, 440, NORDEN)
            + weg(v, 442 + i, NORDEN, ABZWEIG) + halt(v, 500 + i, WEITER, ABZWEIG))


def nach_osten(v, i=0):
    return (weg(v, 161 + i, ABZWEIG, OSTEN) + halt(v, 237 + i, 430, OSTEN)
            + weg(v, 432 + i, OSTEN, ABZWEIG) + halt(v, 508 + i, WEITER, ABZWEIG))


def heim(v, i=0):
    return weg(v, WEITER + 2 + i, ABZWEIG, START)


@pytest.fixture
async def reise(fahrt):  # noqa: F811
    """Spitze und Dritter im Norden, der Schließende im Osten am Ziel des Stamms; Stand Minute 555. Die Seite verzögert zwei Stunden."""
    f = fahrt
    await _sql(update(Convoy).where(Convoy.id == f.convoy_id).values(end_point=geo.point_to_wkt(*OSTEN)))
    await neue_route(f, START, ABZWEIG, OSTEN)
    await verlauf(f, gemeinsam(f))
    f.gruppe = await teilen(f, GETEILT, f.spitze, f.dritter, ziel=NORDEN, route=ROUTE_NORD)

    def bis(punkte, minute):
        return [p for p in punkte if p[1] <= m(minute)]

    f.nord = lambda bis_: bis(nach_norden(f.spitze) + nach_norden(f.dritter, 1), bis_)
    f.ost = lambda bis_: bis(nach_osten(f.schluss), bis_)
    await nachtragen(f.gruppe, f.nord(WANN - 1))
    await nachtragen(f.convoy_id, f.ost(WANN - 1))
    return f


async def danach(f, bis=2000, **wie):
    """Zusammengeführt am Abzweig, dann gemeinsam heim."""
    await zusammen(f, WANN, f.gruppe, **{"ziel": "start", **wie})
    await neue_route(f, START, ABZWEIG, OSTEN, ABZWEIG, START)
    rest = [p for p in f.nord(9999) + f.ost(9999) + heim(f.spitze) + heim(f.dritter, 1) + heim(f.schluss, 2)
            if m(WANN - 1) < p[1] <= m(bis)]
    await nachtragen(f.convoy_id, rest)


def nahe(punkte, ort) -> float:
    return min(abstand_m(lat, lon, *ort) for lon, lat in punkte)


async def test_vor_der_stichzeit_aendert_sich_nichts(reise):
    await beitrag(reise.seite, reise.gruppe, m(300))
    await beitrag(reise.seite, reise.convoy_id, m(300))
    vorher = await nutz(reise, WANN)
    assert [k["vehicles"] for k in vorher] == [1, 2]
    await zusammen(reise, WANN, reise.gruppe, ziel="start")
    await neue_route(reise, START, ABZWEIG, OSTEN, ABZWEIG, START)
    nachher = await nutz(reise, WANN)
    for alt, neu in zip(vorher, nachher, strict=True):
        assert {k: v for k, v in neu.items() if v != alt[k]} == {}


async def test_gruppe_behaelt_linie_und_fahrzeuge(reise):
    await danach(reise)
    for minute in (WANN + 121, WANN + 300, 2000):
        s, g = await nutz(reise, minute)
        assert (g["status"], g["merged"], g["vehicles"]) == ("pause", True, 2), minute
        assert (s["merged"], s["vehicles"]) == (False, 3)
        assert nahe(g["trail"], NORDEN) < 1000 and nahe(g["trail"], START) < 1000
        # Sie endet vor dem Halt am Treffpunkt und fährt nicht mit heim.
        assert abstand_m(g["trail"][-1][1], g["trail"][-1][0], *ABZWEIG) >= a.LINIE_ABSTAND_ZUM_HALT_M
        assert g["trail"][-1][1] > 48.05


async def test_treffpunkt_ein_ort(reise):
    await danach(reise, bis=WEITER)
    s, g = await nutz(reise, WANN + 130)
    assert (s["status"], g["status"]) == ("pause", "pause")
    assert len(orte([s, g])) == 1


async def test_stamm_ohne_den_abstecher(reise):
    """Die Spitze vertritt den Stamm wieder. Bis Osten zählt der Schließende, der dort war."""
    await danach(reise)
    s, _ = await nutz(reise, 820)
    assert s["status"] == "unterwegs"
    assert nahe(s["trail"], OSTEN) < 1000 and nahe(s["trail"], START) < 1000
    assert all(lat < 48.01 for _, lat in s["trail"])
    assert s["holes"] == []


async def test_halt_und_foto_am_alten_ziel_bleiben(reise):
    foto, _ = await beitrag(reise.seite, reise.convoy_id, m(300))
    vorher = (await nutz(reise, 420))[0]
    assert vorher["status"] == "angekommen"
    [post] = vorher["posts"]
    await danach(reise)
    s, _ = await nutz(reise, 820)
    assert [p["position"] for p in s["posts"] if p["id"] == foto] == [post["position"]]


async def test_zusammengefuehrt_waehrend_der_stamm_noch_am_ziel_steht(reise):
    """Das neue Ziel gilt, der Stamm steht aber noch am alten: gleicher Ort, Foto bleibt."""
    await beitrag(reise.seite, reise.convoy_id, m(250))
    vorher = (await nutz(reise, 385))[0]
    assert vorher["status"] == "angekommen" and vorher["posts"]
    await zusammen(reise, 255, reise.gruppe, ziel="start")
    await neue_route(reise, START, ABZWEIG, OSTEN, ABZWEIG, START)
    s = (await nutz(reise, 385))[0]
    assert (s["status"], s["position"], s["posts"]) == ("pause", vorher["position"], vorher["posts"])


@pytest.mark.parametrize("genau", [True, False])
async def test_eigener_zielpunkt_danach_geaendert(reise, genau):
    """Der Admin setzt den Zielpunkt des Stamms nach dem Zusammenführen auf den Start."""
    await _sql(
        update(PublicTracker).where(PublicTracker.id == uuid.UUID(reise.seite["id"]))
        .values(show_destination=True, destination_exact=genau),
        update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.convoy_id)
        .values(destination_lat=OSTEN[0], destination_lon=OSTEN[1]),
    )
    await beitrag(reise.seite, reise.convoy_id, m(300))
    vorher = (await nutz(reise, 420))[0]
    await danach(reise)
    await _sql(update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.convoy_id)
               .values(destination_lat=START[0], destination_lon=START[1]))
    s = (await nutz(reise, WANN + 30))[0]
    assert s["destination_point"] == vorher["destination_point"]
    s = (await nutz(reise, 820))[0]
    assert s["destination_point"] != vorher["destination_point"]
    assert s["posts"][0]["position"] == vorher["posts"][0]["position"]
    # Was der Admin ganz herausnimmt, ist auch für das alte Ziel weg.
    await _sql(update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.convoy_id)
               .values(destination_lat=None, destination_lon=None))
    s = (await nutz(reise, 820))[0]
    assert s["posts"][0]["position"] == dict(zip(("lat", "lon"), a.vergroebern(*OSTEN)))


async def test_foto_vom_treffpunkt_kommt_nach_der_abfahrt(reise):
    foto, _ = await beitrag(reise.seite, reise.gruppe, m(530))
    await danach(reise)
    assert (await nutz(reise, WANN + 130))[1]["posts"] == []
    s, g = await nutz(reise, 800)
    assert [p["id"] for p in g["posts"]] == [foto]
    # Auf der Seite versetzt; die Presse sieht beim Richten den Treffpunkt selbst.
    async with AsyncSessionLocal() as db:
        seite = await _seite(db, reise)
        p = await db.scalar(select(PublicTrackerPost).where(PublicTrackerPost.public_id == foto))
        st = (await aktionsseite_korrektur.strecken(db, seite, p, m(800)))[0]
    assert (st.convoy_id, st.aktuell.lat, st.aktuell.lon) == (reise.gruppe, *ABZWEIG)
    assert g["posts"][0]["position"]["lon"] != ABZWEIG[1]


async def test_nur_einer_kommt_zurueck(reise):
    """Der Dritte bleibt liegen: Die Gruppe geht mit ihm weiter, gezählt wird sie mit beiden."""
    await zusammen(reise, WANN, reise.gruppe, vehicle_ids=[reise.spitze])
    await nachtragen(reise.convoy_id, [p for p in heim(reise.spitze) + heim(reise.schluss, 1)])
    await nachtragen(reise.gruppe, halt(reise.dritter, WANN, 900, ABZWEIG))
    s, g = await nutz(reise, 800)
    assert (s["status"], s["vehicles"], s["merged"]) == ("unterwegs", 2, False)
    assert (g["status"], g["vehicles"], g["merged"]) == ("pause", 2, False)
    assert nahe(g["trail"], NORDEN) < 1000
    assert all(lat < 48.01 for _, lat in s["trail"])


async def test_unterwegs_zusammengefuehrt_die_linie_endet_dort(reise):
    """Ohne Halt am Treffpunkt: Die Linie bleibt, wo die Seite sie zeigte."""
    await zusammen(reise, 470, reise.gruppe)
    s, g = await nutz(reise, 600)
    assert (g["status"], g["merged"]) == ("pause", True)
    assert 48.2 < g["trail"][-1][1] < 48.45


async def test_strecke_fuer_den_foto_link(reise):
    await danach(reise)
    async with AsyncSessionLocal() as db:
        im_stamm = await a.verlauf_des_vertreters(db, reise.convoy_id, m(900))
        in_gruppe = await a.verlauf_des_vertreters(db, reise.gruppe, m(900))
    assert max(lat for _, lat, _ in im_stamm) < 48.01 and max(lon for *_, lon in im_stamm) > 12.98
    assert max(lat for _, lat, _ in in_gruppe) > 48.45


async def test_zweite_teilung_auf_dem_rueckweg(reise):
    """Nach dem Zusammenführen noch einmal geteilt: beide Abstecher bleiben, wo sie waren."""
    await danach(reise, bis=WEITER)
    zweite = await teilen(reise, 610, reise.dritter, ziel=(47.5, 11.0), route=[(10, 48), (12, 48), (11, 47.5)])
    await nachtragen(reise.convoy_id, heim(reise.spitze) + heim(reise.schluss, 2))
    await nachtragen(zweite, weg(reise.dritter, 612, ABZWEIG, (47.5, 11.0)))
    s, g, z = await nutz(reise, 780)
    assert [k["vehicles"] for k in (s, g, z)] == [2, 2, 1]
    assert (g["merged"], z["status"]) == (True, "unterwegs")
    assert nahe(g["trail"], NORDEN) < 1000
    assert all(lat < 48.01 for _, lat in s["trail"])
    # Der Dritte fuhr wirklich über den Norden; seine neue Gruppe zeigt, wo er war.
    assert nahe(z["trail"], NORDEN) < 1000 and z["trail"][-1][1] < 48.0


@pytest.mark.parametrize("still", [True, False])
async def test_spaet_geteilt_und_die_anderen_schweigen(fahrt, still):  # noqa: F811
    """Abgebogen bei 160, geteilt erst bei 440; der Schließende sendet seit der Ankunft im Osten nicht mehr."""
    f = fahrt
    await _sql(update(Convoy).where(Convoy.id == f.convoy_id).values(end_point=geo.point_to_wkt(*OSTEN)))
    await neue_route(f, START, ABZWEIG, OSTEN)
    nord = nach_norden(f.spitze) + nach_norden(f.dritter, 1)
    ost = [p for p in nach_osten(f.schluss) if not still or p[1] <= m(300) or p[1] >= m(570)]
    await verlauf(f, gemeinsam(f) + [p for p in nord + ost if p[1] <= m(439)])
    f.gruppe = await teilen(f, 440, f.spitze, f.dritter, ziel=NORDEN, route=ROUTE_NORD)
    await nachtragen(f.gruppe, [p for p in nord if m(439) < p[1] < m(WANN)])
    await nachtragen(f.convoy_id, [p for p in ost if m(439) < p[1] < m(WANN)])
    await zusammen(f, WANN, f.gruppe, ziel="start")
    await neue_route(f, START, ABZWEIG, OSTEN, ABZWEIG, START)
    await nachtragen(f.convoy_id, [
        p for p in nord + ost + heim(f.spitze) + heim(f.dritter, 1) + heim(f.schluss, 2) if p[1] >= m(WANN)
    ])
    for minute in (820, 1000):
        s, g = await nutz(f, minute)
        assert nahe(s["trail"], OSTEN) < 1000 and nahe(s["trail"], START) < 1000
        assert all(lat < 48.01 for _, lat in s["trail"])
        assert nahe(g["trail"], NORDEN) < 1000


async def test_der_liegengebliebene_sendet_nicht(reise):
    """Dann vertreten die Zurückgekehrten die Gruppe: Ihre Linie verschwindet nicht."""
    await _sql(delete(VehiclePositionTrail).where(VehiclePositionTrail.vehicle_id == reise.dritter))
    await zusammen(reise, WANN, reise.gruppe, vehicle_ids=[reise.spitze])
    await nachtragen(reise.convoy_id, heim(reise.spitze) + heim(reise.schluss, 1))
    _, g = await nutz(reise, 800)
    assert g["status"] == "pause" and g["position"] and nahe(g["trail"], NORDEN) < 1000
    assert g["trail"][-1][1] > 48.05
    await zusammen(reise, 900, reise.gruppe)
    _, g = await nutz(reise, 1100)
    assert g["merged"] and nahe(g["trail"], NORDEN) < 1000


async def test_loeschen_nach_teilweiser_rueckkehr(reise, client):  # noqa: F811
    await zusammen(reise, WANN, reise.gruppe, vehicle_ids=[reise.spitze])
    r = await client.delete(f"/api/convoys/{reise.gruppe}", headers=h(reise.admin))
    assert r.status_code == 409 and "Aktionsseite" in r.json()["detail"]


async def test_ohne_andere_im_stamm_bleibt_es_ein_loch(reise):
    """Der Schließende sendete nie: Dann fehlt das Stück, der Norden steht trotzdem nicht im Stamm."""
    await danach(reise)
    await _sql(delete(VehiclePositionTrail).where(VehiclePositionTrail.vehicle_id == reise.schluss))
    s, _ = await nutz(reise, 820)
    assert nahe(s["trail"], NORDEN) > 10_000 and s["position"]["lat"] == 48.0


def test_jeder_war_einmal_fort():
    """Erst war der eine fort, dann der andere: Jeder nimmt für seine Zeit den Weg des anderen."""
    def spur(fort):
        return [a.Punkt(m(i), 49.0 if fort[0] <= i < fort[1] else 48.0, 10 + i / 100) for i in range(400)]

    zeiten = [(50, 100), (200, 260)]
    k = [a.Kandidat(i == 0, i, spur(z)) for i, z in enumerate(zeiten)]
    raus = a.ohne_abstecher_der_gruppe(k, [[(m(x), m(y))] for x, y in zeiten])
    for x, alt in zip(raus, k):
        assert {p.lat for p in x.punkte} == {48.0} and len(x.punkte) == 400 and x.echt == alt.punkte


def test_beide_kommen_nie_an():
    """Zusammengeführt, aber jeder blieb, wo er war: kein endloses Hin und Her."""
    k = [a.Kandidat(i == 0, i, [a.Punkt(m(t), 48.0 + i, 10.0) for t in range(400)]) for i in range(2)]
    raus = a.ohne_abstecher_der_gruppe(k, [[(m(50), m(100))], [(m(200), m(260))]])
    assert all(len({p.lat for p in x.punkte}) == 1 and len(x.punkte) >= 340 for x in raus)
