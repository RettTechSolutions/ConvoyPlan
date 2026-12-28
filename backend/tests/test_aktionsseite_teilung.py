"""Aktionsseite nach dem Teilen eines Konvois: gemeinsame Halte bleiben an einem Ort.

Zwei Parkplätze für denselben Halt grenzten ihn ein. Deshalb steht hier fast überall
derselbe Vergleich: was die Seite **vor** dem Teilen zeigte gegen das, was Stamm und
Gruppe danach zeigen — gerechnet wird mit ``nutzlast``, wie es hinausgeht.
"""
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy, PublicTrackerPost, VehiclePositionTrail
from app.models.route import Route
from app.services import aktionsseite as a
from app.services import aktionsseite_bilanz, aktionsseite_korrektur, gruppen, konvoi_teilen
from app.services import geometry as geo
from app.services.positionsverlauf import abstand_m
from tests.aktionsseite_bilanz_fixtures import beitrag
from tests.aktionsseite_fixtures import aktion, client, reset_db_engine, seite_anlegen  # noqa: F401
from tests.aktionsseite_fixtures import verlauf as eintragen
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401

T0 = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
# Weicht überall ein wenig vom Stamm ab: Ein Parkplatz auf ihr liegt nie auf seiner.
ROUTE_GRUPPE = [(10.0, 48.0), (10.5, 48.02), (11.2, 48.0), (12.0, 48.3), (13.0, 48.5)]


def m(minuten: float) -> datetime:
    return T0 + timedelta(minutes=minuten)


def weg(fahrzeug, ab, von, nach, tempo=1.0):
    """Gerade von ``von`` nach ``nach`` (lat, lon), ein Punkt je Minute mit gut ``tempo`` km."""
    n = max(round(abstand_m(*von, *nach) / 1000 / tempo), 1)
    return [
        (fahrzeug, m(ab + i), von[0] + (nach[0] - von[0]) * i / n, von[1] + (nach[1] - von[1]) * i / n)
        for i in range(n + 1)
    ]


def halt(fahrzeug, ab, bis, ort):
    return [(fahrzeug, m(t), *ort) for t in range(ab, bis + 1, 5)]


async def nachtragen(konvoi, punkte):
    """Wo sich Fahrt und Halt berühren, gilt der erste Punkt."""
    je = {}
    for v, t, *ort in punkte:
        je.setdefault((v, t), ort)
    await eintragen(SimpleNamespace(convoy_id=konvoi), [(*k, *ort) for k, ort in je.items()])


async def verlauf(f, punkte):
    await nachtragen(f.convoy_id, punkte)


async def _sql(*anweisungen):
    async with AsyncSessionLocal() as db:
        for x in anweisungen:
            await db.execute(x)
        await db.commit()


@pytest.fixture
async def fahrt(stamm, client):  # noqa: F811
    """Der Stamm ohne Verlauf auf einer Seite; Zeiten in der Vergangenheit."""
    stamm.seite = await seite_anlegen(client, stamm)
    await _sql(
        delete(VehiclePositionTrail).where(VehiclePositionTrail.convoy_id == stamm.convoy_id),
        delete(FahrtPunkt).where(FahrtPunkt.convoy_id == stamm.convoy_id),
        update(Convoy).where(Convoy.id == stamm.convoy_id).values(aktiv_seit=T0),
    )
    return stamm


async def umziehen(f, minuten, von, fahrzeug, nach):
    async with AsyncSessionLocal() as db:
        await konvoi_teilen.verschieben(db, von, fahrzeug, nach)
        await db.execute(update(ConvoyVehicle).where(
            ConvoyVehicle.convoy_id == nach, ConvoyVehicle.vehicle_id == fahrzeug
        ).values(umgezogen_at=m(minuten)))
        await db.commit()


def orte(konvois) -> set:
    return {(k["position"]["lat"], k["position"]["lon"]) for k in konvois}


async def nutz(f, minuten) -> list[dict]:
    """Die Konvois der Seite; die Tabelle im Speicher ist dabei immer leer."""
    gruppen.leeren()
    async with AsyncSessionLocal() as db:
        t = await _seite(db, f)
        return (await a.nutzlast(db, t, m(minuten)))["convoys"]


async def _seite(db, f) -> PublicTracker:
    return (await db.execute(
        select(PublicTracker).where(PublicTracker.id == uuid.UUID(f.seite["id"]))
        .options(selectinload(PublicTracker.convoys))
    )).scalar_one()


async def teilen(f, minuten, *fahrzeuge, ziel=(48.5, 13.0), route=ROUTE_GRUPPE, auf_seite=True, **eintrag):
    async with AsyncSessionLocal() as db:
        gruppe = (await konvoi_teilen.teilen(
            db, f.convoy_id, name="Ost", ziel=ziel, vehicle_ids=fahrzeuge, wegpunkt_ids=[],
        )).konvoi_id
        await db.execute(update(Convoy).where(Convoy.id == gruppe).values(geteilt_at=m(minuten)))
        await db.execute(
            update(ConvoyVehicle).where(ConvoyVehicle.convoy_id == gruppe).values(umgezogen_at=m(minuten))
        )
        if route:
            db.add(Route(
                convoy_id=gruppe, distance_m=250_000,
                geometry="SRID=4326;LINESTRING(" + ", ".join(f"{x} {y}" for x, y in route) + ")",
            ))
        if auf_seite:
            seite = uuid.UUID(f.seite["id"])
            letzte = await db.scalar(
                select(func.max(PublicTrackerConvoy.position)).where(PublicTrackerConvoy.tracker_id == seite)
            )
            db.add(PublicTrackerConvoy(
                tracker_id=seite, convoy_id=gruppe, display_name="Ost", position=letzte + 1, **eintrag,
            ))
        await db.commit()
    return gruppe


# Anfahrt auf der Route bis 11,2° O; der Schließende kommt zwei Minuten früher an,
# 750 m davor. An seinem Stand hängt der Parkplatz.
START, HALT, HALT_SCHLUSS = (48.0, 10.0), (48.0, 11.2), (48.0, 11.19)


def anfahrt(f, bis=300):
    n = round(abstand_m(*START, *HALT) / 1000)
    return (
        [*weg(f.spitze, 10, START, HALT), *halt(f.spitze, 10 + n, bis, HALT)]
        + [*weg(f.schluss, 7, START, HALT_SCHLUSS), *halt(f.schluss, 7 + n - 1, bis, HALT_SCHLUSS)]
    )


async def test_gemeinsamer_halt_ein_parkplatz(fahrt):
    await verlauf(fahrt, anfahrt(fahrt))
    [vorher] = await nutz(fahrt, 300)
    assert vorher["status"] == "pause" and vorher["gap"]
    await teilen(fahrt, 290, fahrt.schluss)
    s, g = await nutz(fahrt, 300)
    assert s == {**vorher, "vehicles": 2}
    assert (g["status"], g["position"]["lat"], g["position"]["lon"]) == (
        "pause", vorher["position"]["lat"], vorher["position"]["lon"])
    # Auch das Stück bis dorthin führt über die Route des Stamms.
    assert {lat for _, lat in g["gap"]} == {48.0}


async def test_parkplatz_bleibt_wenn_einer_weiterfaehrt(fahrt):
    await verlauf(fahrt, anfahrt(fahrt, 400))
    [vorher] = await nutz(fahrt, 300)
    gruppe = await teilen(fahrt, 290, fahrt.schluss)
    await nachtragen(gruppe, weg(fahrt.schluss, 402, HALT_SCHLUSS, (48.5, 13.0)))
    await nachtragen(fahrt.convoy_id, halt(fahrt.spitze, 405, 900, HALT))
    s, g = await nutz(fahrt, 402 + 60 + 120)
    assert g["status"] == "unterwegs"
    assert (s["position"]["lat"], s["position"]["lon"]) == (vorher["position"]["lat"], vorher["position"]["lon"])


async def test_linie_der_gruppe_verraet_den_halt_des_stamms_nicht(fahrt, monkeypatch):
    """Der Stamm steht noch, die Gruppe ist weiter. Ihre Linie lief über den Autohof,
    ein Abstecher von der Straße — sie bekommt dort ein Loch, bis auch er weg ist."""
    hof, davor, danach = (48.05, 11.25), (48.0, 11.2), (48.0, 11.3)
    n = round(abstand_m(*START, *davor) / 1000) + 10
    for v in (fahrt.spitze, fahrt.schluss):
        await verlauf(fahrt, weg(v, 10, START, davor) + weg(v, n + 1, davor, hof) + halt(v, n + 10, 300, hof))
    gruppe = await teilen(fahrt, 290, fahrt.schluss, route=[(10.0, 48.0), (14.0, 48.0)])
    ost = weg(fahrt.schluss, 301, hof, danach) + weg(fahrt.schluss, 309, danach, (48.0, 13.0))
    await nachtragen(gruppe, ost)
    await nachtragen(fahrt.convoy_id, halt(fahrt.spitze, 305, 700, hof))
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerPost(
            public_id="foto-hof", tracker_id=uuid.UUID(fahrt.seite["id"]), convoy_id=gruppe,
            taken_at=m(250), status="freigegeben", link_url="https://youtu.be/x", link_dienst="youtube",
        ))
        await db.commit()

    s, g = await nutz(fahrt, 520)
    assert (s["status"], g["status"]) == ("pause", "unterwegs")
    alles = g["trail"] + [p for loch in g["holes"] for p in loch["route"]]
    assert all(abs(lat - 48.0) < 0.001 for _, lat in alles)
    assert len(g["trail"]) > 2 and min(
        abstand_m(lat, lon, *hof) for lon, lat in g["trail"]) >= a.SCHUTZ_MIN_M - 1500
    assert g["posts"] == []

    # Gedeckelt: Ein dort verstummtes Telefon hält das Foto nicht für immer zurück.
    with monkeypatch.context() as mp:
        mp.setattr(a, "FREMDER_HALT_HOECHSTENS", timedelta(0))
        assert len((await nutz(fahrt, 520))[1]["posts"]) == 1

    # Fährt der Stamm weiter und hat den Schutzbereich verlassen, ist es Geschichte.
    await _sql(delete(VehiclePositionTrail).where(
        VehiclePositionTrail.convoy_id == fahrt.convoy_id, VehiclePositionTrail.recorded_at > m(320)))
    await nachtragen(fahrt.convoy_id, weg(fahrt.spitze, 321, hof, danach) + weg(fahrt.spitze, 329, danach, (48.0, 13.0)))
    s, g = await nutz(fahrt, 520)
    assert (s["status"], g["holes"], len(g["posts"])) == ("unterwegs", [], 1)
    assert min(abstand_m(lat, lon, *hof) for lon, lat in g["trail"]) < 100


async def test_halt_nach_dem_abzweig_vor_dem_teilen_bleibt(fahrt):
    """Nachträglich geteilt: Der Halt der Gruppe weitab der Route stand schon da."""
    abseits = (48.5, 11.6)
    n = round(abstand_m(*START, *HALT) / 1000) + 10
    k = round(abstand_m(*HALT, *abseits) / 1000) + n
    await verlauf(
        fahrt, weg(fahrt.schluss, 10, START, HALT) + weg(fahrt.schluss, n, HALT, abseits)
        + halt(fahrt.schluss, k + 5, 400, abseits))
    [vorher] = await nutz(fahrt, 400)
    assert vorher["status"] == "pause"
    await teilen(fahrt, 395, fahrt.schluss)
    s, g = await nutz(fahrt, 400)
    assert s["status"] == "vor_abfahrt"
    for feld in ("status", "position", "trail", "holes", "gap", "driven_km"):
        assert g[feld] == vorher[feld], feld


async def test_halt_nach_dem_teilen_auf_eigener_route(fahrt):
    spaeter = (48.3, 12.0)
    await verlauf(fahrt, anfahrt(fahrt))
    gruppe = await teilen(fahrt, 290, fahrt.schluss)
    fahrweg = weg(fahrt.schluss, 302, HALT_SCHLUSS, spaeter)
    await nachtragen(gruppe, fahrweg + halt(fahrt.schluss, 302 + len(fahrweg), 700, spaeter))
    _, g = await nutz(fahrt, 700)
    route = a.strecke(ROUTE_GRUPPE)
    # Schlüssel des Stamms: Hielte er am selben Ort, verriete ein zweiter Versatz ihn.
    u_weit, u_richtung, _, _ = a._zufall(
        a._schluessel(uuid.UUID(fahrt.seite["id"]), fahrt.convoy_id), fahrweg[-1][1])
    lat, lon, _ = a.parkplatz(*spaeter, route, u_weit, u_richtung)
    assert (g["status"], g["position"]["lat"], g["position"]["lon"]) == ("pause", lat, lon)


async def test_foto_am_gemeinsamen_halt_bleibt_am_parkplatz(fahrt):
    await verlauf(fahrt, anfahrt(fahrt) + weg(fahrt.spitze, 301, HALT, (48.0, 13.0))
                  + weg(fahrt.schluss, 302, HALT_SCHLUSS, (48.0, 13.0)))
    await beitrag(fahrt.seite, fahrt.convoy_id, m(200))
    [vorher] = await nutz(fahrt, 540)
    [post] = vorher["posts"]
    assert post["coarse"]
    # Schon unterwegs geteilt, der Halt liegt davor.
    gruppe = await teilen(fahrt, 520, fahrt.schluss)
    await beitrag(fahrt.seite, gruppe, m(200))
    s, g = await nutz(fahrt, 540)
    assert s["posts"] == [post]
    assert g["posts"][0]["position"] == post["position"]

    # Die Karte, auf der die Presse den Ort richtet, rechnet genauso.
    async with AsyncSessionLocal() as db:
        seite = await _seite(db, fahrt)
        for p in (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == seite.id))).scalars():
            st = (await aktionsseite_korrektur.strecken(db, seite, p, m(540)))[0]
            assert {"lat": st.aktuell.lat, "lon": st.aktuell.lon} == post["position"]


async def test_nur_die_gruppe_auf_der_seite(fahrt):
    await verlauf(fahrt, anfahrt(fahrt))
    [vorher] = await nutz(fahrt, 300)
    await teilen(fahrt, 290, fahrt.schluss)
    await _sql(delete(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == fahrt.convoy_id))
    [g] = await nutz(fahrt, 300)
    assert (g["position"]["lat"], g["position"]["lon"]) == (vorher["position"]["lat"], vorher["position"]["lon"])


async def test_halt_am_ziel_des_stamms_bleibt_in_seiner_zelle(fahrt):
    """Vor dem Teilen „angekommen“: Ein Parkplatz auf der Route wäre ein zweiter Ort."""
    await _sql(update(Convoy).where(Convoy.id == fahrt.convoy_id).values(end_point=geo.point_to_wkt(*HALT)))
    await verlauf(fahrt, anfahrt(fahrt))
    [vorher] = await nutz(fahrt, 300)
    assert vorher["status"] == "angekommen"
    await teilen(fahrt, 290, fahrt.schluss)
    s, g = await nutz(fahrt, 300)
    assert s == {**vorher, "vehicles": 2}
    assert g["status"] == "pause" and g["gap"] == []
    assert (g["position"]["lat"], g["position"]["lon"]) == (vorher["position"]["lat"], vorher["position"]["lon"])


@pytest.mark.parametrize("zeigen", [False, True])
async def test_vor_dem_teilen_am_eigenen_ziel(fahrt, zeigen):
    """Die Gruppe war beim Teilen schon da. Sie steht am Zielpunkt, wenn der ohnehin
    öffentlich ist, sonst bleibt der Ort, wie er war."""
    await verlauf(fahrt, anfahrt(fahrt))
    await _sql(update(PublicTracker).where(PublicTracker.id == uuid.UUID(fahrt.seite["id"]))
               .values(show_destination=zeigen))
    [vorher] = await nutz(fahrt, 300)
    await teilen(fahrt, 290, fahrt.schluss, ziel=(48.01, 11.2))
    s, g = await nutz(fahrt, 300)
    assert (s["status"], s["position"]) == ("pause", vorher["position"])
    assert g["status"] == "angekommen" and g["gap"] == []
    ort = {k: g["position"][k] for k in ("lat", "lon")}
    assert ort == (g["destination_point"] if zeigen else {k: vorher["position"][k] for k in ort})


@pytest.mark.parametrize("genau", [False, True])
async def test_erst_nach_der_ankunft_geteilt_die_linie_geht_bis_ans_ziel(fahrt, genau):
    """Gemeldet: abgebogen, angekommen, dann geteilt. Der Halt lag nur auf die Route des Stamms
    projiziert kurz hinter dem Abzweig, und die Linie der Gruppe endete schon dort."""
    ziel = (48.6, 11.6)
    n = round(abstand_m(*START, *HALT) / 1000) + 10
    k = round(abstand_m(*HALT, *ziel) / 1000) + n
    await verlauf(fahrt, weg(fahrt.schluss, 10, START, HALT) + weg(fahrt.schluss, n, HALT, ziel)
                  + halt(fahrt.schluss, k + 5, 500, ziel))
    await _sql(update(PublicTracker).where(PublicTracker.id == uuid.UUID(fahrt.seite["id"]))
               .values(show_destination=True, destination_exact=genau))
    gruppe = await teilen(
        fahrt, 480, fahrt.schluss, ziel=ziel, route=[(10.0, 48.0), (11.2, 48.0), (11.6, 48.6)],
    )
    if genau:
        await _sql(update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == gruppe)
                   .values(destination_lat=ziel[0], destination_lon=ziel[1]))
    _, g = await nutz(fahrt, 500)
    assert g["status"] == "angekommen"
    lon, lat = g["trail"][-1]
    if genau:
        # „Ziel genau zeigen“: bis 4 km davor, das letzte Stück führt zum Zielpunkt.
        assert a.LINIE_ABSTAND_ZUM_STERN_M < abstand_m(lat, lon, *ziel) < 6_000
        assert g["gap"] == [g["trail"][-1], [ziel[1], ziel[0]]]
        assert (g["position"]["lat"], g["position"]["lon"]) == ziel
    else:
        assert a.LINIE_ABSTAND_ZUM_HALT_M <= abstand_m(lat, lon, *ziel) < 12_000
        assert g["gap"] == []


async def test_rast_auf_dem_rueckweg_die_linie_behaelt_den_hinweg(fahrt):
    """Die Route endet am Ziel. Auf dem Rückweg liegt alles jenseits des Halts „weiter vorn“
    auf ihr, und die Linie fiel bis kurz hinter den Start zusammen."""
    ziel, rast = (48.0, 13.8), (48.0, 11.5)
    await verlauf(fahrt, weg(fahrt.spitze, 10, START, ziel) + halt(fahrt.spitze, 300, 400, ziel)
                  + weg(fahrt.spitze, 402, ziel, rast) + halt(fahrt.spitze, 580, 800, rast))
    [s] = await nutz(fahrt, 800)
    assert s["status"] == "pause"
    assert max(lon for lon, _ in s["trail"]) > 13.75
    # Und der Halt bleibt geschützt.
    lon, lat = s["trail"][-1]
    assert abstand_m(lat, lon, *rast) >= a.LINIE_ABSTAND_ZUM_HALT_M


def test_umgezogene_fuellen_loecher_bis_zum_teilen_und_vertreten_nie():
    """Spitze ist ein Umgezogener; das Bleibende hat zwei Löcher, eins vor und eins
    nach dem Teilen. Nur das erste darf er füllen."""
    def punkte(von, bis, lat=48.0):
        return [a.Punkt(m(i), lat, 10 + i * 0.01) for i in range(von, bis)]

    eigenes = a.Kandidat(False, 1, punkte(0, 30) + punkte(60, 120) + punkte(150, 200))
    weg_ = a.Kandidat(True, 0, punkte(0, 230), umgezogen=m(100))
    route = a.strecke([(10.0, 48.0), (14.0, 48.0)])
    herkunft = a.Herkunft([a.Zweig(None, route)], None, [weg_])
    lg = a.lage([eigenes], m(199), None, jetzt=m(230), route=route, herkunft=herkunft)
    zeiten = {p.t for p in lg.punkte}
    assert m(45) in zeiten and m(135) not in zeiten
    assert lg.punkte[-1] == eigenes.punkte[-1]
    stand = a.konvoi([eigenes], m(199), None, jetzt=m(230), route=route, lg=lg)
    assert stand["position"]["at"] == m(199)
    # Ohne eigene Positionen steht der Konvoi auf Anfang, auch wenn die anderen fahren.
    assert a.lage([a.Kandidat(True, 0)], m(199), None, route=route, herkunft=herkunft) is None


async def test_fahrt_vom_28_dezember(fahrt):
    """Shkodra „angekommen“, die andere Gruppe unterwegs, beide Linien ab dem Start."""
    abzweig, shkodra, ost = (48.0, 12.0), (48.0, 14.0), (48.5, 13.0)
    n = round(abstand_m(*START, *abzweig) / 1000)
    k = round(abstand_m(*abzweig, *shkodra) / 1000)
    await verlauf(fahrt, [
        *weg(fahrt.spitze, 10, START, abzweig), *weg(fahrt.spitze, 10 + n, abzweig, shkodra)[1:],
        *halt(fahrt.spitze, 12 + n + k, 600, shkodra),
        *weg(fahrt.schluss, 12, START, abzweig), *weg(fahrt.schluss, 12 + n, abzweig, ost, 0.3)[1:],
        *weg(fahrt.dritter, 14, START, abzweig), *weg(fahrt.dritter, 14 + n, abzweig, ost, 0.3)[1:],
    ])
    await teilen(fahrt, 400, fahrt.schluss, fahrt.dritter, route=[(10, 48), (12, 48), (13, 48.5)])
    s, g = await nutz(fahrt, 480)
    assert (s["status"], s["vehicles"]) == ("angekommen", 1)
    assert (g["status"], g["vehicles"]) == ("unterwegs", 2)
    for kv in (s, g):
        assert abstand_m(kv["trail"][0][1], kv["trail"][0][0], *START) < 100
    assert g["position"]["lat"] > 48.1


# ── Ein Halt, ein Ort: gleich, wer ihn zeigt ──────────────────────────────


def alle_drei(f, ort, bis):
    """Alle drei bis ``ort`` und dort; die Spitze zuletzt, der Dritte in der Mitte."""
    n = round(abstand_m(*START, *ort) / 1000)
    return [p for i, v in enumerate((f.schluss, f.dritter, f.spitze)) for p in (
        weg(v, 7 + 2 * i, START, ort) + halt(v, 8 + 2 * i + n, bis, ort))]


async def test_zurueck_waehrend_des_halts(fahrt):
    ort = (48.05, 12.0)
    await verlauf(fahrt, alle_drei(fahrt, ort, 400))
    [vorher] = await nutz(fahrt, 400)
    gruppe = await teilen(fahrt, 300, fahrt.schluss, fahrt.dritter)
    assert orte(await nutz(fahrt, 400)) == orte([vorher])
    await umziehen(fahrt, 350, gruppe, fahrt.schluss, fahrt.convoy_id)
    s, g = await nutz(fahrt, 400)
    assert orte([s, g]) == orte([vorher]) and s["gap"] == g["gap"] == vorher["gap"]


async def test_halt_nach_dem_teilen_und_dann_zurueck(fahrt):
    """Der Halt begann nach dem Teilen; danach wechselt ein Fahrzeug den Konvoi."""
    ort = (48.05, 12.0)
    punkte = alle_drei(fahrt, ort, 400)
    await verlauf(fahrt, punkte)
    gruppe = await teilen(fahrt, 100, fahrt.schluss, fahrt.dritter)
    vorher = await nutz(fahrt, 400)
    assert len(orte(vorher)) == 1
    await umziehen(fahrt, 350, gruppe, fahrt.schluss, fahrt.convoy_id)
    assert orte(await nutz(fahrt, 400)) == orte(vorher)
    await umziehen(fahrt, 360, fahrt.convoy_id, fahrt.schluss, gruppe)
    assert orte(await nutz(fahrt, 400)) == orte(vorher)


async def test_weiter_in_eine_zweite_gruppe(fahrt):
    ort = (48.05, 12.0)
    await verlauf(fahrt, alle_drei(fahrt, ort, 400))
    [vorher] = await nutz(fahrt, 400)
    ost = await teilen(fahrt, 300, fahrt.schluss)
    sued = await teilen(fahrt, 310, fahrt.dritter, route=[(10, 48), (12, 47.9), (13, 47.5)])
    assert orte(await nutz(fahrt, 400)) == orte([vorher])
    await umziehen(fahrt, 350, ost, fahrt.schluss, sued)
    await _sql(update(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == fahrt.dritter).values(position=5))
    konvois = await nutz(fahrt, 400)
    assert [k["status"] for k in konvois] == ["pause", "vor_abfahrt", "pause"]
    assert orte([konvois[0], konvois[2]]) == orte([vorher])


async def test_spaeter_dazugekommener_vertritt(fahrt):
    ort = (48.05, 12.0)
    await verlauf(fahrt, alle_drei(fahrt, ort, 400))
    gruppe = await teilen(fahrt, 100, fahrt.schluss)
    vorher = await nutz(fahrt, 400)
    assert len(orte(vorher)) == 1
    await umziehen(fahrt, 390, fahrt.convoy_id, fahrt.dritter, gruppe)
    await _sql(
        update(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == fahrt.dritter).values(position=0),
        update(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == fahrt.schluss).values(position=1),
    )
    assert orte(await nutz(fahrt, 400)) == orte(vorher)


@pytest.mark.parametrize("wann", [100, 300])
async def test_halt_kurz_vor_dem_abzweig_von_beiden_gesehen(fahrt, wann):
    """Der Halt ist gemeinsam, die Routen trennen sich gleich danach; geteilt wird
    davor oder währenddessen."""
    ort = (48.0, 11.98)
    await verlauf(fahrt, alle_drei(fahrt, ort, 400))
    [vorher] = await nutz(fahrt, 400)
    await teilen(fahrt, wann, fahrt.schluss, route=[(10, 48), (12, 48), (13, 48.8)])
    assert orte(await nutz(fahrt, 400)) == orte([vorher])


async def test_halt_nach_dem_abzweig_wird_beim_zweiten_umzug_kein_anderer(fahrt):
    """Nachträglich geteilt, die Gruppe hat eine eigene Route genau durch den Halt."""
    ort = (48.4, 12.5)
    n = round(abstand_m(*START, *ort) / 1000)
    for v, ab in ((fahrt.schluss, 10), (fahrt.dritter, 12)):
        await verlauf(fahrt, weg(v, ab, START, ort) + halt(v, ab + n + 1, 400, ort))
    [vorher] = await nutz(fahrt, 400)
    gruppe = await teilen(fahrt, 390, fahrt.schluss, fahrt.dritter, route=[(10, 48), (12.5, 48.4), (13, 48.5)])
    _, g = await nutz(fahrt, 400)
    assert orte([g]) == orte([vorher]) and g["gap"] == vorher["gap"]
    await umziehen(fahrt, 395, gruppe, fahrt.dritter, fahrt.convoy_id)
    assert orte(await nutz(fahrt, 400)) == orte([vorher])


async def test_gruppe_ohne_route_nimmt_die_des_stamms(fahrt):
    """Die Mitte der Rasterzelle enthielte den Halt."""
    n = round(abstand_m(*START, *HALT) / 1000)
    await verlauf(fahrt, weg(fahrt.schluss, 10, START, HALT) + halt(fahrt.schluss, 11 + n, 400, HALT))
    [vorher] = await nutz(fahrt, 400)
    await teilen(fahrt, 30, fahrt.schluss, route=None)
    _, g = await nutz(fahrt, 400)
    assert g["status"] == "pause" and orte([g]) == orte([vorher])
    assert (g["trail"], g["gap"]) == (vorher["trail"], vorher["gap"])


async def test_gruppe_nicht_auf_der_seite_haelt_nichts_zurueck(fahrt):
    """Ein Planer teilt am Rastplatz. Von der Gruppe zeigt niemand etwas, also darf der
    Stamm aussehen wie ungeteilt, auch wenn ihr Verlauf am Halt aufhört."""
    await verlauf(fahrt, anfahrt(fahrt) + weg(fahrt.spitze, 301, HALT, (48.0, 13.5)))
    await beitrag(fahrt.seite, fahrt.convoy_id, m(200))
    [vorher] = await nutz(fahrt, 520)
    assert vorher["status"] == "unterwegs" and len(vorher["posts"]) == 1
    await teilen(fahrt, 290, fahrt.schluss, auf_seite=False)
    [s] = await nutz(fahrt, 520)
    assert s == {**vorher, "vehicles": 2}


async def test_foto_ohne_eigenen_halt_wartet_auf_den_verwandten(fahrt):
    """Der Stamm hielt nur kurz an, die Gruppe steht noch: Das Foto läge genau dort."""
    n = round(abstand_m(*START, *HALT) / 1000)
    await verlauf(
        fahrt, weg(fahrt.schluss, 8, START, HALT) + halt(fahrt.schluss, 10 + n, 700, HALT)
        + weg(fahrt.spitze, 10, START, HALT) + weg(fahrt.spitze, 20 + n, HALT, (48.0, 14.0)))
    await beitrag(fahrt.seite, fahrt.convoy_id, m(15 + n))
    await beitrag(fahrt.seite, fahrt.convoy_id, m(80 + n))
    await teilen(fahrt, 12 + n, fahrt.schluss)
    s, g = await nutz(fahrt, 220 + n)
    assert (s["status"], g["status"]) == ("unterwegs", "pause")
    # Weit hinter dem Halt ist ein Foto nur ein Foto.
    assert [p["at"] for p in s["posts"]] == [m(80 + n)]


async def test_am_oeffentlichen_ziel_des_stamms_ist_nichts_besetzt(fahrt):
    """Er ist da und bleibt; dass er da ist, steht ohnehin auf der Seite."""
    await _sql(
        update(Convoy).where(Convoy.id == fahrt.convoy_id).values(end_point=geo.point_to_wkt(*HALT)),
        update(PublicTracker).where(PublicTracker.id == uuid.UUID(fahrt.seite["id"])).values(show_destination=True))
    await verlauf(fahrt, anfahrt(fahrt))
    gruppe = await teilen(fahrt, 290, fahrt.schluss)
    await nachtragen(fahrt.convoy_id, halt(fahrt.spitze, 305, 700, HALT))
    await nachtragen(gruppe, weg(fahrt.schluss, 301, HALT_SCHLUSS, (48.5, 13.0)))
    await beitrag(fahrt.seite, gruppe, m(200))
    s, g = await nutz(fahrt, 520)
    assert (s["status"], g["status"], g["holes"], len(g["posts"])) == ("angekommen", "unterwegs", [], 1)


def test_zwei_abseits_der_route_vertreten_trotzdem():
    route = a.strecke([(10.0, 48.0), (14.0, 48.0)])
    zwei = [a.Kandidat(i == 0, i, [a.Punkt(m(0), 49.0, 11.0), a.Punkt(m(1), 49.0, 11.0)]) for i in range(2)]
    assert a.vertreter(zwei, route) is zwei[0]


# ── Bilanz ────────────────────────────────────────────────────────────────


async def test_bilanz_jeder_lkw_einmal(fahrt):
    await verlauf(fahrt, anfahrt(fahrt) + weg(fahrt.spitze, 301, HALT, (48.0, 14.0))
                  + weg(fahrt.schluss, 302, HALT_SCHLUSS, (48.0, 12.0)))
    await beitrag(fahrt.seite, fahrt.convoy_id, m(200))
    [vorher] = await nutz(fahrt, 540)
    gruppe = await teilen(fahrt, 520, fahrt.schluss)
    foto_g, _ = await beitrag(fahrt.seite, gruppe, m(200))
    await _sql(update(Convoy).where(Convoy.id.in_([fahrt.convoy_id, gruppe])).values(status="completed"))
    gruppen.leeren()
    async with AsyncSessionLocal() as db:
        t = await _seite(db, fahrt)
        v = await aktionsseite_bilanz.vorschlag(db, t, m(3000))
        km = {z["convoy_id"]: z["km"] for z in v["konvois"]}
        assert {z["convoy_id"]: z["fahrzeuge"] for z in v["konvois"]} == {fahrt.convoy_id: 2, gruppe: 1}
        await aktionsseite_bilanz.freigeben(
            db, t, dank=None, zahlen=[], tage=1,
            konvois={i: {"km": km[i], "laender": []} for i in km},
            beitraege={b["id"] for b in v["beitraege"]}, user_id=fahrt.users[0], jetzt=m(3000),
        )
        await db.commit()
        n = await a.nutzlast(db, await _seite(db, fahrt), m(3001))
    assert n["bilanz"]["km_together"] == 2 * km[fahrt.convoy_id] + km[gruppe]
    assert 280 <= km[fahrt.convoy_id] <= 310 and 140 <= km[gruppe] <= 160
    # Das Foto vom gemeinsamen Halt liegt in beiden, wo es die Live-Seite zeigte.
    s, g = n["convoys"]
    assert s["posts"][0]["position"] == g["posts"][0]["position"] == vorher["posts"][0]["position"]
    assert g["posts"][0]["id"] == foto_g


async def test_bilanz_kennt_keinen_besetzten_halt(fahrt):
    """Die Gruppe endete am Rastplatz; die Fahrt ist vorbei, also fehlt dem Stamm nichts."""
    await verlauf(fahrt, anfahrt(fahrt) + weg(fahrt.spitze, 301, HALT, (48.0, 14.0)))
    await beitrag(fahrt.seite, fahrt.convoy_id, m(200))
    gruppe = await teilen(fahrt, 290, fahrt.schluss)
    s, _ = await nutz(fahrt, 640)
    assert s["posts"] == []
    await _sql(update(Convoy).where(Convoy.id.in_([fahrt.convoy_id, gruppe])).values(status="completed"))
    async with AsyncSessionLocal() as db:
        t = await _seite(db, fahrt)
        v = await aktionsseite_bilanz.vorschlag(db, t, m(640))
        await aktionsseite_bilanz.freigeben(
            db, t, dank=None, zahlen=[], tage=1,
            konvois={z["convoy_id"]: {"km": z["km"], "laender": []} for z in v["konvois"]},
            beitraege={b["id"] for b in v["beitraege"]}, user_id=fahrt.users[0], jetzt=m(640),
        )
        await db.commit()
        s, _ = (await a.nutzlast(db, await _seite(db, fahrt), m(641)))["convoys"]
    assert s["holes"] == [] and len(s["posts"]) == 1


async def test_bilanz_speichert_kein_genaues_ziel(fahrt):
    """Die Gruppe war beim Teilen schon am Ziel. Genau steht das Foto dort nur, solange
    der Schalter es sagt."""
    ziel = (48.01234, 11.20123)
    await verlauf(fahrt, anfahrt(fahrt))
    await _sql(update(PublicTracker).where(PublicTracker.id == uuid.UUID(fahrt.seite["id"]))
               .values(show_destination=True, destination_exact=True))
    gruppe = await teilen(
        fahrt, 290, fahrt.schluss, ziel=ziel, destination_lat=ziel[0], destination_lon=ziel[1])
    await beitrag(fahrt.seite, gruppe, m(200))
    await _sql(update(Convoy).where(Convoy.id.in_([fahrt.convoy_id, gruppe])).values(status="completed"))
    async with AsyncSessionLocal() as db:
        t = await _seite(db, fahrt)
        v = await aktionsseite_bilanz.vorschlag(db, t, m(3000))
        await aktionsseite_bilanz.freigeben(
            db, t, dank=None, zahlen=[], tage=1,
            konvois={z["convoy_id"]: {"km": z["km"], "laender": []} for z in v["konvois"]},
            beitraege={b["id"] for b in v["beitraege"]}, user_id=fahrt.users[0], jetzt=m(3000),
        )
        await db.commit()
        genau = (await a.nutzlast(db, await _seite(db, fahrt), m(3001)))["convoys"][1]["posts"][0]["position"]
        await db.execute(update(PublicTracker).values(destination_exact=False)
                         .where(PublicTracker.id == uuid.UUID(fahrt.seite["id"])))
        await db.commit()
        db.expire_all()
        grob = (await a.nutzlast(db, await _seite(db, fahrt), m(3001)))["convoys"][1]["posts"][0]["position"]
    assert genau == {"lat": ziel[0], "lon": ziel[1]}
    assert grob == dict(zip(("lat", "lon"), a.vergroebern(*ziel)))


# ── Aufwand ───────────────────────────────────────────────────────────────


async def test_ohne_teilung_keine_weitere_abfrage(fahrt, monkeypatch):
    async def nie(*_, **__):
        raise AssertionError("Familie geladen")

    monkeypatch.setattr(a, "_familie", nie)
    await verlauf(fahrt, anfahrt(fahrt))
    abfragen = []

    def zaehlen(_c, _cur, anweisung, *_):
        abfragen.append(anweisung)

    event.listen(engine.sync_engine, "before_cursor_execute", zaehlen)
    try:
        await nutz(fahrt, 300)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", zaehlen)
    assert sum("vehicle_position_trail" in x for x in abfragen) == 1


def _am_genauen_ziel(halt_lon, *, route=True):
    """Beide Einträge für einen Halt am genau gezeigten Ziel des Stamms; das Ziel der Gruppe liegt woanders."""
    linie = a.strecke([(12.0, 48.5), (14.0, 48.5)]) if route else None
    stern = (48.505, 12.81)
    n = round((halt_lon - 12.0) * 100)
    k = [
        a.Kandidat(i == 0, i, [a.Punkt(m(i + t), 48.5, min(12.0 + t * 0.01, halt_lon)) for t in range(n + 90)])
        for i in range(2)
    ]
    jetzt, stich, raus = k[0].punkte[-1].t, k[0].punkte[-1].t - timedelta(minutes=10), []
    zweige = [
        a.Zweig(None, linie, stern, stern=stern, ziel_oeffentlich=True),
        a.Zweig(m(10), linie, (49.0, 14.0)),
    ]
    for eigen, fremd, ziel, eigener_stern in ((k[0], k[1], stern, stern), (k[1], k[0], (49.0, 14.0), None)):
        wie = dict(jetzt=jetzt, route=linie, schluessel=b"x")
        lg = a.lage([eigen], stich, ziel, stern=eigener_stern, herkunft=a.Herkunft(zweige, None, [fremd]), **wie)
        raus.append(a.konvoi([eigen], stich, ziel, lg=lg, **wie))
    return raus, stern


@pytest.mark.parametrize("route", [True, False])
def test_am_genauen_ziel_fuehrt_die_strecke_in_beiden_eintraegen_dorthin(route):
    """Der Halt gehört zu einem Ort: Endete die Linie der Gruppe zehn Kilometer vor dem
    Halt und die des Stamms vier vor dem Zielpunkt, sagten beide zusammen, wo er liegt."""
    bilder = []
    for lon in (12.78, 12.80, 12.84):
        eintraege, stern = _am_genauen_ziel(lon, route=route)
        for e in eintraege:
            assert (e["position"]["lat"], e["position"]["lon"]) == stern
            x, y = e["trail"][-1]
            assert a.LINIE_ABSTAND_ZUM_STERN_M < a.abstand_m(y, x, *stern) < 6_000
            assert e["gap"] == [e["trail"][-1], [stern[1], stern[0]]]
        bilder.append(str([(e["trail"], e["gap"]) for e in eintraege]))
    assert len(set(bilder)) == 1, "wo im Umkreis die Lkw stehen, ändert nichts"
