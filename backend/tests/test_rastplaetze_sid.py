# ruff: noqa: F811 — Fixtures kommen per Import
"""Rastplätze aus dem Stellplatz-Informationsdienst (SID) von Toll Collect.

Regeln in `services/rastplatz_sid.py`, Ausführung in `rastplatz_sid_lauf.py`. Gelesen
wird gegen einen echten Auszug (`proben/sid_statisch_auszug.xml`), nicht gegen einen
Nachbau der Dokumentation: dort fehlten die Kennungen privater Autohöfe (`DE-PR-…`)
und der Tippfehler `parkingOccupanyDetectionType` aus dem DATEX-II-Schema.

Was hier festgehalten wird, ist vor allem die Rücknehmbarkeit: SID-Daten liegen als
eigene Ebene neben dem Eintrag, gehen nur mit Freigabe hinaus und lassen sich ganz
entfernen, ohne Redaktion oder OSM anzufassen — die Nutzungsbedingungen erlauben
Toll Collect die Kündigung jederzeit.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.rastplatz import Rastplatz
from app.models.settings import SystemSetting
from app.schemas.rastplatz import RastplatzDaten
from app.services import datensaetze
from app.services import rastplatz_osm as osm
from app.services import rastplatz_osm_auftrag as auftrag
from app.services import rastplatz_sid as sid
from app.services import rastplatz_sid_lauf as sid_lauf
from app.services.rastplatz_osm_lauf import ImportFehler
from tests.aktionsseite_fixtures import client, h, reset_db_engine  # noqa: F401
from tests.test_datenbezug import chef, hosting  # noqa: F401

PROBE = (Path(__file__).parent / "proben" / "sid_statisch_auszug.xml").read_bytes()


# ── Lesen ────────────────────────────────────────────────────────────────


def test_liest_den_echten_auszug():
    anlagen = {a.sid_ref: a.daten for a in sid.lesen(PROBE)}
    assert set(anlagen) == {"DE-PR-700016", "DE-BB-273804", "DE-BB-364603"}

    bremgarten = anlagen["DE-PR-700016"]
    assert (bremgarten.name, bremgarten.art, bremgarten.stellplaetze_lkw) == ("Autohof Bremgarten", "autohof", 140)
    assert (bremgarten.lat, bremgarten.lon) == (47.9099799, 7.5917921)
    # Nur, was `available` ist: Hotel, Werkstatt, Ladesäule stehen als `notAvailable` drin.
    assert bremgarten.versorgung == ["tanken", "essen", "wc", "dusche"]
    assert bremgarten.hinweis == "gebührenpflichtig"
    assert bremgarten.richtung is None  # die Zufahrt nennt keine Straße
    assert bremgarten.fahrtrichtung_grad is None  # Grad kennt der SID nicht

    dorngrund = anlagen["DE-BB-273804"]
    assert (dorngrund.art, dorngrund.stellplaetze_lkw) == ("parkplatz", 15)
    assert dorngrund.richtung == "A 24 Richtung Dreieck Havelland (A 10)"
    assert dorngrund.hinweis is None and dorngrund.versorgung == []
    assert anlagen["DE-BB-364603"].richtung == "A 10 Richtung Magdeburg / Leipzig"


def _dokument(rumpf: str) -> bytes:
    return (
        '<d2LogicalModel xmlns="http://datex2.eu/schema/2/2_0" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><payloadPublication>'
        f"<genericPublicationExtension><parkingTablePublication><parkingTable>{rumpf}"
        "</parkingTable></parkingTablePublication></genericPublicationExtension></payloadPublication></d2LogicalModel>"
    ).encode()


def _record(ref="DE-BY-123456", name="Musterhausen Ost", lat="48.1", lon="11.5", rest=""):
    return (
        f'<parkingRecord id="{ref}"><parkingName><values><value lang="de">{name}</value></values></parkingName>'
        f"<parkingLocation><pointByCoordinates><pointCoordinates><latitude>{lat}</latitude>"
        f"<longitude>{lon}</longitude></pointCoordinates></pointByCoordinates></parkingLocation>{rest}</parkingRecord>"
    )


def test_unbrauchbare_eintraege_fallen_einzeln_weg():
    anlagen = sid.lesen(_dokument(
        _record()
        + _record(ref="kaputt")  # Kennung nicht im Schema des SID
        + _record(ref="DE-BY-2", name="")  # ohne Name
        + _record(ref="DE-BY-3", lat="x")  # ohne Lage
        + _record(ref="DE-BY-4", lat="91")  # außerhalb
        + _record(name="Doppelt")  # dieselbe Kennung: die erste gilt
    ))
    assert [(a.sid_ref, a.daten.name) for a in anlagen] == [("DE-BY-123456", "Musterhausen Ost")]


def test_rastanlage_bewacht_und_kolonnenparken():
    rest = (
        "<parkingEquipmentOrServiceFacility><parkingEquipmentOrServiceFacility><availability>available</availability>"
        "<serviceFacilityType>restaurant</serviceFacilityType></parkingEquipmentOrServiceFacility>"
        "</parkingEquipmentOrServiceFacility>"
        "<parkingStandardsAndSecurity><parkingSecurity>cctv</parkingSecurity></parkingStandardsAndSecurity>"
        "<parkingUsageScenario><parkingUsageScenario><truckParkingDynamicManagement>queueParking"
        "</truckParkingDynamicManagement></parkingUsageScenario></parkingUsageScenario>"
        "<parkingReservation>mandatory</parkingReservation>"
        "<interUrbanParkingSiteLocation>motorway</interUrbanParkingSiteLocation>"
    )
    (a,) = sid.lesen(_dokument(_record(rest=rest)))
    assert a.daten.art == "rastanlage"
    assert a.daten.versorgung == ["essen", "bewacht"]
    assert a.daten.hinweis == "Reservierung erforderlich; Kolonnen- bzw. Kompaktparken"


def test_beide_zufahrten_in_der_richtung():
    zugang = (
        "<parkingAccess><accessCategory>vehicleEntrance</accessCategory><primaryRoad><roadIdentifier><values>"
        "<value>A9</value></values></roadIdentifier><roadDestination><values><value>{}</value></values>"
        "</roadDestination></primaryRoad></parkingAccess>"
    )
    (a,) = sid.lesen(_dokument(_record(rest=zugang.format("München") + zugang.format("Berlin")
                                       + zugang.format("München"))))
    assert a.daten.richtung == "A 9 Richtung München; A 9 Richtung Berlin"


@pytest.mark.parametrize("roh,grund", [
    (b"kein xml", "kein lesbares XML"),
    (b"<html><body>Anmeldung</body></html>", "kein DATEX-II"),
    (b'<d2LogicalModel xmlns="http://datex2.eu/schema/2/2_0"/>', "keine Parkplatztabelle"),
    # Entitäten löst defusedxml nicht auf — die Antwort kommt aus dem Netz.
    (b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]><d2LogicalModel>&a;</d2LogicalModel>',
     "kein lesbares XML"),
])
def test_was_kein_sid_stand_ist_wird_abgelehnt(roh, grund):
    with pytest.raises(sid.SidFehler, match=grund):
        sid.lesen(roh)


# ── Wirksam: Lücken füllen, Freigabe ─────────────────────────────────────


def _d(name="X", lat=48.0, lon=11.0, **mehr) -> RastplatzDaten:
    return RastplatzDaten(name=name, lat=lat, lon=lon, **mehr)


def test_sid_fuellt_nur_luecken():
    basis = _d(stellplaetze_lkw=30, versorgung=["wc"])
    teil = _d(name="Anderer Name", stellplaetze_lkw=45, richtung="A 9 Richtung München",
              versorgung=["tanken", "wc"], hinweis="gebührenpflichtig").model_dump(mode="json")
    w = sid.wirksam(basis, sid_daten=teil, sid_eigen=False, frei=True)
    # Was schon da ist, bleibt: Name, Lage, Stellplätze der Redaktion/OSM.
    assert (w.name, w.lat, w.stellplaetze_lkw) == ("X", 48.0, 30)
    assert (w.richtung, w.hinweis) == ("A 9 Richtung München", "gebührenpflichtig")
    assert w.versorgung == ["tanken", "wc"]


def test_ohne_freigabe_geht_nichts_vom_sid_hinaus():
    basis = _d()
    teil = _d(richtung="A 9").model_dump(mode="json")
    assert sid.wirksam(basis, sid_daten=teil, sid_eigen=False, frei=False) == basis
    assert sid.wirksam(basis, sid_daten=teil, sid_eigen=True, frei=False) is None
    assert not sid.sid_beteiligt(sid_daten=teil, sid_eigen=True, frei=False)
    assert sid.sid_beteiligt(sid_daten=teil, sid_eigen=False, frei=True)
    assert not sid.sid_beteiligt(sid_daten=None, sid_eigen=False, frei=True)


# ── Planen ───────────────────────────────────────────────────────────────


def _anlage(ref, lat, lon=11.0, name="A", **mehr) -> sid.Anlage:
    return sid.Anlage(sid_ref=ref, daten=_d(name=name, lat=lat, lon=lon, **mehr))


def _eigen(ref, lat, name="A", geaendert=False, **mehr) -> sid.Bestand:
    d = _d(name=name, lat=lat, **mehr)
    stand = _d(name=name + " alt", lat=lat, **mehr) if geaendert else d
    return sid.Bestand(id=f"id-{ref}", daten=d, sid_ref=ref, sid_hash=sid.inhalt_hash(stand),
                       sid_daten=d.model_dump(mode="json"))


def test_haengt_an_den_naechsten_nachbarn():
    """Die Anlagen beider Fahrtrichtungen liegen oft nur wenige hundert Meter auseinander."""
    nord = sid.Bestand(id="nord", daten=_d(name="Nord", lat=48.0))
    sued = sid.Bestand(id="sued", daten=_d(name="Süd", lat=48.0011))  # ~120 m
    plan = sid.planen([_anlage("DE-BY-1", 48.0010), _anlage("DE-BY-2", 48.0001)], [nord, sued])
    assert {(b.id, a.sid_ref) for b, a in plan.angehaengt} == {("sued", "DE-BY-1"), ("nord", "DE-BY-2")}
    assert plan.neu == []


def test_weit_weg_wird_ein_eigener_eintrag():
    plan = sid.planen([_anlage("DE-BY-1", 49.0)], [sid.Bestand(id="x", daten=_d(lat=48.0))])
    assert [a.sid_ref for a in plan.neu] == ["DE-BY-1"] and plan.angehaengt == []


def test_bekannte_kennung_vor_anhaengen():
    """Eine neue Anlage darf einer bekannten ihren Eintrag nicht wegnehmen."""
    bekannt = sid.Bestand(id="b", daten=_d(lat=48.0), sid_ref="DE-BY-1",
                          sid_daten=_d(name="A", lat=48.0).model_dump(mode="json"))
    plan = sid.planen([_anlage("DE-BY-9", 48.0), _anlage("DE-BY-1", 48.0)], [bekannt])
    assert plan.unveraendert == 1
    assert [a.sid_ref for a in plan.neu] == ["DE-BY-9"]


def test_aktualisiert_unveraendert_von_hand():
    bestand = [_eigen("DE-BY-1", 48.0), _eigen("DE-BY-2", 48.1), _eigen("DE-BY-3", 48.2, geaendert=True)]
    plan = sid.planen([_anlage("DE-BY-1", 48.0), _anlage("DE-BY-2", 48.1, stellplaetze_lkw=9),
                       _anlage("DE-BY-3", 48.2, stellplaetze_lkw=9)], bestand)
    assert plan.unveraendert == 1
    assert [b.sid_ref for b, _ in plan.aktualisieren] == ["DE-BY-2"]
    assert [b.sid_ref for b in plan.von_hand] == ["DE-BY-3"]


def test_verschwundenes_wird_entfernt_oder_geloest():
    angehaengt = sid.Bestand(id="osm", daten=_d(lat=48.3), sid_ref="DE-BY-4",
                             sid_daten=_d(lat=48.3).model_dump(mode="json"))
    bestand = [_eigen("DE-BY-1", 48.0), _eigen("DE-BY-2", 48.1), _eigen("DE-BY-3", 48.2, geaendert=True), angehaengt]
    plan = sid.planen([_anlage("DE-BY-1", 48.0), _anlage("DE-BY-5", 49.0)], bestand)
    assert [b.sid_ref for b in plan.entfernen] == ["DE-BY-2"]
    assert [b.sid_ref for b in plan.loesen] == ["DE-BY-4"]  # der OSM-Eintrag bleibt
    assert [b.sid_ref for b in plan.von_hand] == ["DE-BY-3"]


def test_verdaechtig_kleine_antwort_entfernt_nichts():
    bestand = [_eigen(f"DE-BY-{i}", 48 + i / 10) for i in range(10)]
    plan = sid.planen([_anlage("DE-BY-0", 48.0)], bestand)
    assert plan.entfernen_ausgesetzt and plan.entfernen == [] and plan.loesen == []


# ── Durch die App ────────────────────────────────────────────────────────

URL = "https://mobilithek.invalid/subscription/1/clientPullService?subscriptionID=1"


@pytest.fixture(autouse=True)
async def leer(reset_db_engine):  # noqa: F811
    async def weg():
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Rastplatz))
            await db.execute(delete(SystemSetting).where(
                SystemSetting.key.in_([auftrag.SCHLUESSEL, sid_lauf.FREIGABE_SCHLUESSEL,
                                        "rastplaetze.abgleich"])))
            await db.commit()
    await weg()
    yield
    await weg()


@pytest.fixture
def mobilithek(monkeypatch):
    """Die Mobilithek, gestellt: liefert `antwort` aus; Zertifikat und Adresse gesetzt."""
    zustand = {"antwort": httpx.Response(200, content=PROBE), "aufrufe": []}

    def bearbeiten(request: httpx.Request) -> httpx.Response:
        zustand["aufrufe"].append(str(request.url))
        return zustand["antwort"]

    monkeypatch.setattr(settings, "sid_statisch_url", URL)
    monkeypatch.setattr(sid_lauf, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(bearbeiten)))
    return zustand


async def _import(client, chef, art, status=202):  # noqa: F811
    r = await client.post(f"/api/admin/rastplaetze/sid/{art}", headers=h(chef))
    assert r.status_code == status, r.text
    if status != 202:
        return r.json()
    assert r.json()["quelle"] == "sid"
    for _ in range(500):
        a = (await client.get("/api/admin/rastplaetze/osm/auftrag", headers=h(chef))).json()
        if a["zustand"] != "laeuft":
            assert a["id"] == r.json()["id"]
            return a
        await asyncio.sleep(0.02)
    raise AssertionError("Auftrag wurde nicht fertig")


async def _bestand() -> dict[str, Rastplatz]:
    async with AsyncSessionLocal() as db:
        return {r.name: r for r in (await db.execute(select(Rastplatz))).scalars().all()}


async def _stand() -> dict[str, dict]:
    async with AsyncSessionLocal() as db:
        inhalt = await datensaetze.inhalt(db, datensaetze.RASTPLAETZE)
    return {e["name"]: e for e in inhalt["eintraege"]}


async def _osm_eintrag(name, lat, lon, **mehr) -> None:
    d = RastplatzDaten(name=name, lat=lat, lon=lon, **mehr)
    async with AsyncSessionLocal() as db:
        db.add(Rastplatz(**d.model_dump(), quelle="osm", osm_ref=f"way/{abs(hash(name)) % 10**6}", osm_land="DE",
                         osm_hash=osm.inhalt_hash(d)))
        await db.commit()


async def test_vorschau_schreibt_nichts_uebernahme_schon(client, chef, hosting, mobilithek):
    # Neben Dorngrund Süd liegt schon ein OSM-Eintrag (~40 m): dort wird angehängt.
    await _osm_eintrag("Rastplatz Dorngrund", 53.2637, 12.1440, versorgung=["wc"])

    a = await _import(client, chef, "vorschau")
    assert a["zustand"] == "fertig"
    e = a["ergebnis"]
    assert e["neu"]["anzahl"] == 2 and e["angehaengt"]["namen"] == ["Dorngrund Süd → Rastplatz Dorngrund"]
    assert set(await _bestand()) == {"Rastplatz Dorngrund"}
    assert mobilithek["aufrufe"] == [URL]

    a = await _import(client, chef, "uebernehmen")
    assert a["zustand"] == "fertig"
    bestand = await _bestand()
    assert set(bestand) == {"Rastplatz Dorngrund", "Autohof Bremgarten", "Jühnsdorfer Heide"}
    osm_zeile = bestand["Rastplatz Dorngrund"]
    # Der OSM-Eintrag selbst bleibt unverändert — der nächste OSM-Import sieht keine Handänderung.
    assert osm_zeile.sid_ref == "DE-BB-273804" and osm_zeile.sid_hash is None
    assert osm_zeile.stellplaetze_lkw is None and osm_zeile.quelle == "osm"
    assert osm.inhalt_hash(RastplatzDaten.model_validate(osm_zeile, from_attributes=True)) == osm_zeile.osm_hash
    assert osm_zeile.sid_daten["stellplaetze_lkw"] == 15
    eigen = bestand["Autohof Bremgarten"]
    assert eigen.sid_eigen and eigen.quelle == "redaktion" and eigen.stellplaetze_lkw == 140

    # Noch einmal: nichts zu tun.
    a = await _import(client, chef, "vorschau")
    assert a["ergebnis"]["unveraendert"] == 3


async def test_freigabe_entscheidet_ueber_den_datenstand(client, chef, hosting, mobilithek):
    await _osm_eintrag("Rastplatz Dorngrund", 53.2637, 12.1440, versorgung=["wc"])
    await _import(client, chef, "uebernehmen")

    stand = await _stand()
    assert set(stand) == {"Rastplatz Dorngrund"}  # ohne Freigabe: nur OSM, ohne SID-Teil
    assert stand["Rastplatz Dorngrund"]["stellplaetze_lkw"] is None
    assert "quelle_sid" not in stand["Rastplatz Dorngrund"]

    r = await client.put("/api/admin/rastplaetze/sid/freigabe", json={"freigegeben": True}, headers=h(chef))
    assert r.status_code == 200 and r.json()["freigegeben"] and r.json()["eigene"] == 2
    assert r.json()["angehaengt"] == 1

    stand = await _stand()
    assert set(stand) == {"Rastplatz Dorngrund", "Autohof Bremgarten", "Jühnsdorfer Heide"}
    dorngrund = stand["Rastplatz Dorngrund"]
    assert dorngrund["quelle"] == "osm" and dorngrund["quelle_sid"] is True
    assert dorngrund["stellplaetze_lkw"] == 15 and dorngrund["richtung"] == "A 24 Richtung Dreieck Havelland (A 10)"
    assert dorngrund["versorgung"] == ["wc"]
    # Ältere Instanzen kennen nur 'redaktion' und 'osm' — ein dritter Wert verwürfe ihren Stand.
    assert stand["Autohof Bremgarten"]["quelle"] == "redaktion" and stand["Autohof Bremgarten"]["quelle_sid"]
    assert not {"sid_ref", "sid_daten", "sid_hash"} & set(dorngrund)


async def test_alles_entfernen_laesst_osm_und_redaktion_stehen(client, chef, hosting, mobilithek):
    await _osm_eintrag("Rastplatz Dorngrund", 53.2637, 12.1440)
    async with AsyncSessionLocal() as db:
        db.add(Rastplatz(name="Redaktion", lat=50.0, lon=10.0))
        await db.commit()
    await _import(client, chef, "uebernehmen")
    await client.put("/api/admin/rastplaetze/sid/freigabe", json={"freigegeben": True}, headers=h(chef))
    vorher = await _stand()

    r = await client.post("/api/admin/rastplaetze/sid/entfernen", headers=h(chef))
    assert r.status_code == 200
    assert (r.json()["eigene"], r.json()["angehaengt"], r.json()["freigegeben"]) == (0, 0, False)
    bestand = await _bestand()
    assert set(bestand) == {"Rastplatz Dorngrund", "Redaktion"}
    assert bestand["Rastplatz Dorngrund"].sid_ref is None and bestand["Rastplatz Dorngrund"].sid_daten is None
    assert set(await _stand()) == {"Rastplatz Dorngrund", "Redaktion"} and len(vorher) == 4

    async with AsyncSessionLocal() as db:
        aktionen = [z.detail.get("aktion") for z in (await db.execute(select(AuditLog).where(
            AuditLog.action == "admin.rastplatz.geaendert"))).scalars().all()]
    assert {"sid_import_gestartet", "sid_import", "sid_freigegeben", "sid_entfernt"} <= set(aktionen)


@pytest.mark.parametrize("antwort,grund", [
    (httpx.Response(403), "abgelehnt (HTTP 403)"),
    (httpx.Response(204), "keinen Stand im Puffer"),
    (httpx.Response(200, content=b"<html>Wartung</html>"), "kein DATEX-II"),
])
async def test_fehler_uebernimmt_nichts(client, chef, hosting, mobilithek, antwort, grund):
    mobilithek["antwort"] = antwort
    a = await _import(client, chef, "uebernehmen")
    assert a["zustand"] == "fehler" and grund in a["fehler"] and "nichts übernommen" in a["fehler"]
    assert await _bestand() == {}


async def test_ohne_abonnement_und_selbst_gehostet(client, chef, mobilithek, monkeypatch):
    # Selbst gehostet: gepflegt wird zentral.
    assert (await client.get("/api/admin/rastplaetze/sid", headers=h(chef))).status_code == 409
    assert (await client.post("/api/admin/rastplaetze/sid/vorschau", headers=h(chef))).status_code == 409
    assert mobilithek["aufrufe"] == []


async def test_ohne_abonnement_auf_dem_hosting_server(client, chef, hosting, mobilithek, monkeypatch):
    monkeypatch.setattr(settings, "sid_statisch_url", "")
    stand = (await client.get("/api/admin/rastplaetze/sid", headers=h(chef))).json()
    assert stand["eingerichtet"] is False and "Toll Collect" in stand["quelle"]
    r = await client.post("/api/admin/rastplaetze/sid/vorschau", headers=h(chef))
    assert r.status_code == 409 and "SID_STATISCH_URL" in r.json()["detail"]
    with pytest.raises(ImportFehler, match="SID_STATISCH_URL"):
        await sid_lauf.holen()


async def test_osm_und_sid_laufen_nicht_gleichzeitig(client, chef, hosting, mobilithek, monkeypatch):
    frei = asyncio.Event()
    echt = sid_lauf.holen

    async def haengt(client=None):
        await frei.wait()
        return await echt(client)

    monkeypatch.setattr(sid_lauf, "holen", haengt)
    r = await client.post("/api/admin/rastplaetze/sid/vorschau", headers=h(chef))
    assert r.status_code == 202
    osm_r = await client.post("/api/admin/rastplaetze/osm/vorschau", json={"land": "DE"}, headers=h(chef))
    assert osm_r.status_code == 409 and "Stellplatz-Informationsdienst" in osm_r.json()["detail"]
    weg = await client.post("/api/admin/rastplaetze/sid/entfernen", headers=h(chef))
    assert weg.status_code == 409
    frei.set()
    for _ in range(200):
        a = (await client.get("/api/admin/rastplaetze/osm/auftrag", headers=h(chef))).json()
        if a["zustand"] != "laeuft":
            break
        await asyncio.sleep(0.02)
    assert a["zustand"] == "fertig" and a["quelle"] == "sid"


async def test_instanz_nennt_die_quelle_aus_dem_stand():
    """Selbst gehostet steht `quelle_sid` im Spiegel; die SID-Spalten bleiben leer."""
    from app.schemas.rastplatz import RastplatzEintrag
    from app.services import rastplatz_abgleich

    e = RastplatzEintrag.model_validate({"id": "00000000-0000-0000-0000-000000000001", "name": "Autohof",
                                         "lat": 48.0, "lon": 11.0, "quelle_sid": True})
    # Eine ältere Instanz liest denselben Eintrag ohne das Feld — und ohne Fehler.
    alt = RastplatzEintrag.model_validate({"id": str(e.id), "name": "Autohof", "lat": 48.0, "lon": 11.0})
    assert alt.quelle_sid is False
    async with AsyncSessionLocal() as db:
        await rastplatz_abgleich.ersetzen(db, [e])
        await db.commit()
        (r,) = (await db.execute(select(Rastplatz))).scalars().all()
    assert r.quelle_sid is True and r.sid_ref is None


# ── Instanz ohne Lizenz: SID-Anteile verschwinden aus dem Spiegel ─────────


GRAD_JE_KM = 1 / 74.4  # bei 48° Breite, wie in test_rastplaetze.py
OST = [[11.0 + i * GRAD_JE_KM, 48.0] for i in range(101)]


@pytest.fixture
def lizenz(monkeypatch):
    """Gültigkeit der Lizenz dieser Instanz, gestellt; `zustand["gueltig"]` umschalten."""
    from types import SimpleNamespace

    from app.services import instance

    zustand = {"gueltig": False}

    async def aktuelle_lizenz(db):
        return SimpleNamespace(valid=zustand["gueltig"])

    monkeypatch.setattr(instance, "aktuelle_lizenz", aktuelle_lizenz)
    return zustand


async def _spiegel(ergebnis: dict | None = None):
    """Ein Spiegel wie nach einem Abgleich: ein Eintrag mit SID-Anteil, einer ohne."""
    import json

    from app.schemas.rastplatz import RastplatzEintrag
    from app.services import rastplatz_abgleich

    eintraege = [
        RastplatzEintrag.model_validate({"id": "00000000-0000-0000-0000-00000000000a", "name": "Mit SID",
                                         "lat": 48.0027, "lon": 11.0 + 50 * GRAD_JE_KM, "quelle_sid": True}),
        RastplatzEintrag.model_validate({"id": "00000000-0000-0000-0000-00000000000b", "name": "Ohne SID",
                                         "lat": 48.0027, "lon": 11.0 + 52 * GRAD_JE_KM}),
    ]
    async with AsyncSessionLocal() as db:
        await rastplatz_abgleich.ersetzen(db, eintraege)
        db.add(SystemSetting(key=rastplatz_abgleich.ERGEBNIS_SCHLUESSEL,
                             value=json.dumps(ergebnis or {"stand": 7, "anzahl": 2, "fehler": None})))
        await db.commit()


async def _namen() -> set[str]:
    async with AsyncSessionLocal() as db:
        return set((await db.execute(select(Rastplatz.name))).scalars().all())


async def test_ohne_lizenz_werden_sid_eintraege_geloescht_und_der_stand_vergessen(lizenz):
    from app.services import rastplatz_abgleich

    await _spiegel()
    async with AsyncSessionLocal() as db:
        assert await rastplatz_abgleich.sid_bereinigen(db) == 1
    assert await _namen() == {"Ohne SID"}
    async with AsyncSessionLocal() as db:
        ergebnis = await rastplatz_abgleich.letztes_ergebnis(db)
    # Vergessen, damit eine neue Lizenz den vollständigen Stand wieder holt.
    assert ergebnis["stand"] is None and ergebnis["anzahl"] == 1 and ergebnis["sid_entfernt"] == 1


async def test_mit_lizenz_bleibt_der_spiegel(lizenz):
    from app.services import rastplatz_abgleich

    lizenz["gueltig"] = True
    await _spiegel()
    async with AsyncSessionLocal() as db:
        assert await rastplatz_abgleich.sid_bereinigen(db) == 0
        assert (await rastplatz_abgleich.letztes_ergebnis(db))["stand"] == 7
    assert await _namen() == {"Mit SID", "Ohne SID"}


async def test_die_schleife_raeumt_auch_ohne_zentralen_server(lizenz, monkeypatch):
    from app.services import rastplatz_abgleich

    monkeypatch.setattr(settings, "central_url", "")
    await _spiegel()
    await rastplatz_abgleich.einmal(AsyncSessionLocal)
    assert await _namen() == {"Ohne SID"}


async def test_auf_dem_hosting_server_raeumt_die_schleife_nichts(lizenz, hosting):  # noqa: F811
    from app.services import rastplatz_abgleich

    await _spiegel()
    await rastplatz_abgleich.einmal(AsyncSessionLocal)
    assert await _namen() == {"Mit SID", "Ohne SID"}


async def test_ohne_lizenz_schon_vor_dem_loeschen_nicht_mehr_gelesen(client, chef, lizenz):  # noqa: F811
    """Die Schleife läuft täglich; bis dahin blenden Planung und Portal die Einträge aus."""
    from types import SimpleNamespace

    from app.api.routes import routing as routing_routes

    await _spiegel()

    async def empfohlen() -> set[str]:
        analyse = {"duration_halts": [{"stop_km": 60, "kind": "tech"}]}
        async with AsyncSessionLocal() as db:
            await routing_routes._rastplaetze_anhaengen(db, SimpleNamespace(id="k", convoy_vehicles=[]),
                                                        analyse, OST)
        return {v["name"] for v in analyse["duration_halts"][0]["rastplaetze"]}

    async def im_portal() -> set[str]:
        r = await client.get("/api/admin/rastplaetze", headers=h(chef))
        return {e["name"] for e in r.json()["eintraege"]}

    assert await empfohlen() == {"Ohne SID"}
    assert await im_portal() == {"Ohne SID"}
    lizenz["gueltig"] = True
    assert await empfohlen() == {"Mit SID", "Ohne SID"}
    assert await im_portal() == {"Mit SID", "Ohne SID"}
    assert await _namen() == {"Mit SID", "Ohne SID"}  # gelöscht hat nur die Schleife
