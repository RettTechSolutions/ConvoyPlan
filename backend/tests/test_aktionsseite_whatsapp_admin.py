"""Aktionsseite: WhatsApp im Org-Admin — Zugang einrichten, Link je Konvoi.

Gegen eine gestellte Graph API (``httpx.MockTransport``), mit echter Datenbank.
Zusagen: Token, App-Secret und Prüftoken kommen nie zurück (das Prüftoken einmal);
ein scheiternder Zugang überschreibt nichts Gutes; der Link ist ein ``wa.me``-Link
mit dem Code; und der Admin sieht nie eine Nummer eines Absenders, nur ihre Zahl.
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models.audit_log import AuditLog
from app.models.public_tracker import (
    PublicTrackerCode,
    PublicTrackerWaAbsender,
    PublicTrackerWhatsApp,
)
from app.services import aktionsseite_telegram as tg
from app.services import whatsapp as wa
from app.services.crypto import decrypt_secret
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)

TOKEN = "EAAGm0PX4ZCpsBAKtestTOKENgeheim1234567890"
SECRET = "0123456789abcdef0123456789abcdef"
PID = "109876543210987"
ANZEIGE = "+49 171 5550123"
GEHEIME_NUMMER = "4915112345678"


class FalscheGraphApi:
    def __init__(self):
        self.aufrufe: list[httpx.Request] = []
        self.fehler: tuple[int, str] | None = None
        self.nummer = ANZEIGE

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.aufrufe.append(request)
        if self.fehler:
            code, text_ = self.fehler
            return httpx.Response(400, json={"error": {"code": code, "message": text_}})
        return httpx.Response(200, json={
            "id": PID, "display_phone_number": self.nummer,
            "verified_name": "Konvoi e.V.", "quality_rating": "GREEN",
        })


@pytest.fixture
def graph(monkeypatch):
    falsch = FalscheGraphApi()
    monkeypatch.setattr(wa, "transport", httpx.MockTransport(falsch))
    return falsch


def _zugang(**mehr) -> dict:
    return {"phone_number_id": PID, "waba_id": "208765432109876", "token": TOKEN,
            "app_secret": SECRET, **mehr}


async def _einrichten(client, aktion) -> dict:
    r = await client.put("/api/org/aktionsseiten/whatsapp", json=_zugang(), headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    return r.json()


async def _zeile(aktion) -> PublicTrackerWhatsApp:
    async with AsyncSessionLocal() as db:
        return await db.get(PublicTrackerWhatsApp, aktion.org_id)


async def test_einrichten_und_lesen(client, aktion, graph):
    r = await _einrichten(client, aktion)
    assert r["eingerichtet"] and r["status"] == "ok" and r["anzeige_nummer"] == ANZEIGE
    assert r["webhook_url"].endswith(f"/api/whatsapp/webhook/{(await _zeile(aktion)).webhook_schluessel}")
    assert r["verify_token"]
    assert graph.aufrufe[0].headers["authorization"] == f"Bearer {TOKEN}"

    g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    assert g.status_code == 200
    assert g.json()["anzeige_nummer"] == ANZEIGE and g.json()["verify_token"] is None


async def test_nur_admin(client, aktion, graph):
    r = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.fahrer))
    assert r.status_code == 403
    r = await client.put("/api/org/aktionsseiten/whatsapp", json=_zugang(), headers=h(aktion.fahrer))
    assert r.status_code == 403


async def test_token_nie_zurueck(client, aktion, graph):
    antwort = await _einrichten(client, aktion)
    verify = antwort["verify_token"]
    z = await _zeile(aktion)
    # Verschlüsselt abgelegt, Prüftoken nur als Hash.
    assert TOKEN not in z.token_enc and decrypt_secret(z.token_enc) == TOKEN
    assert SECRET not in z.app_secret_enc and decrypt_secret(z.app_secret_enc) == SECRET
    assert z.verify_token_hash == hashlib.sha256(verify.encode()).hexdigest()

    # Erneutes Speichern: Schlüssel und Prüftoken bleiben, das Prüftoken wird nicht wiederholt.
    schluessel = z.webhook_schluessel
    r2 = await client.put(
        "/api/org/aktionsseiten/whatsapp", json=_zugang(token=TOKEN + "neu"), headers=h(aktion.admin)
    )
    assert r2.status_code == 200 and r2.json()["verify_token"] is None
    z2 = await _zeile(aktion)
    assert z2.webhook_schluessel == schluessel and z2.verify_token_hash == z.verify_token_hash
    assert decrypt_secret(z2.token_enc) == TOKEN + "neu"

    g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    for geheim in (TOKEN, SECRET, verify):
        assert geheim not in r2.text and geheim not in g.text

    # Auch das Audit-Log kennt keines davon.
    async with AsyncSessionLocal() as db:
        zeilen = (await db.execute(
            select(AuditLog).where(AuditLog.org_id == aktion.org_id, AuditLog.action.like("%whatsapp%"))
        )).scalars().all()
    assert [a.action for a in zeilen].count("org.aktionsseite.whatsapp_eingerichtet") == 2
    for a in zeilen:
        for geheim in (TOKEN, SECRET, verify):
            assert geheim not in str(a.detail)


async def test_pruefung_fehlgeschlagen_speichert_fehler(client, aktion, graph):
    graph.fehler = (190, "Invalid OAuth access token.")
    # Erstes Einrichten: nichts wird angelegt.
    r = await client.put("/api/org/aktionsseiten/whatsapp", json=_zugang(), headers=h(aktion.admin))
    assert r.status_code == 422 and "Invalid OAuth access token." in r.json()["detail"]
    assert TOKEN not in r.text
    assert await _zeile(aktion) is None

    # Mit bestehendem Zugang: alte Daten bleiben, Status und Fehler werden vermerkt.
    graph.fehler = None
    await _einrichten(client, aktion)
    graph.fehler = (190, "Session has expired")
    r = await client.put(
        "/api/org/aktionsseiten/whatsapp", json=_zugang(token=TOKEN + "kaputt"), headers=h(aktion.admin)
    )
    assert r.status_code == 422
    z = await _zeile(aktion)
    assert z.status == "ungueltig" and z.last_error == "Session has expired"
    assert decrypt_secret(z.token_enc) == TOKEN

    g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    assert g.json()["status"] == "ungueltig" and g.json()["anzeige_nummer"] is None


async def test_abgelaufener_token_beim_lesen_steht_in_der_karte(client, aktion, graph):
    await _einrichten(client, aktion)
    # Ein Netzfehler sagt nichts über den Token.
    graph.fehler = None
    alt = wa.transport
    wa.transport = httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("weg")))
    g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    wa.transport = alt
    assert g.json()["status"] == "ok" and g.json()["anzeige_nummer"] is None

    # Störung und Drossel gehen vorüber: Die Karte bleibt „ok“, der Code-Link geht danach.
    for code in (1, 2, 4, 80007):
        graph.fehler = (code, "Service temporarily unavailable")
        g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
        assert g.json()["status"] == "ok", code
    assert (await _zeile(aktion)).status == "ok"

    graph.fehler = (190, "Session has expired for 4915112345678")
    g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    assert g.status_code == 200
    assert g.json()["status"] == "ungueltig" and g.json()["anzeige_nummer"] is None
    z = await _zeile(aktion)
    assert z.status == "ungueltig" and z.last_error == "Session has expired for …" and z.checked_at is not None
    assert decrypt_secret(z.token_enc) == TOKEN


async def test_entfernen_dann_neue_schluessel(client, aktion, graph):
    erste = await _einrichten(client, aktion)
    alt = (await _zeile(aktion)).webhook_schluessel
    r = await client.delete("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    assert r.status_code == 204 and await _zeile(aktion) is None
    g = await client.get("/api/org/aktionsseiten/whatsapp", headers=h(aktion.admin))
    assert g.json()["eingerichtet"] is False
    zweite = await _einrichten(client, aktion)
    assert (await _zeile(aktion)).webhook_schluessel != alt
    assert zweite["verify_token"] and zweite["verify_token"] != erste["verify_token"]


async def test_code_link_format(client, aktion, graph):
    s = await seite_anlegen(client, aktion)
    await _einrichten(client, aktion)
    url = f"/api/org/aktionsseiten/{s['id']}/konvois/{aktion.convoy_id}/whatsapp-code"
    r = await client.post(url, headers=h(aktion.admin))
    assert r.status_code == 200, r.text
    d = r.json()
    teile = urlsplit(d["link"])
    assert (teile.scheme, teile.netloc, teile.path) == ("https", "wa.me", "/49171555 0123".replace(" ", ""))
    assert parse_qs(teile.query)["text"] == [f"verbinden {d['code']}"]
    assert "%20" in teile.query and "+" not in teile.path
    assert len(d["code"].replace("-", "")) == 6

    # Ohne abrufbare Nummer: 409.
    graph.fehler = (190, "Session has expired")
    r = await client.post(url, headers=h(aktion.admin))
    assert r.status_code == 409 and "nicht abrufbar" in r.json()["detail"]


async def test_code_ohne_einrichtung_und_fremder_konvoi(client, aktion, graph):
    s = await seite_anlegen(client, aktion)
    url = f"/api/org/aktionsseiten/{s['id']}/konvois/{aktion.convoy_id}/whatsapp-code"
    assert (await client.post(url, headers=h(aktion.admin))).status_code == 409
    await _einrichten(client, aktion)
    fremd = f"/api/org/aktionsseiten/{s['id']}/konvois/{uuid.uuid4()}/whatsapp-code"
    assert (await client.post(fremd, headers=h(aktion.admin))).status_code == 404


async def test_code_24h_mehrfach(client, aktion, graph):
    s = await seite_anlegen(client, aktion)
    await _einrichten(client, aktion)
    url = f"/api/org/aktionsseiten/{s['id']}/konvois/{aktion.convoy_id}/whatsapp-code"
    r = await client.post(url, headers=h(aktion.admin))
    d = r.json()
    bis = datetime.fromisoformat(d["gueltig_bis"])
    assert timedelta(hours=23, minutes=59) < bis - datetime.now(timezone.utc) <= timedelta(hours=24)
    async with AsyncSessionLocal() as db:
        z = (await db.execute(
            select(PublicTrackerCode).where(PublicTrackerCode.code_hash == tg.code_hash(d["code"]))
        )).scalar_one()
    assert z.art == "whatsapp" and z.convoy_id == aktion.convoy_id and z.tracker_id == uuid.UUID(s["id"])

    # Ein zweiter Code nimmt den ersten nicht weg: der Link steckt schon in Chats.
    r2 = await client.post(url, headers=h(aktion.admin))
    assert r2.json()["code"] != d["code"]
    async with AsyncSessionLocal() as db:
        anzahl = len((await db.execute(
            select(PublicTrackerCode).where(
                PublicTrackerCode.tracker_id == uuid.UUID(s["id"]), PublicTrackerCode.art == "whatsapp"
            )
        )).scalars().all())
    assert anzahl == 2


async def test_zahl_ohne_nummern(client, aktion, graph):
    s = await seite_anlegen(client, aktion)
    tid = uuid.UUID(s["id"])
    seite_url = f"/api/org/aktionsseiten/{s['id']}/whatsapp"
    assert (await client.get(seite_url, headers=h(aktion.admin))).json() == {
        "konvois": [{"convoy_id": str(aktion.convoy_id), "verbunden": 0}]
    }
    async with AsyncSessionLocal() as db:
        for i in range(2):
            db.add(PublicTrackerWaAbsender(
                organization_id=aktion.org_id, tracker_id=tid, convoy_id=aktion.convoy_id,
                wa_hash=f"{i}" * 64, wa_enc=f"enc-{GEHEIME_NUMMER}-{i}", profil_name=f"Fahrer {i}",
            ))
        await db.commit()
    r = await client.get(seite_url, headers=h(aktion.admin))
    assert r.json()["konvois"] == [{"convoy_id": str(aktion.convoy_id), "verbunden": 2}]
    assert GEHEIME_NUMMER not in r.text and "Fahrer" not in r.text and "enc-" not in r.text

    t = await client.delete(
        f"/api/org/aktionsseiten/{s['id']}/konvois/{aktion.convoy_id}/whatsapp", headers=h(aktion.admin)
    )
    assert t.status_code == 204
    r = await client.get(seite_url, headers=h(aktion.admin))
    assert r.json()["konvois"][0]["verbunden"] == 0
    async with AsyncSessionLocal() as db:
        aktionen = (await db.execute(
            select(AuditLog.action).where(AuditLog.org_id == aktion.org_id)
        )).scalars().all()
    assert "org.aktionsseite.whatsapp_getrennt" in aktionen
