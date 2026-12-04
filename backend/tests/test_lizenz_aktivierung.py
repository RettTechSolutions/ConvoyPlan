"""Aktivieren beim Lizenzserver: per Code online oder per Datei.

Die Zusagen:

- Ein vertippter Code (falsche Länge, 0 statt O) fällt auf, bevor er hinausgeht.
- Die Anfrage ist mit dem Instanzschlüssel signiert, so wie der Lizenzserver prüft.
- Der Code wird nicht gespeichert, nur seine letzten vier Zeichen.
- Die Lizenz kommt von selbst nach, und gespeichert wird sie nur, wenn sie hier
  gilt (``lizenz_pruefen``) — eine fremde, unsignierte oder falsche Antwort ändert
  nichts.
- Ohne Netz geht dieselbe Anfrage als Datei, signiert, ohne Pflicht zum Code.
- Nur Superadmins.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import jwt as _jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.middleware import license_guard
from app.models.audit_log import AuditLog
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import instanz_identitaet, lizenz_kette
from app.services import lizenz_aktivierung as la
from app.services import lizenz_meldung_lauf as meldung_lauf
from app.services import lizenz_aktivierung_lauf as lauf
from app.services.instance import aktuelle_lizenz, get_or_create_instance_id
from tests.lizenzserver_attrappe import Kette, Server, b64_lesen

CODE = "ABCD-EFGH-JKMN-PQRS"
CODE_ROH = "ABCDEFGHJKMNPQRS"


# ── Regeln ohne Datenbank ────────────────────────────────────────────────


def test_code_wird_wie_beim_server_normalisiert():
    assert la.code_pruefen(" abcd-efgh jkmn\tpqrs ") == CODE_ROH
    assert la.code_ende(CODE_ROH) == "PQRS"


def test_vertippter_code_faellt_vorher_auf():
    with pytest.raises(la.AktivierungFehler, match="16 Zeichen"):
        la.code_pruefen("ABCD-EFGH-JKMN")
    with pytest.raises(la.AktivierungFehler, match="0"):
        la.code_pruefen("ABCD-EFGH-JKMN-PQR0")


def test_koerper_ohne_leere_felder():
    k = la.koerper(instance_id="i", instance_pub="p", zeit="z", betreiber="  FF   Muster  ")
    assert k == {"instance_id": "i", "instance_pub": "p", "zeit": "z", "betreiber": "FF Muster"}
    lang = la.koerper(instance_id="i", instance_pub="p", zeit="z", betreiber="x" * 500)
    assert len(lang["betreiber"]) == la.BETREIBER_MAX


def test_absagen_sind_unterscheidbar():
    assert la.fehler_aus_status(404).text != la.fehler_aus_status(409).text
    assert la.fehler_aus_status(409).status == 409
    assert la.fehler_aus_status(500).status == 502


# ── Mit Datenbank und gestelltem Lizenzserver ────────────────────────────

SCHLUESSEL = (lauf.ZUSTAND_SCHLUESSEL, "license.key", "lizenz.gesperrte_aussteller", "lizenz.widerrufen_sha256")


@pytest.fixture(autouse=True)
async def aufraeumen():
    async def _weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(SCHLUESSEL)))
            await db.commit()

    cache = (license_guard._license_valid, license_guard._license_checked_at)
    await _weg()
    yield
    await _weg()
    license_guard._license_valid, license_guard._license_checked_at = cache
    await engine.dispose()


@pytest.fixture
def kette(monkeypatch) -> Kette:
    k = Kette()
    monkeypatch.setattr(lizenz_kette, "WURZELN", k.wurzeln)
    return k


@pytest.fixture
def server(kette, monkeypatch) -> Server:
    s = Server(kette, codes={CODE_ROH})
    monkeypatch.setattr(lauf, "_client", s.client)
    monkeypatch.setattr(settings, "lizenzserver_url", "https://lizenz.test")
    monkeypatch.setattr(settings, "license_key", "")
    return s


@pytest.fixture
async def superadmin():
    async with AsyncSessionLocal() as db:
        u = User(
            email=f"aktivierung-{uuid.uuid4().hex[:8]}@example.invalid",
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


async def _wert(key: str) -> str | None:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(SystemSetting.value).where(SystemSetting.key == key))).scalar_one_or_none()


async def _gueltig() -> bool:
    async with AsyncSessionLocal() as db:
        return (await aktuelle_lizenz(db)).valid


async def _aktivieren(user: User, code: str = CODE, betreiber: str = "FF Musterstadt") -> httpx.Response:
    async with await _app_client() as client:
        return await client.post(
            "/api/license/aktivierung", json={"code": code, "betreiber": betreiber}, headers=_kopf(user)
        )


async def test_online_aktivieren_bis_zur_gueltigen_lizenz(server, superadmin):
    r = await _aktivieren(superadmin)
    assert r.status_code == 200, r.text
    daten = r.json()
    assert daten["zustand"] == la.AKTIVIERT
    assert daten["code_ende"] == "PQRS"
    assert await _gueltig()
    # Der Lizenzserver soll den neuen Stand gleich sehen, nicht erst nach 24 h.
    assert meldung_lauf.angestossen()
    meldung_lauf._angestossen = False

    anfrage = server.aktivierungen[0]
    async with AsyncSessionLocal() as db:
        assert anfrage["instance_id"] == await get_or_create_instance_id(db)
        assert anfrage["instance_pub"] == (await instanz_identitaet.laden(db)).pub
    assert anfrage["code"] == CODE_ROH
    assert anfrage["betreiber"] == "FF Musterstadt"

    # Der Code steht nirgends, nur seine letzten vier Zeichen.
    gespeichert = await _wert(lauf.ZUSTAND_SCHLUESSEL)
    assert CODE_ROH not in gespeichert and "PQRS" in gespeichert
    async with AsyncSessionLocal() as db:
        aktionen = (
            await db.execute(select(AuditLog.action).where(AuditLog.actor_id == superadmin.id))
        ).scalars().all()
    assert set(aktionen) >= {"license.activation_requested", "license.activated"}


async def test_lizenz_kommt_spaeter_und_wird_im_hintergrund_abgeholt(server, superadmin):
    server.ausstellen = False
    r = await _aktivieren(superadmin)
    assert r.json()["zustand"] == la.ANGEFRAGT and r.json()["offen"] is True
    assert not await _gueltig()

    # Der Blick ins Portal fragt nach, aber nicht öfter als alle paar Sekunden.
    async with await _app_client() as client:
        vorher = server.abholungen
        await client.get("/api/license/aktivierung", headers=_kopf(superadmin))
        assert server.abholungen == vorher

    server.ausstellen = True
    async with AsyncSessionLocal() as db:
        stand = await lauf.abholen(db, erzwingen=True)
    assert stand["zustand"] == la.AKTIVIERT
    assert await _gueltig()
    async with AsyncSessionLocal() as db:
        assert not lauf.offen(await lauf.zustand(db))


async def test_unbekannter_und_fremder_code(server, superadmin):
    r = await _aktivieren(superadmin, code="ZZZZ-ZZZZ-ZZZZ-ZZZZ")
    assert r.status_code == 404
    assert "kennt diesen Code nicht" in r.json()["detail"]

    # Schon von einer anderen Instanz eingelöst.
    server.anfragen[f"anfrage-{CODE_ROH.lower()}"] = {
        "instance_id": "fremd",
        "instance_pub": "fremd",
        "zustand": "angefragt",
        "lizenz": None,
    }
    r = await _aktivieren(superadmin)
    assert r.status_code == 409
    assert await _wert(lauf.ZUSTAND_SCHLUESSEL) is None


async def test_vertippter_code_geht_nicht_hinaus(server, superadmin):
    r = await _aktivieren(superadmin, code="ABCD-EFGH-JKMN-PQR0")
    assert r.status_code == 422
    assert server.aktivierungen == []


async def test_offline(server, superadmin):
    server.fehler = httpx.ConnectError("offline")
    r = await _aktivieren(superadmin)
    assert r.status_code == 502
    assert "Aktivierungsdatei" in r.json()["detail"]


async def test_ohne_lizenzserver(server, superadmin, monkeypatch):
    monkeypatch.setattr(settings, "lizenzserver_url", "")
    r = await _aktivieren(superadmin)
    assert r.status_code == 409


@pytest.mark.parametrize("fall", ["unsigniert", "fremde_kette"])
async def test_unbrauchbare_antwort_aendert_nichts(server, superadmin, fall, monkeypatch):
    if fall == "unsigniert":
        server.signieren = False
    else:
        monkeypatch.setattr(lizenz_kette, "WURZELN", Kette().wurzeln)
    r = await _aktivieren(superadmin)
    assert r.status_code == 502
    assert await _wert("license.key") is None


async def test_antwort_zu_einer_anderen_anfrage(server, superadmin):
    server.fremde_anfrage = True
    r = await _aktivieren(superadmin)
    assert r.json()["zustand"] == la.ANGEFRAGT
    assert "anderen Anfrage" in r.json()["letzter_fehler"]
    assert await _wert("license.key") is None


async def test_lizenz_fuer_eine_andere_instanz_wird_nicht_gespeichert(server, superadmin):
    server.lizenz_felder = {"instance_pub": "fremd"}
    r = await _aktivieren(superadmin)
    assert r.json()["zustand"] == la.UNGUELTIG
    assert "gilt hier nicht" in r.json()["letzter_fehler"]
    assert await _wert("license.key") is None


async def test_ohne_wurzeln_kommt_keine_gueltige_lizenz(server, superadmin, monkeypatch):
    """Vor Phase 0: Der Ablauf geht durch, aber eine v3 gilt nicht — das Portal sagt es."""
    monkeypatch.setattr(lizenz_kette, "WURZELN", {})
    r = await _aktivieren(superadmin)
    assert r.status_code == 200
    assert r.json()["zustand"] == la.UNGUELTIG
    assert await _wert("license.key") is None


async def test_zurueckgezogen(server, superadmin):
    server.ausstellen = False
    await _aktivieren(superadmin)
    server.anfragen[f"anfrage-{CODE_ROH.lower()}"]["zustand"] = "zurueckgezogen"
    async with AsyncSessionLocal() as db:
        stand = await lauf.abholen(db, erzwingen=True)
    assert stand["zustand"] == la.ZURUECKGEZOGEN
    assert not lauf.offen(stand)


async def test_alte_anfrage_wird_nicht_mehr_abgeholt():
    alt = (datetime.now(timezone.utc) - timedelta(days=lauf.OFFEN_TAGE + 1)).isoformat()
    assert not lauf.offen({"anfrage": "x" * 32, "zustand": la.ANGEFRAGT, "angefragt": alt})
    frisch = datetime.now(timezone.utc).isoformat()
    assert lauf.offen({"anfrage": "x" * 32, "zustand": la.ANGEFRAGT, "angefragt": frisch})


async def test_aktivierungsdatei_ist_signiert(server, superadmin):
    async with await _app_client() as client:
        r = await client.post(
            "/api/license/aktivierungsdatei", json={"code": CODE, "betreiber": "FF Insel"}, headers=_kopf(superadmin)
        )
        ohne = await client.post("/api/license/aktivierungsdatei", json={}, headers=_kopf(superadmin))
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"]
    datei = r.json()
    assert datei["v"] == 1 and datei["art"] == "convoyplan-aktivierung"
    koerper = json.loads(datei["koerper"])
    Ed25519PublicKey.from_public_bytes(b64_lesen(koerper["instance_pub"])).verify(
        b64_lesen(datei["signatur"]), datei["zeit"].encode() + b"\n" + datei["koerper"].encode()
    )
    assert koerper["code"] == CODE_ROH and koerper["betreiber"] == "FF Insel"
    # Ohne Code geht es auch — dann stellt der Hersteller von Hand aus.
    assert ohne.status_code == 200 and "code" not in json.loads(ohne.json()["koerper"])
    # Offline-Weg: Kein Netzverkehr.
    assert server.aktivierungen == []


async def test_lizenz_aus_der_datei_einspielen(kette, superadmin, monkeypatch):
    """Was als Datei zurückkommt, geht durch den bekannten Weg (``/activate``)."""
    monkeypatch.setattr(settings, "license_key", "")
    async with AsyncSessionLocal() as db:
        iid = await get_or_create_instance_id(db)
        pub = (await instanz_identitaet.laden(db)).pub
    from tests.lizenzserver_attrappe import lizenz_payload

    lizenz = kette.lizenz(lizenz_payload(instance_id=iid, instance_pub=pub))
    async with await _app_client() as client:
        r = await client.post("/api/license/activate", json={"license_key": lizenz + "\n"}, headers=_kopf(superadmin))
    assert r.status_code == 200, r.text
    assert r.json()["license_version"] == 3


async def test_nur_fuer_superadmins(server):
    async with await _app_client() as client:
        for methode, pfad in (
            ("get", "/api/license/aktivierung"),
            ("post", "/api/license/aktivierung"),
            ("delete", "/api/license/aktivierung"),
            ("post", "/api/license/aktivierungsdatei"),
        ):
            r = await client.request(methode.upper(), pfad, json={"code": CODE})
            assert r.status_code in (401, 403), pfad
