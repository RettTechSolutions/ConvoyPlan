"""Sicherung verwalten: Einbinden und Zeitplan als Aufträge an den Updater.

Das Backend schreibt nur eine Auftragsdatei (``services/sicherung_auftrag``); ausgeführt wird
auf dem Host vom Updater, das Ergebnis liest ``GET /auftraege/{id}``. Nur Superadmin.
"""
import asyncio
import logging
import os
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_superadmin
from app.api.routes import admin as admin_routes
from app.models.user import User
from app.schemas.sicherung import EinbindenAnfrage, ZeitplanAnfrage
from app.services import audit, region_switch, sicherung_auftrag, sicherung_pfad
from app.services import sicherung as sicherung_svc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/sicherung", tags=["admin"])


def _status_lesen() -> dict:
    return sicherung_svc.status(admin_routes._sicherung_spiegel(), datetime.now(timezone.utc))


async def _status() -> dict:
    return await asyncio.to_thread(_status_lesen)


def stack_beschaeftigt_grund(st: dict) -> str | None:
    """Grund, warum der Updater einen Stack-Auftrag (Einbinden, Verzeichnis) jetzt nicht ausführt.

    Er lässt ihn liegen, solange eine Sicherung oder ein Upload läuft, ein Regionswechsel
    läuft oder ein Update angefordert ist — und nach ``VERFALL_S`` verfiele der Auftrag still.
    Deshalb lehnt das Backend vorher ab. ``st`` ist ``sicherung.status(...)``.
    """
    if st.get("laeuft"):
        return "Eine Sicherung läuft gerade. Bitte nach ihrem Ende erneut versuchen."
    if (st.get("offsite") or {}).get("laeuft"):
        return "Ein Upload außer Haus läuft gerade. Bitte nach seinem Ende erneut versuchen."
    if region_switch.is_busy():
        return "Ein Regionswechsel läuft oder ist angefordert. Bitte danach erneut versuchen."
    if os.path.exists(admin_routes.TRIGGER_FILE):
        return "Ein Update ist angefordert. Bitte danach erneut versuchen."
    return None


async def _ablegen(art: str, felder: dict[str, str]) -> str:
    await asyncio.to_thread(sicherung_auftrag.aufraeumen, time.time())
    try:
        return await asyncio.to_thread(sicherung_auftrag.schreiben, art, felder)
    except sicherung_auftrag.AblageFehler as exc:
        logger.error("Cannot write sicherung auftrag: %s", exc)
        raise HTTPException(
            503,
            "Der Auftrag konnte nicht abgelegt werden: Das Update-Volume ist nicht "
            "beschreibbar. Der Updater repariert die Rechte automatisch beim "
            "nächsten Lauf — bitte in wenigen Minuten erneut versuchen.",
        ) from exc


@router.post("/einbinden", status_code=202)
async def einbinden(
    daten: EinbindenAnfrage,
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    st = await _status()
    if st["zustand"] != "nicht_eingebunden":
        raise HTTPException(409, st["grund"] if st["zustand"] == "updater_alt" and st["grund"]
                            else "Die Sicherung ist bereits eingebunden.")
    info = st.get("einbinden") or {}
    if not info.get("moeglich"):
        raise HTTPException(409, info.get("grund") or "Einbinden ist hier nicht möglich.")
    grund = await asyncio.to_thread(stack_beschaeftigt_grund, st)
    if grund:
        raise HTTPException(409, grund)
    felder: dict[str, str] = {}
    if daten.ziel:
        fehler = sicherung_pfad.pruefen(daten.ziel, info.get("installation"))
        if fehler:
            raise HTTPException(422, fehler)
        felder["ziel"] = daten.ziel
    auftrag = await _ablegen("einbinden", felder)
    # audit.record fängt eigene Fehler und wirft nie; protokolliert wird nur, was abgelegt ist.
    await audit.record(
        db, audit.SICHERUNG_EINGEBUNDEN, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup", detail={"ziel": daten.ziel},
    )
    return {"auftrag": auftrag}


@router.put("/zeitplan", status_code=202)
async def zeitplan(
    daten: ZeitplanAnfrage,
    request: Request,
    current: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    st = await _status()
    if st["zustand"] in ("nicht_eingebunden", "updater_alt"):
        raise HTTPException(409, st["grund"] or "Die Sicherung ist nicht verfügbar.")
    auftrag = await _ablegen("zeitplan", {"uhrzeit": daten.uhrzeit,
                                          "aufbewahrung_tage": str(daten.aufbewahrung_tage)})
    await audit.record(
        db, audit.SICHERUNG_ZEITPLAN, request=request, actor_id=current.id,
        actor_email=current.email, target_type="backup",
        detail={"uhrzeit": daten.uhrzeit, "aufbewahrung_tage": daten.aufbewahrung_tage},
    )
    return {"auftrag": auftrag}


@router.get("/auftraege/{auftrag_id}")
async def auftrag_ergebnis(auftrag_id: str, _: User = Depends(require_superadmin)):
    try:
        return await asyncio.to_thread(sicherung_auftrag.ergebnis, auftrag_id, time.time())
    except KeyError as exc:
        raise HTTPException(404, "Auftrag nicht gefunden.") from exc
