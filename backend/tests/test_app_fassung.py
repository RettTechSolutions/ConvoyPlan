"""Neueste Fassung der Begleit-App: welche die Instanz nennt, und dass eine Störung nichts kaputtmacht."""

from datetime import UTC, datetime

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import app_fassung
from app.services.app_fassung import FEHLER_TTL_S, TTL_S, Quelle, auswahl

JETZT = datetime(2026, 12, 30, 12, tzinfo=UTC)
FRUEHER = "2026-12-30T11:00:00Z"
SPAETER = "2026-12-30T13:00:00Z"


def e(build, ab=FRUEHER, **mehr):
    return {"build": build, "version": "1.0.1", "ab": ab, **mehr}


def test_der_hoechste_build_dessen_zeit_erreicht_ist():
    roh = {"ios": {"beta": [e(212, SPAETER), e(209), e(210)]}}
    assert auswahl(roh, "ios", JETZT) == {"build": 210, "version": "1.0.1", "wo": "beta", "apple_id": None}
    assert auswahl(roh, "android", JETZT) is None


def test_mit_store_eintrag_kommt_kein_beta_build_mehr():
    roh = {"ios": {"beta": [e(230)], "store": [e(220, apple_id="6470000000")]}}
    assert auswahl(roh, "ios", JETZT) == {
        "build": 220, "version": "1.0.1", "wo": "store", "apple_id": "6470000000",
    }
    # Auch nicht, solange der Store-Build noch geprüft wird.
    assert auswahl({"ios": {"beta": [e(230)], "store": [e(220, SPAETER)]}}, "ios", JETZT) is None


@pytest.mark.parametrize("kaputt", [
    None, 7, {}, e("212"), e(True), e(0), e(2**31), e(212, "gestern"), e(212, "2026-12-30T11:00:00"),
    {**e(212), "version": "1.0<b>"}, {**e(212), "version": ""}, {**e(212), "ab": None},
])
def test_unbrauchbares_wird_uebergangen(kaputt):
    assert auswahl({"ios": {"beta": [kaputt, e(209)]}}, "ios", JETZT)["build"] == 209


def test_die_apple_kennung_sind_nur_ziffern():
    assert auswahl({"ios": {"store": [e(1, apple_id="1/../x")]}}, "ios", JETZT)["apple_id"] is None


@pytest.mark.parametrize("roh", [None, [], "x", {"ios": []}, {"ios": {"beta": {}}}, {"ios": {"beta": []}}])
def test_ohne_brauchbare_datei_nichts(roh):
    assert auswahl(roh, "ios", JETZT) is None


async def test_eine_stoerung_laesst_den_letzten_stand_stehen():
    zeit, antworten, anfragen = [0.0], [], []

    def antwort(req):
        anfragen.append(req)
        return antworten.pop(0)

    q = Quelle("https://beispiel.invalid/c.json", uhr=lambda: zeit[0], transport=httpx.MockTransport(antwort))
    antworten.append(httpx.Response(200, json={"ios": {}}))
    assert await q.stand() == {"ios": {}}
    assert await q.stand() == {"ios": {}}
    assert len(anfragen) == 1

    zeit[0] = TTL_S + 1
    antworten.append(httpx.Response(500))
    assert await q.stand() == {"ios": {}}
    assert await q.stand() == {"ios": {}}
    assert len(anfragen) == 2

    zeit[0] += FEHLER_TTL_S + 1
    antworten.append(httpx.Response(404))
    assert await q.stand() is None


async def test_endpunkt_ohne_anmeldung(monkeypatch):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={
        "ios": {"beta": [e(210)]}, "android": {"beta": [e(3001, "2999-01-01T00:00:00Z")]},
    }))
    monkeypatch.setattr(app_fassung, "quelle", Quelle("https://beispiel.invalid/c.json", transport=transport))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        antwort = await client.get("/api/version/app")
    assert antwort.status_code == 200
    assert antwort.json() == {
        "ios": {"build": 210, "version": "1.0.1", "wo": "beta", "apple_id": None}, "android": None,
    }


async def test_abgeschaltet_kommt_nichts():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        antwort = await client.get("/api/version/app")
    assert antwort.json() == {"ios": None, "android": None}
