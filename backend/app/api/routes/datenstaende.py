"""Datenstände: signierte Auslieferung an Instanzen, Veröffentlichen im Portal.

Nur auf dem Hosting-Server (sonst 404). Regeln: `services/datenstand.py`,
Ablage: `services/datenstand_ablage.py`, Lizenzprüfung und Protokoll:
`services/datenbezug.py` — derselbe Weg wie der Katalog.
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.config import settings
from app.database import get_db
from app.models.datenstand import Datenstand
from app.models.user import User
from app.services import audit, betriebsart, datenbezug, datensaetze
from app.services import datenstand as ds
from app.services import datenstand_ablage as ablage
from app.services import leitstellen_abgleich_lauf as lauf
from app.services.rate_limit import rate_limit

router = APIRouter(prefix="/daten", tags=["daten"])
admin_router = APIRouter(prefix="/admin/datenstaende", tags=["admin"])


def _pruefen(datensatz: str) -> datensaetze.Datensatz:
    d = datensaetze.holen(datensatz)
    if not betriebsart.ist_hosting() or d is None:
        raise HTTPException(status_code=404, detail="Not Found")
    return d


# ── Auslieferung an Instanzen ────────────────────────────────────────────


@router.get(
    "/{datensatz}/stand",
    dependencies=[Depends(rate_limit("datenstand", max_attempts=120, window_seconds=3600))],
)
async def stand(datensatz: str, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    """Der veröffentlichte Stand, signiert für die anfragende Instanz.

    Erst die Lizenz (403/429 wie beim Katalog), dann: kein Stand veröffentlicht
    → 404 (die Instanz nimmt dann den Katalog), Server ohne Signaturschlüssel → 503.
    Der Stand der eigenen Einreichungen liegt daneben, unsigniert: er gilt nur
    für diese Instanz und gehört in keinen Stand."""
    d = _pruefen(datensatz)
    instanz = request.headers.get(lauf.KOPF_INSTANZ, "")[:64]
    await datenbezug.zulassen(db, request, f"{datensatz}.stand", instanz,
                              request.headers.get(lauf.KOPF_LIZENZ, ""))
    aktuell = await ablage.aktueller(db, datensatz)
    if aktuell is None:
        raise HTTPException(status_code=404, detail={"grund": "kein_stand"})
    if not settings.datenstand_signaturschluessel:
        raise HTTPException(status_code=503, detail={"grund": "nicht_eingerichtet"})
    antwort = ds.ausliefern(datensatz, aktuell.version, aktuell.inhalt, aktuell.sha256, instanz,
                            settings.datenstand_signaturschluessel)
    antwort["erstellt_at"] = aktuell.erstellt_at.isoformat()
    antwort["aenderungen"] = aktuell.aenderungen
    if d.beilage is not None:
        # Je Instanz, unsigniert, nicht Teil der Version; überschreibt kein Feld des Stands.
        for k, v in (await d.beilage(db, instanz)).items():
            antwort.setdefault(k, v)
    return antwort


# ── Portal ───────────────────────────────────────────────────────────────


class StandZeile(BaseModel):
    version: int
    erstellt_at: datetime
    erstellt_von: str | None
    anzahl: int
    aenderungen: dict


class Signatur(BaseModel):
    privat_gesetzt: bool
    oeffentlich_im_code: bool
    passen: bool


class Uebersicht(BaseModel):
    datensatz: str
    label: str
    verlauf: list[StandZeile]
    entwurf: dict
    signatur: Signatur


async def _uebersicht(db: AsyncSession, datensatz: str) -> Uebersicht:
    verlauf = (await db.execute(
        select(Datenstand).where(Datenstand.datensatz == datensatz)
        .order_by(Datenstand.version.desc()).limit(20)
    )).scalars().all()
    privat = settings.datenstand_signaturschluessel
    return Uebersicht(
        datensatz=datensatz,
        label=datensaetze.holen(datensatz).label,
        verlauf=[StandZeile.model_validate(s, from_attributes=True) for s in verlauf],
        entwurf=await ablage.entwurf(db, datensatz),
        signatur=Signatur(privat_gesetzt=bool(privat), oeffentlich_im_code=ds.aktiv(),
                          passen=ds.passt_zum_code(privat)),
    )


class DatensatzZeile(BaseModel):
    name: str
    label: str
    version: int | None


@admin_router.get("", response_model=list[DatensatzZeile])
async def liste(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    """Alle registrierten Datensätze mit ihrer aktuellen Version (None = nie veröffentlicht)."""
    if not betriebsart.ist_hosting():
        raise HTTPException(status_code=404, detail="Not Found")
    zeilen = []
    for d in datensaetze.REGISTER.values():
        aktuell = await ablage.aktueller(db, d.name)
        zeilen.append(DatensatzZeile(name=d.name, label=d.label, version=aktuell.version if aktuell else None))
    return zeilen


@admin_router.get("/{datensatz}", response_model=Uebersicht)
async def uebersicht(datensatz: str, db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    """Veröffentlichte Stände, was ein Veröffentlichen jetzt ändern würde, und ob die Signatur eingerichtet ist."""
    _pruefen(datensatz)
    return await _uebersicht(db, datensatz)


@admin_router.post("/{datensatz}", response_model=Uebersicht)
async def veroeffentlichen(
    datensatz: str, request: Request,
    db: AsyncSession = Depends(get_db), current: User = Depends(require_superadmin),
):
    """Den jetzigen Bestand als neuen Stand veröffentlichen. Ohne Änderung entsteht keine Version."""
    _pruefen(datensatz)
    s, neu = await ablage.veroeffentlichen(db, datensatz, current.email)
    if neu:
        await audit.record(
            db, audit.DATENSTAND_VEROEFFENTLICHT, request=request, actor_id=current.id,
            actor_email=current.email, target_type="datenstand", target_id=s.id,
            detail={"datensatz": datensatz, "version": s.version, "anzahl": s.anzahl,
                    "neu": s.aenderungen["neu"]["anzahl"], "geaendert": s.aenderungen["geaendert"]["anzahl"],
                    "entfernt": s.aenderungen["entfernt"]["anzahl"]},
        )
    return await _uebersicht(db, datensatz)
