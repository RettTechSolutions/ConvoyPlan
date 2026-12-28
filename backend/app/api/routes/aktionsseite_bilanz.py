"""Bilanz einer Aktionsseite im Org-Admin: Vorschlag, Freigabe, Zurücknehmen.

Hängt **vor** ``aktionsseite.org_router`` wie die übrigen Teile der
Aktionsseite. Regeln und Rechnung stehen in ``services/aktionsseite_bilanz.py``.
"""
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context, require_modul
from app.api.routes.aktionsseite import _laden, _require_admin, _vergessen
from app.database import get_db
from app.models.public_tracker import PublicTracker
from app.services import aktionsseite_bilanz as bilanz
from app.services import audit, org_module

router = APIRouter(
    prefix="/org/aktionsseiten",
    tags=["aktionsseite"],
    dependencies=[Depends(require_modul(org_module.AKTIONSSEITEN))],
)

FREIGEGEBEN = "org.aktionsseite.bilanz_freigegeben"
ZURUECKGENOMMEN = "org.aktionsseite.bilanz_zurueckgenommen"


class Zahl(BaseModel):
    """Eine Zahl, die ConvoyPlan nicht kennt: Päckchen, Helfer."""

    wert: str = Field(min_length=1, max_length=20)
    bezeichnung: str = Field(min_length=1, max_length=40)


class KonvoiEingabe(BaseModel):
    convoy_id: uuid.UUID
    km: int = Field(ge=0, le=100_000)
    laender: list[str] = Field(max_length=30)

    @field_validator("laender")
    @classmethod
    def _laender(cls, v: list[str]) -> list[str]:
        namen = list(dict.fromkeys(n for n in (x.strip() for x in v) if n))
        if any(len(n) > 60 for n in namen):
            raise ValueError("Ländername zu lang")
        return namen


class BilanzEingabe(BaseModel):
    dank: str | None = Field(default=None, max_length=500)
    zahlen: list[Zahl] = Field(default_factory=list, max_length=6)
    tage: int = Field(ge=0, le=366)
    konvois: list[KonvoiEingabe] = Field(max_length=10)
    beitraege: list[str] = Field(default_factory=list, max_length=1000)

    @field_validator("dank")
    @classmethod
    def _dank(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("konvois")
    @classmethod
    def _eindeutig(cls, v: list[KonvoiEingabe]) -> list[KonvoiEingabe]:
        if len({k.convoy_id for k in v}) != len(v):
            raise ValueError("Ein Konvoi ist doppelt eingetragen")
        return v


class KonvoiZeile(KonvoiEingabe):
    name: str
    km_quelle: Literal["verlauf", "fahrt", "gespeichert", "keine"]
    fahrzeuge: int
    # Für die Summen: Wer aus einer Gruppe zurückkam, zählt nur einmal.
    lkw: int
    lkw_anteil: float


class BeitragZeile(BaseModel):
    id: str
    convoy_id: uuid.UUID
    at: datetime
    text: str | None
    bild_id: uuid.UUID | None
    in_bilanz: bool


class BilanzStand(BaseModel):
    freigegeben_at: datetime | None
    valid_until: datetime | None
    # Ab dann löscht die Retention den Anfang der Fahrt.
    daten_bis: datetime | None
    sperre: str | None
    hinweise: list[str]
    dank: str | None
    zahlen: list[Zahl]
    tage: int
    konvois: list[KonvoiZeile]
    beitraege: list[BeitragZeile]


async def _sperren(db: AsyncSession, tracker_id: uuid.UUID) -> None:
    """Zwei Admins zugleich: der zweite sieht, was der erste gespeichert hat."""
    await db.execute(select(PublicTracker.id).where(PublicTracker.id == tracker_id).with_for_update())


@router.get("/{tracker_id}/bilanz", response_model=BilanzStand)
async def stand(
    tracker_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    t = await _laden(db, org.id, tracker_id)
    return await bilanz.vorschlag(db, t, datetime.now(timezone.utc))


@router.put("/{tracker_id}/bilanz", response_model=BilanzStand)
async def freigeben(
    tracker_id: uuid.UUID,
    data: BilanzEingabe,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    await _sperren(db, tracker_id)
    t = await _laden(db, org.id, tracker_id)
    jetzt = datetime.now(timezone.utc)
    try:
        await bilanz.freigeben(
            db, t, dank=data.dank, zahlen=[z.model_dump() for z in data.zahlen], tage=data.tage,
            konvois={k.convoy_id: {"km": k.km, "laender": k.laender} for k in data.konvois},
            beitraege=set(data.beitraege), user_id=user.id, jetzt=jetzt,
        )
    except bilanz.Gesperrt as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except bilanz.UngueltigeEingabe as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await db.commit()
    t = await _laden(db, org.id, tracker_id)
    await audit.record(
        db, FREIGEGEBEN, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(t.id),
        detail={"convoys": len(t.convoys), "posts": len(set(data.beitraege))},
    )
    _vergessen(t.slug)
    return await bilanz.vorschlag(db, t, jetzt)


@router.delete("/{tracker_id}/bilanz", status_code=204)
async def zuruecknehmen(
    tracker_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    await _sperren(db, tracker_id)
    t = await _laden(db, org.id, tracker_id)
    slug = t.slug
    await bilanz.zuruecknehmen(db, t)
    await db.commit()
    await audit.record(
        db, ZURUECKGENOMMEN, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="aktionsseite", target_id=str(tracker_id),
    )
    _vergessen(slug)
    return Response(status_code=204)
