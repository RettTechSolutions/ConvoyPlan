"""Die Familie aus Stamm und Gruppen (``services/gruppen.py``), gegen die Datenbank.

Eine Gruppe ist ein Unterkonvoi mit ``geteilt_at``. Andere Unterkonvois gehören nie
zur Familie.
"""

import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import delete, update

from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.user import User
from app.models.vehicle import Vehicle
from app.services import gruppen


@pytest.fixture(autouse=True)
async def reset_db_engine():
    gruppen.leeren()
    yield
    gruppen.leeren()
    await engine.dispose()


@pytest.fixture
async def familie():
    """Stamm mit einer Gruppe und einem gewöhnlichen Unterkonvoi, je ein Fahrzeug."""
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        user = User(email=f"gruppe-{marker}@test.invalid", hashed_password="x", is_active=True)
        db.add(user)
        await db.flush()
        stamm = Convoy(name=f"Stamm {marker}", owner_id=user.id)
        db.add(stamm)
        await db.flush()
        gruppe = Convoy(
            name=f"Gruppe {marker}", owner_id=user.id,
            parent_convoy_id=stamm.id, geteilt_at=datetime.now(timezone.utc),
        )
        unter = Convoy(name=f"Unter {marker}", owner_id=user.id, parent_convoy_id=stamm.id)
        im_stamm = Vehicle(name=f"KdoW {marker}", owner_id=user.id)
        in_gruppe = Vehicle(name=f"ELW {marker}", owner_id=user.id)
        im_unter = Vehicle(name=f"MTW {marker}", owner_id=user.id)
        db.add_all([gruppe, unter, im_stamm, in_gruppe, im_unter])
        await db.flush()
        db.add_all([
            ConvoyVehicle(convoy_id=stamm.id, vehicle_id=im_stamm.id),
            ConvoyVehicle(convoy_id=gruppe.id, vehicle_id=in_gruppe.id),
            ConvoyVehicle(convoy_id=unter.id, vehicle_id=im_unter.id),
        ])
        await db.commit()
        ids = SimpleNamespace(
            user=user.id, stamm=stamm.id, gruppe=gruppe.id, unter=unter.id,
            im_stamm=im_stamm.id, in_gruppe=in_gruppe.id, im_unter=im_unter.id,
        )

    yield ids

    konvois = [ids.gruppe, ids.unter, ids.stamm]
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.convoy_id.in_(konvois)))
        for konvoi in konvois:
            await db.execute(delete(Convoy).where(Convoy.id == konvoi))
        await db.execute(delete(Vehicle).where(Vehicle.owner_id == ids.user))
        await db.execute(delete(User).where(User.id == ids.user))
        await db.commit()


def test_unbekannter_konvoi_ist_sein_eigener_stamm():
    assert gruppen.stamm("x") == "x"


def test_vergessen_trifft_auch_die_gruppen_eines_geloeschten_stamms():
    gruppen.merken("g1", "s")
    gruppen.merken("g2", "s")
    gruppen.vergessen("g1")
    assert (gruppen.stamm("g1"), gruppen.stamm("g2")) == ("g1", "s")
    gruppen.vergessen("s")
    assert gruppen.stamm("g2") == "g2"


async def test_familie_nennt_stamm_und_geteilte(familie):
    erwartet = [familie.stamm, familie.gruppe]
    async with AsyncSessionLocal() as db:
        assert await gruppen.familie(db, familie.stamm) == erwartet
        assert await gruppen.familie(db, familie.gruppe) == erwartet


async def test_anderer_unterkonvoi_gehoert_nicht_dazu(familie):
    async with AsyncSessionLocal() as db:
        assert familie.unter not in await gruppen.familie(db, familie.stamm)
        assert await gruppen.familie(db, familie.unter) == [familie.unter]
        assert await gruppen.konvoi_des_fahrzeugs(db, familie.stamm, familie.im_unter) is None
    assert gruppen.stamm(str(familie.unter)) == str(familie.unter)


async def test_konvoi_des_fahrzeugs_in_der_ganzen_familie(familie):
    async with AsyncSessionLocal() as db:
        for gefragt in (familie.stamm, familie.gruppe):
            for sperren in (False, True):
                assert await gruppen.konvoi_des_fahrzeugs(
                    db, gefragt, familie.in_gruppe, sperren=sperren
                ) == familie.gruppe
                assert await gruppen.konvoi_des_fahrzeugs(
                    db, gefragt, familie.im_stamm, sperren=sperren
                ) == familie.stamm
    # Was die Abfrage gefunden hat, steht danach auch im Speicher.
    assert gruppen.stamm(str(familie.gruppe)) == str(familie.stamm)


async def test_umzug_waehrend_der_gesperrten_abfrage_trifft_den_neuen_konvoi(familie):
    """Wartet die Abfrage auf den Umzug, darf sie nicht „nirgends“ antworten."""
    async with AsyncSessionLocal() as umzug, AsyncSessionLocal() as db:
        await umzug.execute(
            update(ConvoyVehicle)
            .where(ConvoyVehicle.vehicle_id == familie.im_stamm)
            .values(convoy_id=familie.gruppe)
        )
        frage = asyncio.create_task(
            gruppen.konvoi_des_fahrzeugs(db, familie.stamm, familie.im_stamm, sperren=True)
        )
        await asyncio.sleep(0.3)
        assert not frage.done(), "die Sperre muss auf den Umzug warten"
        await umzug.commit()
        assert await asyncio.wait_for(frage, 5) == familie.gruppe


async def test_laden_nach_neustart(familie):
    gruppen.leeren()
    async with AsyncSessionLocal() as db:
        await gruppen.laden(db)
    assert gruppen.stamm(str(familie.gruppe)) == str(familie.stamm)
    assert gruppen.stamm(str(familie.unter)) == str(familie.unter)
