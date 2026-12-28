"""Überfahrten eines Konvois aus der Datenbank — die Regeln stehen in ``ueberfahrt``."""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.convoy import Convoy
from app.models.route import Route
from app.services import geometry as geo_svc
from app.services import ueberfahrt, zeitplan


async def laden(db: AsyncSession, convoy_id: uuid.UUID) -> list[ueberfahrt.Ueberfahrt]:
    """Die Überfahrten der gespeicherten Route samt Angaben; leer ohne Fähre."""
    route = await db.scalar(select(Route).where(Route.convoy_id == convoy_id))
    if route is None or not route.faehren or route.geometry is None:
        return []
    convoy = await db.scalar(
        select(Convoy).where(Convoy.id == convoy_id).options(selectinload(Convoy.waypoints))
    )
    coords = (geo_svc.linestring_to_geojson(route.geometry) or {}).get("coordinates") or []
    if convoy is None or len(coords) < 2:
        return []
    return ueberfahrt.aufbauen(
        route.faehren, coords, convoy.ueberfahrten, zeitplan.durchfahrtszeit(convoy, route, coords)
    )
