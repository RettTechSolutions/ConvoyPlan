"""Abgeschlossene Meldungen gehen samt Bild nach Ablauf der Frist.

Gegen die echte Datenbank: Entschieden wird in der Löschabfrage, und genau die
soll stimmen.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.feedback import STATUSES, STATUSES_ABGESCHLOSSEN, FeedbackReport
from app.services import feedback as feedback_svc
from app.services import feedback_aufbewahrung as aufbewahrung

JETZT = datetime.now(timezone.utc)
ALT = JETZT - timedelta(days=366)
JUNG = JETZT - timedelta(days=364)


@pytest.fixture
async def ablage(monkeypatch, tmp_path):
    """Legt Meldungen an und räumt sie wieder ab; Bilder liegen in ``tmp_path``."""
    monkeypatch.setattr(feedback_svc, "FEEDBACK_DIR", tmp_path)
    monkeypatch.setattr(settings, "retention_enabled", True)
    monkeypatch.setattr(settings, "retention_feedback_days", 365)
    await engine.dispose()
    ids: list[uuid.UUID] = []

    async def anlegen(status: str, handled_at: datetime | None, **felder) -> uuid.UUID:
        bid = uuid.uuid4()
        name = f"{bid}.png"
        (tmp_path / name).write_bytes(b"bild")
        async with AsyncSessionLocal() as db:
            db.add(
                FeedbackReport(
                    id=bid, kind="bug", title="Alt", description="Text", status=status,
                    handled_at=handled_at, screenshot_name=name, **felder,
                )
            )
            await db.commit()
        ids.append(bid)
        return bid

    yield anlegen, tmp_path
    async with AsyncSessionLocal() as db:
        await db.execute(delete(FeedbackReport).where(FeedbackReport.id.in_(ids)))
        await db.commit()
    await engine.dispose()


async def _da(bid: uuid.UUID, verzeichnis) -> tuple[bool, bool]:
    async with AsyncSessionLocal() as db:
        zeile = (await db.execute(select(FeedbackReport.id).where(FeedbackReport.id == bid))).scalar_one_or_none()
    return zeile is not None, (verzeichnis / f"{bid}.png").exists()


async def _lauf() -> int:
    async with AsyncSessionLocal() as db:
        return await aufbewahrung.abgelaufene_loeschen(db)


@pytest.mark.parametrize("status", STATUSES)
async def test_nur_abgeschlossene_gehen_und_zwar_mit_bild(ablage, status):
    anlegen, verzeichnis = ablage
    bid = await anlegen(status, ALT)
    await _lauf()
    bleibt = status not in STATUSES_ABGESCHLOSSEN
    assert await _da(bid, verzeichnis) == (bleibt, bleibt)


async def test_frist_zaehlt_ab_der_letzten_bearbeitung(ablage):
    anlegen, verzeichnis = ablage
    # Vor zwei Jahren gemeldet, erst kürzlich abgeschlossen.
    bid = await anlegen("erledigt", JUNG, created_at=JETZT - timedelta(days=730))
    await _lauf()
    assert await _da(bid, verzeichnis) == (True, True)


async def test_ohne_bearbeitungszeit_zaehlt_die_letzte_aenderung(ablage):
    anlegen, verzeichnis = ablage
    alt = await anlegen("erledigt", None, updated_at=ALT)
    jung = await anlegen("erledigt", None, updated_at=JUNG)
    await _lauf()
    assert await _da(alt, verzeichnis) == (False, False)
    assert await _da(jung, verzeichnis) == (True, True)


@pytest.mark.parametrize("name, wert", [("retention_enabled", False), ("retention_feedback_days", 0)])
async def test_abgeschaltet_loescht_nichts(ablage, monkeypatch, name, wert):
    anlegen, verzeichnis = ablage
    bid = await anlegen("erledigt", ALT)
    monkeypatch.setattr(settings, name, wert)
    assert await _lauf() == 0
    assert await _da(bid, verzeichnis) == (True, True)


async def test_fehlendes_bild_haelt_nichts_auf(ablage):
    anlegen, verzeichnis = ablage
    bid = await anlegen("duplikat", ALT)
    (verzeichnis / f"{bid}.png").unlink()
    await _lauf()
    assert await _da(bid, verzeichnis) == (False, False)


async def test_audit_nennt_nur_die_anzahl(ablage):
    anlegen, _ = ablage
    await anlegen("abgelehnt", ALT)
    vorher = datetime.now(timezone.utc) - timedelta(seconds=5)
    anzahl = await _lauf()
    async with AsyncSessionLocal() as db:
        detail = (
            await db.execute(
                select(AuditLog.detail)
                .where(AuditLog.action == "retention.purge", AuditLog.created_at > vorher)
                .order_by(AuditLog.created_at.desc())
                .limit(1)
            )
        ).scalar_one()
    assert detail == {"feedback": anzahl}
