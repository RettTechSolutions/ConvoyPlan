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
import logging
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

log = logging.getLogger(__name__)

# Entscheidung je Land und Region (`_active_region_paths`): der Geofabrik-Index hat
# 3,8 MB, und Land und Region ändern sich zwischen zwei Importen praktisch nie. Ein
# Regionswechsel ändert den Schlüssel.
_lokal_cache: dict[tuple[str, tuple[str, ...]], bool] = {}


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


async def lokal_erlaubt(land: str) -> bool:
    """Darf dieser Import die eigene Overpass-Instanz fragen? (`osm.land_ganz_in_region`)

    Nein, wenn keine eingetragen ist (dann bleibt der Geofabrik-Index ungefragt), wenn
    die Region keine Geofabrik-Region ist oder wenn der Index nicht abrufbar ist —
    dann geht es wie bisher nur an öffentliche Server."""
    if not any(overpass_lokal.ist_lokal(u) for u in overpass.OVERPASS_MIRRORS):
        return False
    from app.api.routes.region import _active_region_paths
    from app.services import geofabrik

    try:
        pfade = tuple(p for p in _active_region_paths() if p)
    except (ValueError, KeyError, OSError):
        return False
    if not pfade:
        return False
    schluessel = (land, pfade)
    if schluessel in _lokal_cache:
        return _lokal_cache[schluessel]
    try:
        features = await geofabrik.index_features()
    except ConnectionError as exc:
        log.info("Rastplatz-Import %s: Geofabrik-Index nicht abrufbar (%s), nur öffentliche Overpass-Server", land, exc)
        return False
    ergebnis = await asyncio.to_thread(
        osm.land_ganz_in_region, land, features, list(pfade), geofabrik.path_from_pbf_url)
    _lokal_cache[schluessel] = ergebnis
    return ergebnis


async def _kacheln_holen(land: str, lokal: bool) -> list[dict]:
    kacheln = osm.kacheln(land)
    antworten = []
    for nr, kachel in enumerate(kacheln, 1):
        try:
            antworten.append(await overpass._post_overpass(
                osm.abfrage(land, kachel), timeout=osm.QL_TIMEOUT_S + 30, cache_s=CACHE_S,
                # Die eigene Instanz kennt nur ihre Region und antwortete für den Rest
                # des Landes mit leeren Kacheln — der Abgleich läse das als abgerissene
                # Rastplätze. Gefragt wird sie deshalb nur, wenn das Land ganz darin liegt.
                lokal_erlaubt=lokal))
        except Exception as exc:
            raise ImportFehler(f"{fehlertext(exc)} — Abschnitt {nr} von {len(kacheln)}, nichts übernommen. "
                               "Später erneut versuchen; schon geholte Abschnitte kommen dann aus dem "
                               "Zwischenspeicher.") from exc
    return antworten


async def holen(land: str) -> list[osm.Kandidat]:
    """Alle Kacheln nacheinander (der zweite Slot bei Overpass bleibt frei), jede im
    Zwischenspeicher. Scheitert eine, scheitert alles — eine halbe Antwort sähe aus wie
    abgerissene Rastplätze; eine Wiederholung holt die schon geholten aus dem Speicher.

    Liegt das Land ganz in der Kartenregion, fragt der Import die eigene Instanz. Kommt
    von dort für das ganze Land nichts, fehlt ihr vermutlich die Fläche des Landes
    (`area["ISO3166-1"=…]`, etwa eine beschnittene Grenzrelation) — dann noch einmal
    nur bei öffentlichen Servern, statt ein leeres Land zu übernehmen."""
    lokal = await lokal_erlaubt(land)
    antworten = await _kacheln_holen(land, lokal)
    if lokal and not any(a.get("elements") for a in antworten):
        log.warning("Rastplatz-Import %s: eigene Overpass-Instanz ohne Treffer, frage öffentliche Server", land)
        antworten = await _kacheln_holen(land, False)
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
