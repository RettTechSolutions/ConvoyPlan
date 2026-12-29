"""Teilungen und Treffpunkte vor der Abfahrt planen (``services/geplante_teilung.py``).

Die Zusagen: Die Zeiten der Gruppen und des Stamms hängen richtig zusammen (wer zuerst am
Treffpunkt ist, wartet), eine geplante Gruppe ist bis zur Teilung kein fahrender Konvoi, und
am Punkt genügt ein Klick — ohne dass dafür neu geroutet wird.
"""
import io
import uuid
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fpdf import FPDF
from sqlalchemy import func, select, update

from app.api.routes import routing as routing_routes
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPlan
from app.models.geplante_teilung import GeplanteTeilung
from app.models.route import Route
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.services import geometry as geo
from app.services import fahrtaufzeichnung, routen_verbund, waypoint_order
from app.services.geplante_teilung import Abschnitt, pruefen
from app.services.positionsverlauf import abstand_m
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401

# ── Regeln ────────────────────────────────────────────────────────────────

A, B, C, D = (uuid.UUID(int=i) for i in range(1, 5))
F1, F2, F3 = (uuid.UUID(int=i) for i in range(11, 14))
FOLGE = [A, B, C, D]


def _ab(name, von, bis, *fz):
    return Abschnitt(name, von, bis, frozenset(fz))


@pytest.mark.parametrize("abschnitte, teil", [
    ([_ab("Ost", A, C, F1)], None),
    ([_ab("Ost", A, None, F1)], None),
    ([_ab("Ost", B, A, F1)], "vor der Teilung"),
    ([_ab("Ost", B, B, F1)], "vor der Teilung"),
    # Nacheinander darf dasselbe Fahrzeug zweimal weg.
    ([_ab("Ost", A, B, F1), _ab("West", B, C, F1)], None),
    ([_ab("Ost", A, C, F1), _ab("West", B, D, F1)], "gleichzeitig"),
    ([_ab("Ost", A, None, F1), _ab("West", B, C, F1)], "gleichzeitig"),
    # Zusammen dürfen sie den Stamm nicht leeren, nacheinander schon.
    ([_ab("Ost", A, C, F1), _ab("West", B, D, F2, F3)], "Mindestens ein Fahrzeug"),
    ([_ab("Ost", A, B, F1), _ab("West", B, D, F2, F3)], None),
    ([_ab("Ost", A, B, F1, F2, F3)], "Mindestens ein Fahrzeug"),
    # Am selben Punkt in zwei Gruppen.
    ([_ab("Ost", A, C, F1), _ab("West", A, D, F2)], None),
])
def test_regeln(abschnitte, teil):
    grund = pruefen(abschnitte, FOLGE, {F1, F2, F3})
    assert grund is None if teil is None else teil in grund


def test_hin_und_zurueck_ueber_denselben_hafen():
    """Die Linie kommt zweimal am Hafen vorbei; die Meter der Berechnung sagen, wann."""
    linie = [[10, 48], [11, 48], [12, 48], [11, 48.00001], [10, 48.00001]]
    hin, dort, zurueck = (SimpleNamespace(id=uuid.uuid4()) for _ in range(3))
    # GPS-Rundung: Der Punkt der Hinfahrt liegt näher an der Linie der Rückfahrt.
    punkte = [(hin, (48.00001, 11)), (dort, (48, 12)), (zurueck, (48.00001, 11))]
    grad = abstand_m(48, 10, 48, 11)
    anweisungen = [{"m": round(grad * i), "waypoint_id": str(w.id)} for i, (w, _) in enumerate(punkte, 1)]
    assert waypoint_order.staende(linie, punkte, anweisungen) == pytest.approx([grad, 2 * grad, 3 * grad], abs=2)
    # Umsortiert seit der Berechnung: Die alten Meter gelten nicht mehr.
    umsortiert = [punkte[1], punkte[0], punkte[2]]
    assert waypoint_order.staende(linie, umsortiert, anweisungen)[0] == pytest.approx(2 * grad, abs=5)


def _route(**kw):
    leer = dict.fromkeys((
        "instructions", "faehren", "kanalwechsel", "schnellstrassen", "bruecken", "baustellen", "routing_params",
        "durchfahrtshoehen", "gewichtsgrenzen", "durchfahrtsverbote", "linksabbieger",
    ))
    return SimpleNamespace(**{**leer, **kw})


def test_verbundene_route():
    grad = abstand_m(48, 10, 48, 11)
    vorn = _route(
        distance_m=round(4 * grad), duration_s=4000,
        instructions=[
            {"sign": 0, "m": 0}, {"sign": 5, "m": round(2 * grad), "waypoint_id": "a"},
            {"sign": 2, "m": round(3 * grad)}, {"sign": 4, "m": round(4 * grad)},
        ],
        durchfahrtshoehen=[{"m": 1000, "km": 1.0}, {"m": round(3 * grad), "km": 9.0}],
        gewichtsgrenzen=None, schnellstrassen=[[0, round(3 * grad)]],
        bruecken={"geprueft_at": "alt", "eintraege": [{"m": 500, "km": 0.5}]},
        kanalwechsel=[{"km": 0.0, "typ": "anmelden", "leitstelle_id": "x"}],
    )
    hinten = _route(
        distance_m=1000, duration_s=100,
        instructions=[{"sign": 0, "m": 0}, {"sign": 5, "m": 400, "waypoint_id": "z"}, {"sign": 4, "m": 1000}],
        durchfahrtshoehen=[{"m": 200, "km": 0.2, "bis_m": 300}], gewichtsgrenzen=[], schnellstrassen=[[100, 200]],
        bruecken={"geprueft_at": "neu", "eintraege": []},
        kanalwechsel=[
            {"km": 0.0, "typ": "anmelden", "leitstelle_id": "x"}, {"km": 0.5, "typ": "abmelden", "leitstelle_id": "x"},
        ],
    )
    s = 2 * grad
    linie = [[10 + i, 48] for i in range(5)]
    r = routen_verbund.verbinden(vorn, linie, s, hinten, [[12, 48], [12, 48.01]], {"a": "neu-a"})
    assert r["coords"][0] == [10, 48] and r["coords"][-1] == [12, 48.01] and [13, 48] not in r["coords"]
    assert r["distance_m"] == pytest.approx(s + 1000, abs=2)
    assert r["duration_s"] == pytest.approx(2100, abs=2)
    assert [(a["sign"], a.get("waypoint_id")) for a in r["instructions"]] == [
        (0, None), (5, "neu-a"), (0, None), (5, "z"), (4, None)
    ]
    assert r["instructions"][3]["m"] == round(s + 400)
    assert r["durchfahrtshoehen"] == [
        {"m": 1000, "km": 1.0}, {"m": round(s + 200), "km": round(0.2 + s / 1000, 1), "bis_m": round(s + 300)}
    ]
    assert r["gewichtsgrenzen"] is None and r["linksabbieger"] is None
    assert r["schnellstrassen"] == [[0, s], [100 + s, 200 + s]]
    assert r["bruecken"] == {"geprueft_at": "neu", "eintraege": [{"m": 500, "km": 0.5}]}
    # Die Gruppe ist in dem Bereich schon angemeldet.
    assert [e["typ"] for e in r["kanalwechsel"]] == ["anmelden", "abmelden"]


# ── Durch die App ─────────────────────────────────────────────────────────

ZIEL = {"name": "Schule", "lat": 48.4, "lon": 11.5}
START = datetime(2026, 12, 28, 7, 0)


@pytest.fixture
async def netz(monkeypatch):
    """GraphHopper gestellt: gerade Linien durch alle Punkte. Merkt sich, wonach gefragt wurde."""
    anfragen = []

    async def berechnen(points, *args, **kw):
        anfragen.append((points, args, kw))
        coords, m, meter = [], 0.0, []
        for i, p in enumerate(points):
            if i:
                m += abstand_m(points[i - 1]["lat"], points[i - 1]["lon"], p["lat"], p["lon"])
            coords.append([p["lon"], p["lat"]])
            meter.append(round(m))
        return {
            "geometry": {"type": "LineString", "coordinates": coords}, "distance_m": round(m), "duration_s": 1,
            "instructions": [
                {"sign": 0, "m": 0, "text": "los"}, *({"sign": 5, "m": x, "text": "Punkt"} for x in meter[1:-1]),
                {"sign": 4, "m": meter[-1], "text": "Ziel"},
            ],
        }

    monkeypatch.setattr(routing_routes.routing_svc, "calculate_route", berechnen)
    return anfragen


async def _rechnen(client, a, konvoi=None):  # noqa: F811
    r = await client.post(f"/api/convoys/{konvoi or a.convoy_id}/calculate-route", headers=h(a.planer))
    assert r.status_code == 200, r.text
    return r.json()


async def _planen(client, a, status=201, **kw):  # noqa: F811
    koerper = {
        "wegpunkt_id": str(a.wps[1]), "name": "Ost", "fahrzeuge": [str(a.schluss)], "ziel": ZIEL,
        "treffpunkt": str(a.wps[2]), **kw,
    }
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen", json=koerper, headers=h(a.planer))
    assert r.status_code == status, r.text
    return r.json()


async def _wp(wid) -> Waypoint:
    async with AsyncSessionLocal() as db:
        return await db.get(Waypoint, wid)


async def _planung(a) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(status="planning", aktiv_seit=None))
        await db.commit()


@pytest.fixture
async def geplant(client, stamm, netz):  # noqa: F811
    """Stamm in Planung mit gerechneter Route und einer Gruppe, die am dritten Punkt zurück ist."""
    await _planung(stamm)
    await _rechnen(client, stamm)
    [stamm.plan] = await _planen(client, stamm)
    await _rechnen(client, stamm, stamm.plan["gruppe_id"])
    return stamm


async def _liste(client, a, konvoi=None):  # noqa: F811
    r = await client.get(f"/api/convoys/{konvoi or a.convoy_id}/teilungen", headers=h(a.planer))
    assert r.status_code == 200, r.text
    return r.json()


async def test_die_gruppe_faehrt_mit_dem_stamm_los_und_er_wartet(client, geplant):  # noqa: F811
    a = geplant
    teilung, treff = await _wp(a.wps[1]), await _wp(a.wps[2])
    [plan] = await _liste(client, a)
    async with AsyncSessionLocal() as db:
        gruppe = await db.get(Convoy, uuid.UUID(plan["gruppe_id"]))
        assert gruppe.start_time == teilung.planned_departure
        assert gruppe.geteilt_at is None and gruppe.status == "planning"
    # Der Umweg über 48,4° Nord dauert länger als geradeaus: Der Stamm steht und wartet.
    ankunft = datetime.fromisoformat(plan["ankunft"])
    assert ankunft > treff.planned_arrival and treff.wartezeit_min > 0
    assert abs((treff.planned_departure - ankunft).total_seconds() - 20 * 60) < 1
    # Die eigene Haltezeit bleibt, was der Planer eingetragen hat.
    assert treff.hold_duration_min == 20
    [wer] = plan["warten"]
    assert wer["minuten"] == pytest.approx(treff.wartezeit_min, abs=1) and not plan["route_veraltet"]


async def test_mehrfach_rechnen_laesst_die_wartezeit_nicht_wachsen(client, geplant):  # noqa: F811
    vorher = await _wp(geplant.wps[2])
    for _ in range(2):
        await _rechnen(client, geplant)
        await _rechnen(client, geplant, geplant.plan["gruppe_id"])
    nachher = await _wp(geplant.wps[2])
    assert nachher.wartezeit_min == vorher.wartezeit_min and nachher.planned_departure == vorher.planned_departure


async def test_feste_abfahrt_am_treffpunkt_bleibt_und_warnt(client, geplant):  # noqa: F811
    a = geplant
    treff = await _wp(a.wps[2])
    r = await client.put(
        f"/api/convoys/{a.convoy_id}/waypoints/{a.wps[2]}", headers=h(a.planer),
        json={"abfahrt_fest": treff.planned_arrival.replace(second=0, microsecond=0).isoformat()},
    )
    assert r.status_code == 200, r.text
    [plan] = await _liste(client, a)
    assert (await _wp(a.wps[2])).wartezeit_min == 0
    assert "nach der festen Abfahrt" in plan["hinweise"][0] and plan["warten"] == []


async def test_spaeterer_abmarsch_nimmt_die_gruppe_mit(client, geplant):  # noqa: F811
    a = geplant
    r = await client.put(
        f"/api/convoys/{a.convoy_id}", headers=h(a.planer), json={"start_time": "2026-12-28T09:00:00"}
    )
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as db:
        gruppe = await db.get(Convoy, uuid.UUID(a.plan["gruppe_id"]))
        assert gruppe.start_time == (await db.get(Waypoint, a.wps[1])).planned_departure
        assert gruppe.start_time.hour >= 9


async def test_verschobener_punkt_verschiebt_die_gruppe(client, geplant):  # noqa: F811
    a = geplant
    r = await client.put(
        f"/api/convoys/{a.convoy_id}/waypoints/{a.wps[1]}", headers=h(a.planer), json={"lat": 48.05, "lon": 11.6}
    )
    assert r.status_code == 200, r.text
    [plan] = await _liste(client, a)
    assert plan["route_veraltet"] is True
    async with AsyncSessionLocal() as db:
        gruppe = await db.get(Convoy, uuid.UUID(plan["gruppe_id"]))
        assert geo.wkb_to_point(gruppe.start_point) == {"lat": 48.05, "lon": 11.6}


async def test_punkte_einer_teilung_sind_geschuetzt(client, geplant):  # noqa: F811
    a = geplant
    for wp in (a.wps[1], a.wps[2]):
        r = await client.delete(f"/api/convoys/{a.convoy_id}/waypoints/{wp}", headers=h(a.planer))
        assert r.status_code == 409 and "„Ost“" in r.json()["detail"]
    folge = [a.wps[0], a.wps[2], a.wps[1], a.wps[3]]
    r = await client.patch(
        f"/api/convoys/{a.convoy_id}/waypoints/reorder", headers=h(a.planer),
        json=[{"id": str(w), "order_index": i} for i, w in enumerate(folge)],
    )
    assert r.status_code == 409 and "vor der Teilung" in r.json()["detail"], r.text
    assert (await _wp(a.wps[1])).order_index == 1


async def test_vorbereitete_gruppe_ist_kein_fahrender_konvoi(client, geplant):  # noqa: F811
    a, gid = geplant, geplant.plan["gruppe_id"]
    pfad = f"/api/convoys/{gid}"
    # Eine Abfahrt in der Zukunft: Sonst lehnte schon die allgemeine Regel das Aktivieren ab.
    r = await client.put(
        f"/api/convoys/{a.convoy_id}", headers=h(a.planer), json={"start_time": "2099-12-28T07:00:00"}
    )
    assert r.status_code == 200, r.text
    for koerper in (
        {"status": "active"}, {"auto_aktivieren": True}, {"start_time": "2026-12-28T05:00:00"},
        {"start_point": {"lat": 47.0, "lon": 11.0}}, {"end_point": {"lat": 47.0, "lon": 11.0}},
    ):
        assert (await client.put(pfad, json=koerper, headers=h(a.planer))).status_code == 409, koerper
    konvoi = (await client.get(pfad, headers=h(a.planer))).json()
    assert konvoi["teilung_geplant"] is True and konvoi["geteilt_at"] is None
    # Unveränderte Werte aus dem Formular stören nicht.
    r = await client.put(pfad, headers=h(a.planer), json={
        "name": "Ost 2", "start_time": konvoi["start_time"], "status": "planning",
    })
    assert r.status_code == 200, r.text
    r = await client.post(f"{pfad}/vehicles", json={"vehicle_id": str(a.dritter)}, headers=h(a.planer))
    assert r.status_code == 409


async def test_fahrzeug_aus_dem_stamm_nimmt_die_vormerkung_mit(client, geplant):  # noqa: F811
    a = geplant
    r = await client.delete(f"/api/convoys/{a.convoy_id}/vehicles/{a.schluss}", headers=h(a.planer))
    assert r.status_code in (200, 204), r.text
    [plan] = await _liste(client, a)
    assert plan["fahrzeuge"] == []


async def test_entfernen_und_stamm_loeschen(client, geplant):  # noqa: F811
    a = geplant
    r = await client.delete(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}", headers=h(a.planer))
    assert r.status_code == 200 and r.json() == []
    treff = await _wp(a.wps[2])
    assert treff.wartezeit_min == 0  # niemand mehr, auf den der Stamm wartet
    await _planen(client, a)
    async with AsyncSessionLocal() as db:
        assert await db.get(Convoy, uuid.UUID(a.plan["gruppe_id"])) is None
    r = await client.delete(f"/api/convoys/{a.convoy_id}", headers=h(a.admin))
    assert r.status_code in (200, 204), r.text
    async with AsyncSessionLocal() as db:
        assert await db.scalar(select(func.count()).select_from(Convoy).where(Convoy.organization_id == a.org_id)) == 0


async def test_ohne_treffpunkt_und_mit_neuem(client, stamm, netz):  # noqa: F811
    a = stamm
    await _planung(a)
    [plan] = await _planen(client, a, treffpunkt=None)
    async with AsyncSessionLocal() as db:
        gruppe = await db.get(Convoy, uuid.UUID(plan["gruppe_id"]))
        assert geo.wkb_to_point(gruppe.end_point) == {"lat": 48.4, "lon": 11.5}
    r = await client.put(
        f"/api/convoys/{a.convoy_id}/teilungen/{plan['id']}", headers=h(a.planer), json={
            "name": "Ost", "fahrzeuge": [], "ziel": ZIEL, "treffpunkt": {"name": "Hafen", "lat": 48.0, "lon": 13.8},
        },
    )
    assert r.status_code == 200, r.text
    [plan] = r.json()
    neu = await _wp(uuid.UUID(plan["treffpunkt_id"]))
    assert neu.name == "Hafen" and neu.order_index == 4 and neu.convoy_id == a.convoy_id
    async with AsyncSessionLocal() as db:
        ziel = (await db.scalars(select(Waypoint).where(Waypoint.convoy_id == uuid.UUID(plan["gruppe_id"])))).one()
        assert ziel.name == "Schule"
    # Und wieder ohne: Das Ziel ist wieder das Ende, kein Wegpunkt bleibt übrig.
    r = await client.put(
        f"/api/convoys/{a.convoy_id}/teilungen/{plan['id']}", headers=h(a.planer),
        json={"name": "Ost", "fahrzeuge": [], "ziel": ZIEL, "treffpunkt": None},
    )
    [plan] = r.json()
    assert plan["ziel"]["lat"] == 48.4
    async with AsyncSessionLocal() as db:
        assert not (await db.scalars(select(Waypoint).where(Waypoint.convoy_id == uuid.UUID(plan["gruppe_id"])))).all()


async def test_ablehnungen_beim_planen(client, geplant):  # noqa: F811
    a = geplant
    await _planen(client, a, 409, name="West")  # dasselbe Fahrzeug zur selben Zeit
    await _planen(client, a, 409, name="West", fahrzeuge=[str(a.spitze), str(a.dritter)])  # keiner bleibt
    await _planen(client, a, 409, name="West", fahrzeuge=[], treffpunkt=str(a.wps[0]))
    await _planen(client, a, 409, name="West", fahrzeuge=[str(uuid.uuid4())])
    await _planen(client, a, 422, name=" ")
    # Keine Reste der abgelehnten Versuche.
    async with AsyncSessionLocal() as db:
        assert await db.scalar(
            select(func.count()).select_from(Convoy).where(Convoy.parent_convoy_id == a.convoy_id)
        ) == 1
    # Eine Gruppe teilt sich nicht weiter.
    r = await client.post(f"/api/convoys/{a.plan['gruppe_id']}/teilungen", headers=h(a.planer), json={
        "wegpunkt_id": str(a.wps[1]), "name": "X", "ziel": ZIEL,
    })
    assert r.status_code == 409
    for token in (a.beobachter, a.fahrer):
        r = await client.delete(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}", headers=h(token))
        assert r.status_code == 403


async def test_geroutet_wird_nach_dem_groessten_der_noch_mitfaehrt(client, geplant, netz):  # noqa: F811
    """Der Stamm nach allen, die Gruppe nach den Vorgemerkten — auch nach der Teilung."""
    a = geplant
    async with AsyncSessionLocal() as db:
        await db.execute(update(Vehicle).where(Vehicle.id == a.schluss).values(height_cm=390))
        await db.execute(update(Vehicle).where(Vehicle.id == a.spitze).values(height_cm=250))
        await db.commit()
    netz.clear()
    await _rechnen(client, a)
    await _rechnen(client, a, a.plan["gruppe_id"])
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(status="active"))
        await db.commit()
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", json={}, headers=h(a.planer))
    assert r.status_code == 200, r.text
    antwort = await _rechnen(client, a)
    assert antwort["routing_params"]["max_height_m"] == 3.9
    assert antwort["routing_params"]["wegen_rueckkehr"] == ["LKW 12"]
    assert all("3.9" in str(x[1:]) for x in netz), netz


async def test_am_punkt_teilen_ohne_zu_routen(client, geplant, netz):  # noqa: F811
    a, gid = geplant, uuid.UUID(geplant.plan["gruppe_id"])
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(status="active"))
        await db.commit()
        weg = await db.scalar(select(Route.distance_m).where(Route.convoy_id == gid))
    netz.clear()
    [vorher] = await _liste(client, a)
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", json={}, headers=h(a.planer))
    assert r.status_code == 200, r.text
    assert netz == []
    konvoi = r.json()["konvoi"]
    assert konvoi["status"] == "active" and konvoi["geteilt_at"] and konvoi["teilung_geplant"] is False
    [nachher] = await _liste(client, a)
    async with AsyncSessionLocal() as db:
        gruppe = await db.get(Convoy, gid)
        assert geo.wkb_to_point(gruppe.start_point) == {"lat": 48.0, "lon": 10.0} and gruppe.start_time == START
        assert list(await db.scalars(select(ConvoyVehicle.vehicle_id).where(ConvoyVehicle.convoy_id == gid))) == [
            a.schluss
        ]
        assert gruppe.marschfolge_vorher and len(gruppe.marschfolge_vorher) == 3
        namen = list(await db.scalars(
            select(Waypoint.name).where(Waypoint.convoy_id == gid).order_by(Waypoint.order_index)
        ))
        assert namen == ["WP 0", "WP 1", "Schule"]
        route = await db.scalar(select(Route).where(Route.convoy_id == gid))
        gemeinsam = abstand_m(48, 10, 48, 11.5)
        assert route.distance_m == pytest.approx(weg + gemeinsam, abs=5)
        assert geo.linestring_to_geojson(route.geometry)["coordinates"][0] == (10.0, 48.0)
        # Die Zeiten der Gruppe schließen nahtlos an den gemeinsamen Teil an.
        alle = list(await db.scalars(select(Waypoint).where(Waypoint.convoy_id == gid).order_by(Waypoint.order_index)))
        stamm_wp = await db.get(Waypoint, a.wps[1])
        assert abs((alle[1].planned_departure - stamm_wp.planned_departure).total_seconds()) < 2
        assert await db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "convoy.geteilt", AuditLog.target_id == str(a.convoy_id)
        )) == 1
    unterschied = datetime.fromisoformat(nachher["ankunft"]) - datetime.fromisoformat(vorher["ankunft"])
    assert abs(unterschied.total_seconds()) < 5
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", json={}, headers=h(a.planer))
    assert r.status_code == 409 and "schon geteilt" in r.json()["detail"]


async def test_ohne_brauchbare_route_wird_trotzdem_geteilt(client, stamm, netz):  # noqa: F811
    a = stamm
    [plan] = await _planen(client, a)
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{plan['id']}/teilen", headers=h(a.planer), json={
        "vehicle_ids": [str(a.dritter)],
    })
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as db:
        gid = uuid.UUID(plan["gruppe_id"])
        assert await db.scalar(select(Route).where(Route.convoy_id == gid)) is None
        p = (await db.scalars(select(GeplanteTeilung).where(GeplanteTeilung.gruppe_id == gid))).one()
        assert p.geteilt_at and p.fahrzeuge == [str(a.dritter)]


async def test_zusammenfuehren_erledigt_den_plan(client, geplant):  # noqa: F811
    a, gid = geplant, geplant.plan["gruppe_id"]
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(status="active"))
        await db.commit()
    await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}/teilen", json={}, headers=h(a.planer))
    r = await client.post(f"/api/convoys/{gid}/zusammenfuehren", headers=h(a.planer), json={})
    assert r.status_code == 200, r.text
    [plan] = await _liste(client, a)
    assert plan["zusammengefuehrt_at"]
    r = await client.post(f"/api/convoys/{gid}/zusammenfuehren/rueckgaengig", headers=h(a.planer))
    assert r.status_code == 200, r.text
    [plan] = await _liste(client, a)
    assert plan["zusammengefuehrt_at"] is None


async def _faehrt(a, **werte) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(status="active", **werte))
        await db.commit()


async def _teilen(client, a, plan, **kw):  # noqa: F811
    r = await client.post(f"/api/convoys/{a.convoy_id}/teilungen/{plan['id']}/teilen", json=kw, headers=h(a.planer))
    assert r.status_code == 200, r.text


async def test_formular_der_gruppe_kennt_keine_sekunden(client, geplant):  # noqa: F811
    gid = geplant.plan["gruppe_id"]
    async with AsyncSessionLocal() as db:
        ab = (await db.get(Convoy, uuid.UUID(gid))).start_time.replace(second=47)
        await db.execute(update(Convoy).where(Convoy.id == uuid.UUID(gid)).values(start_time=ab))
        await db.commit()
    r = await client.put(f"/api/convoys/{gid}", headers=h(geplant.planer), json={
        "speed_rural_kmh": 60, "start_time": ab.replace(second=0).isoformat(),
    })
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as db:
        k = await db.get(Convoy, uuid.UUID(gid))
        assert k.speed_rural_kmh == 60 and k.start_time == ab


async def test_gruppe_behaelt_die_wartezeit_an_gemeinsamen_punkten(client, geplant):  # noqa: F811
    """West teilt sich an dem Punkt ab, an dem der Stamm auf Ost gewartet hat."""
    a = geplant
    plaene = await _planen(
        client, a, name="West", wegpunkt_id=str(a.wps[2]), fahrzeuge=[str(a.dritter)], treffpunkt=None
    )
    west = next(p for p in plaene if p["name"] == "West")
    await _rechnen(client, a, west["gruppe_id"])
    await _faehrt(a)
    treff = await _wp(a.wps[2])
    assert treff.wartezeit_min > 0
    [vorher] = await _liste(client, a, west["gruppe_id"])
    await _teilen(client, a, west)
    await _rechnen(client, a, west["gruppe_id"])  # auch eine neue Berechnung verliert sie nicht
    async with AsyncSessionLocal() as db:
        kopie = await db.scalar(select(Waypoint).where(
            Waypoint.convoy_id == uuid.UUID(west["gruppe_id"]), Waypoint.name == treff.name
        ))
    assert kopie.wartezeit_min == treff.wartezeit_min
    assert abs((kopie.planned_departure - treff.planned_departure).total_seconds()) < 60
    [nachher] = await _liste(client, a, west["gruppe_id"])
    unterschied = datetime.fromisoformat(nachher["ankunft"]) - datetime.fromisoformat(vorher["ankunft"])
    assert abs(unterschied.total_seconds()) < 60


async def test_die_gruppe_bekommt_ihre_eigene_planfassung(client, geplant):  # noqa: F811
    a, gid = geplant, uuid.UUID(geplant.plan["gruppe_id"])
    await _faehrt(a, fahrt_aufzeichnen=True)
    async with AsyncSessionLocal() as db:
        assert await fahrtaufzeichnung.plan_einfrieren(db, a.convoy_id, datetime.now(timezone.utc))
        await db.commit()
    await _teilen(client, a, a.plan)
    async with AsyncSessionLocal() as db:
        fassungen = list(await db.scalars(
            select(FahrtPlan).where(FahrtPlan.convoy_id == gid).order_by(FahrtPlan.gueltig_ab)
        ))
        route = await db.scalar(select(Route).where(Route.convoy_id == gid))
        vom_stamm = await db.scalar(
            select(func.count()).select_from(FahrtPlan).where(FahrtPlan.convoy_id == a.convoy_id)
        )
    assert len(fassungen) == vom_stamm + 1
    assert fassungen[-1].distance_m == route.distance_m != fassungen[0].distance_m


async def test_fahrzeugwechsel_blockiert_keine_wegpunkte(client, geplant):  # noqa: F811
    """Nur noch das vorgemerkte Fahrzeug im Stamm: Hinweis, aber die Haltezeit lässt sich ändern."""
    a = geplant
    for v in (a.spitze, a.dritter):
        r = await client.delete(f"/api/convoys/{a.convoy_id}/vehicles/{v}", headers=h(a.planer))
        assert r.status_code < 300, r.text
    r = await client.put(
        f"/api/convoys/{a.convoy_id}/waypoints/{a.wps[0]}", headers=h(a.planer), json={"hold_duration_min": 7}
    )
    assert r.status_code == 200, r.text
    [plan] = await _liste(client, a)
    assert any("Mindestens ein Fahrzeug" in x for x in plan["hinweise"])


async def test_teilungspunkt_bleibt_auch_nach_der_teilung(client, geplant):  # noqa: F811
    a = geplant
    await _faehrt(a)
    await _teilen(client, a, a.plan)
    r = await client.post(f"/api/convoys/{a.plan['gruppe_id']}/zusammenfuehren", headers=h(a.planer), json={})
    assert r.status_code == 200, r.text
    r = await client.delete(f"/api/convoys/{a.convoy_id}/waypoints/{a.wps[1]}", headers=h(a.planer))
    assert r.status_code == 409 and "Aktionsseite" in r.json()["detail"]
    r = await client.delete(f"/api/convoys/{a.convoy_id}/waypoints/{a.wps[2]}", headers=h(a.planer))
    assert r.status_code < 300, r.text


async def test_rueckgaengig_laesst_eine_neue_teilung_stehen(client, geplant):  # noqa: F811
    a = geplant
    await _faehrt(a)
    await _teilen(client, a, a.plan)
    gid = a.plan["gruppe_id"]
    r = await client.post(f"/api/convoys/{gid}/zusammenfuehren", headers=h(a.planer), json={
        "treffpunkt": {"name": "Parkplatz", "lat": 48.0, "lon": 11.8},
    })
    assert r.status_code == 200, r.text
    neu = next(w for w in r.json()["konvoi"]["waypoints"] if w["name"] == "Parkplatz")
    async with AsyncSessionLocal() as db:
        await db.execute(update(Waypoint).where(Waypoint.id == uuid.UUID(neu["id"])).values(pending_placement=False))
        db.add(GeplanteTeilung(
            stamm_id=a.convoy_id, gruppe_id=a.convoy_id, wegpunkt_id=uuid.UUID(neu["id"]), fahrzeuge=[],
        ))
        await db.commit()
    r = await client.post(f"/api/convoys/{gid}/zusammenfuehren/rueckgaengig", headers=h(a.planer))
    assert r.status_code == 409 and "Teilung geplant" in r.json()["detail"], r.text


async def test_teilen_waehrend_gerechnet_wird(client, geplant, netz, monkeypatch):  # noqa: F811
    """Die Antwort von GraphHopper kommt nach der Teilung: Sie darf die verbundene Route nicht ersetzen."""
    a, gid = geplant, geplant.plan["gruppe_id"]
    await _faehrt(a)
    rechnen = routing_routes.routing_svc.calculate_route

    async def langsam(*args, **kw):
        antwort = await rechnen(*args, **kw)
        await _teilen(client, a, a.plan)
        return antwort

    monkeypatch.setattr(routing_routes.routing_svc, "calculate_route", langsam)
    r = await client.post(f"/api/convoys/{gid}/calculate-route", headers=h(a.planer))
    assert r.status_code == 409 and "noch einmal berechnen" in r.json()["detail"]
    async with AsyncSessionLocal() as db:
        route = await db.scalar(select(Route).where(Route.convoy_id == uuid.UUID(gid)))
        assert geo.linestring_to_geojson(route.geometry)["coordinates"][0] == (10.0, 48.0)


async def test_ungenutzte_teilung_nach_dem_abschluss_entfernen(client, geplant):  # noqa: F811
    a = geplant
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == a.convoy_id).values(status="completed"))
        await db.commit()
    r = await client.delete(f"/api/convoys/{a.convoy_id}/teilungen/{a.plan['id']}", headers=h(a.planer))
    assert r.status_code == 200, r.text


# ── Ausdrucke ─────────────────────────────────────────────────────────────


@pytest.fixture
def gedruckt(monkeypatch):
    """Was in ein PDF geschrieben wird, als Text (wie in ``test_marschbefehl_fwdv``)."""
    texte: list[str] = []
    for name in ("cell", "multi_cell"):
        echt = getattr(FPDF, name)

        def mitschreiben(self, w=None, h=None, text="", *args, _echt=echt, **kw):
            texte.append(str(text))
            return _echt(self, w, h, text, *args, **kw)

        monkeypatch.setattr(FPDF, name, mitschreiben)
    return texte


async def test_ausdrucke_von_stamm_und_gruppe(client, geplant, gedruckt):  # noqa: F811
    a = geplant

    async def holen(konvoi, was):
        gedruckt.clear()
        r = await client.get(f"/api/convoys/{konvoi}/export/{was}", headers=h(a.planer))
        assert r.status_code == 200, r.text
        return " ".join(gedruckt) if was in ("pdf", "roadbook") else r.content

    for was in ("pdf", "roadbook"):
        text = await holen(a.convoy_id, was)
        assert "Teilung an „WP 1“: „Ost“ fährt eigenständig weiter (Fahrzeuge: LKW 12)" in text, was
        assert "Treffpunkt „WP 2“: „Ost“ schließt wieder auf" in text and "wartet" in text, was
    gpx = (await holen(a.convoy_id, "gpx")).decode()
    assert "Teilung an „WP 1“" in gpx
    # Der eigene Ausdruck der Gruppe nennt ihre Fahrzeuge, obwohl sie noch im Stamm stehen.
    gruppe = a.plan["gruppe_id"]
    text = await holen(gruppe, "pdf")
    assert "LKW 12" in text and "LKW 7" not in text
    assert "Treffpunkt „WP 2“" in await holen(gruppe, "roadbook")
    with zipfile.ZipFile(io.BytesIO(await holen(a.convoy_id, "docx"))) as z:
        docx = z.read("word/document.xml").decode()
    assert "Teilungen und Treffpunkte" in docx and "Ziel der Gruppe: Schule" in docx


async def test_ohne_teilungen_bleibt_der_marschbefehl_wie_er_war(client, stamm, gedruckt):  # noqa: F811
    r = await client.get(f"/api/convoys/{stamm.convoy_id}/export/pdf", headers=h(stamm.planer))
    assert r.status_code == 200 and gedruckt and "Teilungen und Treffpunkte" not in gedruckt
