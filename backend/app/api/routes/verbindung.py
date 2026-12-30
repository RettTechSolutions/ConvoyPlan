"""Verbindungsprotokoll lesen. Nur ``admin`` und ``planer``; kein Link und kein MCP-Werkzeug kommt daran."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import get_convoy_access
from app.config import settings
from app.database import get_db
from app.models.convoy import ConvoyVehicle
from app.models.vehicle import Vehicle
from app.models.verbindungsprotokoll import VerbindungsEreignis
from app.schemas.verbindung import VerbindungAntwort, VerbindungFahrzeug, VerbindungsEreignisAntwort
from app.services import gruppen

router = APIRouter(prefix="/convoys", tags=["verbindung"])

JE_FAHRZEUG = 200


@router.get("/{convoy_id}/verbindung", response_model=VerbindungAntwort)
async def verbindung_lesen(
    convoy_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
) -> VerbindungAntwort:
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")

    # Fahrzeuge dieses Konvois, ihre Ereignisse aus der ganzen Familie: Nach dem Teilen steht
    # der Anfang der Fahrt unter dem Stamm.
    e = VerbindungsEreignis
    hier = or_(
        e.vehicle_id.in_(select(ConvoyVehicle.vehicle_id).where(ConvoyVehicle.convoy_id == convoy_id)),
        e.vehicle_id.in_(select(e.vehicle_id).where(e.convoy_id == convoy_id)),
    )
    nr = func.row_number().over(partition_by=e.vehicle_id, order_by=(e.zeit.desc(), e.id)).label("nr")
    neueste = (
        select(e.id, nr).where(e.convoy_id.in_(await gruppen.familie(db, convoy_id)), hier).subquery()
    )
    zeilen = (await db.execute(
        select(e, Vehicle.name)
        .join(neueste, neueste.c.id == e.id)
        .join(Vehicle, Vehicle.id == e.vehicle_id)
        .where(neueste.c.nr <= JE_FAHRZEUG)
        .order_by(Vehicle.name, e.vehicle_id, e.zeit.desc(), e.id)
    )).all()

    fahrzeuge: dict[uuid.UUID, VerbindungFahrzeug] = {}
    geraete: dict[uuid.UUID, dict[str, int]] = {}
    for zeile, _ in reversed(zeilen):
        if zeile.geraet:
            nummern = geraete.setdefault(zeile.vehicle_id, {})
            nummern.setdefault(zeile.geraet, len(nummern) + 1)
    for zeile, name in zeilen:
        fahrzeug = fahrzeuge.setdefault(
            zeile.vehicle_id, VerbindungFahrzeug(vehicle_id=zeile.vehicle_id, name=name, ereignisse=[])
        )
        fahrzeug.ereignisse.append(VerbindungsEreignisAntwort(
            zeit=zeile.zeit, art=zeile.art, grund=zeile.grund, dauer_s=zeile.dauer_s, app=zeile.app,
            geraet=geraete[zeile.vehicle_id][zeile.geraet] if zeile.geraet else None,
        ))
    return VerbindungAntwort(
        aufbewahrung_tage=settings.retention_verbindung_days, fahrzeuge=list(fahrzeuge.values())
    )
