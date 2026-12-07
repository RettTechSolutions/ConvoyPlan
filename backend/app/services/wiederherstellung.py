"""Wiederherstellungspunkte: Konvois und Fahrzeuge einer Organisation zurückholen.

Wofür: Ein versehentlich gelöschter Konvoi (oder ein gelöschtes Fahrzeug) soll der
Org-Admin selbst zurückholen können, ohne dass jemand die Sicherung der ganzen
Instanz einspielt. Dazu hält je Organisation ein Punkt den Stand von ``convoys``,
``waypoints``, ``routes``, ``convoy_vehicles`` und ``vehicles`` fest — mit **allen**
Spalten, gelesen über ``org_export.zeile`` (eine neue Spalte landet damit von selbst im
Punkt). Der Stand wird als gzip-JSON in der Datenbank abgelegt, also im Backup.

Ein Punkt entsteht nur, wenn sich der Inhalt gegenüber dem jüngsten geändert hat; sonst
rückt dessen ``geprueft_at`` vor. Der Hash läuft über das **ungepackte** JSON, weil gzip
je Fassung der Bibliothek andere Bytes liefern darf.

Dieser Teil baut und räumt Punkte auf; die Regeln, was daraus wiederhergestellt wird,
folgen weiter unten in derselben Datei.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timedelta, timezone

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services.org_export import zeile

FORMAT = "convoyplan-wiederherstellung"
FORMAT_VERSION = 1

# Reihenfolge: Eltern vor Kindern (Konvois vor Wegpunkten usw.).
TABELLEN: tuple[type, ...] = (Convoy, Waypoint, Route, ConvoyVehicle, Vehicle)


async def _alembic_rev(db: AsyncSession) -> str | None:
    try:
        async with db.begin_nested():
            return await db.scalar(text("SELECT version_num FROM alembic_version LIMIT 1"))
    except Exception:  # noqa: BLE001 — fehlende Tabelle o. Ä.: kein Grund, den Punkt zu verweigern
        return None


def _sortiert(objekte, schluessel: tuple[str, ...]) -> list[dict]:
    zeilen = [zeile(o) for o in objekte]
    zeilen.sort(key=lambda z: tuple(str(z[k]) for k in schluessel))
    return zeilen


async def stand_lesen(db: AsyncSession, org_id) -> dict:
    """Der heutige Stand der Organisation, JSON-fähig und stabil sortiert."""
    async def alle(stmt):
        return (await db.execute(stmt)).scalars().all()

    convoys = await alle(select(Convoy).where(Convoy.organization_id == org_id))
    convoy_ids = [c.id for c in convoys]
    waypoints = await alle(select(Waypoint).where(Waypoint.convoy_id.in_(convoy_ids)))
    routes = await alle(select(Route).where(Route.convoy_id.in_(convoy_ids)))
    convoy_vehicles = await alle(select(ConvoyVehicle).where(ConvoyVehicle.convoy_id.in_(convoy_ids)))
    vehicles = await alle(select(Vehicle).where(Vehicle.org_id == org_id))

    stand = {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "alembic_rev": await _alembic_rev(db),
        "convoys": _sortiert(convoys, ("id",)),
        "waypoints": _sortiert(waypoints, ("id",)),
        "routes": _sortiert(routes, ("id",)),
        "convoy_vehicles": _sortiert(convoy_vehicles, ("convoy_id", "vehicle_id")),
        "vehicles": _sortiert(vehicles, ("id",)),
    }
    return jsonable_encoder(stand)


def packen(stand: dict) -> tuple[bytes, str]:
    """gzip-JSON des Stands und SHA-256 über das ungepackte JSON."""
    roh = json.dumps(stand, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return gzip.compress(roh, mtime=0), hashlib.sha256(roh).hexdigest()


def entpacken(daten: bytes) -> dict:
    return json.loads(gzip.decompress(daten).decode("utf-8"))


async def punkt_anlegen(
    db: AsyncSession, org: Organization, *, anlass: str, von: User | None
) -> tuple[Wiederherstellungspunkt, bool]:
    """Legt einen Punkt an — oder, bei gleichem Inhalt wie der jüngste, nur dessen Prüfzeit nach.

    Gibt den Punkt und ``True`` zurück, wenn er neu ist.
    """
    stand = await stand_lesen(db, org.id)
    # Die Schemastand-Kennung gehört nicht zum Inhalt: ein Update allein macht keinen neuen Punkt.
    inhalt = {k: v for k, v in stand.items() if k != "alembic_rev"}
    _, sha = packen(inhalt)

    juengster = (await db.execute(
        select(Wiederherstellungspunkt)
        .where(Wiederherstellungspunkt.organization_id == org.id)
        .order_by(Wiederherstellungspunkt.erstellt_at.desc())
        .limit(1)
    )).scalar_one_or_none()
    jetzt = datetime.now(timezone.utc)
    if juengster is not None and juengster.inhalt_sha256 == sha:
        juengster.geprueft_at = jetzt
        await db.flush()
        return juengster, False

    daten, _ = packen(stand)
    punkt = Wiederherstellungspunkt(
        organization_id=org.id,
        erstellt_at=jetzt,
        geprueft_at=jetzt,
        anlass=anlass,
        format_version=FORMAT_VERSION,
        alembic_rev=stand["alembic_rev"],
        inhalt_sha256=sha,
        groesse_bytes=len(daten),
        daten=daten,
        anzahl_konvois=len(stand["convoys"]),
        anzahl_fahrzeuge=len(stand["vehicles"]),
        erstellt_von=von.id if von is not None else None,
    )
    db.add(punkt)
    await db.flush()
    return punkt, True


async def alte_loeschen(db: AsyncSession, *, tage: int) -> int:
    """Löscht Punkte älter als ``tage`` — den jüngsten je Organisation nie."""
    grenze = datetime.now(timezone.utc) - timedelta(days=tage)
    juengste = (
        select(
            Wiederherstellungspunkt.id,
            func.row_number().over(
                partition_by=Wiederherstellungspunkt.organization_id,
                order_by=Wiederherstellungspunkt.erstellt_at.desc(),
            ).label("rang"),
        ).subquery()
    )
    behalten = select(juengste.c.id).where(juengste.c.rang == 1)
    ergebnis = await db.execute(
        delete(Wiederherstellungspunkt)
        .where(Wiederherstellungspunkt.erstellt_at < grenze)
        .where(Wiederherstellungspunkt.id.not_in(behalten))
    )
    return ergebnis.rowcount or 0
