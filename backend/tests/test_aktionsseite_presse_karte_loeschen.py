"""Private Freigabekarte: Organisation gelöscht.

Mit der Organisation fallen Bot-Token und Karten weg. Danach käme niemand mehr
an die Bilder in den Chats der Presse, also nimmt der Bot sie dabei heraus —
auf jedem Weg, auf dem eine Organisation verschwindet.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select

from app.database import AsyncSessionLocal
from app.models.organization import Organization
from app.models.public_tracker import PublicTrackerTelegram
from app.models.user import User
from app.services import aktionsseite_presse_karte as pk
from app.services import retention
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    _token,
    aktion,
    client,
    h,
    reset_db_engine,
)
from tests.test_aktionsseite_presse_karte import (  # noqa: F401
    _abgleich,
    _beitrag,
    _ist_rot,
    _karten,
    _knoepfe,
    an,
)
from tests.test_aktionsseite_telegram import TOKEN, seite, telegram  # noqa: F401

WEGE = ["inhaber", "admin", "demo-beenden", "demo-abgelaufen", "benutzer", "dsgvo"]


@pytest.fixture
async def superadmin():
    async with AsyncSessionLocal() as db:
        u = User(email=f"su-{uuid.uuid4().hex[:8]}@test.invalid", hashed_password="x", is_superadmin=True)
        db.add(u)
        await db.commit()
        wer = u.id, _token(u.id, u.token_version, is_superadmin=True)
    yield wer[1]
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == wer[0]))
        await db.commit()


async def _weg_damit(weg: str, aktion, client, superadmin) -> None:
    if weg.startswith("demo"):
        async with AsyncSessionLocal() as db:
            org = await db.get(Organization, aktion.org_id)
            org.is_demo, org.demo_expires_at = True, datetime.now(timezone.utc) - timedelta(minutes=1)
            await db.commit()
    if weg == "demo-abgelaufen":
        async with AsyncSessionLocal() as db:
            await retention.run_all(db)
    else:
        url, wer = {
            "inhaber": (f"/api/organizations/{aktion.org_id}", aktion.admin),
            "admin": (f"/api/admin/organizations/{aktion.org_id}", superadmin),
            "demo-beenden": (f"/api/admin/demo-sessions/{aktion.org_id}", superadmin),
            "benutzer": (f"/api/admin/users/{aktion.users[0]}", superadmin),
            "dsgvo": (f"/api/admin/users/{aktion.users[0]}/data", superadmin),
        }[weg]
        r = await client.delete(url, headers=h(wer))
        assert r.status_code == 204, r.text
    async with AsyncSessionLocal() as db:
        assert await db.get(Organization, aktion.org_id) is None


@pytest.mark.parametrize("weg", WEGE)
async def test_bilder_gehen_mit_der_organisation(aktion, an, client, telegram, superadmin, weg):
    await _beitrag(an, aktion)
    await _abgleich(aktion)
    [karte] = await _karten(aktion)
    telegram.mit_token.clear()
    telegram.aufrufe.clear()
    await _weg_damit(weg, aktion, client, superadmin)
    [(token, methode, d)] = telegram.mit_token
    assert (token, methode, d["message_id"]) == (TOKEN, "editMessageMedia", karte.message_id)
    assert not _ist_rot(d["_dateien"]["bild"]) and not _knoepfe(d)
    assert d["media"]["caption"] == pk.TEXT_ENTFERNT


@pytest.mark.parametrize("weg", WEGE)
async def test_ohne_karten_kein_aufruf(aktion, an, client, telegram, superadmin, weg):
    telegram.aufrufe.clear()
    await _weg_damit(weg, aktion, client, superadmin)
    assert telegram.aufrufe == []


@pytest.mark.parametrize("was", ["telegram", "abloesen", "einziehen"])
async def test_stoerung_haelt_das_loeschen_nicht_auf(
    aktion, an, client, telegram, superadmin, monkeypatch, was
):
    await _beitrag(an, aktion)
    await _abgleich(aktion)

    async def _sql_fehler(db, org_id):
        await db.execute(select(func.no_such_function()))

    async def _kaputt(*a, **kw):
        raise RuntimeError("kaputt")

    if was == "telegram":
        telegram.fehler["editMessageMedia"] = (0, "timeout")
    elif was == "abloesen":
        monkeypatch.setattr(pk, "bot_abloesen", _sql_fehler)
    else:
        monkeypatch.setattr(pk, "einziehen", _kaputt)
    await _weg_damit("admin", aktion, client, superadmin)
    async with AsyncSessionLocal() as db:
        assert await db.get(PublicTrackerTelegram, aktion.org_id) is None
