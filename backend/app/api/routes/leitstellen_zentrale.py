"""Leitstellen zwischen Instanzen: Katalog und Eingang (Hosting-Server),
Abgleich und Einreichen (selbst gehostet).

Hängt in `main.py` **vor** dem Router `leitstellen` — dessen `/{leitstelle_id}`
finge `/katalog` sonst ab. Regeln: `services/leitstellen_abgleich.py`,
Ausführung: `services/leitstellen_abgleich_lauf.py`.
"""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from geoalchemy2.shape import from_shape
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.api.routes.leitstellen import _geom_from_obj, response_for
from app.database import get_db
from app.models.leitstelle import Leitstelle
from app.models.user import User
from app.schemas.leitstelle import DistrictCode, LeistelleResponse, ZusatzKanal
from app.services import betriebsart
from app.services import leitstellen_abgleich_lauf as lauf
from app.services import leitstellen_anpassung as anpassung
from app.services.license import validate_license
from app.services.rate_limit import rate_limit

router = APIRouter(prefix="/leitstellen", tags=["leitstellen"])


def _nur_hosting() -> None:
    if not betriebsart.ist_hosting():
        raise HTTPException(status_code=404, detail="Not Found")


def _lizenziert(request: Request, instanz: str | None) -> bool:
    """Gültiger Lizenzschlüssel der anfragenden Instanz — geprüft an der Signatur,
    gebunden an die Instanzkennung, wenn der Schlüssel eine trägt."""
    schluessel = request.headers.get(lauf.KOPF_LIZENZ, "")
    if not schluessel:
        return False
    return validate_license(schluessel, instanz or "").valid


# ── Hosting-Server: Katalog ──────────────────────────────────────────────


class KatalogEintrag(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zentral_id: uuid.UUID
    aktualisiert_at: datetime
    name: str
    district_codes: list[str] | None
    geometry: dict | None
    # Nur mit Lizenz; sonst null (nicht leer — leer hieße „keine Anrufgruppe").
    anrufgruppe: str | None = None
    zusatz_kanaele: list[ZusatzKanal] | None = None


class Einreichungsstand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    herkunft_id: uuid.UUID
    status: str
    hinweis: str | None = None
    zentral_id: uuid.UUID | None = None


class Katalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lizenziert: bool
    leitstellen: list[KatalogEintrag]
    einreichungen: list[Einreichungsstand] = []


@router.get(
    "/katalog",
    response_model=Katalog,
    dependencies=[Depends(rate_limit("leitstellen_katalog", max_attempts=120, window_seconds=3600))],
)
async def katalog(request: Request, db: AsyncSession = Depends(get_db)):
    """Alle globalen Leitstellen für den Abgleich selbst gehosteter Instanzen.

    Name und Gebiet für jede Instanz (amtliche Grenzen, frei). Anrufgruppe und
    Rufgruppen nur mit gültigem Lizenzschlüssel — Rufgruppenpläne sind
    vielerorts nur für den Dienstgebrauch, und der Vertrag ist der Schutz.
    Mit Lizenz dazu der Stand der eigenen Einreichungen.
    """
    _nur_hosting()
    instanz = request.headers.get(lauf.KOPF_INSTANZ, "")[:64] or None
    lizenziert = _lizenziert(request, instanz)
    zeilen = (await db.execute(
        select(Leitstelle).where(Leitstelle.status == "global", Leitstelle.org_id.is_(None)).order_by(Leitstelle.name)
    )).scalars().all()
    eintraege = [
        KatalogEintrag(
            zentral_id=ls.id,
            aktualisiert_at=ls.aktualisiert_at,
            name=ls.name,
            district_codes=ls.district_codes,
            geometry=lauf._geojson(ls.geometry),
            anrufgruppe=ls.anrufgruppe if lizenziert else None,
            zusatz_kanaele=[ZusatzKanal(**k) for k in (ls.zusatz_kanaele or [])] if lizenziert else None,
        )
        for ls in zeilen
    ]
    staende: list[Einreichungsstand] = []
    if lizenziert and instanz:
        for ls in (await db.execute(
            select(Leitstelle).where(Leitstelle.herkunft_instanz == instanz)
        )).scalars().all():
            staende.append(Einreichungsstand(
                herkunft_id=ls.herkunft_id,
                status=ls.status,
                hinweis=ls.review_note if ls.status == "rejected" else None,
                zentral_id=ls.id if ls.status == "global" else ls.basis_id,
            ))
    return Katalog(lizenziert=lizenziert, leitstellen=eintraege, einreichungen=staende)


# ── Hosting-Server: Eingang ──────────────────────────────────────────────


class LeitstelleEingang(BaseModel):
    """Vertrag mit selbst gehosteten Instanzen — nur hinzufügen, nie umbenennen."""
    model_config = ConfigDict(extra="forbid")
    instanz: str = Field(min_length=1, max_length=64)
    instanz_url: str | None = Field(default=None, max_length=255)
    id: uuid.UUID
    zentral_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=100)
    anrufgruppe: str = Field(default="", max_length=50)
    zusatz_kanaele: list[ZusatzKanal] = Field(default=[], max_length=30)
    district_codes: list[DistrictCode] | None = Field(default=None, max_length=200)
    geometry: dict | None = None


class EingangAntwort(BaseModel):
    id: uuid.UUID
    status: str


@router.post(
    "/eingang",
    response_model=EingangAntwort,
    status_code=201,
    dependencies=[Depends(rate_limit("leitstellen_eingang", max_attempts=60, window_seconds=3600, count_attempts=True))],
)
async def eingang(data: LeitstelleEingang, request: Request, db: AsyncSession = Depends(get_db)):
    """Eine Leitstelle einer selbst gehosteten Instanz als Vorschlag annehmen.

    Nur mit gültiger Lizenz (Entscheidung des Herstellers, hält Spam fern). Mit
    `zentral_id` ein Änderungsvorschlag zu einer globalen Leitstelle — dieselbe
    Prüfung und Übernahme wie bei den Anpassungen der Organisationen. Wiederholbar:
    dieselbe Instanz und Kennung ersetzt den offenen oder abgelehnten Vorschlag.
    """
    _nur_hosting()
    if not _lizenziert(request, data.instanz):
        raise HTTPException(status_code=403, detail="Einreichen nur mit gültiger Lizenz")
    geom = None
    if data.geometry is not None:
        form = _geom_from_obj(data.geometry)
        if form is None or form.is_empty:
            raise HTTPException(status_code=422, detail="Fläche ist kein gültiges Polygon")
        geom = from_shape(form, srid=4326)

    basis = None
    if data.zentral_id:
        basis = await db.get(Leitstelle, data.zentral_id)
        if basis is None or basis.status != "global" or basis.org_id is not None:
            basis = None  # zentral inzwischen entfernt: als neue Leitstelle prüfen

    vorhanden = (await db.execute(
        select(Leitstelle).where(Leitstelle.herkunft_instanz == data.instanz, Leitstelle.herkunft_id == data.id)
    )).scalar_one_or_none()
    if vorhanden is not None and vorhanden.status == "global":
        # Die früher eingereichte ist inzwischen zentral; was jetzt kommt, ist eine
        # Änderung an ihr. Die Herkunft gibt sie dafür ab.
        vorhanden.herkunft_instanz = vorhanden.herkunft_id = None
        await db.flush()
        vorhanden = None

    ls = vorhanden or Leitstelle(org_id=None, herkunft_instanz=data.instanz, herkunft_id=data.id)
    ls.status = "pending"
    ls.review_note = None
    ls.herkunft_url = data.instanz_url
    ls.name = data.name.strip()
    ls.anrufgruppe = data.anrufgruppe.strip()
    ls.zusatz_kanaele = [k.model_dump() for k in data.zusatz_kanaele]
    ls.district_codes = data.district_codes
    ls.geometry = geom
    ls.basis_id = basis.id if basis else None
    ls.basis_stand = basis.aktualisiert_at if basis else None
    anpassung.geaendert(ls)
    if vorhanden is None:
        db.add(ls)
    await db.commit()
    await db.refresh(ls)
    return EingangAntwort(id=ls.id, status=ls.status)


# ── Selbst gehostet: Abgleich ────────────────────────────────────────────


class AbgleichStatus(BaseModel):
    aktiv: bool
    zentrale: str | None
    ergebnis: dict | None


@router.get("/abgleich", response_model=AbgleichStatus)
async def abgleich_status(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    return AbgleichStatus(aktiv=lauf.ist_aktiv(), zentrale=lauf.basis(), ergebnis=await lauf.letztes_ergebnis(db))


@router.post("/abgleich", response_model=AbgleichStatus)
async def abgleich_starten(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    """„Zentralen Stand holen": ein Abgleich jetzt."""
    if not lauf.ist_aktiv():
        raise HTTPException(status_code=409, detail="Kein Abgleich: kein zentraler Server eingestellt oder dies ist er selbst")
    ergebnis = await lauf.abgleichen(db)
    return AbgleichStatus(aktiv=True, zentrale=lauf.basis(), ergebnis=ergebnis)


async def _verknuepfte(db: AsyncSession, leitstelle_id: uuid.UUID) -> Leitstelle:
    ls = await db.get(Leitstelle, leitstelle_id)
    if ls is None or ls.zentral_id is None:
        raise HTTPException(status_code=404, detail="Keine zentral verknüpfte Leitstelle")
    return ls


@router.post("/{leitstelle_id}/zentral-uebernehmen", response_model=AbgleichStatus)
async def zentral_uebernehmen(
    leitstelle_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin),
):
    """Konflikt auflösen: den zentralen Stand übernehmen, eigene Änderungen verwerfen."""
    await _verknuepfte(db, leitstelle_id)
    ergebnis = await lauf.abgleichen(db, erzwingen={leitstelle_id})
    if ergebnis.get("fehler"):
        raise HTTPException(status_code=502, detail=ergebnis["fehler"])
    return AbgleichStatus(aktiv=True, zentrale=lauf.basis(), ergebnis=ergebnis)


@router.post("/{leitstelle_id}/zentral-behalten", response_model=AbgleichStatus)
async def zentral_behalten(
    leitstelle_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin),
):
    """Konflikt auflösen: eigenen Stand behalten. Ein späterer zentraler Stand meldet sich wieder."""
    ls = await _verknuepfte(db, leitstelle_id)
    try:
        await lauf.konflikt_behalten(db, ls)
    except lauf.AbgleichFehler as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return AbgleichStatus(aktiv=lauf.ist_aktiv(), zentrale=lauf.basis(), ergebnis=await lauf.letztes_ergebnis(db))


@router.post("/{leitstelle_id}/zentral-einreichen", response_model=LeistelleResponse)
async def zentral_einreichen(
    leitstelle_id: uuid.UUID, db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin),
):
    """Eine globale Leitstelle dieser Instanz beim Hersteller einreichen (nur mit Lizenz)."""
    if not lauf.ist_aktiv():
        raise HTTPException(status_code=409, detail="Kein zentraler Server eingestellt")
    ls = await db.get(Leitstelle, leitstelle_id)
    if ls is None:
        raise HTTPException(status_code=404, detail="Leitstelle not found")
    if ls.status != "global" or ls.org_id is not None:
        raise HTTPException(status_code=409, detail="Nur globale Leitstellen lassen sich einreichen")
    try:
        await lauf.einreichen(db, ls)
    except lauf.AbgleichFehler as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    await db.refresh(ls)
    return await response_for(db, ls)
