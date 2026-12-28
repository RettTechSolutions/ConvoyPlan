"""Bilanz der Aktionsseite: was hinausgeht, und dass es stehen bleibt.

Nach der Freigabe zeigt die Seite die gespeicherte Fassung statt des
Live-Stands — auch, wenn die Retention den Verlauf längst gelöscht hat. Ein
zurückgezogenes Foto verschwindet trotzdem sofort.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, update

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.public_tracker import PublicTracker, PublicTrackerPost
from app.models.route import Route
from app.services import aktionsseite as regeln
from app.services import aktionsseite_korrektur as korrektur
from app.services import positionsverlauf, retention
from tests.aktionsseite_bilanz_fixtures import (  # noqa: F401 — Fixture, per Import aktiviert
    beitrag,
    freigeben,
    geofabrik_index,
    pfad,
    status,
    verlauf_loeschen,
    vor,
)
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    GEHEIMER_KONVOINAME,
    RUFNAME,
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
    s = await seite_anlegen(client, aktion)
    await verlauf(aktion, fahrt(aktion.spitze, vor(days=1), 300))
    await status(aktion.convoy_id, "completed")
    return s


async def _abruf(client, seite) -> dict:
    from app.api.routes import aktionsseite as routen

    routen._cache.clear()
    r = await client.get(f"/api/public/aktion/{seite['slug']}", headers=h(seite["fetch_token"]))
    assert r.status_code == 200, r.text
    return r.json()


async def test_ohne_freigabe_bleibt_alles_wie_bisher(aktion, client, seite):
    a = await _abruf(client, seite)
    assert a["bilanz"] is None
    assert a["convoys"][0]["position"] is not None and a["convoys"][0]["countries"] == []


async def test_mit_freigabe_stehen_die_summen_da(aktion, client, seite):
    await freigeben(client, aktion, seite)
    a = await _abruf(client, seite)
    b = a["bilanz"]
    assert datetime.fromisoformat(b.pop("released_at")) <= datetime.now(timezone.utc)
    assert b == {
        "thanks": "Danke an alle!", "km_together": 440, "vehicles": 2, "convoys": 1,
        "countries": 1, "days": 6,
        "figures": [{"wert": "68.000", "bezeichnung": "Päckchen"}],
    }
    k = a["convoys"][0]
    assert (k["name"], k["driven_km"], k["vehicles"], k["countries"]) == (
        "Konvoi Bosnien", 220, 2, ["Deutschland"])
    assert len(k["trail"]) >= 2


async def test_mit_freigabe_keine_position_und_keine_halte(aktion, client, seite):
    await freigeben(client, aktion, seite)
    a = await _abruf(client, seite)
    k = a["convoys"][0]
    assert (k["status"], k["position"], k["gap"]) == ("angekommen", None, [])
    text = str(a)
    for geheim in (GEHEIMER_KONVOINAME, RUFNAME, str(aktion.convoy_id), str(aktion.spitze), seite["id"]):
        assert geheim not in text, geheim


async def test_nur_gewaehlte_fotos_mit_vergroebertem_ort(aktion, client, seite):
    # Mitten in der Fahrt, damit der Beitrag einen Ort hat.
    gewaehlt, bild = await beitrag(seite, aktion.convoy_id, vor(days=1, hours=3))
    await beitrag(seite, aktion.convoy_id, vor(days=1, hours=3))
    await freigeben(client, aktion, seite, beitraege=[gewaehlt])
    await verlauf_loeschen(aktion.convoy_id)
    posts = (await _abruf(client, seite))["convoys"][0]["posts"]
    assert [p["id"] for p in posts] == [gewaehlt]
    assert posts[0]["position"] is not None and posts[0]["photos"][0]["id"] == bild
    assert "Jonas" not in str(posts)


async def test_zurueckgezogenes_foto_verschwindet_sofort(aktion, client, seite):
    b, bild = await beitrag(seite, aktion.convoy_id, vor(days=1, hours=3))
    await freigeben(client, aktion, seite, beitraege=[b])
    adresse = f"/api/public/aktion/{seite['slug']}/bild/{bild}/klein.webp"
    assert len((await _abruf(client, seite))["convoys"][0]["posts"]) == 1
    assert (await client.get(adresse, headers=h(seite["fetch_token"]))).status_code == 200
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerPost).where(PublicTrackerPost.public_id == b)
                         .values(status="zurueckgezogen"))
        await db.commit()
    assert (await _abruf(client, seite))["convoys"][0]["posts"] == []
    assert (await client.get(adresse, headers=h(seite["fetch_token"]))).status_code == 404


async def test_bilanzfotos_ueberleben_die_retention(aktion, client, seite):
    alt = vor(days=60)
    bleibt, _ = await beitrag(seite, aktion.convoy_id, alt)
    geht, _ = await beitrag(seite, aktion.convoy_id, alt)
    zurueck, _ = await beitrag(seite, aktion.convoy_id, alt)
    await freigeben(client, aktion, seite, beitraege=[bleibt, zurueck])
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerPost).where(PublicTrackerPost.public_id == zurueck)
                         .values(status="zurueckgezogen", updated_at=vor(days=8)))
        await retention.purge_old_beitraege(db, settings.retention_position_trail_days)
        await db.commit()
        da = set((await db.execute(
            select(PublicTrackerPost.public_id)
            .where(PublicTrackerPost.tracker_id == uuid.UUID(seite["id"])))).scalars())
    assert da == {bleibt}


async def test_funkloch_folgt_auch_in_der_bilanz_der_strasse(aktion, client):
    s = await seite_anlegen(client, aktion)
    async with AsyncSessionLocal() as db:
        db.add(Route(
            convoy_id=aktion.convoy_id, distance_m=230_000,
            geometry="SRID=4326;LINESTRING(12.0 48.5, 12.5 48.5, 13.0 48.6, 13.5 48.5, 15.2 48.5)",
        ))
        await db.commit()
    punkte = fahrt(aktion.spitze, vor(days=1), 300)
    await verlauf(aktion, punkte[:41] + punkte[140:])
    await status(aktion.convoy_id, "completed")
    await freigeben(client, aktion, s)
    await verlauf_loeschen(aktion.convoy_id)
    k = (await _abruf(client, s))["convoys"][0]
    [loch] = k["holes"]
    assert max(lat for _, lat in loch["route"]) > 48.59
    assert max(lat for _, lat in k["trail"]) == 48.5


async def test_bilanz_steht_auch_ohne_verlauf(aktion, client, seite):
    await freigeben(client, aktion, seite)
    vorher = await _abruf(client, seite)
    await verlauf_loeschen(aktion.convoy_id)
    nachher = await _abruf(client, seite)
    assert nachher["bilanz"] == vorher["bilanz"]
    assert nachher["convoys"][0]["trail"] == vorher["convoys"][0]["trail"]


async def test_nach_der_freigabe_wird_nichts_mehr_aufgezeichnet(aktion, client, seite):
    async def aktiv() -> bool:
        async with AsyncSessionLocal() as db:
            return aktion.convoy_id in await positionsverlauf.aktive_konvois(
                db, datetime.now(timezone.utc))

    assert await aktiv()
    await freigeben(client, aktion, seite)
    assert not await aktiv()
    await client.delete(pfad(seite), headers=h(aktion.admin))
    assert await aktiv()


async def test_konvoi_aus_der_seite_genommen_faellt_aus_den_summen(aktion, client):
    async with AsyncSessionLocal() as db:
        erster = await db.get(Convoy, aktion.convoy_id)
        zweiter = Convoy(name="intern 2", owner_id=erster.owner_id,
                         organization_id=aktion.org_id, status="completed")
        db.add(zweiter)
        await db.commit()
        nummer_zwei = zweiter.id
    try:
        konvois = [
            {"convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Bosnien"},
            {"convoy_id": str(nummer_zwei), "display_name": "Konvoi Albanien"},
        ]
        s = await seite_anlegen(client, aktion, convoys=konvois)
        await status(aktion.convoy_id, "completed")
        await freigeben(client, aktion, s, konvois=[
            {"convoy_id": str(aktion.convoy_id), "km": 100, "laender": ["Bosnien"]},
            {"convoy_id": str(nummer_zwei), "km": 900, "laender": ["Albanien"]},
        ])
        assert (await _abruf(client, s))["bilanz"]["convoys"] == 2
        r = await client.put(f"/api/org/aktionsseiten/{s['id']}", headers=h(aktion.admin), json={
            "title": "Danke", "convoys": konvois[:1]})
        assert r.status_code == 200, r.text
        b = (await _abruf(client, s))["bilanz"]
        assert (b["convoys"], b["km_together"], b["countries"]) == (1, 200, 1)
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(PublicTracker).where(PublicTracker.organization_id == aktion.org_id))
            await db.execute(delete(Convoy).where(Convoy.id == nummer_zwei))
            await db.commit()


# ── Foto vom Ziel: genau nur, solange der Schalter es sagt ─────────────────

ZIEL = (48.5, 15.09)  # hier endet ``fahrt`` mit 300 Punkten
STERN = (ZIEL[0] + 0.012, ZIEL[1])


async def _schalten(client, aktion, seite, *, genau, stern=STERN):
    konvoi = {"convoy_id": str(aktion.convoy_id), "display_name": "Konvoi Bosnien"}
    if stern:
        konvoi["destination_point"] = {"lat": stern[0], "lon": stern[1]}
    r = await client.put(f"/api/org/aktionsseiten/{seite['id']}", headers=h(aktion.admin), json={
        "title": "Danke", "show_destination": True, "destination_exact": genau, "convoys": [konvoi]})
    assert r.status_code == 200, r.text


async def _foto_und_ziel(client, seite):
    k = (await _abruf(client, seite))["convoys"][0]
    foto, ziel = k["posts"][0], k["destination_point"]
    assert foto["coarse"] is True
    return tuple(foto["position"].values()), tuple(ziel.values())


@pytest.fixture
async def am_ziel(aktion, client):
    """Eine abgeschlossene Fahrt mit einem Foto vom Ziel, dort stand sie zwei Stunden."""
    s = await seite_anlegen(client, aktion)
    ankunft = vor(days=1)
    stehen = [(aktion.spitze, ankunft + timedelta(minutes=m), *ZIEL) for m in range(5, 121, 5)]
    await verlauf(aktion, fahrt(aktion.spitze, ankunft, 300) + stehen)
    await status(aktion.convoy_id, "completed")
    foto, _ = await beitrag(s, aktion.convoy_id, ankunft + timedelta(minutes=60))
    return s, foto


@pytest.mark.parametrize("bei_freigabe", [True, False])
async def test_foto_vom_ziel_folgt_dem_schalter_auch_nach_der_freigabe(
    aktion, client, am_ziel, bei_freigabe
):
    s, foto = am_ziel
    await _schalten(client, aktion, s, genau=bei_freigabe)
    await freigeben(client, aktion, s, beitraege=[foto])
    await verlauf_loeschen(aktion.convoy_id)
    grob = regeln.vergroebern(*ZIEL)
    for genau in (bei_freigabe, not bei_freigabe, bei_freigabe):
        await _schalten(client, aktion, s, genau=genau)
        assert await _foto_und_ziel(client, s) == ((STERN, STERN) if genau else (grob, grob))


async def test_ohne_eigenen_zielpunkt_wird_das_foto_wieder_grob(aktion, client, am_ziel):
    s, foto = am_ziel
    await _schalten(client, aktion, s, genau=True)
    await freigeben(client, aktion, s, beitraege=[foto])
    await _schalten(client, aktion, s, genau=True, stern=None)
    # Auch die Presse sieht auf ihrer Karte nur, was öffentlich ist.
    async with AsyncSessionLocal() as db:
        seite = await db.get(PublicTracker, uuid.UUID(s["id"]))
        post = (await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.public_id == foto))).scalar_one()
        da = (await korrektur.strecken(db, seite, post, vor(days=0)))[0].aktuell
    assert (da.lat, da.lon) == regeln.vergroebern(*ZIEL)
    k = (await _abruf(client, s))["convoys"][0]
    assert tuple(k["posts"][0]["position"].values()) == regeln.vergroebern(*ZIEL)


async def test_vor_der_aenderung_gespeicherte_fotos_werden_auch_grob(aktion, client, am_ziel):
    """2026.12.32 speicherte den genauen Punkt selbst, ohne ``am_ziel``."""
    s, foto = am_ziel
    await _schalten(client, aktion, s, genau=True)
    await freigeben(client, aktion, s, beitraege=[foto])
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerPost).where(PublicTrackerPost.public_id == foto).values(
            bilanz_position={"lat": STERN[0], "lon": STERN[1], "coarse": True}))
        await db.commit()
    assert (await _foto_und_ziel(client, s))[0] == STERN
    await _schalten(client, aktion, s, genau=False)
    assert (await _foto_und_ziel(client, s))[0] == regeln.vergroebern(*STERN)
