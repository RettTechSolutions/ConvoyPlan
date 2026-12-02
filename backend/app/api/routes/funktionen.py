"""Welche Betreiberfunktionen diese Instanz zeigt — für Portal und Org-Admin.

Die Regel steht in `services/saas_funktionen.py`; das Frontend fragt hier, statt
die Betriebsart oder die Zahl der Organisationen selbst zu kennen.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgCtx, get_org_context, require_superadmin
from app.database import get_db
from app.models.user import User
from app.services import saas_funktionen

admin_router = APIRouter(prefix="/admin/funktionen", tags=["admin"])
org_router = APIRouter(prefix="/org/funktionen", tags=["organizations"])


class FunktionenAntwort(BaseModel):
    betriebsart: str
    plaene: bool
    module: bool
    kartengebiet: bool


@admin_router.get("", response_model=FunktionenAntwort)
async def fuer_portal(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    return FunktionenAntwort(**(await saas_funktionen.stand(db)).__dict__)


class OrgFunktionen(BaseModel):
    """Was der Org-Admin von den Betreiberfunktionen sieht — ohne Betriebsart."""
    plaene: bool
    module: bool
    kartengebiet: bool


@org_router.get("", response_model=OrgFunktionen)
async def fuer_org(ctx: OrgCtx = Depends(get_org_context), db: AsyncSession = Depends(get_db)):
    f = await saas_funktionen.stand(db)
    return OrgFunktionen(plaene=f.plaene, module=f.module, kartengebiet=f.kartengebiet)
