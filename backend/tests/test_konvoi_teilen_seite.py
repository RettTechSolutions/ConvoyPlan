"""Beim Teilen gleich auf die Aktionsseite: der Eintrag der neuen Gruppe, durch die App.

Geteilt und veröffentlicht wird in einem Schritt oder gar nicht. Wer eine Seite nicht
bearbeiten darf, kann es auch auf diesem Weg nicht.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from app.api.routes import aktionsseite as routen
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy
from app.models.organization import Organization
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerChat,
    PublicTrackerConvoy,
    PublicTrackerPost,
    VehiclePositionTrail,
)
from app.services import aktionsseite, org_module
from tests.aktionsseite_fixtures import aktion, client, h, reset_db_engine, seite_anlegen  # noqa: F401
from tests.test_fahrtaufzeichnung_api import rollen  # noqa: F401
from tests.test_konvoi_teilen import ZIEL, _koerper, stamm  # noqa: F401


def eintrag(seite, **felder) -> dict:
    return {
        "tracker_id": seite["id"], "display_name": "Konvoi Ost", "destination_label": "Sofia",
        "color": "#112233", **felder,
    }


async def teilen(client, a, *seiten, token=None):  # noqa: F811
    return await client.post(
        f"/api/convoys/{a.convoy_id}/teilen",
        json={**_koerper(a.schluss), "aktionsseiten": list(seiten)}, headers=h(token or a.admin),
    )


async def seiten(client, a, token=None):  # noqa: F811
    return await client.get(f"/api/convoys/{a.convoy_id}/teilen/seiten", headers=h(token or a.admin))


async def konvois_der_seite(seite) -> list[PublicTrackerConvoy]:
    async with AsyncSessionLocal() as db:
        return list(await db.scalars(
            select(PublicTrackerConvoy).where(PublicTrackerConvoy.tracker_id == uuid.UUID(seite["id"]))
            .order_by(PublicTrackerConvoy.position)
        ))


async def nicht_geteilt(a) -> bool:
    async with AsyncSessionLocal() as db:
        return not await db.scalar(select(func.count()).where(Convoy.parent_convoy_id == a.convoy_id))


async def setzen(modell, bedingung, **werte):
    async with AsyncSessionLocal() as db:
        await db.execute(update(modell).where(bedingung).values(**werte))
        await db.commit()


async def weitere_konvois(a, seite, anzahl):
    async with AsyncSessionLocal() as db:
        for i in range(anzahl):
            k = Convoy(name=f"K{i}", owner_id=a.users[0], organization_id=a.org_id)
            db.add(k)
            await db.flush()
            db.add(PublicTrackerConvoy(
                tracker_id=uuid.UUID(seite["id"]), convoy_id=k.id, display_name=f"K{i}", position=i + 1))
        await db.commit()


@pytest.fixture
async def modul_gesperrt(stamm):  # noqa: F811
    async with AsyncSessionLocal() as db:
        await org_module.setzen(db, stamm.org_id, {org_module.AKTIONSSEITEN: False})
        await db.commit()


# ── Veröffentlichen ───────────────────────────────────────────────────────


async def test_admin_teilt_und_veroeffentlicht(client, stamm):  # noqa: F811
    seite = await seite_anlegen(client, stamm)
    tid = uuid.UUID(seite["id"])
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerChat(tracker_id=tid, convoy_id=stamm.convoy_id, chat_id=-uuid.uuid4().int % 10**12))
        db.add(PublicTrackerPost(
            public_id=uuid.uuid4().hex[:12], tracker_id=tid, convoy_id=stamm.convoy_id,
            taken_at=datetime.now(timezone.utc), status="wartet",
            link_url="https://youtu.be/x", link_dienst="youtube",
        ))
        await db.commit()
    [vorher] = await konvois_der_seite(seite)
    routen._cache[seite["slug"]] = object()

    r = await teilen(client, stamm, eintrag(seite))
    assert r.status_code == 201, r.text
    gruppe = uuid.UUID(r.json()["konvoi"]["id"])
    alt, neu = await konvois_der_seite(seite)
    assert (alt.convoy_id, alt.display_name, alt.position) == (vorher.convoy_id, vorher.display_name, vorher.position)
    assert (neu.convoy_id, neu.display_name, neu.destination_label, neu.color, neu.position) == (
        gruppe, "Konvoi Ost", "Sofia", "#112233", 1)
    assert (neu.destination_lat, neu.destination_lon) == (None, None)
    assert seite["slug"] not in routen._cache
    async with AsyncSessionLocal() as db:
        for modell in (PublicTrackerChat, PublicTrackerPost):
            assert list(await db.scalars(select(modell.convoy_id).where(modell.tracker_id == tid))) == [stamm.convoy_id]
        eintraege = list(await db.scalars(
            select(AuditLog.detail).where(AuditLog.org_id == stamm.org_id, AuditLog.action == routen.UPDATED)))
    assert [e["convoys"] for e in eintraege] == [2]

    # Die Seite lässt sich danach wie gewohnt speichern.
    [zeile] = (await client.get("/api/org/aktionsseiten", headers=h(stamm.admin))).json()
    koerper = {k: zeile[k] for k in ("title", "theme", "delay_minutes")} | {
        "convoys": [{k: v for k, v in c.items() if k != "convoy_name"} for c in zeile["convoys"]]}
    r = await client.put(f"/api/org/aktionsseiten/{seite['id']}", json=koerper, headers=h(stamm.admin))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("schon_an", [True, False])
async def test_genaues_ziel_nur_wenn_jemand_es_setzt(client, stamm, schon_an):  # noqa: F811
    """Das Ziel aus dem Dialog ist oft das Lager. Mit „Ziel genau zeigen“ ginge es sonst
    metergenau hinaus, vor der Ankunft und danach — auch, wenn der Schalter erst nach
    dem Teilen angeht."""
    ziel = {"lat": 48.51234, "lon": 13.01234}
    seite = await seite_anlegen(client, stamm, show_destination=True, destination_exact=schon_an)
    r = await client.post(
        f"/api/convoys/{stamm.convoy_id}/teilen", headers=h(stamm.admin),
        json={**_koerper(stamm.schluss, ziel=ziel), "aktionsseiten": [eintrag(seite)]})
    assert r.status_code == 201, r.text
    assert any("nur ungefähr" in x for x in r.json()["hinweise"]) is schon_an
    await setzen(PublicTracker, PublicTracker.id == uuid.UUID(seite["id"]), destination_exact=True)
    gruppe = uuid.UUID(r.json()["konvoi"]["id"])
    _, neu = await konvois_der_seite(seite)
    assert (neu.destination_lat, neu.destination_lon) == (None, None)

    grob = dict(zip(("lat", "lon"), aktionsseite.vergroebern(ziel["lat"], ziel["lon"])))
    jetzt = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        await db.execute(update(Convoy).where(Convoy.id == gruppe).values(aktiv_seit=jetzt - timedelta(hours=9)))
        db.add_all(VehiclePositionTrail(
            convoy_id=gruppe, vehicle_id=stamm.schluss, recorded_at=jetzt - timedelta(minutes=t),
            lat=ziel["lat"], lon=ziel["lon"],
        ) for t in range(125, 400, 5))
        await db.commit()
        t = (await db.execute(
            select(PublicTracker).where(PublicTracker.id == uuid.UUID(seite["id"]))
            .options(selectinload(PublicTracker.convoys)))).scalar_one()
        g = (await aktionsseite.nutzlast(db, t, jetzt))["convoys"][1]
    assert g["status"] == "angekommen"
    assert g["destination_point"] == grob == {k: g["position"][k] for k in grob}


async def test_mit_freigegebener_bilanz_kommt_keine_gruppe_dazu(client, stamm):  # noqa: F811
    """Ihre Lkw zählten in den Zahlen des Stamms schon mit. Andere Konvois gehen weiter."""
    seite = await seite_anlegen(client, stamm)
    gruppe = (await teilen(client, stamm)).json()["konvoi"]["id"]
    await setzen(PublicTracker, PublicTracker.id == uuid.UUID(seite["id"]),
                 bilanz_freigegeben_at=datetime.now(timezone.utc))
    async with AsyncSessionLocal() as db:
        fremder = Convoy(name="Anderer", owner_id=stamm.users[0], organization_id=stamm.org_id)
        db.add(fremder)
        await db.commit()

    async def speichern(*konvois):
        return await client.put(f"/api/org/aktionsseiten/{seite['id']}", headers=h(stamm.admin), json={
            "title": "T", "theme": "neutral", "delay_minutes": 120,
            "convoys": [{"convoy_id": str(k), "display_name": "X"} for k in konvois]})

    r = await speichern(stamm.convoy_id, gruppe)
    assert r.status_code == 409 and "Bilanz" in r.json()["detail"]
    assert len(await konvois_der_seite(seite)) == 1
    assert (await speichern(stamm.convoy_id, fremder.id)).status_code == 200


async def test_mehrere_seiten_zugleich(client, stamm):  # noqa: F811
    a, b = await seite_anlegen(client, stamm), await seite_anlegen(client, stamm, title="Zweite")
    r = await teilen(client, stamm, eintrag(a), eintrag(b, destination_label=None, color=None))
    assert r.status_code == 201, r.text
    assert [len(await konvois_der_seite(s)) for s in (a, b)] == [2, 2]


async def test_planer_403_mit_seite_201_ohne(client, stamm):  # noqa: F811
    seite = await seite_anlegen(client, stamm)
    assert (await teilen(client, stamm, eintrag(seite), token=stamm.planer)).status_code == 403
    assert await nicht_geteilt(stamm)
    assert (await teilen(client, stamm, token=stamm.planer)).status_code == 201
    assert len(await konvois_der_seite(seite)) == 1


async def test_elfter_konvoi_409_und_nichts_geteilt(client, stamm):  # noqa: F811
    voll, frei = await seite_anlegen(client, stamm, title="Voll"), await seite_anlegen(client, stamm)
    await weitere_konvois(stamm, voll, 9)
    r = await teilen(client, stamm, eintrag(frei), eintrag(voll))
    assert r.status_code == 409 and "Voll" in r.json()["detail"]
    assert await nicht_geteilt(stamm)
    assert len(await konvois_der_seite(frei)) == 1


async def test_freigegebene_bilanz_409(client, stamm):  # noqa: F811
    seite = await seite_anlegen(client, stamm)
    await setzen(PublicTracker, PublicTracker.id == uuid.UUID(seite["id"]),
                 bilanz_freigegeben_at=datetime.now(timezone.utc))
    r = await teilen(client, stamm, eintrag(seite))
    assert r.status_code == 409 and "Bilanz" in r.json()["detail"]
    assert await nicht_geteilt(stamm)


async def test_nur_seiten_auf_denen_der_stamm_steht(client, stamm):  # noqa: F811
    """Eine fremde und eine unbekannte Seite sehen gleich aus."""
    ohne = await seite_anlegen(client, stamm, convoys=[])
    fremd = await seite_anlegen(client, stamm)
    async with AsyncSessionLocal() as db:
        andere = Organization(name="F", slug=f"f{uuid.uuid4().hex[:8]}", owner_id=stamm.users[0])
        db.add(andere)
        await db.commit()
    await setzen(PublicTracker, PublicTracker.id == uuid.UUID(fremd["id"]), organization_id=andere.id)
    try:
        antworten = [
            await teilen(client, stamm, eintrag(s)) for s in (ohne, fremd, {"id": str(uuid.uuid4())})
        ]
        assert {r.status_code for r in antworten} == {409}
        assert len({r.json()["detail"] for r in antworten}) == 1
        assert await nicht_geteilt(stamm)
        assert fremd["id"] not in {z["tracker_id"] for z in (await seiten(client, stamm)).json()}
    finally:
        async with AsyncSessionLocal() as db:
            await db.delete(await db.get(PublicTracker, uuid.UUID(fremd["id"])))
            await db.flush()
            await db.delete(await db.get(Organization, andere.id))
            await db.commit()


@pytest.mark.parametrize("felder", [
    {"display_name": ""}, {"display_name": "x" * 101}, {"color": "rot"}, {"destination_label": "x" * 101},
    {"destination_point": ZIEL},
])
async def test_dieselben_regeln_wie_im_formular(client, stamm, felder):  # noqa: F811
    seite = await seite_anlegen(client, stamm)
    assert (await teilen(client, stamm, eintrag(seite, **felder))).status_code == 422


async def test_seite_doppelt_422(client, stamm):  # noqa: F811
    seite = await seite_anlegen(client, stamm)
    assert (await teilen(client, stamm, eintrag(seite), eintrag(seite))).status_code == 422


async def test_modul_gesperrt(client, stamm, modul_gesperrt):  # noqa: F811
    assert (await seiten(client, stamm)).json() == []
    r = await teilen(client, stamm, eintrag({"id": str(uuid.uuid4())}))
    assert r.status_code == 403 and "Modul" in r.json()["detail"]
    assert await nicht_geteilt(stamm)
    assert (await teilen(client, stamm)).status_code == 201


# ── Welche Seiten der Dialog anbietet ─────────────────────────────────────


async def test_seiten_des_stamms(client, stamm):  # noqa: F811
    await seite_anlegen(client, stamm, title="Ohne ihn", convoys=[])
    seite = await seite_anlegen(client, stamm)
    r = await seiten(client, stamm)
    assert r.status_code == 200, r.text
    zeile = {
        "tracker_id": seite["id"], "title": "Weihnachtskonvois 2026", "aktiv": True,
        "display_name": "Konvoi Bosnien", "destination_label": "Tuzla", "color": "#f4c542", "gesperrt": None,
    }
    assert r.json() == [zeile]

    await weitere_konvois(stamm, seite, 9)
    assert "zehn" in (await seiten(client, stamm)).json()[0]["gesperrt"]
    await setzen(PublicTracker, PublicTracker.id == uuid.UUID(seite["id"]), enabled=False,
                 bilanz_freigegeben_at=datetime.now(timezone.utc))
    [z] = (await seiten(client, stamm)).json()
    assert "Bilanz" in z["gesperrt"] and z["aktiv"] is False


async def test_seiten_nur_fuer_org_admins(client, stamm):  # noqa: F811
    await seite_anlegen(client, stamm)
    for token in (stamm.planer, stamm.beobachter):
        assert (await seiten(client, stamm, token)).status_code == 403
