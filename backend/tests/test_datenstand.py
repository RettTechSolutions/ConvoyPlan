"""Veröffentlichte, signierte Datenstände (services/datenstand.py, Phase 3).

Die Zusagen:

- **Hinaus geht der veröffentlichte Stand, nicht die Live-Datenbank** — auch über
  den alten Katalog für Instanzen, die den signierten Weg nicht kennen.
- **Gleicher Inhalt, keine neue Version.** Jede Version nennt, was neu, geändert
  und entfernt ist.
- **Eine Instanz nimmt nur an, was für sie signiert ist**: Hash über die
  entpackten Bytes, Signatur über Datensatz, Version, Hash und die *eigene*
  Instanzkennung. Eine Kopie für eine andere Instanz, ein veränderter Inhalt oder
  ein fremder Schlüssel fallen durch.
- **Lizenz vor allem anderen** — derselbe Datenbezug wie beim Katalog.

Teil 1 ohne Datenbank, Teil 2 der Hosting-Server durch die App. Die Instanzseite
prüft test_leitstellen_abgleich_instanzen.py.
"""
import base64
import gzip
import uuid

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from geoalchemy2.shape import from_shape
from shapely.geometry import Polygon
from sqlalchemy import delete, or_, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.datenbezug import DatenbezugAbruf
from app.models.datenstand import Datenstand
from app.models.leitstelle import Leitstelle
from app.services import datenstand as ds
from app.services import leitstellen_abgleich_lauf as lauf
from tests.aktionsseite_fixtures import client, h, reset_db_engine  # noqa: F401
from tests.test_datenbezug import chef, hosting, signieren  # noqa: F401


def _paar() -> tuple[str, str]:
    k = Ed25519PrivateKey.generate()
    return (base64.b64encode(k.private_bytes_raw()).decode(),
            base64.b64encode(k.public_key().public_bytes_raw()).decode())


PRIVAT, OEFFENTLICH = _paar()
FREMD_PRIVAT, _ = _paar()
INHALT = {"datensatz": "leitstellen", "eintraege": [{"zentral_id": "a", "name": "ILS A"}]}


def _ausgeliefert(instanz="inst-a", privat=PRIVAT, inhalt=INHALT, version=3) -> dict:
    roh = ds.kanonisch(inhalt)
    return ds.ausliefern("leitstellen", version, ds.packen(roh), ds.sha256(roh), instanz, privat)


# ── Teil 1: Regeln ───────────────────────────────────────────────────────


def test_kanonisch_und_gepackt_ist_stabil():
    a = {"b": 1, "a": [1, {"y": 2, "x": "ä"}]}
    b = {"a": [1, {"x": "ä", "y": 2}], "b": 1}
    assert ds.kanonisch(a) == ds.kanonisch(b)
    assert ds.packen(ds.kanonisch(a)) == ds.packen(ds.kanonisch(b))


def test_unterschiede():
    alt = [{"zentral_id": "1", "name": "Nord"}, {"zentral_id": "2", "name": "Süd"},
           {"zentral_id": "3", "name": "Ost"}]
    neu = [{"zentral_id": "1", "name": "Nord"}, {"zentral_id": "2", "name": "Süd-West"},
           {"zentral_id": "4", "name": "West"}]
    u = ds.unterschiede(alt, neu)
    assert u["neu"] == {"anzahl": 1, "namen": ["West"]}
    assert u["geaendert"] == {"anzahl": 1, "namen": ["Süd-West"]}
    assert u["entfernt"] == {"anzahl": 1, "namen": ["Ost"]}


def test_annehmen_fuer_die_eigene_instanz():
    s = ds.annehmen(_ausgeliefert(), "leitstellen", "inst-a", OEFFENTLICH)
    assert s.version == 3 and s.inhalt == INHALT


def test_kopie_fuer_eine_andere_instanz_faellt_durch():
    with pytest.raises(ds.DatenstandFehler, match="Signatur"):
        ds.annehmen(_ausgeliefert("inst-a"), "leitstellen", "inst-b", OEFFENTLICH)


def test_fremder_schluessel_faellt_durch():
    with pytest.raises(ds.DatenstandFehler, match="Signatur"):
        ds.annehmen(_ausgeliefert(privat=FREMD_PRIVAT), "leitstellen", "inst-a", OEFFENTLICH)


def test_veraenderter_inhalt_faellt_durch():
    a = _ausgeliefert()
    anders = ds.kanonisch({**INHALT, "eintraege": []})
    a["inhalt"] = base64.b64encode(ds.packen(anders)).decode()
    with pytest.raises(ds.DatenstandFehler, match="Hash"):
        ds.annehmen(a, "leitstellen", "inst-a", OEFFENTLICH)
    # Hash mitgefälscht: dann trägt die Signatur nicht mehr.
    a["sha256"] = ds.sha256(anders)
    with pytest.raises(ds.DatenstandFehler, match="Signatur"):
        ds.annehmen(a, "leitstellen", "inst-a", OEFFENTLICH)


def test_andere_version_faellt_durch():
    a = _ausgeliefert(version=3)
    a["version"] = 4
    with pytest.raises(ds.DatenstandFehler, match="Signatur"):
        ds.annehmen(a, "leitstellen", "inst-a", OEFFENTLICH)


def test_ohne_oeffentlichen_schluessel_wird_nichts_angenommen(monkeypatch):
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", "")
    with pytest.raises(ds.DatenstandFehler):
        ds.annehmen(_ausgeliefert(), "leitstellen", "inst-a")


@pytest.mark.parametrize("kaputt", [
    {"protokoll": "anders"}, {"datensatz": "fahrzeuge"}, {"version": "x"}, {"inhalt": "%%%"},
])
def test_kaputte_antworten(kaputt):
    with pytest.raises(ds.DatenstandFehler):
        ds.annehmen({**_ausgeliefert(), **kaputt}, "leitstellen", "inst-a", OEFFENTLICH)


def test_entpacken_hat_eine_grenze():
    bombe = gzip.compress(b"0" * 10_000)
    with pytest.raises(ds.DatenstandFehler, match="zu groß"):
        ds.entpacken(bombe, grenze=1_000)
    assert ds.entpacken(bombe, grenze=10_000) == b"0" * 10_000


def test_passt_zum_code(monkeypatch):
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", OEFFENTLICH)
    assert ds.passt_zum_code(PRIVAT) is True
    assert ds.passt_zum_code(FREMD_PRIVAT) is False
    assert ds.passt_zum_code("") is False
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", "")
    assert ds.passt_zum_code(PRIVAT) is False


# ── Teil 2: Hosting-Server ───────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def leer(reset_db_engine):  # noqa: F811
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Datenstand))
            await db.execute(delete(DatenbezugAbruf))
            await db.execute(delete(Leitstelle).where(or_(Leitstelle.name.like("DS %"),
                                                          Leitstelle.herkunft_instanz.isnot(None))))
            await db.commit()
    await weg()
    yield
    await weg()


@pytest.fixture
def signatur(monkeypatch):
    monkeypatch.setattr(settings, "datenstand_signaturschluessel", PRIVAT)
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", OEFFENTLICH)


async def _leitstelle(name="DS ILS Nord", x=-30.0) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        ls = Leitstelle(name=name, anrufgruppe="468", zusatz_kanaele=[], status="global",
                        geometry=from_shape(Polygon([(x, 38), (x + 0.5, 38), (x + 0.5, 38.5), (x, 38.5)]), srid=4326))
        db.add(ls)
        await db.commit()
        return ls.id


async def _umbenennen(lid, name):
    async with AsyncSessionLocal() as db:
        ls = await db.get(Leitstelle, lid)
        ls.name = name
        await db.commit()


def _kopf(schluessel, instanz="inst-a") -> dict:
    return {lauf.KOPF_INSTANZ: instanz, lauf.KOPF_LIZENZ: schluessel}


async def test_veroeffentlichen_versioniert_nur_bei_aenderung(client, hosting, chef):
    lid = await _leitstelle()
    r = await client.get("/api/admin/datenstaende/leitstellen", headers=h(chef))
    assert r.json()["verlauf"] == [] and r.json()["entwurf"]["neu"]["namen"] == ["DS ILS Nord"]

    r = await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    (v1,) = r.json()["verlauf"]
    assert v1["version"] == 1 and v1["anzahl"] >= 1
    assert r.json()["entwurf"]["neu"]["anzahl"] == 0

    r = await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    assert [s["version"] for s in r.json()["verlauf"]] == [1]

    await _umbenennen(lid, "DS ILS Nord-Ost")
    r = await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    v2 = r.json()["verlauf"][0]
    assert v2["version"] == 2 and v2["aenderungen"]["geaendert"]["namen"] == ["DS ILS Nord-Ost"]

    async with AsyncSessionLocal() as db:
        n = (await db.execute(select(AuditLog).where(AuditLog.action == "admin.datenstand.veroeffentlicht"))).scalars().all()
    assert len([a for a in n if a.detail["version"] in (1, 2)]) >= 2


async def test_katalog_liefert_den_veroeffentlichten_stand_nicht_die_live_daten(client, hosting, chef, signieren):
    lid = await _leitstelle()
    await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    await _umbenennen(lid, "DS ILS halb bearbeitet")
    k = (await client.get("/api/leitstellen/katalog", headers=_kopf(signieren()))).json()
    namen = [e["name"] for e in k["leitstellen"]]
    assert "DS ILS Nord" in namen and "DS ILS halb bearbeitet" not in namen


async def test_stand_nur_mit_lizenz(client, hosting, chef, signatur):
    await _leitstelle()
    await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    r = await client.get("/api/daten/leitstellen/stand", headers={lauf.KOPF_INSTANZ: "inst-a"})
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "lizenz_fehlt"
    assert "DS ILS" not in r.text


async def test_stand_signiert_fuer_genau_diese_instanz(client, hosting, chef, signatur, signieren):
    await _leitstelle()
    await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    r = await client.get("/api/daten/leitstellen/stand", headers=_kopf(signieren()))
    assert r.status_code == 200, r.text
    antwort = r.json()
    s = ds.annehmen(antwort, "leitstellen", "inst-a")
    assert s.version == 1 and "DS ILS Nord" in [e["name"] for e in s.inhalt["eintraege"]]
    assert antwort["aenderungen"]["neu"]["anzahl"] >= 1 and antwort["einreichungen"] == []
    with pytest.raises(ds.DatenstandFehler):
        ds.annehmen(antwort, "leitstellen", "inst-b")


async def test_ohne_veroeffentlichten_stand_404_ohne_schluessel_503(client, hosting, chef, signieren, monkeypatch):
    r = await client.get("/api/daten/leitstellen/stand", headers=_kopf(signieren()))
    assert r.status_code == 404
    await _leitstelle()
    await client.post("/api/admin/datenstaende/leitstellen", headers=h(chef))
    monkeypatch.setattr(settings, "datenstand_signaturschluessel", "")
    r = await client.get("/api/daten/leitstellen/stand", headers=_kopf(signieren()))
    assert r.status_code == 503 and r.json()["detail"]["grund"] == "nicht_eingerichtet"


async def test_portal_nennt_den_zustand_der_signatur(client, hosting, chef, signatur, monkeypatch):
    sig = (await client.get("/api/admin/datenstaende/leitstellen", headers=h(chef))).json()["signatur"]
    assert sig == {"privat_gesetzt": True, "oeffentlich_im_code": True, "passen": True}
    monkeypatch.setattr(settings, "datenstand_signaturschluessel", FREMD_PRIVAT)
    sig = (await client.get("/api/admin/datenstaende/leitstellen", headers=h(chef))).json()["signatur"]
    assert sig["passen"] is False


async def test_nur_auf_dem_hosting_server_und_nur_bekannte_datensaetze(client, chef, monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "selfhost")
    assert (await client.get("/api/admin/datenstaende/leitstellen", headers=h(chef))).status_code == 404
    assert (await client.get("/api/daten/leitstellen/stand")).status_code == 404
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    assert (await client.get("/api/admin/datenstaende/fahrzeuge", headers=h(chef))).status_code == 404
    assert (await client.get("/api/admin/datenstaende/leitstellen")).status_code in (401, 403)


def test_eingebauter_schluessel():
    """Der öffentliche Schlüssel im Code ist der des Herstellers (eingetragen 2026-12-04).

    Ändert sich dieser Wert, lehnt jede ausgelieferte Instanz die Stände des
    Hosting-Servers ab, bis sie das Release mit dem neuen Schlüssel hat.
    """
    assert ds.OEFFENTLICHER_SCHLUESSEL_B64 == "rlzUOszCEaSSEf65U7oifX4IVbRcCSC76CejhbX8TLM="
    assert len(base64.b64decode(ds.OEFFENTLICHER_SCHLUESSEL_B64)) == 32
    assert ds.aktiv()
