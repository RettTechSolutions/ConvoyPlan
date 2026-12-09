"""OneDrive als Ziel der Kopie außer Haus, angemeldet per Gerätecode.

Microsoft ist gestellt (``httpx.MockTransport``). Zugesagt wird: ``device_code`` und Token
gehen nie im Klartext an den Browser, nur verschlüsselt als Paket, gebunden an Zweck,
Benutzer und Frist — und landen genau einmal in der Auftragsdatei an den Updater.
"""
import base64
import json
import time
from datetime import datetime, timezone
from unittest import mock

import httpx
import pytest

from app.services import crypto, onedrive
from tests.test_offsite_ziele_api import (  # noqa: F401 — Fixtures und Helfer
    CRYPT,
    ZIEL_ID,
    _aendern,
    _an,
    _auftraege,
    _bestaetigung,
    _client,
    _gelesen,
    _kopf,
    _login,
    _spiegel,
    konten,
    pfade,
    post,
    reset_db_engine,
)

DEVICE_CODE = "GERAETECODE-geheim-4711"
ACCESS = "ACCESS-geheim-0815"
REFRESH = "REFRESH-geheim-1234"
DRIVE_ID = "ab12cd34ef567890"


class Microsoft:
    """Gestellte Gegenstelle; ``token`` sagt, was der Token-Endpunkt gerade antwortet."""

    def __init__(self):
        self.token: tuple[int, dict] = (400, {"error": "authorization_pending"})
        self.drive: tuple[int, dict] = (200, {"id": DRIVE_ID, "driveType": "personal",
                                              "owner": {"user": {"displayName": "Erika Muster"}}})
        self.anfragen: list[httpx.Request] = []
        self.user_code = "ABCD-EFGH"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.anfragen.append(request)
        url = str(request.url)
        if url == onedrive.GERAETECODE_URL:
            return httpx.Response(200, json={
                "user_code": self.user_code, "device_code": DEVICE_CODE,
                "verification_uri": "https://microsoft.com/devicelogin", "expires_in": 900, "interval": 5,
                "message": "To sign in …"})
        if url == onedrive.TOKEN_URL:
            return httpx.Response(self.token[0], json=self.token[1])
        if url == onedrive.DRIVE_URL:
            assert request.headers["authorization"] == f"Bearer {ACCESS}"
            return httpx.Response(self.drive[0], json=self.drive[1])
        return httpx.Response(404)


@pytest.fixture
def microsoft(monkeypatch):
    ms = Microsoft()
    monkeypatch.setattr(onedrive, "ONEDRIVE_CLIENT_ID", "test-client")
    monkeypatch.setattr(onedrive, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(ms)))
    return ms


def _fertig_token() -> tuple[int, dict]:
    return 200, {"token_type": "Bearer", "scope": onedrive.SCOPES, "expires_in": 3600,
                 "access_token": ACCESS, "refresh_token": REFRESH}


async def _post(login: str, pfad: str, koerper=None):
    async with _client() as c:
        return await c.post(f"/api/admin/sicherung/offsite/onedrive/{pfad}", json=koerper, headers=_kopf(login))


async def _start(login: str) -> dict:
    r = await _post(login, "start")
    assert r.status_code == 200, r.text
    return r.json()


# ── Pakete ───────────────────────────────────────────────────────────────────

def test_paket_hin_und_zurueck():
    assert crypto.paket_entschluesseln(crypto.paket_verschluesseln({"a": 1}), 60) == {"a": 1}


def test_paket_klartext_geht_nicht_durch():
    with pytest.raises(crypto.UngueltigesPaket):
        crypto.paket_entschluesseln('{"zweck":"onedrive_zugang"}', 60)
    # Ein verschlüsseltes Geheimnis, das kein JSON-Objekt ist, ebenso wenig.
    with pytest.raises(crypto.UngueltigesPaket):
        crypto.paket_entschluesseln(crypto.encrypt_secret("JBSWY3DPEHPK3PXP"), 60)


def test_paket_abgelaufen():
    paket = crypto.paket_verschluesseln({"a": 1})
    with mock.patch("time.time", return_value=time.time() + 120):
        with pytest.raises(crypto.UngueltigesPaket):
            crypto.paket_entschluesseln(paket, 60)


# ── Durch die App ────────────────────────────────────────────────────────────

async def test_leer_heisst_nicht_angeboten(konten, pfade, post, monkeypatch):
    monkeypatch.setattr(onedrive, "ONEDRIVE_CLIENT_ID", "")
    _spiegel(pfade)
    login = _login(konten["admin"])
    assert (await _post(login, "start")).status_code == 404
    assert (await _post(login, "pruefen", {"paket": "x"})).status_code == 404
    async with _client() as c:
        r = await c.get("/api/admin/sicherung", headers=_kopf(login))
    assert r.json()["onedrive_verfuegbar"] is False


async def test_mit_client_id_angeboten(konten, pfade, post, microsoft):
    _spiegel(pfade)
    async with _client() as c:
        r = await c.get("/api/admin/sicherung", headers=_kopf(_login(konten["admin"])))
    assert r.json()["onedrive_verfuegbar"] is True


async def test_start_gibt_code_und_paket_ohne_device_code(konten, microsoft):
    async with _client() as c:
        r = await c.post("/api/admin/sicherung/offsite/onedrive/start", headers=_kopf(_login(konten["admin"])))
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == "no-store"
    d = r.json()
    assert set(d) == {"user_code", "verification_uri", "expires_in", "interval", "paket"}
    assert d["user_code"] == "ABCD-EFGH" and d["interval"] == 5
    assert DEVICE_CODE not in r.text
    [anfrage] = microsoft.anfragen
    form = dict(x.split("=", 1) for x in anfrage.content.decode().split("&"))
    assert form["client_id"] == "test-client" and "Files.ReadWrite.All" in form["scope"].replace("+", " ")


async def test_start_microsoft_nicht_erreichbar(konten, monkeypatch):
    def kaputt(request):
        raise httpx.ConnectError("weg", request=request)

    monkeypatch.setattr(onedrive, "ONEDRIVE_CLIENT_ID", "test-client")
    monkeypatch.setattr(onedrive, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(kaputt)))
    r = await _post(_login(konten["admin"]), "start")
    assert r.status_code == 502 and r.json()["detail"]["meldung"] == onedrive.MELDUNG_FEHLER


async def test_pruefen_wartet(konten, microsoft):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    r = await _post(login, "pruefen", {"paket": paket})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "wartet", "interval": 5}
    form = microsoft.anfragen[-1].content.decode()
    assert f"device_code={DEVICE_CODE}" in form and "grant_type=urn" in form


async def test_pruefen_slow_down_erhoeht_interval(konten, microsoft):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = (400, {"error": "slow_down"})
    d = (await _post(login, "pruefen", {"paket": paket})).json()
    assert d["status"] == "wartet" and d["interval"] == 10
    # Das neue Paket merkt sich den Abstand.
    d2 = (await _post(login, "pruefen", {"paket": d["paket"]})).json()
    assert d2["interval"] == 15


@pytest.mark.parametrize("antwort, status", [
    ({"error": "expired_token"}, "abgelaufen"),
    ({"error": "access_denied"}, "abgelehnt"),
    ({"error": "authorization_declined"}, "abgelehnt"),
    ({"error": "invalid_grant", "error_description": "irgendwas Unerwartetes"}, "fehler"),
])
async def test_pruefen_endzustaende(konten, microsoft, antwort, status):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = (400, antwort)
    r = await _post(login, "pruefen", {"paket": paket})
    assert r.json()["status"] == status
    assert "Unerwartetes" not in r.text


async def test_zustimmung_bei_aadsts65001(konten, microsoft):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = (400, {"error": "invalid_grant", "error_description":
                             "AADSTS65001: The user or administrator has not consented to use the application."})
    d = (await _post(login, "pruefen", {"paket": paket})).json()
    assert d == {"status": "zustimmung", "meldung": onedrive.MELDUNG_ZUSTIMMUNG}


async def test_pruefen_netzfehler(konten, microsoft, monkeypatch):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]

    def kaputt(request):
        raise httpx.ReadTimeout("zu lange", request=request)

    monkeypatch.setattr(onedrive, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(kaputt)))
    d = (await _post(login, "pruefen", {"paket": paket})).json()
    assert d == {"status": "fehler", "meldung": onedrive.MELDUNG_FEHLER}


async def test_pruefen_fertig_ohne_token_in_antwort(konten, microsoft):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = _fertig_token()
    r = await _post(login, "pruefen", {"paket": paket})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["status"] == "fertig" and d["drive_type"] == "personal" and d["konto"] == "Erika Muster"
    for geheim in (REFRESH, ACCESS, DEVICE_CODE):
        assert geheim not in r.text


async def test_pruefen_ohne_laufwerk_fehler(konten, microsoft):
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = _fertig_token()
    microsoft.drive = (404, {"error": {"code": "itemNotFound"}})
    d = (await _post(login, "pruefen", {"paket": paket})).json()
    assert d == {"status": "fehler", "meldung": onedrive.MELDUNG_LAUFWERK}


async def test_paket_unverschluesselt_422(konten, microsoft):
    login = _login(konten["admin"])
    klartext = json.dumps({"zweck": "onedrive_geraet", "user": str(konten["admin"].id),
                           "device_code": DEVICE_CODE})
    r = await _post(login, "pruefen", {"paket": klartext})
    assert r.status_code == 422 and r.json()["detail"]["grund"] == "onedrive_paket"
    assert DEVICE_CODE not in r.text
    assert microsoft.anfragen == []


async def test_paket_anderer_benutzer_422(konten, microsoft):
    paket = (await _start(_login(konten["admin"])))["paket"]
    r = await _post(_login(konten["anderer"]), "pruefen", {"paket": paket})
    assert r.status_code == 422


async def test_geraetepaket_als_zugang_422(konten, pfade, post, microsoft):
    """Zweck vertauscht: ein Gerätepaket ist kein Zugang (und umgekehrt)."""
    _spiegel(pfade)
    login = _login(konten["admin"])
    geraet = (await _start(login))["paket"]
    r = await _anlegen_onedrive(login, geraet)
    assert r.status_code == 422 and r.json()["detail"]["grund"] == "onedrive_paket"
    assert post.gesendet == [] and _auftraege(pfade) == []

    microsoft.token = _fertig_token()
    zugang = (await _post(login, "pruefen", {"paket": geraet})).json()["paket"]
    assert (await _post(login, "pruefen", {"paket": zugang})).status_code == 422


async def _anlegen_onedrive(login: str, paket: str, bestaetigung: str | None = None):
    bestaetigung = bestaetigung or await _bestaetigung(login)
    async with _client() as c:
        return await c.post("/api/admin/sicherung/offsite/ziele", headers=_kopf(login, bestaetigung), json={
            "name": "OneDrive", "art": "onedrive", "loeschen": "server", "aufbewahrung_tage": 30, **CRYPT,
            "onedrive": {"paket": paket}})


async def test_anlegen_mit_onedrive_schreibt_token_in_auftrag(konten, pfade, post, microsoft):
    _spiegel(pfade)
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = _fertig_token()
    zugang = (await _post(login, "pruefen", {"paket": paket})).json()["paket"]
    vorher = datetime.now(timezone.utc)

    r = await _anlegen_onedrive(login, zugang)
    assert r.status_code == 202, r.text
    for geheim in (REFRESH, ACCESS):
        assert geheim not in r.text
        assert all(geheim not in m["html"] and geheim not in m["betreff"] for m in post.gesendet)

    [datei] = _auftraege(pfade)
    f = _gelesen(datei)
    assert f["ziel_art"] == "onedrive"
    assert f["onedrive_client_id"] == "test-client"
    assert f["onedrive_drive_id"] == DRIVE_ID and f["onedrive_drive_type"] == "personal"
    assert "\n" not in f["onedrive_token"]
    token = json.loads(f["onedrive_token"])
    assert token["access_token"] == ACCESS and token["refresh_token"] == REFRESH
    assert token["token_type"] == "Bearer"
    ablauf = datetime.strptime(token["expiry"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    assert 3500 < (ablauf - vorher).total_seconds() < 3700
    # Klartext nur in der Auftragsdatei, dort base64 wie jedes Feld.
    assert json.loads(datei.read_text())["onedrive_token"] == base64.b64encode(f["onedrive_token"].encode()).decode()


async def test_zugang_eines_anderen_benutzers_422(konten, pfade, post, microsoft):
    _spiegel(pfade)
    paket = (await _start(_login(konten["admin"])))["paket"]
    microsoft.token = _fertig_token()
    zugang = (await _post(_login(konten["admin"]), "pruefen", {"paket": paket})).json()["paket"]
    r = await _anlegen_onedrive(_login(konten["anderer"]), zugang)
    assert r.status_code == 422 and _auftraege(pfade) == []


# ── Runde 1 ──────────────────────────────────────────────────────────────────

async def test_access_denied_ohne_zustimmung_ist_zustimmung(konten, microsoft):
    """Fehlende Admin-Zustimmung kommt auch als access_denied — dann nicht „abgelehnt“."""
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = (400, {"error": "access_denied", "error_description":
                             "AADSTS65001: The user or administrator has not consented."})
    assert (await _post(login, "pruefen", {"paket": paket})).json()["status"] == "zustimmung"


async def test_slow_down_verlaengert_die_frist_nicht(konten, microsoft):
    login = _login(konten["admin"])
    t0 = time.time()
    with mock.patch("time.time", return_value=t0):
        paket = (await _start(login))["paket"]
    microsoft.token = (400, {"error": "slow_down"})
    # Kurz vor Ablauf: neues Paket, Fernet-Zeitstempel frisch …
    with mock.patch("time.time", return_value=t0 + onedrive.PAKET_TTL_S - 60):
        d = (await _post(login, "pruefen", {"paket": paket})).json()
    assert d["status"] == "wartet" and d["paket"]
    # … aber die Frist zählt ab dem ersten Ausstellen.
    with mock.patch("time.time", return_value=t0 + onedrive.PAKET_TTL_S + 60):
        r = await _post(login, "pruefen", {"paket": d["paket"]})
    assert r.status_code == 422 and r.json()["detail"]["grund"] == "onedrive_paket"


@pytest.mark.parametrize("code", ["abcd-efgh", "ABCD EFGH", "A" * 33, "<script>"])
async def test_ungueltiger_user_code_fehler(konten, microsoft, code):
    microsoft.user_code = code
    r = await _post(_login(konten["admin"]), "start")
    assert r.status_code == 502 and r.json()["detail"]["meldung"] == onedrive.MELDUNG_FEHLER
    assert DEVICE_CODE not in r.text


async def test_aendern_auf_onedrive_wartet_mit_bestaetigung(konten, pfade, post, microsoft):
    _spiegel(pfade)
    login = _login(konten["admin"])
    paket = (await _start(login))["paket"]
    microsoft.token = _fertig_token()
    zugang = (await _post(login, "pruefen", {"paket": paket})).json()["paket"]
    koerper = {"onedrive": {"paket": zugang}, "loeschen": "server"}

    r = await _aendern(login, None, koerper)
    assert r.status_code == 403
    assert post.gesendet == [] and _auftraege(pfade) == []

    r = await _aendern(login, await _bestaetigung(login), koerper)
    assert r.status_code == 202, r.text
    assert r.json()["wartend"] is True and r.json()["aktiv_ab"]
    for geheim in (REFRESH, ACCESS):
        assert geheim not in r.text
        assert all(geheim not in m["html"] and geheim not in m["betreff"] for m in post.gesendet)
    assert len(_an(post, konten["admin"], konten["anderer"])) == 2
    [datei] = _auftraege(pfade)
    f = _gelesen(datei)
    assert f["art"] == "ziel_aendern" and f["ziel_id"] == ZIEL_ID and f["ziel_art"] == "onedrive"
    assert json.loads(f["onedrive_token"])["refresh_token"] == REFRESH
    assert f["onedrive_drive_id"] == DRIVE_ID and f["aktiv_ab"] == r.json()["aktiv_ab"]
