"""Hintergrund der Sicherung im Portal: Aufträge aufräumen, aktive Ziele melden.

Der Updater tauscht ein wartendes Ziel bzw. eine wartende Änderung nach Ablauf der
Wartezeit selbst ein und hängt je Ereignis einen Eintrag an ``offsite.aktiviert`` im
Spiegel (``sicherung.sh``, ``_offsite_ereignis``: ``schluessel``, ``id``, ``name``,
``art``, ``aenderung``, ``at``). Das Backend mailt jeden ``schluessel`` **einmal** an alle
Superadmins und protokolliert ihn; gemerkt in ``system_settings`` (die letzten
``MERKEN``). Im Cluster meldet nur ein Knoten (``pg_try_advisory_lock``).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal, engine
from app.models.settings import SystemSetting
from app.services import audit, knoten, offsite_register, offsite_ziele, sicherung_auftrag, sicherung_mail
from app.services import sicherung as sicherung_svc

logger = logging.getLogger(__name__)

SPERRE = knoten.sperrschluessel("sicherung-meldung")
TAKT_S = 60
GEMELDET_SCHLUESSEL = "sicherung.offsite_aktiv_gemeldet"
MERKEN = 50
_SCHLUESSEL_MAX = 200


def _spiegel() -> dict | None:
    try:
        with open(sicherung_svc.SPIEGEL, encoding="utf-8") as f:
            daten = json.load(f)
    except (OSError, ValueError):
        return None
    return daten if isinstance(daten, dict) else None


def _ereignisse(spiegel: dict | None) -> list[dict]:
    off = spiegel.get("offsite") if isinstance(spiegel, dict) else None
    roh = off.get("aktiviert") if isinstance(off, dict) else None
    # Die Vorlage steht nicht im Ereignis, aber am Ziel (für den Namen in der Mail, „Wasabi“ statt „S3“).
    ziele = off.get("ziele") if isinstance(off, dict) and isinstance(off.get("ziele"), list) else []
    vorlagen = {z.get("id"): z.get("vorlage") for z in ziele if isinstance(z, dict)}
    aus = []
    for e in roh if isinstance(roh, list) else []:
        if not isinstance(e, dict):
            continue
        schl, zid = e.get("schluessel"), e.get("id")
        if not isinstance(schl, str) or not schl or len(schl) > _SCHLUESSEL_MAX:
            continue
        if not isinstance(zid, str) or not sicherung_svc.ZIEL_ID.fullmatch(zid):
            continue
        name = e.get("name") if isinstance(e.get("name"), str) and e.get("name") else zid
        art = e.get("art") if e.get("art") in sicherung_svc.ZIEL_ARTEN else None
        vorlage = vorlagen.get(zid)
        aus.append({"schluessel": schl, "id": zid, "name": name[:80], "art": art,
                    "aenderung": e.get("aenderung") is True,
                    "vorlage": offsite_register.vorlage(vorlage) if isinstance(vorlage, str) else None})
    return aus


async def _gemeldet_lesen(db: AsyncSession) -> list[str]:
    s = await db.get(SystemSetting, GEMELDET_SCHLUESSEL)
    try:
        werte = json.loads(s.value) if s is not None else []
    except ValueError:
        werte = []
    return [w for w in werte if isinstance(w, str)] if isinstance(werte, list) else []


async def _gemeldet_schreiben(db: AsyncSession, werte: list[str]) -> None:
    wert = json.dumps(werte[-MERKEN:])
    s = await db.get(SystemSetting, GEMELDET_SCHLUESSEL)
    if s is None:
        db.add(SystemSetting(key=GEMELDET_SCHLUESSEL, value=wert))
    else:
        s.value = wert
    await db.commit()


async def aktive_melden(db: AsyncSession, spiegel: dict | None) -> int:
    """Je neuem Ereignis eine Mail an alle Superadmins und ein Audit-Eintrag. Zahl der Ereignisse."""
    gemeldet = await _gemeldet_lesen(db)
    neu = 0
    for e in _ereignisse(spiegel):
        if e["schluessel"] in gemeldet:
            continue
        # Erst merken, dann melden: lieber eine Mail zu wenig als dieselbe jede Minute.
        gemeldet.append(e["schluessel"])
        await _gemeldet_schreiben(db, gemeldet)
        betreff, inhalt = offsite_ziele.mail_aktiv(e["art"], e["name"], e["aenderung"], vorlage=e["vorlage"])
        try:
            await sicherung_mail.an_alle(db, betreff, inhalt, pflicht=False)
        except Exception:  # noqa: BLE001 - Mitteilung, keine Bedingung
            logger.warning("Mail zum aktiven Ziel %s nicht versendet", e["id"], exc_info=True)
        await audit.record(db, audit.OFFSITE_ZIEL_AKTIV, target_type="offsite_ziel", target_id=e["id"],
                           detail={"ziel_id": e["id"], "art": e["art"], "name": e["name"]})
        neu += 1
    return neu


async def durchlauf() -> int | None:
    """Ein Durchgang. ``None``: ein anderer Knoten meldet gerade."""
    await asyncio.to_thread(sicherung_auftrag.aufraeumen, time.time())
    async with engine.connect() as conn:
        if not await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": SPERRE}):
            return None
        try:
            spiegel = await asyncio.to_thread(_spiegel)
            async with AsyncSessionLocal() as db:
                return await aktive_melden(db, spiegel)
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SPERRE})


async def sicherung_loop() -> None:
    while True:
        try:
            await durchlauf()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Sicherung: Durchgang im Hintergrund gescheitert")
        await asyncio.sleep(TAKT_S)
