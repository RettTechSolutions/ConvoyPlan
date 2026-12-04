"""Kartengebiet je Organisation: Freigabe durch den Betreiber, Anzeige für die Org.

Regeln in ``services/kartengebiet.py``. Zwei Router wie bei den Modulen, dazu
``durchsetzen`` — die eine Stelle, an der Routenberechnung und das Setzen von
Punkten (Start, Ziel, Wegpunkte) das Gebiet prüfen.
"""
import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context, require_superadmin
from app.database import get_db
from app.models.kartengebiet import KartengebietUmriss
from app.models.organization import Organization
from app.models.user import User
from app.services import audit, betriebsart, geofabrik, saas_funktionen
from app.services import kartengebiet as kg

logger = logging.getLogger(__name__)

# Wie die Module: Hosting-Server oder mehr als eine Organisation (services/saas_funktionen.py).
admin_router = APIRouter(
    prefix="/admin/kartengebiete", tags=["kartengebiet"], dependencies=[Depends(saas_funktionen.nur_verwaltung_je_org)]
)
org_router = APIRouter(prefix="/org/kartengebiet", tags=["kartengebiet"])


# ── Durchsetzen ──────────────────────────────────────────────────────────


async def durchsetzen(
    db: AsyncSession,
    org_id: uuid.UUID,
    punkte: list[tuple[str, float, float]],
    *,
    streng: bool,
) -> kg.Gebiet | None:
    """Prüft ``(bezeichnung, lat, lon)`` gegen das Gebiet der Organisation.

    422, wenn ein Punkt außerhalb liegt. ``streng`` (Routenberechnung): ist das
    Gebiet nicht zu bestimmen, 503 statt einer ungeprüften Route. Sonst
    (Wegpunkt setzen) wird durchgelassen — verbindlich ist die Berechnung.
    Rückgabe: das Gebiet, None = uneingeschränkt."""
    try:
        gebiet = await kg.gebiet_fuer_org(db, org_id)
    except kg.KartengebietUnbekannt as exc:
        if streng:
            logger.warning("Kartengebiet für %s nicht bestimmbar: %s", org_id, exc)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "Das Kartengebiet dieser Organisation kann gerade nicht geprüft werden "
                "(Ländergrenzen von Geofabrik nicht abrufbar). Bitte später erneut versuchen.",
            ) from exc
        logger.info("Kartengebiet für %s nicht bestimmbar, Punkt durchgelassen: %s", org_id, exc)
        return None
    if gebiet is None:
        return None
    raus = kg.ausserhalb(gebiet, punkte)
    if raus:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, kg.ausserhalb_text(raus, gebiet))
    return gebiet


# ── Antworten ────────────────────────────────────────────────────────────


class LandEintrag(BaseModel):
    pfad: str
    name: str


class KartengebietStand(BaseModel):
    # None = ganze geladene Region.
    laender: list[LandEintrag] | None
    # Ob der Betreiber entschieden hat; sonst gilt der Standard der Betriebsart.
    entschieden: bool


class AdminKartengebietZeile(KartengebietStand):
    organization_id: uuid.UUID
    is_demo: bool


class Auswahl(BaseModel):
    laender: list[LandEintrag]
    standard: list[LandEintrag] | None
    betriebsart: str


class Setzen(BaseModel):
    # None = ganze Region; leer ist nicht erlaubt (dann ginge gar nichts).
    laender: list[str] | None = Field(default=None)
    # True = Entscheidung löschen, zurück auf den Standard.
    standard: bool = False


async def _namen(db: AsyncSession) -> dict[str, str]:
    return dict((await db.execute(select(KartengebietUmriss.pfad, KartengebietUmriss.name))).all())


def _eintraege(pfade: tuple[str, ...] | None, namen: dict[str, str]) -> list[LandEintrag] | None:
    if pfade is None:
        return None
    return [LandEintrag(pfad=p, name=namen.get(p) or kg.name_fuer(p)) for p in pfade]


# ── Betreiber ────────────────────────────────────────────────────────────


@admin_router.get("/auswahl", response_model=Auswahl)
async def auswahl(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
) -> Auswahl:
    """Die Länder der geladenen Region, die sich freischalten lassen.

    Holt dafür den Geofabrik-Index und legt die Umrisse dieser Länder gleich
    ab — danach braucht keine Prüfung mehr Geofabrik."""
    from app.api.routes.region import _active_region_paths

    try:
        features = await geofabrik.index_features()
    except ConnectionError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    pfade = set(_active_region_paths())
    region = []
    for f in features:
        props = f.get("properties") if isinstance(f, dict) else None
        urls = props.get("urls") if isinstance(props, dict) else None
        pbf = urls.get("pbf") if isinstance(urls, dict) else None
        if isinstance(pbf, str) and geofabrik.path_from_pbf_url(pbf) in pfade and f.get("geometry"):
            region.append(f["geometry"])
    laender = kg.laender_im_index(features, geofabrik.path_from_pbf_url)
    waehlbar = await asyncio.to_thread(kg.auswaehlbar, laender, region)
    await kg.umrisse_ablegen(db, waehlbar)
    await db.commit()
    std = kg.standard()
    return Auswahl(
        laender=[LandEintrag(pfad=land.pfad, name=land.name) for land in waehlbar],
        standard=_eintraege(std, {land.pfad: land.name for land in waehlbar}),
        betriebsart=betriebsart.aktuell(),
    )


@admin_router.get("/organizations", response_model=list[AdminKartengebietZeile])
async def liste(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
) -> list[AdminKartengebietZeile]:
    orgs = (await db.execute(select(Organization).order_by(Organization.name))).scalars().all()
    stand = await kg.fuer_orgs(db, [o.id for o in orgs])
    from app.models.kartengebiet import OrganizationKartengebiet

    entschieden = set(
        (await db.execute(select(OrganizationKartengebiet.organization_id))).scalars()
    )
    namen = await _namen(db)
    return [
        AdminKartengebietZeile(
            organization_id=o.id,
            is_demo=o.is_demo,
            laender=_eintraege(stand[o.id], namen),
            entschieden=o.id in entschieden,
        )
        for o in orgs
    ]


@admin_router.put("/organizations/{org_id}", response_model=AdminKartengebietZeile)
async def setzen(
    org_id: uuid.UUID,
    daten: Setzen,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
) -> AdminKartengebietZeile:
    """Länder freischalten. ``laender: null`` = ganze Region, ``standard: true``
    = zurück auf den Standard der Betriebsart."""
    org = await db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation nicht gefunden")
    if daten.standard:
        await kg.zuruecksetzen(db, org_id)
    else:
        if daten.laender is not None:
            if not daten.laender:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "Mindestens ein Land freischalten — ohne Land ließe sich nichts planen.",
                )
            bekannt = set(await _namen(db))
            unbekannt = sorted(set(daten.laender) - bekannt)
            if unbekannt:
                # Nur Länder, deren Umriss vorliegt (aus der Auswahl): sonst
                # schlüge jede Berechnung danach mit 503 fehl.
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    f"Unbekanntes Land: {', '.join(unbekannt)}. Erst die Auswahl laden.",
                )
        await kg.setzen(db, org_id, daten.laender, actor_id=current.id)
    await db.commit()
    await audit.record(
        db, audit.ORG_KARTENGEBIET_SET, request=request, actor_id=current.id,
        actor_email=current.email, org_id=org_id, target_type="organization",
        target_id=org_id,
        detail={"standard": True} if daten.standard else {"laender": daten.laender},
    )
    stand = await kg.fuer_org(db, org_id)
    return AdminKartengebietZeile(
        organization_id=org.id,
        is_demo=org.is_demo,
        laender=_eintraege(stand, await _namen(db)),
        entschieden=await kg.entschieden(db, org_id),
    )


# ── Organisation ─────────────────────────────────────────────────────────


class OrgKartengebiet(KartengebietStand):
    # GeoJSON-Feature (MultiPolygon) für die Kartenmaske; None = ganze Region
    # (dann gilt der Regionsumriss) oder nicht bestimmbar.
    umriss: dict | None = None


@org_router.get("", response_model=OrgKartengebiet)
async def eigenes(
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
) -> OrgKartengebiet:
    _user, org, _role = ctx
    pfade = await kg.fuer_org(db, org.id)
    umriss = None
    if pfade is not None:
        try:
            g = await kg.gebiet(db, pfade)
            umriss = {"type": "Feature", "properties": {"name": g.namen_text()}, "geometry": g.umriss}
        except kg.KartengebietUnbekannt:
            umriss = None
    return OrgKartengebiet(
        laender=_eintraege(pfade, await _namen(db)),
        entschieden=await kg.entschieden(db, org.id),
        umriss=umriss,
    )
