"""Gruppen wieder zusammenführen (``services/konvoi_zusammenfuehren.py``), durch die App.

Die Zusagen: Ein Schritt holt alle zurück; die Gruppe bleibt mit ihren Fahrzeugen lesbar;
„Rückgängig“ stellt den Planungsstand wieder her und überschreibt nie, was inzwischen
jemand geändert hat.
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.public_tracker import PublicTracker, VehiclePositionTrail
from app.models.route import Route
from app.models.share_link import ConvoyShareLink
from app.models.waypoint import Waypoint
from app.models.zusammenfuehrung import GruppenFahrt, Zusammenfuehrung
from app.services import geometry as geo
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import (  # noqa: F401
    T0,
    _gruppe,
    _konvoi,
    _marsch,
    _setzen,
    _verschieben,
    _zeilen,
    stamm,
)


async def _zurueck(client, a, gruppe, token=None, **koerper):  # noqa: F811
    return await client.post(
        f"/api/convoys/{gruppe}/zusammenfuehren", json=koerper, headers=h(token or a.planer)
    )


async def _rueckgaengig(client, a, gruppe):  # noqa: F811
    return await client.post(f"/api/convoys/{gruppe}/zusammenfuehren/rueckgaengig", headers=h(a.planer))


async def _anzahl(modell, *bedingung):
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(func.count()).select_from(modell).where(*bedingung))


async def _punkt(modell, gruppe, fahrzeug, lon):
    werte = {"convoy_id": gruppe, "vehicle_id": fahrzeug, "recorded_at": datetime.now(timezone.utc), "lat": 48.4}
    async with AsyncSessionLocal() as db:
        db.add(modell(**werte, lon=lon, **({"fahrzeug_name": "LKW"} if modell is FahrtPunkt else {})))
        await db.commit()


async def test_alle_zurueck(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)
    await _punkt(VehiclePositionTrail, gruppe, stamm.schluss, 12.9)
    await _punkt(FahrtPunkt, gruppe, stamm.schluss, 12.9)
    fahrt = await _anzahl(FahrtPunkt, FahrtPunkt.convoy_id == stamm.convoy_id)
    r = await _zurueck(client, stamm, gruppe)
    assert r.status_code == 200, r.text
    assert r.json()["konvoi"]["id"] == str(stamm.convoy_id)

    assert await _marsch(gruppe) == []
    # Der Schließende des Stamms fuhr mit der Gruppe: Er kommt wie die anderen hinten dran.
    assert [p for _, p in await _marsch(stamm.convoy_id)] == [0, 1, 2]
    k = await _konvoi(gruppe)
    assert k.status == "completed" and k.zusammengefuehrt_at == k.abgeschlossen_at is not None
    async with AsyncSessionLocal() as db:
        fahrten = list(await db.scalars(select(GruppenFahrt).where(GruppenFahrt.gruppe_id == gruppe)))
    assert {f.vehicle_id for f in fahrten} == {stamm.schluss, stamm.dritter}
    assert all(f.von == k.geteilt_at or f.von >= k.geteilt_at for f in fahrten)
    assert all(f.bis == k.zusammengefuehrt_at for f in fahrten)
    # Der Verlauf geht mit, die Aufzeichnung des Abstechers bleibt bei der Gruppe.
    assert await _anzahl(
        VehiclePositionTrail, VehiclePositionTrail.convoy_id == stamm.convoy_id, VehiclePositionTrail.lon == 12.9
    ) == 1
    assert await _anzahl(FahrtPunkt, FahrtPunkt.convoy_id == stamm.convoy_id) == fahrt
    assert await _anzahl(AuditLog, AuditLog.org_id == stamm.org_id, AuditLog.action == "convoy.zusammengefuehrt") == 1


async def test_nur_ein_teil(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)
    r = await _zurueck(client, stamm, gruppe, vehicle_ids=[str(stamm.dritter)])
    assert r.status_code == 200, r.text
    assert await _marsch(gruppe) == [(stamm.schluss, 0)]
    k = await _konvoi(gruppe)
    assert (k.status, k.zusammengefuehrt_at) == ("active", None) or k.zusammengefuehrt_at is None
    # Und danach der Rest.
    assert (await _zurueck(client, stamm, gruppe)).status_code == 200
    assert (await _konvoi(gruppe)).zusammengefuehrt_at is not None
    assert await _anzahl(GruppenFahrt, GruppenFahrt.gruppe_id == gruppe) == 2


async def test_leere_gruppe_laesst_sich_abschliessen(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    assert (await _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id)).status_code == 200
    assert (await _zurueck(client, stamm, gruppe)).status_code == 200
    assert (await _konvoi(gruppe)).status == "completed"


async def test_nur_ein_spitzenfuehrer(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss)
    await _setzen(ConvoyVehicle, ConvoyVehicle.convoy_id == gruppe, sonderfunktion="spitzenführer")
    r = await _zurueck(client, stamm, gruppe)
    assert any("nicht mehr Spitzenführer" in t for t in r.json()["hinweise"])
    spitzen = [z.vehicle_id for z in await _zeilen(ConvoyVehicle, stamm.convoy_id) if z.sonderfunktion == "spitzenführer"]
    assert spitzen == [stamm.spitze]


async def test_schliessender_des_stamms_bleibt_hinten(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss)
    await _setzen(ConvoyVehicle, ConvoyVehicle.vehicle_id == stamm.dritter, sonderfunktion="schließender")
    await _zurueck(client, stamm, gruppe)
    assert [v for v, _ in await _marsch(stamm.convoy_id)] == [stamm.spitze, stamm.schluss, stamm.dritter]


async def test_marschfolge_wie_vor_der_teilung(client, stamm):  # noqa: F811
    vorher = [v for v, _ in await _marsch(stamm.convoy_id)]
    gruppe = await _gruppe(client, stamm, vorher[0], vorher[1])
    assert (await _zurueck(client, stamm, gruppe, marschfolge="vorher")).status_code == 200
    assert await _marsch(stamm.convoy_id) == [(v, i) for i, v in enumerate(vorher)]


async def test_marschfolge_vorher_unbekannt(client, stamm):  # noqa: F811
    """Vor dem Update geteilt: hinten anhängen, mit Hinweis."""
    gruppe = await _gruppe(client, stamm, stamm.spitze)
    await _setzen(Convoy, Convoy.id == gruppe, marschfolge_vorher=None)
    r = await _zurueck(client, stamm, gruppe, marschfolge="vorher")
    assert r.status_code == 200 and any("Marschfolge" in t for t in r.json()["hinweise"])
    assert (await _marsch(stamm.convoy_id))[-1] == (stamm.spitze, 2)


async def test_zurueck_zum_start_ueber_einen_treffpunkt(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    r = await _zurueck(client, stamm, gruppe, ziel="start", treffpunkt={"name": "Rasthof", "lat": 48.0, "lon": 11.0})
    assert r.status_code == 200, r.text
    wps = await _zeilen(Waypoint, stamm.convoy_id, Waypoint.order_index)
    assert [w.name for w in wps] == ["WP 0", "WP 1", "WP 2", "WP 3", "Bisheriges Ziel", "Rasthof"]
    assert geo.waypoint_coords(wps[4])["lon"] == 14.0
    # Die Sondergenehmigung galt der Zufahrt zum alten Ziel und bleibt dort.
    assert wps[4].zufahrt_ausnahme is True
    k = await _konvoi(stamm.convoy_id)
    assert geo.wkb_to_point(k.end_point) == {"lat": 48.0, "lon": 10.0} and k.ziel_zufahrt_ausnahme is False
    async with AsyncSessionLocal() as db:
        z = await db.scalar(select(Zusammenfuehrung).where(Zusammenfuehrung.gruppe_id == gruppe))
    assert (z.ziel_lat, z.ziel_lon, z.distance_m) == (48.0, 14.0, 298000) and z.route is not None


async def test_ohne_neues_ziel_bleibt_die_route(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    assert (await _zurueck(client, stamm, gruppe)).status_code == 200
    assert len(await _zeilen(Waypoint, stamm.convoy_id)) == 4
    # Das Ziel ist schon dort.
    gruppe = await _gruppe(client, stamm, name="Noch eine")
    assert (await _zurueck(client, stamm, gruppe, ziel={"lat": 48.0, "lon": 14.0})).status_code == 200
    assert len(await _zeilen(Waypoint, stamm.convoy_id)) == 4


async def test_abgelehnt(client, stamm):  # noqa: F811
    assert (await _zurueck(client, stamm, stamm.convoy_id)).status_code == 409
    assert (await _zurueck(client, stamm, uuid.uuid4())).status_code == 404
    gruppe = await _gruppe(client, stamm)
    assert (await _zurueck(client, stamm, gruppe, token=stamm.beobachter)).status_code == 403
    assert (await _zurueck(client, stamm, gruppe, vehicle_ids=[])).status_code == 422
    assert (await _zurueck(client, stamm, gruppe, vehicle_ids=[str(stamm.dritter)])).status_code == 409
    for konvoi in (gruppe, stamm.convoy_id):
        await _setzen(Convoy, Convoy.id == konvoi, status="completed")
        r = await _zurueck(client, stamm, gruppe)
        assert r.status_code == 409 and "abgeschlossen" in r.json()["detail"]
        await _setzen(Convoy, Convoy.id == konvoi, status="active")
    assert await _marsch(gruppe) == [(stamm.schluss, 0)]


async def test_freigegebene_bilanz(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    seite = await seite_anlegen(client, stamm)
    await _setzen(PublicTracker, PublicTracker.id == uuid.UUID(seite["id"]), bilanz_freigegeben_at=T0)
    r = await _zurueck(client, stamm, gruppe)
    assert r.status_code == 409 and "Bilanz" in r.json()["detail"]


async def test_zusammengefuehrte_gruppe_bleibt_zu(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    assert (await _zurueck(client, stamm, gruppe)).status_code == 409
    r = await client.put(f"/api/convoys/{gruppe}", json={"status": "active"}, headers=h(stamm.planer))
    assert r.status_code == 409, r.text
    r = await client.post(
        f"/api/convoys/{gruppe}/vehicles", json={"vehicle_id": str(stamm.schluss)}, headers=h(stamm.planer)
    )
    assert r.status_code == 409


async def _link(konvoi, a, scope="driver") -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        link = ConvoyShareLink(
            id=uuid.uuid4(), convoy_id=konvoi, slug=uuid.uuid4().hex[:12], scope=scope, created_by_id=a.users[0]
        )
        db.add(link)
        await db.commit()
        return link.id


async def _gesperrt(link) -> bool:
    async with AsyncSessionLocal() as db:
        return (await db.get(ConvoyShareLink, link)).revoked


async def test_eigene_fahrer_links_der_gruppe(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    eigener, lesen, vom_stamm = await _link(gruppe, stamm), await _link(gruppe, stamm, "track"), await _link(stamm.convoy_id, stamm)
    r = await _zurueck(client, stamm, gruppe)
    assert any("Fahrer-Links" in t for t in r.json()["hinweise"])
    assert [await _gesperrt(x) for x in (eigener, lesen, vom_stamm)] == [True, False, False]
    assert (await _rueckgaengig(client, stamm, gruppe)).status_code == 200
    assert await _gesperrt(eigener) is False


async def _planung(konvoi, gruppe):
    k = await _konvoi(konvoi)
    (route,) = await _zeilen(Route, konvoi)
    return (
        geo.wkb_to_point(k.end_point), k.ziel_zufahrt_ausnahme, route.id, route.distance_m,
        [(w.id, w.name, w.order_index, w.planned_arrival, w.hold_duration_min)
         for w in await _zeilen(Waypoint, konvoi, Waypoint.order_index)],
        [(z.convoy_id, z.vehicle_id, z.position, z.sonderfunktion, z.umgezogen_at)
         for i in (konvoi, gruppe) for z in await _zeilen(ConvoyVehicle, i, ConvoyVehicle.position)],
        (await _konvoi(gruppe)).status, (await _konvoi(gruppe)).zusammengefuehrt_at,
    )


async def test_rueckgaengig(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)
    vorher = await _planung(stamm.convoy_id, gruppe)
    await _zurueck(client, stamm, gruppe, ziel="start", treffpunkt={"name": "R", "lat": 48.0, "lon": 11.0})
    # Was die Routenberechnung danach schreibt, zählt nicht als Änderung.
    await _setzen(Route, Route.convoy_id == stamm.convoy_id, distance_m=600000)
    await _setzen(Waypoint, Waypoint.convoy_id == stamm.convoy_id, planned_arrival=datetime(2026, 12, 30, 8))
    await _setzen(ConvoyVehicle, ConvoyVehicle.vehicle_id == stamm.schluss, vehicle_status="breakdown")
    r = await _rueckgaengig(client, stamm, gruppe)
    assert r.status_code == 200, r.text
    assert await _planung(stamm.convoy_id, gruppe) == vorher
    assert await _anzahl(GruppenFahrt, GruppenFahrt.gruppe_id == gruppe) == 0
    # Gemeldetes bleibt.
    assert {z.vehicle_status for z in await _zeilen(ConvoyVehicle, gruppe) if z.vehicle_id == stamm.schluss} == {"breakdown"}
    assert (await _rueckgaengig(client, stamm, gruppe)).status_code == 409
    assert (await _zurueck(client, stamm, gruppe)).status_code == 200


async def test_rueckgaengig_ueberschreibt_nichts(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    await _setzen(Waypoint, Waypoint.id == stamm.wps[0], name="Umbenannt")
    r = await _rueckgaengig(client, stamm, gruppe)
    assert r.status_code == 409 and "geändert" in r.json()["detail"]
    assert await _marsch(gruppe) == []


async def test_rueckgaengig_nur_eine_stunde(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    await _setzen(
        Zusammenfuehrung, Zusammenfuehrung.gruppe_id == gruppe,
        wann=datetime.now(timezone.utc) - timedelta(minutes=61),
    )
    assert (await _rueckgaengig(client, stamm, gruppe)).status_code == 409


async def test_doppelklick(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    antworten = await asyncio.gather(*(_zurueck(client, stamm, gruppe, ziel="start") for _ in range(3)))
    assert sorted(r.status_code for r in antworten) == [200, 409, 409]
    assert len(await _zeilen(Waypoint, stamm.convoy_id)) == 5


async def test_zusammenfuehren_und_verschieben_zugleich(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)
    a, b = await asyncio.gather(
        _zurueck(client, stamm, gruppe),
        _verschieben(client, stamm, gruppe, stamm.schluss, stamm.convoy_id),
    )
    assert a.status_code == 200 and b.status_code in (200, 409), (a.text, b.text)
    assert len(await _marsch(stamm.convoy_id)) == 3


async def test_verschieben_in_die_zusammengefuehrte_gruppe(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    r = await _verschieben(client, stamm, stamm.convoy_id, stamm.schluss, gruppe)
    assert r.status_code == 409


async def test_gruppe_loeschen_erst_ohne_aktionsseite(client, stamm):  # noqa: F811
    """Mit ihr ginge, wo ihre Fahrzeuge waren: Ihr Abstecher stünde dann in der Strecke des Stamms."""
    seite = await seite_anlegen(client, stamm)
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    r = await client.delete(f"/api/convoys/{gruppe}", headers=h(stamm.admin))
    assert r.status_code == 409 and "Aktionsseite" in r.json()["detail"]
    r = await client.delete(f"/api/org/aktionsseiten/{seite['id']}", headers=h(stamm.admin))
    assert r.status_code == 204, r.text
    assert (await client.delete(f"/api/convoys/{gruppe}", headers=h(stamm.admin))).status_code == 204


async def test_ohne_stamm_ist_sie_ein_gewoehnlicher_konvoi(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    await _setzen(Convoy, Convoy.id == gruppe, parent_convoy_id=None)
    r = await client.put(f"/api/convoys/{gruppe}", json={"status": "active"}, headers=h(stamm.planer))
    assert r.status_code == 200 and r.json()["zusammengefuehrt_at"] is None
    await _setzen(Convoy, Convoy.id == gruppe, parent_convoy_id=stamm.convoy_id)


async def test_rueckgaengig_nach_der_routenberechnung(client, stamm):  # noqa: F811
    """Sie nummeriert die Wegpunkte neu und ordnet Vorschläge ein. Beides ist keine Änderung von Hand."""
    wps = await _zeilen(Waypoint, stamm.convoy_id, Waypoint.order_index)
    await client.delete(f"/api/convoys/{stamm.convoy_id}/waypoints/{wps[1].id}", headers=h(stamm.planer))
    await _setzen(Waypoint, Waypoint.id == wps[0].id, order_index=9, pending_placement=True)
    gruppe = await _gruppe(client, stamm)
    vorher = await _planung(stamm.convoy_id, gruppe)
    assert (await _zurueck(client, stamm, gruppe, ziel="start")).status_code == 200
    nachher = await _zeilen(Waypoint, stamm.convoy_id, Waypoint.order_index)
    assert not any(w.pending_placement for w in nachher)
    for i, w in enumerate(nachher):
        await _setzen(Waypoint, Waypoint.id == w.id, order_index=i)
    r = await _rueckgaengig(client, stamm, gruppe)
    assert r.status_code == 200, r.text
    assert await _planung(stamm.convoy_id, gruppe) == vorher


async def test_rueckgaengig_nach_neuer_startzeit(client, stamm):  # noqa: F811
    gruppe = await _gruppe(client, stamm)
    await _zurueck(client, stamm, gruppe)
    await _setzen(Convoy, Convoy.id == stamm.convoy_id, start_time=datetime(2026, 12, 31, 5))
    assert (await _rueckgaengig(client, stamm, gruppe)).status_code == 409


async def test_ruecknehmbar_steht_in_der_antwort(client, stamm):  # noqa: F811
    """Auch bei einem Teil: Ziel und Wegpunkte des Stamms haben sich ja geändert."""
    gruppe = await _gruppe(client, stamm, stamm.schluss, stamm.dritter)

    async def bis():
        liste = (await client.get("/api/convoys/", headers=h(stamm.planer))).json()
        return {k["id"]: k["ruecknehmbar_bis"] for k in liste}

    assert (await bis())[str(gruppe)] is None
    await _zurueck(client, stamm, gruppe, vehicle_ids=[str(stamm.dritter)])
    werte = await bis()
    assert datetime.fromisoformat(werte[str(gruppe)]) > datetime.now(timezone.utc) + timedelta(minutes=58)
    assert werte[str(stamm.convoy_id)] is None
    await _setzen(Zusammenfuehrung, Zusammenfuehrung.gruppe_id == gruppe,
                  wann=datetime.now(timezone.utc) - timedelta(minutes=61))
    assert (await bis())[str(gruppe)] is None
