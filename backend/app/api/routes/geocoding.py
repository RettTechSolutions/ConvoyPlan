import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import TokenData, get_current_user, get_token_data
from app.api.quota import geocode_quota
from app.config import settings
from app.database import get_db
from app.models.user import User
from app.services import geocoding as geo_svc
from app.services import kartengebiet as kg

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/geocode", tags=["geocode"])


@router.get("/search", dependencies=[Depends(geocode_quota)])
async def search_address(
    q: str = Query(..., min_length=geo_svc.MIN_QUERY_LEN, max_length=200),
    limit: int = Query(6, ge=1, le=10),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
    token_data: TokenData = Depends(get_token_data),
):
    """Adresssuche (Autocomplete) über HERE, mit Photon-Fallback ohne Key.

    Der HERE-Key bleibt serverseitig — das Frontend fragt nur diesen Proxy an.
    Ein monatlicher HERE-Kostendeckel (``HERE_MONTHLY_LIMIT``) schaltet nach
    Erreichen des Budgets für den Rest des Monats auf Photon um, damit keine
    Kosten entstehen. Antwort: ``{"provider": "here"|"photon"|"koordinate"|null, "results":
    [{lat, lon, primary, secondary}, ...], "ausgeblendet": n, "kartengebiet":
    "Deutschland"|null}``.

    Eine eingegebene Koordinate ist selbst der Treffer (``provider`` =
    ``koordinate``) und geht an keinen Anbieter.

    Mit Organisation im Token gilt deren Kartengebiet
    (``services/kartengebiet.py``): Treffer außerhalb fallen heraus, und
    ``ausgeblendet`` sagt, wie viele — sonst stünde „keine Treffer" da, wo es
    welche gab. Dafür wird beim Anbieter mehr angefragt (bis 10). Ist das
    Gebiet nicht bestimmbar, wird nicht gefiltert: verbindlich ist das Setzen
    und die Berechnung, nicht die Suche.
    """
    gebiet = None
    if token_data.org_id:
        try:
            gebiet = await kg.gebiet_fuer_org(db, token_data.org_id)
        except kg.KartengebietUnbekannt as exc:
            logger.info("Kartengebiet für die Adresssuche nicht bestimmbar: %s", exc)
    try:
        # Eine Koordinate fragt keinen Anbieter, also auch kein HERE-Budget.
        ist_punkt = geo_svc.koordinate_lesen(q) is not None
        here_key = "" if ist_punkt else await geo_svc.resolve_here_key(db)
        # Vor dem HERE-Aufruf das Monatsbudget verbuchen. Ist der Deckel
        # erreicht, den Key fallen lassen → search() nutzt dann Photon.
        if here_key and settings.here_monthly_limit > 0:
            month = datetime.now(timezone.utc).strftime("%Y-%m")
            if not await geo_svc.reserve_here_quota(db, month, settings.here_monthly_limit):
                here_key = ""
        antwort = await geo_svc.search(q, here_key, min(10, limit * 2) if gebiet else limit)
    except Exception as exc:
        logger.error("Address search failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=502, detail="Adresssuche nicht verfügbar")
    if gebiet is None:
        return {**antwort, "ausgeblendet": 0, "kartengebiet": None}
    drin, raus = kg.treffer_filtern(gebiet, antwort.get("results", []))
    return {
        **antwort,
        "results": drin[:limit],
        "ausgeblendet": raus,
        "kartengebiet": gebiet.namen_text(),
    }
