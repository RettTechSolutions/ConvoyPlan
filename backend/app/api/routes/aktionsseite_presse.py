"""Org-Admin: Presse-Links der Aktionsseiten anlegen, auflisten, sperren.

Der Link steht nur in der Antwort auf das Anlegen im Klartext. Wie die übrigen
Aktionsseiten nur für Org-Admins und nur mit freigegebenem Modul. Der Router
muss **vor** ``aktionsseite.org_router`` eingehängt sein (siehe
``aktionsseite_telegram``).

Dazu ``public_router`` (``/api/presse/{token}``): die Ansicht der Presse ohne
Konto. Jede Route prüft das Token frisch (``presse.gueltig``) und lädt alles
über die ``tracker_id`` des Links — eine fremde Kennung ist 404, nie 403.
"""
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import OrgCtx, get_org_context, require_modul
from app.api.routes.aktionsseite import _laden, _require_admin
from app.api.routes.aktionsseite_telegram import (
    BeitragAenderung,
    BeitragZeile,
    OrtAenderung,
    StreckeZumBeitrag,
    beitraege_laden,
    bild_antwort,
    geraet_des_beitrags_sperren,
    korrigieren,
    strecke_antwort,
    video_antwort,
    zeilen,
)
from app.config import settings
from app.database import get_db
from app.models.public_tracker import (
    PublicTrackerConvoy,
    PublicTrackerPost,
    PublicTrackerPresseLink,
)
from app.services import aktionsseite_foto_link as foto
from app.services import aktionsseite_freigabe as freigabe
from app.services import aktionsseite_korrektur as korrektur
from app.services import aktionsseite_presse as presse
from app.services import audit, org_module
from app.services.email import is_smtp_configured
from app.services.email_plausibel import statisch_pruefen
from app.services.rate_limit import rate_limit, register_failure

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


def _basis_url(request: Request) -> str:
    base = settings.app_base_url.rstrip("/") if settings.app_base_url else ""
    return base or f"{request.url.scheme}://{request.url.netloc}"


def _url(token: str, request: Request) -> str:
    return f"{_basis_url(request)}/presse/{token}"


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


# ── Öffentlich: die Ansicht der Presse ─────────────────────────────────────

_TOKEN_IM_PFAD = re.compile(r"(/api/presse/)[^/?\s\"]+")


class _TokenSchwaerzen(logging.Filter):
    """uvicorn schreibt den Pfad ins Zugriffslog — bei den Presse-Routen steht
    dort das Token. Es wird durch ``…`` ersetzt, bevor die Zeile ausgegeben wird."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _TOKEN_IM_PFAD.sub(r"\1…", a) if isinstance(a, str) else a for a in record.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(_TokenSchwaerzen())


class _PresseRoute(APIRoute):
    """Setzt auf **jede** Antwort — auch Fehler — die Kopfzeilen, die eine
    Seite mit unveröffentlichten Fotos braucht: nichts zwischenspeichern, keine
    Herkunft weitergeben, nicht in Suchmaschinen."""

    KOPF = {
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Robots-Tag": "noindex",
    }

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                antwort = await original(request)
            except HTTPException as e:
                e.headers = {**self.KOPF, **(e.headers or {})}
                raise
            except RequestValidationError as e:
                antwort = await request_validation_exception_handler(request, e)
            for k, v in self.KOPF.items():
                antwort.headers.setdefault(k, v)
            return antwort

        return handler


public_router = APIRouter(
    prefix="/presse",
    tags=["aktionsseite"],
    route_class=_PresseRoute,
    dependencies=[Depends(rate_limit("presse", 20, 300))],
)


class PresseKonvoi(BaseModel):
    id: uuid.UUID
    display_name: str
    color: str | None
    # Ein Foto-Link dieses Konvois nimmt von neuen Geräten nichts mehr an, bis
    # hier aufgeräumt ist.
    voll: bool


class PresseSeite(BaseModel):
    title: str
    link_name: str
    expires_at: datetime
    konvois: list[PresseKonvoi]
    wartend: int


async def _link(request: Request, db: AsyncSession, token: str):
    """Link und Seite — sonst 404 und ein Fehlversuch für diese Adresse.
    Das Token wird nirgends geloggt."""
    treffer = await presse.gueltig(db, token, datetime.now(timezone.utc))
    if treffer is None:
        register_failure(request, "presse")
        raise HTTPException(status_code=404, detail="Link nicht gefunden")
    return treffer


@public_router.get("/{token}", response_model=PresseSeite)
async def presse_seite(token: str, request: Request, db: AsyncSession = Depends(get_db)):
    link, seite = await _link(request, db, token)
    konvois = (await db.execute(
        select(PublicTrackerConvoy)
        .where(PublicTrackerConvoy.tracker_id == seite.id)
        .order_by(PublicTrackerConvoy.position)
    )).scalars().all()
    wartend = (await db.execute(
        select(func.count()).select_from(PublicTrackerPost).where(
            PublicTrackerPost.tracker_id == seite.id, PublicTrackerPost.status == "wartet"
        )
    )).scalar_one()
    voll = await foto.volle_konvois(db, seite.id, datetime.now(timezone.utc))
    return {
        "title": seite.title,
        "link_name": link.name,
        "expires_at": link.expires_at,
        "konvois": [
            {
                "id": k.convoy_id, "display_name": k.display_name, "color": k.color,
                "voll": k.convoy_id in voll,
            }
            for k in konvois
        ],
        "wartend": wartend,
    }


@public_router.get("/{token}/beitraege", response_model=list[BeitragZeile])
async def presse_beitraege(
    token: str, request: Request, status: str | None = None, db: AsyncSession = Depends(get_db)
):
    _, seite = await _link(request, db, token)
    return await beitraege_laden(db, seite.id, status, fuer_presse=True)


@public_router.get("/{token}/bilder/{photo_id}/{groesse}.webp")
async def presse_bild(
    token: str,
    photo_id: uuid.UUID,
    groesse: Literal["gross", "klein"],
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    _, seite = await _link(request, db, token)
    return await bild_antwort(db, seite.id, photo_id, groesse, "private, max-age=300")


@public_router.get("/{token}/videos/{video_id}.mp4")
async def presse_video(
    token: str, video_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db)
):
    _, seite = await _link(request, db, token)
    return await video_antwort(db, seite.id, video_id, "private, max-age=300")


@public_router.put("/{token}/beitraege/{post_id}", response_model=BeitragZeile)
async def presse_beitrag_aendern(
    token: str,
    post_id: uuid.UUID,
    data: BeitragAenderung,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Dieselben Übergänge wie im Admin und in Telegram, vermerkt den Link."""
    link, seite = await _link(request, db, token)
    post = (await db.execute(
        select(PublicTrackerPost)
        .where(PublicTrackerPost.id == post_id, PublicTrackerPost.tracker_id == seite.id)
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .with_for_update(of=PublicTrackerPost)  # siehe ``freigabe.aendern``
    )).scalar_one_or_none()
    if post is None:
        raise HTTPException(status_code=404, detail="Beitrag nicht gefunden")
    jetzt = datetime.now(timezone.utc)
    felder = data.model_fields_set
    link_id, link_name = link.id, link.name
    try:
        ereignisse = freigabe.aendern(
            post, seite,
            aktion=data.aktion,
            text_public=data.text_public if "text_public" in felder else freigabe.LEER,
            not_before=data.not_before if "not_before" in felder else freigabe.LEER,
            wer=freigabe.Pruefer(presse_link_id=link_id),
            jetzt=jetzt,
        )
    except freigabe.FreigabeFehler as e:
        raise HTTPException(status_code=e.status, detail=e.detail) from e
    org_id, slug = seite.organization_id, seite.slug
    await db.commit()
    for aktion, detail in ereignisse:
        await audit.record(
            db, aktion, request=request, actor_id=None, actor_email=None,
            org_id=org_id, target_type="aktionsseite_beitrag", target_id=str(post.id),
            detail={**detail, "presse_link": link_name, "presse_link_id": str(link_id)},
        )
    await freigabe.nachziehen(db, org_id, slug, post, jetzt)
    return (await zeilen(db, [post], fuer_presse=True))[0]


@public_router.get("/{token}/beitraege/{post_id}/strecke", response_model=StreckeZumBeitrag)
async def presse_beitrag_strecke(
    token: str, post_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db)
):
    """Die echte Strecke bis jetzt: Der Link zeigt damit, wo der Konvoi ist."""
    _, seite = await _link(request, db, token)
    return await strecke_antwort(db, seite, post_id)


@public_router.put("/{token}/beitraege/{post_id}/ort", response_model=BeitragZeile)
async def presse_beitrag_ort(
    token: str,
    post_id: uuid.UUID,
    data: OrtAenderung,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    link, seite = await _link(request, db, token)
    zusatz = {"presse_link": link.name, "presse_link_id": str(link.id)}
    return await korrigieren(
        db, request, seite,
        korrektur.ort_setzen(db, seite, post_id, data.lat, data.lon, datetime.now(timezone.utc)),
        zusatz=zusatz,
    )


@public_router.delete("/{token}/beitraege/{post_id}/bilder/{photo_id}", response_model=BeitragZeile)
async def presse_bild_loeschen(
    token: str,
    post_id: uuid.UUID,
    photo_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    link, seite = await _link(request, db, token)
    zusatz = {"presse_link": link.name, "presse_link_id": str(link.id)}
    return await korrigieren(
        db, request, seite,
        korrektur.bild_loeschen(db, seite, post_id, photo_id, datetime.now(timezone.utc)),
        zusatz=zusatz,
    )


@public_router.post("/{token}/beitraege/{post_id}/geraet-sperre", status_code=204)
async def presse_geraet_sperren(
    token: str, post_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db)
):
    """Von diesem Telefon nichts mehr. Entsperren kann nur der Org-Admin."""
    link, seite = await _link(request, db, token)
    await geraet_des_beitrags_sperren(
        db, request, seite, post_id, wer=freigabe.Pruefer(presse_link_id=link.id),
        zusatz={"presse_link": link.name, "presse_link_id": str(link.id)},
    )
    return Response(status_code=204)
