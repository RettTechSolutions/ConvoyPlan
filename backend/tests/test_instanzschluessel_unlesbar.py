"""Ein unlesbarer Instanzschlüssel kostet keine Lizenz.

Anlass (2026-12-10): Der Restart-Helper des Updaters bis 2026.12.10 erzeugte das
Backend ohne ``--no-deps`` neu, nur mit der Umgebung des Updaters — ohne die
``.env``, also ohne ``MFA_ENCRYPTION_KEY``. Das Backend konnte seinen
Instanzschlüssel nicht lesen, erzeugte einen neuen und überschrieb den alten; die
an ihn gebundene Lizenz v3 (Hosting) war verloren, auch nachdem die ``.env`` wieder
passte.

Hier mit echter Kette (Attrappe des Lizenzservers, Ed25519) und echter Datenbank,
„falsche .env" ist ein anderer ``MFA_ENCRYPTION_KEY``:

- Mit falschem Geheimnis: Der gespeicherte Wert bleibt **bytegleich**, es entsteht
  kein neuer Schlüssel und kein Hinweis darauf. Die Lizenz v3 gilt nicht (sie lässt
  sich nicht prüfen), mit dem Fehler „Instanzschlüssel nicht lesbar"; Hosting fällt
  weg; es wird nicht gemeldet und keine Nummer verbraucht; Portal und signierende
  Routen sagen es klar (kein 500), mit Hinweis auf die ``.env``.
- Eine ausgestellte Lizenz, die währenddessen abgeholt würde, wird nicht als
  „gilt hier nicht" verworfen, sondern bleibt abzuholen.
- Mit dem richtigen Geheimnis gilt **dieselbe** Lizenz wieder, ohne Neuausstellung,
  mit demselben Fingerabdruck.
"""
import uuid
from datetime import datetime, timedelta, timezone

import jwt as _jwt
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.middleware import license_guard
from app.models.audit_log import AuditLog
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import betriebsart, instanz_identitaet, lizenz_kette
from app.services import lizenz_aktivierung as la
from app.services import lizenz_aktivierung_lauf as aktivierung
from app.services import lizenz_meldung_lauf as meldung
from app.services.instance import aktuelle_lizenz, get_or_create_instance_id, lizenz_pruefen, save_license_key
from tests.lizenzserver_attrappe import Kette, Server, lizenz_payload

FLUECHTIG = (
    "license.key",
    meldung.ZUSTAND_SCHLUESSEL,
    aktivierung.ZUSTAND_SCHLUESSEL,
    instanz_identitaet.NEU_ERZEUGT,
)


async def _wert(key: str) -> str | None:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(SystemSetting.value).where(SystemSetting.key == key))).scalar_one_or_none()


@pytest.fixture(autouse=True)
async def aufraeumen():
    async def _weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(FLUECHTIG)))
            await db.commit()

    cache = (license_guard._license_valid, license_guard._license_checked_at)
    erlaubnis = betriebsart._erlaubnis
    await _weg()
    yield
    await _weg()
    license_guard._license_valid, license_guard._license_checked_at = cache
    betriebsart.setzen(erlaubnis)
    instanz_identitaet._gewarnt = False
    await engine.dispose()


@pytest.fixture
def kette(monkeypatch) -> Kette:
    k = Kette()
    monkeypatch.setattr(lizenz_kette, "WURZELN", k.wurzeln)
    return k


@pytest.fixture
def server(kette, monkeypatch) -> Server:
    s = Server(kette, codes={"ABCDEFGHJKMNPQRS"})
    monkeypatch.setattr(meldung, "_client", s.client)
    monkeypatch.setattr(aktivierung, "_client", s.client)
    monkeypatch.setattr(settings, "lizenzserver_url", "https://lizenz.test")
    monkeypatch.setattr(settings, "license_key", "")
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    return s


class Geheimnis:
    """Die .env des Backends: richtig oder falsch."""

    def __init__(self, monkeypatch):
        self._mp = monkeypatch
        self.richtig = settings.mfa_encryption_key
        self.falsch = Fernet.generate_key().decode()

    def falsche_env(self):
        self._mp.setattr(settings, "mfa_encryption_key", self.falsch)

    def richtige_env(self):
        self._mp.setattr(settings, "mfa_encryption_key", self.richtig)


@pytest.fixture
def env(monkeypatch) -> Geheimnis:
    g = Geheimnis(monkeypatch)
    yield g
    g.richtige_env()


@pytest.fixture
async def superadmin():
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"unlesbar-{uuid.uuid4().hex[:8]}@example.invalid",
            hashed_password="x",
            is_active=True,
            is_superadmin=True,
        )
        db.add(u)
        await db.commit()
    yield u
    async with AsyncSessionLocal() as db:
        await db.execute(delete(AuditLog).where(AuditLog.actor_id == u.id))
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


async def _app_client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _gebundene_hosting_lizenz(kette: Kette) -> tuple[str, str]:
    """Lizenz v3 mit Modul hosting, an genau diese Instanz gebunden, gespeichert."""
    async with AsyncSessionLocal() as db:
        iid = await get_or_create_instance_id(db)
        pub = (await instanz_identitaet.laden(db)).pub
        await db.commit()
    lizenz = kette.lizenz(lizenz_payload(instance_id=iid, instance_pub=pub, module=["hosting"]))
    async with AsyncSessionLocal() as db:
        await save_license_key(db, lizenz)
        await db.commit()
    license_guard.reset_license_cache()
    return lizenz, pub


async def test_falsche_env_ueberschreibt_nichts_und_richtige_bringt_dieselbe_lizenz_zurueck(
    kette, server, env, superadmin
):
    lizenz, pub = await _gebundene_hosting_lizenz(kette)
    gespeichert = await _wert(instanz_identitaet.SCHLUESSEL)
    async with AsyncSessionLocal() as db:
        assert (await aktuelle_lizenz(db)).valid
        assert (await betriebsart.aktualisieren(db)).erlaubt

    # ── Backend startet mit falscher .env ────────────────────────────────
    env.falsche_env()
    license_guard.reset_license_cache()
    async with AsyncSessionLocal() as db:
        info = await lizenz_pruefen(db, lizenz)
        assert not info.valid
        assert info.error == "Instanzschlüssel nicht lesbar"
        assert info.version == 3
        e = await betriebsart.aktualisieren(db)
        assert not e.erlaubt and e.grund == "Instanzschlüssel nicht lesbar"

        seq_vorher = (await meldung.zustand(db)).get("seq", 0)
        ergebnis = await meldung.melden(db)
        assert not ergebnis.ok and ergebnis.fehler == "Instanzschlüssel nicht lesbar"
        assert (await meldung.zustand(db)).get("seq", 0) == seq_vorher
        assert await meldung.vorschau(db) is None
    assert server.meldungen == []

    async with await _app_client() as c:
        r = await c.get("/api/license/status", headers=_kopf(superadmin))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["valid"] is False
        assert body["error"] == "Instanzschlüssel nicht lesbar"
        assert body["instanzschluessel_nicht_lesbar"]["lizenz_betroffen"] is True
        assert ".env" in body["instanzschluessel_nicht_lesbar"]["hinweis"]
        assert body["instanzschluessel_neu"] is None

        r = await c.get("/api/license/meldung", headers=_kopf(superadmin))
        assert r.status_code == 200 and r.json()["vorschau"] is None

        # Signieren geht nicht: klare Absage statt 500.
        r = await c.get("/api/license/meldedatei", headers=_kopf(superadmin))
        assert r.status_code == 409 and "Instanzschlüssel nicht lesbar" in r.json()["detail"]
        r = await c.post(
            "/api/license/aktivierung", json={"code": "ABCD-EFGH-JKMN-PQRS"}, headers=_kopf(superadmin)
        )
        assert r.status_code == 409 and ".env" in r.json()["detail"]
        assert server.aktivierungen == []
        # Dieselbe Lizenz noch einmal einspielen hilft nicht und schadet nicht.
        r = await c.post("/api/license/activate", json={"license_key": lizenz}, headers=_kopf(superadmin))
        assert r.status_code == 422 and r.json()["detail"] == "Instanzschlüssel nicht lesbar"

    # Nichts überschrieben, nichts neu erzeugt.
    assert await _wert(instanz_identitaet.SCHLUESSEL) == gespeichert
    assert await _wert(instanz_identitaet.NEU_ERZEUGT) is None
    assert await _wert("license.key") == lizenz

    # ── Backend mit richtiger .env neu gestartet ─────────────────────────
    env.richtige_env()
    license_guard.reset_license_cache()
    async with AsyncSessionLocal() as db:
        assert (await instanz_identitaet.laden(db)).pub == pub
        info = await aktuelle_lizenz(db)
        assert info.valid and info.instance_pub == pub
        assert (await betriebsart.aktualisieren(db)).erlaubt
        assert (await meldung.melden(db)).ok
    assert server.meldungen[-1]["instance_pub"] == pub
    assert await _wert(instanz_identitaet.SCHLUESSEL) == gespeichert


async def test_ausgestellte_lizenz_wartet_auf_den_lesbaren_schluessel(kette, server, env):
    # Code eingelöst, Lizenz noch nicht ausgestellt.
    server.ausstellen = False
    async with AsyncSessionLocal() as db:
        stand = await aktivierung.aktivieren(db, "ABCD-EFGH-JKMN-PQRS", "")
    assert stand["zustand"] == la.ANGEFRAGT

    # Ausgestellt, während dem Backend die .env fehlt: nicht verwerfen.
    server.ausstellen = True
    env.falsche_env()
    async with AsyncSessionLocal() as db:
        stand = await aktivierung.abholen(db, erzwingen=True)
    assert stand["zustand"] == la.ANGEFRAGT
    assert "Instanzschlüssel nicht lesbar" in stand["letzter_fehler"]
    assert await _wert("license.key") is None

    env.richtige_env()
    async with AsyncSessionLocal() as db:
        stand = await aktivierung.abholen(db, erzwingen=True)
    assert stand["zustand"] == la.AKTIVIERT
    async with AsyncSessionLocal() as db:
        assert (await aktuelle_lizenz(db)).valid
