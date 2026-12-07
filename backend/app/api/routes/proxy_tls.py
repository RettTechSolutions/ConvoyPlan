"""TLS-Modus des Reverse Proxy im Admin-Portal (System → HTTPS-Zertifikat).

Die Regeln stehen in `services/proxy_tls.py`. Zertifikat und Schlüssel gehen
nie ins Audit-Log, nur der Modus.
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_superadmin
from app.database import get_db
from app.models.user import User
from app.services import audit, caddy_config, proxy_tls

router = APIRouter(prefix="/admin/proxy/tls", tags=["admin"])

# Großzügig für eine Kette mit Zwischenzertifikaten, klein genug gegen Unfug.
_PEM_MAX = 64 * 1024


class Ausgeliefert(BaseModel):
    aussteller: str
    gueltig_bis: str
    intern: bool


class TlsStand(BaseModel):
    domain: str | None
    modus: Literal["letsencrypt", "internal", "custom"] | None
    datei_modus: Literal["letsencrypt", "internal", "custom"] | None
    installer_modus: Literal["internal", ""]
    eigenes_zertifikat: bool
    ausgeliefert: Ausgeliefert | None
    hinweise: list[str]
    meldung: str | None = None
    dauerhaft: bool | None = None


class TlsSetzen(BaseModel):
    modus: Literal["letsencrypt", "internal", "custom"]
    cert_pem: str = Field("", max_length=_PEM_MAX)
    key_pem: str = Field("", max_length=_PEM_MAX)


async def _stand(db: AsyncSession) -> TlsStand:
    b = await proxy_tls.befund(db)
    return TlsStand(
        domain=b.domain,
        modus=b.modus,
        datei_modus=b.datei_modus,
        installer_modus=b.installer,
        eigenes_zertifikat=b.eigenes_zertifikat,
        ausgeliefert=Ausgeliefert(**b.ausgeliefert.__dict__) if b.ausgeliefert else None,
        hinweise=b.hinweise,
    )


@router.get("", response_model=TlsStand)
async def stand(db: AsyncSession = Depends(get_db), _: User = Depends(require_superadmin)):
    return await _stand(db)


@router.put("", response_model=TlsStand)
async def setzen(
    body: TlsSetzen,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current: User = Depends(require_superadmin),
):
    werte = await caddy_config._persisted_setup_values(db)
    vorher = proxy_tls.modus_normalisieren(werte[1]) if werte else None
    try:
        ergebnis = await proxy_tls.setzen(db, body.modus, body.cert_pem, body.key_pem)
    except proxy_tls.Abgelehnt as exc:
        await audit.record(
            db, "admin.proxy.tls_mode", request=request, actor_id=current.id,
            actor_email=current.email,
            detail={"vorher": vorher, "gewuenscht": body.modus, "erfolg": False, "grund": str(exc)},
        )
        raise HTTPException(status_code=422, detail=str(exc)) from None
    await audit.record(
        db, "admin.proxy.tls_mode", request=request, actor_id=current.id,
        actor_email=current.email,
        detail={
            "vorher": vorher, "gewuenscht": body.modus, "erfolg": True,
            "dauerhaft": ergebnis.dauerhaft,
            "neues_zertifikat": bool(body.cert_pem.strip()),
        },
    )
    antwort = await _stand(db)
    antwort.meldung = ergebnis.meldung
    antwort.dauerhaft = ergebnis.dauerhaft
    return antwort
