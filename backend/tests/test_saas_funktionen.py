"""Betreiberfunktionen nach Betriebsart: was eine eigene Instanz nicht braucht.

Die Zusagen (services/saas_funktionen.py, Plan Phase 5):

- **Pakete je Organisation gibt es nur auf dem Hosting-Server.** Selbst gehostet
  ist die API 404, und ein Plan, der trotzdem in der Datenbank steht
  (eingespielte Sicherung), sperrt niemanden — auch nicht nach Ablauf.
- **Module und Kartengebiet je Organisation** zeigt eine selbst gehostete
  Instanz erst ab der zweiten Organisation; die gibt es dort nur mit Lizenz.
- **Portal und Org-Admin fragen, statt zu raten** (`/api/admin/funktionen`,
  `/api/org/funktionen`).

Die Fixture `org` kommt aus test_org_plan_grenzen.py (Organisation mit Admin
und Superadmin); deren `plaene_an` wird bewusst nicht übernommen.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.org_plan import OrganizationPlan
from app.services import org_plan, saas_funktionen
from tests.aktionsseite_fixtures import client  # noqa: F401
from tests.test_org_plan_grenzen import _h, org, reset_db_engine  # noqa: F401


# ── Regel ohne Datenbank ─────────────────────────────────────────────────


def test_plaene_nur_auf_dem_hosting_server():
    assert saas_funktionen.plaene("hosting") is True
    assert saas_funktionen.plaene("selfhost") is False


@pytest.mark.parametrize("art,anzahl,erwartet", [
    ("hosting", 0, True), ("hosting", 1, True), ("hosting", 5, True),
    ("selfhost", 0, False), ("selfhost", 1, False), ("selfhost", 2, True),
])
def test_verwaltung_je_org(art, anzahl, erwartet):
    assert saas_funktionen.verwaltung_je_org(anzahl, art) is erwartet


# ── Durch die App ────────────────────────────────────────────────────────


@pytest.fixture
def selfhost(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "selfhost")


@pytest.fixture
def hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")


def _anzahl(monkeypatch, n: int) -> None:
    async def anzahl(_db) -> int:
        return n
    monkeypatch.setattr(saas_funktionen, "anzahl_organisationen", anzahl)


async def _abgelaufener_plan(org_id) -> None:
    async with AsyncSessionLocal() as db:
        db.add(OrganizationPlan(
            organization_id=org_id, plan="einsatz", max_vehicles=1, max_planners=1,
            valid_until=datetime.now(timezone.utc).date() - timedelta(days=org_plan.KULANZ_TAGE + 30),
        ))
        await db.commit()


async def test_selbst_gehostet_gibt_es_keine_pakete(org, client, selfhost):
    assert (await client.get("/api/admin/plans/catalog", headers=_h(org.chef))).status_code == 404
    assert (await client.get("/api/admin/plans/organizations", headers=_h(org.chef))).status_code == 404
    r = await client.put(f"/api/admin/plans/organizations/{org.org_id}", json={"plan": "einsatz"},
                         headers=_h(org.chef))
    assert r.status_code == 404


async def test_selbst_gehostet_sperrt_ein_alter_plan_niemanden(org, client, selfhost):
    await _abgelaufener_plan(org.org_id)
    r = await client.post("/api/vehicles/", json={"name": "HLF"}, headers=_h(org.admin))
    assert r.status_code == 201, r.text
    plan = (await client.get("/api/org/plan", headers=_h(org.admin))).json()
    assert plan["plan"] is None and plan["locked"] is False


async def test_auf_dem_hosting_server_gilt_derselbe_plan(org, client, hosting):
    await _abgelaufener_plan(org.org_id)
    r = await client.post("/api/vehicles/", json={"name": "HLF"}, headers=_h(org.admin))
    assert r.status_code == 402


async def test_funktionen_fuer_portal_und_org_admin(org, client, selfhost, monkeypatch):
    _anzahl(monkeypatch, 1)
    r = await client.get("/api/admin/funktionen", headers=_h(org.chef))
    assert r.json() == {
        "betriebsart": "selfhost", "plaene": False, "module": False, "kartengebiet": False,
        "hosting_hinweis": None, "hosting_erlaubt": False,
    }
    r = await client.get("/api/org/funktionen", headers=_h(org.admin))
    assert r.json() == {"plaene": False, "module": False, "kartengebiet": False}
    assert (await client.get("/api/admin/kartengebiete/organizations", headers=_h(org.chef))).status_code == 404

    _anzahl(monkeypatch, 2)
    r = await client.get("/api/admin/funktionen", headers=_h(org.chef))
    assert r.json() == {
        "betriebsart": "selfhost", "plaene": False, "module": True, "kartengebiet": True,
        "hosting_hinweis": None, "hosting_erlaubt": False,
    }
    assert (await client.get("/api/admin/kartengebiete/organizations", headers=_h(org.chef))).status_code == 200


async def test_funktionen_auf_dem_hosting_server(org, client, hosting):
    r = await client.get("/api/admin/funktionen", headers=_h(org.chef))
    assert r.json() == {
        "betriebsart": "hosting", "plaene": True, "module": True, "kartengebiet": True,
        "hosting_hinweis": None, "hosting_erlaubt": True,
    }


async def test_funktionen_nur_mit_anmeldung(client):
    assert (await client.get("/api/admin/funktionen")).status_code in (401, 403)
    assert (await client.get("/api/org/funktionen")).status_code in (401, 403)


async def test_demo_organisationen_zaehlen_nicht():
    from app.models.organization import Organization
    from app.models.user import User

    marke = f"{datetime.now().timestamp():.0f}"
    async with AsyncSessionLocal() as db:
        vorher = await saas_funktionen.anzahl_organisationen(db)
        besitzer = User(email=f"demo-{marke}@test.invalid", hashed_password="x")
        db.add(besitzer)
        await db.flush()
        demo = Organization(name="Demo X", slug=f"demo-{marke}", is_demo=True, owner_id=besitzer.id)
        db.add(demo)
        await db.commit()
        try:
            assert await saas_funktionen.anzahl_organisationen(db) == vorher
        finally:
            await db.delete(demo)
            await db.delete(besitzer)
            await db.commit()
