"""Leitstellen-Abgleich zwischen Instanzen — durch die App, beide Seiten.

Hosting-Server: Katalog und Eingang nur mit gültigem, an die Instanz gebundenem
Lizenzschlüssel (echte Ed25519-Signatur, der öffentliche Schlüssel wird für den
Test getauscht, die Prüfung nicht gestellt). Die Regeln selbst prüft
`tests/test_datenbezug.py`. Selbst gehostet: der Abgleich gegen
einen gestellten Hosting-Server, Konflikte, Kollision, Einreichen.

Beide Seiten teilen sich im Test eine Datenbank; deshalb wird jede für sich
geprüft und der Hosting-Server für die selbst gehostete Seite gestellt.
"""
import base64
import json
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Polygon
from sqlalchemy import delete, or_, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.leitstelle import Leitstelle
from app.models.settings import SystemSetting
from app.models.user import User
from app.services import datenstand
from app.services import leitstellen_abgleich_lauf as lauf
from tests.aktionsseite_fixtures import _token, client, h, reset_db_engine  # noqa: F401

ZENTRALE = "https://zentrale.test"


def _quadrat(x: float, y: float = 38.0, d: float = 0.5) -> dict:
    # Weit draußen im Atlantik, je Test verschoben — nichts anderes liegt dort.
    return {"type": "Polygon", "coordinates": [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


# ── Lizenz ───────────────────────────────────────────────────────────────


@pytest.fixture
def lizenz(monkeypatch):
    """Gültige Schlüssel (gebunden an eine Instanz) und ein fremder gegen einen Testschlüssel der Herstellerseite."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    import app.services.license as lic_mod

    def signieren(priv, instanz: str = "inst-a", **mehr) -> str:
        nutz = json.dumps({
            "id": "t", "customer": "Test", "email": "t@test.invalid", "issued": date.today().isoformat(),
            "expires": (date.today() + timedelta(days=30)).isoformat(), "max_users": 0, "instance_id": instanz,
            **mehr,
        }, separators=(",", ":")).encode()
        b = lambda x: base64.urlsafe_b64encode(x).decode().rstrip("=")  # noqa: E731
        return f"{b(nutz)}.{b(priv.sign(nutz))}"

    echt, fremd = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pub = base64.b64encode(echt.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
    monkeypatch.setattr(lic_mod, "_PUBLIC_KEY_B64", pub)
    return {
        "gueltig": signieren(echt),               # gebunden an "inst-a"
        "fremd": signieren(fremd),
        "fuer": lambda instanz, **mehr: signieren(echt, instanz, **mehr),
    }


@pytest.fixture
async def chef():
    async with AsyncSessionLocal() as db:
        u = User(email=f"abgl-{uuid.uuid4().hex[:8]}@test.invalid", hashed_password="x", is_superadmin=True)
        db.add(u)
        await db.commit()
        token, uid = _token(u.id, u.token_version, is_superadmin=True), u.id
    yield token
    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.id == uid))
        await db.commit()


@pytest.fixture(autouse=True)
async def aufraeumen(reset_db_engine):  # noqa: F811 — innerhalb des Engine-Resets
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Leitstelle).where(or_(
                Leitstelle.zentral_id.isnot(None),
                Leitstelle.herkunft_instanz.isnot(None),
                Leitstelle.name.like("ABGL %"),
            )))
            await db.execute(delete(SystemSetting).where(SystemSetting.key == lauf.ERGEBNIS_SCHLUESSEL))
            await db.commit()
    await weg()
    yield
    await weg()


# ══ Hosting-Server ═══════════════════════════════════════════════════════


@pytest.fixture
def hosting(monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")


async def _global(name="ABGL ILS Nord", x=-40.0, anruf="468") -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        ls = Leitstelle(
            name=name, anrufgruppe=anruf, zusatz_kanaele=[{"name": "Betrieb", "kanal": "469"}],
            district_codes=None, status="global",
            geometry=from_shape(Polygon(_quadrat(x)["coordinates"][0]), srid=4326),
        )
        db.add(ls)
        await db.commit()
        return ls.id


def _eintrag(katalog: dict, zid) -> dict:
    return next(e for e in katalog["leitstellen"] if e["zentral_id"] == str(zid))


async def test_katalog_nur_mit_lizenz_ohne_auch_kein_name_und_gebiet(client, hosting, lizenz):
    zid = await _global()
    r = await client.get("/api/leitstellen/katalog", headers={lauf.KOPF_INSTANZ: "i-1"})
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "lizenz_fehlt"
    assert "ABGL" not in r.text

    r = await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "i-1", lauf.KOPF_LIZENZ: lizenz["fremd"]})
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "lizenz_ungueltig"

    # Ein Schlüssel für eine andere Instanz gilt hier nicht — die Kennung im Kopf
    # gibt der Client selbst an.
    r = await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "i-1", lauf.KOPF_LIZENZ: lizenz["gueltig"]})
    assert r.status_code == 403 and r.json()["detail"]["grund"] == "lizenz_andere_instanz"

    mit = (await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "i-1", lauf.KOPF_LIZENZ: lizenz["fuer"]("i-1")})).json()
    assert mit["lizenziert"] is True
    assert _eintrag(mit, zid)["anrufgruppe"] == "468"
    assert _eintrag(mit, zid)["zusatz_kanaele"] == [{"name": "Betrieb", "kanal": "469"}]


async def test_katalog_und_eingang_gibt_es_nur_auf_dem_hosting_server(client, lizenz):
    assert (await client.get("/api/leitstellen/katalog")).status_code == 404
    r = await client.post("/api/leitstellen/eingang", json={}, headers={lauf.KOPF_LIZENZ: lizenz["gueltig"]})
    assert r.status_code in (404, 422)
    r = await client.post("/api/leitstellen/eingang", headers={lauf.KOPF_LIZENZ: lizenz["gueltig"]}, json={
        "instanz": "i-1", "id": str(uuid.uuid4()), "name": "ABGL X", "anrufgruppe": "1"})
    assert r.status_code == 404


def _einreichung(**felder) -> dict:
    return {"instanz": "inst-a", "instanz_url": "https://ff-beispiel.test", "id": str(uuid.uuid4()),
            "name": "ABGL ILS Neu", "anrufgruppe": "500", "zusatz_kanaele": [],
            "district_codes": None, "geometry": _quadrat(-41.0), **felder}


async def test_eingang_nur_mit_lizenz_wiederholbar_und_sichtbar(client, hosting, lizenz, chef):
    body = _einreichung()
    r = await client.post("/api/leitstellen/eingang", json=body)
    assert r.status_code == 403
    r = await client.post("/api/leitstellen/eingang", json=body, headers={lauf.KOPF_LIZENZ: lizenz["fremd"]})
    assert r.status_code == 403

    kopf = {lauf.KOPF_LIZENZ: lizenz["gueltig"]}
    r = await client.post("/api/leitstellen/eingang", json=body, headers=kopf)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    # Noch einmal (Antwort verloren, oder überarbeitet): dieselbe Zeile, kein Duplikat.
    r2 = await client.post("/api/leitstellen/eingang", json={**body, "anrufgruppe": "501"}, headers=kopf)
    assert r2.json()["id"] == r.json()["id"]

    alle = {x["id"]: x for x in (await client.get("/api/leitstellen/", headers=h(chef))).json()}
    v = alle[r.json()["id"]]
    assert v["status"] == "pending" and v["anrufgruppe"] == "501"
    assert v["herkunft"] == "https://ff-beispiel.test"
    assert v["org_id"] is None

    # Der Einreicher sieht den Stand im Katalog — nur seine eigenen.
    k = (await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "inst-a", lauf.KOPF_LIZENZ: lizenz["gueltig"]})).json()
    assert [e["status"] for e in k["einreichungen"]] == ["pending"]
    k = (await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "inst-b", lauf.KOPF_LIZENZ: lizenz["fuer"]("inst-b")})).json()
    assert k["einreichungen"] == []
    # Organisationen sehen den Vorschlag nicht.
    assert all(e["zentral_id"] != r.json()["id"] for e in k["leitstellen"])


async def test_aenderungsvorschlag_einer_instanz_wird_in_die_globale_uebernommen(client, hosting, lizenz, chef):
    zid = await _global()
    kopf = {lauf.KOPF_LIZENZ: lizenz["gueltig"]}
    body = _einreichung(zentral_id=str(zid), name="ABGL ILS Nord", anrufgruppe="470", geometry=_quadrat(-40.0))
    vid = (await client.post("/api/leitstellen/eingang", json=body, headers=kopf)).json()["id"]

    alle = {x["id"]: x for x in (await client.get("/api/leitstellen/", headers=h(chef))).json()}
    assert alle[vid]["basis_id"] == str(zid)
    assert [a["feld"] for a in alle[vid]["aenderungen"]] == ["anrufgruppe", "zusatz_kanaele"]

    r = await client.post(f"/api/leitstellen/{vid}/approve", headers=h(chef))
    assert r.json()["id"] == str(zid) and r.json()["anrufgruppe"] == "470"
    k = (await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "inst-a", lauf.KOPF_LIZENZ: lizenz["gueltig"]})).json()
    assert _eintrag(k, zid)["anrufgruppe"] == "470"
    assert k["einreichungen"] == []  # erledigt: in die globale übernommen


async def test_freigegebene_neue_meldet_ihre_zentrale_kennung(client, hosting, lizenz, chef):
    kopf = {lauf.KOPF_LIZENZ: lizenz["gueltig"]}
    body = _einreichung()
    vid = (await client.post("/api/leitstellen/eingang", json=body, headers=kopf)).json()["id"]
    await client.post(f"/api/leitstellen/{vid}/approve", headers=h(chef))
    k = (await client.get("/api/leitstellen/katalog", headers={
        lauf.KOPF_INSTANZ: "inst-a", lauf.KOPF_LIZENZ: lizenz["gueltig"]})).json()
    (e,) = k["einreichungen"]
    assert e == {"herkunft_id": body["id"], "status": "global", "hinweis": None, "zentral_id": vid}
    assert _eintrag(k, vid)["name"] == "ABGL ILS Neu"

    # Ändert die Instanz sie danach, ist das eine Änderung an der zentralen — kein zweiter Eintrag.
    r = await client.post("/api/leitstellen/eingang", headers=kopf,
                          json={**body, "zentral_id": vid, "anrufgruppe": "502"})
    assert r.status_code == 201 and r.json()["id"] != vid
    alle = {x["id"]: x for x in (await client.get("/api/leitstellen/", headers=h(chef))).json()}
    assert alle[r.json()["id"]]["basis_id"] == vid


# ══ Selbst gehostet ══════════════════════════════════════════════════════


class Zentrale:
    """Gestellter Hosting-Server: liefert `katalog`, merkt sich Anfragen."""

    def __init__(self):
        self.leitstellen: list[dict] = []
        self.einreichungen: list[dict] = []
        self.lizenziert = False
        self.status = 200
        self.detail: object = "x"
        # Signierter Stand (services/datenstand.py): privater Schlüssel, sonst 404.
        self.stand_privat: str | None = None
        self.stand_version = 1
        self.anfragen: list[httpx.Request] = []
        self.eingang: list[dict] = []

    def eintrag(self, *, name, x, anruf="468", t=None, zid=None) -> dict:
        e = {"zentral_id": str(zid or uuid.uuid4()), "name": name,
             "aktualisiert_at": (t or datetime(2026, 11, 1, tzinfo=timezone.utc)).isoformat(),
             "district_codes": None, "geometry": _quadrat(x),
             "anrufgruppe": anruf if self.lizenziert else None,
             "zusatz_kanaele": [] if self.lizenziert else None}
        self.leitstellen.append(e)
        return e

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.anfragen.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": self.detail})
        if lauf.KOPF_LIZENZ not in request.headers:
            return httpx.Response(403, json={"detail": {"grund": "lizenz_fehlt", "meldung": "ohne Lizenz nichts"}})
        if request.url.path == lauf.STAND_PFAD:
            if not self.stand_privat:
                return httpx.Response(404, json={"detail": {"grund": "kein_stand"}})
            roh = datenstand.kanonisch({"datensatz": "leitstellen", "eintraege": self.leitstellen})
            antwort = datenstand.ausliefern("leitstellen", self.stand_version, datenstand.packen(roh),
                                            datenstand.sha256(roh), request.headers[lauf.KOPF_INSTANZ],
                                            self.stand_privat)
            return httpx.Response(200, json={**antwort, "einreichungen": self.einreichungen})
        if request.url.path == lauf.KATALOG_PFAD:
            return httpx.Response(200, json={"lizenziert": self.lizenziert, "leitstellen": self.leitstellen,
                                             "einreichungen": self.einreichungen})
        if request.url.path == lauf.EINGANG_PFAD:
            self.eingang.append(json.loads(request.content))
            return httpx.Response(201, json={"id": str(uuid.uuid4()), "status": "pending"})
        return httpx.Response(404)


@pytest.fixture
def zentrale(monkeypatch):
    z = Zentrale()
    monkeypatch.setattr(settings, "central_url", ZENTRALE)
    monkeypatch.setattr(settings, "instance_mode", "selfhost")
    monkeypatch.setattr(lauf, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(z.handler)))
    return z


@pytest.fixture
async def mit_lizenz(monkeypatch, lizenz, zentrale):
    """Ein gültiger Schlüssel, gebunden an die Instanzkennung dieser Installation."""
    from app.services.instance import get_or_create_instance_id

    async with AsyncSessionLocal() as db:
        instanz = await get_or_create_instance_id(db)
    schluessel = lizenz["fuer"](instanz)
    monkeypatch.setattr(settings, "license_key", schluessel)
    zentrale.lizenziert = True
    return {**lizenz, "gueltig": schluessel}


async def _abgleich(client, chef) -> dict:
    r = await client.post("/api/leitstellen/abgleich", headers=h(chef))
    assert r.status_code == 200, r.text
    return r.json()["ergebnis"]


async def _verknuepft() -> dict[str, Leitstelle]:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(Leitstelle).where(Leitstelle.zentral_id.isnot(None)))).scalars().all()
        return {str(ls.zentral_id): ls for ls in rows}


async def test_ohne_lizenz_fragt_die_instanz_gar_nicht_erst(client, chef, zentrale):
    zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    erg = await _abgleich(client, chef)
    assert "nur Instanzen mit gültigem Lizenzschlüssel" in erg["fehler"]
    assert zentrale.anfragen == []
    assert await _verknuepft() == {}


async def test_frische_instanz_mit_lizenz_bekommt_alles_und_nichts_doppelt(client, chef, zentrale, mit_lizenz):
    a = zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    zentrale.eintrag(name="ABGL ILS B", x=-49.0)
    erg = await _abgleich(client, chef)
    assert erg["fehler"] is None and erg["neu"] == 2 and erg["lizenziert"] is True

    hier = await _verknuepft()
    assert hier[a["zentral_id"]].name == "ABGL ILS A"
    assert hier[a["zentral_id"]].status == "global" and hier[a["zentral_id"]].geometry is not None
    assert hier[a["zentral_id"]].anrufgruppe == "468"
    anfrage = zentrale.anfragen[-1]
    assert anfrage.headers[lauf.KOPF_LIZENZ] == mit_lizenz["gueltig"] and anfrage.headers[lauf.KOPF_INSTANZ]

    # Ein zweiter Lauf legt nichts doppelt an.
    erg = await _abgleich(client, chef)
    assert erg["neu"] == 0 and erg["unveraendert"] == 2
    assert len(await _verknuepft()) == 2


async def test_ablehnung_der_zentrale_nennt_den_grund_und_loescht_nichts(client, chef, zentrale, mit_lizenz):
    a = zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    await _abgleich(client, chef)
    zentrale.status = 403
    zentrale.detail = {"grund": "vertrag_abgelaufen", "meldung": "Der Wartungsvertrag ist abgelaufen."}
    erg = await _abgleich(client, chef)
    assert erg["fehler"] == "Der zentrale Server lehnt ab: Der Wartungsvertrag ist abgelaufen."
    assert set(await _verknuepft()) == {a["zentral_id"]}

    zentrale.status, zentrale.detail = 429, {"grund": "zu_viele_abrufe", "meldung": "Zu viele Abrufe."}
    assert (await _abgleich(client, chef))["fehler"] == "Der zentrale Server lehnt ab: Zu viele Abrufe."


async def test_mit_lizenz_funkangaben_und_konflikt_bei_eigener_aenderung(client, chef, zentrale, mit_lizenz):
    a = zentrale.eintrag(name="ABGL ILS A", x=-50.0, anruf="468")
    erg = await _abgleich(client, chef)
    assert erg["lizenziert"] is True
    assert zentrale.anfragen[-1].headers[lauf.KOPF_LIZENZ] == mit_lizenz["gueltig"]
    lid = (await _verknuepft())[a["zentral_id"]].id
    assert (await _verknuepft())[a["zentral_id"]].anrufgruppe == "468"

    await client.put(f"/api/leitstellen/{lid}", json={"anrufgruppe": "EIGEN"}, headers=h(chef))
    a["anrufgruppe"], a["aktualisiert_at"] = "470", datetime(2026, 11, 20, tzinfo=timezone.utc).isoformat()
    erg = await _abgleich(client, chef)
    (k,) = erg["konflikte"]
    assert k["id"] == str(lid) and k["gruppen"] == ["funk"]
    assert (await _verknuepft())[a["zentral_id"]].anrufgruppe == "EIGEN"

    # Eigenen Stand behalten: Konflikt weg, auch beim nächsten Lauf.
    r = await client.post(f"/api/leitstellen/{lid}/zentral-behalten", headers=h(chef))
    assert r.status_code == 200 and r.json()["ergebnis"]["konflikte"] == []
    erg = await _abgleich(client, chef)
    assert erg["konflikte"] == []
    assert (await _verknuepft())[a["zentral_id"]].anrufgruppe == "EIGEN"

    # Neuer zentraler Stand: meldet sich wieder; diesmal übernehmen.
    a["anrufgruppe"], a["aktualisiert_at"] = "471", datetime(2026, 11, 25, tzinfo=timezone.utc).isoformat()
    assert (await _abgleich(client, chef))["konflikte"]
    r = await client.post(f"/api/leitstellen/{lid}/zentral-uebernehmen", headers=h(chef))
    assert r.status_code == 200
    assert (await _verknuepft())[a["zentral_id"]].anrufgruppe == "471"
    assert (await _abgleich(client, chef))["konflikte"] == []


async def test_ueberschneidung_mit_eigener_leitstelle_wird_nicht_gedoppelt(client, chef, zentrale, mit_lizenz):
    async with AsyncSessionLocal() as db:
        db.add(Leitstelle(name="ABGL Eigene", anrufgruppe="1", status="global",
                          geometry=from_shape(Polygon(_quadrat(-50.2)["coordinates"][0]), srid=4326)))
        await db.commit()
    zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    erg = await _abgleich(client, chef)
    assert erg["neu"] == 0
    assert erg["kollisionen"] == [{"name": "ABGL ILS A", "mit": ["ABGL Eigene"]}]
    assert await _verknuepft() == {}


async def test_zentral_entfernt_wird_hier_entfernt_leerer_katalog_nicht(client, chef, zentrale, mit_lizenz):
    a = zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    b = zentrale.eintrag(name="ABGL ILS B", x=-49.0)
    await _abgleich(client, chef)
    zentrale.leitstellen = [b]
    erg = await _abgleich(client, chef)
    assert erg["entfernt"] == 1 and set(await _verknuepft()) == {b["zentral_id"]}
    assert a["zentral_id"] not in await _verknuepft()

    zentrale.leitstellen = []
    erg = await _abgleich(client, chef)
    assert "leer" in erg["fehler"]
    assert set(await _verknuepft()) == {b["zentral_id"]}


async def test_nicht_erreichbar_aendert_nichts_und_sagt_warum(client, chef, zentrale, mit_lizenz):
    zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    zentrale.status = 404
    erg = await _abgleich(client, chef)
    assert "noch keinen Leitstellen-Katalog" in erg["fehler"]
    assert await _verknuepft() == {}
    r = await client.get("/api/leitstellen/abgleich", headers=h(chef))
    assert r.json()["aktiv"] is True and r.json()["ergebnis"]["fehler"] == erg["fehler"]


async def test_kein_abgleich_auf_dem_hosting_server_selbst(client, chef, zentrale, monkeypatch):
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    r = await client.get("/api/leitstellen/abgleich", headers=h(chef))
    assert r.json()["aktiv"] is False
    assert (await client.post("/api/leitstellen/abgleich", headers=h(chef))).status_code == 409


async def test_einreichen_nur_mit_lizenz(client, chef, zentrale):
    async with AsyncSessionLocal() as db:
        ls = Leitstelle(name="ABGL Eigene", anrufgruppe="1", status="global")
        db.add(ls)
        await db.commit()
    r = await client.post(f"/api/leitstellen/{ls.id}/zentral-einreichen", headers=h(chef))
    assert r.status_code == 502 and "Lizenz" in r.json()["detail"]
    assert zentrale.eingang == []


async def test_einreichen_abgelehnt_dann_freigegeben_wird_verknuepft(client, chef, zentrale, mit_lizenz):
    async with AsyncSessionLocal() as db:
        ls = Leitstelle(name="ABGL Eigene", anrufgruppe="1", status="global",
                        geometry=from_shape(Polygon(_quadrat(-52.0)["coordinates"][0]), srid=4326))
        db.add(ls)
        await db.commit()
    r = await client.post(f"/api/leitstellen/{ls.id}/zentral-einreichen", headers=h(chef))
    assert r.status_code == 200 and r.json()["zentral_einreichung"] == "offen"
    (gesendet,) = zentrale.eingang
    assert gesendet["id"] == str(ls.id) and gesendet["zentral_id"] is None
    assert gesendet["geometry"]["type"] == "Polygon"

    zentrale.einreichungen = [{"herkunft_id": str(ls.id), "status": "rejected", "hinweis": "Gebiet zu groß", "zentral_id": None}]
    zentrale.eintrag(name="ABGL Andere", x=-60.0)
    await _abgleich(client, chef)
    async with AsyncSessionLocal() as db:
        x = await db.get(Leitstelle, ls.id)
        assert (x.zentral_einreichung, x.zentral_hinweis) == ("abgelehnt", "Gebiet zu groß")

    # Freigegeben: im Katalog mit eigener zentraler Kennung — hier verknüpft, nicht gedoppelt.
    zid = uuid.uuid4()
    zentrale.eintrag(name="ABGL Eigene (geprüft)", x=-52.0, anruf="1", zid=zid)
    zentrale.einreichungen = [{"herkunft_id": str(ls.id), "status": "global", "hinweis": None, "zentral_id": str(zid)}]
    erg = await _abgleich(client, chef)
    assert erg["kollisionen"] == [] and erg["neu"] == 0
    hier = await _verknuepft()
    assert hier[str(zid)].id == ls.id
    assert hier[str(zid)].name == "ABGL Eigene (geprüft)"
    assert hier[str(zid)].zentral_einreichung == "erledigt"


# ── Signierte Datenstände (Phase 3) ─────────────────────────────────────


def _schluesselpaar() -> tuple[str, str]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    k = Ed25519PrivateKey.generate()
    return (base64.b64encode(k.private_bytes_raw()).decode(),
            base64.b64encode(k.public_key().public_bytes_raw()).decode())


@pytest.fixture
def signiert(monkeypatch):
    """Der Hersteller hat einen Schlüssel; sein öffentlicher steht im Code dieser Instanz."""
    privat, oeffentlich = _schluesselpaar()
    monkeypatch.setattr(datenstand, "OEFFENTLICHER_SCHLUESSEL_B64", oeffentlich)
    return privat


async def test_signierter_stand_wird_geprueft_und_uebernommen(client, chef, zentrale, mit_lizenz, signiert):
    a = zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    zentrale.stand_privat, zentrale.stand_version = signiert, 7
    erg = await _abgleich(client, chef)
    assert erg["fehler"] is None and erg["neu"] == 1 and erg["stand"] == 7
    assert (await _verknuepft())[a["zentral_id"]].anrufgruppe == "468"
    # Der Katalog wird gar nicht erst gefragt.
    assert [r.url.path for r in zentrale.anfragen] == [lauf.STAND_PFAD]


async def test_fremd_signierter_stand_wird_abgelehnt_ohne_rueckfall(client, chef, zentrale, mit_lizenz, signiert):
    zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    zentrale.stand_privat, _ = _schluesselpaar()
    erg = await _abgleich(client, chef)
    assert erg["fehler"].startswith("Datenstand abgelehnt, nichts übernommen: Signatur ungültig")
    assert await _verknuepft() == {}
    # Kein stilles Ausweichen auf den unsignierten Katalog.
    assert [r.url.path for r in zentrale.anfragen] == [lauf.STAND_PFAD]


async def test_ohne_stand_beim_hosting_server_gilt_der_katalog(client, chef, zentrale, mit_lizenz, signiert):
    # Älterer Hosting-Server oder noch nichts veröffentlicht: 404 auf den Stand.
    zentrale.eintrag(name="ABGL ILS A", x=-50.0)
    erg = await _abgleich(client, chef)
    assert erg["fehler"] is None and erg["neu"] == 1 and erg["stand"] is None
    assert [r.url.path for r in zentrale.anfragen] == [lauf.STAND_PFAD, lauf.KATALOG_PFAD]
