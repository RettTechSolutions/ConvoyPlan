"""Private Freigabekarten: wartende Beiträge aus Foto-Link und WhatsApp für die Presse.

Spec: docs/superpowers/specs/2026-12-26-private-presse-karte-design.md.

Beiträge aus Telegram haben ihre Karte in der Gruppe; über Foto-Link und
WhatsApp kann dagegen jeder mit dem Code etwas schicken, und die Gruppe ist
größer als die Presse. Ihre Karte geht deshalb nur in den Privatchat
eingetragener Presseleute, und nur mit dem Schalter ``presse_karten_privat``.

Kein Freigabeweg kennt die Karten. ``abgleichen`` läuft nach jedem Abholen
(etwa alle 25 s), vergleicht je Karte, was sie zeigen soll, mit dem, was sie
zeigt (``stand``), und bearbeitet nur die Abweichungen. Der Stand hängt deshalb
nie an der Uhr: Eine Zeit wie „heute 14:50“ änderte um Mitternacht jede Karte.

Vor jedem Aufruf an Telegram ist die Transaktion zu Ende. Der darf eine halbe
Minute dauern, und so lange darf niemand auf eine Sperre warten.
"""
import asyncio
import functools
import hashlib
import io
import json
import logging
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from PIL import Image
from sqlalchemy import and_, cast, delete, exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPhoto,
    PublicTrackerPhotoData,
    PublicTrackerPost,
    PublicTrackerPresse,
    PublicTrackerPresseKarte,
    PublicTrackerPresseLink,
    PublicTrackerVideo,
)
from app.services import aktionsseite, aktionsseite_link
from app.services import aktionsseite_telegram as tg
from app.services.aktionsseite_presse import PRESSE_HINWEIS_PAUSE
from app.services.aktionsseite_whatsapp import HINWEIS_QUELLEN
from app.services.telegram import TelegramApi, TelegramFehler

logger = logging.getLogger(__name__)

_K = PublicTrackerPresseKarte
_P = PublicTrackerPost
# Für die Frist eines Durchgangs; eigener Name, damit Tests sie stellen können.
_uhr = time.monotonic

# Höchstens so viele wartende Karten je Person und Seite; der Rest steht als
# Zahl auf der jüngsten.
KARTEN_OFFEN = 10
# Gesendet oder bearbeitet je Durchgang, damit die Bot-Schleife weiter abholt.
KARTEN_JE_DURCHGANG = 20
# So lange beginnt ein Durchgang noch eine Karte: Solange er läuft, holt der Bot
# keine Updates ab.
DURCHGANG_S = 60
_PAUSE_MAX = timedelta(hours=1)
_PAUSE_AUSGETRAGEN = timedelta(minutes=10)
# Nach so vielen Störungen in Folge kommt die Karte ohne Bild. Bleibt nur die
# Antwort aus, ist sie jedes Mal angekommen, und das Bild steht für immer da.
BILD_VERSUCHE = 5
# So oft versucht der Bot, ein Bild aus dem Chat zu nehmen, das Telegram weder
# ersetzen noch löschen lässt; verteilt über etwa zwei Stunden.
ENTFERNEN_VERSUCHE = 5
# Frist beim Entfernen oder Ersetzen des Bots: Der Admin wartet auf die Antwort.
EINZIEHEN_S = 15
# Grenze von Telegram für Bildunterschriften, gezählt in UTF-16.
TEXT_MAX = 1024
_NAME_MAX = 60
# Wer ausgetragen ist und den Bot blockiert hat, meldet sich nicht zurück: so oft
# und so lange versucht der Bot trotzdem noch, das Bild herauszunehmen.
_UNERREICHBAR_WIEDER = timedelta(days=1)
_UNERREICHBAR_ENDE = timedelta(days=90)

QUELLE_NAME = {"foto_link": "Foto-Link", "whatsapp": "WhatsApp"}
ORT_TEXT = {
    "gps": "Ort aus GPS",
    "aufnahme": "Ort aus der Aufnahmezeit",
    "eingang": "Ort aus dem Eingang",
    "hand": "Ort von Hand",
}
TEXT_ENTFERNT = "Diese Karte gilt nicht mehr."
TEXT_OHNE_BILD = "⚠️ Das Bild lässt sich hier nicht zeigen, bitte im Browser ansehen."


# ── Inhalt, ohne Datenbank ─────────────────────────────────────────────────


@dataclass(frozen=True)
class Inhalt:
    """Was eine Karte zeigt. ``bild``: das Bild des Beitrags; ohne steht dort das
    neutrale oder, wenn es nie eins gab, gar keins."""

    text: str
    knoepfe: list[list[dict]]
    bild: bool
    verdeckt: bool

    def stand(self) -> str:
        roh = json.dumps([self.text, self.knoepfe, self.bild, self.verdeckt], ensure_ascii=False)
        return hashlib.sha256(roh.encode()).hexdigest()


def callback(karten_id: uuid.UUID, aktion: str) -> str:
    return f"k:{karten_id.hex}:{aktion}"


def callback_lesen(daten: str | None) -> tuple[uuid.UUID, str] | None:
    try:
        art, hexid, aktion = (daten or "").split(":")
        return (uuid.UUID(hex=hexid), aktion) if art == "k" else None
    except ValueError:
        return None


def entfernt() -> Inhalt:
    return Inhalt(TEXT_ENTFERNT, [], bild=False, verdeckt=False)


def _zeichen(text_: str) -> int:
    return len(text_.encode("utf-16-le")) // 2


def _gekuerzt(text_: str, grenze: int) -> str:
    """Höchstens ``grenze`` UTF-16-Einheiten, nie mitten in einem Emoji."""
    if _zeichen(text_) <= grenze:
        return text_
    roh = text_.encode("utf-16-le")[: max(grenze - 1, 0) * 2]
    return roh.decode("utf-16-le", errors="ignore") + "…"


def _zeit(t: datetime) -> str:
    return t.astimezone(tg.ZEITZONE).strftime("%d.%m., %H:%M Uhr")


def _status(post: PublicTrackerPost, verzoegerung_min: int, pruefer: str | None) -> str:
    wer = f" von {tg._kurz(pruefer, _NAME_MAX)}" if pruefer else ""
    regel = tg.regelzeit(post, verzoegerung_min)
    termin = post.not_before is not None and post.not_before > regel
    if post.status == "wartet":
        return "⏳ Wartet auf Presse" + (
            f"\n⏰ Termin: frühestens {_zeit(post.not_before)}" if termin else ""
        )
    if post.status == "freigegeben":
        if post.public_since:
            return f"🌍 Öffentlich seit {_zeit(post.public_since)}, freigegeben{wer}"
        ab, grund = (
            (post.not_before, "Termin der Presse") if termin
            else (regel, f"Verzögerung {verzoegerung_min} min")
        )
        return f"✅ Freigegeben{wer}\nerscheint frühestens {_zeit(ab)} ({grund})"
    return f"{'❌ Abgelehnt' if post.status == 'abgelehnt' else '↩️ Zurückgezogen'}{wer}"


def _knoepfe(
    post: PublicTrackerPost, karten_id: uuid.UUID, bilder: int, video: PublicTrackerVideo | None
) -> list[list[dict]]:
    def k(text_: str, aktion: str) -> dict:
        return {"text": text_, "callback_data": callback(karten_id, aktion)}

    if post.status == "freigegeben":
        return [[k("✏️ Text", "text"), k("↩️ Zurückziehen", "zurueck")]]
    if post.status != "wartet":
        return [[k("✅ Doch freigeben", "frei")]]
    reihen = []
    if video is not None:
        reihen.append([k("▶️ Video zeigen", "video")])
    elif bilder > 1:
        reihen.append([k(f"🖼 Alle {bilder} zeigen", "alle")])
    reihen.append([k("✅ Freigeben", "frei"), k("❌ Ablehnen", "ablehnen")])
    letzte = [k("✏️ Text", "text")]
    geraet = post.foto_geraet
    if post.quelle == "foto_link" and geraet is not None and geraet.gesperrt_at is None:
        letzte.append(k("🚫 Gerät sperren", "sperren"))
    reihen.append(letzte)
    return reihen


def inhalt(
    post: PublicTrackerPost,
    *,
    karten_id: uuid.UUID,
    konvoi: str,
    bilder: int,
    video: PublicTrackerVideo | None,
    verzoegerung_min: int,
    pruefer: str | None,
    neu: bool,
    absender: str | None = None,
    rest: int = 0,
    ohne_bild: bool = False,
) -> Inhalt:
    """Text, Knöpfe und Bild der Karte.

    ``neu``: Von diesem Gerät oder Absender kam noch nichts Freigegebenes, das
    Bild steht verdeckt. ``rest``: So viele weitere passen nicht mehr in den
    Chat. ``ohne_bild``: Telegram hat das Bild abgelehnt."""
    kopf = f"{konvoi} · {QUELLE_NAME[post.quelle]}"
    if neu:
        kopf += " · neues Gerät" if post.quelle == "foto_link" else " · neuer Absender"
    if absender:
        kopf += f" · von {tg._kurz(absender, _NAME_MAX)}"
    zeit = _zeit(post.taken_at)
    if post.ort_quelle:
        zeit += f" · {ORT_TEXT[post.ort_quelle]}"
    danach = []
    if post.link_url:
        danach.append(f"🔗 {aktionsseite_link.NAMEN.get(post.link_dienst, post.link_dienst)}: {post.link_url}")
        danach.append("🖼 mit Vorschaubild des Dienstes" if bilder else "ohne Vorschaubild")
    elif video is not None:
        sek = round(video.seconds)
        ton = "🔊 mit Ton — vor dem Freigeben anhören" if video.sound else "🔇 ohne Ton"
        danach.append(f"🎬 Video {sek // 60}:{sek % 60:02d} · {ton}")
    elif bilder > 1:
        danach.append(f"1 von {bilder} Fotos")
    if ohne_bild:
        danach.append(TEXT_OHNE_BILD)
    danach.append("\n" + _status(post, verzoegerung_min, pruefer))
    if rest == 1:
        danach.append("… und 1 weiterer wartet im Browser.")
    elif rest:
        danach.append(f"… und {rest} weitere warten im Browser.")

    def bauen(worte: str) -> str:
        return "\n".join([kopf, zeit, worte, *danach])

    text_ = bauen("(ohne Text)")
    if post.text_public:
        platz = TEXT_MAX - _zeichen(bauen("„“"))
        text_ = bauen(f"„{_gekuerzt(post.text_public, platz)}“")
    zeigen = post.status in ("wartet", "freigegeben") and bilder > 0 and not ohne_bild
    return Inhalt(
        # Die Angaben allein passen; das Netz fängt nur, was hier einmal dazukommt.
        _gekuerzt(text_, TEXT_MAX),
        _knoepfe(post, karten_id, bilder, video),
        bild=zeigen, verdeckt=zeigen and neu,
    )


# ── Bilder ─────────────────────────────────────────────────────────────────


def _als_jpeg(bild: Image.Image) -> bytes:
    puffer = io.BytesIO()
    bild.save(puffer, format="JPEG", quality=85)
    return puffer.getvalue()


def jpeg(webp: bytes) -> bytes:
    """Gespeichert ist WebP; Telegram sagt für Fotos nur JPEG und PNG zu."""
    with Image.open(io.BytesIO(webp), formats=("WEBP",)) as bild:
        return _als_jpeg(bild.convert("RGB"))


@functools.cache
def neutrales_bild() -> bytes:
    """Steht dort, wo ein Bild nicht mehr zu sehen sein soll."""
    return _als_jpeg(Image.new("RGB", (640, 480), (200, 204, 208)))


async def _erstes_bild(db: AsyncSession, post_id: uuid.UUID) -> bytes | None:
    webp = (await db.execute(
        select(PublicTrackerPhotoData.gross)
        .join(PublicTrackerPhoto, PublicTrackerPhoto.id == PublicTrackerPhotoData.photo_id)
        .where(PublicTrackerPhoto.post_id == post_id)
        .order_by(PublicTrackerPhoto.position)
        .limit(1)
    )).scalar_one_or_none()
    try:
        return None if webp is None else await asyncio.to_thread(jpeg, webp)
    except (OSError, ValueError):
        # Ein unlesbares Bild hielte sonst alle Karten der Organisation auf.
        logger.warning("Telegram: Bild zu Beitrag %s nicht lesbar", post_id)
        return None


# ── Was Telegram antwortet ─────────────────────────────────────────────────


def _unerreichbar(e: TelegramFehler) -> bool:
    """Blockiert, gelöschtes Konto oder den (neuen) Bot nie gestartet."""
    return e.code == 403 or "chat not found" in e.beschreibung.lower()


def _nur_diese_nachricht(e: TelegramFehler) -> bool:
    """Der Fehler liegt an dieser Nachricht (gelöscht, nicht bearbeitbar, Bild
    unbrauchbar), nicht an Person, Bot oder Netz."""
    return e.code == 400 and not _unerreichbar(e)


def _pause(fehler: int) -> timedelta:
    """Nach der wievielten Störung in Folge: 30 Sekunden, doppelt, höchstens eine Stunde."""
    return min(timedelta(seconds=30 * 2 ** min(fehler, 10)), _PAUSE_MAX)


def _eintraege(org_id: uuid.UUID, user_id: int | None = None) -> list:
    """Presse der Organisation, wahlweise nur die Einträge einer Person."""
    wer = [PublicTrackerPresse.tracker_id.in_(
        select(PublicTracker.id).where(PublicTracker.organization_id == org_id)
    )]
    return wer if user_id is None else [*wer, PublicTrackerPresse.telegram_user_id == user_id]


async def _merken(
    db: AsyncSession, org_id: uuid.UUID, user_id: int, e: TelegramFehler, jetzt: datetime, fehler: int
) -> None:
    """Hält fest, wann es weitergeht. ``fehler``: Störungen bei dieser Person bisher."""
    # Wer ausgetragen ist, hat keinen Eintrag mehr; dann steht es an den Karten.
    wen = user_id
    if _unerreichbar(e):
        werte, bis = {"privat_seit": None}, jetzt + _UNERREICHBAR_WIEDER
    elif e.code == 429:
        # Gilt dem Bot, also allen — und Telegram hat geantwortet, keine Störung.
        wen, bis = None, jetzt + timedelta(seconds=max(e.warten or 30, 1))
        werte = {"karten_faellig_ab": bis, "karten_fehler": 0}
    elif tg._spaeter_versuchen(e):
        werte = {"karten_faellig_ab": jetzt + _pause(fehler), "karten_fehler": fehler + 1}
        bis = jetzt + _PAUSE_AUSGETRAGEN
    else:
        logger.warning("Telegram: private Karte nicht gesendet (%s)", e.beschreibung)
        return
    await db.execute(update(PublicTrackerPresse).where(*_eintraege(org_id, wen)).values(**werte))
    ohne_eintrag = [
        _K.organization_id == org_id,
        _K.telegram_user_id.not_in(
            select(PublicTrackerPresse.telegram_user_id).where(*_eintraege(org_id))
        ),
    ]
    if wen is not None:
        ohne_eintrag.append(_K.telegram_user_id == wen)
    await db.execute(update(_K).where(*ohne_eintrag).values(faellig_ab=bis))
    await db.commit()
    logger.info("Telegram: private Karte nicht gesendet (%s)", e.beschreibung)


# ── Abgleich ───────────────────────────────────────────────────────────────

class _Abbruch(Exception):
    """Für diesen Durchgang ist Schluss; der nächste macht weiter."""


class _Weg(Exception):
    """Die Person bekommt keine Karten mehr."""


@dataclass
class _Angaben:
    """Was über die Beiträge eines Durchgangs zu wissen ist, in je einer Abfrage."""

    seiten: dict[uuid.UUID, PublicTracker]
    konvois: dict[tuple[uuid.UUID, uuid.UUID], str] = field(default_factory=dict)
    bilder: dict[uuid.UUID, int] = field(default_factory=dict)
    videos: dict[uuid.UUID, PublicTrackerVideo] = field(default_factory=dict)
    bekannt: set[uuid.UUID] = field(default_factory=set)

    async def laden(self, db: AsyncSession, org_id: uuid.UUID, posts: list[PublicTrackerPost]) -> None:
        if not posts:
            return
        ids = [p.id for p in posts]
        self.konvois = {
            (t, c): name for t, c, name in (await db.execute(
                select(PublicTrackerConvoy.tracker_id, PublicTrackerConvoy.convoy_id,
                       PublicTrackerConvoy.display_name)
                .where(PublicTrackerConvoy.tracker_id.in_({p.tracker_id for p in posts}))
            )).all()
        }
        self.bilder = dict((await db.execute(
            select(PublicTrackerPhoto.post_id, func.count())
            .where(PublicTrackerPhoto.post_id.in_(ids)).group_by(PublicTrackerPhoto.post_id)
        )).all())
        self.videos = {v.post_id: v for v in (await db.execute(
            select(PublicTrackerVideo).where(PublicTrackerVideo.post_id.in_(ids))
        )).scalars()}
        absender = {p.sender_wa_id for p in posts if p.sender_wa_id and p.status == "wartet"}
        if absender:
            self.bekannt = set((await db.execute(
                select(_P.sender_wa_id).distinct().where(
                    # Alle Seiten, nicht nur die dieses Durchgangs: Sonst kippte
                    # die Karte mit der Auswahl zwischen offen und verdeckt.
                    _P.tracker_id.in_(select(PublicTracker.id).where(PublicTracker.organization_id == org_id)),
                    _P.sender_wa_id.in_(absender), _P.status == "freigegeben",
                    _P.reviewed_at.is_not(None),
                )
            )).scalars())

    def _neu(self, post: PublicTrackerPost) -> bool:
        if post.status != "wartet":
            return False
        if post.quelle == "whatsapp":
            return post.sender_wa_id not in self.bekannt
        return post.foto_geraet is None or post.foto_geraet.freigegeben_at is None

    async def inhalt(
        self, db: AsyncSession, karten_id: uuid.UUID, post: PublicTrackerPost, *,
        rest: int, ohne_bild: bool = False,
    ) -> Inhalt:
        seite = self.seiten[post.tracker_id]
        bilder = self.bilder.get(post.id, 0)
        return inhalt(
            post, karten_id=karten_id, konvoi=self.konvois.get((post.tracker_id, post.convoy_id), "?"),
            bilder=bilder, video=self.videos.get(post.id), verzoegerung_min=seite.delay_minutes,
            pruefer=None if post.status == "wartet" else await _pruefer(db, post),
            neu=self._neu(post), absender=post.sender_name if seite.show_sender else None,
            rest=rest, ohne_bild=ohne_bild and bilder > 0,
        )


async def _pruefer(db: AsyncSession, post: PublicTrackerPost) -> str | None:
    if post.reviewed_by_presse_link_id is not None:
        link = await db.get(PublicTrackerPresseLink, post.reviewed_by_presse_link_id)
        return f"{link.name} (Presse-Link)" if link else None
    return await tg.pruefer_name(db, post)


async def _gilt_noch(db: AsyncSession, user_id: int, post: PublicTrackerPost) -> bool:
    """Gleich vor dem Senden: Schalter, Presse und Status noch wie gelesen? Ein
    Durchgang kann Minuten dauern, und Austragen soll sofort wirken."""
    status = (await db.execute(
        select(_P.status)
        .join(PublicTracker, PublicTracker.id == _P.tracker_id)
        .join(PublicTrackerPresse, PublicTrackerPresse.tracker_id == _P.tracker_id)
        .where(
            _P.id == post.id, PublicTracker.presse_karten_privat,
            PublicTrackerPresse.telegram_user_id == user_id,
            ~PublicTrackerPresse.karten_aus, PublicTrackerPresse.privat_seit.is_not(None),
        )
    )).scalar_one_or_none()
    return status == post.status


async def _zeigen(db: AsyncSession, api: TelegramApi, k: PublicTrackerPresseKarte, soll: Inhalt) -> bool:
    """Bringt die Nachricht auf ``soll``. ``False``: Das Bild sollte weg und
    steht noch da. Andere Fehler an der Nachricht selbst enden hier, ein zweiter
    Versuch ginge genauso aus."""
    chat, nr = k.telegram_user_id, k.message_id
    if not nr:
        return True
    ziel, bild = k.bild, None
    if k.bild is not None:
        ziel = ("verdeckt" if soll.verdeckt else "offen") if soll.bild else "neutral"
        if ziel != k.bild:
            bild = await _erstes_bild(db, k.post_id) if soll.bild else None
            if bild is None:
                ziel, bild = "neutral", neutrales_bild()
    await db.commit()
    try:
        if ziel is None:
            await api.bearbeiten(chat, nr, soll.text, soll.knoepfe)
        elif bild is None:
            await api.unterschrift(chat, nr, soll.text, soll.knoepfe)
        else:
            await api.foto_ersetzen(chat, nr, bild, soll.text, soll.knoepfe, verdeckt=ziel == "verdeckt")
    except TelegramFehler as e:
        if not _nur_diese_nachricht(e):
            raise
        logger.info("Telegram: private Karte %s nicht bearbeitet (%s)", k.id, e.beschreibung)
        if bild is None or "not found" in e.beschreibung:
            return True
        if soll.bild or not await _loeschen(api, chat, nr):
            # Das Bild bleibt, wie es war. Text und Knöpfe sollen trotzdem stimmen.
            try:
                await api.unterschrift(chat, nr, soll.text, soll.knoepfe)
            except TelegramFehler as f:
                if not _nur_diese_nachricht(f):
                    raise
            return soll.bild
    k.bild = ziel
    await db.commit()
    return True


async def _loeschen(api: TelegramApi, chat: int, nr: int) -> bool:
    try:
        await api.loeschen(chat, nr)
    except TelegramFehler as e:
        if not _nur_diese_nachricht(e):
            raise
        return "not found" in e.beschreibung
    return True


async def _bild_weg(api: TelegramApi, chat: int, nr: int) -> bool:
    """Löschen kann ein Bot nur 48 Stunden lang, danach steht dort das neutrale Bild."""
    if await _loeschen(api, chat, nr):
        return True
    try:
        await api.foto_ersetzen(chat, nr, neutrales_bild(), "", [])
    except TelegramFehler as e:
        if not _nur_diese_nachricht(e):
            raise
        return False
    return True


async def _album_raeumen(
    db: AsyncSession, api: TelegramApi, k: PublicTrackerPresseKarte, ende: float
) -> bool:
    """Die übrigen Bilder oder das Video. Nach jeder Nachricht gespeichert:
    Bricht Telegram ab, geht es bei der nächsten weiter. ``False``: Etwas steht
    noch da."""
    for nr in list(k.weitere_ids):
        if _uhr() >= ende:
            raise _Abbruch
        if await _bild_weg(api, k.telegram_user_id, nr):
            k.weitere_ids = [i for i in k.weitere_ids if i != nr]
            await db.commit()
    return not k.weitere_ids


def _nochmal(k: PublicTrackerPresseKarte, jetzt: datetime) -> bool:
    """Ein Bild steht noch im Chat. Merkt den nächsten Versuch vor; ``False``,
    wenn es genug waren."""
    k.versuche += 1
    weiter = k.versuche < ENTFERNEN_VERSUCHE
    k.faellig_ab = jetzt + _pause(k.versuche + 2) if weiter else None
    logger.warning(
        "Telegram: Bild der privaten Karte %s steht noch im Chat (Versuch %s von %s)",
        k.id, k.versuche, ENTFERNEN_VERSUCHE,
    )
    return weiter


async def album_merken(db: AsyncSession, karten_id: uuid.UUID, nummern: list[int]) -> bool:
    """Nachrichten eines gerade gezeigten Albums oder Videos an der Karte
    festhalten. Der nächste Durchgang sieht sie sich an, auch wenn der Beitrag
    während des Hochladens abgelehnt wurde und die Karte das schon zeigt.

    ``False``: Die Karte gibt es nicht mehr; dann löscht der Aufrufer die
    Nachrichten selbst, sonst findet sie niemand."""
    r = await db.execute(
        update(_K).where(_K.id == karten_id)
        .values(
            weitere_ids=_K.weitere_ids.concat(cast(nummern, JSONB)),
            faellig_ab=datetime.now(timezone.utc),
        )
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return r.rowcount > 0


# ── Bot entfernt oder ersetzt ──────────────────────────────────────────────


@dataclass(frozen=True)
class Verschickt:
    """Eine Karte, deren Zeile schon gelöscht ist."""

    chat: int
    nr: int
    bild: str | None
    weitere: list[int]


async def bot_abloesen(db: AsyncSession, org_id: uuid.UUID) -> list[Verschickt]:
    """Der bisherige Bot gilt nicht mehr: kein Privatchat, keine Karte. Seine
    Nachrichtennummern meinten beim nächsten andere Nachrichten.

    Gehört in die Transaktion, die den Bot löscht oder ersetzt, und **vor**
    ``einziehen``: Bliebe eine Zeile stehen, bearbeitete der neue Bot sie. Erst
    die Presse, dann die Karten — ``_senden`` legt eine Karte nur an, während es
    den Eintrag der Person hält, also ist sie hier entweder schon da oder kommt
    nicht mehr."""
    await db.execute(
        update(PublicTrackerPresse).where(*_eintraege(org_id))
        .values(privat_seit=None, karten_faellig_ab=None, karten_fehler=0)
    )
    weg = (await db.execute(
        delete(_K).where(_K.organization_id == org_id)
        .returning(_K.telegram_user_id, _K.message_id, _K.bild, _K.weitere_ids, _K.created_at)
        .execution_options(synchronize_session=False)
    )).all()
    # Was noch ein Bild zeigt, zuerst; darunter das Neueste.
    weg.sort(key=lambda z: (z.bild in ("offen", "verdeckt") or bool(z.weitere_ids), z.created_at), reverse=True)
    return [
        Verschickt(z.telegram_user_id, z.message_id, z.bild, z.weitere_ids) for z in weg if z.message_id
    ]


async def einziehen(token: str, karten: list[Verschickt]) -> None:
    """Nimmt Bilder und Knöpfe mit dem alten Token aus den Chats, soweit es in
    ``EINZIEHEN_S`` geht. Ohne Datenbank; was scheitert, bleibt stehen."""
    if not karten:
        return
    api, soll, gesperrt, offen = tg.api_fuer(token), entfernt(), set(), len(karten)
    try:
        async with asyncio.timeout(EINZIEHEN_S):
            for k in karten:
                if k.chat in gesperrt:
                    continue
                try:
                    weg = True
                    for nr in k.weitere:
                        weg = await _bild_weg(api, k.chat, nr) and weg
                    if k.bild is None:
                        await api.bearbeiten(k.chat, k.nr, soll.text, [])
                    else:
                        try:
                            await api.foto_ersetzen(k.chat, k.nr, neutrales_bild(), soll.text, [])
                        except TelegramFehler as e:
                            if not _nur_diese_nachricht(e):
                                raise
                            weg = await _loeschen(api, k.chat, k.nr) and weg
                    offen -= weg
                except TelegramFehler as e:
                    if _unerreichbar(e):
                        gesperrt.add(k.chat)
                    elif not _nur_diese_nachricht(e):
                        logger.warning("Telegram: private Karten nicht eingezogen (%s)", e.beschreibung)
                        break
    except TimeoutError:
        pass
    if offen:
        logger.warning("Telegram: %s von %s privaten Karten des alten Bots nicht eingezogen", offen, len(karten))


# ── Senden ─────────────────────────────────────────────────────────────────


async def _senden(
    db: AsyncSession, api: TelegramApi, eintrag: PublicTrackerPresse, org_id: uuid.UUID,
    post: PublicTrackerPost, angaben: _Angaben, rest: int, jetzt: datetime,
) -> bool:
    """Eine neue Karte. ``False``, wenn sie inzwischen nicht mehr gebraucht wird."""
    # Die Kennung steht in den Knöpfen, also vor dem Senden fest.
    k = PublicTrackerPresseKarte(
        id=uuid.uuid4(), organization_id=org_id, tracker_id=post.tracker_id, post_id=post.id,
        telegram_user_id=eintrag.telegram_user_id, beitrag_stand=post.updated_at,
    )
    bild = None
    if angaben.bilder.get(post.id) and eintrag.karten_fehler < BILD_VERSUCHE:
        bild = await _erstes_bild(db, post.id)
    soll = await angaben.inhalt(db, k.id, post, rest=rest, ohne_bild=bild is None)
    if not await _gilt_noch(db, k.telegram_user_id, post):
        return False
    laut = eintrag.karte_laut_at is None or eintrag.karte_laut_at <= jetzt - PRESSE_HINWEIS_PAUSE
    await db.commit()
    gesendet = None
    if bild is not None:
        try:
            gesendet = await api.foto_senden(
                k.telegram_user_id, bild, soll.text, knoepfe=soll.knoepfe, verdeckt=soll.verdeckt,
                stumm=not laut,
            )
            k.bild = "verdeckt" if soll.verdeckt else "offen"
        except TelegramFehler as e:
            if not _nur_diese_nachricht(e):
                raise
            # Sonst käme derselbe Beitrag in jedem Durchgang wieder und hielte
            # alle auf, die hinter ihm warten.
            logger.info("Telegram: private Karte ohne Bild (%s)", e.beschreibung)
            soll = await angaben.inhalt(db, k.id, post, rest=rest, ohne_bild=True)
            await db.commit()
    if gesendet is None:
        try:
            gesendet = await api.senden(k.telegram_user_id, soll.text, knoepfe=soll.knoepfe, stumm=not laut)
        except TelegramFehler as e:
            if not _nur_diese_nachricht(e):
                raise
            logger.warning("Telegram: keine private Karte zu Beitrag %s (%s)", post.id, e.beschreibung)
            gesendet, laut = {"message_id": 0}, False
    k.message_id, k.stand = gesendet["message_id"], soll.stand()
    chat = k.telegram_user_id
    try:
        # Gehalten bis zum Commit: siehe ``bot_abloesen``.
        privat = (await db.execute(
            select(PublicTrackerPresse.privat_seit)
            .where(PublicTrackerPresse.tracker_id == post.tracker_id,
                   PublicTrackerPresse.telegram_user_id == chat)
            .with_for_update()
        )).scalar_one_or_none()
        if privat is None:
            raise _Weg
        db.add(k)
        if laut:
            await db.execute(
                update(PublicTrackerPresse)
                .where(PublicTrackerPresse.tracker_id == post.tracker_id,
                       PublicTrackerPresse.telegram_user_id == chat)
                .values(karte_laut_at=jetzt)
            )
        await db.commit()
    except (SQLAlchemyError, _Weg) as e:
        # Beitrag, Seite, Person oder Bot sind während des Sendens weggefallen. Ohne Zeile
        # fände später niemand mehr das Bild, also gleich zurücknehmen.
        await db.rollback()
        logger.info("Telegram: private Karte zurückgenommen (%s)", type(e).__name__)
        try:
            if gesendet["message_id"]:
                await api.loeschen(chat, gesendet["message_id"])
        except TelegramFehler as f:
            logger.warning("Telegram: private Karte ohne Eintrag bleibt stehen (%s)", f.beschreibung)
        raise _Abbruch from None
    return True


async def abgleichen(
    db: AsyncSession, api: TelegramApi, org_id: uuid.UUID, jetzt: datetime | None = None,
    *, nur: uuid.UUID | None = None,
) -> int:
    """Bringt alle privaten Karten einer Organisation auf den Stand und schickt
    neue. Zurück kommt, wie viele gesendet oder bearbeitet wurden.

    ``nur``: allein diese eine Karte, nichts Neues — für die Antwort auf einen
    Knopfdruck."""
    jetzt, beginn = jetzt or datetime.now(timezone.utc), _uhr()
    ende = beginn + DURCHGANG_S
    frisch = {"populate_existing": True}
    # Die Sitzung hat vorher Updates verarbeitet; andere Prozesse schreiben mit.
    seiten = {s.id: s for s in (await db.execute(
        select(PublicTracker)
        .where(PublicTracker.organization_id == org_id, PublicTracker.presse_karten_privat)
        .execution_options(**frisch)
    )).scalars()}
    if not seiten and not (await db.execute(
        select(exists().where(_K.organization_id == org_id))
    )).scalar_one():
        return 0

    presse = list((await db.execute(
        select(PublicTrackerPresse)
        .join(PublicTracker, PublicTracker.id == PublicTrackerPresse.tracker_id)
        .where(PublicTracker.organization_id == org_id)
        .execution_options(**frisch)
    )).scalars())
    gilt = {
        (e.tracker_id, e.telegram_user_id): e for e in presse
        if e.tracker_id in seiten and not e.karten_aus
    }
    # Blockiert: Ihre Karten bleiben, wie sie sind, bis sie wieder schreiben.
    stumm = {e.telegram_user_id for e in presse if e.privat_seit is None}
    # Gedrosselt oder ohne Antwort. Wer gerade einen Knopf drückt (``nur``), ist
    # trotz Störung erreichbar; eine Drossel gilt auch dann.
    stumm |= {
        e.telegram_user_id for e in presse
        if e.karten_faellig_ab is not None and e.karten_faellig_ab > jetzt
        and not (nur is not None and e.karten_fehler)
    }
    fehler: dict[int, int] = defaultdict(int)
    for e in presse:
        fehler[e.telegram_user_id] = max(fehler[e.telegram_user_id], e.karten_fehler)

    # Wartende Karten: höchstens KARTEN_OFFEN je Person und Seite, jedes Mal
    # verglichen, weil sie auch von anderen Beiträgen abhängen (Gerät, Rest).
    karten = (
        select(_K, _P).where(_K.organization_id == org_id, _K.telegram_user_id.not_in(stumm))
        .order_by(_K.created_at, _K.message_id).execution_options(**frisch)
    )
    arbeit = {k.id: (k, p) for k, p in (await db.execute(
        karten.join(_P, _P.id == _K.post_id).where(_P.status == "wartet")
    )).all()}
    offen: dict[tuple, list[PublicTrackerPresseKarte]] = defaultdict(list)
    for k, _ in arbeit.values():
        if (k.tracker_id, k.telegram_user_id) in gilt:
            offen[k.tracker_id, k.telegram_user_id].append(k)
    # Alle übrigen nur, wenn sich am Beitrag etwas getan hat oder die Karte weg
    # muss. Alte entschiedene bleiben so außen vor, egal wie viele es werden.
    noch_gueltig = exists().where(
        PublicTrackerPresse.tracker_id == _K.tracker_id,
        PublicTrackerPresse.telegram_user_id == _K.telegram_user_id,
        ~PublicTrackerPresse.karten_aus,
        PublicTracker.id == _K.tracker_id, PublicTracker.presse_karten_privat,
    )
    faellig = _K.faellig_ab <= jetzt
    uebrige = karten.outerjoin(_P, _P.id == _K.post_id).where(or_(
        and_(or_(_K.post_id.is_(None), ~noch_gueltig), or_(_K.faellig_ab.is_(None), faellig)),
        and_(_P.status != "wartet", noch_gueltig,
             or_(_P.updated_at.is_distinct_from(_K.beitrag_stand), faellig)),
    ))
    if nur is not None:
        uebrige = uebrige.where(_K.id == nur)
    arbeit |= {k.id: (k, p) for k, p in (await db.execute(uebrige.limit(KARTEN_JE_DURCHGANG))).all()}

    # Was wartet, ohne Bilder und Texte: älteste zuerst.
    wartend: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    if gilt:
        for post_id, seite_id in (await db.execute(
            select(_P.id, _P.tracker_id)
            .join(PublicTracker, PublicTracker.id == _P.tracker_id)
            # Nur, wo beim Hochladen der Hinweis auf Telegram stand.
            .where(_P.tracker_id.in_({t for t, _ in gilt}), _P.quelle.in_(HINWEIS_QUELLEN),
                   _P.status == "wartet", ~_P.ohne_telegram,
                   _P.created_at >= PublicTracker.presse_karten_seit)
            .order_by(_P.created_at, _P.id)
        )).all():
            wartend[seite_id].append(post_id)

    rest: dict[uuid.UUID, int] = {}  # je Karte, die die Zeile „… und N weitere“ trägt
    neue: dict[int, list[tuple[PublicTrackerPresse, uuid.UUID, int]]] = defaultdict(list)
    geplant = 0
    for (seite_id, user_id), eintrag in sorted(gilt.items(), key=lambda x: (x[0][1], str(x[0][0]))):
        if user_id in stumm:
            continue
        habe = offen[seite_id, user_id]
        haben = {k.post_id for k in habe}
        # Von Telegram abgelehnte und solche von vor dem Einschalten belegen keinen Platz.
        zaehlt = set(wartend[seite_id])
        habe = [k for k in habe if k.message_id and k.post_id in zaehlt]
        fehlen = [i for i in wartend[seite_id] if i not in haben]
        if len(habe) >= KARTEN_OFFEN:
            rest[habe[-1].id] = len(fehlen)
        elif nur is None and aktionsseite.ist_aktiv(seiten[seite_id], jetzt):
            platz = KARTEN_OFFEN - len(habe)
            dran = fehlen[: min(platz, KARTEN_JE_DURCHGANG - geplant)]
            geplant += len(dran)
            # Die letzte, die noch passt, nennt den Rest.
            neue[user_id] += [
                (eintrag, i, len(fehlen) - platz if n == platz else 0) for n, i in enumerate(dran, 1)
            ]

    neue_ids = {i for liste in neue.values() for _, i, _ in liste}
    neue_posts = {p.id: p for p in (await db.execute(
        select(_P).where(_P.id.in_(neue_ids)).execution_options(**frisch)
    )).scalars()} if neue_ids else {}
    angaben = _Angaben(seiten)
    await angaben.laden(db, org_id, list({
        p.id: p for p in [
            *(p for k, p in arbeit.values() if p is not None and p.tracker_id in seiten),
            *neue_posts.values(),
        ]
    }.values()))

    je_person: dict[int, list[tuple[PublicTrackerPresseKarte, PublicTrackerPost | None]]] = defaultdict(list)
    for k, p in arbeit.values():
        if nur is None or k.id == nur:
            je_person[k.telegram_user_id].append((k, p))

    def nun() -> datetime:
        return jetzt + timedelta(seconds=_uhr() - beginn)

    def genug() -> bool:
        return anzahl >= KARTEN_JE_DURCHGANG or _uhr() >= ende

    async def geklappt(user_id: int) -> None:
        if fehler.pop(user_id, 0):
            await db.execute(
                update(PublicTrackerPresse).where(*_eintraege(org_id, user_id))
                .values(karten_faellig_ab=None, karten_fehler=0)
            )
            await db.commit()

    anzahl = 0
    for user_id in sorted(je_person.keys() | neue.keys()):
        try:
            for k, post in je_person[user_id]:
                if genug():
                    return anzahl
                wartet_noch = k.faellig_ab is not None and k.faellig_ab > jetzt
                if post is None or (k.tracker_id, user_id) not in gilt:
                    if wartet_noch:
                        continue
                    if k.faellig_ab is None or k.created_at >= jetzt - _UNERREICHBAR_ENDE:
                        anzahl += 1
                        weg = await _zeigen(db, api, k, entfernt())
                        weg = await _album_raeumen(db, api, k, ende) and weg
                        if not weg and _nochmal(k, nun()):
                            await db.commit()
                            continue
                    await db.delete(k)
                    await db.commit()
                    continue
                bekannt = k.beitrag_stand == post.updated_at
                fragt = k.rueckfrage_bis is not None
                if bekannt and (wartet_noch or (fragt and k.rueckfrage_bis > jetzt)):
                    continue
                soll = await angaben.inhalt(
                    db, k.id, post, rest=rest.get(k.id, 0), ohne_bild=k.bild is None
                )
                zeigen = fragt or k.versuche > 0 or k.stand != soll.stand()
                raeumen = bool(k.weitere_ids) and post.status in ("abgelehnt", "zurueckgezogen")
                weg = True
                if zeigen or raeumen:
                    if not await _gilt_noch(db, user_id, post):
                        continue
                    anzahl += 1
                    if zeigen:
                        weg = await _zeigen(db, api, k, soll)
                    if raeumen:
                        weg = await _album_raeumen(db, api, k, ende) and weg
                    await geklappt(user_id)
                elif bekannt and k.faellig_ab is None:
                    continue
                k.stand, k.beitrag_stand, k.rueckfrage_bis = soll.stand(), post.updated_at, None
                if weg or not _nochmal(k, nun()):
                    k.versuche, k.faellig_ab = 0, None
                await db.commit()
            for eintrag, post_id, uebrig in neue.get(user_id, ()):
                if genug():
                    return anzahl
                post = neue_posts.get(post_id)
                if post is not None and await _senden(
                    db, api, eintrag, org_id, post, angaben, uebrig, jetzt
                ):
                    anzahl += 1
                    await geklappt(user_id)
        except TelegramFehler as e:
            await _merken(db, org_id, user_id, e, nun(), fehler[user_id])
            # 429 gilt dem Bot. Bleibt die Antwort aus, hat das schon 40 Sekunden
            # gekostet, und beim Nächsten ginge es wohl genauso.
            if e.code in (0, 429):
                break
        except _Abbruch:
            break
    return anzahl
