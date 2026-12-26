"""Bilanz der Aktionsseite: die Rechenregeln, ohne Datenbank und ohne Uhr.

Die Zahlen stehen später groß auf einer öffentlichen Seite. Falsch werden sie
still: eine halb aufgezeichnete Fahrt, ein Nachbarland, das nur mit dem
Pufferstreifen seines Umrisses hineinragt, ein Tag zu wenig in UTC.
"""
from datetime import datetime, timedelta, timezone

from app.services.aktionsseite import Punkt
from app.services.aktionsseite_bilanz import gesamt, kilometer, laender, tage
from app.services.kartengebiet import Land

START = datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc)


def P(minuten: int, lat: float, lon: float) -> Punkt:
    return Punkt(START + timedelta(minutes=minuten), lat, lon)


def PZ(zeit: str) -> Punkt:
    return Punkt(datetime.fromisoformat(zeit), 48.0, 11.0)


def rechteck(name: str, von: float, bis: float) -> Land:
    ring = [[von, 47.0], [bis, 47.0], [bis, 49.0], [von, 49.0], [von, 47.0]]
    return Land(f"europe/{name.lower()}", name, {"type": "Polygon", "coordinates": [ring]})


A = rechteck("A", 10.0, 12.0)
B = rechteck("B", 12.0, 15.0)


def test_kilometer_nimmt_die_vollstaendigere_quelle():
    # „Fahrt aufzeichnen“ ging erst unterwegs an — oder die Seite kam später.
    ganz = [P(0, 48.0, 11.0), P(60, 49.0, 11.0), P(120, 50.0, 11.0)]
    halb = ganz[1:]
    assert kilometer(ganz, halb) == 220
    assert kilometer(halb, ganz) == 220
    assert kilometer([], []) == 0


def test_land_zaehlt_erst_ab_25_km():
    # Ein Zehntelgrad Länge sind hier rund 7,4 km.
    kurz = [P(0, 48.0, 11.0), P(60, 48.0, 12.2)]
    lang = [P(0, 48.0, 11.0), P(60, 48.0, 12.5)]
    assert laender(kurz, [A, B]) == ["A"]
    assert laender(lang, [B, A]) == ["A", "B"]


def test_hin_und_rueckweg_nennt_jedes_land_einmal():
    hin_und_zurueck = [P(0, 48.0, 11.0), P(60, 48.0, 13.0), P(120, 48.1, 11.0)]
    assert laender(hin_und_zurueck, [B, A]) == ["A", "B"]


def test_laender_ohne_strecke():
    assert laender([], [A]) == []
    assert laender([P(0, 48.0, 11.0)], [A]) == []
    # Zwei Punkte am selben Ort sind keine Linie.
    assert laender([P(0, 48.0, 11.0), P(9, 48.0, 11.0)], [A]) == []


def test_tage_nach_berliner_kalender():
    # 23:30 und 00:30 Uhr in Berlin, in UTC derselbe Tag.
    assert tage([PZ("2026-12-26T22:30+00:00"), PZ("2026-12-26T23:30+00:00")]) == 2
    assert tage([]) == 0


def test_gesamt_rechnet_mit_allen_fahrzeugen_und_zaehlt_laender_einmal():
    assert gesamt([
        {"km": 1350, "fahrzeuge": 12, "laender": ["Österreich", "Ungarn"]},
        {"km": 1000, "fahrzeuge": 3, "laender": ["Österreich"]},
    ]) == {"km": 19200, "fahrzeuge": 15, "konvois": 2, "laender": ["Österreich", "Ungarn"]}
