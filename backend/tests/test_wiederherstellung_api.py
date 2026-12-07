"""Wiederherstellungspunkte durch die App: Liste, manueller Punkt, Vorschau, Zurückholen,
und der nächtliche Lauf.

Die Zusagen:

- Nur der Admin der Organisation sieht und benutzt die Punkte, nur die eigenen.
- Demo-Organisationen haben keine Punkte — jeder Weg ist dieselbe 404, und der
  nächtliche Lauf lässt sie aus.
- Höchstens ``MANUELL_JE_TAG`` manuelle Punkte je Organisation und Kalendertag
  (Ortszeit); ein unveränderter Stand legt keinen an und zählt nicht.
- Eine Organisation mit abgelaufenem Plan liest weiter, schreibt aber nicht — auch
  hier nicht.
- Der Lauf kommt ab 02:30 Ortszeit einmal je Kalendertag.
"""
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import jwt as _jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event, func, select
from sqlalchemy.orm import undefer

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.org_plan import OrganizationPlan
from app.models.organization import Organization, UserOrganization
from app.models.settings import SystemSetting
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import audit, org_plan, wiederherstellung, wiederherstellung_lauf
from app.services.wiederherstellung import Heute, Plan

BERLIN = ZoneInfo("Europe/Berlin")


@pytest.fixture(autouse=True)
async def reset_db_engine():
    await engine.dispose()
    yield
    await engine.dispose()


def _token(user: User, org: Organization, rolle: str) -> str:
    claims = {
        "sub": str(user.id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        "typ": "access",
        "tv": user.token_version,
        "org_id": str(org.id),
        "org_slug": org.slug,
        "role": rolle,
    }
    return _jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def orgs():
    """Org A (Admin, Planer, ein Konvoi mit Fahrzeug), Org B (fremd), Demo-Org."""
    m = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        admin = User(email=f"wa-ad-{m}@test.invalid", hashed_password="x", first_name="Anna", last_name="Admin")
        planer = User(email=f"wa-pl-{m}@test.invalid", hashed_password="x")
        fremd = User(email=f"wa-fr-{m}@test.invalid", hashed_password="x")
        demo_admin = User(email=f"wa-de-{m}@test.invalid", hashed_password="x")
        db.add_all([admin, planer, fremd, demo_admin])
        await db.flush()
        org_a = Organization(name=f"WA {m}", slug=f"wa{m[:7]}", owner_id=admin.id)
        org_b = Organization(name=f"WB {m}", slug=f"wb{m[:7]}", owner_id=fremd.id)
        demo = Organization(name=f"WD {m}", slug=f"wd{m[:7]}", owner_id=demo_admin.id, is_demo=True)
        db.add_all([org_a, org_b, demo])
        await db.flush()
        db.add_all([
            UserOrganization(user_id=admin.id, organization_id=org_a.id, role="admin"),
            UserOrganization(user_id=planer.id, organization_id=org_a.id, role="planer"),
            UserOrganization(user_id=fremd.id, organization_id=org_b.id, role="admin"),
            UserOrganization(user_id=demo_admin.id, organization_id=demo.id, role="admin"),
        ])
        elw = Vehicle(name="ELW", owner_id=admin.id, org_id=org_a.id)
        k1 = Convoy(name=f"K1 {m}", owner_id=admin.id, organization_id=org_a.id)
        fremd_k = Convoy(name=f"F {m}", owner_id=fremd.id, organization_id=org_b.id)
        demo_k = Convoy(name=f"D {m}", owner_id=demo_admin.id, organization_id=demo.id)
        db.add_all([elw, k1, fremd_k, demo_k])
        await db.flush()
        db.add(ConvoyVehicle(convoy_id=k1.id, vehicle_id=elw.id, position=0))
        await db.commit()
        ids = SimpleNamespace(
            org_a=org_a.id, org_b=org_b.id, demo=demo.id, admin_id=admin.id,
            k1=k1.id, elw=elw.id,
            admin=_token(admin, org_a, "admin"),
            planer=_token(planer, org_a, "planer"),
            fremd=_token(fremd, org_b, "admin"),
            demo_admin=_token(demo_admin, demo, "admin"),
            users=[admin.id, planer.id, fremd.id, demo_admin.id],
        )
    yield ids
    async with AsyncSessionLocal() as db:
        alle = [ids.org_a, ids.org_b, ids.demo]
        await db.execute(delete(OrganizationPlan).where(OrganizationPlan.organization_id.in_(alle)))
        await db.execute(delete(Organization).where(Organization.id.in_(alle)))
        await db.execute(delete(User).where(User.id.in_(ids.users)))
        await db.commit()


@pytest.fixture
async def client():
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _punkt(org_id, anlass="zeitplan"):
    async with AsyncSessionLocal() as db:
        org = await db.get(Organization, org_id)
        punkt, _ = await wiederherstellung.punkt_anlegen(db, org, anlass=anlass, von=None)
        await db.commit()
        return punkt.id


async def _konvoi_umbenennen(konvoi_id, name):
    async with AsyncSessionLocal() as db:
        (await db.get(Convoy, konvoi_id)).name = name
        await db.commit()


URL = "/api/org/wiederherstellung/punkte"


# ── Regeln ohne Datenbank ─────────────────────────────────────────────────


def test_tagesbeginn_in_ortszeit():
    # 23:30 UTC am 6.12. ist schon der 7.12. in Berlin.
    jetzt = datetime(2026, 12, 6, 23, 30, tzinfo=timezone.utc)
    assert wiederherstellung.tagesbeginn(jetzt) == datetime(2026, 12, 7, tzinfo=BERLIN)


@pytest.mark.parametrize(("uhr", "letzter", "faellig"), [
    ((2, 29), None, False),
    ((2, 30), None, True),
    ((2, 31), "2026-12-06", True),
    ((2, 31), "2026-12-07", False),
    ((23, 59), None, True),
])
def test_nacht_faellig(uhr, letzter, faellig):
    jetzt = datetime(2026, 12, 7, *uhr, tzinfo=BERLIN)
    assert wiederherstellung.nacht_faellig(jetzt, letzter) is faellig


# ── Rechte und Sichtbarkeit ───────────────────────────────────────────────


async def test_liste_nur_eigene_org(orgs, client):
    eigener = await _punkt(orgs.org_a)
    await _punkt(orgs.org_b)
    r = await client.get(URL, headers=_h(orgs.admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["id"] for p in body] == [str(eigener)]
    p = body[0]
    assert set(p) == {
        "id", "erstellt_at", "geprueft_at", "anlass", "erstellt_von_name",
        "anzahl_konvois", "anzahl_fahrzeuge", "groesse_bytes",
    }
    assert (p["anlass"], p["anzahl_konvois"], p["anzahl_fahrzeuge"]) == ("zeitplan", 1, 1)
    assert p["erstellt_von_name"] is None


async def test_liste_neueste_zuerst(orgs, client):
    alt = await _punkt(orgs.org_a)
    await _konvoi_umbenennen(orgs.k1, "anders")
    neu = await _punkt(orgs.org_a)
    r = await client.get(URL, headers=_h(orgs.admin))
    assert [p["id"] for p in r.json()] == [str(neu), str(alt)]


async def test_planer_403(orgs, client):
    punkt = await _punkt(orgs.org_a)
    assert (await client.get(URL, headers=_h(orgs.planer))).status_code == 403
    assert (await client.post(URL, headers=_h(orgs.planer))).status_code == 403
    assert (await client.get(f"{URL}/{punkt}/fehlend", headers=_h(orgs.planer))).status_code == 403
    r = await client.post(
        f"{URL}/{punkt}/wiederherstellen", json={"konvois": [str(orgs.k1)]}, headers=_h(orgs.planer)
    )
    assert r.status_code == 403


async def test_demo_404(orgs, client):
    punkt = uuid.uuid4()
    h = _h(orgs.demo_admin)
    assert (await client.get(URL, headers=h)).status_code == 404
    assert (await client.post(URL, headers=h)).status_code == 404
    assert (await client.get(f"{URL}/{punkt}/fehlend", headers=h)).status_code == 404
    r = await client.post(f"{URL}/{punkt}/wiederherstellen", json={"konvois": [str(uuid.uuid4())]}, headers=h)
    assert r.status_code == 404
    async with AsyncSessionLocal() as db:
        anzahl = await db.scalar(
            select(func.count()).select_from(Wiederherstellungspunkt)
            .where(Wiederherstellungspunkt.organization_id == orgs.demo)
        )
    assert anzahl == 0


async def test_fremder_punkt_404(orgs, client):
    fremder = await _punkt(orgs.org_b)
    assert (await client.get(f"{URL}/{fremder}/fehlend", headers=_h(orgs.admin))).status_code == 404
    r = await client.post(
        f"{URL}/{fremder}/wiederherstellen", json={"konvois": [str(uuid.uuid4())]}, headers=_h(orgs.admin)
    )
    assert r.status_code == 404


# ── Manueller Punkt ───────────────────────────────────────────────────────


async def test_manuell_fuenf_am_tag_dann_429(orgs, client):
    for i in range(wiederherstellung.MANUELL_JE_TAG):
        await _konvoi_umbenennen(orgs.k1, f"Stand {i}")
        r = await client.post(URL, headers=_h(orgs.admin))
        assert r.status_code == 201, r.text
        assert r.json()["anlass"] == "manuell"
        assert r.json()["erstellt_von_name"] == "Anna Admin"
    await _konvoi_umbenennen(orgs.k1, "noch einer")
    r = await client.post(URL, headers=_h(orgs.admin))
    assert r.status_code == 429
    assert "5" in r.json()["detail"]
    async with AsyncSessionLocal() as db:
        anzahl = await db.scalar(
            select(func.count()).select_from(Wiederherstellungspunkt)
            .where(Wiederherstellungspunkt.organization_id == orgs.org_a)
        )
        audits = await db.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.org_id == orgs.org_a, AuditLog.action == audit.ORG_PUNKT_ANGELEGT)
        )
    assert anzahl == 5
    assert audits == 5


async def test_gestrige_manuelle_zaehlen_nicht(orgs, client):
    for i in range(wiederherstellung.MANUELL_JE_TAG):
        await _konvoi_umbenennen(orgs.k1, f"Stand {i}")
        assert (await client.post(URL, headers=_h(orgs.admin))).status_code == 201
    async with AsyncSessionLocal() as db:
        for p in (await db.execute(
            select(Wiederherstellungspunkt).where(Wiederherstellungspunkt.organization_id == orgs.org_a)
        )).scalars():
            p.erstellt_at -= timedelta(days=1)
        await db.commit()
    await _konvoi_umbenennen(orgs.k1, "heute")
    assert (await client.post(URL, headers=_h(orgs.admin))).status_code == 201


class _Abfragen:
    """Mitschnitt der SQL-Anweisungen während eines Aufrufs."""

    def __init__(self):
        self.sql: list[str] = []

    def _mit(self, conn, cursor, statement, *a):
        self.sql.append(statement)

    def __enter__(self):
        event.listen(engine.sync_engine, "before_cursor_execute", self._mit)
        return self

    def __exit__(self, *exc):
        event.remove(engine.sync_engine, "before_cursor_execute", self._mit)

    def lesen_daten(self) -> list[str]:
        return [s for s in self.sql if s.lstrip().upper().startswith("SELECT")
                and "org_wiederherstellungspunkte.daten" in s]


async def test_liste_und_unveraendert_laden_den_inhalt_nicht(orgs, client):
    """Der gepackte Stand ist MB groß: Liste und Hash-Vergleich kommen ohne ihn aus."""
    for _ in range(2):
        await _punkt(orgs.org_a)
        await _konvoi_umbenennen(orgs.k1, f"anders-{uuid.uuid4().hex[:6]}")
    assert (await client.post(URL, headers=_h(orgs.admin))).status_code == 201
    with _Abfragen() as q:
        r = await client.get(URL, headers=_h(orgs.admin))
        assert r.status_code == 200 and len(r.json()) == 3
        r = await client.post(URL, headers=_h(orgs.admin))
        assert r.status_code == 200 and r.json()["unveraendert"] is True
    assert q.sql, "Mitschnitt leer — Listener hängt nicht an der Engine der App"
    assert q.lesen_daten() == []


async def test_manuell_unveraendert_200_ohne_neuen_punkt(orgs, client):
    r = await client.post(URL, headers=_h(orgs.admin))
    assert r.status_code == 201
    erster = r.json()
    r = await client.post(URL, headers=_h(orgs.admin))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unveraendert"] is True
    assert body["id"] == erster["id"]
    assert body["geprueft_at"] >= erster["geprueft_at"]
    async with AsyncSessionLocal() as db:
        audits = await db.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.org_id == orgs.org_a, AuditLog.action == audit.ORG_PUNKT_ANGELEGT)
        )
    assert audits == 1


async def test_abgelaufener_plan_nur_lesend(orgs, client, monkeypatch):
    from app.services import saas_funktionen

    monkeypatch.setattr(saas_funktionen, "plaene", lambda art=None: True)
    punkt = await _punkt(orgs.org_a)
    async with AsyncSessionLocal() as db:
        db.add(OrganizationPlan(
            organization_id=orgs.org_a, plan="einsatz", max_vehicles=50, max_planners=10,
            valid_until=datetime.now(timezone.utc).date() - timedelta(days=org_plan.KULANZ_TAGE + 1),
        ))
        await db.commit()
    assert (await client.get(URL, headers=_h(orgs.admin))).status_code == 200
    assert (await client.get(f"{URL}/{punkt}/fehlend", headers=_h(orgs.admin))).status_code == 200
    # Die Plansperre in get_org_context antwortet 402 („nur noch lesbar"), wie überall.
    r = await client.post(URL, headers=_h(orgs.admin))
    assert r.status_code == 402
    r = await client.post(
        f"{URL}/{punkt}/wiederherstellen", json={"konvois": [str(orgs.k1)]}, headers=_h(orgs.admin)
    )
    assert r.status_code == 402


# ── Vorschau und Zurückholen ──────────────────────────────────────────────


async def test_vorschau_und_wiederherstellen_ende_zu_ende(orgs, client):
    punkt = await _punkt(orgs.org_a)
    h = _h(orgs.admin)
    async with AsyncSessionLocal() as db:
        alter_link = (await db.get(Convoy, orgs.k1)).share_token
    r = await client.delete(f"/api/convoys/{orgs.k1}", headers=h)
    assert r.status_code in (200, 204), r.text
    r = await client.delete(f"/api/vehicles/{orgs.elw}", headers=h)
    assert r.status_code in (200, 204), r.text

    r = await client.get(f"{URL}/{punkt}/fehlend", headers=h)
    assert r.status_code == 200, r.text
    fehlt = r.json()
    assert [k["id"] for k in fehlt["konvois"]] == [str(orgs.k1)]
    assert [f["id"] for f in fehlt["fahrzeuge"]] == [str(orgs.elw)]

    r = await client.post(
        f"{URL}/{punkt}/wiederherstellen",
        json={"konvois": [str(orgs.k1)], "fahrzeuge": [str(orgs.elw)]}, headers=h,
    )
    assert r.status_code == 200, r.text
    ergebnis = r.json()
    assert (ergebnis["konvois"], ergebnis["fahrzeuge"]) == (1, 1)
    # Einziger Hinweis: der neue Lese-Link (kein Kartengebiet in Tests, nichts anderes fällt an).
    assert len(ergebnis["hinweise"]) == 1 and "neuen Lese-Link" in ergebnis["hinweise"][0]
    async with AsyncSessionLocal() as db:
        cv = await db.get(ConvoyVehicle, (orgs.k1, orgs.elw))
        assert cv is not None and cv.position == 0
        # Mit dem Konvoi wurde auch sein Lese-Link (/share/<token>) widerrufen; er bleibt es.
        konvoi = await db.get(Convoy, orgs.k1)
        assert konvoi.share_token != alter_link

    # Ein zweites Mal: nichts fehlt mehr → 409 mit den IDs.
    r = await client.post(f"{URL}/{punkt}/wiederherstellen", json={"konvois": [str(orgs.k1)]}, headers=h)
    assert r.status_code == 409
    assert r.json()["detail"]["ids"] == [str(orgs.k1)]


async def test_leere_auswahl_422(orgs, client):
    punkt = await _punkt(orgs.org_a)
    r = await client.post(
        f"{URL}/{punkt}/wiederherstellen", json={"konvois": [], "fahrzeuge": []}, headers=_h(orgs.admin)
    )
    assert r.status_code == 422


async def test_unbekanntes_format_409(orgs, client):
    punkt = await _punkt(orgs.org_a)
    async with AsyncSessionLocal() as db:
        p = await db.get(Wiederherstellungspunkt, punkt, options=[undefer(Wiederherstellungspunkt.daten)])
        stand = wiederherstellung.entpacken(p.daten)
        stand["version"] = 99
        p.daten, _ = wiederherstellung.packen(stand)
        await db.commit()
    h = _h(orgs.admin)
    assert (await client.get(f"{URL}/{punkt}/fehlend", headers=h)).status_code == 409
    r = await client.post(f"{URL}/{punkt}/wiederherstellen", json={"konvois": [str(orgs.k1)]}, headers=h)
    assert r.status_code == 409
    assert "Fassung" in r.json()["detail"]


async def test_fremdschluessel_heisst_inzwischen_geaendert(orgs, monkeypatch):
    """Verschwindet ein Konvoi zwischen Planen und Einfügen (SQLSTATE 23503), ist das keine
    Schemafrage, sondern eine gleichzeitige Änderung — und die Sperre ist danach frei."""
    punkt = await _punkt(orgs.org_a)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == orgs.elw))
        await db.execute(delete(Vehicle).where(Vehicle.id == orgs.elw))
        await db.commit()

    echt = wiederherstellung_lauf.planen
    weg = uuid.uuid4()

    def planen_mit_verschwundenem_konvoi(stand, heute: Heute, **kw) -> Plan:
        plan = echt(stand, heute, **kw)
        # So sähe es aus, wenn der Planungs-Konvoi gerade gelöscht worden wäre.
        plan.zeilen["convoy_vehicles"] = [
            {**cv, "convoy_id": str(weg)} for cv in plan.zeilen["convoy_vehicles"]
        ]
        return plan

    monkeypatch.setattr(wiederherstellung_lauf, "planen", planen_mit_verschwundenem_konvoi)
    async with AsyncSessionLocal() as db:
        user = await db.get(User, orgs.admin_id)
        org = await db.get(Organization, orgs.org_a)
        with pytest.raises(wiederherstellung_lauf.InzwischenGeaendert):
            await wiederherstellung_lauf.wiederherstellen(
                db, org, punkt, konvois=set(), fahrzeuge={orgs.elw}, admin=user, request=None,
            )
        assert not db.in_transaction()
    async with AsyncSessionLocal() as db:
        assert await db.get(Vehicle, orgs.elw) is None


async def test_beliebiger_fehler_rollt_zurueck(orgs, monkeypatch):
    punkt = await _punkt(orgs.org_a)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.vehicle_id == orgs.elw))
        await db.execute(delete(Vehicle).where(Vehicle.id == orgs.elw))
        await db.commit()

    def kaputt(*a, **kw):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(wiederherstellung_lauf, "zeile_zurueck", kaputt)
    async with AsyncSessionLocal() as db:
        user = await db.get(User, orgs.admin_id)
        org = await db.get(Organization, orgs.org_a)
        with pytest.raises(RuntimeError):
            await wiederherstellung_lauf.wiederherstellen(
                db, org, punkt, konvois=set(), fahrzeuge={orgs.elw}, admin=user, request=None,
            )
        assert not db.in_transaction()


async def test_fremdschluessel_409_mit_text(orgs, client, monkeypatch):
    punkt = await _punkt(orgs.org_a)

    async def wirft(*a, **kw):
        raise wiederherstellung_lauf.InzwischenGeaendert()

    monkeypatch.setattr(wiederherstellung_lauf, "wiederherstellen", wirft)
    r = await client.post(
        f"{URL}/{punkt}/wiederherstellen", json={"konvois": [str(orgs.k1)]}, headers=_h(orgs.admin)
    )
    assert r.status_code == 409
    assert "Inzwischen geändert" in r.json()["detail"]


# ── Nächtlicher Lauf ──────────────────────────────────────────────────────


@pytest.fixture
async def ohne_merker():
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key == wiederherstellung_lauf.LAUF_SCHLUESSEL))
            await db.commit()

    await weg()
    yield
    await weg()


async def _anzahl(org_id) -> int:
    async with AsyncSessionLocal() as db:
        return await db.scalar(
            select(func.count()).select_from(Wiederherstellungspunkt)
            .where(Wiederherstellungspunkt.organization_id == org_id)
        )


async def test_nachtlauf(orgs, ohne_merker):
    heute = datetime.now(BERLIN).date()

    async def lauf(stunde, minute):
        async with AsyncSessionLocal() as db:
            jetzt = datetime(heute.year, heute.month, heute.day, stunde, minute, tzinfo=BERLIN)
            return await wiederherstellung_lauf.nachtlauf(db, jetzt)

    assert await lauf(2, 0) == 0
    assert (await _anzahl(orgs.org_a), await _anzahl(orgs.org_b)) == (0, 0)

    neu = await lauf(2, 31)
    assert neu >= 2
    assert (await _anzahl(orgs.org_a), await _anzahl(orgs.org_b), await _anzahl(orgs.demo)) == (1, 1, 0)
    async with AsyncSessionLocal() as db:
        anlass = await db.scalar(
            select(Wiederherstellungspunkt.anlass).where(Wiederherstellungspunkt.organization_id == orgs.org_a)
        )
        merker = await db.get(SystemSetting, wiederherstellung_lauf.LAUF_SCHLUESSEL)
    assert anlass == "zeitplan"
    assert merker.value == heute.isoformat()

    await _konvoi_umbenennen(orgs.k1, "nachts geändert")
    assert await lauf(3, 0) == 0
    assert await _anzahl(orgs.org_a) == 1


async def test_nachtlauf_fehler_einer_org_haelt_nicht_auf(orgs, ohne_merker, monkeypatch):
    echt = wiederherstellung.punkt_anlegen

    async def manchmal_kaputt(db, org, **kw):
        if org.id == orgs.org_b:
            raise RuntimeError("kaputt")
        return await echt(db, org, **kw)

    monkeypatch.setattr(wiederherstellung_lauf, "punkt_anlegen", manchmal_kaputt)
    heute = datetime.now(BERLIN).date()
    async with AsyncSessionLocal() as db:
        await wiederherstellung_lauf.nachtlauf(
            db, datetime(heute.year, heute.month, heute.day, 2, 31, tzinfo=BERLIN)
        )
    assert (await _anzahl(orgs.org_a), await _anzahl(orgs.org_b)) == (1, 0)


async def test_nachtlauf_raeumt_alte_auf(orgs, ohne_merker):
    alt = await _punkt(orgs.org_a)
    async with AsyncSessionLocal() as db:
        p = await db.get(Wiederherstellungspunkt, alt)
        p.erstellt_at -= timedelta(days=settings.retention_wiederherstellung_days + 1)
        await db.commit()
    await _konvoi_umbenennen(orgs.k1, "neu")
    heute = datetime.now(BERLIN).date()
    async with AsyncSessionLocal() as db:
        await wiederherstellung_lauf.nachtlauf(
            db, datetime(heute.year, heute.month, heute.day, 2, 31, tzinfo=BERLIN)
        )
    async with AsyncSessionLocal() as db:
        assert await db.get(Wiederherstellungspunkt, alt) is None
    assert await _anzahl(orgs.org_a) == 1
