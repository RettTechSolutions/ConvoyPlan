"""Welches Sitzungs-Cookie der Passwortwechsel neu setzt.

Wie beim zweiten Anmeldeschritt (``test_mfa_cookie_name.py``) kommt der Name
des Cookies (``cp_session__<slug>``) aus der **Datenbank** und nicht aus dem
Token der Anfrage. Der ist signiert, liegt aber in der Hand des Aufrufers;
CodeQL meldet diesen Fluss als ``py/cookie-injection`` (Alert #45).
"""
import uuid
from unittest.mock import AsyncMock, MagicMock

import bcrypt
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.deps import TokenData, get_current_user, get_token_data
from app.api.routes import auth as auth_routes
from app.database import get_db
from app.main import app
from app.models.organization import Organization
from app.models.user import User

pytestmark = pytest.mark.asyncio

ALT = "altes-Passwort-123!"
NEU = "Neues-Passwort-fuer-den-Test-987!"


def _user() -> MagicMock:
    u = MagicMock(spec=User)
    u.id = uuid.uuid4()
    u.email = "planer@example.com"
    u.is_active = True
    u.is_demo = False
    u.hashed_password = bcrypt.hashpw(ALT.encode(), bcrypt.gensalt(rounds=4)).decode()
    u.token_version = 0
    return u


async def _aendern(*, user, token_data, org, monkeypatch):
    monkeypatch.setattr(auth_routes.audit, "record", AsyncMock())
    db = AsyncMock()
    db.add = MagicMock()
    db.get = AsyncMock(return_value=org)

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_token_data] = lambda: token_data
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await c.post(
                "/api/auth/password",
                json={"current_password": ALT, "new_password": NEU},
                headers={"X-Requested-With": "ConvoyPlan"},
            )
    finally:
        for dep in (get_db, get_current_user, get_token_data):
            app.dependency_overrides.pop(dep, None)


def _cookie_namen(resp) -> list[str]:
    return [h.split("=", 1)[0] for h in resp.headers.get_list("set-cookie")]


async def test_org_cookie_traegt_den_slug_aus_der_datenbank(monkeypatch):
    user = _user()
    org = MagicMock(spec=Organization)
    org.id = uuid.uuid4()
    org.slug = "test-org"
    # Absichtlich anders als in der Datenbank: das Cookie folgt der
    # Organisation, nicht dem, was im Token stand.
    td = TokenData(user_id=str(user.id), org_id=org.id, org_slug="anders-org", role="planer")

    resp = await _aendern(user=user, token_data=td, org=org, monkeypatch=monkeypatch)

    assert resp.status_code == 200, resp.text
    assert _cookie_namen(resp) == ["cp_session__test-org"]


async def test_ohne_organisation_die_globale_sitzung(monkeypatch):
    user = _user()
    td = TokenData(user_id=str(user.id), is_superadmin=True)

    resp = await _aendern(user=user, token_data=td, org=None, monkeypatch=monkeypatch)

    assert resp.status_code == 200, resp.text
    assert _cookie_namen(resp) == ["cp_session"]


async def test_organisation_nicht_mehr_vorhanden(monkeypatch):
    user = _user()
    td = TokenData(user_id=str(user.id), org_id=uuid.uuid4(), org_slug="weg", role="planer")

    resp = await _aendern(user=user, token_data=td, org=None, monkeypatch=monkeypatch)

    assert resp.status_code == 401
    assert _cookie_namen(resp) == []
