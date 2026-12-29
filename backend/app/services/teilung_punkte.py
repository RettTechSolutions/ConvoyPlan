"""Wann ein geplanter Teilungs- oder Treffpunkt erreicht ist (``services/geplante_teilung.py``).

Gemeldet wird nur; teilen und zusammenführen bestätigt die Führung. Alle 15 s, auf jedem
Knoten: Jedes ``UPDATE`` prüft seine Bedingung selbst. Teilungspunkt und Abwesenheit der
Gruppe kommen auch aus Verlauf und Fahrtaufzeichnung — ein Fahrzeug fährt an einem Punkt in
einer Minute vorbei, und ein Neustart dazwischen soll es nicht verschlucken.
"""

import asyncio
import logging
import math
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPunkt
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import VehiclePositionTrail
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.services import geometry as geo_svc
from app.services.auto_aktivierung import ortszeit_jetzt
from app.services.ortungsgeraet import LAUFEND
from app.services.positionsverlauf import abstand_m

logger = logging.getLogger(__name__)

TAKT_S = 15
TEILUNG_M = 500
TREFFPUNKT_M = 1000
# Teilung und Treffpunkt liegen oft am selben Hafen: Der Treffpunkt zählt erst, wenn die
# Gruppe an ihrem Ziel oder so weit weg war.
WEG_M = 5000
# Am Hafen der Hinfahrt darf nicht schon die Teilung der Rückfahrt gemeldet werden.
VORLAUF = timedelta(hours=12)

Ort = tuple[float, float]


def _im_kasten(tabelle, ort: Ort, radius_m: float):
    grad = radius_m / 111_000
    lon = grad / max(0.1, math.cos(math.radians(ort[0])))
    return tabelle.lat.between(ort[0] - grad, ort[0] + grad) & tabelle.lon.between(ort[1] - lon, ort[1] + lon)


async def _war_dort(db: AsyncSession, convoy_id: uuid.UUID, seit: datetime | None, ort: Ort, radius_m: float) -> bool:
    for t in (VehiclePosition, VehiclePositionTrail, FahrtPunkt):
        bedingung = [t.convoy_id == convoy_id, _im_kasten(t, ort, radius_m)]
        if seit is not None:
            bedingung.append(t.recorded_at > seit)
        punkte = await db.execute(select(t.lat, t.lon).where(*bedingung).limit(500))
        if any(abstand_m(*ort, lat, lon) <= radius_m for lat, lon in punkte):
            return True
    return False


async def _war_weg(db: AsyncSession, convoy_id: uuid.UUID, seit: datetime, ort: Ort) -> bool:
    for t in (VehiclePosition, VehiclePositionTrail, FahrtPunkt):
        if await db.scalar(select(t.lat).where(
            t.convoy_id == convoy_id, t.recorded_at > seit, ~_im_kasten(t, ort, WEG_M)
        ).limit(1)) is not None:
            return True
    return False


async def _steht_dort(db: AsyncSession, convoy_id: uuid.UUID, seit: datetime | None, ort: Ort) -> bool:
    """Nach der letzten Position; ein geparktes Fahrzeug schweigt oft."""
    bedingung = [VehiclePosition.convoy_id == convoy_id, _im_kasten(VehiclePosition, ort, TREFFPUNKT_M)]
    if seit is not None:
        bedingung.append(VehiclePosition.recorded_at > seit)
    return any(
        abstand_m(*ort, lat, lon) <= TREFFPUNKT_M
        for lat, lon in await db.execute(select(VehiclePosition.lat, VehiclePosition.lon).where(*bedingung))
    )


async def _ort(db: AsyncSession, waypoint_id: uuid.UUID | None) -> Ort | None:
    w = await db.get(Waypoint, waypoint_id) if waypoint_id else None
    c = geo_svc.waypoint_coords(w) if w else None
    return (c["lat"], c["lon"]) if c and c["lat"] is not None else None


async def _faellig(db: AsyncSession, p: GeplanteTeilung, stamm: Convoy) -> str | None:
    """Welche Spalte dieser Teilung jetzt gesetzt gehört."""
    if p.geteilt_at is None:
        w = await db.get(Waypoint, p.wegpunkt_id)
        if w.planned_arrival and ortszeit_jetzt() < w.planned_arrival - VORLAUF:
            return None
        ort = await _ort(db, p.wegpunkt_id)
        if ort and await _war_dort(db, stamm.id, stamm.aktiv_seit, ort, TEILUNG_M):
            return "teilung_erreicht_at"
        return None
    ort = await _ort(db, p.treffpunkt_id)
    if ort is None:
        return None
    if p.gruppe_weg_at is None:
        ziel = await _ort(db, p.ziel_wegpunkt_id)
        weg = await _war_weg(db, p.gruppe_id, p.geteilt_at, ort) or (
            ziel is not None and await _war_dort(db, p.gruppe_id, p.geteilt_at, ziel, TREFFPUNKT_M)
        )
        return "gruppe_weg_at" if weg else None
    if await _steht_dort(db, p.gruppe_id, p.gruppe_weg_at, ort) and await _steht_dort(db, stamm.id, None, ort):
        return "treffpunkt_erreicht_at"
    return None


async def durchlauf() -> int:
    """Ein Durchgang; Zahl der neu erreichten Zustände."""
    anzahl = 0
    async with AsyncSessionLocal() as db:
        ids = (await db.execute(
            select(GeplanteTeilung.id, Convoy.id)
            .join(Convoy, Convoy.id == GeplanteTeilung.stamm_id)
            .where(
                Convoy.status.in_(LAUFEND), GeplanteTeilung.zusammengefuehrt_at.is_(None),
                (GeplanteTeilung.geteilt_at.is_(None) & GeplanteTeilung.teilung_erreicht_at.is_(None))
                | (
                    GeplanteTeilung.geteilt_at.is_not(None) & GeplanteTeilung.treffpunkt_id.is_not(None)
                    & GeplanteTeilung.treffpunkt_erreicht_at.is_(None)
                ),
            )
        )).all()
        for plan_id, stamm_id in ids:
            try:
                p, stamm = await db.get(GeplanteTeilung, plan_id), await db.get(Convoy, stamm_id)
                if p is None or stamm is None or (spalte := await _faellig(db, p, stamm)) is None:
                    continue
                gesetzt = await db.scalar(
                    update(GeplanteTeilung)
                    .where(GeplanteTeilung.id == plan_id, getattr(GeplanteTeilung, spalte).is_(None))
                    .values({spalte: func.now()}).returning(GeplanteTeilung.id)
                )
                await db.commit()
            except Exception:  # noqa: BLE001 - eine Teilung hält die anderen nicht auf
                await db.rollback()
                logger.warning("Teilung %s nicht geprüft", plan_id, exc_info=True)
                continue
            anzahl += gesetzt is not None
    return anzahl


async def teilung_punkte_loop() -> None:
    while True:
        try:
            await durchlauf()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - die Schleife überlebt jeden Fehler
            logger.warning("Teilungspunkte nicht geprüft", exc_info=True)
        await asyncio.sleep(TAKT_S)
