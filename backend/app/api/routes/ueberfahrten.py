"""Fähren und Autozüge: Fahrplan eintragen, wer an Bord ist (``services/ueberfahrt.py``).

Lesen darf, wer den Konvoi sieht; eintragen ``admin`` und ``planer``. Die Ansicht
fragt alle 15 s ab, wie bei den Trackern — kein neuer Nachrichtentyp im Live-Kanal.
"""
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import get_convoy_access
from app.database import get_db
from app.models.convoy import Convoy
from app.schemas.ueberfahrt import AnBord, UeberfahrtAngaben, UeberfahrtAntwort
from app.services import gruppen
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


@router.get("/{convoy_id}/ueberfahrten", response_model=UeberfahrtAntwort)
async def ueberfahrten_lesen(
    convoy_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    return await ueberfahrt_lauf.antwort(db, await _konvoi(convoy_id, ctx, db, "read"))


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
    return await ueberfahrt_lauf.antwort(db, convoy)


@router.put("/{convoy_id}/vehicles/{vehicle_id}/ueberfahrt", response_model=UeberfahrtAntwort)
async def an_bord_setzen(
    convoy_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    daten: AnBord,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """„An Bord", „nicht an Bord" oder zurück auf automatisch.

    ``nr`` zählt die Überfahrten des angezeigten Konvois. Steht das Fahrzeug nach dem Teilen in
    einer Gruppe, gilt dieselbe Fähre auf deren Route — gerechnet wird dort."""
    convoy = await _konvoi(convoy_id, ctx, db, "write")
    cv = await gruppen.zuordnung(db, convoy_id, vehicle_id)
    if cv is None:
        raise HTTPException(status_code=404, detail="Fahrzeug nicht im Verband")
    if cv.convoy_id != convoy_id:
        await _konvoi(cv.convoy_id, ctx, db, "write")
    if daten.an_bord is None:
        cv.ueberfahrt = None
    else:
        ue = next((u for u in await ueberfahrt_lauf.laden(db, convoy_id) if u.nr == daten.nr), None)
        if ue is None:
            raise HTTPException(status_code=409, detail="Die Route hat sich geändert. Bitte neu laden.")
        if cv.convoy_id != convoy_id:
            ue = next(
                (u for u in await ueberfahrt_lauf.laden(db, cv.convoy_id) if svc.gleich(u.faehre, ue.faehre)), None
            )
            if ue is None:
                raise HTTPException(
                    status_code=409, detail="Die Route der Gruppe führt nicht über diese Überfahrt."
                )
        if daten.an_bord and daten.ab is None and ue.ab is None:
            raise HTTPException(status_code=422, detail="Bitte die Abfahrtszeit angeben.")
        cv.ueberfahrt = {
            **{k: ue.faehre[k] for k in svc.HAEFEN},
            "an_bord": daten.an_bord,
            "ab": daten.ab.isoformat() if daten.ab and daten.an_bord else None,
        }
    await db.commit()
    return await ueberfahrt_lauf.antwort(db, convoy)
