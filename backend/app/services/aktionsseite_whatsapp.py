"""Beiträge aus WhatsApp: verbinden, annehmen, bestätigen, aufräumen.

Entwurf: docs/superpowers/specs/2026-12-10-presse-link-und-whatsapp-design.md,
Teil 2. Das Gegenstück zum Telegram-Bot (``aktionsseite_telegram``), aber ohne
Gruppe und ohne Karte: Ein Fahrer schreibt der Nummer der Organisation, ein
WhatsApp-Code (24 h, mehrfach nutzbar) bindet seine Nummer an einen Konvoi,
und was er danach schickt, wird ein Beitrag im Zustand „wartet“. Freigegeben
wird im Browser (Admin-Ansicht oder Presse-Link), nicht hier.

Der Webhook (``api/routes/aktionsseite_whatsapp.py``) quittiert nur und legt
jede Nachricht verschlüsselt in ``public_tracker_wa_eingang``. Die Schleife
hier arbeitet die Einträge je Organisation der Reihe nach ab, im Cluster nur
ein Knoten je Organisation (``pg_try_advisory_lock``), jeden Eintrag in eigener
Transaktion. Was scheitert, wird bis zu ``WA_EINGANG_VERSUCHE``-mal versucht.

Telefonnummern stehen nirgends im Klartext: ``wa_hash`` (``kennung_hash``) zum
Wiederfinden, ``wa_enc`` zum Antworten, im Log höchstens ``wa_hash[:8]``.
Geantwortet wird nur innerhalb von ``WA_ANTWORTFENSTER`` nach der Nachricht,
auf die es sich bezieht — Vorlagen-Nachrichten gibt es nicht.
"""
import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.public_tracker import (
    BILDER_JE_BEITRAG,
    PublicTracker,
    PublicTrackerChat,
    PublicTrackerCode,
    PublicTrackerConvoy,
    PublicTrackerFotoLink,
    PublicTrackerPost,
    PublicTrackerPresseLink,
    PublicTrackerTelegram,
    PublicTrackerWaAbsender,
    PublicTrackerWaEingang,
    PublicTrackerWhatsApp,
)
from app.services import (
    aktionsseite,
    aktionsseite_beitrag,
    aktionsseite_bild,
    aktionsseite_link,
    aktionsseite_video,
    aktionsseite_vorschau,
    audit,
    org_module,
)
from app.services import whatsapp as wa
from app.services.aktionsseite_presse import PRESSE_HINWEIS_PAUSE, neu_seit
from app.services.telegram import TelegramFehler
from app.services.crypto import decrypt_secret, encrypt_secret, kennung_hash

logger = logging.getLogger(__name__)

# Bilder derselben Nummer, die so kurz nach dem ersten eines Beitrags kommen,
# gehören zu ihm — WhatsApp liefert ein Album Bild für Bild.
ALBUM_FENSTER = timedelta(seconds=30)
# So lange nach der letzten Nachricht endet eine Verbindung von selbst.
WA_VERBINDUNG_MAX_RUHE = timedelta(days=14)
# So lange nach einer Nachricht darf frei geantwortet werden (Regel von Meta).
WA_ANTWORTFENSTER = timedelta(hours=24)
# So oft wird ein Eintrag versucht, dann verworfen.
WA_EINGANG_VERSUCHE = 3
# Abstand zwischen den Versuchen, je Fehlversuch einmal mehr (0, 2, 4 min):
# Eine kurze Störung bei Meta kostet so kein Foto.
WA_WIEDERHOLEN_NACH = timedelta(minutes=2)
# Dieselbe Ansage (Seite zu, Tagesgrenze, nicht unterstützt) je Nummer höchstens so oft.
ANSAGE_WIEDER = timedelta(hours=24)
# Eine unbekannte Nummer bekommt höchstens so oft eine Antwort.
UNBEKANNT_PAUSE = timedelta(hours=24)
# Eingangszeilen, die so alt sind, hängen — weg damit.
EINGANG_MAX_ALTER = timedelta(hours=24)
# ``created_at`` einer Verbindung, deren Antwort auf „verbinden“ nicht hinausging.
_NIE = datetime(1970, 1, 1, tzinfo=timezone.utc)
# Gesperrte oder abgelaufene Presse- und Foto-Links bleiben so lange sichtbar im Admin.
PRESSE_LINK_AUFBEWAHRUNG = timedelta(days=30)
# Aufräumen aus der Schleife höchstens so oft (Sekunden).
AUFRAEUMEN_ALLE = 3600.0
# Zweck für ``kennung_hash``: dieselbe Nummer ergibt nur hier diesen Hash.
ZWECK_NUMMER = "wa-nummer"
# Die Tagesgrenzen — je Konvoi und Kanal, Telegram nimmt WhatsApp nichts weg.
BILDER_JE_TAG = aktionsseite_beitrag.BILDER_JE_TAG
LINKS_JE_TAG = aktionsseite_beitrag.LINKS_JE_TAG
VIDEOS_JE_TAG = aktionsseite_beitrag.VIDEOS_JE_TAG
# Was ``aktionsseite_bild`` liest; anderes wird gar nicht erst geholt.
BILD_MIME = ("image/jpeg", "image/png", "image/webp")
# Was es hier nicht gibt — dafür ein Hinweis, was geht.
NICHT_UNTERSTUETZT = ("sticker", "audio", "voice", "location", "contacts", "unsupported")

# Was ein Absender liest, wenn Beiträge von ihm öffentlich sind — wie bei
# Telegram (``aktionsseite_telegram.TEXT_OEFFENTLICH``), nur ohne Startlink.
TEXT_WA_OEFFENTLICH = "🌍 {was} aus {konvois} {ist} jetzt auf der Aktionsseite „{seite}“ zu sehen."
# Die eine Zeile für die Telegram-Gruppe: ohne Foto, Text, Namen, Knöpfe, Link.
TEXT_HINWEIS_EINS = "📷 1 Beitrag wartet auf Presse — freigeben im Presse-Link."
TEXT_HINWEIS_VIELE = "📷 {n} Beiträge warten auf Presse — freigeben im Presse-Link."

AUDIT_VERBUNDEN = "org.aktionsseite.whatsapp_verbunden"

# Die Antwort auf „verbinden“ — Kurzfassung von wiki/WhatsApp-Fotos-posten.md;
# wer hier etwas ändert, zieht die Seite mit.
TEXT_WA_VERBUNDEN = (
    "Du bist mit „{konvoi}“ auf der Aktionsseite „{seite}“ verbunden.\n\n"
    "📌 So geht's\n"
    "• Fotos einfach hierher schicken, ein paar Worte in die Bildunterschrift. Mehrere kurz "
    "hintereinander = ein Beitrag.\n"
    "• Videos bis 60 Sekunden. Der Ton geht mit.\n"
    "• Links zu Instagram, YouTube, Facebook oder TikTok.\n"
    "• Nicht weiterleiten, direkt schicken.\n\n"
    "🔒 Was dann passiert\n"
    "• Die Presse schaut drüber. Öffentlich wird nur, was sie freigibt, mindestens {minuten} Minuten "
    "verzögert und nie genauer als die Karte.\n"
    "• GPS-Daten im Foto werden entfernt, deine Nummer und dein Name stehen nicht auf der Seite.\n"
    "• Schreib, was passiert, nicht wo ihr gerade steht oder übernachtet.\n\n"
    "↩️ Doch nicht? Der Presse Bescheid geben — Löschen in WhatsApp nimmt nichts von der Seite.\n"
    "„stopp“ trennt die Verbindung, „hilfe“ erklärt alles noch einmal."
)
# Zusatz, solange die Presse private Karten bekommt: Dann gehen ungeprüfte Beiträge über Telegram.
TEXT_WA_TELEGRAM = "Zur Prüfung gehen deine Beiträge über Telegram an die Pressestelle."
TEXT_WA_HILFE = (
    "📖 So postest du für die Aktionsseite\n\n"
    "• Fotos hierher schicken, ein paar Worte in die Bildunterschrift. Mehrere kurz hintereinander "
    "= ein Beitrag (bis 10).\n"
    "• Videos bis 60 Sekunden. Der Ton geht mit.\n"
    "• Links zu Instagram, YouTube, Facebook oder TikTok.\n"
    "• Nicht weiterleiten, direkt schicken.\n\n"
    "Die Presse gibt frei, erscheinen tut alles erst mit Verzögerung.\n"
    "„stopp“ trennt die Verbindung. Neu verbinden geht mit dem Link deines Konvois."
)
TEXT_WA_GETRENNT = (
    "Getrennt. Was du ab jetzt schickst, kommt nicht mehr auf die Aktionsseite. "
    "Schon geschickte Beiträge bleiben bei der Presse."
)
TEXT_WA_UNBEKANNT = (
    "Hallo! Diese Nummer nimmt Fotos für eine Aktionsseite an. Bitte zuerst über den Link "
    "deines Konvois verbinden — den gibt es bei eurer Organisation."
)
TEXT_WA_CODE_FALSCH = (
    "Der Code ist unbekannt oder abgelaufen. Einen neuen Link gibt es bei eurer Organisation."
)
TEXT_WA_NICHT_UNTERSTUETZT = (
    "Das kann ich nicht übernehmen. Was geht: Fotos, Videos bis 60 Sekunden und Links zu "
    "Instagram, YouTube, Facebook oder TikTok."
)
TEXT_WA_SEITE_ZU = (
    "Die Aktionsseite „{seite}“ ist gerade nicht aktiv. Fotos, Videos und Links von hier nehme ich "
    "nicht an — sie erscheinen nicht und werden nicht gespeichert."
)
TEXT_WA_TAGESGRENZE = (
    "Für den Moment nehme ich für deinen Konvoi keine weiteren {was} an "
    "(höchstens {n} in 24 Stunden). Später geht es weiter."
)
TEXT_WA_BILD_FEHLT = "Dieses Bild kann ich nicht übernehmen — bitte als JPEG, PNG oder WebP schicken."
TEXT_WA_VIDEO_AUS = "Videos kann ich hier nicht annehmen, nur Fotos und Links."
TEXT_WA_NICHT_GEHOLT = "Das konnte ich gerade nicht abholen — bitte noch einmal schicken."
TEXT_WA_ANGEKOMMEN = "📥 Angekommen: {was} — liegt jetzt bei der Presse."


# Nummer der Organisation und Hash → wann zuletzt „bitte zuerst verbinden“.
# Im Speicher, wie ``_willkommen`` im Telegram-Bot: Nach einem Neustart kommt
# höchstens eine Antwort zu viel, und die Datenbank kennt Unbekannte nie.
_unbekannt: dict[str, float] = {}


def vergessen() -> None:
    _unbekannt.clear()


# ── Kleinteile ohne Datenbank ──────────────────────────────────────────────


def nutzlast_packen(message: dict, contact: dict | None) -> dict:
    """Nachricht und Kontakt enthalten Telefonnummern: nur verschlüsselt ablegen."""
    roh = json.dumps({"message": message, "contact": contact}, separators=(",", ":"))
    return {"enc": encrypt_secret(roh)}


def nutzlast_lesen(nutzlast: dict) -> dict:
    """Gegenstück zu ``nutzlast_packen``: ``{"message": ..., "contact": ...}``."""
    return json.loads(decrypt_secret(nutzlast["enc"]))


def befehl(text_: str | None) -> tuple[str, str] | None:
    """``verbinden K7Q2XM`` → ``("verbinden", "K7Q2XM")``, ``stopp``, ``hilfe``.

    Ohne Rücksicht auf Groß und klein, mit oder ohne ``/``. ``stopp`` und
    ``hilfe`` nur allein — „Stopp an der Grenze“ ist eine Nachricht, kein Befehl."""
    if not text_ or not text_.strip():
        return None
    kopf, _, rest = text_.strip().partition(" ")
    kopf = kopf.lower().removeprefix("/").rstrip(".!")
    rest = rest.strip()
    if kopf == "verbinden":
        return "verbinden", rest
    if kopf in ("stopp", "stop") and not rest:
        return "stopp", ""
    if kopf == "hilfe" and not rest:
        return "hilfe", ""
    return None


def bestaetigung(zahlen: dict[str, int]) -> str:
    """„📥 Angekommen: 3 Fotos und 1 Link — …“ aus ``{"bild": 3, "link": 1}``."""
    teile = []
    for art, eins, mehr in (("bild", "Foto", "Fotos"), ("video", "Video", "Videos"), ("link", "Link", "Links")):
        n = zahlen.get(art, 0)
        if n:
            teile.append(f"{n} {eins if n == 1 else mehr}")
    was = teile[0] if len(teile) == 1 else ", ".join(teile[:-1]) + " und " + teile[-1]
    return TEXT_WA_ANGEKOMMEN.format(was=was)


_ZIFFERN = re.compile(r"\d{7,}")


def fehler_ohne_ziffern(text_: str) -> str:
    """Metas Fehlertext ohne lange Ziffernfolgen (eine Nummer darin bleibt draußen)."""
    return _ZIFFERN.sub("…", text_)


def _grund(e: BaseException) -> str:
    """Wofür ein Eintrag scheiterte, für das Log — ohne lange Ziffernfolgen,
    falls Meta eine Nummer in die Beschreibung schreibt."""
    if isinstance(e, wa.WhatsAppFehler):
        return _ZIFFERN.sub("…", f"WhatsApp {e.code}: {e.beschreibung}")
    return type(e).__name__


@dataclass
class _Nachricht:
    wamid: str
    m: dict
    nummer: str
    wa_hash: str
    zeit: datetime
    name: str | None

    @property
    def kurz(self) -> str:
        return self.wa_hash[:8]

    @property
    def weitergeleitet(self) -> bool:
        k = self.m.get("context") or {}
        return isinstance(k, dict) and bool(k.get("forwarded") or k.get("frequently_forwarded"))


def _lesen(wamid: str, inhalt: dict, eingang: datetime) -> _Nachricht | None:
    m = inhalt.get("message")
    if not isinstance(m, dict):
        return None
    nummer = m.get("from")
    if not isinstance(nummer, str) or not nummer.isascii() or not nummer.isdigit() or not 5 <= len(nummer) <= 20:
        return None
    try:
        zeit = datetime.fromtimestamp(int(m["timestamp"]), timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        zeit = eingang
    profil = ((inhalt.get("contact") or {}).get("profile") or {})
    name = profil.get("name") if isinstance(profil, dict) else None
    return _Nachricht(
        wamid=wamid, m=m, nummer=nummer, wa_hash=kennung_hash(nummer, ZWECK_NUMMER), zeit=zeit,
        name=name if isinstance(name, str) else None,
    )


def _art(m: dict) -> tuple[str, object] | None:
    """Was eine Nachricht ist: ``("bild", medium)``, ``("video", medium)``,
    ``("link", (Link, Text))``, ``("nicht", None)`` — oder ``None`` (still übergehen:
    Reaktionen, Systemmeldungen, Text ohne Link)."""
    typ = m.get("type")
    medium = m.get(typ) if isinstance(typ, str) else None
    medium = medium if isinstance(medium, dict) else {}
    mime = str(medium.get("mime_type") or "").split(";")[0].strip().lower()
    if typ == "image" or (typ == "document" and mime.startswith("image/")):
        return "bild", medium
    if typ == "video" or (typ == "document" and mime.startswith("video/")):
        return "video", medium
    if typ == "document" or typ in NICHT_UNTERSTUETZT:
        return "nicht", None
    if typ == "text":
        gefunden = aktionsseite_link.finden(medium.get("body"))
        return ("link", gefunden) if gefunden is not None else None
    return None


# ── Ein Durchgang ──────────────────────────────────────────────────────────


class _Lauf:
    """Was ein Durchgang braucht: Sitzung, Draht, Uhr — und was er zu bestätigen hat."""

    def __init__(self, db: AsyncSession, org_id: uuid.UUID, api: wa.WhatsAppApi, jetzt: datetime):
        self.db, self.org_id, self.api, self.jetzt = db, org_id, api, jetzt
        self.angekommen: dict[str, tuple[_Nachricht, Counter]] = {}
        # Nummern, die in diesem Durchgang als verbunden galten.
        self.verbunden: set[str] = set()

    async def senden(self, n: _Nachricht, text_: str) -> bool:
        """Antwort an den Absender — nur im Fenster, Fehler nur ins Log: Eine
        Antwort holt niemand nach, und der Beitrag steht schon. ``True``, wenn
        sie hinausging."""
        if self.jetzt - n.zeit >= WA_ANTWORTFENSTER:
            return False
        try:
            await self.api.text(n.nummer, text_)
        except Exception as e:  # noqa: BLE001 — die Antwort ist Beiwerk
            logger.info("WhatsApp: Antwort an %s nicht gesendet (%s)", n.kurz, _grund(e))
            return False
        return True

    def zaehlen(self, n: _Nachricht, art: str) -> None:
        _, zahlen = self.angekommen.setdefault(n.wa_hash, (n, Counter()))
        zahlen[art] += 1
        self.angekommen[n.wa_hash] = (n, zahlen)  # die jüngste Nachricht fürs Fenster


async def _seite_offen(lauf: _Lauf, seite: PublicTracker) -> bool:
    return aktionsseite.ist_aktiv(seite, lauf.jetzt) and await org_module.freigegeben(
        lauf.db, seite.organization_id, org_module.AKTIONSSEITEN
    )


def _minuten(seite: PublicTracker) -> int:
    return max(seite.delay_minutes, aktionsseite.MIN_VERZOEGERUNG_MIN)


async def _ansagen(lauf: _Lauf, n: _Nachricht, absender: PublicTrackerWaAbsender, grund: str, text_: str) -> None:
    """Sagt, warum etwas nicht ankommt — einmal je Grund und ``ANSAGE_WIEDER``,
    nicht auf jedes Bild eines Schwungs."""
    if absender.ansage_grund == grund and absender.ansage_at and absender.ansage_at > lauf.jetzt - ANSAGE_WIEDER:
        return
    absender.ansage_grund, absender.ansage_at = grund, lauf.jetzt
    await lauf.db.commit()
    await lauf.senden(n, text_)


async def _unbekannt_antworten(lauf: _Lauf, n: _Nachricht) -> None:
    """Höchstens einmal je ``UNBEKANNT_PAUSE`` — und nichts wird geholt."""
    jetzt = time.monotonic()
    schluessel = f"{lauf.org_id}:{n.wa_hash}"
    zuletzt = _unbekannt.get(schluessel)
    if zuletzt is not None and jetzt - zuletzt < UNBEKANNT_PAUSE.total_seconds():
        return
    if len(_unbekannt) > 10_000:
        grenze = jetzt - UNBEKANNT_PAUSE.total_seconds()
        for k in [k for k, t in _unbekannt.items() if t < grenze]:
            del _unbekannt[k]
    _unbekannt[schluessel] = jetzt
    await lauf.senden(n, TEXT_WA_UNBEKANNT)


async def _verbinden(lauf: _Lauf, n: _Nachricht, absender: PublicTrackerWaAbsender | None, arg: str) -> None:
    """Nur ein WhatsApp-Code dieser Organisation. Mehrfach nutzbar; ein neuer
    Code ersetzt die bisherige Verbindung der Nummer."""
    db = lauf.db
    code = await db.get(PublicTrackerCode, _code_hash(arg)) if arg else None
    seite = await db.get(PublicTracker, code.tracker_id) if code is not None else None
    konvoi = (
        await db.get(PublicTrackerConvoy, (code.tracker_id, code.convoy_id))
        if code is not None and code.convoy_id is not None else None
    )
    if (
        code is None or code.art != "whatsapp" or code.expires_at <= lauf.jetzt
        or seite is None or seite.organization_id != lauf.org_id or konvoi is None
    ):
        if absender is not None:
            _gesehen(absender, n, lauf.jetzt)
            await db.commit()
        await lauf.senden(n, TEXT_WA_CODE_FALSCH)
        return
    if absender is None:
        absender = PublicTrackerWaAbsender(
            id=uuid.uuid4(), organization_id=lauf.org_id, wa_hash=n.wa_hash,
            wa_enc=encrypt_secret(n.nummer), letzte_nachricht_at=n.zeit,
        )
        db.add(absender)
    absender.tracker_id, absender.convoy_id = code.tracker_id, code.convoy_id
    absender.ansage_grund = absender.ansage_at = None
    # Erst mit der Antwort unten hat die Nummer den Satz über Telegram bekommen
    # (``_ohne_telegram``); was sie früher las, galt womöglich einer anderen Seite.
    absender.created_at = _NIE
    absender_id = absender.id
    _gesehen(absender, n, lauf.jetzt)
    await db.commit()
    lauf.verbunden.add(n.wa_hash)
    await audit.record(
        db, AUDIT_VERBUNDEN, org_id=lauf.org_id, target_type="aktionsseite", target_id=str(seite.id),
        detail={"convoy_id": str(konvoi.convoy_id), "absender": n.kurz},
    )
    antwort = TEXT_WA_VERBUNDEN.format(
        konvoi=konvoi.display_name, seite=seite.title, minuten=_minuten(seite)
    )
    if seite.presse_karten_privat:
        antwort += "\n\n" + TEXT_WA_TELEGRAM
    if await lauf.senden(n, antwort):
        await db.execute(
            update(PublicTrackerWaAbsender).where(PublicTrackerWaAbsender.id == absender_id)
            .values(created_at=lauf.jetzt)
        )
        await db.commit()


def _code_hash(code: str) -> str:
    # Spät importiert: Der Telegram-Bot ruft dieses Modul (Benachrichtigungen).
    from app.services.aktionsseite_telegram import code_hash

    return code_hash(code)


def _gesehen(absender: PublicTrackerWaAbsender, n: _Nachricht, jetzt: datetime) -> None:
    """Profilname und letzte Nachricht (für das Antwortfenster und das Aufräumen)."""
    # Ohne Namen in dieser Nachricht bleibt der gespeicherte stehen — sonst stünden
    # neue Beiträge bei ``show_sender`` als „unbekannt“ da.
    if n.name:
        absender.profil_name = aktionsseite_beitrag.name_bereinigen(n.name)
    zeit = min(n.zeit, jetzt)
    if absender.letzte_nachricht_at is None or zeit > absender.letzte_nachricht_at:
        absender.letzte_nachricht_at = zeit


def _sender_name(seite: PublicTracker, absender: PublicTrackerWaAbsender) -> str | None:
    return aktionsseite_beitrag.absender(seite, absender.profil_name)


def _ohne_telegram(seite: PublicTracker, absender: PublicTrackerWaAbsender, n: _Nachricht) -> bool:
    """Darf nie als Karte nach Telegram: Beim letzten „verbinden“ stand der Satz
    darüber noch nicht in der Antwort, oder die Nachricht ist älter als der Schalter."""
    seit = seite.presse_karten_seit
    return seit is None or min(absender.created_at, n.zeit) < seit


async def _album(lauf: _Lauf, n: _Nachricht, absender: PublicTrackerWaAbsender) -> PublicTrackerPost | None:
    """Der Beitrag, an den dieses Bild gehört — der letzte desselben Absenders,
    wenn er noch wartet, zum selben Konvoi gehört, Platz hat und sein erstes
    Bild höchstens ``ALBUM_FENSTER`` vor diesem kam. Sonst ``None``.

    Gesperrt bis zum Commit: Gibt die Presse ihn im selben Moment frei, ginge
    sonst ein Bild mit hinaus, das sie nie gesehen hat."""
    post = (await lauf.db.execute(
        select(PublicTrackerPost)
        .where(PublicTrackerPost.sender_wa_id == absender.id, PublicTrackerPost.quelle == "whatsapp")
        .order_by(PublicTrackerPost.taken_at.desc(), PublicTrackerPost.created_at.desc())
        .limit(1)
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .with_for_update(of=PublicTrackerPost)
        .execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if (
        post is None or post.status != "wartet" or post.link_url is not None or post.video is not None
        or (post.tracker_id, post.convoy_id) != (absender.tracker_id, absender.convoy_id)
        or len(post.photos) >= BILDER_JE_BEITRAG
        or not timedelta(0) <= n.zeit - post.taken_at <= ALBUM_FENSTER
    ):
        return None
    return post


async def _bild(
    lauf: _Lauf, n: _Nachricht, absender: PublicTrackerWaAbsender, seite: PublicTracker, medium: dict
) -> None:
    mime = str(medium.get("mime_type") or "").split(";")[0].strip().lower()
    media_id = medium.get("id")
    if mime not in BILD_MIME or not isinstance(media_id, str):
        await lauf.senden(n, TEXT_WA_BILD_FEHLT)
        return
    if await aktionsseite_beitrag.heute(
        lauf.db, absender.tracker_id, absender.convoy_id, "whatsapp", "bild", lauf.jetzt
    ) >= BILDER_JE_TAG:
        logger.info("WhatsApp: Tagesgrenze für Fotos erreicht (Absender %s)", n.kurz)
        await _ansagen(lauf, n, absender, "tagesgrenze", TEXT_WA_TAGESGRENZE.format(was="Fotos", n=BILDER_JE_TAG))
        return
    # Scheitert das Holen, steigt der Fehler auf: neuer Versuch im nächsten Durchgang.
    roh, _ = await lauf.api.medium(media_id)
    try:
        bild = aktionsseite_bild.verarbeiten(roh)
    except aktionsseite_bild.BildFehler as e:
        logger.info("WhatsApp: Bild nicht übernommen (%s, Absender %s)", e, n.kurz)
        await lauf.senden(n, TEXT_WA_BILD_FEHLT)
        return
    unterschrift = medium.get("caption") if isinstance(medium.get("caption"), str) else None
    post = await _album(lauf, n, absender)
    if post is None:
        post = aktionsseite_beitrag.neuer_beitrag(
            tracker_id=absender.tracker_id, convoy_id=absender.convoy_id, quelle="whatsapp",
            taken_at=n.zeit, text_=unterschrift, sender_name=_sender_name(seite, absender),
            wa_message_id=n.wamid, sender_wa_id=absender.id,
            ohne_telegram=_ohne_telegram(seite, absender, n),
        )
        lauf.db.add(post)
    elif unterschrift and not post.text_raw:
        # Die erste Unterschrift im Schwung zählt, nicht unbedingt die am ersten Bild.
        post.text_raw = unterschrift
        if not post.text_edited_by_presse:
            post.text_public = aktionsseite_beitrag.kuerzen(unterschrift)
    await aktionsseite_beitrag.bild_anhaengen(lauf.db, post, bild)
    try:
        await lauf.db.commit()
    except IntegrityError:
        await lauf.db.rollback()  # dieselbe Nachricht zum zweiten Mal
        return
    lauf.zaehlen(n, "bild")


async def _video(
    lauf: _Lauf, n: _Nachricht, absender: PublicTrackerWaAbsender, seite: PublicTracker, medium: dict
) -> None:
    """Ein Video ist immer ein eigener Beitrag. WhatsApp nennt keine Länge —
    die prüft der Medien-Container."""
    media_id = medium.get("id")
    if not isinstance(media_id, str):
        await lauf.senden(n, TEXT_WA_NICHT_GEHOLT)
        return
    try:
        aktionsseite_beitrag.video_vorpruefen(None)
    except aktionsseite_beitrag.VideoAus:
        await _ansagen(lauf, n, absender, "video_aus", TEXT_WA_VIDEO_AUS)
        return
    if await aktionsseite_beitrag.heute(
        lauf.db, absender.tracker_id, absender.convoy_id, "whatsapp", "video", lauf.jetzt
    ) >= VIDEOS_JE_TAG:
        logger.info("WhatsApp: Tagesgrenze für Videos erreicht (Absender %s)", n.kurz)
        await _ansagen(lauf, n, absender, "videogrenze", TEXT_WA_TAGESGRENZE.format(was="Videos", n=VIDEOS_JE_TAG))
        return
    roh, _ = await lauf.api.medium(media_id)
    unterschrift = medium.get("caption") if isinstance(medium.get("caption"), str) else None
    try:
        post = await aktionsseite_beitrag.video_beitrag(
            lauf.db, tracker_id=absender.tracker_id, convoy_id=absender.convoy_id, quelle="whatsapp",
            taken_at=n.zeit, text_=unterschrift, sender_name=_sender_name(seite, absender), roh=roh,
            wa_message_id=n.wamid, sender_wa_id=absender.id,
            ohne_telegram=_ohne_telegram(seite, absender, n),
        )
    except aktionsseite_video.VideoFehler as e:
        logger.info("WhatsApp: Video nicht übernommen (%s, Absender %s)", e, n.kurz)
        await lauf.senden(n, str(e))
        return
    if post is not None:
        lauf.zaehlen(n, "video")


async def _link(
    lauf: _Lauf, n: _Nachricht, absender: PublicTrackerWaAbsender, seite: PublicTracker,
    link: aktionsseite_link.Link, text_: str | None,
) -> None:
    """Ein Link ist immer ein eigener Beitrag. Als Antwort auf ein eigenes Foto
    gehört er zu dessen Zeit und damit zu dessen Ort, sonst zur Zeit der Nachricht."""
    if await aktionsseite_beitrag.heute(
        lauf.db, absender.tracker_id, absender.convoy_id, "whatsapp", "link", lauf.jetzt
    ) >= LINKS_JE_TAG:
        logger.info("WhatsApp: Tagesgrenze für Links erreicht (Absender %s)", n.kurz)
        await _ansagen(lauf, n, absender, "linkgrenze", TEXT_WA_TAGESGRENZE.format(was="Links", n=LINKS_JE_TAG))
        return
    zeit = n.zeit
    bezug = (n.m.get("context") or {}).get("id")
    if isinstance(bezug, str) and bezug:
        vorher = (await lauf.db.execute(
            select(PublicTrackerPost).where(
                PublicTrackerPost.wa_message_id == bezug,
                PublicTrackerPost.tracker_id == absender.tracker_id,
                PublicTrackerPost.convoy_id == absender.convoy_id,
            )
        )).scalar_one_or_none()
        if vorher is not None:
            zeit = vorher.taken_at
    vorschau = await aktionsseite_vorschau.holen(link)
    post = await aktionsseite_beitrag.link_beitrag(
        lauf.db, tracker_id=absender.tracker_id, convoy_id=absender.convoy_id, quelle="whatsapp",
        taken_at=zeit, text_=text_, sender_name=_sender_name(seite, absender), link=link, vorschau=vorschau,
        wa_message_id=n.wamid, sender_wa_id=absender.id,
        ohne_telegram=_ohne_telegram(seite, absender, n),
    )
    if post is not None:
        lauf.zaehlen(n, "link")


async def _eintrag(lauf: _Lauf, n: _Nachricht) -> None:
    """Eine Nachricht. Wirft, wenn sie später noch einmal versucht werden soll."""
    db = lauf.db
    absender = (await db.execute(
        select(PublicTrackerWaAbsender).where(
            PublicTrackerWaAbsender.organization_id == lauf.org_id,
            PublicTrackerWaAbsender.wa_hash == n.wa_hash,
        )
    )).scalar_one_or_none()
    b = befehl((n.m.get("text") or {}).get("body") if n.m.get("type") == "text" else None)
    if b is not None and b[0] == "verbinden":
        await _verbinden(lauf, n, absender, b[1])
        return
    if absender is None:
        await _unbekannt_antworten(lauf, n)
        return
    lauf.verbunden.add(n.wa_hash)
    _gesehen(absender, n, lauf.jetzt)
    if b is not None and b[0] == "stopp":
        await db.delete(absender)
        await db.commit()
        lauf.verbunden.discard(n.wa_hash)
        await lauf.senden(n, TEXT_WA_GETRENNT)
        return
    if b is not None and b[0] == "hilfe":
        await db.commit()
        await lauf.senden(n, TEXT_WA_HILFE)
        return
    art = _art(n.m)
    if art is None:
        await db.commit()
        return
    seite = await db.get(PublicTracker, absender.tracker_id)
    if seite is None:
        return
    if not await _seite_offen(lauf, seite):
        await _ansagen(lauf, n, absender, "seite_zu", TEXT_WA_SEITE_ZU.format(seite=seite.title))
        return
    # Weitergeleitetes kann alt sein oder von woanders — Zeit und Ort passen nicht.
    if n.weitergeleitet:
        await db.commit()
        return
    was, inhalt = art
    if was == "nicht":
        await _ansagen(lauf, n, absender, "nicht_unterstuetzt", TEXT_WA_NICHT_UNTERSTUETZT)
    elif was == "bild":
        await _bild(lauf, n, absender, seite, inhalt)
    elif was == "video":
        await _video(lauf, n, absender, seite, inhalt)
    else:
        await _link(lauf, n, absender, seite, *inhalt)


async def _fehlgeschlagen(lauf: _Lauf, wamid: str, n: _Nachricht, e: BaseException) -> None:
    zeile = await lauf.db.get(PublicTrackerWaEingang, wamid)
    if zeile is None:
        # Schon ausgetragen: Der Fehler kam nach dem inneren Commit (z. B. im Audit
        # nach dem Verbinden). Keine Wiederholung, keine Antwort — aber eine Zeile.
        logger.warning(
            "WhatsApp: Nachricht nach Teilverarbeitung gescheitert (%s, Absender %s)", _grund(e), n.kurz
        )
        return
    if isinstance(e, wa.WhatsAppFehler) and e.code in wa.TOKEN_ABGELEHNT:
        # Token abgelaufen oder entzogen: In der Admin-Karte sichtbar machen. Die
        # Annahme läuft weiter; erst neues Speichern setzt den Status zurück.
        zugang = await lauf.db.get(PublicTrackerWhatsApp, lauf.org_id)
        if zugang is not None:
            zugang.status = "ungueltig"
            zugang.last_error = fehler_ohne_ziffern(e.beschreibung)
            zugang.checked_at = lauf.jetzt
    zeile.versuche += 1
    if zeile.versuche >= WA_EINGANG_VERSUCHE:
        await lauf.db.delete(zeile)
        logger.warning(
            "WhatsApp: Nachricht nach %s Versuchen verworfen (%s, Absender %s)",
            zeile.versuche, _grund(e), n.kurz,
        )
        await lauf.db.commit()
        if n.wa_hash in lauf.verbunden:
            await lauf.senden(n, TEXT_WA_NICHT_GEHOLT)
        return
    logger.info("WhatsApp: Versuch %s gescheitert (%s, Absender %s)", zeile.versuche, _grund(e), n.kurz)
    await lauf.db.commit()


async def _durchgang(org_id: uuid.UUID, jetzt: datetime, transport) -> int:
    async with AsyncSessionLocal() as db:
        zugang = await db.get(PublicTrackerWhatsApp, org_id)
        if zugang is None or not await org_module.freigegeben(db, org_id, org_module.AKTIONSSEITEN):
            return 0
        api = wa.WhatsAppApi(
            decrypt_secret(zugang.token_enc), zugang.phone_number_id,
            transport=transport if transport is not None else wa.transport,
        )
        zeilen = (await db.execute(
            select(PublicTrackerWaEingang).where(PublicTrackerWaEingang.organization_id == org_id)
            .order_by(PublicTrackerWaEingang.created_at, PublicTrackerWaEingang.wamid)
        )).scalars().all()
        eintraege: list[tuple[str, datetime, _Nachricht | None, int]] = []
        for z in zeilen:
            try:
                n = _lesen(z.wamid, nutzlast_lesen(z.nutzlast), z.created_at)
            except Exception:  # noqa: BLE001 — unlesbar (Schlüssel gewechselt, kaputt)
                n = None
            eintraege.append((z.wamid, z.created_at, n, z.versuche))
        # Ein Webhook trägt mehrere Nachrichten mit gleichem ``created_at``:
        # dann zählt ihre eigene Zeit.
        eintraege.sort(key=lambda e: (e[1], e[2].zeit if e[2] is not None else e[1]))
        lauf = _Lauf(db, org_id, api, jetzt)
        # Scheitert eine Nachricht, wartet der Rest dieser Nummer bis zum nächsten
        # Durchgang — sonst käme ein „verbinden“ vor einem Bild davor an die Reihe.
        warten: set[str] = set()
        erledigt = 0
        for wamid, eingang, n, versuche in eintraege:
            if n is None:
                await db.execute(delete(PublicTrackerWaEingang).where(PublicTrackerWaEingang.wamid == wamid))
                await db.commit()
                logger.warning("WhatsApp: Eintrag nicht lesbar, verworfen")
                erledigt += 1
                continue
            if n.wa_hash in warten:
                continue
            if versuche and jetzt < eingang + versuche * WA_WIEDERHOLEN_NACH:
                # Noch nicht wieder dran — und die Nummer wartet mit, der Reihe wegen.
                warten.add(n.wa_hash)
                continue
            weg = delete(PublicTrackerWaEingang).where(PublicTrackerWaEingang.wamid == wamid)
            try:
                # Erst austragen: Jeder Commit der Verarbeitung nimmt das mit,
                # ein Fehler davor rollt es zurück.
                await db.execute(weg)
                await _eintrag(lauf, n)
                await db.execute(weg)
                await db.commit()
            except Exception as e:  # noqa: BLE001 — jeder Fehler ist ein Fehlversuch
                await db.rollback()
                warten.add(n.wa_hash)
                await _fehlgeschlagen(lauf, wamid, n, e)
                continue
            erledigt += 1
        for n, zahlen in lauf.angekommen.values():
            await lauf.senden(n, bestaetigung(zahlen))
        return erledigt


# ── Benachrichtigen ────────────────────────────────────────────────────────


def _kurz(text_: str, n: int) -> str:
    return text_ if len(text_) <= n else text_[: n - 1] + "…"


def oeffentlich_text(seite: PublicTracker, posts: list[PublicTrackerPost]) -> str:
    """Was ein Absender liest: nur der öffentliche Text, nie der Rohtext."""
    namen = {k.convoy_id: k.display_name for k in seite.convoys}
    konvois = " und ".join(sorted({f"„{namen.get(p.convoy_id, 'dem Konvoi')}“" for p in posts}))
    if len(posts) == 1:
        text_ = TEXT_WA_OEFFENTLICH.format(was="Dein Beitrag", konvois=konvois, ist="ist", seite=seite.title)
        if posts[0].text_public:
            text_ += f"\n\n„{_kurz(posts[0].text_public, 200)}“"
        return text_
    return TEXT_WA_OEFFENTLICH.format(
        was=f"{len(posts)} Beiträge von dir", konvois=konvois, ist="sind", seite=seite.title
    )


async def absender_benachrichtigen(
    db: AsyncSession, seite: PublicTracker, posts: list[PublicTrackerPost], jetzt: datetime
) -> int:
    """Sagt jedem WhatsApp-Absender, dass Beiträge von ihm jetzt öffentlich sind —
    eine Nachricht je Person und Aufruf, nicht je Beitrag. Gibt die Zahl der
    zugestellten zurück.

    Nur innerhalb von ``WA_ANTWORTFENSTER`` nach seiner letzten Nachricht; wer
    länger still war, erfährt es nicht (Vorlagen-Nachrichten gibt es nicht). Der
    Aufrufer übergibt nur Beiträge, die gerade öffentlich wurden — Ablehnungen
    gehören nie dazu. Was scheitert, steht höchstens im Log (mit ``wa_hash[:8]``)
    und wird nicht wiederholt: eine Benachrichtigung ist Beiwerk."""
    if not settings.whatsapp_enabled:
        return 0
    je_absender: dict[uuid.UUID, list[PublicTrackerPost]] = {}
    for p in posts:
        if p.sender_wa_id is not None:
            je_absender.setdefault(p.sender_wa_id, []).append(p)
    if not je_absender:
        return 0
    zugang = await db.get(PublicTrackerWhatsApp, seite.organization_id)
    if zugang is None:
        return 0
    api = wa.api_fuer(decrypt_secret(zugang.token_enc), zugang.phone_number_id)
    zeilen = (await db.execute(
        select(PublicTrackerWaAbsender).where(
            PublicTrackerWaAbsender.id.in_(je_absender),
            PublicTrackerWaAbsender.organization_id == seite.organization_id,
        )
    )).scalars().all()
    zugestellt = 0
    for absender in zeilen:
        if absender.letzte_nachricht_at is None or jetzt - absender.letzte_nachricht_at >= WA_ANTWORTFENSTER:
            continue
        try:
            await api.text(decrypt_secret(absender.wa_enc), oeffentlich_text(seite, je_absender[absender.id]))
            zugestellt += 1
        except Exception as e:  # noqa: BLE001 — Beiwerk, nie die Veröffentlichung gefährden
            logger.info("WhatsApp: Absender %s nicht benachrichtigt (%s)", absender.wa_hash[:8], _grund(e))
    return zugestellt


# Diese Beiträge bekommen keine Karte in Telegram; ohne die Zeile übersähe sie die Presse.
HINWEIS_QUELLEN = ("whatsapp", "foto_link")


async def telegram_hinweis(db: AsyncSession, org_id: uuid.UUID, jetzt: datetime) -> int:
    """Schreibt in jede verbundene Telegram-Gruppe (oder jedes Thema) eine Zeile,
    wenn Beiträge ihres Konvois ohne Telegram-Karte (``HINWEIS_QUELLEN``) auf Presse warten. Gibt die Zahl der
    geschriebenen Zeilen zurück.

    Höchstens eine Zeile je Gruppe und ``PRESSE_HINWEIS_PAUSE`` (Zeitpunkt
    ``wa_hinweis_at`` am Chat, getrennt von den Telegram-Ansagen), und nur, wenn
    seit der letzten Zeile etwas Neues wartet — dieselben Beiträge mahnt sie
    nicht noch einmal. Scheitert Telegram (etwa 429), entfällt die Zeile ohne
    Nachholen. Nichts davon ist Inhalt des Beitrags: keine Namen, kein Foto, keine Knöpfe."""
    from app.services import aktionsseite_telegram as tg  # Zyklus: tg importiert dieses Modul

    if not settings.telegram_enabled:
        return 0
    bot = await db.get(PublicTrackerTelegram, org_id)
    if bot is None or bot.status == "ungueltig" or not await org_module.freigegeben(
        db, org_id, org_module.AKTIONSSEITEN
    ):
        return 0
    chats = (await db.execute(
        select(PublicTrackerChat, PublicTracker).join(
            PublicTracker, PublicTracker.id == PublicTrackerChat.tracker_id
        ).where(PublicTracker.organization_id == org_id)
    )).all()
    api = None
    gesendet = 0
    for chat, seite in chats:
        if not aktionsseite.ist_aktiv(seite, jetzt):
            continue
        if chat.wa_hinweis_at is not None and jetzt - chat.wa_hinweis_at < PRESSE_HINWEIS_PAUSE:
            continue
        wartet = (
            PublicTrackerPost.tracker_id == chat.tracker_id, PublicTrackerPost.convoy_id == chat.convoy_id,
            PublicTrackerPost.quelle.in_(HINWEIS_QUELLEN), PublicTrackerPost.status == "wartet",
        )
        n, neu = (await db.execute(
            select(
                func.count(),
                func.count() if chat.wa_hinweis_at is None
                else func.count().filter(neu_seit(chat.wa_hinweis_at)),
            ).where(*wartet)
        )).one()
        if not n or not neu:
            continue
        # Erst belegen, dann senden: Läuft die Schleife auf zwei Knoten, schreibt nur einer.
        belegt = await db.execute(
            update(PublicTrackerChat).where(
                PublicTrackerChat.id == chat.id,
                or_(
                    PublicTrackerChat.wa_hinweis_at.is_(None),
                    PublicTrackerChat.wa_hinweis_at <= jetzt - PRESSE_HINWEIS_PAUSE,
                ),
            ).values(wa_hinweis_at=jetzt)
        )
        await db.commit()
        if not belegt.rowcount:
            continue
        if api is None:
            api = tg.api_fuer(decrypt_secret(bot.bot_token_enc))
        try:
            await api.senden(
                chat.chat_id, TEXT_HINWEIS_EINS if n == 1 else TEXT_HINWEIS_VIELE.format(n=n),
                thread_id=chat.thread_id,
            )
            gesendet += 1
        except TelegramFehler as e:
            logger.info("Hinweis in der Telegram-Gruppe entfallen (%s)", e.beschreibung)
    return gesendet


def _sperrschluessel(org_id: uuid.UUID) -> int:
    # Eigener Schlüsselraum: Der Telegram-Bot sperrt mit „telegram:“.
    return int.from_bytes(hashlib.sha256(b"whatsapp:" + org_id.bytes).digest()[:8], "big", signed=True)


async def einmal_verarbeiten(
    org_id: uuid.UUID, jetzt: datetime | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> int:
    """Alle wartenden Einträge einer Organisation, der Reihe nach. Gibt die
    Zahl der erledigten (auch der verworfenen) zurück; 0, wenn ein anderer
    Prozess die Organisation gerade bearbeitet."""
    jetzt = jetzt or datetime.now(timezone.utc)
    schluessel = _sperrschluessel(org_id)
    async with engine.connect() as conn:
        if not await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": schluessel}):
            return 0
        try:
            return await _durchgang(org_id, jetzt, transport)
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": schluessel})


async def aufraeumen(jetzt: datetime | None = None) -> None:
    """Verbindungen ohne Nachricht seit ``WA_VERBINDUNG_MAX_RUHE``, hängende
    Eingangszeilen, abgelaufene WhatsApp-Codes und Presse- und Foto-Links, die seit
    ``PRESSE_LINK_AUFBEWAHRUNG`` gesperrt oder abgelaufen sind."""
    jetzt = jetzt or datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        ruhe = jetzt - WA_VERBINDUNG_MAX_RUHE
        absender = await db.execute(delete(PublicTrackerWaAbsender).where(or_(
            PublicTrackerWaAbsender.letzte_nachricht_at < ruhe,
            PublicTrackerWaAbsender.letzte_nachricht_at.is_(None) & (PublicTrackerWaAbsender.created_at < ruhe),
        )))
        eingang = await db.execute(delete(PublicTrackerWaEingang).where(
            PublicTrackerWaEingang.created_at < jetzt - EINGANG_MAX_ALTER
        ))
        codes = await db.execute(delete(PublicTrackerCode).where(
            PublicTrackerCode.art == "whatsapp", PublicTrackerCode.expires_at < jetzt
        ))
        nachlauf = jetzt - PRESSE_LINK_AUFBEWAHRUNG
        links = await db.execute(delete(PublicTrackerPresseLink).where(or_(
            PublicTrackerPresseLink.revoked_at < nachlauf, PublicTrackerPresseLink.expires_at < nachlauf,
        )))
        foto_links = await db.execute(delete(PublicTrackerFotoLink).where(or_(
            PublicTrackerFotoLink.revoked_at < nachlauf, PublicTrackerFotoLink.expires_at < nachlauf,
        )))
        await db.commit()
    if absender.rowcount or eingang.rowcount or codes.rowcount or links.rowcount or foto_links.rowcount:
        logger.info(
            "WhatsApp aufgeräumt: %s Verbindungen, %s Eingänge, %s Codes, %s Presse-Links, "
            "%s Foto-Links",
            absender.rowcount, eingang.rowcount, codes.rowcount, links.rowcount, foto_links.rowcount,
        )


async def schleifen_runde(zuletzt_aufgeraeumt: float) -> float:
    """Eine Runde der Schleife; gibt den Zeitpunkt des letzten Aufräumens zurück.

    Verarbeitet wird nur mit ``WHATSAPP_ENABLED``. Die Hinweiszeile und das
    Aufräumen laufen immer: Fotos über den Foto-Link hängen nicht an WhatsApp,
    und wer WhatsApp abschaltet, behält keine Verbindungen über die Frist hinaus."""
    if settings.whatsapp_enabled:
        try:
            async with AsyncSessionLocal() as db:
                orgs = (await db.execute(
                    select(PublicTrackerWaEingang.organization_id).distinct().join(
                        PublicTrackerWhatsApp,
                        PublicTrackerWhatsApp.organization_id == PublicTrackerWaEingang.organization_id,
                    )
                )).scalars().all()
            for org_id in orgs:
                try:
                    await einmal_verarbeiten(org_id)
                except Exception:
                    logger.exception("WhatsApp: Durchgang für Organisation %s gescheitert", org_id)
        except Exception:
            logger.exception("WhatsApp-Schleife: Durchgang gescheitert")
    try:
        async with AsyncSessionLocal() as db:
            wartend = (await db.execute(
                select(PublicTracker.organization_id).distinct().join(
                    PublicTrackerPost, PublicTrackerPost.tracker_id == PublicTracker.id
                ).where(PublicTrackerPost.quelle.in_(HINWEIS_QUELLEN), PublicTrackerPost.status == "wartet")
            )).scalars().all()
        for org_id in wartend:
            try:
                async with AsyncSessionLocal() as db:
                    await telegram_hinweis(db, org_id, datetime.now(timezone.utc))
            except Exception:
                logger.exception("Hinweiszeile für Organisation %s gescheitert", org_id)
    except Exception:
        logger.exception("Hinweiszeile: Durchgang gescheitert")
    if time.monotonic() - zuletzt_aufgeraeumt > AUFRAEUMEN_ALLE:
        zuletzt_aufgeraeumt = time.monotonic()
        try:
            await aufraeumen()
        except Exception:
            logger.exception("WhatsApp-Schleife: Aufräumen gescheitert")
    return zuletzt_aufgeraeumt


async def whatsapp_schleife(intervall: float = 5.0) -> None:
    """Läuft immer (Hinweiszeile, Aufräumen); verarbeitet nur mit ``WHATSAPP_ENABLED``. Ein
    Fehler beendet nie die Schleife."""
    # ``-inf`` statt 0: ``time.monotonic()`` zählt ab Systemstart, kurz nach einem
    # Neustart des Rechners fiele das erste Aufräumen sonst bis zu einer Stunde aus.
    zuletzt_aufgeraeumt = float("-inf")
    while True:
        try:
            zuletzt_aufgeraeumt = await schleifen_runde(zuletzt_aufgeraeumt)
        except Exception:
            logger.exception("WhatsApp-Schleife: Runde gescheitert")
        await asyncio.sleep(intervall)
