"""Org-Admin: Presse-Links der Aktionsseiten anlegen, auflisten, sperren.

Der Link steht nur in der Antwort auf das Anlegen im Klartext. Wie die übrigen
Aktionsseiten nur für Org-Admins und nur mit freigegebenem Modul. Der Router
muss **vor** ``aktionsseite.org_router`` eingehängt sein (siehe
``aktionsseite_telegram``).
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context, require_modul
from app.api.routes.aktionsseite import _laden, _require_admin
from app.config import settings
from app.database import get_db
from app.models.public_tracker import PublicTrackerPresseLink
from app.services import aktionsseite_presse as presse
from app.services import audit, org_module
from app.services.email import is_smtp_configured
from app.services.email_plausibel import statisch_pruefen

router = APIRouter(
    prefix="/org/aktionsseiten",
    tags=["aktionsseite"],
    dependencies=[Depends(require_modul(org_module.AKTIONSSEITEN))],
)

LINK_ANGELEGT = "org.aktionsseite.presse_link_angelegt"
LINK_GESPERRT = "org.aktionsseite.presse_link_gesperrt"
MAX_ADRESSEN = 5


class PresseLinkDaten(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    # Ohne Angabe: so lange wie erlaubt.
    expires_at: datetime | None = None
    emails: list[str] = Field(default_factory=list, max_length=MAX_ADRESSEN)


class PresseLinkZeile(BaseModel):
    id: uuid.UUID
    name: str
    expires_at: datetime
    revoked_at: datetime | None
    emails: list[str]
    created_at: datetime
    gueltig: bool


class PresseLinkNeu(PresseLinkZeile):
    link: str


def _zeile(z: PublicTrackerPresseLink, jetzt: datetime) -> dict:
    return {
        "id": z.id,
        "name": z.name,
        "expires_at": z.expires_at,
        "revoked_at": z.revoked_at,
        "emails": list(z.emails or []),
        "created_at": z.created_at,
        "gueltig": z.revoked_at is None and z.expires_at > jetzt,
    }


def _url(token: str, request: Request) -> str:
    base = settings.app_base_url.rstrip("/") if settings.app_base_url else ""
    if not base:
        base = f"{request.url.scheme}://{request.url.netloc}"
    return f"{base}/presse/{token}"


def _adressen(roh: list[str]) -> list[str]:
    """Bereinigt, ohne Dubletten; unbrauchbare Adressen weisen mit 422 ab."""
    fertig: list[str] = []
    for a in roh:
        a = a.strip()
        lokal, _, domain = a.rpartition("@")
        if len(a) > 254 or not lokal or not domain:
            raise HTTPException(status_code=422, detail=f"„{a}“ ist keine vollständige E-Mail-Adresse.")
        a = f"{lokal}@{domain.lower()}"
        befund = statisch_pruefen(a)
        if not befund.ok:
            raise HTTPException(status_code=422, detail=befund.meldung or "Adresse unbrauchbar.")
        if a.lower() not in {x.lower() for x in fertig}:
            fertig.append(a)
    return fertig


@router.get("/{tracker_id}/presse-links", response_model=list[PresseLinkZeile])
async def links_lesen(
    tracker_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    zeilen = (
        await db.execute(
            select(PublicTrackerPresseLink)
            .where(PublicTrackerPresseLink.tracker_id == seite.id)
            .order_by(PublicTrackerPresseLink.created_at.desc())
        )
    ).scalars().all()
    jetzt = datetime.now(timezone.utc)
    return [_zeile(z, jetzt) for z in zeilen]


@router.post("/{tracker_id}/presse-links", response_model=PresseLinkNeu, status_code=201)
async def link_anlegen(
    tracker_id: uuid.UUID,
    data: PresseLinkDaten,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    jetzt = datetime.now(timezone.utc)
    if data.expires_at is not None:
        if data.expires_at.tzinfo is None:
            raise HTTPException(status_code=422, detail="Ablauf braucht eine Zeitzone.")
        if data.expires_at <= jetzt:
            raise HTTPException(status_code=422, detail="Der Ablauf liegt in der Vergangenheit.")
    adressen = _adressen(data.emails)
    if adressen and not await is_smtp_configured(db):
        raise HTTPException(
            status_code=422,
            detail="Ohne eingerichteten SMTP-Versand lassen sich keine Adressen eintragen.",
        )
    zeile, token = await presse.anlegen(
        db, seite, name=data.name.strip(), expires_at=data.expires_at,
        emails=adressen, von=user.id, jetzt=jetzt,
    )
    await db.commit()
    await audit.record(
        db, LINK_ANGELEGT, request=request, actor_id=user.id, actor_email=user.email,
        org_id=org.id, target_type="public_tracker", target_id=str(seite.id),
        detail={"link": str(zeile.id), "name": zeile.name, "adressen": len(adressen)},
    )
    return {**_zeile(zeile, jetzt), "link": _url(token, request)}


@router.delete("/{tracker_id}/presse-links/{link_id}", status_code=204)
async def link_sperren(
    tracker_id: uuid.UUID,
    link_id: uuid.UUID,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    user, org, role = ctx
    _require_admin(role)
    seite = await _laden(db, org.id, tracker_id)
    zeile = await db.get(PublicTrackerPresseLink, link_id)
    if zeile is None or zeile.tracker_id != seite.id:
        raise HTTPException(status_code=404, detail="Presse-Link nicht gefunden")
    if zeile.revoked_at is None:
        zeile.revoked_at = datetime.now(timezone.utc)
        await db.commit()
        await audit.record(
            db, LINK_GESPERRT, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="public_tracker", target_id=str(seite.id),
            detail={"link": str(zeile.id), "name": zeile.name},
        )
    return Response(status_code=204)
