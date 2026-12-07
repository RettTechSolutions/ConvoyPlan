"""Wiederherstellungspunkte aus Sicht des Org-Admins: ansehen, anlegen, zurückholen.

Die Regeln stehen in ``services/wiederherstellung.py`` (ohne Datenbank) und
``services/wiederherstellung_lauf.py`` (gegen die Datenbank); hier nur Rechte und Form.

- **Nur der Admin der Organisation**, kein Modul: das Zurückholen gelöschter Daten ist
  Grundausstattung. Nicht über MCP — die Werkzeuge löschen nichts, also holen sie auch
  nichts zurück.
- **Demo-Organisationen haben keine Punkte**; jeder Weg antwortet dieselbe 404, damit die
  Oberfläche den Reiter gar nicht erst zeigt.
- Die Plansperre (abgelaufener Plan) setzt ``get_org_context`` für die beiden ``POST`` durch,
  wie überall.
"""
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context
from app.api.guards import ROLE_ORDER
from app.database import get_db
from app.models.organization import Organization
from app.models.user import User
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import audit, wiederherstellung, wiederherstellung_lauf
from app.services.wiederherstellung import NichtMehrFehlend

router = APIRouter(prefix="/org/wiederherstellung", tags=["wiederherstellung"])


def _admin(ctx: OrgCtx) -> tuple[User, Organization]:
    user, org, rolle = ctx
    if org.is_demo:
        raise HTTPException(status_code=404, detail="Nicht gefunden")
    if ROLE_ORDER.get(rolle, -1) < ROLE_ORDER["admin"]:
        raise HTTPException(status_code=403, detail="Org-Adminrechte erforderlich")
    return user, org


class PunktResponse(BaseModel):
    id: uuid.UUID
    erstellt_at: datetime
    geprueft_at: datetime
    anlass: str
    erstellt_von_name: str | None
    anzahl_konvois: int
    anzahl_fahrzeuge: int
    groesse_bytes: int


class Auswahl(BaseModel):
    konvois: list[uuid.UUID] = []
    fahrzeuge: list[uuid.UUID] = []

    @model_validator(mode="after")
    def _mindestens_eins(self) -> "Auswahl":
        if not self.konvois and not self.fahrzeuge:
            raise ValueError("Mindestens einen Konvoi oder ein Fahrzeug wählen")
        return self


class ErgebnisResponse(BaseModel):
    konvois: int
    fahrzeuge: int
    hinweise: list[str]


def _name(user: User | None) -> str | None:
    if user is None:
        return None
    voll = " ".join(t for t in (user.first_name, user.last_name) if t)
    return voll or user.email


def _antwort(punkt: Wiederherstellungspunkt, von: User | None) -> PunktResponse:
    return PunktResponse(
        id=punkt.id,
        erstellt_at=punkt.erstellt_at,
        geprueft_at=punkt.geprueft_at,
        anlass=punkt.anlass,
        erstellt_von_name=_name(von),
        anzahl_konvois=punkt.anzahl_konvois,
        anzahl_fahrzeuge=punkt.anzahl_fahrzeuge,
        groesse_bytes=punkt.groesse_bytes,
    )


@router.get("/punkte", response_model=list[PunktResponse])
async def punkte(ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)):
    """Die Punkte der Organisation, neueste zuerst (ohne den Inhalt)."""
    _, org = _admin(ctx)
    zeilen = (await db.execute(
        select(Wiederherstellungspunkt, User)
        .outerjoin(User, User.id == Wiederherstellungspunkt.erstellt_von)
        .where(Wiederherstellungspunkt.organization_id == org.id)
        .order_by(Wiederherstellungspunkt.erstellt_at.desc())
    )).all()
    return [_antwort(p, u) for p, u in zeilen]


@router.post("/punkte", response_model=PunktResponse, status_code=status.HTTP_201_CREATED)
async def punkt_anlegen(
    request: Request, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    """Einen Punkt jetzt anlegen. Gleicher Stand wie der jüngste: 200 mit ``unveraendert``."""
    user, org = _admin(ctx)
    # Zwei gleichzeitige Klicks zählen nacheinander, sonst ginge die Grenze um eins darüber.
    await db.execute(select(Organization.id).where(Organization.id == org.id).with_for_update())
    if await wiederherstellung_lauf.manuelle_heute(db, org.id) >= wiederherstellung.MANUELL_JE_TAG:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Heute wurden schon {wiederherstellung.MANUELL_JE_TAG} Punkte von Hand "
                   "angelegt. Der nächste entsteht automatisch heute Nacht.",
        )
    punkt, neu = await wiederherstellung.punkt_anlegen(db, org, anlass="manuell", von=user)
    von = await db.get(User, punkt.erstellt_von) if punkt.erstellt_von else None
    antwort = _antwort(punkt, von)
    if neu:
        db.add(audit.eintrag(
            audit.ORG_PUNKT_ANGELEGT, request=request, actor_id=user.id, actor_email=user.email,
            org_id=org.id, target_type="wiederherstellungspunkt", target_id=str(punkt.id),
            detail={"anzahl_konvois": punkt.anzahl_konvois, "anzahl_fahrzeuge": punkt.anzahl_fahrzeuge},
        ))
    await db.commit()
    if neu:
        return antwort
    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content=jsonable_encoder({"unveraendert": True, **antwort.model_dump()}),
    )


@router.get("/punkte/{punkt_id}/fehlend")
async def fehlend(
    punkt_id: uuid.UUID, ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)
):
    """Was der Punkt hat und heute fehlt."""
    _, org = _admin(ctx)
    try:
        ergebnis = await wiederherstellung_lauf.fehlend_fuer(db, org, punkt_id)
    except LookupError as fehler:
        raise HTTPException(status_code=404, detail=str(fehler)) from fehler
    except ValueError as fehler:
        raise HTTPException(status_code=409, detail=str(fehler)) from fehler
    return {"konvois": ergebnis.konvois, "fahrzeuge": ergebnis.fahrzeuge}


@router.post("/punkte/{punkt_id}/wiederherstellen", response_model=ErgebnisResponse)
async def wiederherstellen(
    punkt_id: uuid.UUID,
    auswahl: Auswahl,
    request: Request,
    ctx: OrgCtx = Depends(get_org_context),
    db: AsyncSession = Depends(get_db),
):
    """Die gewählten Konvois und Fahrzeuge zurückholen — alles oder nichts."""
    user, org = _admin(ctx)
    try:
        ergebnis = await wiederherstellung_lauf.wiederherstellen(
            db, org, punkt_id, konvois=set(auswahl.konvois), fahrzeuge=set(auswahl.fahrzeuge),
            admin=user, request=request,
        )
    except LookupError as fehler:
        raise HTTPException(status_code=404, detail=str(fehler)) from fehler
    except NichtMehrFehlend as fehler:
        raise HTTPException(
            status_code=409,
            detail={
                "meldung": "Ein Teil der Auswahl ist nicht mehr gelöscht — bitte neu laden.",
                "ids": sorted(str(i) for i in fehler.ids),
            },
        ) from fehler
    except wiederherstellung_lauf.InzwischenGeaendert as fehler:
        raise HTTPException(status_code=409, detail=str(fehler)) from fehler
    except ValueError as fehler:
        raise HTTPException(status_code=409, detail=str(fehler)) from fehler
    return ErgebnisResponse(
        konvois=ergebnis.konvois, fahrzeuge=ergebnis.fahrzeuge, hinweise=ergebnis.hinweise
    )
