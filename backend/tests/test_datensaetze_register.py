"""Ein neuer gepflegter Datensatz ist ein Eintrag im Register (services/datensaetze.py).

Phase 4 im Plan: Der Test registriert einen erfundenen zweiten Datensatz und
schickt ihn ganz durch — veröffentlichen, Änderungsliste mit eigenem Schlüssel,
Lizenzprüfung, signierte Auslieferung samt Beilage, Abholen und Prüfen auf der
Instanzseite (`datenstand_abruf`) gegen die echte App. Kein Code außer dem
Registereintrag; bricht das, braucht ein neuer Datensatz mehr als versprochen.
"""
import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app
from app.services import datensaetze, datenstand_abruf
from app.services import datenstand as ds
from tests.aktionsseite_fixtures import client, h, reset_db_engine  # noqa: F401
from tests.test_datenbezug import chef, hosting, signieren  # noqa: F401
from tests.test_datenstand import OEFFENTLICH, PRIVAT, leer  # noqa: F401

RASTPLAETZE = [
    {"platz": "rp-2", "titel": "Autohof Süd", "stellplaetze": 40},
    {"platz": "rp-1", "titel": "Rastanlage Nord", "stellplaetze": 25},
]


@pytest.fixture
def rastplaetze():
    bestand = [dict(e) for e in RASTPLAETZE]

    async def eintraege(_db):
        return [dict(e) for e in bestand]

    async def beilage(_db, instanz):
        # Versucht absichtlich, ein Feld des Stands zu überschreiben.
        return {"hinweis": f"für {instanz}", "version": 999}

    d = datensaetze.registrieren(datensaetze.Datensatz(
        name="test-rastplaetze", label="Rastplätze", eintraege=eintraege,
        schluessel="platz", anzeigename="titel", beilage=beilage,
    ))
    yield bestand
    datensaetze.REGISTER.pop(d.name, None)


@pytest.fixture
def signatur(monkeypatch):
    monkeypatch.setattr(settings, "datenstand_signaturschluessel", PRIVAT)
    monkeypatch.setattr(ds, "OEFFENTLICHER_SCHLUESSEL_B64", OEFFENTLICH)


# ── Register ─────────────────────────────────────────────────────────────


async def _leer(_db):
    return []


@pytest.mark.parametrize("name", ["", "A", "mit leerzeichen", "punkt.name", "x", "../leitstellen"])
def test_ungueltige_namen(name):
    with pytest.raises(ValueError):
        datensaetze.registrieren(datensaetze.Datensatz(name=name, label="X", eintraege=_leer))


def test_kein_name_zweimal():
    with pytest.raises(ValueError, match="schon registriert"):
        datensaetze.registrieren(datensaetze.Datensatz(name="leitstellen", label="X", eintraege=_leer))


def test_leitstellen_sind_registriert():
    d = datensaetze.holen("leitstellen")
    assert d is not None and d.schluessel == "zentral_id" and d.beilage is not None


def test_aenderungsliste_mit_eigenem_schluessel():
    alt = [{"platz": "a", "titel": "Alt"}]
    neu = [{"platz": "a", "titel": "Neu"}, {"platz": "b"}]
    u = ds.unterschiede(alt, neu, "platz", "titel")
    assert u["geaendert"]["namen"] == ["Neu"]
    assert u["neu"]["namen"] == ["b"]  # ohne Anzeigenamen: der Schlüssel


# ── Ganz durch ───────────────────────────────────────────────────────────


async def test_ein_registereintrag_reicht(client, hosting, chef, signatur, signieren, rastplaetze):
    liste = (await client.get("/api/admin/datenstaende", headers=h(chef))).json()
    assert {"name": "test-rastplaetze", "label": "Rastplätze", "version": None} in liste

    u = (await client.post("/api/admin/datenstaende/test-rastplaetze", headers=h(chef))).json()
    assert u["label"] == "Rastplätze" and u["verlauf"][0]["version"] == 1
    assert u["verlauf"][0]["aenderungen"]["neu"]["namen"] == ["Autohof Süd", "Rastanlage Nord"]

    rastplaetze[0]["stellplaetze"] = 45
    u = (await client.post("/api/admin/datenstaende/test-rastplaetze", headers=h(chef))).json()
    assert u["verlauf"][0]["version"] == 2
    assert u["verlauf"][0]["aenderungen"]["geaendert"]["namen"] == ["Autohof Süd"]

    # Instanzseite gegen die echte App: Lizenz, Signatur, eigene Kennung.
    kopf = {datenstand_abruf.KOPF_INSTANZ: "inst-a", "X-ConvoyPlan-Lizenz": signieren()}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as instanz:
        abgeholt = await datenstand_abruf.holen(instanz, "http://test", kopf, "test-rastplaetze")
    assert abgeholt.stand.version == 2
    assert [e["platz"] for e in abgeholt.stand.inhalt["eintraege"]] == ["rp-1", "rp-2"]  # nach Schlüssel
    assert abgeholt.beilage == {"hinweis": "für inst-a"}  # „version" der Beilage überschreibt nichts


async def test_ohne_lizenz_kein_neuer_datensatz(client, hosting, chef, signatur, rastplaetze):
    await client.post("/api/admin/datenstaende/test-rastplaetze", headers=h(chef))
    r = await client.get("/api/daten/test-rastplaetze/stand", headers={datenstand_abruf.KOPF_INSTANZ: "inst-a"})
    assert r.status_code == 403 and "Autohof" not in r.text


async def test_nicht_registriert_ist_404(client, hosting, chef, signieren):
    assert (await client.get("/api/admin/datenstaende/test-gibts-nicht", headers=h(chef))).status_code == 404
    kopf = {datenstand_abruf.KOPF_INSTANZ: "inst-a", "X-ConvoyPlan-Lizenz": signieren()}
    assert (await client.get("/api/daten/test-gibts-nicht/stand", headers=kopf)).status_code == 404
