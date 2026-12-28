"""Fähren und Autozüge: Fahrplan eintragen, wer an Bord ist (``services/ueberfahrt.py``).

Lesen darf, wer den Konvoi sieht; eintragen ``admin`` und ``planer``. Die Ansicht
fragt alle 15 s ab, wie bei den Trackern — kein neuer Nachrichtentyp im Live-Kanal.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import get_convoy_access
from app.database import get_db
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.vehicle_position import VehiclePosition
from app.schemas.ueberfahrt import (
    AnBord,
    FahrzeugAnBord,
    UeberfahrtAngaben,
    UeberfahrtAntwort,
    UeberfahrtZeile,
)
from app.services import ortungsgeraet as og
from app.services import ueberfahrt as svc
from app.services import ueberfahrt_lauf

router = APIRouter(prefix="/convoys", tags=["ueberfahrten"])

# Angaben zu Fähren, über die die Route gerade nicht führt, bleiben — aber nicht endlos.
MAX_ANGABEN = 20


async def _konvoi(convoy_id: uuid.UUID, ctx: OrgCtx, db: AsyncSession, require: str) -> Convoy:
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require=require, role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    return convoy


def _zeile(ue: svc.Ueberfahrt) -> UeberfahrtZeile:
    f = ue.faehre
    return UeberfahrtZeile(
        nr=ue.nr, km=f["km"], laenge_km=f["laenge_km"], von_m=f["von_m"], bis_m=f["bis_m"],
        lat=f["lat"], lon=f["lon"], ziel_lat=f["ziel_lat"], ziel_lon=f["ziel_lon"],
        linie=ue.linie.coords, dauer_s=ue.dauer_s, art=ue.art, name=ue.name, schiff=ue.schiff,
        mmsi=ue.mmsi, ab_eingetragen=ue.ab_eingetragen, an_eingetragen=ue.an_eingetragen,
        ab=ue.ab, an=ue.ab + timedelta(seconds=ue.dauer_s) if ue.ab else None, ab_quelle=ue.ab_quelle,
    )


async def _antwort(db: AsyncSession, convoy: Convoy) -> UeberfahrtAntwort:
    ueberfahrten = await ueberfahrt_lauf.laden(db, convoy.id)
    fahrzeuge: list[FahrzeugAnBord] = []
    von_hand: dict[uuid.UUID, bool] = {}
    if ueberfahrten and convoy.status in og.LAUFEND:
        jetzt = datetime.now(timezone.utc)
        zeilen = (await db.execute(
            select(ConvoyVehicle, VehiclePosition)
            .outerjoin(VehiclePosition, (VehiclePosition.convoy_id == ConvoyVehicle.convoy_id)
                       & (VehiclePosition.vehicle_id == ConvoyVehicle.vehicle_id))
            .where(ConvoyVehicle.convoy_id == convoy.id)
            .order_by(ConvoyVehicle.position)
        )).all()
        for cv, pos in zeilen:
            hand = cv.ueberfahrt
            if hand and any(svc.gleich(ue.faehre, hand) for ue in ueberfahrten):
                von_hand[cv.vehicle_id] = bool(hand.get("an_bord"))
            elif cv.vehicle_status == "arrived":
                continue
            fix = svc.Fix(pos.recorded_at, pos.lat, pos.lon) if pos is not None else None
            st = svc.stand(ueberfahrten, fix, hand, jetzt)
            if st is not None:
                fahrzeuge.append(FahrzeugAnBord(
                    vehicle_id=cv.vehicle_id, nr=st.nr, ab=st.ab, an=st.an, quelle=st.quelle,
                    geschaetzt=st.geschaetzt, ueberfaellig=st.ueberfaellig,
                ))
    return UeberfahrtAntwort(
        ueberfahrten=[_zeile(ue) for ue in ueberfahrten], fahrzeuge=fahrzeuge, von_hand=von_hand,
    )


@router.get("/{convoy_id}/ueberfahrten", response_model=UeberfahrtAntwort)
async def ueberfahrten_lesen(
    convoy_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    return await _antwort(db, await _konvoi(convoy_id, ctx, db, "read"))


@router.put("/{convoy_id}/ueberfahrten", response_model=UeberfahrtAntwort)
async def ueberfahrten_setzen(
    convoy_id: uuid.UUID,
    daten: list[UeberfahrtAngaben] = Body(max_length=MAX_ANGABEN),
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Angaben zu den genannten Überfahrten ersetzen; die übrigen bleiben."""
    convoy = await _konvoi(convoy_id, ctx, db, "write")
    faehren = {ue.nr: ue.faehre for ue in await ueberfahrt_lauf.laden(db, convoy_id)}
    if len({d.nr for d in daten}) != len(daten) or any(d.nr not in faehren for d in daten):
        raise HTTPException(status_code=409, detail="Die Route hat sich geändert. Bitte neu laden.")
    # ``zuordnen`` wie beim Lesen, sonst ersetzte die Hinfahrt bei gleicher Lage eine andere.
    nummern = list(faehren)
    bisher = svc.zuordnen([faehren[n] for n in nummern], convoy.ueberfahrten)
    ersetzt = [a for n, a in zip(nummern, bisher) if a is not None and any(d.nr == n for d in daten)]
    bleiben = [a for a in convoy.ueberfahrten or [] if not any(a is e for e in ersetzt)]
    neu = [
        {**{k: faehren[d.nr][k] for k in svc.HAEFEN}, **d.model_dump(mode="json", exclude={"nr"})}
        for d in daten
    ]
    convoy.ueberfahrten = (neu + bleiben)[:MAX_ANGABEN]
    await db.commit()
    return await _antwort(db, convoy)


@router.put("/{convoy_id}/vehicles/{vehicle_id}/ueberfahrt", response_model=UeberfahrtAntwort)
async def an_bord_setzen(
    convoy_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    daten: AnBord,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """„An Bord", „nicht an Bord" oder zurück auf automatisch."""
    convoy = await _konvoi(convoy_id, ctx, db, "write")
    cv = await db.get(ConvoyVehicle, (convoy_id, vehicle_id))
    if cv is None:
        raise HTTPException(status_code=404, detail="Fahrzeug nicht im Verband")
    if daten.an_bord is None:
        cv.ueberfahrt = None
    else:
        ue = next((u for u in await ueberfahrt_lauf.laden(db, convoy_id) if u.nr == daten.nr), None)
        if ue is None:
            raise HTTPException(status_code=409, detail="Die Route hat sich geändert. Bitte neu laden.")
        if daten.an_bord and daten.ab is None and ue.ab is None:
            raise HTTPException(status_code=422, detail="Bitte die Abfahrtszeit angeben.")
        cv.ueberfahrt = {
            **{k: ue.faehre[k] for k in svc.HAEFEN},
            "an_bord": daten.an_bord,
            "ab": daten.ab.isoformat() if daten.ab and daten.an_bord else None,
        }
    await db.commit()
    return await _antwort(db, convoy)
