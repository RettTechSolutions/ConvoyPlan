"""Aktionsseite: das Anlegen von Beiträgen, das kein Kanal für sich hat.

Zusagen:

- Die Tagesgrenzen zählen je Konvoi und Kanal — 300 Fotos aus Telegram
  verbrauchen nichts von dem, was WhatsApp heute noch darf.
- Der Absender steht nur auf der Karte, wenn die Seite ihn zeigen soll.
- Der öffentliche Text ist auf ``BEITRAG_TEXT_MAX`` gekürzt, leerer Text ist keiner.
- Ein Bild hängt sich an einen Beitrag an, ein Link bringt seine Vorschau mit,
  ein Video braucht Standbild und Datei.
"""
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.database import AsyncSessionLocal
from app.models.public_tracker import (
    BEITRAG_TEXT_MAX,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerVideo,
)
from app.services import aktionsseite_beitrag as beitrag
from app.services import aktionsseite_bild
from app.services import aktionsseite_telegram as tg
from tests.aktionsseite_fixtures import (  # noqa: F401 — Fixtures, per Import aktiviert
    aktion,
    client,
    h,
    reset_db_engine,
    seite_anlegen,
)

JETZT = datetime.now(timezone.utc)


def _pid() -> str:
    return secrets.token_urlsafe(16)


def test_grenzen_stehen_weiter_in_telegram():
    assert (tg.BILDER_JE_TAG, tg.VIDEOS_JE_TAG, tg.LINKS_JE_TAG) == (300, 50, 100)
    assert tg.kuerzen is beitrag.kuerzen


def test_kuerzen_500():
    assert BEITRAG_TEXT_MAX == 500
    assert beitrag.kuerzen("a" * 500) == "a" * 500
    lang = beitrag.kuerzen("a" * 501)
    assert len(lang) == 500 and lang.endswith("…")
    assert beitrag.kuerzen("  Hallo \n") == "Hallo"
    assert beitrag.kuerzen("   ") is None
    assert beitrag.kuerzen(None) is None


def test_absender_aus():
    an, aus = SimpleNamespace(show_sender=True), SimpleNamespace(show_sender=False)
    assert beitrag.absender(an, "Anna Fahrer") == "Anna Fahrer"
    assert beitrag.absender(aus, "Anna Fahrer") is None
    assert beitrag.absender(an, None) == "unbekannt"
    assert beitrag.name_bereinigen({"first_name": "A", "last_name": "B"}) == "A B"
    assert beitrag.name_bereinigen({"username": "ab"}) == "ab"
    assert beitrag.name_bereinigen(None) == "unbekannt"


def test_neuer_beitrag_nimmt_kanalspalten():
    post = beitrag.neuer_beitrag(
        tracker_id=uuid.uuid4(), convoy_id=uuid.uuid4(), quelle="telegram", taken_at=JETZT,
        text_="x" * 600, sender_name="Anna", chat_id=-100, message_id=7, sender_telegram_id=3,
    )
    assert post.status == "wartet" and post.quelle == "telegram"
    assert post.text_raw == "x" * 600 and len(post.text_public) == BEITRAG_TEXT_MAX
    assert (post.chat_id, post.message_id, post.sender_telegram_id) == (-100, 7, 3)
    assert post.sender_name == "Anna" and post.photos == []


async def _belegen(seite_id, convoy_id, quelle: str, n: int, *, link=False, video=False) -> None:
    async with AsyncSessionLocal() as db:
        for _ in range(n):
            p = PublicTrackerPost(
                public_id=_pid(), tracker_id=seite_id, convoy_id=convoy_id, quelle=quelle,
                taken_at=JETZT, status="wartet",
                link_url="https://youtu.be/x" if link else None,
                link_dienst="youtube" if link else None,
            )
            p.photos.append(PublicTrackerPhoto(public_id=_pid(), position=0, width=4, height=3))
            if video:
                p.video = PublicTrackerVideo(
                    public_id=_pid(), width=4, height=3, seconds=1, sound=False, bytes=1
                )
            db.add(p)
        await db.commit()


@pytest.mark.asyncio
async def test_grenze_je_kanal_getrennt(client, aktion):
    seite = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    await _belegen(seite, aktion.convoy_id, "telegram", 300)
    await _belegen(seite, aktion.convoy_id, "telegram", 2, link=True)
    await _belegen(seite, aktion.convoy_id, "telegram", 3, video=True)
    async with AsyncSessionLocal() as db:
        def z(q, art):
            return beitrag.heute(db, seite, aktion.convoy_id, q, art, JETZT)

        assert await z("telegram", "bild") == 300  # Vorschau und Standbild zählen nicht mit
        assert await z("telegram", "link") == 2
        assert await z("telegram", "video") == 3
        for art in ("bild", "link", "video"):
            assert await z("whatsapp", art) == 0
        # Ältere als ein Tag zählen nicht.
        assert await beitrag.heute(
            db, seite, aktion.convoy_id, "telegram", "bild", JETZT + timedelta(days=2)
        ) == 0
        # Ein anderer Konvoi derselben Seite zählt für sich.
        assert await beitrag.heute(db, seite, uuid.uuid4(), "telegram", "bild", JETZT) == 0


@pytest.mark.asyncio
async def test_bild_anhaengen_legt_foto_und_bytes_an(client, aktion):
    seite = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    bild = aktionsseite_bild.Bild(gross=b"g", klein=b"k", breite=4, hoehe=3)
    async with AsyncSessionLocal() as db:
        post = beitrag.neuer_beitrag(
            tracker_id=seite, convoy_id=aktion.convoy_id, quelle="telegram",
            taken_at=JETZT, text_=None, sender_name=None,
        )
        db.add(post)
        await beitrag.bild_anhaengen(db, post, bild)
        zweites = await beitrag.bild_anhaengen(db, post, bild)
        await db.commit()
        assert [f.position for f in post.photos] == [0, 1] and zweites.position == 1
        n = (await db.execute(select(func.count()).select_from(PublicTrackerPhotoData))).scalar_one()
        assert n == 2


@pytest.mark.asyncio
async def test_link_beitrag_bringt_seine_vorschau_mit_und_erkennt_doppelte(client, aktion):
    from app.services import aktionsseite_link

    seite = uuid.UUID((await seite_anlegen(client, aktion))["id"])
    link = aktionsseite_link.bereinigen("https://youtu.be/abc123")
    bild = aktionsseite_bild.Bild(gross=b"g", klein=b"k", breite=4, hoehe=3)

    chat = -secrets.randbelow(10**12) - 1

    async def anlegen():
        async with AsyncSessionLocal() as db:
            return await beitrag.link_beitrag(
                db, tracker_id=seite, convoy_id=aktion.convoy_id, quelle="telegram",
                taken_at=JETZT, text_="Schau", sender_name=None, link=link, vorschau=bild,
                chat_id=chat, message_id=1,
            )

    post = await anlegen()
    assert post.link_url == link.url and post.link_dienst == link.dienst and len(post.photos) == 1
    assert await anlegen() is None  # dieselbe Nachricht zum zweiten Mal


def test_video_vorpruefen(monkeypatch):
    from app.services import aktionsseite_video

    monkeypatch.setattr(aktionsseite_video, "an", lambda: False)
    with pytest.raises(beitrag.VideoAus):
        beitrag.video_vorpruefen(5)
    monkeypatch.setattr(aktionsseite_video, "an", lambda: True)
    beitrag.video_vorpruefen(None)
    beitrag.video_vorpruefen(aktionsseite_video.MAX_SEKUNDEN)
    with pytest.raises(beitrag.VideoZuLang):
        beitrag.video_vorpruefen(aktionsseite_video.MAX_SEKUNDEN + 1)
