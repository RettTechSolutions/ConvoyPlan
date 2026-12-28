"""Bilanz, Fotos und Fahrtbericht nach dem Zusammenführen: Nichts zählt doppelt, nichts fehlt."""

import pytest
from sqlalchemy import delete, select, update

from app.api.routes import fahrt as fahrt_routen
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.public_tracker import PublicTrackerConvoy, PublicTrackerPost
from app.services import aktionsseite as a
from app.services import aktionsseite_bilanz, aktionsseite_korrektur, fahrtaufzeichnung, geofabrik
from app.services.positionsverlauf import abstand_m
from tests.aktionsseite_bilanz_fixtures import beitrag
from tests.aktionsseite_fixtures import aktion, client, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_aktionsseite_teilung import _seite, _sql, fahrt, m, nutz  # noqa: F401
from tests.test_aktionsseite_zusammenfuehren import (  # noqa: F401
    GETEILT,
    NORDEN,
    WANN,
    danach,
    nahe,
    heim,
    reise,
    weg,
    zusammen,
    ABZWEIG,
    nachtragen,
)
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401


@pytest.fixture(autouse=True)
def ohne_netz(monkeypatch):
    async def index():
        raise ConnectionError

    monkeypatch.setattr(geofabrik, "index_features", index)


async def abschliessen(f):
    await _sql(update(Convoy).where(Convoy.id.in_([f.convoy_id, f.gruppe])).values(status="completed"))


async def freigeben(f, jetzt=m(5000)):
    async with AsyncSessionLocal() as db:
        t = await _seite(db, f)
        v = await aktionsseite_bilanz.vorschlag(db, t, jetzt)
        await aktionsseite_bilanz.freigeben(
            db, t, dank=None, zahlen=[], tage=1,
            konvois={z["convoy_id"]: {"km": z["km"], "laender": []} for z in v["konvois"]},
            beitraege={b["id"] for b in v["beitraege"]}, user_id=f.users[0], jetzt=jetzt,
        )
        await db.commit()
        return v, await a.nutzlast(db, await _seite(db, f), jetzt)


async def test_jeder_lkw_und_jeder_kilometer_einmal(reise):
    await danach(reise)
    await abschliessen(reise)
    v, n = await freigeben(reise)
    s, g = v["konvois"]
    assert (s["fahrzeuge"], g["fahrzeuge"]) == (3, 2)
    assert (s["lkw"], g["lkw"]) == (1, 2)
    # Hin 149, nach Osten und zurück 149, heim 149; Norden und zurück 111.
    assert 430 <= s["km"] <= 465 and 250 <= g["km"] <= 270
    echt = s["km"] + 2 * (g["km"] + 149)
    assert n["bilanz"]["vehicles"] == 3
    assert abs(n["bilanz"]["km_together"] - echt) < 25
    ks, kg = n["convoys"]
    assert nahe(kg["trail"], NORDEN) < 1000 and all(lat < 48.01 for _, lat in ks["trail"])
    assert not ks["merged"] and not kg["merged"]


async def test_gruppe_nicht_auf_der_seite(reise):
    """Dann zählen ihre Lkw beim Stamm, sonst fehlten sie ganz."""
    await danach(reise)
    await _sql(delete(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.gruppe))
    await abschliessen(reise)
    v, n = await freigeben(reise)
    assert v["konvois"][0]["lkw"] == n["bilanz"]["vehicles"] == 3


async def test_wer_frueher_zurueckkam_zaehlt_nicht_die_ganze_gruppe(reise):
    """Die Spitze kam bei 560 zurück, der Dritte fuhr allein noch 450 km weiter."""
    await zusammen(reise, WANN, reise.gruppe, vehicle_ids=[reise.spitze])
    await nachtragen(reise.convoy_id, heim(reise.spitze) + heim(reise.schluss, 1))
    await nachtragen(reise.gruppe, weg(reise.dritter, 610, ABZWEIG, (44.0, 12.0)))
    await abschliessen(reise)
    v, n = await freigeben(reise)
    s, g = v["konvois"]
    assert (s["lkw"], g["lkw"]) == (1, 2)
    # Der Schließende 450, der Dritte 700, die Spitze 260 in der Gruppe und 150 heim.
    assert abs(n["bilanz"]["km_together"] - (s["km"] + g["km"] + 260 + 149)) < 30


async def test_bilanz_von_vor_dem_update(reise):
    """Eine gespeicherte Fassung ohne die neuen Zahlen rechnet wie bisher."""
    assert aktionsseite_bilanz.gesamt([{"km": 100, "fahrzeuge": 3, "laender": []}])["km"] == 300


async def test_foto_nach_der_rueckkehr_steht_beim_stamm(reise):
    frueh, _ = await beitrag(reise.seite, reise.gruppe, m(300))
    spaet, _ = await beitrag(reise.seite, reise.gruppe, m(640))
    await danach(reise)
    s, g = await nutz(reise, 850)
    assert ([p["id"] for p in s["posts"]], [p["id"] for p in g["posts"]]) == ([spaet], [frueh])
    assert s["posts"][0]["position"]["lat"] == 48.0
    await abschliessen(reise)
    v, n = await freigeben(reise)
    assert {b["id"]: b["convoy_id"] for b in v["beitraege"]} == {spaet: reise.convoy_id, frueh: reise.gruppe}
    s, g = n["convoys"]
    assert ([p["id"] for p in s["posts"]], [p["id"] for p in g["posts"]]) == ([spaet], [frueh])
    assert s["posts"][0]["position"] and g["posts"][0]["position"]


async def test_presse_legt_ein_spaetes_foto_in_den_norden(reise):
    """Zu Hause geschickt, im Norden aufgenommen."""
    spaet, _ = await beitrag(reise.seite, reise.gruppe, m(640))
    await danach(reise)
    async with AsyncSessionLocal() as db:
        seite = await _seite(db, reise)
        p = await db.scalar(select(PublicTrackerPost).where(PublicTrackerPost.public_id == spaet))
        st, gruppe = await aktionsseite_korrektur.strecken(db, seite, p, m(850))
        assert st.aktuell.lat == 48.0
        assert min(abstand_m(lat, lon, *NORDEN) for lon, lat in gruppe.weg) < 1000
        post, _ = await aktionsseite_korrektur.ort_setzen(db, seite, p.id, 48.2, 12.0, m(850))
        assert post.taken_at < m(WANN)
        post.created_at = m(645)
        await db.commit()
    s, g = await nutz(reise, 850)
    assert ([p["id"] for p in s["posts"]], [p["id"] for p in g["posts"]]) == ([], [spaet])
    assert abs(g["posts"][0]["position"]["lat"] - 48.2) < 0.05


async def test_stamm_nicht_auf_der_seite_foto_bleibt(reise):
    spaet, _ = await beitrag(reise.seite, reise.gruppe, m(640))
    await danach(reise)
    await _sql(delete(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.convoy_id))
    [g] = await nutz(reise, 850)
    assert [p["id"] for p in g["posts"]] == [spaet]


async def test_fahrtbericht_nennt_die_gruppe_statt_einer_luecke(reise):
    await danach(reise)
    async with AsyncSessionLocal() as db:
        for minute in (GETEILT - 5, WANN + 5):
            db.add(FahrtPunkt(convoy_id=reise.convoy_id, vehicle_id=reise.spitze, fahrzeug_name="LKW 1",
                              recorded_at=m(minute), lat=48.0, lon=12.0))
        for minute in (GETEILT - 5, WANN + 5):
            db.add(FahrtPunkt(convoy_id=reise.convoy_id, vehicle_id=reise.schluss, fahrzeug_name="LKW 2",
                              recorded_at=m(minute), lat=48.0, lon=12.0))
        await db.commit()
        antwort = fahrt_routen.antwort_bauen(await fahrtaufzeichnung.daten_laden(db, reise.convoy_id))
    assert {lk.name: lk.in_gruppe for lk in antwort.luecken} == {"LKW 1": "Ost", "LKW 2": None}
