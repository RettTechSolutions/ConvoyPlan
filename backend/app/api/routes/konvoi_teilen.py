"""Konvoi teilen und Fahrzeuge zwischen den Gruppen verschieben.

Die Regeln und die Transaktion stehen in ``services/konvoi_teilen.py``. Bewusst kein
MCP-Werkzeug: Wer während der Fahrt teilt, soll den Dialog vor sich haben.
"""
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import get_convoy_access
from app.api.routes import aktionsseite as seiten_routen
from app.api.routes import convoys as konvoi_routen
from app.database import get_db
from app.models.convoy import Convoy
from app.schemas.convoy import ConvoyResponse
from app.services import aktionsseite, audit, konvoi_teilen, konvoi_zusammenfuehren, org_module
from app.services import geometry as geo_svc
from app.services.tracking import tracking_manager

router = APIRouter(prefix="/convoys", tags=["convoys"])

# Vorgabe im Formular der Aktionsseite, solange keine Farbe gewählt ist.
FARBE_VORGABE = "#f4c542"


class Zielpunkt(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class VorschlagAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_ids: list[uuid.UUID]


class VorschlagAntwort(BaseModel):
    wegpunkte: list[uuid.UUID]


class SeitenEintrag(seiten_routen.KonvoiAnzeige):
    model_config = ConfigDict(extra="forbid")

    tracker_id: uuid.UUID


class TeilenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    ziel: Zielpunkt
    vehicle_ids: list[uuid.UUID]
    wegpunkt_ids: list[uuid.UUID] = []
    # Auf welche Aktionsseiten des Stamms die Gruppe soll; ``ziel`` gilt dort nur ungefähr.
    aktionsseiten: list[SeitenEintrag] = []

    @field_validator("aktionsseiten")
    @classmethod
    def _eindeutig(cls, v: list[SeitenEintrag]) -> list[SeitenEintrag]:
        if len({s.tracker_id for s in v}) != len(v):
            raise ValueError("Eine Aktionsseite ist doppelt eingetragen")
        return v


class SeiteDesStamms(BaseModel):
    tracker_id: uuid.UUID
    title: str
    aktiv: bool
    display_name: str
    destination_label: str | None
    color: str
    gesperrt: str | None  # warum dort keine weitere Gruppe geht


class TeilenAntwort(BaseModel):
    konvoi: ConvoyResponse
    hinweise: list[str]


class VerschiebenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nach: uuid.UUID


class VerschiebenAntwort(BaseModel):
    hinweise: list[str]


class Treffpunkt(Zielpunkt):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] = "Treffpunkt"


class ZusammenfuehrenAnfrage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_ids: list[uuid.UUID] | None = None  # None = alle der Gruppe
    treffpunkt: Treffpunkt | None = None
    ziel: Literal["start"] | Zielpunkt | None = None  # None = unverändert
    marschfolge: Literal["hinten", "vorher"] = "hinten"


async def _konvoi(convoy_id: uuid.UUID, ctx: OrgCtx, db: AsyncSession) -> Convoy:
    user, org, role = ctx
    convoy = await get_convoy_access(convoy_id, user, db, require="write", role=role)
    if convoy.organization_id != org.id:
        raise HTTPException(status_code=404, detail="Convoy not found")
    return convoy


async def seiten_erlaubt(db: AsyncSession, ctx: OrgCtx) -> None:
    """Teilen darf auch ein Planer, eine Aktionsseite ändern nur ein Admin."""
    seiten_routen._require_admin(ctx[2])
    if not await org_module.freigegeben(db, ctx[1].id, org_module.AKTIONSSEITEN):
        raise HTTPException(status_code=403, detail=org_module.gesperrt_text(org_module.AKTIONSSEITEN))


@router.post("/{convoy_id}/teilen/vorschlag", response_model=VorschlagAntwort)
async def teilen_vorschlag(
    convoy_id: uuid.UUID,
    data: VorschlagAnfrage,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Welche Wegpunkte die gewählten Fahrzeuge schon hinter sich haben."""
    await _konvoi(convoy_id, ctx, db)
    return {"wegpunkte": await konvoi_teilen.vorauswahl(db, convoy_id, data.vehicle_ids)}


@router.get("/{convoy_id}/teilen/seiten", response_model=list[SeiteDesStamms])
async def teilen_seiten(
    convoy_id: uuid.UUID, gruppe: uuid.UUID | None = None,
    ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db),
):
    """Die Aktionsseiten, auf denen der Konvoi steht, mit seinem Eintrag dort.

    Ohne die, auf denen die geplante *gruppe* schon einen eigenen Eintrag hat."""
    _, org, role = ctx
    seiten_routen._require_admin(role)
    await _konvoi(convoy_id, ctx, db)
    if not await org_module.freigegeben(db, org.id, org_module.AKTIONSSEITEN):
        return []
    jetzt = datetime.now(timezone.utc)
    zeilen = []
    for t in await konvoi_teilen.seiten(db, convoy_id, org.id):
        if gruppe is not None and any(c.convoy_id == gruppe for c in t.convoys):
            continue
        eintrag = next(c for c in t.convoys if c.convoy_id == convoy_id)
        zeilen.append({
            "tracker_id": t.id, "title": t.title, "aktiv": aktionsseite.ist_aktiv(t, jetzt),
            "display_name": eintrag.display_name, "destination_label": eintrag.destination_label,
            "color": eintrag.color or FARBE_VORGABE, "gesperrt": konvoi_teilen.seite_gesperrt(t),
        })
    return zeilen


async def nach_teilen(
    db: AsyncSession, request: Request, ctx: OrgCtx, convoy: Convoy, ergebnis: konvoi_teilen.Ergebnis, detail: dict
) -> dict:
    """Festschreiben, Speicher nachziehen, Protokoll und Meldungen; die Antwort nennt die Gruppe."""
    user, org, _ = ctx
    await db.commit()
    konvoi_teilen.nachziehen(ergebnis.konvoi_id, convoy.id)
    gruppe = (await db.execute(
        konvoi_routen._convoy_query_for_org(org.id)
        .where(Convoy.id == ergebnis.konvoi_id)
        .execution_options(populate_existing=True)
    )).scalar_one()
    await audit.record(
        db, audit.CONVOY_GETEILT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="convoy", target_id=convoy.id,
        detail={"name": convoy.name, "gruppe": gruppe.name, "gruppe_id": str(ergebnis.konvoi_id), **detail},
    )
    for t in ergebnis.seiten:
        await audit.record(
            db, seiten_routen.UPDATED, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="aktionsseite", target_id=str(t.id),
            detail={"enabled": t.enabled, "delay_minutes": t.delay_minutes, "convoys": len(t.convoys)},
        )
    await tracking_manager.broadcast_familie(str(convoy.id), {"type": "gruppen_geaendert"})
    for t in ergebnis.seiten:
        seiten_routen._vergessen(t.slug)
    return {"konvoi": await konvoi_routen._serialize_one(db, gruppe), "hinweise": ergebnis.hinweise}


@router.post("/{convoy_id}/teilen", response_model=TeilenAntwort, status_code=status.HTTP_201_CREATED)
async def teilen(
    convoy_id: uuid.UUID,
    data: TeilenAnfrage,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, _ = ctx
    convoy = await _konvoi(convoy_id, ctx, db)
    if data.aktionsseiten:
        await seiten_erlaubt(db, ctx)
    start = geo_svc.wkb_to_point(convoy.start_point)
    # Vor der Transaktion: Das Gebiet nachzuladen kann dauern, und so lange soll
    # niemand auf den Stamm warten.
    await konvoi_routen._gebiet_pruefen(
        db, org.id, [("Der Startpunkt", Zielpunkt(**start) if start else None), ("Das Ziel", data.ziel)]
    )
    try:
        ergebnis = await konvoi_teilen.teilen(
            db, convoy_id, name=data.name, ziel=(data.ziel.lat, data.ziel.lon),
            vehicle_ids=data.vehicle_ids, wegpunkt_ids=data.wegpunkt_ids,
            aktionsseiten=[konvoi_teilen.SeitenEintrag(**s.model_dump()) for s in data.aktionsseiten],
        )
    except konvoi_teilen.Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    return await nach_teilen(
        db, request, ctx, convoy, ergebnis, {"fahrzeuge": sorted(str(v) for v in set(data.vehicle_ids))}
    )


@router.post("/{convoy_id}/vehicles/{vehicle_id}/verschieben", response_model=VerschiebenAntwort)
async def verschieben(
    convoy_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    data: VerschiebenAnfrage,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, _ = ctx
    convoy = await _konvoi(convoy_id, ctx, db)
    try:
        ergebnis = await konvoi_teilen.verschieben(db, convoy_id, vehicle_id, data.nach)
    except konvoi_teilen.Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    await db.commit()
    konvoi_teilen.nachziehen()
    await audit.record(
        db, audit.CONVOY_FAHRZEUG_VERSCHOBEN, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="convoy", target_id=convoy_id,
        detail={"name": convoy.name, "nach": str(data.nach), "fahrzeug": str(vehicle_id)},
    )
    await tracking_manager.broadcast_familie(str(convoy_id), {"type": "gruppen_geaendert"})
    return {"hinweise": ergebnis.hinweise}


async def _nach_zusammenfuehren(
    db: AsyncSession, request: Request, ctx: OrgCtx, aktion: str, gruppe: Convoy,
    ergebnis: konvoi_zusammenfuehren.Ergebnis, detail: dict,
) -> dict:
    user, org, _ = ctx
    await db.commit()
    konvoi_teilen.nachziehen()
    await audit.record(
        db, aktion, request=request, actor_id=user.id, actor_email=user.email, org_id=org.id,
        target_type="convoy", target_id=ergebnis.stamm_id,
        detail={"gruppe": gruppe.name, "gruppe_id": str(gruppe.id), **detail},
    )
    for slug in ergebnis.links:
        await tracking_manager.link_trennen(slug)
    await tracking_manager.broadcast_familie(str(ergebnis.stamm_id), {"type": "gruppen_geaendert"})
    for slug in ergebnis.seiten:
        seiten_routen._vergessen(slug)
    stamm = (await db.execute(
        konvoi_routen._convoy_query_for_org(org.id)
        .where(Convoy.id == ergebnis.stamm_id)
        .execution_options(populate_existing=True)
    )).scalar_one()
    return {"konvoi": await konvoi_routen._serialize_one(db, stamm), "hinweise": ergebnis.hinweise}


@router.post("/{convoy_id}/zusammenfuehren", response_model=TeilenAntwort)
async def zusammenfuehren(
    convoy_id: uuid.UUID,
    data: ZusammenfuehrenAnfrage,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Die Gruppe ``convoy_id`` zurück in ihren Stamm; die Antwort nennt den Stamm."""
    gruppe = await _konvoi(convoy_id, ctx, db)
    ziel = data.ziel if isinstance(data.ziel, Zielpunkt) else None
    await konvoi_routen._gebiet_pruefen(
        db, ctx[1].id, [("Der Treffpunkt", data.treffpunkt), ("Das Ziel", ziel)]
    )
    try:
        ergebnis = await konvoi_zusammenfuehren.zusammenfuehren(
            db, convoy_id, vehicle_ids=data.vehicle_ids,
            treffpunkt=data.treffpunkt and (data.treffpunkt.name, data.treffpunkt.lat, data.treffpunkt.lon),
            ziel=(ziel.lat, ziel.lon) if ziel else data.ziel, marschfolge=data.marschfolge,
        )
    except konvoi_teilen.Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    return await _nach_zusammenfuehren(
        db, request, ctx, audit.CONVOY_ZUSAMMENGEFUEHRT, gruppe, ergebnis,
        {"fahrzeuge": "alle" if data.vehicle_ids is None else sorted(str(v) for v in set(data.vehicle_ids))},
    )


@router.post("/{convoy_id}/zusammenfuehren/rueckgaengig", response_model=TeilenAntwort)
async def zusammenfuehren_rueckgaengig(
    convoy_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    gruppe = await _konvoi(convoy_id, ctx, db)
    try:
        ergebnis = await konvoi_zusammenfuehren.rueckgaengig(db, convoy_id)
    except konvoi_teilen.Abgelehnt as e:
        raise HTTPException(e.status, e.grund) from e
    return await _nach_zusammenfuehren(
        db, request, ctx, audit.CONVOY_ZUSAMMENFUEHREN_ZURUECK, gruppe, ergebnis, {}
    )
