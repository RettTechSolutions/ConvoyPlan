"""Abgeschlossene Meldungen nach Ablauf der Frist löschen, samt Bildschirmfoto.

Läuft im Backend und nicht im `retention`-Container: Der hat das Volume mit den
Bildern nicht, und eine Meldung zu löschen, deren Bild liegen bleibt, hielte
ausgerechnet das Heikelste zurück.

Gezählt wird ab der letzten Bearbeitung (`handled_at`). Offene Meldungen gehen
nie von selbst — sie sind Arbeit, die noch jemand tun muss.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal
from app.models.feedback import STATUSES_ABGESCHLOSSEN, FeedbackReport
from app.services import audit
from app.services import feedback as feedback_svc

logger = logging.getLogger(__name__)

INTERVALL_SEKUNDEN = 3600


async def abgelaufene_loeschen(db: AsyncSession) -> int:
    """Fällige Meldungen löschen und ihre Zahl zurückgeben.

    Auswahl und Löschen sind eine Anweisung: Eine Meldung, die im selben
    Augenblick wieder geöffnet wird, bleibt stehen, und ein zweites Backend
    löscht nichts doppelt."""
    tage = settings.retention_feedback_days
    if not settings.retention_enabled or tage <= 0:
        return 0
    grenze = datetime.now(timezone.utc) - timedelta(days=tage)
    ergebnis = await db.execute(
        delete(FeedbackReport)
        .where(
            FeedbackReport.status.in_(STATUSES_ABGESCHLOSSEN),
            func.coalesce(FeedbackReport.handled_at, FeedbackReport.updated_at) < grenze,
        )
        .returning(FeedbackReport.screenshot_name)
        .execution_options(synchronize_session=False)
    )
    bilder = list(ergebnis.scalars().all())
    await db.commit()
    if not bilder:
        return 0
    # Erst nach dem Commit, wie beim Löschen von Hand (api/routes/feedback.py).
    for name in bilder:
        await asyncio.to_thread(feedback_svc.delete_screenshot, name)
    # Nur die Zahl: Titel im Audit-Log überlebten die Meldung um ein Jahr.
    await audit.record(db, "retention.purge", detail={"feedback": len(bilder)})
    logger.info("Meldungen: %d nach %d Tagen gelöscht", len(bilder), tage)
    return len(bilder)


async def aufbewahrung_loop() -> None:
    """Hintergrundschleife aus dem App-Lifespan. Schläft zuerst."""
    while True:
        await asyncio.sleep(INTERVALL_SEKUNDEN)
        try:
            async with AsyncSessionLocal() as db:
                await abgelaufene_loeschen(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Löschen alter Meldungen fehlgeschlagen — nächster Versuch in %ss", INTERVALL_SEKUNDEN)
