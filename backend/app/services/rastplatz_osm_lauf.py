"""OSM-Import der Rastplätze ausführen: Overpass holen, Bestand lesen, Plan anwenden.

Regeln in `services/rastplatz_osm.py`. Vorschau und Übernahme stellen dieselbe
Abfrage; die Antwort liegt `CACHE_S` im Zwischenspeicher von `overpass`, also
übernimmt „Übernehmen" genau, was die Vorschau gezeigt hat — und fragt Overpass
dafür nicht ein zweites Mal.

Abbilden und Planen rechnen für ein ganzes Land einige tausend Orte durch und laufen
deshalb in einem Thread (`asyncio.to_thread`): in der Event-Loop stünde die Instanz
so lange still — Tracking, Healthcheck, jede andere Anfrage.
"""
from __future__ import annotations

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rastplatz import Rastplatz
from app.schemas.rastplatz import RastplatzDaten
from app.services import overpass
from app.services import rastplatz_osm as osm

CACHE_S = 6 * 3600


class ImportFehler(Exception):
    pass


async def holen(land: str) -> list[osm.Kandidat]:
    try:
        antwort = await overpass._post_overpass(osm.abfrage(land), timeout=osm.QL_TIMEOUT_S + 30, cache_s=CACHE_S)
    except overpass.OverpassUnvollstaendig as exc:
        raise ImportFehler("Overpass hat die Abfrage abgebrochen (Teilergebnis) — nichts übernommen. "
                           "Später erneut versuchen.") from exc
    except Exception as exc:
        raise ImportFehler(f"Overpass nicht erreichbar ({exc.__class__.__name__}) — nichts übernommen.") from exc
    return await asyncio.to_thread(osm.aus_overpass, antwort)


def _daten(r: Rastplatz) -> RastplatzDaten:
    return RastplatzDaten.model_validate(r, from_attributes=True)


async def _bestand(db: AsyncSession) -> tuple[list[osm.Bestand], dict[str, Rastplatz]]:
    zeilen = (await db.execute(select(Rastplatz))).scalars().all()
    nach_id = {str(r.id): r for r in zeilen}
    return [
        osm.Bestand(id=str(r.id), quelle=r.quelle, daten=_daten(r), osm_ref=r.osm_ref,
                    osm_land=r.osm_land, osm_hash=r.osm_hash)
        for r in zeilen
    ], nach_id


async def vorschau(db: AsyncSession, land: str) -> dict:
    kandidaten = await holen(land)
    bestand, _ = await _bestand(db)
    return osm.zusammenfassung(await asyncio.to_thread(osm.planen, land, kandidaten, bestand))


def _schreiben(r: Rastplatz, k: osm.Kandidat, land: str) -> None:
    for feld, wert in k.daten.model_dump().items():
        setattr(r, feld, wert)
    r.quelle, r.osm_ref, r.osm_land, r.osm_hash = "osm", k.osm_ref, land, osm.inhalt_hash(k.daten)


async def uebernehmen(db: AsyncSession, land: str) -> dict:
    kandidaten = await holen(land)
    bestand, nach_id = await _bestand(db)
    plan = await asyncio.to_thread(osm.planen, land, kandidaten, bestand)
    for b in plan.entfernen:
        await db.delete(nach_id[b.id])
    # Zuerst entfernen und Kennungen freigeben: wechselt ein Ort in OSM sein Objekt,
    # darf die neue osm_ref nicht an der alten Zeile hängenbleiben (Unique).
    await db.flush()
    for b, k in plan.aktualisieren:
        _schreiben(nach_id[b.id], k, land)
    for k in plan.neu:
        r = Rastplatz()
        _schreiben(r, k, land)
        db.add(r)
    await db.commit()
    return osm.zusammenfassung(plan)
