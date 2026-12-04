"""Den Melder per Mail über den Stand seiner Meldung informieren.

Wer etwas meldet, soll erfahren, was daraus wird. Gemailt wird nur vom
Hosting-Server: Bei ihm kommen auch die weitergeleiteten Meldungen der selbst
gehosteten Instanzen an, samt Adresse des Melders. Selbst gehostet sendet
nichts — dort sichtet niemand für den Hersteller.

**Vormerken statt sofort senden.** Eine Änderung im Portal setzt nur
``benachrichtigung_faellig_at`` (jetzt + ``WARTEZEIT``). Gesendet wird später
der dann aktuelle Stand, und nur, wenn er vom zuletzt gemailten abweicht. Wer
sich verklickt und zurückstellt, löst so eine Mail aus oder gar keine, nicht
drei.

**Was zählt** (``relevanter_stand``): ein Status aus ``MELDEN_BEI`` und die
Antwort an den Melder. ``neu`` und ``gesichtet`` sagen dem Melder nichts; die
interne Notiz und die Priorität gehen ihn nichts an und sind deshalb gar nicht
erst Teil des Stands.

**Fehler sind kein Ausfall.** Fehlt SMTP oder ist der Server weg, bleibt die
Mail vorgemerkt und wird erneut versucht, nach ``FRIST`` aufgegeben. Eine
gesperrte (Rückläufer) oder sicher unzustellbare Adresse wird nicht wiederholt.
"""

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.feedback import (
    STATUS_ABGELEHNT,
    STATUS_DUPLIKAT,
    STATUS_ERLEDIGT,
    STATUS_GEPLANT,
    STATUS_IN_ARBEIT,
    FeedbackReport,
)
from app.services import betriebsart

logger = logging.getLogger(__name__)

MELDEN_BEI = (STATUS_GEPLANT, STATUS_IN_ARBEIT, STATUS_ERLEDIGT, STATUS_ABGELEHNT, STATUS_DUPLIKAT)
WARTEZEIT = timedelta(minutes=5)
FRIST = timedelta(days=7)
INTERVALL_SEKUNDEN = 60
STAPEL = 20

UNZUSTELLBAR = "unzustellbar"
GESPERRT = "gesperrt"
AUFGEGEBEN = "aufgegeben"


def _antwort(antwort: str | None) -> str:
    return (antwort or "").strip()


def relevanter_stand(status: str, antwort: str | None) -> str | None:
    """Was der Melder wissen soll, als Vergleichswert — ``None``: nichts."""
    teil_status = status if status in MELDEN_BEI else "-"
    text = _antwort(antwort)
    teil_antwort = hashlib.sha256(text.encode()).hexdigest()[:16] if text else "-"
    if teil_status == "-" and teil_antwort == "-":
        return None
    return f"{teil_status}:{teil_antwort}"


def _darf(bericht: FeedbackReport) -> bool:
    return betriebsart.ist_hosting() and bericht.benachrichtigen is not False and bool(bericht.reporter_email)


def vormerken(bericht: FeedbackReport, jetzt: datetime) -> None:
    """Nach einer Änderung im Portal: Mail vormerken oder eine Vormerkung aufheben."""
    stand = relevanter_stand(bericht.status, bericht.antwort)
    if _darf(bericht) and stand is not None and stand != bericht.benachrichtigt_stand:
        bericht.benachrichtigung_faellig_at = jetzt + WARTEZEIT
        bericht.benachrichtigung_fehler = None
    else:
        bericht.benachrichtigung_faellig_at = None


def zustand(bericht: FeedbackReport) -> str:
    """Für das Portal: was mit der Benachrichtigung ist."""
    if not betriebsart.ist_hosting():
        return "aus"
    if bericht.benachrichtigen is False:
        return "abbestellt"
    if not bericht.reporter_email:
        return "keine_adresse"
    if bericht.benachrichtigung_faellig_at is not None:
        return "vorgemerkt"
    if bericht.benachrichtigung_fehler:
        return bericht.benachrichtigung_fehler
    if bericht.benachrichtigt_at is not None:
        return "gesendet"
    return "keine"


async def _senden(db: AsyncSession, bericht: FeedbackReport, jetzt: datetime) -> bool:
    """Eine fällige Meldung abarbeiten. ``True``: Mail ist hinaus."""
    # Aufruf über das Modul, damit Tests den Versand stellen können.
    from app.services import email as email_svc
    from app.services import email_plausibel

    stand = relevanter_stand(bericht.status, bericht.antwort)
    if not _darf(bericht) or stand is None or stand == bericht.benachrichtigt_stand:
        # Inzwischen zurückgestellt, abbestellt oder schon so gemailt.
        bericht.benachrichtigung_faellig_at = None
        return False

    befund = await email_plausibel.zustellbar(bericht.reporter_email)
    if not befund.ok:
        bericht.benachrichtigung_fehler = UNZUSTELLBAR
        bericht.benachrichtigung_faellig_at = None
        return False

    try:
        await email_svc.send_feedback_status_email(
            db,
            bericht.reporter_email,
            bericht.reporter_name,
            bericht.title,
            str(bericht.id)[:8],
            bericht.status if bericht.status in MELDEN_BEI else None,
            _antwort(bericht.antwort) or None,
            bericht.created_at,
        )
    except email_svc.AdresseGesperrt:
        bericht.benachrichtigung_fehler = GESPERRT
        bericht.benachrichtigung_faellig_at = None
        return False
    except Exception as exc:
        if jetzt - bericht.benachrichtigung_faellig_at > FRIST:
            bericht.benachrichtigung_fehler = AUFGEGEBEN
            bericht.benachrichtigung_faellig_at = None
            logger.warning("Benachrichtigung zu Meldung %s nach %s aufgegeben (%s)", bericht.id, FRIST, exc)
        else:
            logger.info("Benachrichtigung zu Meldung %s nicht verschickt (%s) — später erneut", bericht.id, exc)
        return False

    bericht.benachrichtigt_stand = stand
    bericht.benachrichtigt_at = jetzt
    bericht.benachrichtigung_fehler = None
    bericht.benachrichtigung_faellig_at = None
    return True


async def versenden_faellige(db: AsyncSession, *, jetzt: datetime | None = None) -> int:
    """Einen Stapel fälliger Benachrichtigungen verschicken. Gibt die Zahl der Mails zurück.

    ``SKIP LOCKED``: Laufen mehrere Backends, nimmt jedes andere Zeilen, und
    keine Mail geht doppelt hinaus.
    """
    if not betriebsart.ist_hosting():
        return 0
    jetzt = jetzt or datetime.now(timezone.utc)
    berichte = (
        (
            await db.execute(
                select(FeedbackReport)
                .where(FeedbackReport.benachrichtigung_faellig_at <= jetzt)
                .order_by(FeedbackReport.benachrichtigung_faellig_at)
                .limit(STAPEL)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    gesendet = 0
    for bericht in berichte:
        if await _senden(db, bericht, jetzt):
            gesendet += 1
    await db.commit()
    return gesendet


async def benachrichtigung_loop() -> None:
    """Hintergrundschleife aus dem App-Lifespan. Schläft zuerst."""
    while True:
        await asyncio.sleep(INTERVALL_SEKUNDEN)
        if not betriebsart.ist_hosting():
            continue
        try:
            async with AsyncSessionLocal() as db:
                await versenden_faellige(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Benachrichtigung der Melder fehlgeschlagen — nächster Versuch in %ss", INTERVALL_SEKUNDEN)
