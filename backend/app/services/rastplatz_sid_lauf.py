"""SID-Import der Rastplätze ausführen: Stand holen, Bestand lesen, Plan anwenden; Freigabe.

Regeln in `services/rastplatz_sid.py`. Geholt wird über die Mobilithek per HTTPS mit
dem Client-Zertifikat der Baustellen-Feeds (`OPENDATA_TRAFFIC_CLIENT_CERT`), die
Adresse ist `SID_STATISCH_URL`. Vorschau und Übernahme holen den Stand je einmal; er
ändert sich laut Toll Collect etwa vierteljährlich. Lesen und Planen laufen per
`asyncio.to_thread` (rund 1 800 Anlagen, 5 MB XML), nie in der Event-Loop.

Die **Freigabe** (`FREIGABE_SCHLUESSEL` in `system_settings`) entscheidet, ob SID-Daten
hinausgehen — in den Datenstand und in die Empfehlung dieses Servers. Standard: aus.
Sie gehört erst eingeschaltet, wenn die Empfänger vertraglich an die
Nutzungsbedingungen von Toll Collect gebunden sind (Ziffer 4.3).
"""
from __future__ import annotations

import asyncio
import os

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.rastplatz import Rastplatz
from app.models.settings import SystemSetting
from app.schemas.rastplatz import RastplatzDaten
from app.services import rastplatz_sid as sid
from app.services.rastplatz_osm_lauf import ImportFehler

FREIGABE_SCHLUESSEL = "rastplaetze.sid_freigegeben"
MAX_BYTES = 50 * 1024 * 1024
TIMEOUT_S = 90.0


def eingerichtet() -> bool:
    return bool(settings.sid_statisch_url.strip())


async def freigegeben(db: AsyncSession) -> bool:
    row = await db.get(SystemSetting, FREIGABE_SCHLUESSEL)
    return bool(row and row.value == "true")


async def freigeben(db: AsyncSession, wert: bool) -> None:
    row = await db.get(SystemSetting, FREIGABE_SCHLUESSEL)
    if row is None:
        db.add(SystemSetting(key=FREIGABE_SCHLUESSEL, value="true" if wert else "false"))
    else:
        row.value = "true" if wert else "false"


def _client() -> httpx.AsyncClient:
    cert = settings.opendata_traffic_client_cert or None
    if cert and not os.path.exists(cert):
        raise ImportFehler(f"Client-Zertifikat nicht gefunden ({cert}) — OPENDATA_TRAFFIC_CLIENT_CERT prüfen.")
    if not cert:
        raise ImportFehler("Kein Client-Zertifikat für die Mobilithek (OPENDATA_TRAFFIC_CLIENT_CERT).")
    ca = settings.opendata_traffic_ca_cert or None
    verify: str | bool = ca if ca and os.path.exists(ca) else True
    return httpx.AsyncClient(timeout=TIMEOUT_S, cert=cert, verify=verify, follow_redirects=False,
                             headers={"Accept": "application/xml, text/xml;q=0.9"})


def fehlertext(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403):
            return (f"Die Mobilithek hat den Abruf abgelehnt (HTTP {code}) — ist das Abonnement mit dem "
                    "Maschinenkonto dieses Zertifikats verknüpft?")
        return f"Die Mobilithek hat mit HTTP {code} geantwortet"
    if isinstance(exc, httpx.TimeoutException):
        return "Die Mobilithek hat nicht rechtzeitig geantwortet"
    return f"Mobilithek nicht erreichbar ({exc.__class__.__name__})"


async def holen(client: httpx.AsyncClient | None = None) -> list[sid.Anlage]:
    if not eingerichtet():
        raise ImportFehler("Kein Abonnement eingetragen (SID_STATISCH_URL).")
    eigener = client is None
    client = client or _client()
    try:
        antwort = await client.get(settings.sid_statisch_url.strip())
        antwort.raise_for_status()
    except ImportFehler:
        raise
    except Exception as exc:
        raise ImportFehler(f"{fehlertext(exc)} — nichts übernommen.") from exc
    finally:
        if eigener:
            await client.aclose()
    roh = antwort.content
    if antwort.status_code == 204 or not roh.strip():
        raise ImportFehler("Die Mobilithek hat gerade keinen Stand im Puffer (leere Antwort) — "
                           "nichts übernommen, in einigen Minuten erneut versuchen.")
    if len(roh) > MAX_BYTES:
        raise ImportFehler("Die Antwort ist unerwartet groß — nichts übernommen.")
    try:
        anlagen = await asyncio.to_thread(sid.lesen, roh)
    except sid.SidFehler as exc:
        raise ImportFehler(f"{exc} — nichts übernommen.") from exc
    if not anlagen:
        raise ImportFehler("Der Stand enthält keine verwertbare Anlage — nichts übernommen.")
    return anlagen


def _daten(r: Rastplatz) -> RastplatzDaten:
    return RastplatzDaten.model_validate(r, from_attributes=True)


async def _bestand(db: AsyncSession) -> tuple[list[sid.Bestand], dict[str, Rastplatz]]:
    zeilen = (await db.execute(select(Rastplatz))).scalars().all()
    return [
        sid.Bestand(id=str(r.id), daten=_daten(r), sid_ref=r.sid_ref, sid_hash=r.sid_hash, sid_daten=r.sid_daten)
        for r in zeilen
    ], {str(r.id): r for r in zeilen}


async def vorschau(db: AsyncSession, client: httpx.AsyncClient | None = None) -> dict:
    anlagen = await holen(client)
    bestand, _ = await _bestand(db)
    return sid.zusammenfassung(await asyncio.to_thread(sid.planen, anlagen, bestand))


def _eigen_schreiben(r: Rastplatz, a: sid.Anlage) -> None:
    for feld, wert in a.daten.model_dump().items():
        setattr(r, feld, wert)
    r.sid_ref, r.sid_daten, r.sid_hash = a.sid_ref, a.daten.model_dump(mode="json"), sid.inhalt_hash(a.daten)


def _loesen(r: Rastplatz) -> None:
    r.sid_ref = r.sid_daten = r.sid_hash = None


async def uebernehmen(db: AsyncSession, client: httpx.AsyncClient | None = None) -> dict:
    anlagen = await holen(client)
    bestand, nach_id = await _bestand(db)
    plan = await asyncio.to_thread(sid.planen, anlagen, bestand)
    for b in plan.entfernen:
        await db.delete(nach_id[b.id])
    for b in plan.loesen:
        _loesen(nach_id[b.id])
    await db.flush()  # Kennungen freigeben, bevor sie an anderer Stelle neu vergeben werden (Unique)
    for b, a in plan.aktualisieren:
        r = nach_id[b.id]
        if b.eigen:
            _eigen_schreiben(r, a)
        else:
            r.sid_daten = a.daten.model_dump(mode="json")
    for b, a in plan.angehaengt:
        r = nach_id[b.id]
        r.sid_ref, r.sid_daten, r.sid_hash = a.sid_ref, a.daten.model_dump(mode="json"), None
    for a in plan.neu:
        r = Rastplatz()
        _eigen_schreiben(r, a)
        db.add(r)
    await db.commit()
    return sid.zusammenfassung(plan)


async def alles_entfernen(db: AsyncSession) -> dict:
    """Alles aus dem SID zurücknehmen (etwa nach Ende des Abonnements, Ziffer 5.4): eigene
    Einträge löschen — auch von Hand geänderte, sie bleiben aus dem SID abgeleitet —,
    angehängte Teile lösen, Freigabe aus. Redaktion und OSM bleiben unberührt."""
    zeilen = (await db.execute(select(Rastplatz).where(Rastplatz.sid_ref.is_not(None)))).scalars().all()
    geloescht = geloest = 0
    for r in zeilen:
        if r.sid_hash is not None:
            await db.delete(r)
            geloescht += 1
        else:
            _loesen(r)
            geloest += 1
    await freigeben(db, False)
    await db.flush()  # festschreiben tut der Aufrufer, mit dem Protokolleintrag
    return {"geloescht": geloescht, "geloest": geloest}
