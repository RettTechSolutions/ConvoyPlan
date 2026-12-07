"""Import der Rastplätze (OSM oder SID) als Hintergrundauftrag: starten, Stand abfragen.

Eine Vorschau für ein ganzes Land wartet bis zu zwei Minuten auf Overpass, mit
Wiederholungen länger. Als eine HTTP-Anfrage gab ein Proxy davor auf (502 ohne
Text, gemeldet für Deutschland). Deshalb antworten Vorschau und Übernahme sofort
mit dem Auftrag, und das Portal fragt `GET …/osm/auftrag` ab.

- **Der Stand liegt in der Datenbank** (`system_settings`, `SCHLUESSEL`), nicht im
  Speicher: jeder Knoten liest ihn, und ein Neuladen der Seite zeigt den laufenden
  Auftrag wieder. Gerechnet wird in dem Prozess, der ihn gestartet hat.
- **Einer zur Zeit**, über beide Quellen (`QUELLEN`): beide schreiben in dieselbe
  Tabelle. Derselbe Auftrag (Quelle, Art und Land) noch einmal gibt den laufenden
  zurück, ein anderer wird abgewiesen (`AuftragBesetzt`) — zwei Übernahmen
  gleichzeitig schrieben über denselben Bestand.
- **Ein Auftrag, der länger als `FRIST` läuft, ist abgebrochen** (Neustart mitten im
  Import); `lesen` meldet ihn als Fehler, ein neuer darf starten. Die Frist liegt
  über allem, was `rastplatz_osm_lauf.holen` mit Wiederholungen dauern kann.

Die Regeln (`lesen`, `besetzt`) sind rein; `starten` und `_ausfuehren` führen aus.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
from app.models.settings import SystemSetting
from app.services import rastplatz_osm_lauf as lauf
from app.services import rastplatz_sid_lauf as sid_lauf

logger = logging.getLogger(__name__)

SCHLUESSEL = "rastplaetze.osm_auftrag"
FRIST = timedelta(minutes=30)
ARTEN = ("vorschau", "uebernehmen")
QUELLEN = ("osm", "sid")

# Laufende Aufgaben, damit der Garbage Collector sie nicht mitten im Lauf einsammelt.
_aufgaben: set[asyncio.Task] = set()


class AuftragBesetzt(Exception):
    def __init__(self, auftrag: dict):
        super().__init__(auftrag)
        self.auftrag = auftrag


def _jetzt() -> datetime:
    return datetime.now(UTC)


def lesen(roh: str | None, jetzt: datetime) -> dict | None:
    """Gespeicherter Auftrag, wie das Portal ihn sieht — ein liegengebliebener als Fehler."""
    if not roh:
        return None
    try:
        a = json.loads(roh)
        gestartet = datetime.fromisoformat(a["gestartet"])
    except (ValueError, KeyError, TypeError):
        return None
    if a.get("zustand") == "laeuft" and jetzt - gestartet > FRIST:
        return {**a, "zustand": "fehler", "beendet": None,
                "fehler": "Der Import wurde abgebrochen (Neustart des Servers?) — nichts übernommen, "
                          "falls es eine Übernahme war. Erneut starten."}
    return a


def besetzt(vorhanden: dict | None) -> dict | None:
    """Der laufende Auftrag, der einen neuen verhindert — oder None."""
    if vorhanden is None or vorhanden.get("zustand") != "laeuft":
        return None
    return vorhanden


def gleich(a: dict, art: str, land: str, quelle: str = "osm") -> bool:
    # Aufträge von vor dem SID-Import tragen keine Quelle: sie waren OSM.
    return a.get("art") == art and a.get("land") == land and a.get("quelle", "osm") == quelle


async def aktuell(db: AsyncSession) -> dict | None:
    row = await db.get(SystemSetting, SCHLUESSEL)
    return lesen(row.value if row else None, _jetzt())


async def _schreiben(db: AsyncSession, auftrag: dict) -> None:
    wert = json.dumps(auftrag, ensure_ascii=False)
    row = await db.get(SystemSetting, SCHLUESSEL)
    if row is None:
        db.add(SystemSetting(key=SCHLUESSEL, value=wert))
    else:
        row.value = wert
    await db.commit()


Abschluss = Callable[[AsyncSession, dict], Awaitable[None]]


async def starten(db: AsyncSession, art: str, land: str, abschluss: Abschluss | None = None,
                  quelle: str = "osm") -> dict:
    """Auftrag anlegen und im Hintergrund ausführen. Gibt den Auftrag zurück.

    `abschluss` läuft nach einer gelungenen Übernahme in derselben Sitzung (Protokoll).
    """
    if art not in ARTEN or quelle not in QUELLEN:
        raise ValueError(f"{quelle}/{art}")
    # Die Zeile sperren, damit zwei Knoten nicht gleichzeitig starten.
    row = (await db.execute(
        select(SystemSetting).where(SystemSetting.key == SCHLUESSEL).with_for_update()
    )).scalar_one_or_none()
    vorhanden = lesen(row.value if row else None, _jetzt())
    if (laufend := besetzt(vorhanden)) is not None:
        await db.rollback()
        if gleich(laufend, art, land, quelle):
            return laufend
        raise AuftragBesetzt(laufend)
    auftrag = {"id": str(uuid.uuid4()), "quelle": quelle, "art": art, "land": land, "zustand": "laeuft",
               "gestartet": _jetzt().isoformat(), "beendet": None, "ergebnis": None, "fehler": None}
    wert = json.dumps(auftrag, ensure_ascii=False)
    try:
        if row is None:
            db.add(SystemSetting(key=SCHLUESSEL, value=wert))
        else:
            row.value = wert
        await db.commit()
    except IntegrityError:  # ein anderer Knoten hat die Zeile gerade angelegt
        await db.rollback()
        jetzt = await aktuell(db)
        if jetzt and jetzt.get("zustand") == "laeuft":
            if gleich(jetzt, art, land, quelle):
                return jetzt
            raise AuftragBesetzt(jetzt) from None
        raise
    aufgabe = asyncio.create_task(_ausfuehren(auftrag, abschluss))
    _aufgaben.add(aufgabe)
    aufgabe.add_done_callback(_aufgaben.discard)
    return auftrag


async def _ausfuehren(auftrag: dict, abschluss: Abschluss | None) -> None:
    ergebnis: dict | None = None
    fehler: str | None = None
    try:
        async with AsyncSessionLocal() as db:
            sid = auftrag.get("quelle") == "sid"
            if auftrag["art"] == "vorschau":
                ergebnis = await (sid_lauf.vorschau(db) if sid else lauf.vorschau(db, auftrag["land"]))
            else:
                ergebnis = await (sid_lauf.uebernehmen(db) if sid else lauf.uebernehmen(db, auftrag["land"]))
                if abschluss is not None:
                    await abschluss(db, ergebnis)
    except lauf.ImportFehler as exc:
        fehler = str(exc)
    except Exception:
        logger.exception("Import der Rastplätze (%s, %s, %s) gescheitert", auftrag.get("quelle", "osm"),
                         auftrag["art"], auftrag["land"])
        fehler = "Interner Fehler beim Import — nichts übernommen. Details im Protokoll des Servers."
    fertig = {**auftrag, "zustand": "fehler" if fehler else "fertig", "beendet": _jetzt().isoformat(),
              "ergebnis": ergebnis if not fehler else None, "fehler": fehler}
    try:
        async with AsyncSessionLocal() as db:
            # Nur den eigenen Auftrag abschließen: ein über die Frist gelaufener kann ersetzt worden sein.
            row = await db.get(SystemSetting, SCHLUESSEL)
            gespeichert = json.loads(row.value) if row and row.value else None
            if gespeichert is None or gespeichert.get("id") == auftrag["id"]:
                await _schreiben(db, fertig)
    except Exception:
        logger.exception("Stand des Rastplatz-Imports nicht gespeichert")
