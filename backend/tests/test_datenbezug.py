"""Datenbezug: gepflegte Daten des Herstellers nur gegen gültige Lizenz.

Teil 1 prüft die Regel (`datenbezug.pruefen`) ohne Datenbank und Uhr, mit echten
Ed25519-Signaturen gegen einen Testschlüssel der Herstellerseite. Teil 2 geht
durch die App: Protokoll, Grenze je Stunde, Sperren aus dem Superadmin-Portal.
Den Katalog selbst (welche Felder) prüft `test_leitstellen_abgleich_instanzen.py`.
"""
import base64
import json
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.datenbezug import DatenbezugAbruf, DatenbezugSperre
from app.models.user import User
from app.services import datenbezug
from app.services import leitstellen_abgleich_lauf as lauf
from tests.aktionsseite_fixtures import _token, client, h, reset_db_engine  # noqa: F401

HEUTE = date(2026, 12, 2)


@pytest.fixture
def signieren(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    import app.services.license as lic_mod

    echt = Ed25519PrivateKey.generate()
    pub = base64.b64encode(echt.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    monkeypatch.setattr(lic_mod, "_PUBLIC_KEY_B64", pub)

    def mach(instanz="inst-a", priv=None, **felder) -> str:
        nutz = {
            "id": "L-1", "customer": "FF Beispiel", "email": "it@test.invalid",
            "issued": "2026-01-01", "expires": (date.today() + timedelta(days=365)).isoformat(),
            "max_users": 0, "instance_id": instanz, **felder,
        }
        roh = json.dumps(nutz, separators=(",", ":")).encode()
        b = lambda x: base64.urlsafe_b64encode(x).decode().rstrip("=")  # noqa: E731
        return f"{b(roh)}.{b((priv or echt).sign(roh))}"

    mach.fremd = lambda: mach(priv=Ed25519PrivateKey.generate())
    return mach


# ── Teil 1: die Regel ────────────────────────────────────────────────────


def test_gueltig_gebunden_ohne_vertragsdatum(signieren):
    b = datenbezug.pruefen(signieren(), "inst-a", HEUTE)
    assert b.ok and b.lizenz.customer == "FF Beispiel"
    assert b.fingerabdruck == datenbezug.fingerabdruck(signieren())


@pytest.mark.parametrize("schluessel,instanz,grund", [
    ("", "inst-a", "lizenz_fehlt"),
    ("   ", "inst-a", "lizenz_fehlt"),
    ("kaputt", "inst-a", "lizenz_ungueltig"),
])
def test_ohne_brauchbaren_schluessel(schluessel, instanz, grund):
    assert datenbezug.pruefen(schluessel, instanz, HEUTE).grund == grund


def test_fremd_signiert(signieren):
    assert datenbezug.pruefen(signieren.fremd(), "inst-a", HEUTE).grund == "lizenz_ungueltig"


def test_ohne_instanzkennung(signieren):
    assert datenbezug.pruefen(signieren(), "", HEUTE).grund == "instanz_fehlt"


def test_abgelaufen(signieren):
    alt = signieren(expires=(date.today() - timedelta(days=1)).isoformat())
    assert datenbezug.pruefen(alt, "inst-a", HEUTE).grund == "lizenz_abgelaufen"


def test_andere_instanz(signieren):
    # Die Kennung gibt der Client selbst an — ein Schlüssel gilt nur für seine.
    assert datenbezug.pruefen(signieren("inst-a"), "inst-b", HEUTE).grund == "lizenz_andere_instanz"


def test_ungebunden_bekommt_nichts(signieren):
    # Ohne instance_id wäre der Schlüssel überall gültig — weitergegeben, überall Daten.
    assert datenbezug.pruefen(signieren(""), "inst-a", HEUTE).grund == "lizenz_ungebunden"


def test_vertrag_mit_kulanz(signieren):
    s = signieren(v=2, contract="hosting", contract_until="2026-11-20")
    assert datenbezug.pruefen(s, "inst-a", date(2026, 11, 20)).ok
    # 14 Tage Kulanz, wie beim Plan einer Organisation
    assert datenbezug.pruefen(s, "inst-a", date(2026, 12, 4)).ok
    assert datenbezug.pruefen(s, "inst-a", date(2026, 12, 5)).grund == "vertrag_abgelaufen"


def test_unlesbares_vertragsdatum_gibt_nichts(signieren):
    s = signieren(v=2, contract_until="bald")
    assert datenbezug.pruefen(s, "inst-a", HEUTE).grund == "vertrag_abgelaufen"


def test_sperren_je_lizenz_und_je_instanz(signieren):
    s = signieren()
    fp = datenbezug.fingerabdruck(s)
    assert datenbezug.pruefen(s, "inst-a", HEUTE, gesperrte_lizenzen=frozenset({fp})).grund == "gesperrt"
    assert datenbezug.pruefen(s, "inst-a", HEUTE, gesperrte_instanzen=frozenset({"inst-a"})).grund == "gesperrt"
    assert datenbezug.pruefen(s, "inst-a", HEUTE, gesperrte_instanzen=frozenset({"inst-b"})).ok


def test_jeder_grund_hat_eine_meldung():
    for grund in ("lizenz_fehlt", "instanz_fehlt", "lizenz_ungueltig", "lizenz_abgelaufen",
                  "lizenz_andere_instanz", "lizenz_ungebunden", "vertrag_abgelaufen", "gesperrt",
                  "modul_fehlt", "zu_viele_abrufe"):
        assert datenbezug.GRUENDE[grund]


@pytest.mark.parametrize("datensatz,modul", [
    ("leitstellen.katalog", "daten-leitstellen"),
    ("leitstellen.stand", "daten-leitstellen"),
    ("rastplaetze.stand", "daten-rastplaetze"),
    ("leitstellen.eingang", None),
    ("", None),
])
def test_benoetigtes_modul(datensatz, modul):
    assert datenbezug.benoetigtes_modul(datensatz) == modul


def test_basislizenz_bekommt_keine_daten(signieren):
    """`free` ist die Basisinstallation, auch bei Schlüsseln v2 aus dem Lizenzmanager."""
    frei = signieren(v=2, contract="free")
    assert datenbezug.pruefen(frei, "inst-a", HEUTE, datensatz="leitstellen.katalog").grund == "modul_fehlt"
    assert datenbezug.pruefen(frei, "inst-a", HEUTE, datensatz="rastplaetze.stand").grund == "modul_fehlt"
    # Was eine Instanz uns schickt, ist kein Bezug.
    assert datenbezug.pruefen(frei, "inst-a", HEUTE, datensatz="leitstellen.eingang").ok


@pytest.mark.parametrize("schluessel", [
    {},  # v1: kein contract
    {"v": 2, "contract": "wartung_basis"},
    {"v": 2, "contract": "hosting", "contract_until": "2027-12-31"},
])
def test_bestand_v1_v2_behaelt_den_bezug(signieren, schluessel):
    s = signieren(**schluessel)
    for datensatz in ("leitstellen.katalog", "rastplaetze.stand"):
        assert datenbezug.pruefen(s, "inst-a", HEUTE, datensatz=datensatz).ok


@pytest.fixture
def kette(monkeypatch):
    from app.services import lizenz_kette
    from tests.lizenzserver_attrappe import Kette

    k = Kette()
    monkeypatch.setattr(lizenz_kette, "WURZELN", k.wurzeln)
    return k


def _v3(kette, **felder) -> str:
    from tests.lizenzserver_attrappe import lizenz_payload

    return kette.lizenz(lizenz_payload(instance_id="inst-a", **felder))


def test_v3_braucht_das_modul_je_datensatz(kette):
    nur_leitstellen = _v3(kette, contract="wartung_basis", module=["daten-leitstellen", "tracker"])
    assert datenbezug.pruefen(nur_leitstellen, "inst-a", HEUTE, datensatz="leitstellen.katalog").ok
    assert datenbezug.pruefen(nur_leitstellen, "inst-a", HEUTE, datensatz="leitstellen.stand").ok
    assert datenbezug.pruefen(
        nur_leitstellen, "inst-a", HEUTE, datensatz="rastplaetze.stand"
    ).grund == "modul_fehlt"
    # Auch ein bezahlter Vertrag ohne Modul bekommt nichts: Das Modul entscheidet, nicht der Vertrag.
    ohne = _v3(kette, contract="wartung_plus", module=[])
    assert datenbezug.pruefen(ohne, "inst-a", HEUTE, datensatz="leitstellen.katalog").grund == "modul_fehlt"


def test_v3_free_nachlizenziert(kette):
    """Die aufgewertete Basislizenz (gleicher Vertrag, mehr Module) bekommt die Daten."""
    frei = _v3(kette, contract="free", module=[])
    auf = _v3(kette, contract="free", module=["daten-leitstellen", "daten-rastplaetze"])
    assert datenbezug.pruefen(frei, "inst-a", HEUTE, datensatz="rastplaetze.stand").grund == "modul_fehlt"
    assert datenbezug.pruefen(auf, "inst-a", HEUTE, datensatz="rastplaetze.stand").ok


def test_alter_modulname_leitstellen_funk(kette):
    alt = _v3(kette, module=["leitstellen-funk"])
    assert datenbezug.pruefen(alt, "inst-a", HEUTE, datensatz="leitstellen.katalog").ok
    assert datenbezug.pruefen(alt, "inst-a", HEUTE, datensatz="rastplaetze.stand").grund == "modul_fehlt"


def test_fingerabdruck_ist_nicht_der_schluessel(signieren):
    s = signieren()
    fp = datenbezug.fingerabdruck(s)
    assert len(fp) == 64 and s not in fp


# ── Teil 2: durch die App ────────────────────────────────────────────────


@pytest.fixture
def hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")


@pytest.fixture
async def chef():
    async with AsyncSessionLocal() as db:
        u = User(email=f"db-{uuid.uuid4().hex[:8]}@test.invalid", hashed_password="x", is_superadmin=True)
        db.add(u)
        await db.commit()
        token, uid = _token(u.id, u.token_version, is_superadmin=True), u.id
    yield token
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == uid))
        await db.commit()


@pytest.fixture(autouse=True)
async def leer(reset_db_engine):  # noqa: F811
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(DatenbezugAbruf))
            await db.execute(delete(DatenbezugSperre))
            await db.commit()
    await weg()
    yield
    await weg()


def _kopf(schluessel: str | None, instanz: str = "inst-a") -> dict:
    k = {lauf.KOPF_INSTANZ: instanz}
    if schluessel:
        k[lauf.KOPF_LIZENZ] = schluessel
    return k


async def _abrufe() -> list[DatenbezugAbruf]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(DatenbezugAbruf).order_by(DatenbezugAbruf.zeit))).scalars().all())


async def test_jede_anfrage_steht_im_protokoll_ohne_den_schluessel(client, hosting, signieren):
    s = signieren()
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(None))).status_code == 403
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(s))).status_code == 200
    a, b = await _abrufe()
    assert (a.ergebnis, a.lizenz_fp, a.instanz) == ("lizenz_fehlt", None, "inst-a")
    assert (b.ergebnis, b.lizenz_fp, b.kunde, b.datensatz) == (
        "ok", datenbezug.fingerabdruck(s), "FF Beispiel", "leitstellen.katalog")
    assert all(s not in (x.lizenz_fp or "") for x in (a, b))


async def test_basislizenz_bekommt_den_katalog_nicht(client, hosting, signieren):
    r = await client.get("/api/leitstellen/katalog", headers=_kopf(signieren(v=2, contract="free")))
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "modul_fehlt"
    assert [a.ergebnis for a in await _abrufe()] == ["modul_fehlt"]


async def test_grenze_je_stunde(client, hosting, signieren, monkeypatch):
    monkeypatch.setattr(datenbezug, "GRENZE_JE_STUNDE", 2)
    s = signieren()
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(s))).status_code == 200
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(s))).status_code == 200
    r = await client.get("/api/leitstellen/katalog", headers=_kopf(s))
    assert r.status_code == 429 and r.json()["detail"]["grund"] == "zu_viele_abrufe"
    # Ein anderer Kunde ist davon nicht betroffen.
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(signieren("inst-b"), "inst-b"))).status_code == 200


async def test_sperren_und_entsperren_im_portal(client, hosting, signieren, chef):
    s = signieren()
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(s))).status_code == 200

    u = (await client.get("/api/admin/datenbezug", headers=h(chef))).json()
    (zeile,) = u["lizenzen"]
    assert zeile["kunde"] == "FF Beispiel" and zeile["instanzen"] == ["inst-a"] and zeile["gesperrt"] is False
    assert u["gruende"]["gesperrt"]

    r = await client.post("/api/admin/datenbezug/sperren", headers=h(chef),
                          json={"art": "lizenz", "wert": zeile["lizenz_fp"], "grund": "Schlüssel weitergegeben"})
    assert r.status_code == 201
    sperre = r.json()
    r = await client.get("/api/leitstellen/katalog", headers=_kopf(s))
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "gesperrt"
    assert "ABGL" not in r.text

    u = (await client.get("/api/admin/datenbezug", headers=h(chef))).json()
    assert u["lizenzen"][0]["gesperrt"] is True
    assert [x["ergebnis"] for x in u["abgelehnt"]] == ["gesperrt"]
    assert (await client.post("/api/admin/datenbezug/sperren", headers=h(chef),
                              json={"art": "lizenz", "wert": zeile["lizenz_fp"]})).status_code == 409

    assert (await client.delete(f"/api/admin/datenbezug/sperren/{sperre['id']}", headers=h(chef))).status_code == 204
    assert (await client.get("/api/leitstellen/katalog", headers=_kopf(s))).status_code == 200

    async with AsyncSessionLocal() as db:
        aktionen = (await db.execute(
            select(AuditLog.action).where(AuditLog.target_id == sperre["id"]).order_by(AuditLog.created_at)
        )).scalars().all()
    assert aktionen == ["admin.datenbezug.gesperrt", "admin.datenbezug.entsperrt"]


async def test_instanz_sperren(client, hosting, signieren, chef):
    r = await client.post("/api/admin/datenbezug/sperren", headers=h(chef), json={"art": "instanz", "wert": "inst-a"})
    assert r.status_code == 201
    r = await client.get("/api/leitstellen/katalog", headers=_kopf(signieren()))
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "gesperrt"


async def test_sperre_einer_lizenz_verlangt_einen_fingerabdruck(client, hosting, chef):
    r = await client.post("/api/admin/datenbezug/sperren", headers=h(chef),
                          json={"art": "lizenz", "wert": "eyJ2Ijoy.ein-schluessel"})
    assert r.status_code == 422


async def test_portal_nur_fuer_superadmins_und_nur_auf_dem_hosting_server(client, chef, hosting, monkeypatch):
    assert (await client.get("/api/admin/datenbezug")).status_code in (401, 403)
    assert (await client.get("/api/admin/datenbezug", headers=h(chef))).status_code == 200
    monkeypatch.setattr(settings, "instance_mode", "selfhost")
    assert (await client.get("/api/admin/datenbezug", headers=h(chef))).status_code == 404
