from datetime import datetime, timezone

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.config import settings
from app.database import get_db
from app.middleware.license_guard import reset_license_cache
from app.models.user import User
from app.services import audit
from app.services import lizenz_ablauf, lizenz_meldung_lauf, org_kontingent
from app.services.instance import (
    aktuelle_lizenz,
    get_or_create_instance_id,
    lizenz_pruefen,
    save_license_key,
)

router = APIRouter(prefix="/license", tags=["license"])


@router.get("/instance-id")
async def get_instance_id(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Return the installation's machine fingerprint used for license binding."""
    instance_id = await get_or_create_instance_id(db)
    return {"instance_id": instance_id}


@router.get("/status")
async def license_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    instance_id = await get_or_create_instance_id(db)
    key_source = "env" if settings.license_key else "db"
    info = await aktuelle_lizenz(db)
    return await _status_antwort(db, info, instance_id, key_source)


async def _status_antwort(db: AsyncSession, info, instance_id: str, key_source: str) -> dict:
    orgs_vorhanden, orgs_grenze = await org_kontingent.stand(db)
    heute = datetime.now(timezone.utc).date()
    return {
        "valid": info.valid,
        "demo_mode": not info.valid,
        "license_id": info.license_id,
        "customer": info.customer,
        "email": info.email,
        "issued": info.issued,
        "expires": info.expires,
        # Tage bis zum letzten gültigen Tag (0 = heute, negativ = abgelaufen);
        # None ohne lesbares Datum. `expiry_warning` sagt, ob Portal und Banner
        # darauf hinweisen sollen — dieselbe Grenze wie die Mail.
        "expires_in_days": lizenz_ablauf.tage_bis_ablauf(info, heute),
        "expiry_warning": _ablauf_warnen(info, heute),
        "max_users": info.max_users,
        "lts_until": info.lts_until or None,
        "instance_id": instance_id,
        "key_source": key_source,
        "error": info.error if not info.valid else None,
        # Lizenzmodell v2 — bei Altschlüsseln contract="legacy", max_orgs=None.
        "contract": info.contract if info.valid else None,
        "contract_until": info.contract_until or None,
        "contract_ended": org_kontingent.vertrag_beendet(info, heute),
        "max_orgs": info.max_orgs,
        # Was fürs Anlegen gerade gilt (Vertragsende und Demo eingerechnet).
        "orgs_limit": orgs_grenze,
        "orgs_count": orgs_vorhanden,
        # Lizenz v3 (Lizenzserver). Bei v1/v2 leer.
        "license_version": info.version,
        "kunde": info.kunde or None,
        "module": info.module,
        # Ausdrücklich widerrufen vom Lizenzserver (E8) — nicht abgelaufen,
        # nicht falsch: Das Portal sagt das so.
        "revoked": info.error == "License revoked",
    }


def _ablauf_warnen(info, heute) -> bool:
    tage = lizenz_ablauf.tage_bis_ablauf(info, heute)
    return info.valid and tage is not None and tage <= lizenz_ablauf.WARN_TAGE


class LicenseActivateRequest(BaseModel):
    license_key: str


@router.post("/activate")
async def activate_license(
    data: LicenseActivateRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    """Validate and store a license key. Resets the middleware cache."""
    instance_id = await get_or_create_instance_id(db)
    info = await lizenz_pruefen(db, data.license_key.strip())

    if not info.valid:
        raise HTTPException(status_code=422, detail=info.error)

    await save_license_key(db, data.license_key.strip())
    reset_license_cache()
    await audit.record(
        db, audit.LICENSE_ACTIVATED, request=request, actor_id=current.id,
        actor_email=current.email, detail={"license_id": info.license_id, "customer": info.customer},
    )

    return await _status_antwort(db, info, instance_id, "db")


@router.delete("/")
async def remove_license(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Remove the stored license key, reverting to demo mode."""
    await save_license_key(db, "")
    reset_license_cache()
    return {"demo_mode": True}


@router.get("/mode")
async def license_mode(db: AsyncSession = Depends(get_db)):
    """Public endpoint — no auth required.

    Returns only {demo_mode: bool} so any logged-in frontend client can show
    a banner without exposing instance IDs or license details.
    """
    info = await aktuelle_lizenz(db)
    return {"demo_mode": not info.valid}


# ── Meldung an den Lizenzserver ──────────────────────────────────────────


async def _meldung_antwort(db: AsyncSession) -> dict:
    z = await lizenz_meldung_lauf.zustand(db)
    lizenziert = (await aktuelle_lizenz(db)).valid
    return {
        "aktiv": await lizenz_meldung_lauf.aktiv(db),
        "lizenzserver": lizenz_meldung_lauf.basis(),
        # Ohne Lizenz darf die Instanz schweigen (LIZENZ_MELDUNG=false, E9);
        # mit Lizenz gehört die Meldung zum Vertrag.
        "abschaltbar": not lizenziert,
        "abgeschaltet": not settings.lizenz_meldung,
        "seq": z.get("seq", 0),
        "letzter_versuch": z.get("letzter_versuch"),
        "letzter_erfolg": z.get("letzter_erfolg"),
        "letzter_fehler": z.get("letzter_fehler") or None,
        "naechste": z.get("naechste"),
        "geprueft": z.get("geprueft"),
        "hinweise": z.get("hinweise") or [],
        "lizenz_neu_umgebung": bool(z.get("lizenz_neu_umgebung")),
        "letzte_meldedatei": z.get("letzte_meldedatei"),
        # Genau das, was zuletzt hinausging — und was als Nächstes ginge.
        "letzte_nutzlast": z.get("letzte_nutzlast"),
        "vorschau": await lizenz_meldung_lauf.vorschau(db),
    }


@router.get("/meldung")
async def meldung_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Stand der Meldung an den Lizenzserver, samt zuletzt gesendeter Nutzlast."""
    return await _meldung_antwort(db)


@router.post("/meldung/jetzt")
async def meldung_jetzt(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Sofort melden statt auf den nächsten Durchgang zu warten."""
    if not await lizenz_meldung_lauf.aktiv(db):
        raise HTTPException(status_code=409, detail="Die Meldung an den Lizenzserver ist abgeschaltet.")
    ergebnis = await lizenz_meldung_lauf.melden_gesperrt()
    if ergebnis is None:
        raise HTTPException(status_code=409, detail="Es wird gerade gemeldet. Bitte gleich noch einmal.")
    await db.rollback()
    return {"ok": ergebnis.ok, "fehler": ergebnis.fehler or None, **await _meldung_antwort(db)}


@router.get("/meldedatei")
async def meldedatei(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_superadmin),
):
    """Die Meldung als signierte Datei — für Instanzen ohne Verbindung nach außen.

    Geht per Mail oder Stick an den Hersteller und wird dort eingespielt, als
    wäre sie online gekommen. Funktioniert auch ohne ``LIZENZSERVER_URL``.
    """
    datei = await lizenz_meldung_lauf.meldedatei(db)
    name = f"convoyplan-meldung-{datei['zeit'][:10]}.json"
    return Response(
        content=json.dumps(datei, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
