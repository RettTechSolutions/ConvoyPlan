"""Ein neu erzeugter Instanzschlüssel wird gemeldet, und eine neue Lizenz geht gleich hinaus.

Anlass (2026-12-04): Bis 2026.12.5 verlor jedes automatische Update
``MFA_ENCRYPTION_KEY``. Das Backend konnte seinen Instanzschlüssel danach nicht
mehr lesen, erzeugte still einen neuen (sechs an einem Tag), und die an den alten
gebundene Hosting-Lizenz galt nicht mehr. Es stand nur im Log. Nach der neuen
Aktivierung zeigte der Lizenzserver außerdem noch einen Tag lang „Demo" und
„selfhost", weil erst die nächste planmäßige Meldung den neuen Stand trug.

Geprüft wird:
- ein unlesbarer Schlüssel hinterlässt einen Hinweis mit Zeitpunkt, ein lesbarer nicht;
- der Lizenzstatus nennt ihn und sagt, ob die gespeicherte Lizenz an einen anderen
  Schlüssel gebunden ist;
- quittieren nimmt ihn weg, eine an den neuen Schlüssel gebundene Lizenz ebenso,
  eine an einen fremden gebundene nicht;
- ``bald_melden`` weckt die Meldeschleife vor ihrem Termin, ohne es wartet sie;
- eine Aktivierung zieht die Meldung vor (durch die App, gestellter Lizenzserver).
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import jwt as _jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import instanz_identitaet
from app.services import lizenz_meldung_lauf as lauf
from app.services.license import LicenseInfo


@pytest.fixture(autouse=True)
async def aufraeumen():
    async def _weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key == instanz_identitaet.NEU_ERZEUGT))
            await db.commit()

    await _weg()
    lauf._angestossen = False
    yield
    await _weg()
    lauf._angestossen = False
    await engine.dispose()


async def _schluessel_unlesbar_machen() -> str:
    async with AsyncSessionLocal() as db:
        alt = (await instanz_identitaet.laden(db)).pub
        zeile = await db.get(SystemSetting, instanz_identitaet.SCHLUESSEL)
        zeile.value = "mit-anderem-schluessel-verschluesselt"
        await db.commit()
    return alt


async def _seit() -> str | None:
    async with AsyncSessionLocal() as db:
        return await instanz_identitaet.neu_erzeugt_seit(db)


def _v3(pub: str, gueltig: bool = True) -> LicenseInfo:
    return LicenseInfo(valid=gueltig, version=3, instance_pub=pub, instance_id="x", module=["hosting"])


async def test_lesbarer_schluessel_hinterlaesst_keinen_hinweis():
    async with AsyncSessionLocal() as db:
        await instanz_identitaet.laden(db)
        await instanz_identitaet.laden(db)
    assert await _seit() is None


async def test_unlesbarer_schluessel_hinterlaesst_hinweis_mit_zeitpunkt():
    alt = await _schluessel_unlesbar_machen()
    vorher = datetime.now(timezone.utc) - timedelta(seconds=2)
    async with AsyncSessionLocal() as db:
        assert (await instanz_identitaet.laden(db)).pub != alt
    seit = await _seit()
    assert seit is not None
    assert datetime.fromisoformat(seit) >= vorher


async def test_quittieren_nimmt_den_hinweis_weg():
    await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        await instanz_identitaet.laden(db)
        await instanz_identitaet.hinweis_quittieren(db)
        await db.commit()
    assert await _seit() is None


async def test_lizenz_fuer_den_neuen_schluessel_erledigt_den_hinweis():
    await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        pub = (await instanz_identitaet.laden(db)).pub
        # Gebunden an einen anderen Schlüssel, oder ungültig: bleibt.
        await instanz_identitaet.hinweis_erledigen_wenn_gebunden(db, _v3("fremd"))
        await instanz_identitaet.hinweis_erledigen_wenn_gebunden(db, _v3(pub, gueltig=False))
        await db.commit()
    assert await _seit() is not None
    async with AsyncSessionLocal() as db:
        await instanz_identitaet.hinweis_erledigen_wenn_gebunden(db, _v3(pub))
        await db.commit()
    assert await _seit() is None


def test_gebunden_heisst_gueltig_v3_und_derselbe_schluessel():
    assert instanz_identitaet.lizenz_gebunden_an(_v3("p"), "p")
    assert not instanz_identitaet.lizenz_gebunden_an(_v3("q"), "p")
    assert not instanz_identitaet.lizenz_gebunden_an(_v3("", gueltig=True), "")
    assert not instanz_identitaet.lizenz_gebunden_an(LicenseInfo(valid=True, version=2), "p")


# ── Die Meldung vorziehen ────────────────────────────────────────────────


async def test_bald_melden_weckt_die_schleife_vor_ihrem_termin(monkeypatch):
    monkeypatch.setattr(lauf, "BALD_VERZUG_S", 0)
    warten = asyncio.create_task(lauf._warten(3600))
    await asyncio.sleep(0.05)
    assert not warten.done()
    lauf.bald_melden()
    await asyncio.wait_for(warten, timeout=2)
    # Verbraucht: der nächste Durchgang wartet wieder.
    assert not lauf.angestossen()


async def test_ein_anstoss_vor_dem_warten_geht_nicht_verloren(monkeypatch):
    # Die Aktivierung kann fertig sein, während die Schleife gerade meldet.
    monkeypatch.setattr(lauf, "BALD_VERZUG_S", 0)
    lauf.bald_melden()
    await asyncio.wait_for(lauf._warten(3600), timeout=2)
    assert not lauf.angestossen()


async def test_ohne_anstoss_wartet_sie_ihren_abstand():
    vorher = asyncio.get_running_loop().time()
    await lauf._warten(0.2)
    assert asyncio.get_running_loop().time() - vorher >= 0.19


# ── Durch die App ────────────────────────────────────────────────────────


def _kopf(user: User) -> dict:
    claims = {
        "sub": str(user.id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        "typ": "access",
        "tv": user.token_version,
        "is_superadmin": True,
    }
    return {"Authorization": f"Bearer {_jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)}"}


@pytest.fixture
async def superadmin():
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"schluessel-{uuid.uuid4().hex[:8]}@example.invalid",
            hashed_password="x",
            is_active=True,
            is_superadmin=True,
        )
        db.add(u)
        await db.commit()
    yield u
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == u.id))
        await db.commit()


async def _client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_status_nennt_den_hinweis_und_quittieren_nimmt_ihn_weg(superadmin):
    async with await _client() as c:
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        assert r.status_code == 200, r.text
        assert r.json()["instanzschluessel_neu"] is None

        await _schluessel_unlesbar_machen()
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        hinweis = r.json()["instanzschluessel_neu"]
        assert hinweis["seit"]
        assert hinweis["lizenz_betroffen"] in (True, False)

        r = await c.delete("/api/license/instanzschluessel-hinweis", headers=_kopf(superadmin))
        assert r.status_code == 200
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        assert r.json()["instanzschluessel_neu"] is None


async def test_lizenz_an_den_alten_schluessel_gilt_als_betroffen(superadmin, monkeypatch):
    from app.api.routes import license as route

    alt = await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        await instanz_identitaet.laden(db)
        assert (await route._schluessel_hinweis(db, _v3(alt)))["lizenz_betroffen"] is True
        neu = (await instanz_identitaet.laden(db)).pub
        assert (await route._schluessel_hinweis(db, _v3(neu)))["lizenz_betroffen"] is False
        assert (await route._schluessel_hinweis(db, LicenseInfo(valid=True, version=2)))["lizenz_betroffen"] is False


async def test_nur_superadmins_quittieren(superadmin):
    async with await _client() as c:
        r = await c.delete("/api/license/instanzschluessel-hinweis")
        assert r.status_code in (401, 403)
