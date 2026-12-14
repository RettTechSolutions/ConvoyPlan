"""Fahrtaufzeichnung lesen und löschen, Aufbewahrung je Organisation.

Nur ``admin`` und ``planer`` lesen (``get_convoy_access(require="write")``),
nur ``admin`` löscht. Share- und Fahrer-Links haben kein Org-Token und kommen
hier nie an Daten; kein MCP-Werkzeug liest die Aufzeichnung. Ausgewertet wird
beim Abruf (``fahrt_auswertung``), gespeichert wird nichts davon.
"""
import asyncio
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import ROLE_ORDER, get_convoy_access
from app.database import get_db
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.schemas.fahrt import (
    FahrtAbweichung,
    FahrtAntwort,
    FahrtEinstellung,
    FahrtFahrzeug,
    FahrtHalt,
    FahrtLuecke,
    FahrtPlanAntwort,
)
from app.services import audit, fahrt_auswertung as ausw, fahrtaufzeichnung

router = APIRouter(prefix="/convoys", tags=["fahrt"])
org_router = APIRouter(prefix="/org/fahrtaufzeichnung", tags=["fahrt"])

AUFBEWAHRUNG_MIN = 7
AUFBEWAHRUNG_MAX = 730


async def _konvoi(convoy_id: uuid.UUID, ctx: OrgCtx, db: AsyncSession, require: str):
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require=require, role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    return user, org, convoy


@router.get("/{convoy_id}/fahrt", response_model=FahrtAntwort)
async def fahrt_lesen(
    convoy_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
) -> FahrtAntwort:
    await _konvoi(convoy_id, ctx, db, "write")
    daten = await fahrtaufzeichnung.daten_laden(db, convoy_id)
    # Rechnen und Zusammenbauen blockiert; in der Event-Loop stünden alle
    # Tracking-WebSockets der Instanz still.
    return await asyncio.to_thread(antwort_bauen, daten)


def antwort_bauen(daten: fahrtaufzeichnung.FahrtDaten) -> FahrtAntwort:
    """Auswertung und Antwort aus geladenen Daten (rein, ohne Datenbank).

    Die Planlinien werden einmal für alle Fahrzeuge gebaut."""
    plaene = [
        ausw.Plan(
            gueltig_ab=p.gueltig_ab,
            coords=[(c[0], c[1]) for c in p.geojson.get("coordinates", [])],
            wegpunkte=p.wegpunkte or [],
        )
        for p in daten.plaene
    ]
    linien = ausw.vorbereiten(plaene)
    antwort = FahrtAntwort(
        aufzeichnen=daten.aufzeichnen,
        plaene=[FahrtPlanAntwort(gueltig_ab=p.gueltig_ab, geojson=p.geojson) for p in daten.plaene],
    )
    for spur in daten.spuren:
        punkte = [ausw.Punkt(z.recorded_at, z.lat, z.lon, z.quelle) for z in spur.punkte]
        antwort.fahrzeuge.append(FahrtFahrzeug(
            vehicle_id=spur.vehicle_id,
            name=spur.name,
            farbe=spur.farbe,
            punkte=[[z.lon, z.lat, z.recorded_at.isoformat()] for z in spur.punkte],
            anfang=spur.punkte[0].recorded_at,
            ende=spur.punkte[-1].recorded_at,
            strecke_m=ausw.strecke_m(punkte),
        ))
        kopf = {"vehicle_id": spur.vehicle_id, "name": spur.name}
        antwort.abweichungen += [
            FahrtAbweichung(**kopf, beginn=a.beginn, ende=a.ende,
                            max_abstand_m=a.max_abstand_m, km_plan=a.km_plan)
            for a in ausw.abweichungen(punkte, plaene, linien)
        ]
        antwort.halte += [
            FahrtHalt(**kopf, beginn=h.beginn, dauer_s=h.dauer_s, lat=h.lat, lon=h.lon,
                      wegpunkt=h.wegpunkt)
            for h in ausw.halte(punkte, plaene)
        ]
        antwort.luecken += [
            FahrtLuecke(**kopf, beginn=lk.beginn, ende=lk.ende) for lk in ausw.luecken(punkte)
        ]
    return antwort


@router.delete("/{convoy_id}/fahrt", status_code=status.HTTP_204_NO_CONTENT)
async def fahrt_loeschen(
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
) -> None:
    user, org, convoy = await _konvoi(convoy_id, ctx, db, "delete")
    await db.execute(delete(FahrtPunkt).where(FahrtPunkt.convoy_id == convoy_id))
    await db.execute(delete(FahrtPlan).where(FahrtPlan.convoy_id == convoy_id))
    await db.commit()
    await audit.record(
        db, audit.CONVOY_FAHRT_GELOESCHT, request=request, actor_id=user.id,
        actor_email=user.email, org_id=org.id, target_type="convoy",
        target_id=convoy_id, detail={"name": convoy.name},
    )


def _admin(ctx: OrgCtx):
    user, org, rolle = ctx
    if ROLE_ORDER.get(rolle, -1) < ROLE_ORDER["admin"]:
        raise HTTPException(status_code=403, detail="Org-Adminrechte erforderlich")
    return user, org


@org_router.get("", response_model=FahrtEinstellung)
async def einstellung_lesen(ctx: OrgCtx = Depends(get_org_context)) -> FahrtEinstellung:
    _, org = _admin(ctx)
    return FahrtEinstellung(aufbewahrung_tage=org.fahrt_aufbewahrung_tage)


@org_router.put("", response_model=FahrtEinstellung)
async def einstellung_setzen(
    data: FahrtEinstellung,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
) -> FahrtEinstellung:
    _, org = _admin(ctx)
    if not AUFBEWAHRUNG_MIN <= data.aufbewahrung_tage <= AUFBEWAHRUNG_MAX:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Aufbewahrung: {AUFBEWAHRUNG_MIN} bis {AUFBEWAHRUNG_MAX} Tage",
        )
    org.fahrt_aufbewahrung_tage = data.aufbewahrung_tage
    await db.commit()
    return FahrtEinstellung(aufbewahrung_tage=org.fahrt_aufbewahrung_tage)
