"""Foto-Link: Videos, in Stücken hochgeladen.

Ein Handyvideo ist groß und das Netz unterwegs schlecht. Der Browser schickt es
deshalb in Stücken; nach einem Funkloch geht es dort weiter, wo der Server
stehen geblieben ist. **Der Stand ist die Länge der Datei**, sonst nichts: Er
übersteht einen Neustart, und ein Stück an der falschen Stelle wird nicht
geschrieben, sondern mit dem richtigen Stand beantwortet.

Umgewandelt wird im Hintergrund, denn das dauert Minuten, und so lange hält kein
Proxy eine Anfrage offen. Der Browser fragt nach, bis der Beitrag da ist. Die
Aufträge stehen nur im Speicher: Nach einem Neustart beginnt die nächste
Nachfrage von vorn, die Datei liegt ja noch da. Gegen zwei Beiträge aus einer
Sendung hilft wie bei Fotos deren Kennung.

Die Originale tragen Ort und Gerät. Sie liegen im Cache-Volume und nicht unter
``/uploads``, denn das geht ins Backup; dort scheiterte es außerdem an Dateien,
die sich beim Packen ändern. Gelöscht werden sie nach dem Umwandeln, spätestens
nach einem Tag (``aktionsseite_video.eingang_aufraeumen``).

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md, „Zweite Stufe“.
"""
import asyncio
import fcntl
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.public_tracker import PublicTracker, PublicTrackerFotoGeraet, PublicTrackerFotoLink
from app.services import aktionsseite_video as av
from app.services.aktionsseite_foto_link import (
    Abgelehnt,
    anlegen_unter_sperre,
    grenzen,
    hash_von,
    ort,
    schon_da,
    text_von,
)

logger = logging.getLogger(__name__)

MB = 1024 * 1024
MAX_STUECK = 4 * MB
# Angefangene Videos: je Gerät, und je Link für alle Geräte zusammen, von denen
# noch nichts freigegeben ist. Ist kein Platz, weicht das am längsten ruhende.
JE_GERAET = 2
NEUE_JE_LINK = 5
RUHE_GERAET_S = 60
RUHE_LINK_S = 15 * 60
# Für alle zusammen, und so viel bleibt auf der Platte immer frei: Dort liegt
# auch die Datenbank.
MAX_GESAMT = 4 * 1024 * MB
MIN_FREI = 2 * 1024 * MB

ZU_GROSS = f"Das Video ist zu groß, höchstens {av.MAX_DATEI // MB} MB. Kürze es oder nimm es kleiner auf."
_SPAETER = "Gerade werden viele Videos hochgeladen."


@dataclass(frozen=True)
class Sendung:
    """Ein Video auf dem Weg; Link und Gerät im Namen, damit niemand in das
    eines anderen schreibt."""

    link_id: uuid.UUID
    kennung: str
    upload_id: uuid.UUID

    @property
    def datei(self) -> Path:
        return av.eingang_dir() / f"{self.link_id.hex}-{self.kennung}-{self.upload_id.hex}.teil"


def sendung(link: PublicTrackerFotoLink, geraet: str, upload_id: uuid.UUID) -> Sendung:
    return Sendung(link.id, hash_von(geraet), upload_id)


def stand(s: Sendung) -> int:
    try:
        return s.datei.stat().st_size
    except FileNotFoundError:
        return 0


# ── Stücke ─────────────────────────────────────────────────────────────────


def _dateien(muster: str = "*.teil") -> list[tuple[Path, os.stat_result]]:
    gefunden = []
    for datei in av.eingang_dir().glob(muster):
        try:
            gefunden.append((datei, datei.stat()))
        except FileNotFoundError:
            continue
    return sorted(gefunden, key=lambda d: d[1].st_mtime)


def _weichen(dateien: list[tuple[Path, os.stat_result]], ruhe_s: float) -> None:
    """Löscht das am längsten ruhende Video; wirft, wenn alle noch laufen."""
    for datei, info in dateien:
        if time.time() - info.st_mtime >= ruhe_s and datei not in _in_arbeit():
            datei.unlink(missing_ok=True)
            return
    raise Abgelehnt("zu_viele", _SPAETER, 429)


async def beginnen(
    db: AsyncSession, link: PublicTrackerFotoLink, seite: PublicTracker, s: Sendung,
    groesse: int, jetzt: datetime,
) -> None:
    """Vor dem ersten Stück: Nähme der Server das Video am Ende nicht, soll es
    niemand erst minutenlang hochladen. Wirft ``Abgelehnt``."""
    if groesse > av.MAX_DATEI:
        raise Abgelehnt("zu_gross", ZU_GROSS, 413)
    geraet = await grenzen(db, link, seite, s.kennung, 1, jetzt, "video")
    # Sofort zurück ins Dateisystem: Zwischen Zählen und Anlegen wartet nichts.
    bekannte = set((await db.execute(
        select(PublicTrackerFotoGeraet.kennung_hash).where(
            PublicTrackerFotoGeraet.link_id == link.id,
            PublicTrackerFotoGeraet.freigegeben_at.is_not(None),
        )
    )).scalars())
    av.eingang_dir().mkdir(parents=True, exist_ok=True)
    eigene = _dateien(f"{s.link_id.hex}-{s.kennung}-*.teil")
    if len(eigene) >= JE_GERAET:
        _weichen(eigene, RUHE_GERAET_S)
    elif geraet is None or geraet.freigegeben_at is None:
        neue = [
            d for d in _dateien(f"{s.link_id.hex}-*.teil") if d[0].name.split("-")[1] not in bekannte
        ]
        if len(neue) >= NEUE_JE_LINK:
            _weichen(neue, RUHE_LINK_S)
    if shutil.disk_usage(av.eingang_dir()).free < MIN_FREI + groesse:
        logger.warning("Foto-Link: Video nicht angenommen, zu wenig Platz auf der Platte")
        raise Abgelehnt("zu_viele", _SPAETER, 429)
    if sum(info.st_size for _, info in _dateien()) + groesse > MAX_GESAMT:
        raise Abgelehnt("zu_viele", _SPAETER, 429)
    s.datei.touch()


def _anhaengen(datei: Path, stelle: int, stueck: bytes) -> int:
    try:
        # Kein Anlegen: Das tut nur ``beginnen``, und dort wird gezählt.
        f = open(datei, "r+b")
    except FileNotFoundError:
        return 0
    with f:
        # Der abgebrochene Versuch kann noch schreiben, wenn der nächste kommt.
        fcntl.flock(f, fcntl.LOCK_EX)
        da = f.seek(0, os.SEEK_END)
        if stelle != da or da + len(stueck) > av.MAX_DATEI:
            return da
        f.write(stueck)
        return da + len(stueck)


async def anhaengen(s: Sendung, stelle: int, stueck: bytes) -> int:
    """Hängt ein Stück an und gibt den Stand danach zurück. Passt ``stelle`` nicht
    zum Stand, bleibt alles, wie es ist. Wirft ``Abgelehnt`` bei voller Platte."""
    if shutil.disk_usage(av.eingang_dir()).free < MIN_FREI:
        raise Abgelehnt("zu_viele", _SPAETER, 429)
    return await asyncio.to_thread(_anhaengen, s.datei, stelle, stueck)


# ── Umwandeln ──────────────────────────────────────────────────────────────

_auftraege: dict[Sendung, asyncio.Task[None]] = {}
# Der Medien-Container kann ohnehin nur eins; so wartet das nächste hier statt
# mit offener Verbindung, und Telegram und WhatsApp kommen dazwischen.
_eins = asyncio.Semaphore(1)


def _in_arbeit() -> set[Path]:
    return {s.datei for s, t in _auftraege.items() if not t.done()}


def auftrag(s: Sendung) -> asyncio.Task[None] | None:
    return _auftraege.get(s)


def ergebnis(s: Sendung) -> None:
    """Nimmt einen fertigen Auftrag heraus und wirft, woran er gescheitert ist."""
    _auftraege.pop(s).result()


async def umwandeln_lassen(
    db: AsyncSession, link: PublicTrackerFotoLink, seite: PublicTracker, s: Sendung, *,
    text: str | None, name: str | None, alter_s: float | None, gps: tuple[float, float] | None,
    zeit_von_hand: bool, ort_von_hand: bool, ohne_telegram: bool, jetzt: datetime,
) -> None:
    """Startet den Auftrag für ein vollständiges Video; wirft ``Abgelehnt``, was
    schon vorher feststeht. Der Ort steht danach fest, die Koordinate ist weg."""
    await grenzen(db, link, seite, s.kennung, 1, jetzt, "video")
    taken_at, ort_quelle, gezeigt_bei = await ort(
        db, link, alter_s, gps, jetzt,
        zeit_von_hand=zeit_von_hand, ort_von_hand=ort_von_hand,
    )
    if s in _auftraege:  # Eine zweite Nachfrage war während des Wartens schneller.
        return
    task = asyncio.create_task(_ausfuehren(
        s, taken_at=taken_at, ort_quelle=ort_quelle, gezeigt_bei=gezeigt_bei, text_=text_von(text), name=name,
        ohne_telegram=ohne_telegram,
    ))
    _auftraege[s] = task
    # Kommt niemand mehr fragen, soll das Ergebnis nicht ewig liegen.
    task.add_done_callback(
        lambda t: asyncio.get_running_loop().call_later(3600, _vergessen, s, t)
    )


def _vergessen(s: Sendung, task: asyncio.Task[None]) -> None:
    if _auftraege.get(s) is task:
        del _auftraege[s]
    if not task.cancelled():
        task.exception()  # Sonst meldet asyncio, dass es niemand gelesen hat.


async def _ausfuehren(s: Sendung, **angaben) -> None:
    try:
        async with _eins:
            video = await av.umwandeln(s.datei)
        async with AsyncSessionLocal() as db:
            link = await db.get(PublicTrackerFotoLink, s.link_id)
            seite = link and await db.get(PublicTracker, link.tracker_id)
            if not link or not seite:
                raise Abgelehnt("link_ungueltig")
            # Eingang ist jetzt, nicht der Beginn des Umwandelns: Später ist die
            # sichere Seite, und der Hinweis an die Presse sieht den Beitrag dann.
            await anlegen_unter_sperre(
                db, link, seite, s.kennung, s.upload_id, [], datetime.now(timezone.utc),
                video=video, **angaben,
            )
    except av.VideoSpaeter as e:
        # Die Datei bleibt, der Browser versucht es wieder.
        raise Abgelehnt("spaeter", str(e), 503) from None
    except FileNotFoundError:
        # Weggeräumt; der nächste Stand ist null, der Browser fängt von vorn an.
        raise Abgelehnt("spaeter", _SPAETER, 503) from None
    except av.VideoFehler as e:
        s.datei.unlink(missing_ok=True)
        raise Abgelehnt("video", str(e)) from None
    except Abgelehnt:
        s.datei.unlink(missing_ok=True)
        raise
    except Exception:
        logger.exception("Foto-Link: Video nicht verarbeitet")
        raise Abgelehnt("spaeter", _SPAETER, 503) from None
    s.datei.unlink(missing_ok=True)


async def fertig(db: AsyncSession, s: Sendung) -> int | None:
    return await schon_da(db, s.link_id, s.upload_id)
