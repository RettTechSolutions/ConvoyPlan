"""„Ort ändern“ über die Konvois einer Seite hinweg.

Ein Foto-Link gilt nach dem Teilen weiter; ein Foto aus dem Norden kommt deshalb
womöglich über den Zugang des Stamms. Die Presse legt es auf den Weg der Gruppe.
"""
import uuid

import pytest
from sqlalchemy import delete, select, update

from app.database import AsyncSessionLocal
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy, PublicTrackerPost
from app.services import aktionsseite_korrektur as ko
from tests.aktionsseite_bilanz_fixtures import beitrag
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_aktionsseite_teilung import _seite, _sql, fahrt, m, nutz, verlauf  # noqa: F401
from tests.test_aktionsseite_zusammenfuehren import NORDEN, OSTEN, WANN, danach, nahe, reise, zusammen  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import stamm  # noqa: F401

# Nur die Gruppe kam hier vorbei. Weit genug von ihrem Halt (Schutzbereich bis 30 km).
UNTERWEGS = (48.1, 12.0)


async def _foto(f, t, **mehr):
    return await beitrag(f.seite, f.convoy_id, t, created_at=t, **mehr)


async def _id(foto) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(PublicTrackerPost.id).where(PublicTrackerPost.public_id == foto))


async def _wege(f, foto, minute):
    async with AsyncSessionLocal() as db:
        return await ko.strecken_zum_beitrag(db, await _seite(db, f), await _id(foto), m(minute))


async def _legen(f, foto, ort, minute):
    async with AsyncSessionLocal() as db:
        await ko.ort_setzen(db, await _seite(db, f), await _id(foto), *ort, m(minute))
        await db.commit()


async def _gezeigt_bei(foto):
    async with AsyncSessionLocal() as db:
        return await db.scalar(select(PublicTrackerPost.gezeigt_bei).where(PublicTrackerPost.public_id == foto))


def _wo(konvois, foto) -> list[int]:
    return [i for i, k in enumerate(konvois) for p in k["posts"] if p["id"] == foto]


async def test_die_karte_zeigt_die_wege_aller_konvois(reise):
    foto, _ = await _foto(reise, m(100))
    s, g = await nutz(reise, WANN)
    eigene, andere = await _wege(reise, foto, WANN)
    assert (eigene.convoy_id, eigene.weg, eigene.name) == (reise.convoy_id, s["trail"], s["name"])
    # Nie mehr als die Seite: dieselbe Linie wie dort.
    assert (andere.convoy_id, andere.weg, andere.name) == (reise.gruppe, g["trail"], g["name"])
    assert nahe([(x.lon, x.lat) for x in andere.stellen], UNTERWEGS) < 1500


async def test_foto_auf_den_weg_der_gruppe_legen_und_zurueck(reise):
    foto, _ = await _foto(reise, m(100))
    assert _wo(await nutz(reise, WANN), foto) == [0]
    await _legen(reise, foto, UNTERWEGS, WANN)
    konvois = await nutz(reise, WANN)
    assert _wo(konvois, foto) == [1] and await _gezeigt_bei(foto) == reise.gruppe
    ort = konvois[1]["posts"][0]["position"]
    assert nahe([(ort["lon"], ort["lat"])], UNTERWEGS) < 1500
    [eigene, _] = await _wege(reise, foto, WANN)
    assert (eigene.convoy_id, eigene.aktuell.lat) == (reise.gruppe, ort["lat"])
    # Der Zugang bleibt, wie er war: An ihm hängen Tagesgrenzen und Alben.
    async with AsyncSessionLocal() as db:
        p = await db.get(PublicTrackerPost, await _id(foto))
        assert p.convoy_id == reise.convoy_id
    await _legen(reise, foto, (48.0, 12.5), WANN)
    assert _wo(await nutz(reise, WANN), foto) == [0] and await _gezeigt_bei(foto) is None


async def test_auf_dem_gemeinsamen_stueck_bleibt_es_beim_konvoi(reise):
    foto, _ = await _foto(reise, m(100))
    await _legen(reise, foto, (48.0, 11.0), WANN)
    assert await _gezeigt_bei(foto) is None
    await _legen(reise, foto, UNTERWEGS, WANN)
    await _legen(reise, foto, (48.0, 11.0), WANN)
    assert await _gezeigt_bei(foto) == reise.gruppe


async def test_foto_vom_jetzigen_halt_erscheint_dadurch_nicht_frueher(reise):
    """Der Stamm steht noch im Osten, wo das Foto entstand; im Norden war niemand mehr."""
    await _sql(update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.convoy_id)
               .values(destination_lat=48.0, destination_lon=15.0))
    foto, _ = await _foto(reise, m(300))
    assert _wo(await nutz(reise, 500), foto) == []
    # Die Gruppe fährt zur Stichzeit schon wieder, von ihr aus dürfte es hinaus.
    await _legen(reise, foto, UNTERWEGS, 545)
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerPost, await _id(foto))).gezeigt_bei == reise.gruppe
    assert _wo(await nutz(reise, 545), foto) == []
    await danach(reise)
    assert _wo(await nutz(reise, 820), foto) == [1]


async def test_gelegt_zur_gruppe_bleibt_nach_dem_zusammenfuehren(reise):
    foto, _ = await _foto(reise, m(100))
    await _legen(reise, foto, UNTERWEGS, WANN)
    await danach(reise)
    assert _wo(await nutz(reise, 820), foto) == [1]


async def test_faellt_der_konvoi_von_der_seite_steht_es_wieder_beim_alten(reise):
    foto, _ = await _foto(reise, m(100))
    await _legen(reise, foto, UNTERWEGS, WANN)
    await _sql(delete(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.gruppe))
    assert await _gezeigt_bei(foto) is None
    assert _wo(await nutz(reise, WANN), foto) in ([0], [])


async def test_in_der_bilanz_auf_die_linie_der_gruppe(reise):
    foto, _ = await _foto(reise, m(100), in_bilanz=True,
                          bilanz_position={"lat": 48.0, "lon": 11.0, "coarse": False})

    def fassung(*trail):
        return {"trail": [list(p) for p in trail], "holes": [], "km": 10, "fahrzeuge": 2, "laender": []}

    await _sql(
        update(PublicTracker).where(PublicTracker.id == uuid.UUID(reise.seite["id"]))
        .values(bilanz_freigegeben_at=m(900), bilanz={"dank": None, "zahlen": [], "tage": 1}),
        update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.convoy_id)
        .values(bilanz=fassung((10.0, 48.0), (13.0, 48.0))),
        update(PublicTrackerConvoy).where(PublicTrackerConvoy.convoy_id == reise.gruppe)
        .values(bilanz=fassung((10.0, 48.0), (12.0, 48.0), (12.0, 48.5))),
    )
    await _legen(reise, foto, UNTERWEGS, 900)
    konvois = await nutz(reise, 900)
    assert _wo(konvois, foto) == [1]
    assert konvois[1]["posts"][0]["position"]["lat"] == pytest.approx(48.1, abs=0.01)


async def test_antwort_und_liste_nennen_den_konvoi(client, aktion, reise):  # noqa: F811
    foto, _ = await _foto(reise, m(100))
    pfad = f"/api/org/aktionsseiten/{reise.seite['id']}/beitraege"
    r = await client.get(f"{pfad}/{await _id(foto)}/strecke", headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    [andere] = r.json()["andere"]
    assert set(andere) == {"name", "color", "weg", "stellen"}
    await _legen(reise, foto, UNTERWEGS, WANN)
    r = await client.get(pfad, headers=h(aktion.admin))
    [zeile] = r.json()
    assert (zeile["convoy_id"], zeile["gezeigt_bei"]) == (str(reise.convoy_id), str(reise.gruppe))
