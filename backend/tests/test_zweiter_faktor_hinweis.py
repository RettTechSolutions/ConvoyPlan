"""Hinweis auf den zweiten Faktor nach dem Login.

Wer sich nur mit Passwort anmeldet, bekommt im Portal einen Dialog, über den
sich ein Passkey oder eine Authenticator-App einrichten lässt. Ob er fällig ist,
entscheidet ``services/zweiter_faktor.py``; ``/api/auth/me`` meldet es, und
``POST /api/auth/zweiter-faktor/spaeter`` stellt ihn für sieben Tage zurück.
Spec: ``docs/superpowers/specs/2026-12-09-zweiter-faktor-hinweis-design.md``.
"""
from datetime import UTC, datetime, timedelta

import pytest

from app.services import zweiter_faktor

JETZT = datetime(2026, 12, 9, 12, tzinfo=UTC)


# ── Die Regel, ohne Datenbank ─────────────────────────────────────────────────

@pytest.mark.parametrize(
    "mfa,passkeys,erwartet",
    [(False, 0, False), (True, 0, True), (False, 1, True), (True, 2, True)],
)
def test_vorhanden(mfa, passkeys, erwartet):
    assert zweiter_faktor.vorhanden(mfa, passkeys) is erwartet


def test_ohne_faktor_faellig():
    assert zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=None, jetzt=JETZT)


def test_demo_nie():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=True, hinweis_bis=None, jetzt=JETZT)


def test_zurueckgestellt_nicht_faellig():
    assert not zweiter_faktor.hinweis_faellig(
        vorhanden=False, is_demo=False, hinweis_bis=JETZT + timedelta(seconds=1), jetzt=JETZT
    )


def test_zurueckstellung_abgelaufen_wieder_faellig():
    assert zweiter_faktor.hinweis_faellig(vorhanden=False, is_demo=False, hinweis_bis=JETZT, jetzt=JETZT)


def test_vorhanden_schlaegt_alles():
    assert not zweiter_faktor.hinweis_faellig(vorhanden=True, is_demo=False, hinweis_bis=None, jetzt=JETZT)


def test_zurueckstellen_sind_sieben_tage():
    assert zweiter_faktor.zurueckgestellt_bis(JETZT) == JETZT + timedelta(days=7)


# ── Durch die App, gegen die Datenbank ────────────────────────────────────────

import os  # noqa: E402
import uuid  # noqa: E402
from datetime import date  # noqa: E402

import bcrypt  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import delete, update  # noqa: E402

from app.api.routes.auth import create_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import AsyncSessionLocal, engine  # noqa: E402
from app.models.org_plan import OrganizationPlan  # noqa: E402
from app.models.organization import Organization, UserOrganization  # noqa: E402
from app.models.passkey import Passkey  # noqa: E402
from app.models.user import User  # noqa: E402


@pytest.fixture(autouse=True)
async def reset_db_engine():
    yield
    await engine.dispose()


@pytest.fixture
async def konto():
    marker = uuid.uuid4().hex[:8]
    hashed = bcrypt.hashpw(b"Kennwort-123456", bcrypt.gensalt(4)).decode()
    async with AsyncSessionLocal() as db:
        user = User(email=f"zf-{marker}@test.invalid", hashed_password=hashed)
        db.add(user)
        await db.flush()
        org = Organization(name="ZF-Test", slug=f"zf-{marker}", owner_id=user.id)
        db.add(org)
        await db.flush()
        db.add(UserOrganization(user_id=user.id, organization_id=org.id, role="planer"))
        await db.commit()
        await db.refresh(user)
    yield {"user": user, "org": org}
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Passkey).where(Passkey.user_id == user.id))
        await db.execute(delete(OrganizationPlan).where(OrganizationPlan.organization_id == org.id))
        await db.execute(delete(UserOrganization).where(UserOrganization.user_id == user.id))
        await db.execute(delete(Organization).where(Organization.id == org.id))
        await db.execute(delete(User).where(User.id == user.id))
        await db.commit()


def _client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _org(konto) -> dict:
    u, o = konto["user"], konto["org"]
    return {"Authorization": f"Bearer {create_token(str(u.id), False, str(o.id), o.slug, 'planer', u.token_version)}"}


async def _setzen(user_id, **werte):
    async with AsyncSessionLocal() as db:
        await db.execute(update(User).where(User.id == user_id).values(**werte))
        await db.commit()


async def _hinweis_bis(user_id):
    async with AsyncSessionLocal() as db:
        return (await db.get(User, user_id)).zweiter_faktor_hinweis_bis


async def _me(headers) -> dict:
    async with _client() as c:
        r = await c.get("/api/auth/me", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["zweiter_faktor"]


async def _passkey_anlegen(user_id) -> None:
    async with AsyncSessionLocal() as db:
        db.add(Passkey(user_id=user_id, credential_id=os.urandom(16), public_key=b"x", name="Test"))
        await db.commit()


async def test_me_ohne_faktor_faellig(konto):
    assert await _me(_org(konto)) == {"vorhanden": False, "totp": False, "passkeys": 0, "hinweis_faellig": True}


async def test_me_superadmin_bekommt_feld(konto):
    u = konto["user"]
    await _setzen(u.id, is_superadmin=True)
    zf = await _me({"Authorization": f"Bearer {create_token(str(u.id), True, None, None, None, u.token_version)}"})
    assert zf["hinweis_faellig"] is True


async def test_me_mit_totp_nicht_faellig(konto):
    await _setzen(konto["user"].id, mfa_enabled=True)
    zf = await _me(_org(konto))
    assert zf["vorhanden"] is True and zf["totp"] is True and zf["hinweis_faellig"] is False


async def test_me_mit_passkey_nicht_faellig(konto):
    await _passkey_anlegen(konto["user"].id)
    zf = await _me(_org(konto))
    assert zf["passkeys"] == 1 and zf["vorhanden"] is True and zf["hinweis_faellig"] is False


async def test_passkey_entfernt_hinweis_wieder_faellig(konto):
    await _passkey_anlegen(konto["user"].id)
    assert (await _me(_org(konto)))["hinweis_faellig"] is False
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Passkey).where(Passkey.user_id == konto["user"].id))
        await db.commit()
    assert (await _me(_org(konto)))["hinweis_faellig"] is True


async def test_spaeter_stellt_sieben_tage_zurueck(konto):
    async with _client() as c:
        r = await c.post("/api/auth/zweiter-faktor/spaeter", headers=_org(konto))
    assert r.status_code == 204, r.text
    assert (await _me(_org(konto)))["hinweis_faellig"] is False
    bis = await _hinweis_bis(konto["user"].id)
    soll = datetime.now(UTC) + timedelta(days=7)
    assert soll - timedelta(seconds=60) < bis < soll + timedelta(seconds=60)


async def test_spaeter_bei_demo_ohne_wirkung(konto):
    await _setzen(konto["user"].id, is_demo=True)
    async with _client() as c:
        r = await c.post("/api/auth/zweiter-faktor/spaeter", headers=_org(konto))
    assert r.status_code == 204
    assert await _hinweis_bis(konto["user"].id) is None


async def test_spaeter_bei_abgelaufenem_plan(konto, monkeypatch):
    # Pläne gelten nur auf dem Hosting-Server (``saas_funktionen``).
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    async with AsyncSessionLocal() as db:
        db.add(OrganizationPlan(
            organization_id=konto["org"].id, plan="hosting_s",
            valid_until=date.today() - timedelta(days=30),
        ))
        await db.commit()
    async with _client() as c:
        # Gegenprobe: die Organisation ist wirklich gesperrt.
        gesperrt = await c.post("/api/vehicles/", json={"name": "LF"}, headers=_org(konto))
        r = await c.post("/api/auth/zweiter-faktor/spaeter", headers=_org(konto))
    assert gesperrt.status_code == 402, gesperrt.text
    assert r.status_code == 204, r.text


async def test_spaeter_ohne_anmeldung_401(konto):
    async with _client() as c:
        r = await c.post("/api/auth/zweiter-faktor/spaeter")
    assert r.status_code == 401
