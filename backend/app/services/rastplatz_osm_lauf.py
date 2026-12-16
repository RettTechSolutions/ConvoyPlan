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
import re

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rastplatz import Rastplatz
from app.schemas.rastplatz import RastplatzDaten
from app.services import overpass
from app.services import overpass_lokal
from app.services import rastplatz_osm as osm

CACHE_S = 6 * 3600


class ImportFehler(Exception):
    pass


def fehlertext(exc: Exception) -> str:
    """Was Overpass gesagt hat, so genau wie möglich — „HTTPStatusError" allein sagte
    nicht, ob der Server besetzt war oder die Abfrage abgelehnt hat."""
    if isinstance(exc, overpass.OverpassUnvollstaendig):
        return "Overpass hat die Abfrage abgebrochen (Teilergebnis)"
    if isinstance(exc, overpass.OverpassNichtBereit):
        return overpass_lokal.MELDUNG.get(exc.grund, "Kein Overpass-Server verfügbar")
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in overpass._BESETZT:
            return f"Overpass ist ausgelastet (HTTP {code}), auch nach mehreren Versuchen"
        m = re.search(r"Error</strong>:\s*([^<]+)", exc.response.text or "")
        grund = f": {' '.join(m.group(1).split())[:200]}" if m else ""
        return f"Overpass hat die Abfrage abgelehnt (HTTP {code}{grund})"
    if isinstance(exc, httpx.TimeoutException):
        return "Overpass hat nicht rechtzeitig geantwortet"
    return f"Overpass nicht erreichbar ({exc.__class__.__name__})"


async def holen(land: str) -> list[osm.Kandidat]:
    """Alle Kacheln nacheinander (der zweite Slot bei Overpass bleibt frei), jede im
    Zwischenspeicher. Scheitert eine, scheitert alles — eine halbe Antwort sähe aus wie
    abgerissene Rastplätze; eine Wiederholung holt die schon geholten aus dem Speicher."""
    kacheln = osm.kacheln(land)
    antworten = []
    for nr, kachel in enumerate(kacheln, 1):
        try:
            antworten.append(await overpass._post_overpass(
                osm.abfrage(land, kachel), timeout=osm.QL_TIMEOUT_S + 30, cache_s=CACHE_S,
                # Ganze Länder, auch außerhalb der Kartenregion: die eigene
                # Instanz kennt nur ihre Region und antwortete sonst mit einer
                # leeren Kachel — der Abgleich läse das als abgerissene Rastplätze.
                lokal_erlaubt=False))
        except Exception as exc:
            raise ImportFehler(f"{fehlertext(exc)} — Abschnitt {nr} von {len(kacheln)}, nichts übernommen. "
                               "Später erneut versuchen; schon geholte Abschnitte kommen dann aus dem "
                               "Zwischenspeicher.") from exc
    return await asyncio.to_thread(osm.aus_overpass, osm.zusammenfuehren(antworten))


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
