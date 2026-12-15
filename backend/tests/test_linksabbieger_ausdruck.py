"""Linksabbieger im Marschbefehl (PDF und Word-Vorlage) und im Roadbook."""
from types import SimpleNamespace

import pytest

from app.services import marschbefehl_vorlage as vorlage
from app.services import pdf as pdf_svc
from app.services import roadbook as roadbook_svc

STELLE = {"km": 4.1, "m": 4100, "lat": 47.9569, "lon": 10.86201,
          "strasse": "B 17", "von_strasse": "St 2055", "stufe": "offen"}
GEMIEDEN = {**STELLE, "km": 9.8, "m": 9800, "strasse": "", "stufe": "nicht_umfahrbar"}


@pytest.fixture
def gedruckt(monkeypatch):
    texte: list[str] = []
    orig_cell, orig_multi = pdf_svc._PDF.cell, pdf_svc._PDF.multi_cell

    def _cell(self, w=None, h=None, text="", *a, **k):
        texte.append(str(text))
        return orig_cell(self, w, h, text, *a, **k)

    def _multi_cell(self, w, h=None, text="", *a, **k):
        texte.append(str(text))
        return orig_multi(self, w, h, text, *a, **k)

    monkeypatch.setattr(pdf_svc._PDF, "cell", _cell)
    monkeypatch.setattr(pdf_svc._PDF, "multi_cell", _multi_cell)
    return texte


def _drucken(eintraege):
    pdf = pdf_svc._PDF()
    pdf.add_page()
    pdf_svc._linksabbieger(pdf, eintraege, 180)
    bytes(pdf.output())


def test_marschbefehl_nennt_die_stelle(gedruckt):
    _drucken([STELLE, GEMIEDEN])
    assert "Linksabbiegen über Gegenverkehr auf B 17" in gedruckt
    assert "4,1 km" in gedruckt
    assert "Linksabbiegen über Gegenverkehr" in gedruckt
    assert "ließ sich nicht umfahren" in gedruckt


@pytest.mark.parametrize("eintraege", [[], None])
def test_marschbefehl_ohne_stellen_druckt_nichts(gedruckt, eintraege):
    _drucken(eintraege)
    # Kopf- und Fußzeile der Seite druckt das PDF selbst; vom Abschnitt steht nichts da.
    assert not any("Gegenverkehr" in t or "Abbiegespur" in t for t in gedruckt)


def test_roadbook_setzt_die_stelle_als_hinweiszeile():
    route = SimpleNamespace(
        linksabbieger=[GEMIEDEN, STELLE],
        durchfahrtsverbote=[{"km": 6.0, "m": 6000, "art": "zufahrt", "wert": "private", "stufe": "betroffen"}],
    )
    zeilen = roadbook_svc.hinweis_rows(route)
    assert [(z.symbol, z.text, z.detail) for z in zeilen] == [
        ("↰", "Linksabbiegen über Gegenverkehr auf B 17", "von St 2055"),
        ("⊘", "Privatweg", ""),
        ("↰", "Linksabbiegen über Gegenverkehr", "von St 2055 · ließ sich nicht umfahren"),
    ]
    assert {z.stufe for z in zeilen if z.symbol == "↰"} == {"warnung"}


def test_das_symbol_steht_in_der_schrift():
    from fontTools.ttLib import TTFont

    assert ord("↰") in TTFont(pdf_svc._FONT_REGULAR).getBestCmap()


def test_vorlage_kennt_die_liste():
    liste = next(li for li in vorlage.LISTEN if li.name == "linksabbieger")
    assert [f.name for f in liste.felder] == ["km", "text", "hinweis"]
    beispiel = vorlage.beispiel_kontext()["linksabbieger"]
    assert beispiel and set(beispiel[0]) == {"km", "text", "hinweis"}


def test_vorlage_liest_die_route():
    route = SimpleNamespace(linksabbieger=[STELLE, GEMIEDEN])
    werte = vorlage._linksabbieger(route)
    assert werte == [
        {"km": "4,1 km", "text": "Linksabbiegen über Gegenverkehr auf B 17", "hinweis": ""},
        {"km": "9,8 km", "text": "Linksabbiegen über Gegenverkehr", "hinweis": "ließ sich nicht umfahren"},
    ]
    assert vorlage._linksabbieger(SimpleNamespace(linksabbieger=None)) == []


def test_langer_strassenname_bleibt_in_seiner_spalte(monkeypatch):
    """Ohne Ref steht der Name; ein langer bricht um, statt in „Hinweis“ zu laufen."""
    lang = {**STELLE, "strasse": "Staatsstraße zwischen Unterdießen und Fuchstal-Leeder über den Römerkessel"}
    breiten: list[tuple[float, str]] = []
    orig = pdf_svc._PDF.cell

    def _cell(self, w=None, h=None, text="", *a, **k):
        breiten.append((self.get_string_width(str(text)), w, str(text)))
        return orig(self, w, h, text, *a, **k)

    monkeypatch.setattr(pdf_svc._PDF, "cell", _cell)
    _drucken([lang])
    for breite, w, text in breiten:
        if w:
            assert breite <= w + 0.01, text
