"""Bilanz der Aktionsseite: Vorschlag, Freigabe, Zurücknehmen — durch die App.

Die Freigabe macht aus Positionsdaten etwas dauerhaft Öffentliches. Deshalb
geht sie nicht, solange ein Konvoi fährt oder die Verzögerung läuft, und was sie
speichert, darf eine spätere Änderung nicht stillschweigend verlieren: Den
Verlauf, aus dem es stammt, gibt es dann vielleicht nicht mehr.
"""
import uuid

import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy, PublicTrackerPost
from app.services import geofabrik
from tests.aktionsseite_bilanz_fixtures import (  # noqa: F401 — Fixture, per Import aktiviert
    beitrag,
    eingabe,
    freigeben,
    geofabrik_index,
    pfad,
    status,
    verlauf_loeschen,
    vor,
)
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    h,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)


@pytest.fixture
async def seite(aktion, client):
    """Eine abgeschlossene Fahrt: 300 Minuten nach Osten, seit gestern vorbei."""
    s = await seite_anlegen(client, aktion)
    await verlauf(aktion, fahrt(aktion.spitze, vor(days=1), 300))
    await status(aktion.convoy_id, "completed")
    return s


async def _gespeichert(convoy_id) -> dict | None:
    async with AsyncSessionLocal() as db:
        return (await db.execute(
            select(PublicTrackerConvoy.bilanz).where(PublicTrackerConvoy.convoy_id == convoy_id)
        )).scalar_one()


async def _holen(client, aktion, seite) -> dict:
    r = await client.get(pfad(seite), headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()


async def test_vorschlag_rechnet_aus_dem_verlauf(aktion, client, seite):
    v = await _holen(client, aktion, seite)
    assert v["freigegeben_at"] is None and v["sperre"] is None and v["hinweise"] == []
    k = v["konvois"][0]
    # 299 Schritte zu 0,01° Länge auf 48,5° Nord.
    assert (k["name"], k["km"], k["km_quelle"], k["fahrzeuge"]) == ("Konvoi Bosnien", 220, "verlauf", 2)
    assert k["laender"] == ["Deutschland", "Österreich"]
    assert v["daten_bis"] > vor(days=0).isoformat()


async def test_fahrtaufzeichnung_zaehlt_wenn_sie_mehr_hat(aktion, client, seite):
    async with AsyncSessionLocal() as db:
        db.add_all([
            FahrtPunkt(
                convoy_id=aktion.convoy_id, vehicle_id=v, fahrzeug_name="LKW 1",
                recorded_at=t, lat=lat, lon=lon,
            )
            for v, t, lat, lon in fahrt(aktion.spitze, vor(days=1), 600)
        ])
        await db.commit()
    k = (await _holen(client, aktion, seite))["konvois"][0]
    assert (k["km"], k["km_quelle"]) == (440, "fahrt")


async def test_strecke_aus_der_fahrtaufzeichnung_wenn_die_seite_spaeter_kam(aktion, client):
    s = await seite_anlegen(client, aktion)
    ganz = fahrt(aktion.spitze, vor(days=1), 300)
    await verlauf(aktion, ganz[200:])
    async with AsyncSessionLocal() as db:
        db.add_all([
            FahrtPunkt(
                convoy_id=aktion.convoy_id, vehicle_id=v, fahrzeug_name="LKW 1",
                recorded_at=t, lat=lat, lon=lon,
            )
            for v, t, lat, lon in ganz
        ])
        await db.commit()
    await status(aktion.convoy_id, "completed")
    await freigeben(client, aktion, s)
    assert (await _gespeichert(aktion.convoy_id))["trail"][0] == [12.1, 48.5]


async def test_freigabe_gesperrt_solange_ein_konvoi_laeuft(aktion, client, seite):
    await status(aktion.convoy_id, "active")
    assert "Konvoi Bosnien" in (await _holen(client, aktion, seite))["sperre"]
    r = await client.put(pfad(seite), json=eingabe(aktion), headers=h(aktion.admin))
    assert r.status_code == 409 and "Konvoi Bosnien" in r.json()["detail"]
    await status(aktion.convoy_id, "completed")
    await freigeben(client, aktion, seite)


async def test_freigabe_wartet_die_verzoegerung_ab(aktion, client):
    s = await seite_anlegen(client, aktion)
    await verlauf(aktion, fahrt(aktion.spitze, vor(minutes=30), 300))
    await status(aktion.convoy_id, "completed")
    r = await client.put(pfad(s), json=eingabe(aktion), headers=h(aktion.admin))
    assert r.status_code == 409
    assert "Uhr" in r.json()["detail"]


async def test_strecke_beginnt_am_start_auch_nach_20_tagen(aktion, client):
    # Die Live-Seite sieht nur die letzten 14 Tage.
    s = await seite_anlegen(client, aktion)
    await verlauf(aktion, fahrt(aktion.spitze, vor(days=20), 300) + fahrt(
        aktion.spitze, vor(days=1), 300, lon0=15.1))
    await status(aktion.convoy_id, "completed")
    await freigeben(client, aktion, s)
    assert (await _gespeichert(aktion.convoy_id))["trail"][0] == [12.1, 48.5]


async def test_aendern_nach_der_retention_behaelt_strecke_und_kilometer(aktion, client, seite):
    await freigeben(client, aktion, seite)
    vorher = await _gespeichert(aktion.convoy_id)
    assert len(vorher["trail"]) >= 2
    await verlauf_loeschen(aktion.convoy_id)
    v = await _holen(client, aktion, seite)
    assert (v["konvois"][0]["km"], v["konvois"][0]["km_quelle"]) == (220, "gespeichert")
    v = await freigeben(client, aktion, seite, dank="Bis nächstes Jahr!")
    assert v["dank"] == "Bis nächstes Jahr!"
    assert await _gespeichert(aktion.convoy_id) == vorher


async def test_konvoi_ohne_position_mit_kilometern_von_hand(aktion, client):
    s = await seite_anlegen(client, aktion)
    await status(aktion.convoy_id, "completed")
    v = await _holen(client, aktion, s)
    assert (v["konvois"][0]["km_quelle"], v["konvois"][0]["km"], v["tage"]) == ("keine", 0, 0)
    await freigeben(client, aktion, s, konvois=[
        {"convoy_id": str(aktion.convoy_id), "km": 900, "laender": []}])
    g = await _gespeichert(aktion.convoy_id)
    assert (g["km"], g["trail"]) == (900, [])


async def test_laender_ohne_index_sind_ein_hinweis(aktion, client, seite, monkeypatch):
    async def weg():
        raise ConnectionError("Geofabrik-Index ist gerade nicht abrufbar")

    monkeypatch.setattr(geofabrik, "index_features", weg)
    v = await _holen(client, aktion, seite)
    assert v["konvois"][0]["laender"] == []
    assert len(v["hinweise"]) == 1 and "Länder" in v["hinweise"][0]


async def test_beitraege_zur_auswahl_nur_freigegebene(aktion, client, seite):
    gut, _ = await beitrag(seite, aktion.convoy_id, vor(days=1, hours=2))
    await beitrag(seite, aktion.convoy_id, vor(days=1, hours=2), status="wartet")
    # Erst nach der Rückkehr geschickt: Gerade dann kommen die meisten.
    spaet, _ = await beitrag(seite, aktion.convoy_id, vor(hours=5))
    # Die Presse hat ihn für später vorgesehen.
    await beitrag(seite, aktion.convoy_id, vor(hours=5), not_before=vor(days=-2))
    v = await _holen(client, aktion, seite)
    assert [b["id"] for b in v["beitraege"]] == [spaet, gut]
    assert all(b["in_bilanz"] and b["bild_id"] for b in v["beitraege"])
    v = await freigeben(client, aktion, seite, beitraege=[gut])
    assert {b["id"]: b["in_bilanz"] for b in v["beitraege"]} == {gut: True, spaet: False}


async def test_nur_admin_und_nur_eigene_seite(aktion, client, seite):
    for methode in ("GET", "PUT", "DELETE"):
        koerper = {"json": eingabe(aktion)} if methode == "PUT" else {}
        r = await client.request(methode, pfad(seite), headers=h(aktion.fahrer), **koerper)
        assert r.status_code == 403, methode
        r = await client.request(
            methode, pfad({"id": uuid.uuid4()}), headers=h(aktion.admin), **koerper)
        assert r.status_code == 404, methode


async def test_grenzen_der_eingabe(aktion, client, seite):
    wartend, _ = await beitrag(seite, aktion.convoy_id, vor(days=1, hours=2), status="wartet")
    zahl = {"wert": "1", "bezeichnung": "x"}
    konvoi = {"convoy_id": str(aktion.convoy_id), "km": 1, "laender": []}
    for falsch in (
        {"zahlen": [zahl] * 7},
        {"zahlen": [{"wert": "1" * 21, "bezeichnung": "x"}]},
        {"zahlen": [{"wert": "1", "bezeichnung": "x" * 41}]},
        {"dank": "x" * 501},
        {"konvois": [{**konvoi, "convoy_id": str(uuid.uuid4())}]},
        {"konvois": []},
        {"konvois": [konvoi, konvoi]},
        {"konvois": [{**konvoi, "km": -1}]},
        {"beitraege": [wartend]},
    ):
        r = await client.put(pfad(seite), json=eingabe(aktion, **falsch), headers=h(aktion.admin))
        assert r.status_code == 422, falsch
    assert await _gespeichert(aktion.convoy_id) is None


async def test_zuruecknehmen_leert_alles(aktion, client, seite):
    b, _ = await beitrag(seite, aktion.convoy_id, vor(days=1, hours=2))
    await freigeben(client, aktion, seite, beitraege=[b])
    r = await client.delete(pfad(seite), headers=h(aktion.admin))
    assert r.status_code == 204
    async with AsyncSessionLocal() as db:
        t = await db.get(PublicTracker, uuid.UUID(seite["id"]))
        assert (t.bilanz, t.bilanz_freigegeben_at, t.bilanz_von_id) == (None, None, None)
        p = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.public_id == b))).scalar_one()
        assert (p.in_bilanz, p.bilanz_position) == (False, None)
    assert await _gespeichert(aktion.convoy_id) is None


async def test_liste_nennt_die_freigabe(aktion, client, seite):
    async def stand():
        r = await client.get("/api/org/aktionsseiten", headers=h(aktion.admin))
        return r.json()[0]["bilanz_freigegeben_at"]

    assert await stand() is None
    await freigeben(client, aktion, seite)
    assert await stand() is not None
