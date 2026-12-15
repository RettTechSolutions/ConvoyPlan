"""Die Instanz meldet sich beim Lizenzserver — und nur mit dem, was sie zusagt.

Die Zusagen:

- In der Meldung stehen Fassung, Lizenz (nur SHA-256 und ID) und je
  Organisation Name und Zahlen. **Keine** Personen, keine Konvoi- oder
  Fahrzeugnamen, keine Demo-Organisation mit Namen.
- Signiert mit dem Instanzschlüssel, so wie der Lizenzserver prüft.
- Jede Meldung trägt eine neue, größere Nummer — gespeichert vor dem Senden.
- Offline, abgelehnt oder unsigniert: Die Instanz läuft unverändert weiter.
- Wirkung hat nur eine geprüfte Antwort: Widerruf (und dessen Aufhebung),
  gesperrte Aussteller, Hinweise, neue Lizenz.
- Ohne Lizenz lässt sich die Meldung abschalten, mit Lizenz nicht (E9).
- Das Portal zeigt die Nutzlast, die wirklich hinausging.
"""
import json
import random
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import jwt as _jwt
import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.middleware import license_guard
from app.models.convoy import Convoy
from app.models.organization import Organization, UserOrganization
from app.models.settings import SystemSetting
from app.models.user import User
from app.models.vehicle import Vehicle
from app.services import instanz_identitaet, lizenz_kette
from app.services import lizenz_meldung as lm
from app.services import lizenz_meldung_lauf as lauf
from app.services.instance import aktuelle_lizenz, get_or_create_instance_id
from tests.lizenzserver_attrappe import Kette, Server, b64_lesen, lizenz_payload

HEUTE = date.today()


# ── Regeln ohne Datenbank ────────────────────────────────────────────────


def _stand(**felder) -> lm.Stand:
    return lm.Stand(instance_id="iid", instance_pub="pub", **felder)


def test_demo_organisationen_nur_als_zahl():
    orgs = (
        lm.OrgZahlen(id="b", name="FF Musterstadt", demo=False, fahrzeuge=3, planer=1, module=("tracker",)),
        lm.OrgZahlen(id="a", name="Max Mustermanns Demo", demo=True, fahrzeuge=9),
    )
    koerper = lm.nutzlast(_stand(organisationen=orgs), seq=1, zeit="z")
    assert [o["name"] for o in koerper["organisationen"]] == ["FF Musterstadt"]
    assert "Mustermann" not in json.dumps(koerper)
    assert koerper["summen"]["organisationen"] == 1
    assert koerper["summen"]["demo_organisationen"] == 1
    assert koerper["summen"]["fahrzeuge"] == 3
    assert koerper["organisationen"][0]["module"] == ["tracker"]


def test_ohne_lizenz_kein_hash_und_leere_felder_fallen_weg():
    koerper = lm.nutzlast(_stand(), seq=1, zeit="z")
    assert "lizenz_sha256" not in koerper
    assert "region" not in koerper
    mit = lm.nutzlast(_stand(lizenz_schluessel=" abc \n"), seq=1, zeit="z")
    assert mit["lizenz_sha256"] == lizenz_kette.lizenz_sha256("abc")


def test_abstand_wird_eingefasst():
    def wirkung(s):
        antwort = lm.Antwort(daten={"ok": True, "naechste_meldung_s": s}, geprueft=False)
        return lm.auswerten(antwort, frozenset()).abstand_s

    assert wirkung(1) == lm.ABSTAND_GRENZEN_S[0]
    assert wirkung(10**9) == lm.ABSTAND_GRENZEN_S[1]
    assert wirkung("Unsinn") == lm.STANDARD_ABSTAND_S
    assert wirkung(7200) == 7200


def test_rueckzug_und_zufall():
    assert [lm.rueckzug_s(n) for n in (1, 2, 3, 9)] == [3600, 6 * 3600, 24 * 3600, 24 * 3600]
    rng = random.Random(1)
    for _ in range(50):
        assert 1000 <= lm.mit_zufall(1000, rng) <= 1100


def test_ungepruefte_antwort_bewirkt_nichts():
    antwort = lm.Antwort(
        daten={"ok": True, "widerrufen": True, "gesperrte_aussteller": ["x"], "hinweise": [{"text": "t"}]},
        geprueft=False,
    )
    w = lm.auswerten(antwort, frozenset({"alt"}))
    assert w.widerrufen is None
    assert w.gesperrte_aussteller == frozenset({"alt"})
    assert w.hinweise == []


def test_sperrliste_wird_nur_laenger():
    antwort = lm.Antwort(daten={"ok": True, "gesperrte_aussteller": ["neu"]}, geprueft=True)
    assert lm.auswerten(antwort, frozenset({"alt"})).gesperrte_aussteller == {"alt", "neu"}


# ── Mit Datenbank und gestelltem Lizenzserver ────────────────────────────

MELDE_SCHLUESSEL = (
    lauf.ZUSTAND_SCHLUESSEL,
    "lizenz.gesperrte_aussteller",
    "lizenz.widerrufen_sha256",
    "license.key",
)


@pytest.fixture(autouse=True)
async def aufraeumen():
    async def _weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(SystemSetting).where(SystemSetting.key.in_(MELDE_SCHLUESSEL)))
            await db.commit()

    # Eine Antwort mit Wirkung leert den Cache des Lizenzwächters; die übrigen
    # Tests leben vom vorbelegten (conftest.py). Danach wieder herstellen.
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
    s = Server(kette)
    monkeypatch.setattr(lauf, "_client", s.client)
    monkeypatch.setattr(settings, "lizenzserver_url", "https://lizenz.test")
    monkeypatch.setattr(settings, "license_key", "")
    return s


@pytest.fixture
async def organisation():
    """Eine Organisation mit Mitgliedern, Fahrzeug und Konvoi — Namen, die nie
    in einer Meldung stehen dürfen."""
    marker = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        admin = User(
            email=f"meldung-{marker}@geheim.invalid",
            first_name="Erika",
            last_name=f"Geheimname{marker}",
            hashed_password="x",
            is_active=True,
            is_superadmin=True,
        )
        planer = User(email=f"planer-{marker}@geheim.invalid", hashed_password="x", is_active=True)
        db.add_all([admin, planer])
        await db.flush()
        org = Organization(name=f"FF Meldetest {marker}", slug=f"meldetest-{marker}", owner_id=admin.id)
        db.add(org)
        await db.flush()
        db.add_all(
            [
                UserOrganization(user_id=admin.id, organization_id=org.id, role="admin"),
                UserOrganization(user_id=planer.id, organization_id=org.id, role="beobachter"),
                Vehicle(name=f"HLF Geheim {marker}", org_id=org.id, owner_id=admin.id),
                Convoy(name=f"Verlegung nach Geheimort {marker}", organization_id=org.id, owner_id=admin.id),
            ]
        )
        await db.commit()
        ids = (org.id, admin.id, planer.id)
    yield {"org_id": ids[0], "admin": admin, "marker": marker}
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Convoy).where(Convoy.organization_id == ids[0]))
        await db.execute(delete(Vehicle).where(Vehicle.org_id == ids[0]))
        await db.execute(delete(UserOrganization).where(UserOrganization.organization_id == ids[0]))
        await db.execute(delete(Organization).where(Organization.id == ids[0]))
        await db.execute(delete(User).where(User.id.in_(ids[1:])))
        await db.commit()


async def _melden() -> lauf.Ergebnis:
    ergebnis = await lauf.melden_gesperrt()
    assert ergebnis is not None
    return ergebnis


async def _zustand() -> dict:
    async with AsyncSessionLocal() as db:
        return await lauf.zustand(db)


async def _wert(key: str) -> str | None:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(SystemSetting.value).where(SystemSetting.key == key))).scalar_one_or_none()


async def test_meldung_enthaelt_zahlen_und_keine_personen(server, organisation):
    ergebnis = await _melden()
    assert ergebnis.ok, ergebnis.fehler

    roh = server.roh[0].decode()
    meldung = server.meldungen[0]
    eintrag = next(o for o in meldung["organisationen"] if o["id"] == str(organisation["org_id"]))
    assert eintrag["name"] == f"FF Meldetest {organisation['marker']}"
    assert eintrag["fahrzeuge"] == 1
    assert eintrag["planer"] == 1
    assert eintrag["mitglieder"] == 2
    assert eintrag["konvois_30_tage"] == 1

    for verboten in ("geheim.invalid", "Geheimname", "Erika", "HLF Geheim", "Geheimort"):
        assert verboten not in roh, verboten
    assert meldung["demo_modus"] is True
    assert "lizenz_sha256" not in meldung
    async with AsyncSessionLocal() as db:
        assert meldung["instance_id"] == await get_or_create_instance_id(db)
        assert meldung["instance_pub"] == (await instanz_identitaet.laden(db)).pub


async def test_nummer_steigt_und_steht_vor_dem_senden_fest(server):
    await _melden()
    server.fehler = httpx.ConnectError("offline")
    await _melden()
    server.fehler = None
    await _melden()
    # Die zweite ging nie an, ihre Nummer ist trotzdem verbraucht.
    assert [m["seq"] for m in server.meldungen] == [1, 3]
    assert (await _zustand())["seq"] == 3


async def test_offline_ist_kein_ausfall(server):
    server.fehler = httpx.ConnectError("offline")
    ergebnis = await _melden()
    assert not ergebnis.ok
    assert ergebnis.abstand_s == 3600
    z = await _zustand()
    assert "nicht erreichbar" in z["letzter_fehler"]
    assert z["fehler_in_folge"] == 1
    # Die Nutzlast des Versuchs steht trotzdem da — sie wäre hinausgegangen.
    assert z["letzte_nutzlast"]["seq"] == 1

    ergebnis = await _melden()
    assert ergebnis.abstand_s == 6 * 3600


@pytest.mark.parametrize("fall", ["status", "unsigniert", "falsche_seq", "fremde_kette"])
async def test_unbrauchbare_antwort_gilt_als_fehler(server, fall, monkeypatch):
    server.antworten = {"widerrufen": True}
    if fall == "status":
        server.status = 401
    elif fall == "unsigniert":
        server.signieren = False
    elif fall == "falsche_seq":
        server.falsche_seq = True
    else:
        monkeypatch.setattr(lizenz_kette, "WURZELN", Kette().wurzeln)
    ergebnis = await _melden()
    assert not ergebnis.ok
    assert await _wert("lizenz.widerrufen_sha256") is None


async def test_ohne_eingebaute_wurzeln_angenommen_aber_ohne_wirkung(server, monkeypatch):
    monkeypatch.setattr(lizenz_kette, "WURZELN", {})
    server.antworten = {"widerrufen": True, "hinweise": [{"id": "h", "stufe": "info", "text": "Hallo"}]}
    monkeypatch.setattr(settings, "license_key", "irgendein.schluessel")
    ergebnis = await _melden()
    assert ergebnis.ok
    z = await _zustand()
    assert z["geprueft"] is False
    assert "hinweise" not in z
    assert await _wert("lizenz.widerrufen_sha256") is None


async def _lizenz_speichern(schluessel: str) -> None:
    async with AsyncSessionLocal() as db:
        db.add(SystemSetting(key="license.key", value=schluessel))
        await db.commit()


async def _gueltig() -> bool:
    async with AsyncSessionLocal() as db:
        return (await aktuelle_lizenz(db)).valid


async def test_widerruf_und_aufhebung(server, kette):
    await _lizenz_speichern(kette.lizenz(lizenz_payload()))
    assert await _gueltig()

    server.antworten = {"widerrufen": True}
    assert (await _melden()).ok
    assert not await _gueltig()
    async with AsyncSessionLocal() as db:
        assert (await aktuelle_lizenz(db)).error == "License revoked"
    assert server.meldungen[-1]["demo_modus"] is False  # gemeldet wurde noch mit Lizenz

    server.antworten = {"widerrufen": False}
    assert (await _melden()).ok
    assert server.meldungen[-1]["demo_modus"] is True
    assert await _gueltig()


async def test_widerruf_trifft_nur_den_gemeldeten_schluessel(server, kette):
    await _lizenz_speichern(kette.lizenz(lizenz_payload()))
    server.antworten = {"widerrufen": True}
    await _melden()
    # Eine neue Lizenz (andere Bytes, anderer SHA-256) gilt sofort.
    async with AsyncSessionLocal() as db:
        zeile = await db.get(SystemSetting, "license.key")
        zeile.value = kette.lizenz(lizenz_payload(id="neu"))
        await db.commit()
    assert await _gueltig()


async def test_gesperrter_aussteller_wirkt_dauerhaft(server, kette):
    await _lizenz_speichern(kette.lizenz(lizenz_payload()))
    server.antworten = {"gesperrte_aussteller": ["lizenz-2027"]}
    await _melden()
    assert json.loads(await _wert("lizenz.gesperrte_aussteller")) == ["lizenz-2027"]
    assert not await _gueltig()
    # Eine spätere Antwort ohne den Eintrag hebt die Sperre nicht auf.
    server.antworten = {}
    await _melden()
    assert not await _gueltig()


async def test_neue_lizenz_aus_der_antwort(server, kette):
    async with AsyncSessionLocal() as db:
        pub = (await instanz_identitaet.laden(db)).pub
        iid = await get_or_create_instance_id(db)
    neu = kette.lizenz(lizenz_payload(instance_id=iid, instance_pub=pub))
    fremd = kette.lizenz(lizenz_payload(instance_pub="fremd"))

    server.antworten = {"lizenz_neu": fremd}
    await _melden()
    assert await _wert("license.key") is None

    server.antworten = {"lizenz_neu": neu}
    await _melden()
    assert await _wert("license.key") == neu
    assert await _gueltig()


async def test_hinweise_werden_gemerkt(server):
    server.antworten = {"hinweise": [{"id": "h1", "stufe": "warnung", "text": "Bitte aktualisieren"}, {"x": 1}]}
    await _melden()
    assert (await _zustand())["hinweise"] == [{"id": "h1", "stufe": "warnung", "text": "Bitte aktualisieren"}]


async def test_abschalten_nur_ohne_lizenz(server, kette, monkeypatch):
    monkeypatch.setattr(settings, "lizenz_meldung", False)
    async with AsyncSessionLocal() as db:
        assert not await lauf.aktiv(db)
    ergebnis = await lauf.melden_gesperrt()
    assert ergebnis is not None and not ergebnis.ok
    assert server.meldungen == []

    await _lizenz_speichern(kette.lizenz(lizenz_payload()))
    async with AsyncSessionLocal() as db:
        assert await lauf.aktiv(db)


async def test_ohne_adresse_nie(monkeypatch):
    monkeypatch.setattr(settings, "lizenzserver_url", "")
    async with AsyncSessionLocal() as db:
        assert not await lauf.aktiv(db)


async def test_instanzschluessel_bleibt_und_ist_verschluesselt():
    async with AsyncSessionLocal() as db:
        erst = (await instanz_identitaet.laden(db)).pub
    async with AsyncSessionLocal() as db:
        assert (await instanz_identitaet.laden(db)).pub == erst
    gespeichert = await _wert(instanz_identitaet.SCHLUESSEL)
    assert "PRIVATE KEY" not in gespeichert


async def test_unlesbarer_instanzschluessel_bleibt_wie_er_ist(monkeypatch):
    # Bis 2026.12.11 entstand hier still ein neuer, und die gebundene Lizenz war weg.
    async with AsyncSessionLocal() as db:
        erst = (await instanz_identitaet.laden(db)).pub
    gespeichert = await _wert(instanz_identitaet.SCHLUESSEL)
    richtig = settings.mfa_encryption_key
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode())
    async with AsyncSessionLocal() as db:
        with pytest.raises(instanz_identitaet.NichtLesbar):
            await instanz_identitaet.laden(db)
    assert await _wert(instanz_identitaet.SCHLUESSEL) == gespeichert
    monkeypatch.setattr(settings, "mfa_encryption_key", richtig)
    async with AsyncSessionLocal() as db:
        assert (await instanz_identitaet.laden(db)).pub == erst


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


async def _app_client() -> AsyncClient:
    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_portal_zeigt_die_gesendete_nutzlast(server, organisation):
    async with await _app_client() as client:
        r = await client.post("/api/license/meldung/jetzt", headers=_kopf(organisation["admin"]))
        assert r.status_code == 200, r.text
        assert r.json()["ok"] is True
        r = await client.get("/api/license/meldung", headers=_kopf(organisation["admin"]))
    daten = r.json()
    assert daten["aktiv"] is True
    assert daten["abschaltbar"] is True
    assert daten["letzte_nutzlast"] == server.meldungen[-1]
    assert set(daten["vorschau"]) == set(server.meldungen[-1])


async def test_meldedatei_ist_signiert_und_verbraucht_eine_nummer(server, organisation):
    async with await _app_client() as client:
        r = await client.get("/api/license/meldedatei", headers=_kopf(organisation["admin"]))
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    datei = r.json()
    assert datei["art"] == "convoyplan-meldedatei"
    koerper = json.loads(datei["koerper"])
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    Ed25519PublicKey.from_public_bytes(b64_lesen(koerper["instance_pub"])).verify(
        b64_lesen(datei["signatur"]), datei["zeit"].encode() + b"\n" + datei["koerper"].encode()
    )
    assert koerper["seq"] == 1
    await _melden()
    assert server.meldungen[-1]["seq"] == 2


async def test_nur_fuer_superadmins(organisation):
    async with await _app_client() as client:
        r = await client.get("/api/license/meldung")
    assert r.status_code in (401, 403)
