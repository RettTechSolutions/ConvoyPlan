"""Aktionsseite: Beiträge aus WhatsApp — verbinden, annehmen, bestätigen, aufräumen.

Gegen eine gestellte Graph API (``httpx.MockTransport``), mit echter Datenbank.
Die Eingangszeilen legt der Test direkt an, so wie der Webhook sie schreibt
(``nutzlast_packen``). Zusagen aus dem Entwurf, Teil 2: Nur ein WhatsApp-Code
verbindet; unbekannte Nummern bekommen höchstens eine Antwort am Tag und nichts
wird von ihnen geholt; Weitergeleitetes nicht; kurz nacheinander geschickte
Bilder sind ein Beitrag; eine Bestätigung je Schwung; die Nummer steht nirgends
im Klartext.
"""
import asyncio
import io
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from PIL import Image
from sqlalchemy import select, text, update
from sqlalchemy.orm import selectinload

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    BILDER_JE_BEITRAG,
    PublicTracker,
    PublicTrackerCode,
    PublicTrackerConvoy,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresseLink,
    PublicTrackerWaAbsender,
    PublicTrackerWaEingang,
    PublicTrackerWhatsApp,
)
from app.services import aktionsseite_beitrag
from app.services import aktionsseite_whatsapp as aw
from app.services import whatsapp as wa
from app.services.aktionsseite_telegram import code_erzeugen, code_hash
from app.services.crypto import decrypt_secret, encrypt_secret, kennung_hash
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)
from tests.test_aktionsseite_videos import MP4, medien  # noqa: F401 — Fixture

PID = "109876543210987"
TOKEN = "EAAGm0PX4ZCpsBAKtestTOKENgeheim1234567890"
NUMMER = "4917655501234"
ANDERE = "4917655509876"
T0 = datetime.now(timezone.utc) - timedelta(minutes=5)


def _jpeg_mit_gps() -> bytes:
    exif = Image.Exif()
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "N", (48.0, 8.0, 30.0), "E", (11.0, 34.0, 10.0)
    puffer = io.BytesIO()
    Image.new("RGB", (640, 480), (30, 90, 160)).save(puffer, format="JPEG", exif=exif)
    return puffer.getvalue()


class FalscheGraph:
    """Was ConvoyPlan an Meta schickt, und was Meta antwortet."""

    def __init__(self):
        self.gesendet: list[tuple[str, str]] = []
        self.abrufe: list[str] = []
        self.medien: dict[str, tuple[bytes, str]] = {}
        self.kaputt: set[str] = set()
        self.fehlercode = 2
        self.verzoegerung = 0.0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.verzoegerung:
            await asyncio.sleep(self.verzoegerung)
        if request.url.host == wa.MEDIEN_HOST:
            mid = request.url.params["mid"]
            return httpx.Response(200, content=self.medien[mid][0])
        teile = request.url.path.strip("/").split("/")
        if teile[-1] == "messages":
            d = json.loads(request.content)
            self.gesendet.append((d["to"], d["text"]["body"]))
            return httpx.Response(200, json={"messages": [{"id": "wamid.raus"}]})
        mid = teile[-1]
        self.abrufe.append(mid)
        if mid in self.kaputt:
            if self.fehlercode != 2:
                return httpx.Response(401, json={"error": {"code": self.fehlercode, "message": "Session has expired"}})
            return httpx.Response(500, json={"error": {"code": 2, "message": "Service temporarily unavailable"}})
        daten, mime = self.medien[mid]
        return httpx.Response(200, json={
            "id": mid, "mime_type": mime, "file_size": len(daten),
            "url": f"https://{wa.MEDIEN_HOST}/whatsapp_business/attachments/?mid={mid}",
        })

    def an(self, nummer: str = NUMMER) -> list[str]:
        return [t for n, t in self.gesendet if n == nummer]


@pytest.fixture
def graph(monkeypatch):
    falsch = FalscheGraph()
    monkeypatch.setattr(wa, "transport", httpx.MockTransport(falsch))
    aw.vergessen()
    return falsch


@pytest.fixture
async def seite(aktion, client, graph):
    """Eine Aktionsseite mit dem Konvoi des Fixtures und die WhatsApp-Nummer der Organisation."""
    s = await seite_anlegen(client, aktion)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerWhatsApp(
            organization_id=aktion.org_id, phone_number_id=PID, webhook_schluessel=uuid.uuid4().hex,
            waba_id="208765432109876", token_enc=encrypt_secret(TOKEN),
            app_secret_enc=encrypt_secret("geheim"), verify_token_hash="0" * 64,
            # Der Status zählt nicht: vorhandene Zugangsdaten reichen.
            status="ungueltig",
        ))
        await db.commit()
    return uuid.UUID(s["id"])


_mid = iter(range(1000, 1_000_000))


def _nachricht(typ: str, inhalt: dict | None = None, *, von=NUMMER, sek=0, **mehr) -> dict:
    m = {
        "from": von, "id": f"wamid.HBgM{uuid.uuid4().hex}",
        "timestamp": str(int(T0.timestamp()) + sek), "type": typ, **mehr,
    }
    if inhalt is not None:
        m[typ] = inhalt
    return m


def _text(body: str, **kw) -> dict:
    return _nachricht("text", {"body": body}, **kw)


def _bild(graph: FalscheGraph, caption: str | None = None, *, daten: bytes | None = None,
          mime="image/jpeg", **kw) -> dict:
    mid = f"m{next(_mid)}"
    graph.medien[mid] = (daten if daten is not None else _jpeg_mit_gps(), mime)
    inhalt = {"id": mid, "mime_type": mime, "sha256": "x"}
    if caption:
        inhalt["caption"] = caption
    return _nachricht("image", inhalt, **kw)


async def _eingang(org_id, *nachrichten: dict, name: str | None = "Fahrer Fritz") -> None:
    for m in nachrichten:
        kontakt = {"wa_id": m["from"], "profile": {"name": name}} if name is not None else {"wa_id": m["from"]}
        async with AsyncSessionLocal() as db:
            db.add(PublicTrackerWaEingang(
                wamid=m["id"], organization_id=org_id, nutzlast=aw.nutzlast_packen(m, kontakt),
            ))
            await db.commit()


async def _lauf(aktion, *nachrichten: dict, **kw) -> int:
    await _eingang(aktion.org_id, *nachrichten, **kw)
    return await aw.einmal_verarbeiten(aktion.org_id)


async def _code(seite_id, convoy_id, art="whatsapp", gueltig=timedelta(hours=24)) -> str:
    code = code_erzeugen()
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerCode(
            code_hash=code_hash(code), tracker_id=seite_id, convoy_id=convoy_id, art=art,
            expires_at=datetime.now(timezone.utc) + gueltig,
        ))
        await db.commit()
    return code


async def _verbunden(aktion, seite_id, nummer=NUMMER, convoy_id=None, **kw) -> None:
    code = await _code(seite_id, convoy_id or aktion.convoy_id)
    await _lauf(aktion, _text(f"verbinden {code}", von=nummer), **kw)


async def _absender(org_id) -> list[PublicTrackerWaAbsender]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerWaAbsender).where(PublicTrackerWaAbsender.organization_id == org_id)
            .order_by(PublicTrackerWaAbsender.created_at)
        )).scalars())


async def _beitraege(seite_id) -> list[PublicTrackerPost]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerPost).where(PublicTrackerPost.tracker_id == seite_id)
            .options(selectinload(PublicTrackerPost.photos))
            .order_by(PublicTrackerPost.created_at)
        )).scalars().all())


async def _eingaenge(org_id) -> list[PublicTrackerWaEingang]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(
            select(PublicTrackerWaEingang).where(PublicTrackerWaEingang.organization_id == org_id)
        )).scalars())


# ── Befehle ────────────────────────────────────────────────────────────────


def test_befehl():
    assert aw.befehl("verbinden K7Q-2XM") == ("verbinden", "K7Q-2XM")
    assert aw.befehl("  /Verbinden k7q2xm ") == ("verbinden", "k7q2xm")
    assert aw.befehl("STOPP") == ("stopp", "")
    assert aw.befehl("/stopp") == ("stopp", "")
    assert aw.befehl("Hilfe") == ("hilfe", "")
    # Eine Bildunterschrift, die mit „Stopp“ anfängt, trennt nicht.
    assert aw.befehl("Stopp an der Grenze, zwei Stunden") is None
    assert aw.befehl("Hallo") is None
    assert aw.befehl(None) is None
    assert aw.befehl("") is None


# ── Verbinden ──────────────────────────────────────────────────────────────


async def test_verbinden_mit_whatsapp_code(aktion, seite, graph):
    code = await _code(seite, aktion.convoy_id)
    await _lauf(aktion, _text(f"verbinden {code.lower()}"))
    [a] = await _absender(aktion.org_id)
    assert (a.tracker_id, a.convoy_id) == (seite, aktion.convoy_id)
    assert decrypt_secret(a.wa_enc) == NUMMER
    assert a.wa_hash == kennung_hash(NUMMER, aw.ZWECK_NUMMER)
    [antwort] = graph.an()
    assert antwort == aw.TEXT_WA_VERBUNDEN.format(konvoi="Konvoi Bosnien", seite="Weihnachtskonvois 2026",
                                                  minuten=120)
    # Mehrfach nutzbar: Der Code bleibt.
    async with AsyncSessionLocal() as db:
        assert await db.get(PublicTrackerCode, code_hash(code)) is not None
    assert await _eingaenge(aktion.org_id) == []


async def test_verbinden_nennt_den_weg_ueber_telegram(aktion, seite, graph):
    """Nur mit Schalter: Dann gehen ungeprüfte Fotos über Telegram (Spec 2026-12-26)."""
    satz = "Zur Prüfung gehen deine Beiträge über Telegram an die Pressestelle."
    await _lauf(aktion, _text(f"verbinden {await _code(seite, aktion.convoy_id)}"))
    assert satz not in graph.an()[-1]
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == seite)
                         .values(presse_karten_privat=True))
        await db.commit()
    await _lauf(aktion, _text(f"verbinden {await _code(seite, aktion.convoy_id)}"))
    assert graph.an()[-1].endswith("\n\n" + satz)
    await _lauf(aktion, _text("hilfe"))
    assert graph.an()[-1] == aw.TEXT_WA_HILFE


# ── Wessen Beiträge als Karte nach Telegram dürfen ─────────────────────────


async def _karten(seite_id, seit: datetime | None) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == seite_id)
                         .values(presse_karten_privat=seit is not None, presse_karten_seit=seit))
        await db.commit()


async def test_vor_dem_schalter_verbunden_bleibt_ohne_telegram(aktion, seite, graph):
    """Wer den Satz nie gelesen hat, dessen Beiträge gehen nicht an Telegram —
    bis er sich neu verbindet."""
    await _verbunden(aktion, seite)
    await _karten(seite, datetime.now(timezone.utc))
    await _lauf(aktion, _bild(graph, sek=600))
    [vorher] = await _beitraege(seite)
    assert vorher.ohne_telegram is True

    await _verbunden(aktion, seite)
    # Mit Abstand zum ersten Bild, sonst gehörte es zu dessen Schwung.
    await _lauf(aktion, _bild(graph, sek=900))
    assert sorted(p.ohne_telegram for p in await _beitraege(seite)) == [False, True]


async def test_nach_dem_schalter_verbunden_darf_nach_telegram(aktion, seite, graph, medien):
    await _karten(seite, T0 - timedelta(minutes=1))
    await _verbunden(aktion, seite)
    video = _nachricht("video", {"id": "v1", "mime_type": "video/mp4"}, sek=60)
    graph.medien["v1"] = (MP4, "video/mp4")
    await _lauf(aktion, _bild(graph), video, _text("https://youtu.be/dQw4w9WgXcQ", sek=120))
    assert [p.ohne_telegram for p in await _beitraege(seite)] == [False, False, False]


@pytest.mark.parametrize("schon_verbunden", [False, True])
async def test_hinweis_kam_nicht_an_bleibt_ohne_telegram(
    aktion, seite, graph, client, monkeypatch, schon_verbunden
):
    """Gelesen hat den Satz nur, wer die Antwort auf „verbinden“ bekommen hat —
    auch, wenn die Nummer vorher an einer anderen Seite hing."""
    await _karten(seite, T0 - timedelta(minutes=1))
    if schon_verbunden:
        andere = uuid.UUID((await seite_anlegen(client, aktion, title="Andere Seite"))["id"])
        await _verbunden(aktion, andere)
    echt = wa.WhatsAppApi.text

    async def _scheitert(self, *a, **kw):
        raise wa.WhatsAppFehler(500, "Service temporarily unavailable")

    monkeypatch.setattr(wa.WhatsAppApi, "text", _scheitert)
    await _verbunden(aktion, seite)
    monkeypatch.setattr(wa.WhatsAppApi, "text", echt)
    await _lauf(aktion, _bild(graph, sek=60))
    [post] = await _beitraege(seite)
    assert post.ohne_telegram is True
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=120))
    assert sorted(p.ohne_telegram for p in await _beitraege(seite)) == [False, True]


async def test_vor_dem_schalter_abgeschickt_bleibt_ohne_telegram(aktion, seite, graph):
    """Ein Bild, das erst nach dem neuen „verbinden“ verarbeitet wird, aber
    älter ist als der Schalter."""
    await _karten(seite, T0 - timedelta(minutes=1))
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=-600))
    [post] = await _beitraege(seite)
    assert post.ohne_telegram is True


async def test_telegram_code_gilt_nicht(aktion, seite, graph):
    code = await _code(seite, aktion.convoy_id, art="verbinden")
    await _lauf(aktion, _text(f"verbinden {code}"))
    assert await _absender(aktion.org_id) == []
    assert graph.an() == [aw.TEXT_WA_CODE_FALSCH]


async def test_abgelaufener_code_gilt_nicht(aktion, seite, graph):
    code = await _code(seite, aktion.convoy_id, gueltig=timedelta(minutes=-1))
    await _lauf(aktion, _text(f"verbinden {code}"))
    assert await _absender(aktion.org_id) == []
    assert graph.an() == [aw.TEXT_WA_CODE_FALSCH]


async def test_code_von_zwei_fahrern(aktion, seite, graph):
    code = await _code(seite, aktion.convoy_id)
    await _lauf(aktion, _text(f"verbinden {code}"), _text(f"verbinden {code}", von=ANDERE))
    alle = await _absender(aktion.org_id)
    assert sorted(decrypt_secret(a.wa_enc) for a in alle) == sorted([NUMMER, ANDERE])
    assert {a.convoy_id for a in alle} == {aktion.convoy_id}
    assert len(graph.an(NUMMER)) == 1 and len(graph.an(ANDERE)) == 1


async def test_stopp_trennt(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=10))
    [post] = await _beitraege(seite)
    await _lauf(aktion, _text("stopp", sek=20))
    assert await _absender(aktion.org_id) == []
    assert graph.an()[-1] == aw.TEXT_WA_GETRENNT
    # Der Beitrag bleibt, nur ohne Verbindung.
    [post] = await _beitraege(seite)
    assert post.sender_wa_id is None
    # Danach gilt die Nummer als unbekannt.
    await _lauf(aktion, _bild(graph, sek=30))
    assert len(await _beitraege(seite)) == 1
    assert graph.an()[-1] == aw.TEXT_WA_UNBEKANNT


async def test_hilfe(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(aktion, _text("/hilfe", sek=5))
    assert graph.an()[-1] == aw.TEXT_WA_HILFE


async def test_unbekannte_nummer_eine_antwort_je_tag(aktion, seite, graph):
    await _lauf(aktion, _bild(graph), _text("Hallo?", sek=5))
    await _lauf(aktion, _text("hilfe", sek=10))
    assert graph.an() == [aw.TEXT_WA_UNBEKANNT]
    assert graph.abrufe == []  # Medien von Unbekannten werden nicht geholt
    assert await _beitraege(seite) == []
    assert await _eingaenge(aktion.org_id) == []


async def test_nummer_einer_anderen_organisation_ist_unbekannt(aktion, seite, graph):
    """Codes gelten nur an Seiten der Organisation, deren Nummer angeschrieben wurde."""
    fremde = uuid.uuid4()
    code = await _code(seite, aktion.convoy_id)
    # Gleiche Nachricht, aber über eine Organisation ohne diese Seite: nichts.
    assert await aw.einmal_verarbeiten(fremde) == 0
    await _lauf(aktion, _text(f"verbinden {code}"))
    assert len(await _absender(aktion.org_id)) == 1


# ── Beiträge ───────────────────────────────────────────────────────────────


async def test_bild_wird_beitrag(aktion, seite, graph):
    await _verbunden(aktion, seite)
    m = _bild(graph, "Grenze geschafft!", sek=10)
    await _lauf(aktion, m)
    [post] = await _beitraege(seite)
    [a] = await _absender(aktion.org_id)
    assert (post.quelle, post.status, post.text_public) == ("whatsapp", "wartet", "Grenze geschafft!")
    assert post.taken_at == datetime.fromtimestamp(int(m["timestamp"]), timezone.utc)
    assert (post.wa_message_id, post.sender_wa_id, post.convoy_id) == (m["id"], a.id, aktion.convoy_id)
    assert post.sender_name == "Fahrer Fritz"
    assert post.chat_id is None and post.sender_telegram_id is None
    assert len(post.photos) == 1
    async with AsyncSessionLocal() as db:
        daten = await db.get(PublicTrackerPhotoData, post.photos[0].id)
    assert b"Exif" not in daten.gross and b"Exif" not in daten.klein
    assert a.letzte_nachricht_at == post.taken_at


async def test_bild_als_dokument(aktion, seite, graph):
    await _verbunden(aktion, seite)
    m = _bild(graph, sek=10)
    m["type"], m["document"] = "document", {**m.pop("image"), "filename": "a.jpg"}
    await _lauf(aktion, m)
    assert len(await _beitraege(seite)) == 1


async def test_kaputtes_bild_sagt_es(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, daten=b"kein bild", sek=10))
    assert await _beitraege(seite) == []
    assert graph.an()[-1] == aw.TEXT_WA_BILD_FEHLT
    assert await _eingaenge(aktion.org_id) == []


async def test_falscher_bildtyp_wird_nicht_geholt(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, mime="image/heic", sek=10))
    assert graph.abrufe == []
    assert graph.an()[-1] == aw.TEXT_WA_BILD_FEHLT


async def test_album_fenster(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=0), _bild(graph, "Übergabe in Tuzla", sek=10),
                _bild(graph, "zweite Unterschrift", sek=25))
    await _lauf(aktion, _bild(graph, sek=31))
    eins, zwei = await _beitraege(seite)
    assert len(eins.photos) == 3
    # Die erste Unterschrift im Schwung zählt, auch wenn sie nicht am ersten Bild hängt.
    assert eins.text_public == "Übergabe in Tuzla"
    assert len(zwei.photos) == 1
    assert zwei.taken_at - eins.taken_at == timedelta(seconds=31)

    # Ein Schwung aus mehr Bildern, als ein Beitrag fasst, wird geteilt, nicht beschnitten.
    await _lauf(aktion, *[_bild(graph, sek=100 + i) for i in range(BILDER_JE_BEITRAG + 2)])
    *_, drei, vier = await _beitraege(seite)
    assert (len(drei.photos), len(vier.photos)) == (BILDER_JE_BEITRAG, 2)


async def test_album_nur_solange_wartet(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=0))
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerPost).where(PublicTrackerPost.tracker_id == seite)
                         .values(status="freigegeben"))
        await db.commit()
    await _lauf(aktion, _bild(graph, sek=5))
    assert [len(p.photos) for p in await _beitraege(seite)] == [1, 1]


async def test_freigabe_im_selben_moment_nimmt_kein_bild_mehr_an(aktion, seite, graph):
    """Was die Presse nicht gesehen hat, darf nicht mit dem Beitrag hinausgehen."""
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=0))
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerPost).where(PublicTrackerPost.tracker_id == seite)
                         .values(status="freigegeben"))
        spaet = asyncio.create_task(_lauf(aktion, _bild(graph, "wir stehen in Tuzla", sek=5)))
        await asyncio.sleep(1)
        await db.commit()
    await asyncio.wait_for(spaet, 20)
    eins, zwei = await _beitraege(seite)
    assert (eins.status, len(eins.photos), eins.text_public) == ("freigegeben", 1, None)
    assert (zwei.status, len(zwei.photos), zwei.text_public) == ("wartet", 1, "wir stehen in Tuzla")


async def test_eine_bestaetigung_je_schwung(aktion, seite, graph):
    await _verbunden(aktion, seite)
    vorher = len(graph.an())
    await _lauf(aktion, _bild(graph, sek=0), _bild(graph, sek=1), _bild(graph, sek=2),
                _text("https://www.instagram.com/p/Abc/ schaut mal", sek=60))
    neu = graph.an()[vorher:]
    assert neu == [aw.bestaetigung({"bild": 3, "link": 1})]
    assert "3 Fotos" in neu[0] and "1 Link" in neu[0]
    # Ein Schwung ohne neue Beiträge bestätigt nichts.
    await _lauf(aktion, _text("danke", sek=70))
    assert len(graph.an()) == vorher + 1


async def test_weitergeleitet_verworfen(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(
        aktion,
        _bild(graph, sek=5, context={"forwarded": True}),
        _bild(graph, sek=6, context={"frequently_forwarded": True}),
        _text("https://www.instagram.com/p/Abc/", sek=7, context={"forwarded": True}),
    )
    assert await _beitraege(seite) == []
    assert graph.abrufe == []


async def test_link_beitrag(aktion, seite, graph):
    await _verbunden(aktion, seite)
    m = _text("Unser Bericht https://www.instagram.com/p/Abc/?utm_source=x", sek=10)
    await _lauf(aktion, m)
    [post] = await _beitraege(seite)
    assert (post.quelle, post.link_url, post.link_dienst) == (
        "whatsapp", "https://www.instagram.com/p/Abc/", "instagram")
    assert post.text_public == "Unser Bericht"
    assert post.wa_message_id == m["id"] and post.photos == []


async def test_video_beitrag(aktion, seite, graph, medien):
    await _verbunden(aktion, seite)
    mid = f"m{next(_mid)}"
    graph.medien[mid] = (MP4, "video/mp4")
    m = _nachricht("video", {"id": mid, "mime_type": "video/mp4", "caption": "Über den Tauern"}, sek=10)
    await _lauf(aktion, m)
    [post] = await _beitraege(seite)
    assert (post.quelle, post.text_public, post.wa_message_id) == ("whatsapp", "Über den Tauern", m["id"])
    assert len(post.photos) == 1  # das Standbild
    assert len(medien.aufrufe) == 1 and medien.aufrufe[0].content == MP4
    assert graph.an()[-1] == aw.bestaetigung({"video": 1})
    # Ein Video wird nie an ein Bild gehängt.
    await _lauf(aktion, _bild(graph, sek=12))
    assert len(await _beitraege(seite)) == 2


async def test_video_ohne_medien_container(aktion, seite, graph, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "medien_url", "")
    await _verbunden(aktion, seite)
    mid = f"m{next(_mid)}"
    graph.medien[mid] = (MP4, "video/mp4")
    await _lauf(aktion, _nachricht("video", {"id": mid, "mime_type": "video/mp4"}, sek=10))
    assert await _beitraege(seite) == [] and graph.abrufe == []
    assert graph.an()[-1] == aw.TEXT_WA_VIDEO_AUS


async def test_sticker_audio_standort_hinweis(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _lauf(
        aktion,
        _nachricht("sticker", {"id": "s1", "mime_type": "image/webp"}, sek=1),
        _nachricht("audio", {"id": "a1", "mime_type": "audio/ogg", "voice": True}, sek=2),
        _nachricht("location", {"latitude": 48.1, "longitude": 11.5}, sek=3),
        _nachricht("contacts", None, sek=4, contacts=[{"name": {"formatted_name": "X"}}]),
    )
    assert graph.an().count(aw.TEXT_WA_NICHT_UNTERSTUETZT) == 1
    assert graph.abrufe == [] and await _beitraege(seite) == []


async def test_tagesgrenze_je_kanal(aktion, seite, graph, monkeypatch):
    monkeypatch.setattr(aw, "BILDER_JE_TAG", 1)
    # Telegram hat sein Tageslimit erreicht …
    async with AsyncSessionLocal() as db:
        post = aktionsseite_beitrag.neuer_beitrag(
            tracker_id=seite, convoy_id=aktion.convoy_id, quelle="telegram", taken_at=T0,
            text_=None, sender_name=None,
        )
        db.add(post)
        post.photos.append(PublicTrackerPhoto(public_id=uuid.uuid4().hex[:16], position=0, width=1, height=1))
        await db.commit()
    await _verbunden(aktion, seite)
    # … WhatsApp nimmt trotzdem an.
    await _lauf(aktion, _bild(graph, sek=10))
    assert [p.quelle for p in await _beitraege(seite)] == ["telegram", "whatsapp"]
    # Bis zur eigenen Grenze — dann einmal Bescheid, nicht auf jedes Bild.
    await _lauf(aktion, _bild(graph, sek=100), _bild(graph, sek=200))
    assert len(await _beitraege(seite)) == 2
    grenze = aw.TEXT_WA_TAGESGRENZE.format(was="Fotos", n=1)
    assert graph.an().count(grenze) == 1


async def test_seite_zu_ansage_einmal(aktion, seite, graph):
    await _verbunden(aktion, seite)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == seite).values(enabled=False))
        await db.commit()
    await _lauf(aktion, _bild(graph, sek=10), _bild(graph, sek=100))
    await _lauf(aktion, _text("https://www.instagram.com/p/Abc/", sek=200))
    assert await _beitraege(seite) == [] and graph.abrufe == []
    zu = aw.TEXT_WA_SEITE_ZU.format(seite="Weihnachtskonvois 2026")
    assert graph.an().count(zu) == 1


async def test_umverbinden_mitten_im_schwung(aktion, seite, graph):
    from app.models.convoy import Convoy

    async with AsyncSessionLocal() as db:
        zwei = Convoy(name="Intern 2", owner_id=aktion.users[0], organization_id=aktion.org_id)
        db.add(zwei)
        await db.commit()
        zwei_id = zwei.id
    try:
        async with AsyncSessionLocal() as db:
            db.add(PublicTrackerConvoy(tracker_id=seite, convoy_id=zwei_id, display_name="Konvoi Kosovo",
                                       position=1))
            await db.commit()
        await _verbunden(aktion, seite)
        neu = await _code(seite, zwei_id)
        # Alles in einem Schwung: zwei Bilder für den alten Konvoi, dann der neue Code, dann ein Bild.
        await _lauf(aktion, _bild(graph, sek=0), _bild(graph, sek=2), _text(f"verbinden {neu}", sek=4),
                    _bild(graph, sek=6))
        alt, danach = await _beitraege(seite)
        assert (alt.convoy_id, len(alt.photos)) == (aktion.convoy_id, 2)
        assert (danach.convoy_id, len(danach.photos)) == (zwei_id, 1)
        [a] = await _absender(aktion.org_id)
        assert a.convoy_id == zwei_id
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(text("DELETE FROM public_trackers WHERE id = :s"), {"s": seite})
            await db.delete(await db.get(Convoy, zwei_id))
            await db.commit()


@pytest.mark.parametrize("roh, erwartet", [
    (None, "unbekannt"),
    ("   ", "unbekannt"),
    ("Fritz\x00\x1b[31m\nRot\u202e", "Fritz [31m Rot"),
    ("F" * 300, "F" * 255),
    ("Fritz 🚚👨\u200d👩\u200d👧", "Fritz 🚚👨\u200d👩\u200d👧"),
])
async def test_profilname_bereinigt(aktion, seite, graph, roh, erwartet):
    await _verbunden(aktion, seite, name=roh)
    await _lauf(aktion, _bild(graph, sek=10), name=roh)
    [post] = await _beitraege(seite)
    assert post.sender_name == erwartet


async def test_fehlender_profilname_loescht_den_gespeicherten_nicht(aktion, seite, graph):
    await _verbunden(aktion, seite, name="Fahrer Fritz")
    await _lauf(aktion, _bild(graph, sek=10), name=None)
    [post] = await _beitraege(seite)
    assert post.sender_name == "Fahrer Fritz"
    [absender] = await _absender(aktion.org_id)
    assert absender.profil_name == "Fahrer Fritz"


async def test_fehler_nach_teilverarbeitung_steht_im_log(caplog):
    """Ist die Eingangszeile schon ausgetragen, wiederholt nichts mehr — das Log
    muss es trotzdem sagen (ohne Nummer)."""

    class Sitzung:
        async def get(self, *_):
            return None

    class Lauf:
        db = Sitzung()

    n = aw._Nachricht(
        wamid="wamid.x", m={}, nummer=NUMMER, wa_hash="abcdef0123456789", zeit=T0, name=None,
    )
    with caplog.at_level(logging.WARNING, logger=aw.logger.name):
        await aw._fehlgeschlagen(Lauf(), "wamid.x", n, RuntimeError("Audit kaputt"))
    assert "Teilverarbeitung" in caplog.text and "abcdef01" in caplog.text
    assert NUMMER not in caplog.text


async def test_show_sender_aus_kein_name(aktion, seite, graph):
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTracker).where(PublicTracker.id == seite).values(show_sender=False))
        await db.commit()
    await _verbunden(aktion, seite)
    await _lauf(aktion, _bild(graph, sek=10))
    [post] = await _beitraege(seite)
    assert post.sender_name is None


async def test_zwei_laeufe_ein_beitrag(aktion, seite, graph):
    await _verbunden(aktion, seite)
    graph.verzoegerung = 0.05
    await _eingang(aktion.org_id, _bild(graph, sek=10))
    ergebnis = await asyncio.gather(aw.einmal_verarbeiten(aktion.org_id), aw.einmal_verarbeiten(aktion.org_id))
    assert sorted(ergebnis) == [0, 1]
    assert len(await _beitraege(seite)) == 1
    assert len(graph.abrufe) == 1


async def test_fehler_dreimal_dann_weg(aktion, seite, graph, caplog):
    await _verbunden(aktion, seite)
    m = _bild(graph, sek=10)
    graph.kaputt.add(m["image"]["id"])
    await _eingang(aktion.org_id, m)
    jetzt = datetime.now(timezone.utc)
    for versuch in range(1, aw.WA_EINGANG_VERSUCHE):
        assert await aw.einmal_verarbeiten(aktion.org_id, jetzt) == 0
        [zeile] = await _eingaenge(aktion.org_id)
        assert zeile.versuche == versuch
        jetzt += aw.WA_WIEDERHOLEN_NACH * versuch
    with caplog.at_level(logging.INFO):
        await aw.einmal_verarbeiten(aktion.org_id, jetzt)
    assert await _eingaenge(aktion.org_id) == []
    assert await _beitraege(seite) == []
    assert kennung_hash(NUMMER, aw.ZWECK_NUMMER)[:8] in caplog.text


async def test_abgelaufener_token_steht_in_der_karte(aktion, seite, graph):
    """Lehnt Meta den Token ab (190), sieht der Admin es — die Annahme läuft weiter."""
    await _verbunden(aktion, seite)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerWhatsApp).values(status="ok", last_error=None))
        await db.commit()
    m = _bild(graph, sek=10)
    graph.kaputt.add(m["image"]["id"])
    graph.fehlercode = 190
    assert await _lauf(aktion, m) == 0
    async with AsyncSessionLocal() as db:
        z = await db.get(PublicTrackerWhatsApp, aktion.org_id)
    assert (z.status, z.last_error) == ("ungueltig", "Session has expired")
    [zeile] = await _eingaenge(aktion.org_id)
    assert zeile.versuche == 1

    # Ein vorübergehender Fehler (Code 2) ändert am Status nichts.
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerWhatsApp).values(status="ok", last_error=None))
        await db.commit()
    graph.fehlercode = 2
    await aw.einmal_verarbeiten(aktion.org_id, datetime.now(timezone.utc) + aw.WA_WIEDERHOLEN_NACH)
    async with AsyncSessionLocal() as db:
        assert (await db.get(PublicTrackerWhatsApp, aktion.org_id)).status == "ok"


async def test_fehler_haelt_spaetere_nicht_auf_und_reihenfolge_bleibt(aktion, seite, graph):
    """Scheitert ein Bild, wartet der Rest desselben Absenders; andere laufen weiter."""
    await _verbunden(aktion, seite)
    await _verbunden(aktion, seite, nummer=ANDERE)
    kaputt = _bild(graph, sek=10)
    graph.kaputt.add(kaputt["image"]["id"])
    await _lauf(aktion, kaputt, _bild(graph, sek=11), _bild(graph, von=ANDERE, sek=12))
    assert [p.sender_wa_id is not None for p in await _beitraege(seite)] == [True]
    assert len(await _eingaenge(aktion.org_id)) == 2
    graph.kaputt.clear()
    await aw.einmal_verarbeiten(aktion.org_id, datetime.now(timezone.utc) + aw.WA_WIEDERHOLEN_NACH)
    posts = await _beitraege(seite)
    assert len(posts) == 2 and len(posts[1].photos) == 2


async def test_wiederholung_gestaffelt(aktion, seite, graph):
    """Nach einem Fehlversuch nicht gleich wieder, sondern erst nach
    ``versuche × WA_WIEDERHOLEN_NACH`` — und spätere Nachrichten derselben Nummer warten mit."""
    await _verbunden(aktion, seite)
    m = _bild(graph, sek=10)
    graph.kaputt.add(m["image"]["id"])
    await _eingang(aktion.org_id, m, _bild(graph, sek=11))
    jetzt = datetime.now(timezone.utc)
    assert await aw.einmal_verarbeiten(aktion.org_id, jetzt) == 0
    graph.kaputt.clear()
    abrufe = len(graph.abrufe)
    # Gleich danach: nicht dran, und das zweite Bild wartet mit.
    assert await aw.einmal_verarbeiten(aktion.org_id, jetzt + timedelta(seconds=10)) == 0
    assert len(graph.abrufe) == abrufe and len(await _eingaenge(aktion.org_id)) == 2
    # Nach der Pause: beide, in der Reihe, als ein Beitrag.
    assert await aw.einmal_verarbeiten(aktion.org_id, jetzt + aw.WA_WIEDERHOLEN_NACH + timedelta(seconds=5)) == 2
    [post] = await _beitraege(seite)
    assert len(post.photos) == 2


async def test_runde_ohne_whatsapp_raeumt_auf(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "whatsapp_enabled", False)
    aufgeraeumt, verarbeitet = [], []

    async def aufraeumen(jetzt=None):
        aufgeraeumt.append(1)

    async def verarbeiten(org_id, *a, **kw):
        verarbeitet.append(org_id)
        return 0

    monkeypatch.setattr(aw, "aufraeumen", aufraeumen)
    monkeypatch.setattr(aw, "einmal_verarbeiten", verarbeiten)
    zuletzt = await aw.schleifen_runde(float("-inf"))
    assert aufgeraeumt == [1] and verarbeitet == []
    # Höchstens stündlich.
    assert await aw.schleifen_runde(zuletzt) == zuletzt and aufgeraeumt == [1]


async def test_runde_uebersteht_fehler_einer_organisation(aktion, seite, graph, monkeypatch):
    """Scheitert der Durchgang einer Organisation, laufen die anderen weiter."""
    from app.config import settings

    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    await _eingang(aktion.org_id, _text("hallo"))
    aufrufe = []

    async def kaputt(org_id, *a, **kw):
        aufrufe.append(org_id)
        raise RuntimeError("kaputt")

    monkeypatch.setattr(aw, "einmal_verarbeiten", kaputt)
    await aw.schleifen_runde(1e18)  # ohne Aufräumen; wirft nicht
    assert aktion.org_id in aufrufe

    # Und die Schleife selbst endet nicht an einer kaputten Runde.
    runden = []

    async def runde(zuletzt):
        runden.append(1)
        if len(runden) == 1:
            raise RuntimeError("kaputt")
        if len(runden) == 3:
            raise asyncio.CancelledError
        return zuletzt

    monkeypatch.setattr(aw, "schleifen_runde", runde)
    with pytest.raises(asyncio.CancelledError):
        await aw.whatsapp_schleife(intervall=0)
    assert len(runden) == 3


async def test_nummer_nie_im_klartext(aktion, seite, graph, caplog):
    caplog.set_level(logging.DEBUG)
    await _verbunden(aktion, seite)
    kaputt = _bild(graph, sek=3)
    graph.kaputt.add(kaputt["image"]["id"])
    await _lauf(aktion, _bild(graph, "Hallo", sek=10), _text("https://www.instagram.com/p/Abc/", sek=60))
    await _lauf(aktion, _text("hallo", von=ANDERE))
    await _eingang(aktion.org_id, kaputt)
    for versuch in range(aw.WA_EINGANG_VERSUCHE):
        spaeter = datetime.now(timezone.utc) + aw.WA_WIEDERHOLEN_NACH * versuch * 2
        await aw.einmal_verarbeiten(aktion.org_id, spaeter)
    assert len(await _beitraege(seite)) == 2
    for nummer in (NUMMER, ANDERE):
        assert nummer not in caplog.text
    async with AsyncSessionLocal() as db:
        tabellen = (await db.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
            "AND (table_name LIKE 'public_tracker%' OR table_name LIKE 'audit_log%')"
        ))).scalars().all()
        assert "public_tracker_wa_absender" in tabellen
        for t in tabellen:
            treffer = (await db.execute(text(
                f'SELECT count(*) FROM "{t}" x WHERE x::text LIKE :n OR x::text LIKE :m'
            ), {"n": f"%{NUMMER}%", "m": f"%{ANDERE}%"})).scalar_one()
            assert treffer == 0, t


async def test_ohne_zugang_nichts(aktion, seite, graph):
    async with AsyncSessionLocal() as db:
        await db.delete(await db.get(PublicTrackerWhatsApp, aktion.org_id))
        await db.commit()
    await _eingang(aktion.org_id, _text("hallo"))
    assert await aw.einmal_verarbeiten(aktion.org_id) == 0
    assert graph.gesendet == []


# ── Aufräumen ──────────────────────────────────────────────────────────────


async def test_aufraeumen_nach_14_tagen(aktion, seite, graph):
    await _verbunden(aktion, seite)
    await _verbunden(aktion, seite, nummer=ANDERE)
    jetzt = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerWaAbsender).where(
            PublicTrackerWaAbsender.wa_hash == kennung_hash(NUMMER, aw.ZWECK_NUMMER)
        ).values(letzte_nachricht_at=jetzt - aw.WA_VERBINDUNG_MAX_RUHE - timedelta(minutes=1)))
        await db.execute(update(PublicTrackerWaAbsender).where(
            PublicTrackerWaAbsender.wa_hash == kennung_hash(ANDERE, aw.ZWECK_NUMMER)
        ).values(letzte_nachricht_at=jetzt - aw.WA_VERBINDUNG_MAX_RUHE + timedelta(hours=1)))
        db.add(PublicTrackerWaEingang(wamid="wamid.alt", organization_id=aktion.org_id,
                                      nutzlast={"enc": "x"}, created_at=jetzt - timedelta(hours=25)))
        db.add(PublicTrackerWaEingang(wamid="wamid.frisch", organization_id=aktion.org_id,
                                      nutzlast={"enc": "x"}, created_at=jetzt - timedelta(hours=1)))
        await db.commit()
    await aw.aufraeumen(jetzt)
    [bleibt] = await _absender(aktion.org_id)
    assert decrypt_secret(bleibt.wa_enc) == ANDERE
    assert [z.wamid for z in await _eingaenge(aktion.org_id)] == ["wamid.frisch"]


async def test_aufraeumen_codes(aktion, seite, graph):
    abgelaufen = await _code(seite, aktion.convoy_id, gueltig=timedelta(minutes=-1))
    gueltig = await _code(seite, aktion.convoy_id)
    await aw.aufraeumen()
    async with AsyncSessionLocal() as db:
        assert await db.get(PublicTrackerCode, code_hash(abgelaufen)) is None
        assert await db.get(PublicTrackerCode, code_hash(gueltig)) is not None


async def test_aufraeumen_presse_links(aktion, seite, graph):
    jetzt = datetime.now(timezone.utc)
    lang = timedelta(days=31)

    def link(name, **felder):
        return PublicTrackerPresseLink(
            tracker_id=seite, name=name, token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            expires_at=felder.pop("expires_at", jetzt + timedelta(days=5)), **felder,
        )

    async with AsyncSessionLocal() as db:
        db.add_all([
            link("gesperrt-alt", revoked_at=jetzt - lang),
            link("gesperrt-frisch", revoked_at=jetzt - timedelta(days=2)),
            link("abgelaufen-alt", expires_at=jetzt - lang),
            link("abgelaufen-frisch", expires_at=jetzt - timedelta(days=2)),
            link("aktiv"),
        ])
        await db.commit()
    await aw.aufraeumen(jetzt)
    async with AsyncSessionLocal() as db:
        namen = sorted((await db.execute(
            select(PublicTrackerPresseLink.name).where(PublicTrackerPresseLink.tracker_id == seite)
        )).scalars())
    assert namen == ["abgelaufen-frisch", "aktiv", "gesperrt-frisch"]


def test_kurzfassungen_sagen_das_noetige():
    """Die Antworten an Fahrer sind Kurzfassungen von wiki/WhatsApp-Fotos-posten.md;
    was ein Fahrer wissen muss, steht darin."""
    verbunden = aw.TEXT_WA_VERBUNDEN.format(konvoi="Konvoi Albanien", seite="Aktion", minuten=120)
    assert "120 Minuten" in verbunden and "verzögert" in verbunden
    assert "Presse" in verbunden
    assert "stopp" in verbunden and "hilfe" in verbunden
    hilfe = aw.TEXT_WA_HILFE
    assert "Fotos" in hilfe
    assert "Videos bis 60 Sekunden" in hilfe
    assert "Links" in hilfe
    assert "stopp" in hilfe and "Verzögerung" in hilfe


def test_beitragszeile_nennt_die_quelle():
    """Die Presse-Ansicht zeigt, woher ein Beitrag kam; an den EventTracker geht es nicht."""
    from app.api.routes.aktionsseite_telegram import BeitragZeile

    assert "quelle" in BeitragZeile.model_fields
