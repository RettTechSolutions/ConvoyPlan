"""Aktionsseite: aus Bild, Video oder Link wird ein Beitrag — für jeden Kanal.

Was ein Kanal (Telegram, WhatsApp) nicht für sich hat: der Beitrag selbst, seine
Bilder, die Tagesgrenzen, der Name des Absenders und der gekürzte Text. Was
Kanal-Sache bleibt: Nachrichten lesen, Dateien holen, Karten und Antworten,
Albumbildung, Themen. Die Funktionen hier kennen keine Bot-API; sie bekommen
fertig Geholtes und werfen getypte Fehler, aus denen der Kanal seine Antwort
macht. Das Verzögern und Platzieren geschieht nicht hier, sondern beim Ausliefern
(``aktionsseite.beitrag_sichtbar``).

Grenzen gelten je Konvoi und Kanal (``quelle``): Wer in Telegram sein Tageslimit
erreicht, nimmt WhatsApp nichts weg.
"""
import re
import secrets
import unicodedata
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.public_tracker import (
    BEITRAG_TEXT_MAX,
    PublicTracker,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerVideo,
)
from app.services import aktionsseite_bild, aktionsseite_link, aktionsseite_video

BILDER_JE_TAG = 300
LINKS_JE_TAG = 100
VIDEOS_JE_TAG = 50


class VideoAus(Exception):
    """Diese Instanz nimmt keine Videos an (kein Medien-Container)."""


class VideoZuLang(Exception):
    """Länger als ``aktionsseite_video.MAX_SEKUNDEN``."""


# Richtungswechsel (bidi) und Zeilentrenner: Sie verdrehen oder zerreißen die
# Karte und die Presse-Ansicht. Der Verbinder in Emoji (U+200D) bleibt.
_NAME_WEG = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069\u2028\u2029]")


def _sauber(name: str) -> str:
    """Steuerzeichen und Richtungswechsel zu Leerzeichen, Leerraum zusammengefasst."""
    name = "".join(" " if unicodedata.category(c) == "Cc" else c for c in name)
    return " ".join(_NAME_WEG.sub(" ", name).split())


def name_bereinigen(person: dict | str | None) -> str:
    """Anzeigename aus einem Telegram-``from`` (Vor-, Nachname, Benutzername)
    oder einem Klartext-Namen (WhatsApp-Profil); ohne Steuerzeichen, nie leer,
    höchstens 255 Zeichen."""
    if isinstance(person, str):
        return _sauber(person)[:255] or "unbekannt"
    if not person:
        return "unbekannt"
    teile = [_sauber(t) for t in (person.get("first_name"), person.get("last_name")) if t]
    return (" ".join(t for t in teile if t) or _sauber(person.get("username") or "") or "unbekannt")[:255]


def absender(seite: PublicTracker, name: str | None) -> str | None:
    """Der Name für die Karte — nur, wenn die Seite ihn zeigen soll (§ 14.4)."""
    return name_bereinigen(name) if seite.show_sender else None


def kuerzen(text_: str | None) -> str | None:
    if not text_ or not text_.strip():
        return None
    text_ = text_.strip()
    return text_ if len(text_) <= BEITRAG_TEXT_MAX else text_[: BEITRAG_TEXT_MAX - 1] + "…"


async def heute(
    db: AsyncSession, tracker_id, convoy_id, quelle: str,
    art: Literal["bild", "video", "link"], jetzt: datetime,
) -> int:
    """Was dieser Konvoi über diesen Kanal in den letzten 24 Stunden angenommen
    hat. Vorschaubilder zählen bei den Links, Standbilder bei den Videos."""
    seit = jetzt - timedelta(days=1)
    je_konvoi = (
        PublicTrackerPost.tracker_id == tracker_id,
        PublicTrackerPost.convoy_id == convoy_id,
        PublicTrackerPost.quelle == quelle,
        PublicTrackerPost.created_at > seit,
    )
    if art == "bild":
        stmt = select(func.count()).select_from(PublicTrackerPhoto).join(PublicTrackerPost).where(
            *je_konvoi, PublicTrackerPost.link_url.is_(None), ~PublicTrackerPost.video.has()
        )
    elif art == "video":
        stmt = select(func.count()).select_from(PublicTrackerVideo).join(PublicTrackerPost).where(*je_konvoi)
    else:
        stmt = select(func.count()).select_from(PublicTrackerPost).where(
            *je_konvoi, PublicTrackerPost.link_url.is_not(None)
        )
    return (await db.execute(stmt)).scalar_one()


def neuer_beitrag(
    *, tracker_id, convoy_id, quelle: str, taken_at: datetime,
    text_: str | None, sender_name: str | None, **kanal,
) -> PublicTrackerPost:
    """Ein Beitrag im Zustand „wartet“, noch nicht in der Sitzung. ``kanal``
    trägt die Spalten des Kanals (``chat_id``, ``message_id``, ``media_group_id``,
    ``sender_telegram_id``, ``wa_message_id``, ``sender_wa_id``) und was sonst
    am Beitrag steht (``link_url``). ``taken_at`` ist die Zeit der Nachricht,
    nicht EXIF: Das stellt jedes Handy anders und lässt sich frei setzen."""
    return PublicTrackerPost(
        public_id=secrets.token_urlsafe(16), tracker_id=tracker_id, convoy_id=convoy_id,
        quelle=quelle, taken_at=taken_at, status="wartet",
        text_raw=text_, text_public=kuerzen(text_), sender_name=sender_name,
        photos=[], **kanal,
    )


async def bild_anhaengen(
    db: AsyncSession, post: PublicTrackerPost, bild: aktionsseite_bild.Bild
) -> PublicTrackerPhoto:
    """Hängt ein Bild hinten an (flush, kein commit). Der Beitrag muss in der
    Sitzung sein."""
    foto = PublicTrackerPhoto(
        public_id=secrets.token_urlsafe(16), position=len(post.photos),
        width=bild.breite, height=bild.hoehe,
    )
    post.photos.append(foto)
    await db.flush()
    db.add(PublicTrackerPhotoData(photo_id=foto.id, gross=bild.gross, klein=bild.klein))
    return foto


async def link_beitrag(
    db: AsyncSession, *, tracker_id, convoy_id, quelle: str, taken_at: datetime,
    text_: str | None, sender_name: str | None, link: aktionsseite_link.Link,
    vorschau: aktionsseite_bild.Bild | None, **kanal,
) -> PublicTrackerPost | None:
    """Ein Link statt eines Fotos (§ 11); ``vorschau`` ist sein einziges Bild.
    Legt an und committet. ``None``, wenn es die Nachricht schon gab."""
    post = neuer_beitrag(
        tracker_id=tracker_id, convoy_id=convoy_id, quelle=quelle, taken_at=taken_at,
        text_=text_, sender_name=sender_name, link_url=link.url, link_dienst=link.dienst, **kanal,
    )
    db.add(post)
    try:
        # Auch das flush kann an der Nachrichten-Kennung scheitern.
        if vorschau is not None:
            await bild_anhaengen(db, post, vorschau)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        return None
    return post


def video_vorpruefen(sekunden: float | None) -> None:
    """Was vorab feststeht, bevor etwas geholt wird. Wirft ``VideoAus`` oder
    ``VideoZuLang``; ``sekunden`` ist die Angabe des Kanals, falls er eine macht."""
    if not aktionsseite_video.an():
        raise VideoAus()
    if (sekunden or 0) > aktionsseite_video.MAX_SEKUNDEN:
        raise VideoZuLang()


async def video_anhaengen(
    db: AsyncSession, post: PublicTrackerPost, video: aktionsseite_video.Video
) -> str:
    """Macht das umgewandelte Video zum Inhalt des Beitrags, das Standbild zu
    seinem einzigen Bild (flush, kein commit). Gibt die Kennung der Datei zurück."""
    eintrag = PublicTrackerVideo(
        public_id=secrets.token_urlsafe(16), width=video.breite, height=video.hoehe,
        seconds=video.sekunden, sound=video.ton, bytes=len(video.mp4),
    )
    post.video = eintrag
    await bild_anhaengen(db, post, video.poster)
    # Erst die Datei, dann die Zeile: Eine Zeile ohne Datei wäre ein Loch auf
    # der Seite, eine Datei ohne Zeile räumt ``aufraeumen`` weg.
    aktionsseite_video.ablegen(eintrag.public_id, video.mp4)
    return eintrag.public_id


async def video_beitrag(
    db: AsyncSession, *, tracker_id, convoy_id, quelle: str, taken_at: datetime,
    text_: str | None, sender_name: str | None, roh: bytes, **kanal,
) -> PublicTrackerPost | None:
    """Ein Video (§ 15) aus den geholten Bytes: neu kodiert im Medien-Container,
    als Datei abgelegt, das Standbild als einziges Bild. Legt an und committet.
    ``aktionsseite_video.VideoFehler`` (Satz für den Absender) steigt durch.
    ``None``, wenn es die Nachricht schon gab."""
    video = await aktionsseite_video.umwandeln(roh)
    post = neuer_beitrag(
        tracker_id=tracker_id, convoy_id=convoy_id, quelle=quelle, taken_at=taken_at,
        text_=text_, sender_name=sender_name, **kanal,
    )
    db.add(post)
    try:
        kennung = await video_anhaengen(db, post, video)
    except IntegrityError:
        await db.rollback()
        return None
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        aktionsseite_video.loeschen(kennung)
        return None
    return post
