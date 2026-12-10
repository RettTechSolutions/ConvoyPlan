"""WhatsApp-Webhook: nimmt nur signierte Nachrichten der eigenen Nummer an.

Zusagen: ohne gültige Signatur nichts gespeichert (401), nichts davon im Log;
doppelte Zustellung ergibt eine Zeile; fremde Nummern und Statusmeldungen
werden verworfen, aber mit 200 beantwortet; zu große Körper 413.
"""
import hashlib
import hmac
import json
import logging

import httpx
import pytest
from sqlalchemy import select, text

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.public_tracker import PublicTrackerWaEingang, PublicTrackerWhatsApp
from app.api.routes.aktionsseite_whatsapp import nutzlast_lesen, nutzlast_packen
from app.services import whatsapp as wa
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
)

SECRET = "0123456789abcdef0123456789abcdef"
PID = "109876543210987"
TOKEN = "EAAGm0PX4ZCpsBAKtestTOKENgeheim1234567890"


@pytest.fixture
async def webhook(client, aktion, monkeypatch):
    def graph(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": PID, "display_phone_number": "+49 171 1"})

    monkeypatch.setattr(wa, "transport", httpx.MockTransport(graph))
    r = await client.put(
        "/api/org/aktionsseiten/whatsapp",
        json={"phone_number_id": PID, "waba_id": "208765432109876", "token": TOKEN, "app_secret": SECRET},
        headers=h(aktion.admin),
    )
    assert r.status_code == 200, r.text
    async with AsyncSessionLocal() as db:
        z = await db.get(PublicTrackerWhatsApp, aktion.org_id)
    return {"url": f"/api/whatsapp/webhook/{z.webhook_schluessel}",
            "verify": r.json()["verify_token"], "schluessel": z.webhook_schluessel}


def _signiert(koerper: bytes, secret: str = SECRET) -> dict:
    sig = hmac.new(secret.encode(), koerper, hashlib.sha256).hexdigest()
    return {"X-Hub-Signature-256": f"sha256={sig}", "Content-Type": "application/json"}


def _nutzlast(wamid="wamid.A", pid=PID, mit_status=False) -> bytes:
    wert = {
        "metadata": {"phone_number_id": pid},
        "contacts": [{"wa_id": "4915112345678", "profile": {"name": "Fahrer"}}],
        "messages": [{"id": wamid, "from": "4915112345678", "type": "text", "text": {"body": "hi"}}],
    }
    if mit_status:
        wert = {"metadata": {"phone_number_id": pid}, "statuses": [{"id": wamid, "status": "read"}]}
    return json.dumps({"entry": [{"changes": [{"value": wert}]}]}).encode()


async def _zeilen() -> list[PublicTrackerWaEingang]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(PublicTrackerWaEingang))).scalars())


async def _post(client, webhook, koerper: bytes, kopf=None):
    return await client.post(webhook["url"], content=koerper,
                             headers=_signiert(koerper) if kopf is None else kopf)


async def test_pruefung_ok_und_falsch(client, webhook):
    p = {"hub.mode": "subscribe", "hub.challenge": "12345", "hub.verify_token": webhook["verify"]}
    r = await client.get(webhook["url"], params=p)
    assert r.status_code == 200 and r.text == "12345"
    assert (await client.get(webhook["url"], params={**p, "hub.verify_token": "falsch"})).status_code == 403
    assert (await client.get(webhook["url"], params={**p, "hub.mode": "unsubscribe"})).status_code == 403
    assert (await client.get("/api/whatsapp/webhook/unbekannt", params=p)).status_code == 404


async def test_ohne_signatur_401(client, webhook):
    r = await client.post(webhook["url"], content=_nutzlast(), headers={"Content-Type": "application/json"})
    assert r.status_code == 401 and await _zeilen() == []


async def test_falsche_signatur_401_ohne_koerper_im_log(client, webhook, caplog):
    koerper = _nutzlast()
    with caplog.at_level(logging.DEBUG):
        r = await _post(client, webhook, koerper, _signiert(koerper, "ganz-anderes-secret"))
    assert r.status_code == 401 and await _zeilen() == []
    # Nur Meldungen der Anwendung (die Testclient-Zeile von httpx nennt die Adresse).
    log = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))
    assert log
    assert "4915112345678" not in log and "wamid.A" not in log and "sha256=" not in log
    assert webhook["schluessel"] not in log


async def test_annahme_speichert_nachricht_und_kontakt(client, webhook, aktion):
    assert (await _post(client, webhook, _nutzlast())).status_code == 200
    z = await _zeilen()
    assert len(z) == 1 and z[0].wamid == "wamid.A" and z[0].organization_id == aktion.org_id
    gelesen = nutzlast_lesen(z[0].nutzlast)
    assert gelesen["message"]["text"]["body"] == "hi" and gelesen["message"]["from"] == "4915112345678"
    assert gelesen["contact"]["wa_id"] == "4915112345678"


async def test_nutzlast_ohne_klartext_nummer(client, webhook):
    await _post(client, webhook, _nutzlast())
    async with AsyncSessionLocal() as db:
        roh = (await db.execute(text("select nutzlast::text from public_tracker_wa_eingang"))).scalar_one()
    assert "4915112345678" not in roh and "Fahrer" not in roh and "wamid" not in roh


def test_nutzlast_rundlauf():
    m, c = {"id": "x", "from": "49151"}, {"wa_id": "49151"}
    assert nutzlast_lesen(nutzlast_packen(m, c)) == {"message": m, "contact": c}
    assert nutzlast_lesen(nutzlast_packen(m, None))["contact"] is None


async def test_dublette_ein_eintrag(client, webhook):
    for _ in range(2):
        assert (await _post(client, webhook, _nutzlast())).status_code == 200
    assert len(await _zeilen()) == 1


async def test_fremde_phone_number_id_verworfen(client, webhook):
    assert (await _post(client, webhook, _nutzlast(pid="999999999"))).status_code == 200
    assert await _zeilen() == []


async def test_statuses_verworfen(client, webhook):
    assert (await _post(client, webhook, _nutzlast(mit_status=True))).status_code == 200
    assert await _zeilen() == []


async def test_zu_gross_413(client, webhook):
    gross = b" " * (1024 * 1024 + 1)
    r = await _post(client, webhook, gross)
    assert r.status_code == 413 and await _zeilen() == []


async def test_kaputtes_json_nach_gueltiger_signatur_200(client, webhook):
    assert (await _post(client, webhook, b"{kein json")).status_code == 200
    assert await _zeilen() == []


async def test_unbekannter_schluessel_und_abgeschaltet_404(client, webhook, monkeypatch):
    koerper = _nutzlast()
    r = await client.post("/api/whatsapp/webhook/unbekannt", content=koerper, headers=_signiert(koerper))
    assert r.status_code == 404
    monkeypatch.setattr(settings, "whatsapp_enabled", False)
    assert (await _post(client, webhook, koerper)).status_code == 404
    p = {"hub.mode": "subscribe", "hub.challenge": "1", "hub.verify_token": webhook["verify"]}
    assert (await client.get(webhook["url"], params=p)).status_code == 404


async def test_status_ungueltig_nimmt_trotzdem_an(client, webhook, aktion):
    async with AsyncSessionLocal() as db:
        z = await db.get(PublicTrackerWhatsApp, aktion.org_id)
        z.status = "ungueltig"
        await db.commit()
    assert (await _post(client, webhook, _nutzlast())).status_code == 200
    assert len(await _zeilen()) == 1
