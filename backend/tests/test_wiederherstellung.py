"""Wiederherstellungspunkte: was in einem Punkt steht, wann ein neuer entsteht, was aufgeräumt wird.

Gegen die echte Datenbank, wie ``test_org_export.py``.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select

from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization, UserOrganization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import org_export, wiederherstellung


@pytest.fixture(autouse=True)
async def reset_db_engine():
    await engine.dispose()
    yield
    await engine.dispose()


@pytest.fixture
async def orgs():
    """Org A mit zwei Konvois samt Zubehör, Org B mit einem fremden Konvoi."""
    m = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        admin = User(email=f"wp-{m}@test.invalid", hashed_password="x", is_active=True)
        fremd = User(email=f"wpf-{m}@test.invalid", hashed_password="x", is_active=True)
        db.add_all([admin, fremd])
        await db.flush()
        org_a = Organization(name=f"A {m}", slug=f"wa-{m}", owner_id=admin.id)
        org_b = Organization(name=f"B {m}", slug=f"wb-{m}", owner_id=fremd.id)
        db.add_all([org_a, org_b])
        await db.flush()
        db.add_all([
            UserOrganization(user_id=admin.id, organization_id=org_a.id, role="admin"),
            UserOrganization(user_id=fremd.id, organization_id=org_b.id, role="admin"),
        ])
        elw = Vehicle(name="ELW", owner_id=admin.id, org_id=org_a.id)
        lf = Vehicle(name="LF", owner_id=admin.id, org_id=org_a.id)
        fremd_fz = Vehicle(name="Fremd", owner_id=fremd.id, org_id=org_b.id)
        k1 = Convoy(name=f"K1 {m}", owner_id=admin.id, organization_id=org_a.id)
        k2 = Convoy(name=f"K2 {m}", owner_id=admin.id, organization_id=org_a.id)
        fremd_k = Convoy(name=f"F {m}", owner_id=fremd.id, organization_id=org_b.id)
        db.add_all([elw, lf, fremd_fz, k1, k2, fremd_k])
        await db.flush()
        db.add_all([
            ConvoyVehicle(convoy_id=k1.id, vehicle_id=elw.id, position=0),
            ConvoyVehicle(convoy_id=k2.id, vehicle_id=lf.id, position=0),
            Waypoint(convoy_id=k1.id, name="BR", order_index=0, location="SRID=4326;POINT(13.4 52.5)"),
            Waypoint(convoy_id=k2.id, name="Ziel", order_index=0, location="SRID=4326;POINT(13.5 52.6)"),
            Route(convoy_id=k1.id, geometry="SRID=4326;LINESTRING(13.4 52.5, 13.5 52.6)"),
        ])
        await db.commit()
        ids = {
            "org_a": org_a.id, "org_b": org_b.id, "admin": admin.id, "fremd": fremd.id,
            "k1": k1.id, "k2": k2.id, "fremd_k": fremd_k.id, "elw": elw.id, "lf": lf.id,
            "fremd_fz": fremd_fz.id,
        }
    yield ids
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Organization).where(Organization.id.in_([ids["org_a"], ids["org_b"]])))
        await db.execute(delete(User).where(User.id.in_([ids["admin"], ids["fremd"]])))
        await db.commit()


async def _anlegen(org_id, anlass="nachts", von=None):
    async with AsyncSessionLocal() as db:
        org = await db.get(Organization, org_id)
        punkt, neu = await wiederherstellung.punkt_anlegen(db, org, anlass=anlass, von=von)
        await db.commit()
        return punkt.id, neu


async def test_punkt_enthaelt_konvois_und_fahrzeuge(orgs):
    punkt_id, neu = await _anlegen(orgs["org_a"])
    assert neu is True
    async with AsyncSessionLocal() as db:
        p = await db.get(Wiederherstellungspunkt, punkt_id)
        stand = wiederherstellung.entpacken(p.daten)
        assert p.anzahl_konvois == 2
        assert p.anzahl_fahrzeuge == 2
        assert p.groesse_bytes == len(p.daten)
        assert len(p.inhalt_sha256) == 64
        assert stand["format"] == wiederherstellung.FORMAT
        assert stand["version"] == wiederherstellung.FORMAT_VERSION
    assert {c["id"] for c in stand["convoys"]} == {str(orgs["k1"]), str(orgs["k2"])}
    assert len(stand["waypoints"]) == 2
    assert len(stand["routes"]) == 1
    assert len(stand["convoy_vehicles"]) == 2
    assert {v["id"] for v in stand["vehicles"]} == {str(orgs["elw"]), str(orgs["lf"])}
    assert stand["waypoints"][0]["location"]["type"] == "Point"


async def test_fremde_org_nicht_im_punkt(orgs):
    punkt_id, _ = await _anlegen(orgs["org_a"])
    async with AsyncSessionLocal() as db:
        stand = wiederherstellung.entpacken((await db.get(Wiederherstellungspunkt, punkt_id)).daten)
    assert str(orgs["fremd_k"]) not in {c["id"] for c in stand["convoys"]}
    assert str(orgs["fremd_fz"]) not in {v["id"] for v in stand["vehicles"]}


async def test_unveraendert_kein_neuer_punkt(orgs):
    erster, neu1 = await _anlegen(orgs["org_a"])
    async with AsyncSessionLocal() as db:
        vorher = (await db.get(Wiederherstellungspunkt, erster)).geprueft_at
    zweiter, neu2 = await _anlegen(orgs["org_a"])
    assert neu1 is True and neu2 is False
    assert zweiter == erster
    async with AsyncSessionLocal() as db:
        n = await db.scalar(
            select(func.count()).select_from(Wiederherstellungspunkt)
            .where(Wiederherstellungspunkt.organization_id == orgs["org_a"])
        )
        nachher = (await db.get(Wiederherstellungspunkt, erster)).geprueft_at
    assert n == 1
    assert nachher > vorher


async def test_geaenderter_stand_neuer_punkt(orgs):
    await _anlegen(orgs["org_a"])
    async with AsyncSessionLocal() as db:
        k = await db.get(Convoy, orgs["k1"])
        k.name = "Umbenannt"
        await db.commit()
    _, neu = await _anlegen(orgs["org_a"])
    assert neu is True


async def test_juengster_punkt_bleibt(orgs):
    jetzt = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        for tage in (30, 20, 16):
            db.add(Wiederherstellungspunkt(
                organization_id=orgs["org_a"], erstellt_at=jetzt - timedelta(days=tage),
                geprueft_at=jetzt - timedelta(days=tage), anlass="nachts",
                format_version=1, inhalt_sha256=f"{tage:064d}", groesse_bytes=1, daten=b"x",
                anzahl_konvois=0, anzahl_fahrzeuge=0,
            ))
        await db.commit()
    async with AsyncSessionLocal() as db:
        geloescht = await wiederherstellung.alte_loeschen(db, tage=14)
        await db.commit()
    assert geloescht == 2
    async with AsyncSessionLocal() as db:
        rest = (await db.execute(
            select(Wiederherstellungspunkt).where(Wiederherstellungspunkt.organization_id == orgs["org_a"])
        )).scalars().all()
    assert len(rest) == 1
    assert rest[0].inhalt_sha256 == f"{16:064d}"


def test_punkte_nicht_im_export():
    assert "org_wiederherstellungspunkte" in org_export.NICHT_EXPORTIERT


def test_packen_ist_stabil():
    stand = {"format": "x", "b": [1], "a": [2]}
    daten1, h1 = wiederherstellung.packen(stand)
    daten2, h2 = wiederherstellung.packen({"a": [2], "b": [1], "format": "x"})
    assert (daten1, h1) == (daten2, h2)
    assert wiederherstellung.entpacken(daten1) == stand
