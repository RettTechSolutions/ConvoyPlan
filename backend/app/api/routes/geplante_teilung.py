"""Teilungen eines Konvois planen und am Punkt bestätigen.

Regeln und Transaktion in ``services/geplante_teilung.py``. Wie beim Teilen von Hand
bewusst kein MCP-Werkzeug."""
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import ROLE_ORDER, get_convoy_access
from app.api.routes import convoys as konvoi_routen
from app.api.routes.konvoi_teilen import (
    SeitenEintrag, TeilenAntwort, Zielpunkt, _konvoi, _nach_zusammenfuehren, nach_teilen, seiten_erlaubt,
)
from app.database import get_db
from app.models.convoy import Convoy
from app.models.geplante_teilung import GeplanteTeilung
from app.services import audit, geplante_teilung, konvoi_teilen
from app.services.konvoi_teilen import Abgelehnt

router = APIRouter(prefix="/convoys", tags=["convoys"])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class PunktMitName(Zielpunkt):
    model_config = ConfigDict(extra="forbid")

    name: Name


class TeilungAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    fahrzeuge: list[uuid.UUID] = []
    ziel: PunktMitName
    # Ein späterer Wegpunkt des Konvois, ein neuer (kommt ans Ende der Liste) oder keiner.
    treffpunkt: uuid.UUID | PunktMitName | None = None
    auto_teilen: bool | None = None  # gilt für den ganzen Konvoi; None = unverändert


class TeilungAnlegen(TeilungAnfrage):
    wegpunkt_id: uuid.UUID


class AusfuehrenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_ids: list[uuid.UUID] | None = None  # None = die vorgemerkten
    aktionsseiten: list[SeitenEintrag] = []


class Wartezeit(BaseModel):
    name: str
    minuten: int


class TeilungAntwort(BaseModel):
    id: uuid.UUID
    stamm_id: uuid.UUID
    gruppe_id: uuid.UUID
    name: str
    wegpunkt_id: uuid.UUID
    treffpunkt_id: uuid.UUID | None
    ziel: PunktMitName | None
    fahrzeuge: list[uuid.UUID]
    abfahrt: datetime | None  # am Teilungspunkt
    ankunft: datetime | None  # der Gruppe an ihrem Ende
    warten: list[Wartezeit]
    hinweise: list[str]
    route_veraltet: bool
    teilung_erreicht_at: datetime | None
    geteilt_at: datetime | None
    treffpunkt_erreicht_at: datetime | None
    zusammengefuehrt_at: datetime | None
    ruecknehmbar_bis: datetime | None  # die Teilung, nicht das Zusammenführen


def _zeile(u: geplante_teilung.Uebersicht) -> dict:
    p = u.plan
    return {
        "id": p.id, "stamm_id": p.stamm_id, "gruppe_id": p.gruppe_id, "name": u.gruppe.name,
        "wegpunkt_id": p.wegpunkt_id, "treffpunkt_id": p.treffpunkt_id,
        "ziel": u.ziel and {"name": u.ziel_name or "Ziel", "lat": u.ziel[0], "lon": u.ziel[1]},
        "fahrzeuge": p.fahrzeuge, "abfahrt": u.teilungspunkt.planned_departure, "ankunft": u.ankunft,
        "warten": [{"name": wer, "minuten": m} for wer, m in u.warten], "hinweise": u.hinweise,
        "route_veraltet": p.route_veraltet, "teilung_erreicht_at": p.teilung_erreicht_at,
        "geteilt_at": p.geteilt_at, "treffpunkt_erreicht_at": p.treffpunkt_erreicht_at,
        "zusammengefuehrt_at": p.zusammengefuehrt_at, "ruecknehmbar_bis": geplante_teilung.ruecknehmbar_bis(p),
    }


async def _liste(db: AsyncSession, convoy_id: uuid.UUID) -> list[dict]:
    return [_zeile(u) for u in await geplante_teilung.uebersicht(db, convoy_id)]


class ErreichterPunkt(BaseModel):
    id: uuid.UUID
    # Zu bestätigen, oder von selbst geschehen (services/teilung_punkte.py).
    art: Literal["teilung", "treffpunkt", "geteilt", "zusammengefuehrt"]
    stamm_id: uuid.UUID
    stamm: str
    gruppe_id: uuid.UUID
    gruppe: str
    ort: str
    seit: datetime


@router.get("/teilungen/erreicht", response_model=list[ErreichterPunkt])
async def erreichte_punkte(ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)):
    """Teilungs- und Treffpunkte, an denen ein Konvoi angekommen ist und noch niemand entschieden hat."""
    if ROLE_ORDER.get(ctx[2], 0) < ROLE_ORDER["planer"]:
        raise HTTPException(status_code=403, detail="Nur Planung und Leitung teilen Konvois.")
    return await geplante_teilung.erreichte(db, ctx[1].id)


@router.get("/{convoy_id}/teilungen", response_model=list[TeilungAntwort])
async def teilungen(
    convoy_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    """Am Stamm alle geplanten Teilungen, an einer Gruppe die eigene."""
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="read", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    return await _liste(db, convoy_id)


async def _punkte_pruefen(db: AsyncSession, ctx: OrgCtx, data: TeilungAnfrage) -> dict:
    treff = data.treffpunkt
    neu = treff if isinstance(treff, PunktMitName) else None
    await konvoi_routen._gebiet_pruefen(
        db, ctx[1].id, [("Das Ziel der Gruppe", data.ziel), ("Der Treffpunkt", neu)]
    )
    return {
        "name": data.name, "fahrzeuge": data.fahrzeuge, "ziel": (data.ziel.name, data.ziel.lat, data.ziel.lon),
        "treffpunkt": (neu.name, neu.lat, neu.lon) if neu else treff,
    }


async def _protokoll(db, request, ctx, aktion, convoy, detail) -> None:
    user, org, _ = ctx
    await audit.record(
        db, aktion, request=request, actor_id=user.id, actor_email=user.email, org_id=org.id,
        target_type="convoy", target_id=convoy.id, detail={"name": convoy.name, **detail},
    )


@router.post("/{convoy_id}/teilungen", response_model=list[TeilungAntwort], status_code=status.HTTP_201_CREATED)
async def teilung_anlegen(
    convoy_id: uuid.UUID, data: TeilungAnlegen, request: Request,
    ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    convoy = await _konvoi(convoy_id, ctx, db)
    werte = await _punkte_pruefen(db, ctx, data)
    try:
        plan = await geplante_teilung.anlegen(db, convoy_id, wegpunkt_id=data.wegpunkt_id, **werte)
    except Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    if data.auto_teilen is not None:
        convoy.auto_teilen = data.auto_teilen
    await db.commit()
    await _protokoll(
        db, request, ctx, audit.TEILUNG_GEPLANT, convoy, {"gruppe": data.name, "gruppe_id": str(plan.gruppe_id)}
    )
    return await _liste(db, convoy_id)


@router.put("/{convoy_id}/teilungen/{plan_id}", response_model=list[TeilungAntwort])
async def teilung_aendern(
    convoy_id: uuid.UUID, plan_id: uuid.UUID, data: TeilungAnfrage, request: Request,
    ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    convoy = await _konvoi(convoy_id, ctx, db)
    werte = await _punkte_pruefen(db, ctx, data)
    try:
        await geplante_teilung.aendern(db, convoy_id, plan_id, **werte)
    except Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    if data.auto_teilen is not None:
        convoy.auto_teilen = data.auto_teilen
    await db.commit()
    await _protokoll(db, request, ctx, audit.TEILUNG_GEAENDERT, convoy, {"gruppe": data.name})
    return await _liste(db, convoy_id)


@router.delete("/{convoy_id}/teilungen/{plan_id}", response_model=list[TeilungAntwort])
async def teilung_entfernen(
    convoy_id: uuid.UUID, plan_id: uuid.UUID, request: Request,
    ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    convoy = await _konvoi(convoy_id, ctx, db)
    try:
        name = await geplante_teilung.entfernen(db, convoy_id, plan_id)
    except Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    await db.commit()
    await _protokoll(db, request, ctx, audit.TEILUNG_ENTFERNT, convoy, {"gruppe": name})
    return await _liste(db, convoy_id)


@router.post("/{convoy_id}/teilungen/{plan_id}/teilen", response_model=TeilenAntwort)
async def teilung_ausfuehren(
    convoy_id: uuid.UUID, plan_id: uuid.UUID, data: AusfuehrenAnfrage, request: Request,
    ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    """Die geplante Gruppe fährt los; die Antwort nennt die Gruppe."""
    convoy = await _konvoi(convoy_id, ctx, db)
    if data.aktionsseiten:
        await seiten_erlaubt(db, ctx)
    try:
        ergebnis = await geplante_teilung.ausfuehren(
            db, convoy_id, plan_id, vehicle_ids=data.vehicle_ids,
            aktionsseiten=[konvoi_teilen.SeitenEintrag(**s.model_dump()) for s in data.aktionsseiten],
        )
    except Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    return await nach_teilen(db, request, ctx, convoy, ergebnis, {
        "geplant": True, "fahrzeuge": "alle" if data.vehicle_ids is None else sorted(map(str, data.vehicle_ids)),
    })


@router.post("/{convoy_id}/teilungen/{plan_id}/rueckgaengig", response_model=TeilenAntwort)
async def teilung_zuruecknehmen(
    convoy_id: uuid.UUID, plan_id: uuid.UUID, request: Request,
    ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    """Die Gruppe ist wieder nur geplant; die Antwort nennt den Stamm."""
    await _konvoi(convoy_id, ctx, db)
    try:
        ergebnis = await geplante_teilung.rueckgaengig(db, convoy_id, plan_id)
    except Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    gruppe = await db.scalar(
        select(Convoy).join(GeplanteTeilung, GeplanteTeilung.gruppe_id == Convoy.id).where(GeplanteTeilung.id == plan_id)
    )
    return await _nach_zusammenfuehren(db, request, ctx, audit.CONVOY_TEILEN_ZURUECK, gruppe, ergebnis, {})
