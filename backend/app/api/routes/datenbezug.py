"""Datenbezug im Superadmin-Portal: wer welche gepflegten Daten geholt hat, Sperren.

Nur auf dem Hosting-Server (sonst 404) — selbst gehostet gibt es nichts
auszuliefern. Regeln in `services/datenbezug.py`.
"""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.database import get_db
from app.models.datenbezug import DatenbezugAbruf, DatenbezugSperre
from app.models.user import User
from app.services import audit, betriebsart
from app.services import datenbezug as svc

router = APIRouter(prefix="/admin/datenbezug", tags=["admin"])

UEBERSICHT_TAGE = 30


def _nur_hosting() -> None:
    if not betriebsart.ist_hosting():
        raise HTTPException(status_code=404, detail="Not Found")


class LizenzZeile(BaseModel):
    lizenz_fp: str
    lizenz_id: str | None
    kunde: str | None
    instanzen: list[str]
    abrufe: int
    abgelehnt: int
    ips: int
    zuletzt: datetime
    letztes_ergebnis: str
    gesperrt: bool


class AbrufZeile(BaseModel):
    zeit: datetime
    datensatz: str
    instanz: str | None
    lizenz_fp: str | None
    kunde: str | None
    ip: str | None
    ergebnis: str


class SperreZeile(BaseModel):
    id: uuid.UUID
    art: str
    wert: str
    grund: str | None
    seit: datetime
    von: str | None


class Uebersicht(BaseModel):
    tage: int
    lizenzen: list[LizenzZeile]
    abgelehnt: list[AbrufZeile]
    sperren: list[SperreZeile]
    gruende: dict[str, str]


@router.get("", response_model=Uebersicht)
async def uebersicht(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    """Je Lizenz die Abrufe der letzten 30 Tage, dazu die letzten Ablehnungen und alle Sperren."""
    _nur_hosting()
    seit = datetime.now(timezone.utc) - timedelta(days=UEBERSICHT_TAGE)
    lizenzen_gesperrt, instanzen_gesperrt = await svc.sperren_laden(db)
    zeilen = (await db.execute(
        select(DatenbezugAbruf).where(DatenbezugAbruf.zeit > seit, DatenbezugAbruf.lizenz_fp.isnot(None))
        .order_by(DatenbezugAbruf.zeit)
    )).scalars().all()
    je: dict[str, dict] = {}
    for a in zeilen:
        z = je.setdefault(a.lizenz_fp, {"instanzen": [], "abrufe": 0, "abgelehnt": 0, "ips": set()})
        z["abrufe"] += 1
        z["abgelehnt"] += a.ergebnis != svc.OK
        if a.instanz and a.instanz not in z["instanzen"]:
            z["instanzen"].append(a.instanz)
        if a.ip:
            z["ips"].add(a.ip)
        z["lizenz_id"] = a.lizenz_id or z.get("lizenz_id")
        z["kunde"] = a.kunde or z.get("kunde")
        z["zuletzt"], z["letztes_ergebnis"] = a.zeit, a.ergebnis
    lizenzen = sorted(
        (
            LizenzZeile(
                lizenz_fp=fp, lizenz_id=z.get("lizenz_id"), kunde=z.get("kunde"), instanzen=z["instanzen"],
                abrufe=z["abrufe"], abgelehnt=z["abgelehnt"], ips=len(z["ips"]), zuletzt=z["zuletzt"],
                letztes_ergebnis=z["letztes_ergebnis"],
                gesperrt=fp in lizenzen_gesperrt or any(i in instanzen_gesperrt for i in z["instanzen"]),
            )
            for fp, z in je.items()
        ),
        key=lambda z: z.zuletzt, reverse=True,
    )
    abgelehnt = (await db.execute(
        select(DatenbezugAbruf).where(DatenbezugAbruf.zeit > seit, DatenbezugAbruf.ergebnis != svc.OK)
        .order_by(DatenbezugAbruf.zeit.desc()).limit(100)
    )).scalars().all()
    sperren = (await db.execute(select(DatenbezugSperre).order_by(DatenbezugSperre.seit.desc()))).scalars().all()
    return Uebersicht(
        tage=UEBERSICHT_TAGE,
        lizenzen=lizenzen,
        abgelehnt=[AbrufZeile.model_validate(a, from_attributes=True) for a in abgelehnt],
        sperren=[SperreZeile.model_validate(s, from_attributes=True) for s in sperren],
        gruende=svc.GRUENDE,
    )


class SperreNeu(BaseModel):
    model_config = ConfigDict(extra="forbid")
    art: Literal["lizenz", "instanz"]
    wert: str = Field(min_length=1, max_length=64)
    grund: str | None = Field(default=None, max_length=500)


@router.post("/sperren", response_model=SperreZeile, status_code=201)
async def sperren(
    data: SperreNeu, request: Request,
    db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin),
):
    """Lizenz (Fingerabdruck aus der Übersicht) oder Instanz vom Datenbezug ausschließen. Wirkt ab dem nächsten Abruf."""
    _nur_hosting()
    wert = data.wert.strip()
    if data.art == "lizenz" and not (len(wert) == 64 and all(c in "0123456789abcdef" for c in wert)):
        raise HTTPException(status_code=422, detail="Fingerabdruck ist ein SHA-256 (64 Hex-Zeichen)")
    s = DatenbezugSperre(art=data.art, wert=wert, grund=(data.grund or "").strip() or None, von=current.email)
    db.add(s)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Schon gesperrt") from None
    await db.refresh(s)
    await audit.record(
        db, audit.DATENBEZUG_GESPERRT, request=request, actor_id=current.id, actor_email=current.email,
        target_type="datenbezug_sperre", target_id=s.id, detail={"art": s.art, "wert": s.wert, "grund": s.grund},
    )
    return SperreZeile.model_validate(s, from_attributes=True)


@router.delete("/sperren/{sperre_id}", status_code=204)
async def entsperren(
    sperre_id: uuid.UUID, request: Request,
    db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin),
):
    _nur_hosting()
    s = await db.get(DatenbezugSperre, sperre_id)
    if s is None:
        raise HTTPException(status_code=404, detail="Not Found")
    detail = {"art": s.art, "wert": s.wert}
    await db.delete(s)
    await db.commit()
    await audit.record(
        db, audit.DATENBEZUG_ENTSPERRT, request=request, actor_id=current.id, actor_email=current.email,
        target_type="datenbezug_sperre", target_id=sperre_id, detail=detail,
    )
