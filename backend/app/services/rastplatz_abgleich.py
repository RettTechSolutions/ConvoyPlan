"""Rastplätze auf einer selbst gehosteten Instanz: den signierten Stand übernehmen.

Anders als bei den Leitstellen gibt es hier nichts Eigenes der Instanz: Die
Tabelle ist ein Spiegel des Hosting-Servers und wird bei jedem neuen Stand **ganz
ersetzt**, in einer Transaktion. Daraus folgen die Regeln:

- **Nur signiert.** Ohne öffentlichen Schlüssel im Code (`datenstand.aktiv()`)
  wird nichts geholt — einen unsignierten Weg wie den alten Leitstellen-Katalog
  gibt es für neue Datensätze nicht.
- **Nur mit Lizenz** (wie der Katalog): ohne wird nicht gefragt.
- **Nichts verlieren:** Ein Fehler, ein abgelehnter Stand, „noch nichts
  veröffentlicht" (404) lassen den vorhandenen Spiegel stehen. Ein einziger
  ungültiger Eintrag verwirft den ganzen Stand — ein halber sähe aus wie ein
  vollständiger.
- **Gleiche Version, keine Arbeit.**
- **SID-Daten nur mit Lizenz** (`sid_erlaubt`, `sid_bereinigen`): Einträge mit
  `quelle_sid` stammen teils aus dem Stellplatz-Informationsdienst von Toll Collect,
  dessen Bedingungen mit dem Ende der Nutzungsrechte auch die Löschung verlangen
  (Ziffern 4.4, 5.4). Eine Instanz ohne gültige Lizenz bekommt keinen neuen Stand —
  ohne diese Regel behielte sie den alten Spiegel samt SID für immer. Gelesen wird
  ohne sie schon nicht mehr; gelöscht wird in der Abgleichsschleife, und der gemerkte
  Stand wird dabei vergessen, damit eine neue Lizenz den vollständigen Stand wieder holt.

Das Ergebnis steht in `system_settings` unter `ERGEBNIS_SCHLUESSEL` und im Portal.
Läuft in derselben Schleife wie der Leitstellen-Abgleich (`abgleich_loop`).
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

import httpx
from pydantic import ValidationError
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rastplatz import Rastplatz
from app.models.settings import SystemSetting
from app.schemas.rastplatz import RastplatzEintrag
from app.services import betriebsart, datenstand, datenstand_abruf
from app.services import leitstellen_abgleich_lauf as lauf

logger = logging.getLogger(__name__)

DATENSATZ = "rastplaetze"
ERGEBNIS_SCHLUESSEL = "rastplaetze.abgleich"


class AbgleichFehler(Exception):
    pass


def ist_aktiv() -> bool:
    return lauf.ist_aktiv()


async def letztes_ergebnis(db: AsyncSession) -> dict | None:
    row = await db.get(SystemSetting, ERGEBNIS_SCHLUESSEL)
    if row is None or not row.value:
        return None
    try:
        return json.loads(row.value)
    except ValueError:
        return None


async def _merken(db: AsyncSession, ergebnis: dict) -> None:
    wert = json.dumps(ergebnis, ensure_ascii=False)
    row = await db.get(SystemSetting, ERGEBNIS_SCHLUESSEL)
    if row is None:
        db.add(SystemSetting(key=ERGEBNIS_SCHLUESSEL, value=wert))
    else:
        row.value = wert
    await db.commit()


def eintraege_pruefen(roh: list) -> list[RastplatzEintrag]:
    """Jeden Eintrag gegen den Vertrag prüfen; einer ungültig = alles abgelehnt."""
    try:
        eintraege = [RastplatzEintrag.model_validate(e) for e in roh]
    except ValidationError as exc:
        raise AbgleichFehler(f"Datenstand abgelehnt, nichts übernommen: ungültiger Eintrag ({exc.error_count()} Fehler).") from exc
    if len({e.id for e in eintraege}) != len(eintraege):
        raise AbgleichFehler("Datenstand abgelehnt, nichts übernommen: doppelte Kennung.")
    return eintraege


async def ersetzen(db: AsyncSession, eintraege: list[RastplatzEintrag]) -> None:
    await db.execute(delete(Rastplatz))
    for e in eintraege:
        db.add(Rastplatz(**e.model_dump()))
    await db.flush()


async def sid_erlaubt(db: AsyncSession) -> bool:
    """Dürfen SID-Daten des Spiegels gelesen werden? Auf dem Hosting-Server immer —
    dort entscheidet die Freigabe (`rastplatz_sid_lauf`), der Spiegel ist hier leer."""
    if betriebsart.ist_hosting():
        return True
    from app.services.instance import aktuelle_lizenz

    return (await aktuelle_lizenz(db)).valid


async def sid_bereinigen(db: AsyncSession) -> int:
    """Ohne gültige Lizenz die Einträge mit SID-Anteil aus dem Spiegel löschen.

    Ganze Einträge: Welche Felder aus dem SID kamen, sagt der Stand nicht. Die übrigen
    Angaben dieser Einträge kommen mit dem nächsten Stand nach einer neuen Lizenz zurück."""
    if await sid_erlaubt(db):
        return 0
    anzahl = (await db.execute(delete(Rastplatz).where(Rastplatz.quelle_sid.is_(True)))).rowcount or 0
    if not anzahl:
        await db.rollback()
        return 0
    ergebnis = await letztes_ergebnis(db) or {}
    ergebnis.update({"stand": None, "sid_entfernt": anzahl,
                     "sid_entfernt_zeit": datetime.now(UTC).isoformat()})
    if ergebnis.get("anzahl") is not None:
        ergebnis["anzahl"] = max(0, ergebnis["anzahl"] - anzahl)
    await _merken(db, ergebnis)  # schreibt fest, mitsamt dem Löschen
    logger.info("Rastplätze: %d Einträge mit Daten des Stellplatz-Informationsdienstes "
                "ohne gültige Lizenz entfernt", anzahl)
    return anzahl


async def abgleichen(db: AsyncSession, client: httpx.AsyncClient | None = None) -> dict:
    """Einmal abgleichen; das Ergebnis wird gemerkt und zurückgegeben (Fehler als `fehler`)."""
    vorher = await letztes_ergebnis(db) or {}
    ergebnis: dict = {"zeit": datetime.now(UTC).isoformat(), "fehler": None,
                      "stand": vorher.get("stand"), "anzahl": vorher.get("anzahl"), "uebernommen": False}
    try:
        ergebnis.update(await _abgleichen(db, client, vorher.get("stand")))
    except AbgleichFehler as exc:
        await db.rollback()
        ergebnis["fehler"] = str(exc)
    await _merken(db, ergebnis)
    return ergebnis


async def _abgleichen(db: AsyncSession, client: httpx.AsyncClient | None, bisher: int | None) -> dict:
    url = lauf.basis()
    if url is None:
        raise AbgleichFehler("Kein zentraler Server eingetragen (CENTRAL_URL).")
    if not datenstand.aktiv():
        raise AbgleichFehler("Diese Fassung kann Datenstände noch nicht prüfen; Rastplätze kommen mit einem Update.")
    kopf, lizenziert = await lauf._kopfzeilen(db)
    if not lizenziert or lauf.KOPF_LIZENZ not in kopf:
        raise AbgleichFehler("Rastplätze stehen nur Instanzen mit gültigem Lizenzschlüssel zur Verfügung. "
                             "Lizenz unter System → Lizenz eintragen.")
    eigener = client is None
    client = client or lauf._client()
    try:
        abgeholt = await datenstand_abruf.holen(client, url, kopf, DATENSATZ)
    except datenstand_abruf.AbrufFehler as exc:
        raise AbgleichFehler(str(exc)) from exc
    finally:
        if eigener:
            await client.aclose()
    if abgeholt is None:
        raise AbgleichFehler("Der zentrale Server bietet noch keine Rastplätze an.")
    version = abgeholt.stand.version
    if bisher == version:
        return {"stand": version}
    eintraege = eintraege_pruefen(abgeholt.stand.inhalt["eintraege"])
    await ersetzen(db, eintraege)
    await db.commit()
    return {"stand": version, "anzahl": len(eintraege), "uebernommen": True}


async def einmal(sitzung_fabrik) -> None:
    """Für die Hintergrundschleife: eigene Sitzung, Fehler nur ins Log.

    Bereinigt wird auch ohne zentralen Server — der Spiegel kann von früher stammen."""
    if betriebsart.ist_hosting():
        return
    try:
        async with sitzung_fabrik() as db:
            await sid_bereinigen(db)
    except Exception:
        logger.warning("Rastplätze: SID-Bereinigung gescheitert", exc_info=True)
    if not ist_aktiv():
        return
    try:
        async with sitzung_fabrik() as db:
            ergebnis = await abgleichen(db)
        if ergebnis.get("fehler"):
            logger.info("Rastplatz-Abgleich: %s", ergebnis["fehler"])
    except Exception:
        logger.warning("Rastplatz-Abgleich gescheitert", exc_info=True)
