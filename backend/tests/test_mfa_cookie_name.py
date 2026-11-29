"""Welches Sitzungs-Cookie der zweite Anmeldeschritt (TOTP) setzt.

Der Name des Cookies (``cp_session__<slug>``) kommt aus der **Datenbank**,
nicht aus dem ``mfa_token`` der Anfrage. Der Token ist zwar signiert, aber er
liegt in der Hand des Aufrufers, und CodeQL hat genau diesen Fluss als
``py/cookie-injection`` gemeldet (Alert #45). Die Organisation, deren Sitzung
entsteht, ist ohnehin die aus der Datenbank — das Cookie heißt jetzt auch so.
"""
import uuid
from unittest.mock import AsyncMock, MagicMock

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import auth as auth_routes
from app.api.routes.auth import create_mfa_pending_token
from app.database import get_db
from app.main import app
from app.models.organization import Organization, UserOrganization
from app.models.user import User
from app.services.crypto import encrypt_secret

pytestmark = pytest.mark.asyncio

SECRET = pyotp.random_base32()


def _user() -> MagicMock:
    u = MagicMock(spec=User)
    u.id = uuid.uuid4()
    u.email = "planer@example.com"
    u.is_active = True
    u.mfa_secret = encrypt_secret(SECRET)
    u.token_version = 0
    return u


def _db(*, user, org=None, membership=None) -> AsyncMock:
    db = AsyncMock()

    async def execute(stmt, *a, **k):
        entity = stmt.column_descriptions[0]["entity"]
        r = MagicMock()
        r.scalar_one_or_none.return_value = {
            User: user,
            Organization: org,
            UserOrganization: membership,
        }.get(entity)
        return r

    db.execute = AsyncMock(side_effect=execute)
    return db


async def _verify(db, mfa_token: str, monkeypatch):
    monkeypatch.setattr(auth_routes.audit, "record", AsyncMock())

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await c.post(
                "/api/auth/mfa/verify",
                json={"mfa_token": mfa_token, "code": pyotp.TOTP(SECRET).now()},
                headers={"X-Requested-With": "ConvoyPlan"},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)


def _cookie_namen(resp) -> list[str]:
    return [h.split("=", 1)[0] for h in resp.headers.get_list("set-cookie")]


async def test_org_cookie_traegt_den_slug_aus_der_datenbank(monkeypatch):
    user = _user()
    org = MagicMock(spec=Organization)
    org.id = uuid.uuid4()
    org.slug = "test-org"
    membership = MagicMock(spec=UserOrganization)
    membership.role = "planer"

    # Absichtlich anders geschrieben als in der Datenbank: das Cookie folgt
    # der gefundenen Organisation, nicht dem, was im Token stand.
    token = create_mfa_pending_token(str(user.id), org_slug="Test-Org")
    resp = await _verify(_db(user=user, org=org, membership=membership), token, monkeypatch)

    assert resp.status_code == 200, resp.text
    assert _cookie_namen(resp) == ["cp_session__test-org"]


async def test_ohne_organisation_die_globale_sitzung(monkeypatch):
    user = _user()
    token = create_mfa_pending_token(str(user.id))
    resp = await _verify(_db(user=user), token, monkeypatch)

    assert resp.status_code == 200, resp.text
    assert _cookie_namen(resp) == ["cp_session"]
