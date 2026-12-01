"""Org-scoped Leitstellen management.

An organization sees global Leitstellen (approved / superadmin-managed) plus its
own. Org admins can create org-local Leitstellen, edit/delete their own, and
submit them as proposals to become global (reviewed by the superadmin).

Globale Leitstellen kann eine Organisation für sich **anpassen**
(`POST /{id}/anpassen`): Die Anpassung verdeckt die globale nur für sie und
lässt sich als Änderungsvorschlag einreichen. Löschen der Anpassung heißt
„zurück zum zentralen Stand". Regeln: app/services/leitstellen_anpassung.py.

Liste und Übersichtskarte zeigen nur Leitstellen im Kartengebiet der
Organisation (``services/kartengebiet.leitstellen_filter``) — eigene immer.
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from geoalchemy2.shape import from_shape
from sqlalchemy import select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import ROLE_ORDER
from app.database import get_db
from app.models.leitstelle import Leitstelle
from app.schemas.leitstelle import (
    LeistelleAnpassen, LeistelleCreate, LeistelleUpdate,
    LeistelleResponse, LeistelleDetailResponse,
)
from app.api.routes.leitstellen import (
    response_for, detail_for, responses_for,
    geojson_feature_collection, org_name_map, _apply_update, _read_boundary_file,
)
from app.services import kartengebiet
from app.services import leitstellen_anpassung as anpassung

router = APIRouter(prefix="/org/leitstellen", tags=["leitstellen"])


def _require_admin(role: str) -> None:
    if ROLE_ORDER.get(role, -1) < ROLE_ORDER["admin"]:
        raise HTTPException(status_code=403, detail="Org-Adminrechte erforderlich")


def _visible_filter(org_id: uuid.UUID):
    # Globale (ohne die selbst angepassten) plus die eigenen.
    return anpassung.sichtbar(org_id)


async def _get_visible(db: AsyncSession, leitstelle_id: uuid.UUID, org_id: uuid.UUID) -> Leitstelle:
    result = await db.execute(
        select(Leitstelle).where(Leitstelle.id == leitstelle_id, _visible_filter(org_id))
    )
    ls = result.scalar_one_or_none()
    if not ls:
        raise HTTPException(status_code=404, detail="Leitstelle not found")
    return ls


def _ensure_owned(ls: Leitstelle, org_id: uuid.UUID) -> None:
    if ls.org_id != org_id:
        raise HTTPException(status_code=403, detail="Globale Leitstellen können nur vom Superadmin bearbeitet werden")


async def _im_kartengebiet(db: AsyncSession, org_id: uuid.UUID):
    """Zusatzbedingung für Liste und Karte: nur Leitstellen im Kartengebiet der
    Organisation (``services/kartengebiet.py``). Uneingeschränkt oder gerade
    nicht bestimmbar: keine — eine Liste fehlt nicht, nur weil Geofabrik hakt."""
    try:
        gebiet = await kartengebiet.gebiet_fuer_org(db, org_id)
    except kartengebiet.KartengebietUnbekannt:
        return true()
    return true() if gebiet is None else kartengebiet.leitstellen_filter(gebiet, org_id)


@router.get("/", response_model=list[LeistelleResponse])
async def list_leitstellen(
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, _role = ctx
    result = await db.execute(
        select(Leitstelle)
        .where(_visible_filter(org.id), await _im_kartengebiet(db, org.id))
        .order_by(Leitstelle.name)
    )
    return await responses_for(db, list(result.scalars().all()))


@router.get("/geojson")
async def leitstellen_geojson(
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, _role = ctx
    result = await db.execute(
        select(Leitstelle).where(
            _visible_filter(org.id), Leitstelle.geometry.isnot(None),
            await _im_kartengebiet(db, org.id),
        )
    )
    items = list(result.scalars().all())
    names = await org_name_map(db, {ls.org_id for ls in items})
    return geojson_feature_collection(items, names)


@router.get("/{leitstelle_id}", response_model=LeistelleDetailResponse)
async def get_leitstelle(
    leitstelle_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, _role = ctx
    ls = await _get_visible(db, leitstelle_id, org.id)
    return await detail_for(db, ls)


@router.post("/", response_model=LeistelleResponse, status_code=201)
async def create_leitstelle(
    data: LeistelleCreate,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    ls = Leitstelle(
        name=data.name,
        anrufgruppe=data.anrufgruppe,
        zusatz_kanaele=[k.model_dump() for k in data.zusatz_kanaele],
        district_codes=data.district_codes,
        org_id=org.id,
        status="local",
    )
    db.add(ls)
    await db.commit()
    await db.refresh(ls)
    return await response_for(db, ls)


@router.put("/{leitstelle_id}", response_model=LeistelleResponse)
async def update_leitstelle(
    leitstelle_id: uuid.UUID,
    data: LeistelleUpdate,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    ls = await _get_visible(db, leitstelle_id, org.id)
    _ensure_owned(ls, org.id)
    _apply_update(ls, data)
    await db.commit()
    await db.refresh(ls)
    return await response_for(db, ls)


@router.delete("/{leitstelle_id}", status_code=204)
async def delete_leitstelle(
    leitstelle_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    ls = await _get_visible(db, leitstelle_id, org.id)
    _ensure_owned(ls, org.id)
    await db.delete(ls)
    await db.commit()


@router.post("/{leitstelle_id}/submit", response_model=LeistelleResponse)
async def submit_leitstelle(
    leitstelle_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Die org-eigene Leitstelle als Vorschlag zur globalen Freigabe einreichen."""
    _, org, role = ctx
    _require_admin(role)
    ls = await _get_visible(db, leitstelle_id, org.id)
    _ensure_owned(ls, org.id)
    if ls.status not in ("local", "rejected"):
        raise HTTPException(status_code=409, detail="Leitstelle wurde bereits eingereicht")
    _einreichen(ls, org.id)
    await db.commit()
    await db.refresh(ls)
    return await response_for(db, ls)


def _einreichen(ls: Leitstelle, org_id: uuid.UUID) -> None:
    ls.status = "pending"
    ls.proposed_by_org_id = org_id
    ls.review_note = None


@router.post("/{leitstelle_id}/anpassen", response_model=LeistelleResponse, status_code=201)
async def anpassen(
    leitstelle_id: uuid.UUID,
    data: LeistelleAnpassen,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Eine globale Leitstelle für die eigene Organisation anpassen.

    Legt eine org-eigene Fassung an, die die globale für diese Organisation
    verdeckt, übernimmt die mitgeschickten Änderungen und reicht sie mit
    `einreichen` gleich als Änderungsvorschlag ein. Gibt es schon eine
    Anpassung, ist das ein 409 — bearbeitet wird dann sie.
    """
    _, org, role = ctx
    _require_admin(role)
    basis = await _get_visible(db, leitstelle_id, org.id)
    if basis.status != "global":
        raise HTTPException(status_code=409, detail="Nur globale Leitstellen lassen sich anpassen")
    ls = anpassung.kopie(basis, org.id)
    _apply_update(ls, data)
    if data.einreichen:
        _einreichen(ls, org.id)
    db.add(ls)
    try:
        await db.commit()
    except IntegrityError:
        # Zwei gleichzeitige Klicks — die Sichtbarkeitsprüfung oben ließ beide durch.
        await db.rollback()
        raise HTTPException(status_code=409, detail="Diese Leitstelle wurde bereits angepasst")
    await db.refresh(ls)
    return await response_for(db, ls)


@router.delete("/{leitstelle_id}/boundary", response_model=LeistelleDetailResponse)
async def remove_boundary(
    leitstelle_id: uuid.UUID,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Zuständigkeitsgebiet der eigenen Leitstelle (oder Anpassung) entfernen."""
    _, org, role = ctx
    _require_admin(role)
    ls = await _get_visible(db, leitstelle_id, org.id)
    _ensure_owned(ls, org.id)
    anpassung.gebiet_entfernen(ls)
    await db.commit()
    await db.refresh(ls)
    return await detail_for(db, ls)


@router.post("/{leitstelle_id}/boundary", response_model=LeistelleDetailResponse)
async def import_boundary(
    leitstelle_id: uuid.UUID,
    file: UploadFile = File(...),
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    _, org, role = ctx
    _require_admin(role)
    ls = await _get_visible(db, leitstelle_id, org.id)
    _ensure_owned(ls, org.id)
    poly = await _read_boundary_file(file)
    ls.geometry = from_shape(poly, srid=4326)
    anpassung.geaendert(ls)
    await db.commit()
    await db.refresh(ls)
    return await detail_for(db, ls)
