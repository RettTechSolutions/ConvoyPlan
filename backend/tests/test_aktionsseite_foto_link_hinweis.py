"""Aktionsseite: Hinweiszeile in der Telegram-Gruppe für Fotos über den Foto-Link.

Wie WhatsApp-Beiträge bekommen sie keine Karte in Telegram. Beide zählen in
**eine** Zeile, ohne Inhalt. Weil der Eingang eines Foto-Link-Beitrags vor der
Bildverarbeitung liegt, gilt für ihn eine Marge — sie darf keine Dauerschleife
erzeugen.
"""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from app.database import AsyncSessionLocal
from app.models.public_tracker import PublicTrackerPost
from app.services import aktionsseite_whatsapp as aw
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    reset_db_engine,
    seite_anlegen,
)
from tests.test_aktionsseite_telegram import telegram  # noqa: F401 — Fixture
from tests.test_aktionsseite_whatsapp_benachrichtigung import _gruppe, _hinweis, _zeilen

EINE = "📷 1 Beitrag wartet auf Presse — freigeben im Presse-Link."


async def _seite(client, aktion) -> uuid.UUID:
    s = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    await _gruppe(aktion, s)
    return s


async def _beitrag(seite_id, convoy_id, *, quelle="foto_link", eingang=None) -> None:
    eingang = eingang or datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        db.add(PublicTrackerPost(
            public_id=secrets.token_urlsafe(16), tracker_id=seite_id, convoy_id=convoy_id, quelle=quelle,
            taken_at=eingang, created_at=eingang, status="wartet",
            text_raw="Geheim-Text", text_public="Geheim-Text", sender_name="Fahrer Fritz",
        ))
        await db.commit()


async def test_foto_link_ohne_whatsapp_ueber_die_schleife(client, aktion, telegram, monkeypatch):
    monkeypatch.setattr(aw.settings, "whatsapp_enabled", False)
    seite = await _seite(client, aktion)
    await _beitrag(seite, aktion.convoy_id)
    await aw.schleifen_runde(0.0)
    [zeile] = _zeilen(telegram)
    assert zeile["text"] == EINE
    assert "reply_markup" not in zeile
    assert "Fritz" not in zeile["text"] and "Geheim" not in zeile["text"]


async def test_foto_link_und_whatsapp_eine_zeile(client, aktion, telegram):
    seite = await _seite(client, aktion)
    await _beitrag(seite, aktion.convoy_id)
    await _beitrag(seite, aktion.convoy_id, quelle="whatsapp")
    assert await _hinweis(aktion) == 1
    [zeile] = _zeilen(telegram)
    assert zeile["text"] == "📷 2 Beiträge warten auf Presse — freigeben im Presse-Link."


async def test_telegram_beitrag_allein_keine_zeile(client, aktion, telegram):
    seite = await _seite(client, aktion)
    await _beitrag(seite, aktion.convoy_id, quelle="telegram")
    assert await _hinweis(aktion) == 0
    assert not _zeilen(telegram)


async def test_waehrend_der_bildverarbeitung_nicht_verschluckt(client, aktion, telegram):
    seite = await _seite(client, aktion)
    h = datetime.now(timezone.utc)
    await _beitrag(seite, aktion.convoy_id, quelle="whatsapp", eingang=h - timedelta(minutes=10))
    assert await _hinweis(aktion, h) == 1
    # Eingang vor der Zeile, sichtbar erst danach.
    await _beitrag(seite, aktion.convoy_id, eingang=h - timedelta(minutes=1))
    spaeter = h + aw.PRESSE_HINWEIS_PAUSE + timedelta(seconds=1)
    assert await _hinweis(aktion, spaeter) == 1
    assert _zeilen(telegram)[-1]["text"].startswith("📷 2 Beiträge")


async def test_marge_wiederholt_nicht_endlos(client, aktion, telegram):
    seite = await _seite(client, aktion)
    h = datetime.now(timezone.utc)
    await _beitrag(seite, aktion.convoy_id, eingang=h - timedelta(seconds=30))
    pause = aw.PRESSE_HINWEIS_PAUSE + timedelta(seconds=1)
    gesendet = [await _hinweis(aktion, h + i * pause) for i in range(5)]
    # Einmal die Zeile, höchstens eine zusätzliche wegen der Marge, dann Ruhe.
    assert gesendet == [1, 1, 0, 0, 0]


async def test_marge_gilt_nur_fuer_foto_link(client, aktion, telegram):
    seite = await _seite(client, aktion)
    h = datetime.now(timezone.utc)
    await _beitrag(seite, aktion.convoy_id, quelle="whatsapp", eingang=h - timedelta(seconds=30))
    assert await _hinweis(aktion, h) == 1
    assert await _hinweis(aktion, h + aw.PRESSE_HINWEIS_PAUSE + timedelta(seconds=1)) == 0
