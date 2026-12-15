"""Ein neuer Instanzschlüssel entsteht nur bewusst, und eine neue Lizenz geht gleich hinaus.

Anlass (2026-12-04, 2026-12-10): Fehlte dem Backend nach einem Update die ``.env``
(``MFA_ENCRYPTION_KEY``), konnte es seinen Instanzschlüssel nicht lesen und erzeugte
still einen neuen — die gebundene Hosting-Lizenz galt danach nicht mehr, auch nicht
mit der richtigen ``.env``. Seit 2026.12.12 bleibt ein unlesbarer Schlüssel, wie er
ist (``test_instanzschluessel_unlesbar.py``); ersetzt wird er nur auf ausdrücklichen
Wunsch eines Superadmins.

Geprüft wird:
- ein unlesbarer Schlüssel hinterlässt keinen Hinweis und wird nicht ersetzt;
- ``neu_erzeugen`` ersetzt nur einen unlesbaren, legt den alten Wert beiseite und
  hinterlässt einen Hinweis mit Zeitpunkt;
- quittieren nimmt den Hinweis weg, eine an den neuen Schlüssel gebundene Lizenz
  ebenso, eine an einen fremden gebundene nicht;
- durch die App: Bestätigung verlangt, nur bei unlesbarem Schlüssel, nur Superadmins;
- ``bald_melden`` weckt die Meldeschleife vor ihrem Termin, ohne es wartet sie.
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import jwt as _jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.settings import SystemSetting
from app.models.user import User
from app.middleware import license_guard
from app.services import betriebsart, instanz_identitaet
from app.services import lizenz_meldung_lauf as lauf
from app.services.license import LicenseInfo


@pytest.fixture(autouse=True)
async def aufraeumen():
    """Hinweis weg; Schlüssel und beiseitegelegter Wert wie vorher — die übrigen
    Tests brauchen einen lesbaren Schlüssel, und ein unlesbarer heilt nicht mehr."""
    schluessel = (instanz_identitaet.SCHLUESSEL, instanz_identitaet.ALT)

    async def _lesen() -> dict[str, str]:
        async with AsyncSessionLocal() as db:
            await instanz_identitaet.versuchen(db)  # legt beim allerersten Mal an
            return {k: v for k in schluessel if (v := await _wert(db, k)) is not None}

    async def _weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key == instanz_identitaet.NEU_ERZEUGT))
            await db.commit()

    vorher = await _lesen()
    # Neu erzeugen leert den Cache des Lizenzwächters; die übrigen Tests leben vom
    # vorbelegten (conftest.py).
    cache = (license_guard._license_valid, license_guard._license_checked_at)
    erlaubnis = betriebsart._erlaubnis
    await _weg()
    lauf._angestossen = False
    yield
    license_guard._license_valid, license_guard._license_checked_at = cache
    betriebsart.setzen(erlaubnis)
    await _weg()
    async with AsyncSessionLocal() as db:
        await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(schluessel)))
        for k, v in vorher.items():
            db.add(SystemSetting(key=k, value=v))
        await db.commit()
    instanz_identitaet._gewarnt = False
    lauf._angestossen = False
    await engine.dispose()


async def _wert(db, key: str) -> str | None:
    zeile = await db.get(SystemSetting, key)
    return None if zeile is None else zeile.value


async def _schluessel_unlesbar_machen() -> tuple[str, str]:
    """Liefert den öffentlichen Teil vorher und den nun gespeicherten (unlesbaren) Wert."""
    async with AsyncSessionLocal() as db:
        alt = (await instanz_identitaet.laden(db)).pub
        zeile = await db.get(SystemSetting, instanz_identitaet.SCHLUESSEL)
        zeile.value = "mit-anderem-schluessel-verschluesselt"
        await db.commit()
    return alt, "mit-anderem-schluessel-verschluesselt"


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


async def test_unlesbarer_schluessel_wird_nicht_ersetzt():
    _, kaputt = await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        with pytest.raises(instanz_identitaet.NichtLesbar):
            await instanz_identitaet.laden(db)
        assert await instanz_identitaet.versuchen(db) is None
        assert not await instanz_identitaet.lesbar(db)
    async with AsyncSessionLocal() as db:
        assert await _wert(db, instanz_identitaet.SCHLUESSEL) == kaputt
    assert await _seit() is None


async def test_neu_erzeugen_ersetzt_nur_einen_unlesbaren():
    async with AsyncSessionLocal() as db:
        await instanz_identitaet.laden(db)
        with pytest.raises(ValueError):
            await instanz_identitaet.neu_erzeugen(db)
    assert await _seit() is None


async def test_neu_erzeugen_legt_den_alten_beiseite_und_hinterlaesst_hinweis():
    alt, kaputt = await _schluessel_unlesbar_machen()
    vorher = datetime.now(timezone.utc) - timedelta(seconds=2)
    async with AsyncSessionLocal() as db:
        neu = await instanz_identitaet.neu_erzeugen(db)
        await db.commit()
    assert neu.pub != alt
    async with AsyncSessionLocal() as db:
        assert (await instanz_identitaet.laden(db)).pub == neu.pub
        assert await _wert(db, instanz_identitaet.ALT) == kaputt
    seit = await _seit()
    assert seit is not None
    assert datetime.fromisoformat(seit) >= vorher


async def test_quittieren_nimmt_den_hinweis_weg():
    await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        await instanz_identitaet.neu_erzeugen(db)
        await instanz_identitaet.hinweis_quittieren(db)
        await db.commit()
    assert await _seit() is None


async def test_lizenz_fuer_den_neuen_schluessel_erledigt_den_hinweis():
    await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        pub = (await instanz_identitaet.neu_erzeugen(db)).pub
        await db.commit()
    async with AsyncSessionLocal() as db:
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


NEU = "/api/license/instanzschluessel/neu"


async def test_status_nennt_unlesbar_und_neu_erzeugen_braucht_bestaetigung(superadmin):
    async with await _client() as c:
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        assert r.status_code == 200, r.text
        assert r.json()["instanzschluessel_neu"] is None
        assert r.json()["instanzschluessel_nicht_lesbar"] is None

        # Lesbar: nichts zu ersetzen.
        r = await c.post(NEU, json={"bestaetigung": "NEU ERZEUGEN"}, headers=_kopf(superadmin))
        assert r.status_code == 409

        await _schluessel_unlesbar_machen()
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        body = r.json()
        assert body["instanzschluessel_nicht_lesbar"]["meldung"] == "Instanzschlüssel nicht lesbar"
        assert ".env" in body["instanzschluessel_nicht_lesbar"]["hinweis"]
        assert body["instanzschluessel_neu"] is None

        r = await c.post(NEU, json={"bestaetigung": "ja"}, headers=_kopf(superadmin))
        assert r.status_code == 422
        r = await c.post(NEU, json={"bestaetigung": "NEU ERZEUGEN"}, headers=_kopf(superadmin))
        assert r.status_code == 200, r.text
        pub = r.json()["instance_pub"]

        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        body = r.json()
        assert body["instanzschluessel_nicht_lesbar"] is None
        assert body["instanzschluessel_neu"]["seit"]

        r = await c.delete("/api/license/instanzschluessel-hinweis", headers=_kopf(superadmin))
        assert r.status_code == 200
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        assert r.json()["instanzschluessel_neu"] is None
    async with AsyncSessionLocal() as db:
        assert (await instanz_identitaet.laden(db)).pub == pub
        aktionen = (
            await db.execute(select(AuditLog.action).where(AuditLog.actor_id == superadmin.id))
        ).scalars().all()
    assert "license.instanzschluessel_neu" in aktionen


async def test_lizenz_an_den_alten_schluessel_gilt_als_betroffen():
    from app.api.routes import license as route

    alt, _ = await _schluessel_unlesbar_machen()
    async with AsyncSessionLocal() as db:
        neu = (await instanz_identitaet.neu_erzeugen(db)).pub
        await db.commit()
    async with AsyncSessionLocal() as db:
        assert (await route._schluessel_hinweis(db, _v3(alt)))["lizenz_betroffen"] is True
        assert (await route._schluessel_hinweis(db, _v3(neu)))["lizenz_betroffen"] is False
        assert (await route._schluessel_hinweis(db, LicenseInfo(valid=True, version=2)))["lizenz_betroffen"] is False


async def test_nur_superadmins(superadmin):
    async with await _client() as c:
        r = await c.delete("/api/license/instanzschluessel-hinweis")
        assert r.status_code in (401, 403)
        r = await c.post(NEU, json={"bestaetigung": "NEU ERZEUGEN"})
        assert r.status_code in (401, 403)
