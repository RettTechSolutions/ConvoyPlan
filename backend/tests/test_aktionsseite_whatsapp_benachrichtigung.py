"""Aktionsseite: WhatsApp — wer wird benachrichtigt, wenn Beiträge öffentlich werden
oder auf Freigabe warten.

Gegen gestellte Graph- und Bot-API (``httpx.MockTransport``), mit echter
Datenbank. Zusagen aus dem Entwurf, Teil 2: Ein Absender erfährt **einmal**,
dass seine Beiträge öffentlich sind (mit dem öffentlichen Text, nie dem
Rohtext), nur im 24-Stunden-Fenster, nie bei Ablehnung. Die Telegram-Gruppe
bekommt eine Zeile ohne Foto, Text, Namen und Knöpfe — gebündelt, mit eigenem
Zeitstempel, ohne die Telegram-Ansagen anzutasten.
"""
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerChat,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerTelegram,
    PublicTrackerWaAbsender,
)
from app.services import aktionsseite_freigabe as freigabe
from app.services import aktionsseite_telegram as tg
from app.services import aktionsseite_whatsapp as aw
from app.services.crypto import encrypt_secret
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    fahrt,
    reset_db_engine,
    seite_anlegen,
    verlauf,
)
from tests.test_aktionsseite_telegram import telegram  # noqa: F401 — Fixture
from tests.test_aktionsseite_whatsapp import (  # noqa: F401 — Fixtures und Helfer
    ANDERE,
    NUMMER,
    _absender,
    _verbunden,
    graph,
    seite,
)

GRUPPE = -100555
JETZT = datetime.now(timezone.utc)


async def _seite(seite_id) -> PublicTracker:
    from sqlalchemy.orm import selectinload

    async with AsyncSessionLocal() as db:
        return (await db.execute(
            select(PublicTracker).where(PublicTracker.id == seite_id).options(selectinload(PublicTracker.convoys))
        )).scalar_one()


async def _beitrag(seite_id, convoy_id, absender: PublicTrackerWaAbsender | None, *, status="freigegeben",
                   text="Grenze geschafft", roh="Wir stehen an der A3 bei Würzburg", taken=None) -> uuid.UUID:
    async with AsyncSessionLocal() as db:
        p = PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=seite_id, convoy_id=convoy_id, quelle="whatsapp",
            wa_message_id=f"wamid.{uuid.uuid4().hex}", sender_wa_id=absender.id if absender else None,
            taken_at=taken or JETZT - timedelta(hours=3), status=status, text_raw=roh, text_public=text,
            sender_name="Fahrer Fritz",
        )
        foto = PublicTrackerPhoto(public_id=secrets.token_urlsafe(16), position=0, width=4, height=3)
        p.photos.append(foto)
        db.add(p)
        await db.flush()
        db.add(PublicTrackerPhotoData(photo_id=foto.id, gross=b"RIFFgross", klein=b"RIFFklein"))
        await db.commit()
        return p.id


async def _posts(*ids) -> list[PublicTrackerPost]:
    async with AsyncSessionLocal() as db:
        return list((await db.execute(select(PublicTrackerPost).where(PublicTrackerPost.id.in_(ids)))).scalars())


async def _benachrichtigen(seite_id, *ids, jetzt=None) -> int:
    s = await _seite(seite_id)
    posts = await _posts(*ids)
    async with AsyncSessionLocal() as db:
        return await aw.absender_benachrichtigen(db, s, posts, jetzt or datetime.now(timezone.utc))


async def _zwei_fahrer(aktion, seite):
    await _verbunden(aktion, seite)
    await _verbunden(aktion, seite, nummer=ANDERE)
    a, b = await _absender(aktion.org_id)
    return a, b


# ── Absender ───────────────────────────────────────────────────────────────


async def test_oeffentlich_eine_nachricht_je_absender(aktion, seite, graph):
    a, b = await _zwei_fahrer(aktion, seite)
    vorher = len(graph.gesendet)
    p1 = await _beitrag(seite, aktion.convoy_id, a, text="Erste Rast")
    p2 = await _beitrag(seite, aktion.convoy_id, a, text="Zweite Rast")
    p3 = await _beitrag(seite, aktion.convoy_id, b, text="Grenze geschafft", roh="Wir stehen in Passau, Hotel Krone")
    assert await _benachrichtigen(seite, p1, p2, p3) == 2
    neu = graph.gesendet[vorher:]
    assert len(neu) == 2
    an_a = graph.an(NUMMER)[-1]
    assert an_a.startswith("🌍 2 Beiträge von dir aus „Konvoi Bosnien“ sind jetzt auf der Aktionsseite")
    an_b = graph.an(ANDERE)[-1]
    assert "Dein Beitrag aus „Konvoi Bosnien“ ist jetzt auf der Aktionsseite „Weihnachtskonvois 2026“" in an_b
    # Der öffentliche Text, nie der Rohtext (darin steht der Standort).
    assert "„Grenze geschafft“" in an_b
    assert "Passau" not in an_b and "Krone" not in an_b


async def test_nach_24h_keine_nachricht(aktion, seite, graph):
    a, _ = await _zwei_fahrer(aktion, seite)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerWaAbsender).where(PublicTrackerWaAbsender.id == a.id).values(
            letzte_nachricht_at=datetime.now(timezone.utc) - aw.WA_ANTWORTFENSTER - timedelta(minutes=1)
        ))
        await db.commit()
    vorher = len(graph.gesendet)
    p = await _beitrag(seite, aktion.convoy_id, a)
    assert await _benachrichtigen(seite, p) == 0
    assert len(graph.gesendet) == vorher


async def test_ablehnung_keine_nachricht(aktion, seite, graph):
    a, _ = await _zwei_fahrer(aktion, seite)
    vorher = len(graph.gesendet)
    abgelehnt = await _beitrag(seite, aktion.convoy_id, a, status="abgelehnt")
    # Auch über den echten Weg: Ablehnen setzt nie „öffentlich seit“.
    [post] = await _posts(abgelehnt)
    assert post.public_since is None
    assert await tg.oeffentlich_markieren() == 0
    assert len(graph.gesendet) == vorher


async def test_telegram_posts_ohne_absender_und_fehler_nur_ins_log(aktion, seite, graph, caplog):
    a, _ = await _zwei_fahrer(aktion, seite)
    ohne = await _beitrag(seite, aktion.convoy_id, None)
    mit = await _beitrag(seite, aktion.convoy_id, a)

    async def _kaputt(self, an, text_):
        raise aw.wa.WhatsAppFehler(131047, f"Re-engagement message {NUMMER}")

    aw.wa.WhatsAppApi.text, original = _kaputt, aw.wa.WhatsAppApi.text
    try:
        with caplog.at_level(logging.INFO):
            assert await _benachrichtigen(seite, ohne, mit) == 0
    finally:
        aw.wa.WhatsAppApi.text = original
    # Weder die Nummer noch ihr Hash im Klartext im Log; höchstens ``wa_hash[:8]``.
    assert NUMMER not in caplog.text
    assert a.wa_hash not in caplog.text


async def test_ueber_oeffentlich_markieren_ohne_telegram(aktion, client, seite, graph):
    """Die Schleife der Telegram-Seite markiert „öffentlich seit“ für jeden Weg
    (Telegram-Knopf, Admin, Presse-Link) — und benachrichtigt auch ohne Bot."""
    a, _ = await _zwei_fahrer(aktion, seite)
    await verlauf(aktion, fahrt(aktion.spitze, datetime.now(timezone.utc), 300))
    p = await _beitrag(seite, aktion.convoy_id, a, text="Grenze geschafft")
    vorher = len(graph.an(NUMMER))
    assert await tg.oeffentlich_markieren() == 1
    [neu] = graph.an(NUMMER)[vorher:]
    assert "„Grenze geschafft“" in neu
    # Nur einmal.
    assert await tg.oeffentlich_markieren() == 0
    assert len(graph.an(NUMMER)) == vorher + 1
    [post] = await _posts(p)
    assert post.public_since is not None


async def test_freigabe_ueber_presse_oder_admin_weg_loest_aus(aktion, client, seite, graph):
    """``aktionsseite_freigabe.aendern`` setzt nur den Status; öffentlich wird
    es in ``oeffentlich_markieren`` — dort hängt die Nachricht für alle Wege."""
    a, _ = await _zwei_fahrer(aktion, seite)
    await verlauf(aktion, fahrt(aktion.spitze, datetime.now(timezone.utc), 300))
    p = await _beitrag(seite, aktion.convoy_id, a, status="wartet", text="Per Presse-Link")
    s = await _seite(seite)
    async with AsyncSessionLocal() as db:
        [post] = (await db.execute(select(PublicTrackerPost).where(PublicTrackerPost.id == p))).scalars()
        freigabe.aendern(
            post, s, aktion="frei", text_public=freigabe.LEER, not_before=freigabe.LEER,
            wer=freigabe.Pruefer(), jetzt=datetime.now(timezone.utc),
        )
        await db.commit()
    vorher = len(graph.an(NUMMER))
    await tg.oeffentlich_markieren()
    assert len(graph.an(NUMMER)) == vorher + 1


# ── Telegram-Gruppe ────────────────────────────────────────────────────────


async def _gruppe(aktion, seite, *, thema: int | None = None, bot=True, status="bereit") -> None:
    async with AsyncSessionLocal() as db:
        if bot:
            db.add(PublicTrackerTelegram(
                organization_id=aktion.org_id, bot_token_enc=encrypt_secret("123456:ABCdefGhIJKlmnoPQRstuVWXyz_0123456"),
                bot_username="AktionsBot", status=status,
            ))
        db.add(PublicTrackerChat(tracker_id=seite, convoy_id=aktion.convoy_id, chat_id=GRUPPE, thread_id=thema))
        await db.commit()


async def _chat() -> PublicTrackerChat:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(PublicTrackerChat))).scalar_one()


def _zeilen(telegram) -> list[dict]:
    return telegram.gesendet("sendMessage")


async def test_hinweis_ohne_foto_name_knoepfe(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet", text="Geheim-Text", roh="Roh-Text Passau")
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    assert await _hinweis(aktion) == 1
    [zeile] = _zeilen(telegram)
    assert zeile["chat_id"] == GRUPPE
    assert zeile["text"] == "📱 2 Beiträge per WhatsApp warten auf Presse — freigeben im Presse-Link."
    assert "reply_markup" not in zeile
    assert "message_thread_id" not in zeile
    assert "Fritz" not in zeile["text"] and "Geheim" not in zeile["text"] and "Passau" not in zeile["text"]
    assert not telegram.gesendet("sendPhoto")


async def test_hinweis_einzahl(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    await _hinweis(aktion)
    [zeile] = _zeilen(telegram)
    assert zeile["text"] == "📱 1 Beitrag per WhatsApp wartet auf Presse — freigeben im Presse-Link."


async def _hinweis(aktion, jetzt=None) -> int:
    async with AsyncSessionLocal() as db:
        return await aw.telegram_hinweis(db, aktion.org_id, jetzt or datetime.now(timezone.utc))


async def test_hinweis_gebuendelt(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    jetzt = datetime.now(timezone.utc)
    assert await _hinweis(aktion, jetzt) == 1
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    # Drei Beiträge in fünf Minuten: eine Zeile, die Pause hält die nächste zurück …
    assert await _hinweis(aktion, jetzt + timedelta(minutes=5)) == 0
    assert len(_zeilen(telegram)) == 1
    # … und danach kommt sie mit der vollen Zahl.
    assert await _hinweis(aktion, jetzt + aw.PRESSE_HINWEIS_PAUSE + timedelta(seconds=1)) == 1
    assert _zeilen(telegram)[-1]["text"].startswith("📱 3 Beiträge per WhatsApp warten")
    # Nichts Neues seit der Zeile: keine Wiederholung für dieselben Beiträge.
    assert await _hinweis(aktion, jetzt + 3 * aw.PRESSE_HINWEIS_PAUSE) == 0
    assert len(_zeilen(telegram)) == 2


async def test_kein_hinweis_ohne_gruppe_oder_bot(aktion, seite, graph, telegram, monkeypatch):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    # Weder Bot noch Gruppe.
    assert await _hinweis(aktion) == 0
    # Gruppe, aber kein Bot.
    await _gruppe(aktion, seite, bot=False)
    assert await _hinweis(aktion) == 0
    # Bot ungültig.
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerTelegram(
            organization_id=aktion.org_id, bot_token_enc=encrypt_secret("123456:ABCdefGhIJKlmnoPQRstuVWXyz_0123456"),
            status="ungueltig",
        ))
        await db.commit()
    assert await _hinweis(aktion) == 0
    # Bot gültig, Telegram aus.
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerTelegram).values(status="bereit"))
        await db.commit()
    monkeypatch.setattr(aw.settings, "telegram_enabled", False)
    assert await _hinweis(aktion) == 0
    monkeypatch.setattr(aw.settings, "telegram_enabled", True)
    assert not _zeilen(telegram)
    assert (await _chat()).wa_hinweis_at is None


async def test_kein_hinweis_ohne_wartende_whatsapp_beitraege(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="freigegeben")
    await _beitrag(seite, aktion.convoy_id, a, status="abgelehnt")
    assert await _hinweis(aktion) == 0
    assert not _zeilen(telegram)


async def test_hinweis_im_thema(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite, thema=77)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    assert await _hinweis(aktion) == 1
    [zeile] = _zeilen(telegram)
    assert (zeile["chat_id"], zeile["message_thread_id"]) == (GRUPPE, 77)


async def test_gedrosselt_wird_nicht_nachgeholt(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    telegram.fehler["sendMessage"] = (429, "Too Many Requests: retry after 30")
    assert await _hinweis(aktion) == 0
    del telegram.fehler["sendMessage"]
    # Die Zeile entfällt; der nächste Durchgang schickt sie nicht nach.
    assert await _hinweis(aktion) == 0
    assert (await _chat()).wa_hinweis_at is not None


async def test_telegram_ansage_unberuehrt(aktion, seite, graph, telegram):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    zeit = datetime.now(timezone.utc) - timedelta(minutes=1)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerChat).values(ansage_grund="seite_zu", ansage_at=zeit))
        await db.commit()
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    assert await _hinweis(aktion) == 1
    chat = await _chat()
    assert (chat.ansage_grund, chat.ansage_at) == ("seite_zu", zeit)
    assert chat.wa_hinweis_at is not None


async def test_schleife_ruft_hinweis_nach_der_verarbeitung(aktion, seite, graph, telegram, monkeypatch):
    a, _ = await _zwei_fahrer(aktion, seite)
    await _gruppe(aktion, seite)
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    await aw.schleifen_runde(0.0)
    assert len(_zeilen(telegram)) == 1
    # Ist WhatsApp abgeschaltet, schreibt die Schleife nichts.
    await _beitrag(seite, aktion.convoy_id, a, status="wartet")
    monkeypatch.setattr(aw.settings, "whatsapp_enabled", False)
    async with AsyncSessionLocal() as db:
        await db.execute(update(PublicTrackerChat).values(wa_hinweis_at=None))
        await db.commit()
    await aw.schleifen_runde(0.0)
    assert len(_zeilen(telegram)) == 1
