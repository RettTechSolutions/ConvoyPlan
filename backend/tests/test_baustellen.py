"""Autobahnbaustellen und Sperrungen, gegen den Verband geprüft.

Erst die Regeln (Text lesen, Fahrtrichtung, Zeitraum, Stufe) ohne Netz und
Datenbank, dann durch die App: die Prüfung wird an der Route gespeichert, eine
Neuberechnung verwirft sie, und Marschbefehl, Vorlage und Roadbook nennen sie.
Die Meldungstexte sind wörtlich aus der Autobahn-API (Abruf 2026-12-22).
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, Point
from sqlalchemy import delete, select, update

from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import UserOrganization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.services import autobahn
from app.services import baustellen as b
from app.services import marschbefehl_vorlage as vorlage
from app.services import pdf as pdf_svc
from app.services import roadbook as roadbook_svc
from tests.aktionsseite_fixtures import _token, aktion, client, h, reset_db_engine  # noqa: F401

DAUER = [
    "Zeitraum dieser Bauphase:", "Beginn: 10.10.26 um 00:00 Uhr", "Ende: 28.08.27 um 00:00 Uhr",
    "(Ende der Gesamtmaßnahme: 20.05.28)", "",
    "A1: Fehmarn -> Lübeck, zwischen 2.0 km hinter AS Ratekau und 1.5 km vor AS Bad Schwartau", "",
    "Länge: 2.95 km | Maximale Durchfahrtsbreite: 3 m",
]


def _kurz(*zeilen, werte="Länge: 2.24 km | Max. 80 km/h | Maximale Durchfahrtsbreite: 3.75 m"):
    return ["Die Baustelle ist zu folgenden Zeiträumen gültig:", *zeilen, "", "A1: Trier -> Saarbrücken", "", werte]


# ── Text ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("text, erwartet", [
    ("Länge: 2.95 km | Maximale Durchfahrtsbreite: 3 m", (3.0, None)),
    ("Max. 80 km/h | Maximale Durchfahrtsbreite: 3.25 m | zulässiges Gesamtgewicht: 44 t", (3.25, 44.0)),
    # 3,49 t in den Daten meint das 3,5-t-Schild: ein 3,5-t-Fahrzeug darf durch.
    ("Maximale Durchfahrtsbreite: 2.75 m | zulässiges Gesamtgewicht: 3.49 t", (2.75, 3.5)),
    ("Gewichtsbeschränkung max. 16 t bis 31.12.2030", (None, 16.0)),
    ("Länge: konnte nicht ermittelt werden", (None, None)),
])
def test_werte_aus_dem_text(text, erwartet):
    assert b.werte([text]) == erwartet


def test_zeitraum_einer_bauphase_und_der_gesamtmassnahme():
    zeiten, gesamt = b.zeitraeume(DAUER)
    assert zeiten == [(datetime(2026, 10, 10), datetime(2027, 8, 28))]
    assert gesamt == datetime(2028, 5, 21)


@pytest.mark.parametrize("zeile, erwartet", [
    ("22.12.26 von 11:00 bis 14:30 Uhr", [(datetime(2026, 12, 22, 11), datetime(2026, 12, 22, 14, 30))]),
    ("22.12.26 20:00 bis zum 23.12.26 05:00 Uhr.", [(datetime(2026, 12, 22, 20), datetime(2026, 12, 23, 5))]),
    ("01.08.26 00:00 Uhr bis zum 31.12.26 24:00 Uhr.", [(datetime(2026, 8, 1), datetime(2027, 1, 1))]),
    ("Jeden Montag und Dienstag zwischen dem 21.12.26 und dem 28.12.26 von 07:30 bis 15:00 Uhr.",
     [(datetime(2026, 12, t, 7, 30), datetime(2026, 12, t, 15)) for t in (21, 22, 28)]),
    # „bis 00:00" liegt am nächsten Tag, nicht vor dem Beginn.
    ("Jeden Samstag zwischen dem 19.12.26 und dem 24.12.26 von 19:00 bis 00:00 Uhr.",
     [(datetime(2026, 12, 19, 19), datetime(2026, 12, 20))]),
])
def test_kurzfristige_zeitraeume(zeile, erwartet):
    assert b.zeitraeume(_kurz(zeile))[0] == erwartet


def test_ausnahmetage_sind_kein_zeitraum():
    text = _kurz("22.12.26 von 11:00 bis 14:30 Uhr", "Die Baustelle gilt nicht an folgenden Tagen:", "25.12.26, 26.12.26")
    assert len(b.zeitraeume(text)[0]) == 1


@pytest.mark.parametrize("zeile", ["nach Absprache mit der Autobahnmeisterei", "32.13.26 von 11:00 bis 14:30 Uhr"])
def test_eine_unverstandene_zeile_macht_den_ganzen_zeitraum_unklar(zeile):
    assert b.zeitraeume(_kurz("22.12.26 von 11:00 bis 14:30 Uhr", zeile))[0] is None


# ── Stufe ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("breite, gewicht, vb, vg, stufe", [
    (3.0, None, 3.1, 16, "gesperrt"),
    (3.0, None, 3.0, 16, "knapp"),
    (3.1, None, 3.0, 16, "frei"),
    (3.0, None, None, 16, "unbekannt"),
    (10.0, 3.5, 2.5, 16, "gesperrt"),
    (10.0, 3.5, 2.5, None, "unbekannt"),
    (10.0, 3.5, 2.5, 3.5, "frei"),
    # Das Gewicht sperrt auch ohne bekannte Breite.
    (3.0, 3.5, None, 16, "gesperrt"),
])
def test_stufe(breite, gewicht, vb, vg, stufe):
    assert b.stufe(breite, gewicht, vb, vg)[0] == stufe


# ── Lage und Zeit auf der Route ──────────────────────────────────────────────

# Gut 14 km nach Osten bei 50° N, ein Stützpunkt alle ~140 m.
ROUTE = [[10.0 + i * 0.002, 50.0] for i in range(101)]
START = datetime(2027, 1, 15, 8)


def _meldung(coords, text=DAUER, service="roadworks", titel="A1 | Ratekau - Bad Schwartau"):
    return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {"service": service, "title": titel, "description": text}}


def _pruefen(*meldungen, breite=3.05, gewicht=16.0, start=START, coords=ROUTE):
    zeit = (lambda m: start + timedelta(seconds=m / 20)) if start else None
    return b.pruefen(coords, meldungen, breite_m=breite, gewicht_t=gewicht, durchfahrt=zeit,
                     jetzt=datetime(2026, 12, 22, 12))


AUF = ROUTE[20:41]


def test_baustelle_auf_der_strecke_mit_lage_und_teilstrecke():
    (e,) = _pruefen(_meldung(AUF))["eintraege"]
    assert e["stufe"] == "gesperrt" and e["spielraum_m"] == -0.05 and e["breite_m"] == 3.0
    assert e["m"] == pytest.approx(20 * 143, rel=0.02) and e["laenge_m"] == pytest.approx(20 * 143, rel=0.02)
    assert e["linie"][0] == pytest.approx(AUF[0]) and e["linie"][-1] == pytest.approx(AUF[-1])


def test_die_gegenfahrbahn_zaehlt_nicht():
    # Dieselbe Linie rückwärts, und eine 12 m daneben: der Abstand allein trennte sie nicht.
    daneben = [[x, y + 0.00011] for x, y in AUF[::-1]]
    assert _pruefen(_meldung(AUF[::-1]), _meldung(daneben))["eintraege"] == []


def test_querende_autobahn_und_rampenanfang_zaehlen_nicht():
    quer = [[10.05, 49.99 + i * 0.001] for i in range(21)]
    # Verlässt die Fahrbahn nach ~70 m im flachen Winkel und läuft dann 600 m allein.
    rampe = [[10.05, 50.0], [10.051, 50.0]] + [[10.051 + i * 0.001, 50.0 + i * 0.0006] for i in range(1, 9)]
    assert _pruefen(_meldung(quer), _meldung(rampe))["eintraege"] == []


@pytest.mark.parametrize("ende", [10.0403, 10.0406, 10.0407, 10.042])
def test_kurze_baustelle_auf_der_strecke_zaehlt(ende):
    """21 bis 143 m. In den echten Meldungen fielen die mit 43–50 m durch das Abtastraster."""
    assert len(_pruefen(_meldung([[10.04, 50.0], [ende, 50.0]]))["eintraege"]) == 1


def test_die_route_verlaesst_die_autobahn_mitten_in_der_baustelle():
    (e,) = _pruefen(_meldung([[10.1 + i * 0.002, 50.0] for i in range(150)]))["eintraege"]
    assert e["m"] + e["laenge_m"] == pytest.approx(100 * 143, rel=0.02)


def test_gewichtssperre_ohne_richtung_wird_gelb_statt_rot():
    text = ["Gewichtsbeschränkung max. 3,5 t bis 31.12.2030", "Lkw über 3,5t fahren ab."]
    (e,) = _pruefen(_meldung([[10.1, 50.0002], [10.10001, 50.00021]], text, "closure"))["eintraege"]
    assert e["stufe"] == "pruefen" and e["gewicht_t"] == 3.5 and e["linie"] is None
    assert _pruefen(_meldung([[10.1, 50.002], [10.10001, 50.00201]], text, "closure"))["eintraege"] == []


@pytest.mark.parametrize("zeile, da", [
    ("15.01.27 von 08:00 bis 16:00 Uhr", True),
    ("16.01.27 von 08:00 bis 16:00 Uhr", False),
    # Endet eine halbe Stunde vor der Durchfahrt bzw. beginnt zwei danach: Puffer.
    ("15.01.27 von 05:00 bis 07:30 Uhr", True),
    ("15.01.27 von 10:00 bis 16:00 Uhr", True),
    ("15.01.27 von 12:00 bis 16:00 Uhr", False),
])
def test_nur_was_zur_durchfahrt_gilt(zeile, da):
    assert bool(_pruefen(_meldung(AUF, _kurz(zeile)))["eintraege"]) is da


def test_unlesbarer_zeitraum_steht_vorsorglich_da():
    (e,) = _pruefen(_meldung(AUF, _kurz("nach Absprache")))["eintraege"]
    assert e["zeit_unklar"] and b.zeitraum_text(e) == "Zeitraum unklar"


def test_spaetere_bauphase_ist_keine_entwarnung():
    r = _pruefen(_meldung(AUF), start=datetime(2027, 11, 1, 8))
    assert r == {"eintraege": [], "folgephasen": 1}
    assert _pruefen(_meldung(AUF), start=datetime(2028, 6, 1, 8)) == {"eintraege": [], "folgephasen": 0}


def test_ohne_startzeit_steht_alles_da_was_nicht_vorbei_ist():
    vorbei = _kurz("20.12.26 von 08:00 bis 16:00 Uhr")
    kommt = _kurz("06.01.27 von 08:00 bis 11:00 Uhr")
    r = _pruefen(_meldung(AUF, vorbei), _meldung(AUF, kommt), start=None)
    assert [e["gilt_von"] for e in r["eintraege"]] == ["2027-01-06T08:00:00"]


def test_meldung_ohne_werte_und_kaputte_geometrie_stoeren_nicht():
    kaputt = _meldung(AUF)
    kaputt["geometry"] = {"type": "LineString", "coordinates": [None, "x"]}
    assert _pruefen(_meldung(AUF, ["Vollsperrung"]), kaputt, {"type": "Feature"})["eintraege"] == []


@pytest.mark.parametrize("fall", json.loads((Path(__file__).parent / "proben/baustellen_texte.json").read_text()))
def test_texte(fall):
    """Dieselben Fälle prüft `frontend/e2e/autobahnbaustellen.spec.ts`: die Texte stehen zweimal."""
    assert (b.grenze_text(fall), b.zeitraum_text(fall)) == (fall["grenze"], fall["zeitraum"])
    assert b.stufe_text(fall).lower() == fall["stufe_text"].lower()


# ── Sperrungen ───────────────────────────────────────────────────────────────

NACHT = ["Die Baustelle ist zu folgenden Zeiträumen gültig:", "15.01.27 07:00 bis zum 15.01.27 12:00 Uhr.",
         "(Ende der Gesamtmaßnahme: 15.01.27)", ""]
# Verlässt die Route bei km ~7,2 nach Süden; die ersten 300 m liegen auf der Fahrbahn.
RAMPE = [[10.1, 50.0], [10.1042, 50.0], [10.106, 49.9996], [10.1075, 49.999], [10.108, 49.998]]
UEBER_RAMPE = ROUTE[:51] + RAMPE[1:] + [[10.108, 49.99]]


def _sperrung(coords, *zeilen, typ="CLOSURE_ENTRY_EXIT", zeit=NACHT):
    f = _meldung(coords, [*zeit, *zeilen], "closure", "A1 Grunderneuerung")
    f["properties"] |= {"display_type": typ, "subtitle": " Lübeck -> Fehmarn"}
    return f


ABFAHRT = "Von A1: Lübeck -> Fehmarn, zwischen AS Ratekau und AS Sereetz nach Abfahrt von der A1: AS Sereetz"


def test_vollsperrung_in_fahrtrichtung_ist_rot():
    zeile = "A1: Lübeck -> Fehmarn, zwischen AS Ratekau und AS Pansdorf"
    r = _pruefen(_sperrung(AUF, zeile, typ="CLOSURE"), _sperrung(AUF[::-1], zeile, typ="CLOSURE"))
    (e,) = r["eintraege"]
    assert (e["art"], e["stufe"], e["titel"]) == ("sperrung", "gesperrt", "A1 Grunderneuerung · Lübeck → Fehmarn")
    assert e["breite_m"] is None and e["gilt_von"] == "2027-01-15T07:00:00"


def test_gesperrte_abfahrt_trifft_nur_wer_sie_befaehrt():
    """Mit der Regel für Baustellen galten 46 von 168 echten Rampen auch dem Vorbeifahrenden."""
    assert b._Strecke(ROUTE).treffer(np.array(RAMPE)) is not None
    assert _pruefen(_sperrung(RAMPE, ABFAHRT))["eintraege"] == []
    (e,) = _pruefen(_sperrung(RAMPE, ABFAHRT), coords=UEBER_RAMPE)["eintraege"]
    assert (e["art"], e["stufe"]) == ("abfahrt", "gesperrt")


def test_rampe_neben_der_fahrbahn_zaehlt_nicht():
    parallel = [[x, y - 0.0001] for x, y in ROUTE[50:54]]  # 11 m daneben, gleiche Richtung
    assert _pruefen(_sperrung(parallel, "Abfahrt von der A1: AS Sereetz"))["eintraege"] == []


@pytest.mark.parametrize("zeit, start, stufe", [
    ("15.01.27 07:00 bis zum 15.01.27 12:00 Uhr.", START, "gesperrt"),
    # Endet kurz vor bzw. beginnt kurz nach der Durchfahrt: gelb, nicht rot.
    ("15.01.27 02:00 bis zum 15.01.27 07:30 Uhr.", START, "zeit"),
    ("15.01.27 10:00 bis zum 15.01.27 12:00 Uhr.", START, "zeit"),
    ("15.01.27 22:00 bis zum 16.01.27 05:00 Uhr.", START, None),
    ("nach Absprache", START, "zeit"),
    # Ohne Startzeit weiß niemand, ob die Nacht gemeint ist.
    ("15.01.27 07:00 bis zum 15.01.27 12:00 Uhr.", None, "zeit"),
])
def test_rot_nur_zur_durchfahrt_selbst(zeit, start, stufe):
    r = _pruefen(_sperrung(AUF, typ="CLOSURE", zeit=[NACHT[0], zeit, ""]), start=start)
    assert [e["stufe"] for e in r["eintraege"]] == ([stufe] if stufe else [])


@pytest.mark.parametrize("zeile, erwartet", [
    ("Auffahrt auf die A1: AS Osnabrück-Nord (aus Richtung Hasetal)", ("auffahrt", True)),
    ("Von Auffahrt auf die A1: AS Groß Ippener nach A1: Bremen -> Osnabrück", ("auffahrt", True)),
    ("Abfahrt von der A1: AS Sereetz (aus Richtung Bad Schwartau)", ("abfahrt", True)),
    (ABFAHRT, ("abfahrt", True)),
    ("Zufahrtsstraße B1", ("rampe", True)),
    # Als Rampe geführt, als Fahrbahn beschrieben.
    ("A100: Wilmersdorf -> Wedding, zwischen 0.3 km hinter AS Halenseestraße und 0.4 km vor AD Funkturm", ("rampe", False)),
])
def test_art_der_rampe(zeile, erwartet):
    assert b.art(_sperrung(AUF, zeile)["properties"]) == erwartet


def test_uneindeutige_rampe_ist_gelb():
    (e,) = _pruefen(_sperrung(AUF[:2], "A100: Wilmersdorf -> Wedding, zwischen A und B"))["eintraege"]
    assert e["stufe"] == "pruefen" and b.stufe_text(e) == "prüfen – Meldung unklar"


# ── Ausfall der Quelle ───────────────────────────────────────────────────────


async def test_ausgefallene_autobahnen_werden_genannt(monkeypatch):
    async def liste(_client):
        return ["A1", "A2 "]

    async def dienst(_client, road, service, _sem, ausgefallen=None):
        if road.strip() == "A2" and service == "roadworks":
            ausgefallen.append((road.strip(), service))
        return []

    monkeypatch.setattr(autobahn, "_list_roads", liste)
    monkeypatch.setattr(autobahn, "_fetch_service", dienst)
    monkeypatch.setitem(autobahn._cache, "features", None)
    assert (await autobahn.baustellen_stand())[2] == ["A2"]
    monkeypatch.setitem(autobahn._cache, "features", None)


async def test_faellt_alles_aus_ist_das_kein_leeres_ergebnis(monkeypatch):
    async def liste(_client):
        return ["A1"]

    async def dienst(_client, road, service, _sem, ausgefallen=None):
        ausgefallen.append((road, service))
        return []

    monkeypatch.setattr(autobahn, "_list_roads", liste)
    monkeypatch.setattr(autobahn, "_fetch_service", dienst)
    monkeypatch.setitem(autobahn._cache, "features", None)
    with pytest.raises(RuntimeError):
        await autobahn.baustellen_stand()


# ── Ausdruck ─────────────────────────────────────────────────────────────────

PRUEFUNG = {
    "geprueft_at": "2026-12-22T13:05:00+00:00", "breite_m": 3.05, "gewicht_t": 16.0, "ohne_breite": 1,
    "abmarsch": "2027-01-15T08:00:00", "ausgefallen": ["A2"], "folgephasen": 1,
    "eintraege": [
        {"km": 2.9, "m": 2860, "laenge_m": 2860, "breite_m": 3.0, "gewicht_t": None, "stufe": "gesperrt",
         "gilt_von": "2026-10-10T00:00:00", "gilt_bis": "2027-08-28T00:00:00", "zeit_unklar": False},
        {"km": 9.0, "m": 9000, "laenge_m": 500, "breite_m": 3.75, "gewicht_t": None, "stufe": "frei",
         "gilt_von": None, "gilt_bis": None, "zeit_unklar": False},
    ],
}


@pytest.fixture
def gedruckt(monkeypatch):
    texte: list[str] = []
    for name in ("cell", "multi_cell"):
        orig = getattr(pdf_svc._PDF, name)

        def neu(self, w=None, h=None, text="", *a, _orig=orig, **k):
            texte.append(str(text))
            return _orig(self, w, h, text, *a, **k)

        monkeypatch.setattr(pdf_svc._PDF, name, neu)
    return texte


def _drucken(pruefung):
    pdf = pdf_svc._PDF()
    pdf.add_page()
    pdf_svc._baustellen(pdf, pruefung, 180)
    bytes(pdf.output())


def test_marschbefehl_nennt_stelle_stand_und_luecken(gedruckt):
    _drucken(PRUEFUNG)
    alles = "\n".join(gedruckt)
    for text in ("max. 3,00 m breit", "10.10.26 – 27.08.27", "PASST NICHT DURCH", "3,05 m (1 Fahrzeug ohne Breitenangabe)",
                 "1 weitere Baustelle mit", "1 Baustelle mit späterer Bauphase", "ungeprüft: A2", "Stand 22.12.2026 14:05"):
        assert text in alles
    assert "3,75" not in alles


def test_ungeprueft_druckt_nichts_geprueft_ohne_fund_schon(gedruckt):
    _drucken(None)
    assert not any("Baustelle" in t for t in gedruckt)
    _drucken({**PRUEFUNG, "eintraege": []})
    assert any("Keine Sperrung und keine Baustelle mit Breiten- oder Gewichtsangabe" in t for t in gedruckt)


def test_roadbook_und_vorlage():
    route = SimpleNamespace(baustellen=PRUEFUNG)
    (zeile,) = roadbook_svc.hinweis_rows(route)
    assert (zeile.symbol, zeile.text, zeile.stufe) == ("⚒", "Baustelle max. 3,00 m breit", "warnung")
    assert zeile.detail == "10.10.26 – 27.08.27 · auf 2,9 km · PASST NICHT DURCH"
    assert vorlage._baustellen(route) == [{
        "km": "2,9 km", "grenze": "max. 3,00 m breit", "zeitraum": "10.10.26 – 27.08.27", "laenge": "auf 2,9 km",
        "hinweis": "PASST NICHT DURCH", "stand": "22.12.2026 14:05",
    }]
    assert vorlage._baustellen(SimpleNamespace(baustellen=None)) == []


def test_sperrung_im_ausdruck(gedruckt):
    sperre = {"km": 5.0, "m": 5000, "laenge_m": 400, "art": "abfahrt", "stufe": "gesperrt",
              "gilt_von": "2027-01-02T20:00:00", "gilt_bis": "2027-01-03T05:00:00"}
    pruefung = {**PRUEFUNG, "eintraege": [sperre]}
    _drucken(pruefung)
    assert "Abfahrt gesperrt" in gedruckt and any("GESPERRT ZUR DURCHFAHRT" in t for t in gedruckt)
    (zeile,) = roadbook_svc.hinweis_rows(SimpleNamespace(baustellen=pruefung))
    assert (zeile.symbol, zeile.text, zeile.stufe) == ("⊘", "Abfahrt gesperrt", "warnung")


def test_das_symbol_steht_in_der_schrift():
    from fontTools.ttLib import TTFont

    assert ord("⚒") in TTFont(pdf_svc._FONT_REGULAR).getBestCmap()


# ── Durch die App ────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
async def frische_engine():
    await engine.dispose()
    yield


@pytest.fixture
async def konvoi(aktion, monkeypatch):  # noqa: F811
    """Konvoi mit Route, einem 3,05 m breiten Fahrzeug, Halt vor der Baustelle und einem Beobachter."""
    async with AsyncSessionLocal() as db:
        await db.execute(delete(ConvoyVehicle).where(ConvoyVehicle.convoy_id == aktion.convoy_id))
        await db.execute(delete(Waypoint).where(Waypoint.convoy_id == aktion.convoy_id))
        await db.execute(delete(Route).where(Route.convoy_id == aktion.convoy_id))
        await db.execute(update(Convoy).where(Convoy.id == aktion.convoy_id).values(start_time=START))
        besitzer = (await db.execute(select(Convoy.owner_id).where(Convoy.id == aktion.convoy_id))).scalar_one()
        breit = Vehicle(name="WLF", width_cm=305, weight_kg=16000, owner_id=besitzer, org_id=aktion.org_id)
        ohne = Vehicle(name="MTW", weight_kg=3500, owner_id=besitzer, org_id=aktion.org_id)
        beob = User(email=f"bs-{aktion.org_id.hex[:8]}@test.invalid", hashed_password="x")
        db.add_all([breit, ohne, beob])
        await db.flush()
        db.add_all([
            ConvoyVehicle(convoy_id=aktion.convoy_id, vehicle_id=breit.id, position=0),
            ConvoyVehicle(convoy_id=aktion.convoy_id, vehicle_id=ohne.id, position=1),
            UserOrganization(user_id=beob.id, organization_id=aktion.org_id, role="beobachter"),
            Waypoint(convoy_id=aktion.convoy_id, name="Rast", type="stop", hold_duration_min=240,
                     location=from_shape(Point(*ROUTE[10]), srid=4326), order_index=0),
            Route(convoy_id=aktion.convoy_id, geometry=from_shape(LineString(ROUTE), srid=4326),
                  distance_m=14300, duration_s=900),
        ])
        await db.commit()
        aktion.users.append(beob.id)
        aktion.breit = breit.id
        aktion.beobachter = _token(beob.id, beob.token_version, role="beobachter",
                                   org_id=str(aktion.org_id), org_slug="x")
    aktion.meldungen = [_meldung(AUF)]

    async def stand():
        if aktion.meldungen is None:
            raise RuntimeError("aus")
        return aktion.meldungen, datetime(2026, 12, 22, 13, 5, tzinfo=timezone.utc), []

    monkeypatch.setattr(autobahn, "baustellen_stand", stand)
    yield aktion
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Route).where(Route.convoy_id == aktion.convoy_id))
        await db.commit()


async def test_pruefung_wird_gespeichert_und_ausgeliefert(client, konvoi):  # noqa: F811
    pfad = f"/api/convoys/{konvoi.convoy_id}/route"
    assert (await client.get(pfad, headers=h(konvoi.admin))).json()["baustellen"] is None
    r = await client.post(f"{pfad}/baustellen", headers=h(konvoi.admin))
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["breite_m"], d["gewicht_t"], d["ohne_breite"], d["abmarsch"]) == (3.05, 16.0, 1, "2027-01-15T08:00:00")
    assert [e["stufe"] for e in d["eintraege"]] == ["gesperrt"]
    assert (await client.get(pfad, headers=h(konvoi.admin))).json()["baustellen"] == d


async def test_der_halt_davor_verschiebt_die_durchfahrt(client, konvoi):  # noqa: F811
    """Abmarsch 08:00, 4 h Rast davor: um 08:00 ist niemand an der Baustelle, um 12:00 schon."""
    konvoi.meldungen = [_meldung(AUF, _kurz("15.01.27 von 07:00 bis 10:00 Uhr")),
                        _meldung(AUF, _kurz("15.01.27 von 12:00 bis 13:00 Uhr"))]
    r = await client.post(f"/api/convoys/{konvoi.convoy_id}/route/baustellen", headers=h(konvoi.admin))
    assert [e["gilt_von"] for e in r.json()["eintraege"]] == ["2027-01-15T12:00:00"]


async def test_ohne_quelle_502_und_nichts_ueberschrieben(client, konvoi):  # noqa: F811
    pfad = f"/api/convoys/{konvoi.convoy_id}/route"
    vorher = (await client.post(f"{pfad}/baustellen", headers=h(konvoi.admin))).json()
    konvoi.meldungen = None
    assert (await client.post(f"{pfad}/baustellen", headers=h(konvoi.admin))).status_code == 502
    assert (await client.get(pfad, headers=h(konvoi.admin))).json()["baustellen"] == vorher


async def test_beobachter_darf_nicht_pruefen(client, konvoi):  # noqa: F811
    r = await client.post(f"/api/convoys/{konvoi.convoy_id}/route/baustellen", headers=h(konvoi.beobachter))
    assert r.status_code == 403


async def test_breite_am_fahrzeug_speichern(client, konvoi):  # noqa: F811
    r = await client.put(f"/api/vehicles/{konvoi.breit}", headers=h(konvoi.admin), json={"width_cm": 290})
    assert r.status_code == 200 and r.json()["width_cm"] == 290
    r = await client.put(f"/api/vehicles/{konvoi.breit}", headers=h(konvoi.admin), json={"width_cm": 900})
    assert r.status_code == 422
