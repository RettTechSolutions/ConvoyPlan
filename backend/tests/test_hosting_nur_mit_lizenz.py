"""Hosting-Server nur mit Lizenz: ``INSTANCE_MODE=hosting`` allein reicht nicht.

Die Erlaubnis kommt aus einer Lizenz v3 mit dem Modul ``hosting``, gebunden an
genau diese Instanz (``services/betriebsart.py``). Erst die Regel ohne Datenbank,
dann ``aktualisieren`` gegen die Datenbank mit echten Ed25519-Signaturen aus der
Attrappe des Lizenzservers, zuletzt die Wirkung durch die App.
"""

from datetime import date, datetime, timedelta, timezone
import uuid

from httpx import ASGITransport, AsyncClient
import jwt as _jwt
import pytest
from sqlalchemy import delete

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import betriebsart, instanz_identitaet, lizenz_kette
from app.services import license as lic
from app.services.instance import WIDERRUFEN_SCHLUESSEL, get_or_create_instance_id
from tests.lizenzserver_attrappe import Kette, lizenz_payload


@pytest.fixture(autouse=True)
async def eigene_verbindungen():
    """Jeder Test bekommt frische Verbindungen — asyncpg bindet sie an die Schleife."""
    yield
    await engine.dispose()


@pytest.fixture
def kette(monkeypatch) -> Kette:
    k = Kette()
    monkeypatch.setattr(lizenz_kette, "WURZELN", k.wurzeln)
    return k


@pytest.fixture
def hosting_gewuenscht(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    # Die Testvorgabe aus conftest gilt hier nicht: diese Datei prüft genau sie.
    betriebsart.setzen(betriebsart.Erlaubnis(False, "Test"))


async def _instanz() -> tuple[str, str]:
    async with AsyncSessionLocal() as db:
        iid = await get_or_create_instance_id(db)
        pub = (await instanz_identitaet.laden(db)).pub
        await db.commit()
    return iid, pub


def _info(kette: Kette, iid="iid", pub="pub", **felder) -> lic.LicenseInfo:
    payload = lizenz_payload(instance_id=iid, instance_pub=pub, **felder)
    return lic.validate_license(kette.lizenz(payload), iid, pub)


# ── Regel ohne Datenbank ─────────────────────────────────────────────────


def test_regel(kette):
    regel = betriebsart.erlaubnis_aus_lizenz
    assert regel(_info(kette, module=["hosting"]), "iid", "pub", False).erlaubt
    # Ohne Modul, mit anderen Modulen, widerrufen.
    assert not regel(_info(kette), "iid", "pub", False).erlaubt
    assert not regel(_info(kette, module=["tracker", "mcp"]), "iid", "pub", False).erlaubt
    e = regel(_info(kette, module=["hosting"]), "iid", "pub", True)
    assert not e.erlaubt and "widerrufen" in e.grund
    # Für eine andere Instanz — auch nur der Schlüssel anders (Datenbank-Dump).
    assert not regel(_info(kette, module=["hosting"]), "andere", "pub", False).erlaubt
    assert not regel(_info(kette, module=["hosting"]), "iid", "anderer", False).erlaubt
    # Ungebunden gilt nie, auch wenn validate_license die Bindung überspringt.
    e = regel(_info(kette, iid="", pub="", module=["hosting"]), "iid", "pub", False)
    assert not e.erlaubt and "keine Instanz" in e.grund


def test_ablauf_nimmt_die_erlaubnis_nicht(kette):
    gestern = (date.today() - timedelta(days=1)).isoformat()
    info = _info(kette, module=["hosting"], expires=gestern)
    assert not info.valid
    e = betriebsart.erlaubnis_aus_lizenz(info, "iid", "pub", False)
    assert e.erlaubt and e.abgelaufen and gestern in e.grund
    # Abgelaufen und für eine andere Instanz: nein. ``_validate_v3`` meldet
    # dann nur den Ablauf — die Bindung prüft die Regel selbst.
    anders = lic.validate_license(
        kette.lizenz(lizenz_payload(instance_id="fremd", instance_pub="pub", module=["hosting"], expires=gestern)),
        "iid",
        "pub",
    )
    assert not betriebsart.erlaubnis_aus_lizenz(anders, "iid", "pub", False).erlaubt


def test_gesperrter_aussteller_nimmt_sie(kette):
    payload = lizenz_payload(instance_id="iid", instance_pub="pub", module=["hosting"])
    info = lic.validate_license(kette.lizenz(payload), "iid", "pub", {"lizenz-2027"})
    assert not betriebsart.erlaubnis_aus_lizenz(info, "iid", "pub", False).erlaubt


def test_alte_lizenzen_erlauben_kein_hosting():
    info = lic.LicenseInfo(valid=True, version=2, module=["hosting"], instance_id="iid", instance_pub="pub")
    assert not betriebsart.erlaubnis_aus_lizenz(info, "iid", "pub", False).erlaubt


def test_ohne_wunsch_kein_hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "selfhost")
    betriebsart.setzen(betriebsart.Erlaubnis(True, "erlaubt"))
    assert betriebsart.aktuell() == betriebsart.SELFHOST
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    assert betriebsart.aktuell() == betriebsart.HOSTING
    betriebsart.setzen(betriebsart.Erlaubnis(False, "nein"))
    assert betriebsart.aktuell() == betriebsart.SELFHOST


# ── Gegen die Datenbank ──────────────────────────────────────────────────


async def _aktualisieren() -> betriebsart.Erlaubnis:
    async with AsyncSessionLocal() as db:
        return await betriebsart.aktualisieren(db)


async def test_ohne_lizenz_selfhost(hosting_gewuenscht, monkeypatch):
    monkeypatch.setattr(settings, "license_key", "")
    async with AsyncSessionLocal() as db:
        monkeypatch.setattr("app.services.instance.get_saved_license_key", _leer)
        e = await betriebsart.aktualisieren(db)
    assert not e.erlaubt and not betriebsart.ist_hosting()


async def _leer(_db) -> str:
    return ""


async def test_gebundene_hosting_lizenz(kette, hosting_gewuenscht, monkeypatch):
    iid, pub = await _instanz()
    monkeypatch.setattr(
        settings, "license_key",
        kette.lizenz(lizenz_payload(instance_id=iid, instance_pub=pub, module=["hosting", "tracker"])),
    )
    assert (await _aktualisieren()).erlaubt
    assert betriebsart.ist_hosting()
    assert betriebsart.zustand()["hosting_erlaubt"] is True


async def test_lizenz_ohne_modul(kette, hosting_gewuenscht, monkeypatch):
    iid, pub = await _instanz()
    monkeypatch.setattr(
        settings, "license_key", kette.lizenz(lizenz_payload(instance_id=iid, instance_pub=pub, module=["tracker"]))
    )
    e = await _aktualisieren()
    assert not e.erlaubt and "Modul hosting" in e.grund
    assert betriebsart.aktuell() == betriebsart.SELFHOST


async def test_widerrufene_hosting_lizenz(kette, hosting_gewuenscht, monkeypatch):
    iid, pub = await _instanz()
    # Abgelaufen *und* widerrufen: lizenz_pruefen markiert den Widerruf nur bei
    # gültigen Schlüsseln, die Erlaubnis muss ihn trotzdem sehen.
    gestern = (date.today() - timedelta(days=1)).isoformat()
    schluessel = kette.lizenz(
        lizenz_payload(instance_id=iid, instance_pub=pub, module=["hosting"], expires=gestern)
    )
    monkeypatch.setattr(settings, "license_key", schluessel)
    assert (await _aktualisieren()).erlaubt
    async with AsyncSessionLocal() as db:
        await db.merge(SystemSetting(key=WIDERRUFEN_SCHLUESSEL, value=lizenz_kette.lizenz_sha256(schluessel)))
        await db.commit()
    try:
        e = await _aktualisieren()
        assert not e.erlaubt and "widerrufen" in e.grund
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key == WIDERRUFEN_SCHLUESSEL))
            await db.commit()


# ── Durch die App ────────────────────────────────────────────────────────


@pytest.fixture
async def superadmin():
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"hosting-{uuid.uuid4().hex[:8]}@example.invalid",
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


def _kopf(user: User) -> dict:
    claims = {
        "sub": str(user.id),
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        "typ": "access",
        "tv": user.token_version,
        "is_superadmin": True,
    }
    return {"Authorization": f"Bearer {_jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)}"}


async def _client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_ohne_erlaubnis_zeigt_das_portal_den_grund(hosting_gewuenscht, superadmin):
    betriebsart.setzen(betriebsart.Erlaubnis(False, "Die Lizenz enthält das Modul hosting nicht"))
    async with await _client() as c:
        f = (await c.get("/api/admin/funktionen", headers=_kopf(superadmin))).json()
        assert f["betriebsart"] == "selfhost"
        assert f["hosting_erlaubt"] is False and "Modul hosting" in f["hosting_hinweis"]
        # Die Wirkung: kein Pflegen der Rastplätze, kein Katalog für andere Instanzen.
        r = (await c.get("/api/admin/rastplaetze", headers=_kopf(superadmin))).json()
        assert r["pflege"] is False
        assert (await c.get("/api/leitstellen/katalog")).status_code == 404
        assert (await c.get("/api/status/capabilities")).json()["hosting"] is False


async def test_mit_erlaubnis_hosting(hosting_gewuenscht, superadmin):
    betriebsart.setzen(betriebsart.Erlaubnis(True))
    async with await _client() as c:
        f = (await c.get("/api/admin/funktionen", headers=_kopf(superadmin))).json()
        assert f["betriebsart"] == "hosting" and f["hosting_erlaubt"] is True and f["hosting_hinweis"] is None
        r = (await c.get("/api/admin/rastplaetze", headers=_kopf(superadmin))).json()
        assert r["pflege"] is True
        assert (await c.get("/api/status/capabilities")).json()["hosting"] is True
