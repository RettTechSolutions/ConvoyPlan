"""Wiederherstellung gegen die Datenbank: den Plan aus ``wiederherstellung`` ausführen.

Die Regeln (was fehlt, was zurückkommt, welche Hinweise) stehen ohne Datenbank in
``services/wiederherstellung.py``; hier wird nur gelesen, was die Regeln brauchen
(``heute_lesen``), und geschrieben, was sie entscheiden.

Drei Dinge, die man kennen muss:

- **Serialisiert über die Organisationszeile** (``SELECT … FOR UPDATE``). Zwei Admins, die
  gleichzeitig dasselbe zurückholen, laufen nacheinander; der zweite liest danach den neuen
  Stand und bekommt ``NichtMehrFehlend`` (409), nicht die Verletzung des Primärschlüssels.
  Rutscht trotzdem eine durch (ein anderer Schreibweg legt dieselbe ID an), wird aus der
  Eindeutigkeitsverletzung (SQLSTATE 23505) ebenfalls ``NichtMehrFehlend``. Jeder andere
  Integritätsfehler — etwa ein Punkt von vor einer Migration, dem eine heute verpflichtende
  Spalte ohne Standard fehlt — ist ein ``ValueError`` mit Text, kein „nicht mehr fehlend“.
- **Eine Transaktion** samt Audit-Eintrag: Scheitert eine Zeile, kommt nichts zurück, und
  ein Protokoll ohne Wiederherstellung (oder umgekehrt) gibt es nicht. Deshalb
  ``audit.eintrag`` statt ``audit.record`` — das schluckt Fehler per Rollback.
- **Eingefügt per Core** (``insert(Model.__table__)``), nicht über ORM-Objekte: die Zeilen
  bringen ihre alten IDs und Zeitstempel mit, und ``onupdate``/Ereignisse der Modelle sollen
  daran nichts ändern.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from fastapi import Request
from sqlalchemy import func, inspect, insert, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization
from app.models.route import Route
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import audit
from app.services.wiederherstellung import (
    REIHENFOLGE,
    Fehlend,
    Heute,
    NichtMehrFehlend,
    entpacken,
    fehlend,
    format_pruefen,
    planen,
    zeile_zurueck,
)

_MODELL: dict[str, type] = {
    "convoys": Convoy,
    "routes": Route,
    "waypoints": Waypoint,
    "vehicles": Vehicle,
    "convoy_vehicles": ConvoyVehicle,
}

_EINDEUTIG = "23505"  # unique_violation


@dataclass
class Ergebnis:
    konvois: int
    fahrzeuge: int
    hinweise: list[str] = field(default_factory=list)


def _ids(werte) -> set[uuid.UUID]:
    return {w if isinstance(w, uuid.UUID) else uuid.UUID(str(w)) for w in werte if w is not None}


async def heute_lesen(db: AsyncSession, org_id, *, stand: dict | None = None) -> Heute:
    """Was die Organisation heute hat.

    Mit ``stand`` werden zusätzlich die Verweise des Punkts geprüft: Welche Besitzer gibt es
    noch (``nutzer_ids``), und welche Fahrzeuge aus seinen Zuordnungen gibt es noch — auch
    solche einer anderen Organisation (Leihfahrzeug), deren Zuordnung sonst wegfiele.
    """
    konvoi_status = dict((await db.execute(
        select(Convoy.id, Convoy.status).where(Convoy.organization_id == org_id)
    )).all())
    fahrzeug_ids = set((await db.execute(
        select(Vehicle.id).where(Vehicle.org_id == org_id)
    )).scalars().all())
    naechste = {
        kid: (hoechste + 1)
        for kid, hoechste in (await db.execute(
            select(ConvoyVehicle.convoy_id, func.max(ConvoyVehicle.position))
            .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
            .where(Convoy.organization_id == org_id)
            .group_by(ConvoyVehicle.convoy_id)
        )).all()
    }

    nutzer_ids: set[uuid.UUID] = set()
    if stand is not None:
        besitzer = _ids(
            z.get("owner_id") for t in ("convoys", "vehicles") for z in stand.get(t, [])
        )
        if besitzer:
            nutzer_ids = set((await db.execute(
                select(User.id).where(User.id.in_(besitzer))
            )).scalars().all())
        fremde = _ids(z.get("vehicle_id") for z in stand.get("convoy_vehicles", [])) - fahrzeug_ids
        if fremde:
            fahrzeug_ids |= set((await db.execute(
                select(Vehicle.id).where(Vehicle.id.in_(fremde))
            )).scalars().all())

    return Heute(
        konvoi_ids=set(konvoi_status),
        fahrzeug_ids=fahrzeug_ids,
        konvoi_status=konvoi_status,
        naechste_position={kid: naechste.get(kid, 0) for kid in konvoi_status},
        nutzer_ids=nutzer_ids,
    )


async def _stand(db: AsyncSession, org_id, punkt_id) -> tuple[Wiederherstellungspunkt, dict]:
    """Der Punkt der Organisation und sein Stand — ``LookupError``, wenn er nicht ihr gehört."""
    punkt = (await db.execute(
        select(Wiederherstellungspunkt).where(
            Wiederherstellungspunkt.id == punkt_id,
            Wiederherstellungspunkt.organization_id == org_id,
        )
    )).scalar_one_or_none()
    if punkt is None:
        raise LookupError("Wiederherstellungspunkt nicht gefunden")
    stand = entpacken(punkt.daten)
    format_pruefen(stand)
    return punkt, stand


async def fehlend_fuer(db: AsyncSession, org: Organization, punkt_id) -> Fehlend:
    """Was der Punkt hat und heute fehlt (Vorschau im Portal)."""
    _, stand = await _stand(db, org.id, punkt_id)
    return fehlend(stand, await heute_lesen(db, org.id, stand=stand))


def _sqlstate(fehler: DataError | IntegrityError) -> str | None:
    orig = fehler.orig
    for kandidat in (orig, getattr(orig, "__cause__", None)):
        code = getattr(kandidat, "sqlstate", None) or getattr(kandidat, "pgcode", None)
        if code:
            return str(code)
    return None


def _spalten(modell: type, werte: dict) -> dict:
    """Attributnamen des Modells → Spaltennamen der Tabelle (für ``insert(__table__)``)."""
    namen = {a.key: a.columns[0].name for a in inspect(modell).column_attrs}
    return {namen[k]: v for k, v in werte.items()}


async def wiederherstellen(
    db: AsyncSession,
    org: Organization,
    punkt_id,
    *,
    konvois,
    fahrzeuge,
    admin: User,
    request: Request | None,
) -> Ergebnis:
    """Holt die gewählten Konvois und Fahrzeuge aus dem Punkt zurück — alles oder nichts.

    ``LookupError``: Punkt unbekannt oder fremd. ``NichtMehrFehlend``: eine Auswahl gibt es
    heute (wieder) oder sie steht nicht im Punkt. ``ValueError``: Format unbekannt oder der
    Punkt passt nicht zum heutigen Schema.
    """
    # Nach einem Rollback sind die ORM-Objekte abgelaufen; was danach gebraucht wird, vorher merken.
    org_id, admin_id, admin_email = org.id, admin.id, admin.email
    konvois, fahrzeuge = _ids(konvois), _ids(fahrzeuge)

    try:
        # Gleichzeitige Läufe derselben Organisation nacheinander.
        await db.execute(select(Organization.id).where(Organization.id == org_id).with_for_update())
        punkt, stand = await _stand(db, org_id, punkt_id)
        heute = await heute_lesen(db, org_id, stand=stand)
        plan = planen(stand, heute, konvois=konvois, fahrzeuge=fahrzeuge, admin_id=admin_id)
    except Exception:
        await db.rollback()  # die Sperre nicht bis zum Ende der Anfrage halten
        raise

    try:
        for tabelle in REIHENFOLGE:
            modell = _MODELL[tabelle]
            for roh in plan.zeilen[tabelle]:
                werte = zeile_zurueck(modell, roh)
                # Der Punkt gehört der Organisation; was er zurückschreibt, auch.
                if modell is Convoy:
                    werte["organization_id"] = org_id
                elif modell is Vehicle:
                    werte["org_id"] = org_id
                await db.execute(insert(modell.__table__).values(**_spalten(modell, werte)))

        db.add(audit.eintrag(
            audit.ORG_WIEDERHERGESTELLT, request=request, actor_id=admin_id,
            actor_email=admin_email, org_id=org_id, target_type="organization",
            target_id=str(org_id),
            detail={
                "punkt_id": str(punkt.id),
                "punkt_erstellt_at": punkt.erstellt_at.isoformat(),
                "konvois": sorted(str(z["id"]) for z in plan.zeilen["convoys"]),
                "fahrzeuge": sorted(str(z["id"]) for z in plan.zeilen["vehicles"]),
                "hinweise": len(plan.hinweise),
            },
        ))
        await db.commit()
    except (IntegrityError, DataError) as fehler:
        await db.rollback()
        if not isinstance(fehler, IntegrityError) or _sqlstate(fehler) != _EINDEUTIG:
            raise ValueError(
                "Der Wiederherstellungspunkt passt nicht zum heutigen Stand der Datenbank; "
                "es wurde nichts zurückgeholt."
            ) from fehler
        # Jemand war schneller. Welche Auswahl es inzwischen gibt, sagt der neue Stand.
        jetzt = await heute_lesen(db, org_id)
        schon_da = (konvois & jetzt.konvoi_ids) | (fahrzeuge & jetzt.fahrzeug_ids)
        raise NichtMehrFehlend(schon_da or (konvois | fahrzeuge)) from fehler

    return Ergebnis(
        konvois=len(plan.zeilen["convoys"]),
        fahrzeuge=len(plan.zeilen["vehicles"]),
        hinweise=plan.hinweise,
    )
