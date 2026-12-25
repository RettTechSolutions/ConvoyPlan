"""Konvois zur Startzeit von selbst aktivieren — nur mit Schalter (``auto_aktivieren``).

Am Aktivieren hängen Tracker, Fahrtaufzeichnung und Aktionsseite, deshalb ist der
Schalter aus, bis ihn jemand für diesen Konvoi setzt. Drei Regeln:

- **Er gilt für eine Abfahrt.** Sobald der Konvoi die Planung verlässt, geht er
  aus, egal wer aktiviert hat. Bliebe er an, machte „Zurück in Planung“ den Konvoi
  in der nächsten Runde wieder aktiv.
- **Höchstens ``NACHHOLEN`` zu spät.** Ein Neustart des Backends um die Startzeit
  wird nachgeholt; nach einem längeren Ausfall aktiviert niemand mehr still einen
  Konvoi von gestern, dann bleibt die Erinnerung in der Oberfläche.
- **Dieselben Sperren wie von Hand**: ohne Lizenz und bei abgelaufenem Plan der
  Organisation wird nicht geschrieben.

``convoys.start_time`` ist Ortszeit ohne Zone, verglichen wird mit deutscher Zeit.
Mehrere Knoten brauchen keine Sperre: Das ``UPDATE`` prüft seine Bedingung beim
Schreiben noch einmal, der zweite Knoten findet nichts mehr.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from app.database import AsyncSessionLocal
from app.middleware.license_guard import is_licensed
from app.models.convoy import Convoy
from app.services import audit, fahrtaufzeichnung, org_plan

logger = logging.getLogger(__name__)

ORTSZEIT = ZoneInfo("Europe/Berlin")
TAKT_S = 15
NACHHOLEN = timedelta(hours=1)


def ortszeit_jetzt() -> datetime:
    return datetime.now(ORTSZEIT).replace(tzinfo=None)


def ablehnung(status: str, start_time: datetime | None, jetzt: datetime) -> str | None:
    """Warum sich der Schalter gerade nicht einschalten lässt — ``None``: er lässt sich."""
    if status != "planning":
        return "Automatisch aktivieren lässt sich nur ein Konvoi in Planung."
    if start_time is None:
        return "Zum automatischen Aktivieren braucht der Konvoi eine Startzeit."
    if start_time.replace(tzinfo=None) <= jetzt:
        return "Die Startzeit liegt in der Vergangenheit. Bitte den Konvoi von Hand aktivieren."
    return None


def _faellig(jetzt: datetime):
    return (
        Convoy.auto_aktivieren.is_(True),
        Convoy.status == "planning",
        Convoy.start_time <= jetzt,
        Convoy.start_time > jetzt - NACHHOLEN,
    )


async def durchlauf(jetzt: datetime | None = None) -> int:
    """Ein Durchgang; *jetzt* in Ortszeit. Zahl der aktivierten Konvois."""
    jetzt = jetzt or ortszeit_jetzt()
    anzahl = 0
    async with AsyncSessionLocal() as db:
        faellige = (await db.execute(
            select(Convoy.id, Convoy.organization_id, Convoy.name).where(*_faellig(jetzt))
        )).all()
        if not faellige or not await is_licensed():
            return 0
        for convoy_id, org_id, name in faellige:
            try:
                if org_id is not None and await org_plan.ist_gesperrt(db, org_id):
                    continue
                getroffen = await db.scalar(
                    update(Convoy)
                    .where(Convoy.id == convoy_id, *_faellig(jetzt))
                    .values(status="active", auto_aktivieren=False, aktiv_seit=datetime.now(timezone.utc))
                    .returning(Convoy.id)
                )
                await db.commit()
            except Exception:  # noqa: BLE001 - ein Konvoi hält die anderen nicht auf
                await db.rollback()
                logger.warning("Konvoi %s nicht automatisch aktiviert", convoy_id, exc_info=True)
                continue
            if getroffen is None:
                continue
            anzahl += 1
            fahrtaufzeichnung.vergessen()
            await audit.record(
                db, audit.CONVOY_AUTO_AKTIVIERT, org_id=org_id, target_type="convoy",
                target_id=convoy_id, detail={"name": name},
            )
    return anzahl


async def auto_aktivierung_loop() -> None:
    while True:
        try:
            await durchlauf()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - die Schleife überlebt jeden Fehler
            logger.warning("Automatisches Aktivieren fehlgeschlagen", exc_info=True)
        await asyncio.sleep(TAKT_S)
