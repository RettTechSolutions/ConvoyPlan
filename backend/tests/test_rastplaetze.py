"""Rastplätze für Großfahrzeuge — der erste gepflegte Datensatz nach den Leitstellen.

Die Zusagen:

- **Empfohlen wird nur vor dem fälligen Punkt** (früher ist zulässig, später nie),
  an der Strecke, erreichbar in Fahrtrichtung, und nicht, wo der längste Wagen
  nicht hinpasst. Was für den Verband reicht, steht vorn.
- **Gepflegt wird nur auf dem Hosting-Server**; eine selbst gehostete Instanz
  sieht ihren Spiegel nur lesend.
- **Hinaus geht nur der veröffentlichte, signierte Stand**, und die Instanz
  ersetzt ihren Spiegel damit ganz — oder, bei jedem Fehler, gar nicht.
- **Ohne Lizenz oder ohne Prüfschlüssel im Code wird nicht einmal gefragt.**
"""
import base64
import uuid
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import delete, select

from app.api.routes import routing as routing_routes
from app.config import settings
from app.database import AsyncSessionLocal
from app.models.datenstand import Datenstand
from app.models.rastplatz import Rastplatz
from app.models.settings import SystemSetting
from app.services import datenstand as ds
from app.services import leitstellen_abgleich_lauf as lauf
from app.services import rastplatz_abgleich as abgleich
from app.services import rastplatz_empfehlung as rp
from tests.aktionsseite_fixtures import client, h, reset_db_engine  # noqa: F401
from tests.test_datenbezug import chef, hosting, signieren  # noqa: F401
from tests.test_datenstand import OEFFENTLICH, PRIVAT

# ── Die Regel, ohne Datenbank ────────────────────────────────────────────
#
# Eine Strecke genau nach Osten auf 48° N, 100 km lang. 1 km ≈ 0,013436° Länge.
GRAD_JE_KM = 1 / (111.32 * 0.66913)
OST = [[11.0 + i * GRAD_JE_KM, 48.0] for i in range(101)]


def _platz(km: float, name: str, *, quer_m: float = 300, **mehr) -> rp.Platz:
    return rp.Platz(id=name, name=name, lat=48.0 + quer_m / 111_320, lon=11.0 + km * GRAD_JE_KM, **mehr)


def _namen(treffer: list[dict]) -> list[str]:
    return [t["name"] for t in treffer]


def test_nur_vor_dem_faelligen_punkt_und_im_vorlauf():
    plaetze = [_platz(45, "davor"), _platz(70, "dahinter"), _platz(20, "zu früh"), _platz(59.5, "knapp davor")]
    treffer = rp.fuer_halt(rp.Strecke(OST), 60, plaetze, fahrzeuge=4)
    assert _namen(treffer) == ["knapp davor", "davor"]
    assert treffer[1]["vor_km"] == pytest.approx(15, abs=0.3)
    assert treffer[1]["km"] == pytest.approx(45, abs=0.3)


def test_nur_an_der_strecke():
    plaetze = [_platz(50, "neben der Ausfahrt", quer_m=2500), _platz(50, "im Nachbarort", quer_m=5000)]
    treffer = rp.fuer_halt(rp.Strecke(OST), 60, plaetze, fahrzeuge=4)
    assert _namen(treffer) == ["neben der Ausfahrt"]
    assert treffer[0]["abstand_m"] == pytest.approx(2500, abs=30)


def test_rastanlage_auf_der_gegenseite_faellt_weg():
    plaetze = [
        _platz(50, "Richtung Ost", fahrtrichtung_grad=90),
        _platz(51, "Richtung West", fahrtrichtung_grad=270),
        _platz(52, "beidseitig"),
    ]
    assert _namen(rp.fuer_halt(rp.Strecke(OST), 60, plaetze, fahrzeuge=4)) == ["beidseitig", "Richtung Ost"]
    # Zurück nach Westen gilt das Umgekehrte.
    west = list(reversed(OST))
    assert "Richtung West" in _namen(rp.fuer_halt(rp.Strecke(west), 60, plaetze, fahrzeuge=4))
    assert "Richtung Ost" not in _namen(rp.fuer_halt(rp.Strecke(west), 60, plaetze, fahrzeuge=4))


def test_zu_kurz_fuer_den_laengsten_faellt_weg_unbekannt_bleibt():
    plaetze = [_platz(50, "kurz", max_laenge_m=12), _platz(51, "lang", max_laenge_m=25), _platz(52, "unbekannt")]
    assert _namen(rp.fuer_halt(rp.Strecke(OST), 60, plaetze, fahrzeuge=4, laengster_m=16.5)) == ["unbekannt", "lang"]
    assert len(rp.fuer_halt(rp.Strecke(OST), 60, plaetze, fahrzeuge=4, laengster_m=None)) == 3


def test_was_reicht_steht_vorn_hoechstens_drei():
    plaetze = [
        _platz(58, "nah, zu klein", stellplaetze_lkw=3),
        _platz(55, "unbekannt"),
        _platz(50, "reicht", stellplaetze_lkw=12),
        _platz(45, "reicht auch", stellplaetze_lkw=40),
    ]
    treffer = rp.fuer_halt(rp.Strecke(OST), 60, plaetze, fahrzeuge=8)
    assert _namen(treffer) == ["unbekannt", "reicht", "reicht auch"]
    assert [t["reicht"] for t in treffer] == [None, True, True]
    assert len(rp.fuer_halt(rp.Strecke(OST), 60, plaetze[:1], fahrzeuge=8)) == 1  # zu klein: bewertet, nicht weg


def test_anhaengen_gibt_jedem_halt_seine_liste():
    halte = [{"stop_km": 30}, {"stop_km": 90}]
    rp.anhaengen(halte, OST, [_platz(25, "A"), _platz(85, "B")], fahrzeuge=2)
    assert [_namen(h["rastplaetze"]) for h in halte] == [["A"], ["B"]]
    halte = [{"stop_km": 30}]
    rp.anhaengen(halte, OST, [], fahrzeuge=2)
    assert halte[0]["rastplaetze"] == []


def test_bbox_umfasst_den_korridor():
    min_lat, min_lon, max_lat, max_lon = rp.bbox(OST)
    assert min_lat < 48.0 - 0.02 and max_lat > 48.0 + 0.02
    assert min_lon < 11.0 and max_lon > OST[-1][0]
    assert rp.bbox([]) is None


# ── Datenbank und App ────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def leer(reset_db_engine):  # noqa: F811
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Rastplatz))
            await db.execute(delete(Datenstand).where(Datenstand.datensatz == "rastplaetze"))
            await db.execute(delete(SystemSetting).where(SystemSetting.key == abgleich.ERGEBNIS_SCHLUESSEL))
            await db.commit()
    await weg()
    yield
    await weg()


AUTOHOF = {"name": "Autohof Süd", "lat": 48.0027, "lon": 11.6, "art": "autohof", "stellplaetze_lkw": 40,
           "versorgung": ["wc", "tanken", "dusche"], "richtung": None}


async def test_pflege_nur_auf_dem_hosting_server(client, chef, hosting):
    r = await client.post("/api/admin/rastplaetze", json=AUTOHOF, headers=h(chef))
    assert r.status_code == 201
    neu = r.json()
    assert neu["versorgung"] == ["tanken", "wc", "dusche"]  # feste Reihenfolge
    r = await client.put(f"/api/admin/rastplaetze/{neu['id']}", json={**AUTOHOF, "stellplaetze_lkw": 45}, headers=h(chef))
    assert r.json()["stellplaetze_lkw"] == 45
    liste = (await client.get("/api/admin/rastplaetze", headers=h(chef))).json()
    assert liste["pflege"] is True and [e["name"] for e in liste["eintraege"]] == ["Autohof Süd"]
    assert (await client.delete(f"/api/admin/rastplaetze/{neu['id']}", headers=h(chef))).status_code == 204


async def test_ungueltiges_wird_abgewiesen(client, chef, hosting):
    for kaputt in ({**AUTOHOF, "lat": 91}, {**AUTOHOF, "versorgung": ["sauna"]}, {**AUTOHOF, "name": "  "},
                   {**AUTOHOF, "fahrtrichtung_grad": 360}, {**AUTOHOF, "art": "hotel"}):
        assert (await client.post("/api/admin/rastplaetze", json=kaputt, headers=h(chef))).status_code == 422


async def test_selbst_gehostet_nur_lesen(client, chef):
    assert (await client.post("/api/admin/rastplaetze", json=AUTOHOF, headers=h(chef))).status_code == 409
    assert (await client.post("/api/admin/rastplaetze/import", json={"features": []}, headers=h(chef))).status_code == 409
    liste = (await client.get("/api/admin/rastplaetze", headers=h(chef))).json()
    assert liste["pflege"] is False


async def test_nur_superadmin(client, hosting):
    assert (await client.get("/api/admin/rastplaetze")).status_code in (401, 403)


def _punkt(lon, lat, **props):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props}


async def test_import_wiederholbar_mit_osm_tags(client, chef, hosting):
    features = [
        _punkt(11.6, 48.0027, name="Autohof Süd", art="autohof", stellplaetze_lkw=40),
        _punkt(11.7, 48.1, tags={"name": "Rastanlage Nord", "highway": "services", "capacity:hgv": "25",
                                 "toilets": "yes", "fuel": "yes"}),
        _punkt(11.6005, 48.0028, name="Autohof Süd (doppelt)"),
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]}, "properties": {"name": "Linie"}},
        _punkt(11.8, 48.2),  # ohne Namen
    ]
    r = (await client.post("/api/admin/rastplaetze/import", json={"features": features}, headers=h(chef))).json()
    assert r == {"angelegt": 2, "doppelt": ["Autohof Süd (doppelt)"], "ungueltig": ["Linie", "#5"]}
    nord = next(e for e in (await client.get("/api/admin/rastplaetze", headers=h(chef))).json()["eintraege"]
                if e["name"] == "Rastanlage Nord")
    assert nord["art"] == "rastanlage" and nord["stellplaetze_lkw"] == 25 and nord["versorgung"] == ["tanken", "wc"]
    # Noch einmal: nichts Neues, nichts überschrieben.
    r = (await client.post("/api/admin/rastplaetze/import", json={"features": features[:2]}, headers=h(chef))).json()
    assert r["angelegt"] == 0 and len(r["doppelt"]) == 2


# ── Ganz durch: veröffentlichen, signiert abholen, übernehmen ────────────


@pytest.fixture
def signatur(monkeypatch):
    monkeypatch.setattr(settings, "datenstand_signaturschluessel", PRIVAT)
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", OEFFENTLICH)


async def _instanz_id() -> str:
    from app.services.instance import get_or_create_instance_id

    async with AsyncSessionLocal() as db:
        return await get_or_create_instance_id(db)


async def _bestand() -> dict[str, Rastplatz]:
    async with AsyncSessionLocal() as db:
        return {r.name: r for r in (await db.execute(select(Rastplatz))).scalars().all()}


class Zentrale:
    """Der Hosting-Server, gestellt mit der Antwort, die die echte App vorher gab."""

    def __init__(self):
        self.antwort: tuple[int, dict] = (404, {"detail": "Not Found"})
        self.anfragen: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.anfragen.append(request)
        status, body = self.antwort
        return httpx.Response(status, json=body)


@pytest.fixture
async def instanz(monkeypatch, signieren):  # noqa: F811
    """Diese Installation als selbst gehostete Instanz mit gültiger, gebundener Lizenz."""
    z = Zentrale()
    schluessel = signieren(await _instanz_id())
    monkeypatch.setattr(settings, "central_url", "https://zentrale.test")
    monkeypatch.setattr(settings, "license_key", schluessel)
    monkeypatch.setattr(lauf, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(z.handler)))
    z.schluessel = schluessel
    return z


async def _veroeffentlichen(client, chef, monkeypatch, eintraege: list[dict], instanz_kopf: dict) -> dict:  # noqa: F811
    """Als Hosting-Server: Bestand anlegen, veröffentlichen, für die Instanz ausliefern lassen."""
    monkeypatch.setattr(settings, "instance_mode", "hosting")
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Rastplatz))
        await db.commit()
    for e in eintraege:
        assert (await client.post("/api/admin/rastplaetze", json=e, headers=h(chef))).status_code == 201
    assert (await client.post("/api/admin/datenstaende/rastplaetze", headers=h(chef))).status_code == 200
    r = await client.get("/api/daten/rastplaetze/stand", headers=instanz_kopf)
    assert r.status_code == 200, r.text
    monkeypatch.setattr(settings, "instance_mode", "selfhost")
    return r.json()


async def test_veroeffentlicht_abgeholt_und_ganz_ersetzt(client, chef, monkeypatch, signatur, instanz):
    kopf = {lauf.KOPF_INSTANZ: await _instanz_id(), lauf.KOPF_LIZENZ: instanz.schluessel}
    nord = {**AUTOHOF, "name": "Rastanlage Nord", "lat": 48.1, "stellplaetze_lkw": 25}
    instanz.antwort = (200, await _veroeffentlichen(client, chef, monkeypatch, [AUTOHOF, nord], kopf))
    zentral = await _bestand()

    # Der Spiegel der Instanz hat einen veralteten Eintrag; er verschwindet.
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Rastplatz))
        db.add(Rastplatz(name="Veraltet", lat=47.0, lon=10.0))
        await db.commit()

    r = (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).json()
    assert r["abgleich"]["fehler"] is None and r["abgleich"]["stand"] == 1 and r["abgleich"]["anzahl"] == 2
    assert r["pflege"] is False
    bestand = await _bestand()
    assert set(bestand) == {"Autohof Süd", "Rastanlage Nord"}
    assert bestand["Autohof Süd"].id == zentral["Autohof Süd"].id  # Kennung vom Hosting-Server
    assert [q.url.path for q in instanz.anfragen] == ["/api/daten/rastplaetze/stand"]

    # Gleiche Version: nichts zu tun, nichts angefasst.
    async with AsyncSessionLocal() as db:
        db.add(Rastplatz(name="Bleibt bis zum nächsten Stand", lat=47.0, lon=10.0))
        await db.commit()
    r = (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).json()
    assert r["abgleich"]["fehler"] is None and r["abgleich"]["uebernommen"] is False
    assert "Bleibt bis zum nächsten Stand" in await _bestand()


async def test_veraenderter_stand_wird_abgelehnt_und_nichts_ersetzt(client, chef, monkeypatch, signatur, instanz):
    kopf = {lauf.KOPF_INSTANZ: await _instanz_id(), lauf.KOPF_LIZENZ: instanz.schluessel}
    antwort = await _veroeffentlichen(client, chef, monkeypatch, [AUTOHOF], kopf)
    # Jemand dazwischen erhöht die Stellplätze: Hash und Signatur passen nicht mehr.
    roh = ds.entpacken(base64.b64decode(antwort["inhalt"])).replace(b'"stellplaetze_lkw":40', b'"stellplaetze_lkw":400')
    antwort["inhalt"] = base64.b64encode(ds.packen(roh)).decode()
    instanz.antwort = (200, antwort)
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Rastplatz))
        db.add(Rastplatz(name="Bisheriger Spiegel", lat=47.0, lon=10.0))
        await db.commit()
    r = (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).json()
    assert r["abgleich"]["fehler"].startswith("Datenstand abgelehnt, nichts übernommen")
    assert set(await _bestand()) == {"Bisheriger Spiegel"}


async def test_ungueltiger_eintrag_verwirft_den_ganzen_stand():
    gut = {"id": str(uuid.uuid4()), **AUTOHOF}
    with pytest.raises(abgleich.AbgleichFehler, match="ungültiger Eintrag"):
        abgleich.eintraege_pruefen([gut, {**gut, "id": str(uuid.uuid4()), "lat": 200}])
    with pytest.raises(abgleich.AbgleichFehler, match="doppelte Kennung"):
        abgleich.eintraege_pruefen([gut, gut])
    # Unbekannte Felder einer neueren Zentrale stören nicht.
    assert abgleich.eintraege_pruefen([{**gut, "neues_feld": 1}])[0].name == "Autohof Süd"


async def test_ohne_lizenz_wird_nicht_gefragt(client, chef, monkeypatch, signatur, instanz):
    monkeypatch.setattr(settings, "license_key", "")
    r = (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).json()
    assert "Lizenz" in r["abgleich"]["fehler"]
    assert instanz.anfragen == []


async def test_ohne_pruefschluessel_im_code_kein_unsignierter_weg(client, chef, monkeypatch, instanz):
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", "")
    r = (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).json()
    assert "Update" in r["abgleich"]["fehler"]
    assert instanz.anfragen == []


async def test_noch_nichts_veroeffentlicht_laesst_den_spiegel_stehen(client, chef, signatur, instanz):
    async with AsyncSessionLocal() as db:
        db.add(Rastplatz(name="Bisheriger Spiegel", lat=47.0, lon=10.0))
        await db.commit()
    r = (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).json()
    assert "noch keine Rastplätze" in r["abgleich"]["fehler"]
    assert set(await _bestand()) == {"Bisheriger Spiegel"}


async def test_kein_abgleich_auf_dem_hosting_server(client, chef, hosting, instanz):
    assert (await client.post("/api/admin/rastplaetze/abgleich", headers=h(chef))).status_code == 409


# ── In der Halte-Empfehlung ──────────────────────────────────────────────


async def test_halte_empfehlung_bekommt_rastplaetze_aus_der_datenbank():
    async with AsyncSessionLocal() as db:
        db.add(Rastplatz(name="Autohof km 50", lat=48.0027, lon=11.0 + 50 * GRAD_JE_KM, art="autohof",
                         stellplaetze_lkw=10, versorgung=["tanken"]))
        db.add(Rastplatz(name="Weit weg", lat=52.0, lon=13.0))
        await db.commit()
        convoy = SimpleNamespace(id="k", convoy_vehicles=[
            SimpleNamespace(vehicle=SimpleNamespace(length_cm=1650)),
            SimpleNamespace(vehicle=SimpleNamespace(length_cm=None)),
        ])
        analyse = {"duration_halts": [{"stop_km": 60, "kind": "tech"}]}
        await routing_routes._rastplaetze_anhaengen(db, convoy, analyse, OST)
    (vorschlag,) = analyse["duration_halts"][0]["rastplaetze"]
    assert vorschlag["name"] == "Autohof km 50" and vorschlag["reicht"] is True
    assert vorschlag["vor_km"] == pytest.approx(10, abs=0.3) and vorschlag["versorgung"] == ["tanken"]
