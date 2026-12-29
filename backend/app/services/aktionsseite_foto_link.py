"""Foto-Link: Fahrer laden Fotos für die Aktionsseite im Browser hoch. Wie Videos
in Stücken ankommen, steht in ``aktionsseite_foto_video``.

Ein Link gehört einem Konvoi einer Seite und kann nur hochladen. Das Token steht
nur als SHA-256 in der Datenbank, ebenso die Kennung, die sich jeder Browser
selbst gibt. Beiträge entstehen über ``aktionsseite_beitrag``, geprüft wird über
``aktionsseite_freigabe`` — hier stehen Link, Gerät und die Grenzen.

Die Grenzen rechnen damit, dass Fremde den QR-Code haben: Ein Gerät, von dem die
Presse noch nichts freigegeben hat, darf wenig, und alle neuen Geräte eines
Links zusammen auch. Schon freigegebene Geräte senden weiter.

Koordinate, Token und Kennung stehen in keiner Fehlermeldung und keinem Log.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md.
"""
import asyncio
import hashlib
import hmac
import logging
import math
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy
from app.models.public_tracker import (
    BILDER_JE_BEITRAG,
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerFotoGeraet,
    PublicTrackerFotoLink,
    PublicTrackerPhoto,
    PublicTrackerPost,
    PublicTrackerVideo,
)
from app.services import aktionsseite, aktionsseite_bild, aktionsseite_video, org_module
from app.services import aktionsseite_beitrag as beitrag
from app.services import aktionsseite_freigabe as freigabe
from app.services.aktionsseite_foto_ort import FotoZeitFehler, anderer_weg, ort_bestimmen, weg_und_stelle
from app.services.aktionsseite_freigabe import Pruefer

logger = logging.getLogger(__name__)

QUELLE = "foto_link"
# Ohne ``valid_until`` an der Seite gilt ein Link so lange.
FOTO_LINK_OHNE_ENDE = timedelta(days=90)
# Wartende Beiträge eines Geräts, von dem noch nie etwas freigegeben wurde.
WARTEND_JE_NEUEM_GERAET = 2
# Wartende Beiträge aller neuen Geräte eines Links zusammen. Fängt den, der
# seine Kennung ständig löscht.
WARTEND_NEUE_JE_LINK = 20
NAME_VORGABE = "Foto-Link"

# Grund → (HTTP-Status, Text für den Fahrer). ``zeit`` und ``bild`` tragen den
# Text ihres Fehlers.
GRUENDE: dict[str, tuple[int, str]] = {
    "link_ungueltig": (404, "Dieser Link gilt nicht mehr."),
    "nicht_aktiv": (409, "Die Aktion ist beendet oder pausiert."),
    "planung": (409, "Der Konvoi ist noch nicht losgefahren. Fotos gehen ab der Abfahrt."),
    "geraet_neu": (
        409,
        "Deine ersten Fotos liegen bei der Presse. "
        "Sobald eins freigegeben ist, kannst du mehr schicken.",
    ),
    "link_voll": (
        409,
        "Gerade warten sehr viele Fotos auf die Presse. Bitte später noch einmal versuchen.",
    ),
    "geraet_gesperrt": (
        403,
        "Von diesem Gerät nehmen wir keine Fotos mehr an. "
        "Bei Fragen melde dich bei deiner Organisation.",
    ),
    "tagesgrenze": (429, "Für heute sind genug Fotos da. Morgen geht es weiter."),
    "tagesgrenze_video": (429, "Für heute sind genug Videos da. Fotos gehen noch."),
    "abgelaufen": (409, "Die Aktionsseite ist abgelaufen. Verlängere sie zuerst."),
    "schon_gesperrt": (409, "Dieser Link ist schon gesperrt. Lege einen neuen an."),
    "kein_geraet": (409, "Zu diesem Beitrag ist kein Gerät bekannt."),
}

# Ein eigener Pool statt Semaphore und ``to_thread``: Bricht der Browser ab,
# gäbe die Semaphore ihren Platz frei, während der Thread weiterrechnet — wer
# oft abbricht, hätte beliebig viele Bilder zugleich in Arbeit.
_BILDER = ThreadPoolExecutor(max_workers=2, thread_name_prefix="foto-link")


class Abgelehnt(Exception):
    """Nicht angenommen; ``meldung`` ist der Satz für den Fahrer."""

    def __init__(self, grund: str, meldung: str | None = None, status: int = 422):
        super().__init__(grund)
        self.grund = grund
        if meldung is None:
            status, meldung = GRUENDE[grund]
        self.status = status
        self.meldung = meldung


def hash_von(wert: str) -> str:
    return hashlib.sha256(wert.encode()).hexdigest()


# ── Link ───────────────────────────────────────────────────────────────────


async def anlegen(
    db: AsyncSession,
    seite: PublicTracker,
    convoy_id: uuid.UUID,
    *,
    name: str,
    von: uuid.UUID | None,
    jetzt: datetime,
) -> tuple[PublicTrackerFotoLink, str]:
    """Legt den Link an (ohne Commit); wirft ``Abgelehnt`` bei abgelaufener Seite.
    Der Ablauf steht damit fest: Eine später verlängerte Seite braucht einen neuen
    Ausdruck, statt dass alte still weiterleben."""
    if seite.valid_until is not None and seite.valid_until <= jetzt:
        raise Abgelehnt("abgelaufen")
    token = secrets.token_urlsafe(32)
    zeile = PublicTrackerFotoLink(
        tracker_id=seite.id,
        convoy_id=convoy_id,
        name=name.strip()[:80] or NAME_VORGABE,
        token_hash=hash_von(token),
        expires_at=seite.valid_until or jetzt + FOTO_LINK_OHNE_ENDE,
        created_by_id=von,
    )
    db.add(zeile)
    await db.flush()
    return zeile, token


def _offen(link: PublicTrackerFotoLink, jetzt: datetime) -> bool:
    return link.revoked_at is None and link.expires_at > jetzt


async def gueltig(
    db: AsyncSession, token: str, jetzt: datetime
) -> tuple[PublicTrackerFotoLink, PublicTracker] | None:
    """Link und Seite, wenn der Link jetzt wirkt — sonst None, ohne Grund.

    Dass der Konvoi noch an der Seite hängt, sagt schon die Zeile: Fällt er
    heraus, fällt der Link mit (CASCADE)."""
    if not token:
        return None
    gesucht = hash_von(token)
    link = (
        await db.execute(
            select(PublicTrackerFotoLink).where(PublicTrackerFotoLink.token_hash == gesucht)
        )
    ).scalar_one_or_none()
    if link is None or not hmac.compare_digest(link.token_hash, gesucht):
        return None
    if not _offen(link, jetzt):
        return None
    seite = await db.get(PublicTracker, link.tracker_id)
    if seite is None:
        return None
    if not await org_module.freigegeben(db, seite.organization_id, org_module.AKTIONSSEITEN):
        return None
    return link, seite


async def _sperren(
    db: AsyncSession, tracker_id: uuid.UUID, convoy_id: uuid.UUID, link_id: uuid.UUID
) -> PublicTrackerFotoLink | None:
    """Sperrt Seite, Konvoi und Link bis zum Ende der Transaktion; None, wenn es
    eins davon nicht mehr gibt.

    Die Seite nur lesend (``FOR SHARE``): Ihre Einstellungen dürfen sich nicht
    mehr ändern, bis der Beitrag steht. Sonst überlebte ein Name das Abschalten
    der Absender, das alle gespeicherten löscht. Der Konvoi, weil die Tagesgrenze
    über alle seine Links gilt; ``key_share`` lässt Beiträge aus Telegram und
    WhatsApp derweil durch.

    Die Reihenfolge Seite, Konvoi, Link ist die beim Ändern und Löschen einer
    Seite und beim Löschen eines Konvois (CASCADE); eine andere wäre ein Deadlock."""
    seite = await db.execute(
        select(PublicTracker.id).where(PublicTracker.id == tracker_id).with_for_update(read=True)
    )
    if seite.scalar_one_or_none() is None:
        return None
    konvoi = await db.execute(
        select(PublicTrackerConvoy.convoy_id)
        .where(
            PublicTrackerConvoy.tracker_id == tracker_id,
            PublicTrackerConvoy.convoy_id == convoy_id,
        )
        .with_for_update(key_share=True)
    )
    if konvoi.scalar_one_or_none() is None:
        return None
    return (
        await db.execute(
            select(PublicTrackerFotoLink)
            .where(PublicTrackerFotoLink.id == link_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


# ── Grenzen ────────────────────────────────────────────────────────────────


async def annahme(
    db: AsyncSession, link: PublicTrackerFotoLink, seite: PublicTracker, jetzt: datetime
) -> str | None:
    """Ob der Link gerade überhaupt etwas annimmt: None, sonst ein Schlüssel aus
    ``GRUENDE``. Was am Gerät oder an der Menge hängt, sagt erst ``annehmen``."""
    if not aktionsseite.ist_aktiv(seite, jetzt):
        return "nicht_aktiv"
    status = await db.scalar(select(Convoy.status).where(Convoy.id == link.convoy_id))
    return "planung" if status == "planning" else None


async def ist_gesperrt(db: AsyncSession, link: PublicTrackerFotoLink, geraet: str) -> bool:
    """Vorprüfung, bevor jemand den Körper liest; verlässlich ist ``annehmen``."""
    return bool(await db.scalar(
        select(PublicTrackerFotoGeraet.gesperrt_at.is_not(None)).where(
            PublicTrackerFotoGeraet.link_id == link.id,
            PublicTrackerFotoGeraet.kennung_hash == hash_von(geraet),
        )
    ))


async def _heute_von_bekannten(
    db: AsyncSession, link: PublicTrackerFotoLink, art: Literal["bild", "video"], jetzt: datetime
) -> int:
    """Bilder oder Videos bekannter Geräte dieses Konvois in den letzten 24 Stunden,
    über alle Links. Ohne Gerät (Link aufgeräumt) gilt ein Beitrag als unbekannt."""
    # Das Standbild eines Videos ist kein Foto.
    was = PublicTrackerPhoto if art == "bild" else PublicTrackerVideo
    nur = [~PublicTrackerPost.video.has()] if art == "bild" else []
    return (
        await db.execute(
            select(func.count())
            .select_from(was)
            .join(PublicTrackerPost, PublicTrackerPost.id == was.post_id)
            .join(
                PublicTrackerFotoGeraet,
                PublicTrackerFotoGeraet.id == PublicTrackerPost.foto_geraet_id,
            )
            .where(
                PublicTrackerPost.tracker_id == link.tracker_id,
                PublicTrackerPost.convoy_id == link.convoy_id,
                PublicTrackerPost.quelle == QUELLE,
                PublicTrackerPost.created_at > jetzt - timedelta(days=1),
                PublicTrackerFotoGeraet.freigegeben_at.is_not(None),
                *nur,
            )
        )
    ).scalar_one()


async def _wartende_neue(db: AsyncSession, *bedingung) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(PublicTrackerPost)
            .join(
                PublicTrackerFotoGeraet,
                PublicTrackerFotoGeraet.id == PublicTrackerPost.foto_geraet_id,
            )
            .where(
                PublicTrackerPost.status == "wartet",
                PublicTrackerFotoGeraet.freigegeben_at.is_(None),
                *bedingung,
            )
        )
    ).scalar_one()


async def volle_konvois(
    db: AsyncSession, tracker_id: uuid.UUID, jetzt: datetime
) -> set[uuid.UUID]:
    """Konvois mit einem gültigen Link, der von neuen Geräten nichts mehr annimmt."""
    return set((
        await db.execute(
            select(PublicTrackerFotoLink.convoy_id)
            .join(PublicTrackerPost, PublicTrackerPost.foto_link_id == PublicTrackerFotoLink.id)
            .join(
                PublicTrackerFotoGeraet,
                PublicTrackerFotoGeraet.id == PublicTrackerPost.foto_geraet_id,
            )
            .where(
                PublicTrackerFotoLink.tracker_id == tracker_id,
                PublicTrackerFotoLink.revoked_at.is_(None),
                PublicTrackerFotoLink.expires_at > jetzt,
                PublicTrackerPost.status == "wartet",
                PublicTrackerFotoGeraet.freigegeben_at.is_(None),
            )
            .group_by(PublicTrackerFotoLink.id)
            .having(func.count() >= WARTEND_NEUE_JE_LINK)
        )
    ).scalars())


async def grenzen(
    db: AsyncSession,
    link: PublicTrackerFotoLink,
    seite: PublicTracker,
    kennung: str,
    anzahl: int,
    jetzt: datetime,
    art: Literal["bild", "video"] = "bild",
) -> PublicTrackerFotoGeraet | None:
    """Wirft ``Abgelehnt`` oder gibt das Gerät zurück; None heißt noch keins.
    Verlässlich nur unter ``_sperren``, davor eine billige Vorprüfung."""
    grund = await annahme(db, link, seite, jetzt)
    if grund is not None:
        raise Abgelehnt(grund)
    geraet = (
        await db.execute(
            select(PublicTrackerFotoGeraet)
            .where(
                PublicTrackerFotoGeraet.link_id == link.id,
                PublicTrackerFotoGeraet.kennung_hash == kennung,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if geraet is not None and geraet.gesperrt_at is not None:
        raise Abgelehnt("geraet_gesperrt")
    # Bekannte Geräte messen sich nur an ihresgleichen: Sonst sperrte jemand mit
    # abfotografiertem QR-Code die Fahrer aus, auch mit lauter Abgelehntem.
    bekannt = geraet is not None and geraet.freigegeben_at is not None
    if bekannt:
        schon = await _heute_von_bekannten(db, link, art, jetzt)
    else:
        schon = await beitrag.heute(db, link.tracker_id, link.convoy_id, QUELLE, art, jetzt)
    if schon + anzahl > (beitrag.BILDER_JE_TAG if art == "bild" else beitrag.VIDEOS_JE_TAG):
        raise Abgelehnt("tagesgrenze" if art == "bild" else "tagesgrenze_video")
    if bekannt:
        return geraet
    if geraet is not None and (
        await _wartende_neue(db, PublicTrackerPost.foto_geraet_id == geraet.id)
        >= WARTEND_JE_NEUEM_GERAET
    ):
        raise Abgelehnt("geraet_neu")
    if await _wartende_neue(db, PublicTrackerPost.foto_link_id == link.id) >= WARTEND_NEUE_JE_LINK:
        raise Abgelehnt("link_voll")
    return geraet


# ── Annahme ────────────────────────────────────────────────────────────────


async def schon_da(db: AsyncSession, link_id: uuid.UUID, upload_id: uuid.UUID) -> int | None:
    """Zahl der Bilder, wenn diese Sendung schon angekommen ist."""
    post_id = await db.scalar(
        select(PublicTrackerPost.id).where(
            PublicTrackerPost.foto_link_id == link_id, PublicTrackerPost.upload_id == upload_id
        )
    )
    if post_id is None:
        return None
    return await db.scalar(
        select(func.count())
        .select_from(PublicTrackerPhoto)
        .where(PublicTrackerPhoto.post_id == post_id)
    )


async def _bilder_verarbeiten(bilder: list[bytes]) -> list[aktionsseite_bild.Bild]:
    """Der Reihe nach, damit eine große Sendung die anderen nicht aufhält."""
    schleife = asyncio.get_running_loop()
    fertig = []
    for n, roh in enumerate(bilder, 1):
        try:
            fertig.append(
                await schleife.run_in_executor(_BILDER, aktionsseite_bild.verarbeiten, roh)
            )
        except aktionsseite_bild.BildFehler as e:
            raise Abgelehnt("bild", f"Bild {n}: {e}") from e
        except Exception as e:
            # Pillow wirft bei präparierten Dateien allerlei. Als 500 wiederholte
            # der Browser dieselbe Datei endlos.
            logger.warning("Foto-Link: Bild nicht lesbar (%s)", type(e).__name__)
            raise Abgelehnt("bild", f"Bild {n}: Bild lässt sich nicht lesen") from e
    return fertig


def text_von(roh: str | None) -> str | None:
    # NUL nimmt PostgreSQL nicht an. Gekürzt wird auch der Rohtext: Anders als
    # bei WhatsApp begrenzt ihn vorher niemand.
    return beitrag.kuerzen(roh.replace("\x00", "")) if roh else None


def _alter(alter_s: float | None) -> float | None:
    return alter_s if alter_s is not None and math.isfinite(alter_s) else None


def _koordinate(gps: tuple[float, float] | None) -> tuple[float, float] | None:
    # Vergleiche mit NaN sind falsch, das fällt hier mit heraus.
    if gps is None or not (abs(gps[0]) <= 90 and abs(gps[1]) <= 180):
        return None
    return gps


async def _andere_konvois(db: AsyncSession, link: PublicTrackerFotoLink) -> list[PublicTrackerConvoy]:
    """Die übrigen Konvois der Seite, etwa die Gruppen eines geteilten."""
    return list(await db.scalars(
        select(PublicTrackerConvoy)
        .where(PublicTrackerConvoy.tracker_id == link.tracker_id, PublicTrackerConvoy.convoy_id != link.convoy_id)
        .order_by(PublicTrackerConvoy.position)
    ))


async def ort(
    db: AsyncSession,
    link: PublicTrackerFotoLink,
    alter_s: float | None,
    gps: tuple[float, float] | None,
    jetzt: datetime,
    *,
    zeit_von_hand: bool = False,
    ort_von_hand: bool = False,
) -> tuple[datetime, str, uuid.UUID | None]:
    """Platz auf der Strecke, woher er kommt und der andere Konvoi, wenn das GPS auf
    dessen Weg liegt; wirft ``Abgelehnt`` bei einer
    unmöglichen Uhrzeit."""
    alter_s, gps = _alter(alter_s), _koordinate(gps)
    if alter_s is None and gps is None:
        return jetzt, "eingang", None
    # Der Verlauf **eines** Fahrzeugs, desselben, das die Karte zeigt: Gemischte
    # Punkte sprängen zwischen Spitze und Schluss hin und her.
    zeilen = await aktionsseite.verlauf_des_vertreters(db, link.convoy_id, jetzt)
    aktiv_seit = await db.scalar(select(Convoy.aktiv_seit).where(Convoy.id == link.convoy_id))
    andere = [
        (tc.convoy_id, await aktionsseite.verlauf_des_vertreters(db, tc.convoy_id, jetzt))
        for tc in (await _andere_konvois(db, link) if gps is not None else [])
    ]

    def rechnen():
        def bestimmen(punkte):
            return ort_bestimmen(punkte, jetzt, alter_s=alter_s, gps=gps, aktiv_seit=aktiv_seit)

        eigener = [aktionsseite.Punkt(*z) for z in zeilen]
        ergebnis = bestimmen(eigener)
        if andere:
            wege = [[aktionsseite.Punkt(*z) for z in w] for _, w in andere]
            i = anderer_weg(eigener, wege, gps, von_hand=ort_von_hand)
            if i is not None and (dort := bestimmen(wege[i]))[1] == "gps":
                return *dort, andere[i][0]
        return *ergebnis, None

    try:
        # Zwei Wochen Verlauf sind bis zu 20 000 Punkte; in der Event-Loop
        # stünde derweil das Live-Tracking.
        taken_at, quelle, gezeigt_bei = await asyncio.to_thread(rechnen)
    except FotoZeitFehler as e:
        raise Abgelehnt("zeit", str(e)) from e
    # Von Hand heißt nur, was den Platz auch bestimmt hat: Die gesetzte Uhrzeit
    # neben dem GPS des Fotos wählt bloß zwischen Vorbeifahrten.
    if (quelle == "gps" and ort_von_hand) or (quelle == "aufnahme" and zeit_von_hand):
        quelle = "hand"
    return taken_at, quelle, gezeigt_bei


async def strecke(
    db: AsyncSession, link: PublicTrackerFotoLink, alter_s: float | None, jetzt: datetime
) -> tuple[
    list[tuple[float, float]], tuple[float, float] | None,
    list[tuple[PublicTrackerConvoy, list[tuple[float, float]]]],
]:
    """Die **echte** Strecke bis jetzt, ohne Verzögerung und ohne Schutz für Halte
    (Entscheidung des Auftraggebers, Spec 2026-12-27): Fotos entstehen, bevor die
    öffentliche Strecke dort ankommt. Der Foto-Link zeigt damit, wo der Konvoi ist.
    Dazu die Wege der übrigen Konvois der Seite, die schon unterwegs sind.

    Dasselbe Fahrzeug wie in ``ort``, sonst läge die Stelle neben der Linie."""
    zeilen = await aktionsseite.verlauf_des_vertreters(db, link.convoy_id, jetzt)
    andere = [
        (tc, await aktionsseite.verlauf_des_vertreters(db, tc.convoy_id, jetzt))
        for tc in await _andere_konvois(db, link)
    ]

    def rechnen():
        def weg(zeilen):
            # Ohne Uhrzeit gilt der Moment des Abschickens, also ungefähr jetzt.
            return weg_und_stelle([aktionsseite.Punkt(*z) for z in zeilen], jetzt, alter_s or 0)

        return *weg(zeilen), [(tc, weg(z)[0]) for tc, z in andere if z]

    return await asyncio.to_thread(rechnen)


async def annehmen(
    db: AsyncSession,
    link: PublicTrackerFotoLink,
    seite: PublicTracker,
    *,
    geraet: str,
    upload_id: uuid.UUID,
    bilder: list[bytes],
    text: str | None,
    name: str | None,
    alter_s: float | None,
    gps: tuple[float, float] | None,
    jetzt: datetime,
    zeit_von_hand: bool = False,
    ort_von_hand: bool = False,
    ohne_telegram: bool = True,
) -> int:
    """Eine Sendung wird ein wartender Beitrag, ganz oder gar nicht. Gibt die
    Zahl seiner Bilder zurück, auch bei einer Wiederholung; wirft ``Abgelehnt``.
    Committet selbst.

    ``jetzt`` ist die Uhr des Servers, genommen **nachdem** der Körper der
    Anfrage ganz gelesen ist. Daraus wird ``created_at``, und daran hängt, dass
    kein Foto zu früh erscheint: Wer seine Anfrage vor dem Halt öffnet und das
    Bild erst Stunden später nachschiebt, käme mit der Zeit vom Anfang daran
    vorbei. Eine Wiederholung ändert ``created_at`` nicht.

    ``zeit_von_hand`` und ``ort_von_hand``: Der Fahrer hat ``alter_s`` bzw.
    ``gps`` selbst gesetzt. Es gelten dieselben Regeln, nur die Presse liest es
    anders. Ob ein Ort an der Strecke liegt, darf keine Antwort verraten — sonst
    fragte jeder mit dem Link ab, wo der Konvoi fährt.

    ``ohne_telegram``: Der Fahrer hat vor dem Absenden nicht gelesen, dass die
    Prüfung über Telegram läuft. Dann geht der Beitrag nie als Karte dorthin."""
    # Vor jeder Grenze: Was ankam, bleibt angekommen, auch wenn das Gerät
    # inzwischen am Kontingent oder die Seite zu ist.
    schon = await schon_da(db, link.id, upload_id)
    if schon is not None:
        return schon
    if not 1 <= len(bilder) <= BILDER_JE_BEITRAG:
        raise Abgelehnt("bild", f"Bitte 1 bis {BILDER_JE_BEITRAG} Bilder auf einmal schicken.")
    kennung = hash_von(geraet)
    await grenzen(db, link, seite, kennung, len(bilder), jetzt)
    taken_at, ort_quelle, gezeigt_bei = await ort(
        db, link, alter_s, gps, jetzt,
        zeit_von_hand=zeit_von_hand, ort_von_hand=ort_von_hand,
    )
    # Verbindung zurückgeben: Die Bilder dauern Sekunden, und wer viele zugleich
    # schickt, hielte sonst den ganzen Pool.
    await db.commit()
    fertig = await _bilder_verarbeiten(bilder)

    try:
        return await anlegen_unter_sperre(
            db, link, seite, kennung, upload_id, fertig, jetzt,
            taken_at=taken_at, ort_quelle=ort_quelle, gezeigt_bei=gezeigt_bei, text_=text_von(text), name=name,
            ohne_telegram=ohne_telegram,
        )
    except Abgelehnt:
        # Gibt die Sperre frei. Geschrieben ist nichts; ein Rollback machte Link
        # und Seite des Aufrufers unbrauchbar (abgelaufene Attribute).
        await db.commit()
        raise


async def anlegen_unter_sperre(
    db: AsyncSession,
    link: PublicTrackerFotoLink,
    seite: PublicTracker,
    kennung: str,
    upload_id: uuid.UUID,
    bilder: list[aktionsseite_bild.Bild],
    jetzt: datetime,
    *,
    taken_at: datetime,
    ort_quelle: str,
    gezeigt_bei: uuid.UUID | None,
    text_: str | None,
    name: str | None,
    ohne_telegram: bool,
    video: aktionsseite_video.Video | None = None,
) -> int:
    """Prüft unter der Sperre alles noch einmal: Seit der Vorprüfung sind
    Sekunden vergangen, und andere senden gleichzeitig. Mit ``video`` ist
    ``bilder`` leer: Das Standbild ist dann das einzige Bild."""
    link_id = link.id
    gesperrt = await _sperren(db, link.tracker_id, link.convoy_id, link_id)
    if gesperrt is None:
        raise Abgelehnt("link_ungueltig")
    schon = await schon_da(db, link_id, upload_id)
    if schon is not None:
        await db.commit()
        return schon
    if not _offen(gesperrt, jetzt):
        raise Abgelehnt("link_ungueltig")
    await db.refresh(seite, ["enabled", "valid_until", "show_sender"])
    geraet = await grenzen(
        db, gesperrt, seite, kennung, len(bilder) or 1, jetzt, "bild" if video is None else "video"
    )
    try:
        async with db.begin_nested():
            if geraet is None:
                # Erst hier, mit dem ersten angenommenen Beitrag: Sonst füllte
                # jemand die Tabelle mit abgelehnten Sendungen.
                geraet = PublicTrackerFotoGeraet(link_id=link_id, kennung_hash=kennung)
            post = beitrag.neuer_beitrag(
                tracker_id=gesperrt.tracker_id, convoy_id=gesperrt.convoy_id, quelle=QUELLE,
                taken_at=taken_at, text_=text_,
                # Der Name ist freiwillig; ohne ihn kein „unbekannt“ auf der Karte.
                sender_name=beitrag.absender(seite, name) if name and name.strip() else None,
                foto_link_id=link_id, foto_geraet=geraet, upload_id=upload_id,
                ort_quelle=ort_quelle, created_at=jetzt, ohne_telegram=ohne_telegram,
            )
            # Seit ``ort`` kann er von der Seite gefallen sein; nach dem Zusammenführen
            # steht der Beitrag womöglich ohnehin dort.
            if (
                gezeigt_bei is not None
                and await db.get(PublicTrackerConvoy, (gesperrt.tracker_id, gezeigt_bei)) is not None
                and aktionsseite.eintrag_des_beitrags(
                    post, await aktionsseite.rueckkehrer(db, gesperrt.tracker_id)
                ) != gezeigt_bei
            ):
                post.gezeigt_bei = gezeigt_bei
            db.add(post)
            for bild in bilder:
                await beitrag.bild_anhaengen(db, post, bild)
            if video is not None:
                await beitrag.video_anhaengen(db, post, video)
    except IntegrityError:
        # Unter der Sperre dürfte das nicht vorkommen; der eindeutige Index ist
        # das Netz darunter.
        schon = await schon_da(db, link_id, upload_id)
        if schon is None:
            raise
        await db.commit()
        return schon
    await db.commit()
    return len(bilder) or 1


# ── Gerät sperren, Link ersetzen ───────────────────────────────────────────


async def _wartende_ablehnen(
    db: AsyncSession, seite: PublicTracker, wer: Pruefer, jetzt: datetime, stmt
) -> list[tuple[uuid.UUID, str, dict]]:
    """Lehnt ab, was ``stmt`` (Beitrags-IDs) findet und noch wartet; gibt die
    Audit-Ereignisse zurück. Gesperrt, damit eine Freigabe im selben Moment
    nicht überschrieben wird."""
    ids = (
        await db.execute(
            stmt.where(PublicTrackerPost.status == "wartet").with_for_update(of=PublicTrackerPost)
        )
    ).scalars().all()
    if not ids:
        return []
    posts = (
        await db.execute(select(PublicTrackerPost).where(PublicTrackerPost.id.in_(ids)))
    ).scalars().all()
    return [
        (p.id, aktion, detail)
        for p in posts
        for aktion, detail in freigabe.aendern(
            p, seite, aktion="ablehnen", text_public=freigabe.LEER, not_before=freigabe.LEER,
            wer=wer, jetzt=jetzt,
        )
    ]


async def geraet_sperren(
    db: AsyncSession, post: PublicTrackerPost, seite: PublicTracker, wer: Pruefer, jetzt: datetime
) -> tuple[bool, list[tuple[uuid.UUID, str, dict]]]:
    """Nimmt vom Gerät dieses Beitrags nichts mehr an und lehnt ab, was von ihm
    wartet; Freigegebenes bleibt. Dass der Beitrag zu ``seite`` gehört, prüft der
    Aufrufer. Committet nicht; zurück kommen, ob erst dieser Aufruf gesperrt hat,
    und die Audit-Ereignisse je abgelehntem Beitrag."""
    if post.foto_link_id is None or post.foto_geraet_id is None:
        raise Abgelehnt("kein_geraet")
    # Dieselbe Sperre wie beim Annehmen: Ein Upload im selben Moment ist danach
    # entweder schon da und wird mit abgelehnt, oder er sieht die Sperre.
    link = await _sperren(db, post.tracker_id, post.convoy_id, post.foto_link_id)
    geraet = None if link is None else (
        await db.execute(
            select(PublicTrackerFotoGeraet)
            .where(PublicTrackerFotoGeraet.id == post.foto_geraet_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if geraet is None:
        raise Abgelehnt("kein_geraet")
    neu = geraet.gesperrt_at is None
    if neu:
        geraet.gesperrt_at = jetzt
    return neu, await _wartende_ablehnen(
        db, seite, wer, jetzt,
        select(PublicTrackerPost.id).where(PublicTrackerPost.foto_geraet_id == geraet.id),
    )


async def geraet_entsperren(db: AsyncSession, post: PublicTrackerPost) -> bool:
    """Nimmt vom Gerät wieder an; Abgelehntes bleibt abgelehnt. Committet nicht;
    zurück kommt, ob es überhaupt gesperrt war."""
    geraet = (
        await db.execute(
            select(PublicTrackerFotoGeraet)
            .where(PublicTrackerFotoGeraet.id == post.foto_geraet_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if geraet is None:
        raise Abgelehnt("kein_geraet")
    war_gesperrt = geraet.gesperrt_at is not None
    geraet.gesperrt_at = None
    return war_gesperrt


async def ersetzen(
    db: AsyncSession,
    link: PublicTrackerFotoLink,
    seite: PublicTracker,
    *,
    wartende_ablehnen: bool,
    wer: Pruefer,
    jetzt: datetime,
) -> tuple[PublicTrackerFotoLink, str, list[tuple[uuid.UUID, str, dict]]]:
    """Sperrt den Link und legt einen neuen für denselben Konvoi an, auf Wunsch
    ohne das Wartende neuer Geräte. Zurück kommen der neue Link, sein Token und
    die Audit-Ereignisse je abgelehntem Beitrag.

    Dass der Link zu ``seite`` gehört und die Seite zur Organisation des
    Handelnden, prüft der Aufrufer. Committet nicht."""
    if seite.valid_until is not None and seite.valid_until <= jetzt:
        # Vor jeder Änderung: Der alte Link bleibt, wie er war.
        raise Abgelehnt("abgelaufen")
    gesperrt = await _sperren(db, link.tracker_id, link.convoy_id, link.id)
    if gesperrt is None:
        raise Abgelehnt("link_ungueltig")
    # Erst unter der Sperre verlässlich: Ein Doppelklick legte sonst einen
    # zweiten gültigen Link an, den niemand zu sehen bekommt.
    if gesperrt.revoked_at is not None:
        raise Abgelehnt("schon_gesperrt")
    gesperrt.revoked_at = jetzt
    ereignisse = []
    if wartende_ablehnen:
        ereignisse = await _wartende_ablehnen(
            db, seite, wer, jetzt,
            select(PublicTrackerPost.id)
            .join(
                PublicTrackerFotoGeraet,
                PublicTrackerFotoGeraet.id == PublicTrackerPost.foto_geraet_id,
            )
            .where(
                PublicTrackerPost.foto_link_id == gesperrt.id,
                PublicTrackerFotoGeraet.freigegeben_at.is_(None),
            ),
        )
    neu, token = await anlegen(
        db, seite, gesperrt.convoy_id, name=gesperrt.name, von=wer.user_id, jetzt=jetzt
    )
    return neu, token, ereignisse
