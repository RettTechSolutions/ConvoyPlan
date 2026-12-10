"""WhatsApp Cloud API: der Draht, gegen ``httpx.MockTransport``."""
import asyncio
import hashlib
import logging
import hmac
import json

import httpx
import pytest

from app.config import settings
from app.services import crypto
from app.services.whatsapp import (
    MEDIEN_MAX_BYTES,
    WhatsAppApi,
    WhatsAppFehler,
    signatur_gueltig,
)

TOKEN = "EAAGsecretTOKEN123"
PID = "1055550001"
NUMMER = "4915112345678"


def test_signatur_gueltig():
    k = b'{"a":1}'
    gut = "sha256=" + hmac.new(b"geheim", k, hashlib.sha256).hexdigest()
    assert signatur_gueltig(k, gut, "geheim") is True
    assert signatur_gueltig(k, gut.upper().replace("SHA256=", "sha256="), "geheim") is True
    assert signatur_gueltig(k, "sha256=" + "0" * 64, "geheim") is False
    assert signatur_gueltig(k, gut, "anderes") is False
    assert signatur_gueltig(k, None, "geheim") is False
    assert signatur_gueltig(k, gut.removeprefix("sha256="), "geheim") is False
    assert signatur_gueltig(k, "sha256=zz", "geheim") is False
    assert signatur_gueltig(k, "sha256=é", "geheim") is False
    assert signatur_gueltig(k, gut, "") is False


async def test_text_sendet_richtig():
    gesehen = {}

    def h(r: httpx.Request):
        gesehen["r"] = r
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    api = WhatsAppApi(TOKEN, PID, httpx.MockTransport(h))
    await api.text(NUMMER, "Hallo")
    r = gesehen["r"]
    assert r.method == "POST"
    assert r.url.path == f"/v26.0/{PID}/messages"
    assert r.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(r.content) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": NUMMER,
        "type": "text",
        "text": {"body": "Hallo", "preview_url": False},
    }


async def test_nummer():
    def h(r: httpx.Request):
        assert r.url.path == f"/v26.0/{PID}"
        assert r.url.params["fields"] == "display_phone_number,verified_name,quality_rating"
        return httpx.Response(200, json={"display_phone_number": "+49 1", "id": PID})

    assert (await WhatsAppApi(TOKEN, PID, httpx.MockTransport(h)).nummer())["display_phone_number"] == "+49 1"


def _medien(url, groesse=10, body=b"x" * 10, mime="image/jpeg", folge=None):
    aufrufe = []

    def h(r: httpx.Request):
        aufrufe.append(r)
        if r.url.path.endswith("/M1"):
            d = {"url": url, "mime_type": mime, "id": "M1"}
            if groesse is not None:
                d["file_size"] = groesse
            return httpx.Response(200, json=d)
        return folge(r) if folge else httpx.Response(200, content=body)

    return WhatsAppApi(TOKEN, PID, httpx.MockTransport(h)), aufrufe


async def test_medium_laedt():
    api, aufrufe = _medien("https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1")
    daten, mime = await api.medium("M1")
    assert (daten, mime) == (b"x" * 10, "image/jpeg")
    assert aufrufe[1].headers["authorization"] == f"Bearer {TOKEN}"


async def test_medium_unterhosts_erlaubt():
    for host in ("scontent.xx.fbcdn.net", "mmg.whatsapp.net"):
        api, _ = _medien(f"https://{host}/v/t1/x")
        assert (await api.medium("M1"))[0] == b"x" * 10


async def test_medium_zu_gross():
    api, aufrufe = _medien("https://lookaside.fbsbx.com/a", groesse=MEDIEN_MAX_BYTES + 1)
    with pytest.raises(WhatsAppFehler):
        await api.medium("M1")
    assert len(aufrufe) == 1


async def test_medium_ohne_groesse_abgelehnt():
    api, aufrufe = _medien("https://lookaside.fbsbx.com/a", groesse=None)
    with pytest.raises(WhatsAppFehler):
        await api.medium("M1")
    assert len(aufrufe) == 1


async def test_medium_luegt_bei_groesse(monkeypatch):
    monkeypatch.setattr("app.services.whatsapp.MEDIEN_MAX_BYTES", 100)
    api, _ = _medien("https://lookaside.fbsbx.com/a", groesse=10, body=b"x" * 101)
    with pytest.raises(WhatsAppFehler):
        await api.medium("M1")


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/a",
        "https://lookaside.fbsbx.com.evil.com/a",
        "https://evilfbcdn.net/a",
        "https://evil-whatsapp.net/a",
        "http://lookaside.fbsbx.com/a",
        "https://lookaside.fbsbx.com:8443/a",
        "https://user:pw@lookaside.fbsbx.com/a",
        "https://sub.lookaside.fbsbx.com/a",
        "ftp://lookaside.fbsbx.com/a",
        "",
    ],
)
async def test_medium_fremder_host(url):
    api, aufrufe = _medien(url)
    with pytest.raises(WhatsAppFehler) as e:
        await api.medium("M1")
    assert len(aufrufe) == 1
    assert TOKEN not in str(e.value)


async def test_medium_weiterleitung_ist_fehler():
    # Eine Weiterleitung wird nicht verfolgt: Sie führte mit dem Token im Kopf an
    # einen beliebigen Host.
    def folge(r: httpx.Request):
        if r.url.host == "evil.example":
            return httpx.Response(200, content=b"x" * 10)
        return httpx.Response(302, headers={"location": "https://evil.example/x"})

    api, aufrufe = _medien("https://lookaside.fbsbx.com/a", folge=folge)
    with pytest.raises(WhatsAppFehler) as e:
        await api.medium("M1")
    assert e.value.code == 302
    assert [r.url.host for r in aufrufe] == ["graph.facebook.com", "lookaside.fbsbx.com"]
    assert not any(r.url.host == "evil.example" for r in aufrufe)


@pytest.mark.parametrize("kennung", ["١٢٣", "M１", "M1/../x", "M1?x=1", ""])
async def test_medium_kennung_nur_ascii(kennung):
    api, aufrufe = _medien("https://lookaside.fbsbx.com/a")
    with pytest.raises(WhatsAppFehler) as e:
        await api.medium(kennung)
    assert e.value.code == 400
    assert aufrufe == []


@pytest.mark.parametrize(
    "ausnahme", [httpx.InvalidURL("ungültig: https://graph.facebook.com/x"), httpx.StreamClosed()]
)
async def test_httpx_fehler_ausserhalb_von_httperror_werden_whatsappfehler(ausnahme):
    # ``InvalidURL`` und ``StreamError`` erben nicht von ``httpx.HTTPError``.
    assert not isinstance(ausnahme, httpx.HTTPError)

    def h(r):
        raise ausnahme

    api = WhatsAppApi(TOKEN, PID, httpx.MockTransport(h))
    with pytest.raises(WhatsAppFehler) as e:
        await api.text(NUMMER, "x")
    assert e.value.code == 0
    assert e.value.beschreibung == type(ausnahme).__name__
    assert "graph.facebook" not in str(e.value) and e.value.__cause__ is None

    def beim_laden(r):
        raise ausnahme

    api, _ = _medien("https://lookaside.fbsbx.com/a", folge=beim_laden)
    with pytest.raises(WhatsAppFehler) as e:
        await api.medium("M1")
    assert e.value.code == 0


async def test_medium_gesamtfrist(monkeypatch):
    # ``read`` gilt je Lesevorgang; ein tröpfelnder Strom endet trotzdem.
    monkeypatch.setattr("app.services.whatsapp.MEDIEN_GESAMT_S", 0.2)

    class Troepfeln(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.05)
                yield b"x"

    api, _ = _medien("https://lookaside.fbsbx.com/a", folge=lambda r: httpx.Response(200, stream=Troepfeln()))
    with pytest.raises(WhatsAppFehler) as e:
        await api.medium("M1")
    assert (e.value.code, e.value.beschreibung) == (0, "Zeitüberschreitung")


async def test_fehler_ohne_token():
    def h(r):
        return httpx.Response(401, json={"error": {"message": "Invalid OAuth access token", "code": 190}})

    api = WhatsAppApi(TOKEN, PID, httpx.MockTransport(h))
    with pytest.raises(WhatsAppFehler) as e:
        await api.text(NUMMER, "x")
    assert e.value.code == 190
    assert "Invalid OAuth" in e.value.beschreibung
    assert TOKEN not in str(e.value) and NUMMER not in str(e.value) and "graph.facebook" not in str(e.value)


async def test_netzfehler_ohne_token():
    def h(r):
        raise httpx.ConnectError(f"boom {r.url} {r.headers['authorization']}")

    api = WhatsAppApi(TOKEN, PID, httpx.MockTransport(h))
    with pytest.raises(WhatsAppFehler) as e:
        await api.text(NUMMER, "x")
    assert e.value.code == 0
    assert TOKEN not in str(e.value) and NUMMER not in str(e.value) and PID not in str(e.value)
    assert e.value.__cause__ is None


async def test_fehler_ohne_json():
    api = WhatsAppApi(TOKEN, PID, httpx.MockTransport(lambda r: httpx.Response(502, text="<html>")))
    with pytest.raises(WhatsAppFehler) as e:
        await api.nummer()
    assert e.value.code == 502


def test_kennung_hash_stabil_und_zweckgebunden(monkeypatch):
    a = crypto.kennung_hash("4915112345678", "wa-nummer")
    assert a == crypto.kennung_hash("4915112345678", "wa-nummer")
    assert len(a) == 64 and int(a, 16) >= 0
    assert a != crypto.kennung_hash("4915112345678", "anderer-zweck")
    assert a != crypto.kennung_hash("4915112345679", "wa-nummer")
    assert "4915112345678" not in a
    monkeypatch.setattr(settings, "mfa_encryption_key", "")
    monkeypatch.setattr(settings, "jwt_secret", "x" * 40)
    b = crypto.kennung_hash("4915112345678", "wa-nummer")
    monkeypatch.setattr(settings, "jwt_secret", "y" * 40)
    assert b != crypto.kennung_hash("4915112345678", "wa-nummer")


def test_ohne_eigenen_schluessel_warnt_es_einmal(monkeypatch, caplog):
    # ``kennung_hash`` läuft in der WhatsApp-Schleife je Zeile alle 5 s.
    monkeypatch.setattr(settings, "mfa_encryption_key", "")
    monkeypatch.setattr(crypto, "_gewarnt", False)
    with caplog.at_level(logging.WARNING, logger="app.services.crypto"):
        for _ in range(5):
            crypto.kennung_hash("4915112345678", "wa-nummer")
        crypto.encrypt_secret("x")
    assert sum("MFA_ENCRYPTION_KEY is not set" in r.getMessage() for r in caplog.records) == 1
