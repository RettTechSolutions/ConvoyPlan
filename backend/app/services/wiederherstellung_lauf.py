"""Wiederherstellung gegen die Datenbank: den Plan aus ``wiederherstellung`` ausführen.

Die Regeln (was fehlt, was zurückkommt, welche Hinweise) stehen ohne Datenbank in
``services/wiederherstellung.py``; hier wird nur gelesen, was die Regeln brauchen
(``heute_lesen``), und geschrieben, was sie entscheiden.

Drei Dinge, die man kennen muss:

- **Serialisiert über die Organisationszeile** (``SELECT … FOR NO KEY UPDATE``: Das Teilen eines
  Konvois hält den Stamm und fasst per Fremdschlüssel die Organisation an, hier ist es
  umgekehrt — mit ``FOR UPDATE`` warteten beide aufeinander). Zwei Admins, die
  gleichzeitig dasselbe zurückholen, laufen nacheinander; der zweite liest danach den neuen
  Stand und bekommt ``NichtMehrFehlend`` (409), nicht die Verletzung des Primärschlüssels.
  Rutscht trotzdem eine durch (ein anderer Schreibweg legt dieselbe ID an), wird aus der
  Eindeutigkeitsverletzung (SQLSTATE 23505) ebenfalls ``NichtMehrFehlend``. Jeder andere
  Integritätsfehler — etwa ein Punkt von vor einer Migration, dem eine heute verpflichtende
  Spalte ohne Standard fehlt — ist ein ``ValueError`` mit Text, kein „nicht mehr fehlend“.
  Die Ausnahme ist die Fremdschlüsselverletzung (23503): Dann ist ein Ziel zwischen Planen
  und Einfügen verschwunden (etwa der Planungs-Konvoi, in den ein Fahrzeug zurückkommen
  sollte) — ``InzwischenGeaendert``, neu laden hilft.
- **Eine Transaktion** samt Audit-Eintrag: Scheitert eine Zeile, kommt nichts zurück, und
  ein Protokoll ohne Wiederherstellung (oder umgekehrt) gibt es nicht. Deshalb
  ``audit.eintrag`` statt ``audit.record`` — das schluckt Fehler per Rollback.
- **Jeder Fehler rollt zurück**, bevor er weitergeht: sonst hielte die Sitzung die Sperre
  auf der Organisationszeile bis zum Ende der Anfrage.
- **Ein neuer Lese-Link.** ``convoys.share_token`` ist der Lese-Link ``/share/<token>``, und
  neu erzeugen lässt er sich sonst nirgends. Wer einen Konvoi gelöscht hat, hat damit auch den
  Link widerrufen — ein zurückgeholter Konvoi bekommt deshalb einen neuen, mit Hinweis. Die
  Teilen-Links mit Passwort (``convoy_share_links``) stehen nicht im Punkt und kommen nicht zurück.
- **Kartengebiet** (``services/kartengebiet.py``): Start, Ziel und Wegpunkte zurückgeholter
  Konvois werden geprüft wie beim Setzen, aber nicht abgewiesen — wer wiederherstellt, soll
  seine Daten bekommen; verbindlich ist die Routenberechnung, sie lehnt ab. Außerhalb Liegendes
  steht als Hinweis im Ergebnis; ist das Gebiet nicht bestimmbar, wird nicht geprüft.
- **Geteilte Konvois** (``services/gruppen.py``): Kommt eine Gruppe zurück, deren Stamm es noch
  gibt, wird der Stamm gesperrt, bevor der heutige Stand gelesen wird — sonst plante jemand
  dazwischen ein Fahrzeug ein, das die Gruppe mitbringt. Ebenso die Konvois, in denen ein
  zurückkommendes Fahrzeug wieder eingeplant wird. Fahrzeuge, die schon in der Familie
  stehen, bleiben mit Hinweis draußen.
- **Eingefügt per Core** (``insert(Model.__table__)``), nicht über ORM-Objekte: die Zeilen
  bringen ihre alten IDs und Zeitstempel mit, und ``onupdate``/Ereignisse der Modelle sollen
  daran nichts ändern.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import func, inspect, insert, select, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.organization import Organization
from app.models.route import Route
from app.models.settings import SystemSetting
from app.models.user import User
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.models.wiederherstellungspunkt import Wiederherstellungspunkt
from app.services import audit, gruppen, knoten
from app.services import kartengebiet as kg
from app.services.wiederherstellung import (
    REIHENFOLGE,
    Fehlend,
    Heute,
    ORTSZEIT,
    NichtMehrFehlend,
    alte_loeschen,
    entpacken,
    fehlend,
    format_pruefen,
    nacht_faellig,
    planen,
    punkt_anlegen,
    stamm_im_punkt,
    tagesbeginn,
    zeile_zurueck,
)

logger = logging.getLogger(__name__)

_MODELL: dict[str, type] = {
    "convoys": Convoy,
    "routes": Route,
    "waypoints": Waypoint,
    "vehicles": Vehicle,
    "convoy_vehicles": ConvoyVehicle,
}

_EINDEUTIG = "23505"  # unique_violation
_FREMDSCHLUESSEL = "23503"  # foreign_key_violation


class InzwischenGeaendert(Exception):
    """Ein Ziel der Wiederherstellung ist zwischen Planen und Einfügen verschwunden."""

    MELDUNG = "Inzwischen geändert — bitte neu laden und erneut versuchen."

    def __init__(self) -> None:
        super().__init__(self.MELDUNG)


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

    staemme = dict((await db.execute(
        select(Convoy.id, Convoy.parent_convoy_id).where(
            Convoy.organization_id == org_id,
            Convoy.parent_convoy_id.is_not(None), Convoy.geteilt_at.is_not(None),
        )
    )).all())
    fahrzeuge_je_konvoi: dict[uuid.UUID, set[uuid.UUID]] = {}
    for kid, fid in await db.execute(
        select(ConvoyVehicle.convoy_id, ConvoyVehicle.vehicle_id)
        .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
        .where(Convoy.organization_id == org_id)
    ):
        fahrzeuge_je_konvoi.setdefault(kid, set()).add(fid)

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
        staemme=staemme,
        fahrzeuge_je_konvoi=fahrzeuge_je_konvoi,
    )


async def _stand(db: AsyncSession, org_id, punkt_id) -> tuple[Wiederherstellungspunkt, dict]:
    """Der Punkt der Organisation und sein Stand — ``LookupError``, wenn er nicht ihr gehört."""
    punkt = (await db.execute(
        select(Wiederherstellungspunkt).where(
            Wiederherstellungspunkt.id == punkt_id,
            Wiederherstellungspunkt.organization_id == org_id,
        ).options(undefer(Wiederherstellungspunkt.daten))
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


def _lage(punkt) -> tuple[float, float] | None:
    """(lat, lon) aus dem GeoJSON-Punkt einer Zeile des Punkts, sonst ``None``."""
    try:
        lon, lat = punkt["coordinates"][:2]
        return float(lat), float(lon)
    except (TypeError, KeyError, ValueError, IndexError):
        return None


def gebiet_hinweise(gebiet: kg.Gebiet, zeilen: dict[str, list[dict]]) -> list[str]:
    """Je zurückkommendem Konvoi die Punkte außerhalb des Kartengebiets — ohne Datenbank."""
    hinweise = []
    for k in zeilen["convoys"]:
        punkte = []
        for spalte, bezeichnung in (("start_point", "Startpunkt"), ("end_point", "Ziel")):
            lage = _lage(k.get(spalte))
            if lage is not None:
                punkte.append((bezeichnung, *lage))
        for w in zeilen["waypoints"]:
            if str(w.get("convoy_id")) == str(k["id"]):
                lage = _lage(w.get("location"))
                if lage is not None:
                    punkte.append((f"Wegpunkt „{w.get('name') or '?'}“", *lage))
        raus = kg.ausserhalb(gebiet, punkte)
        if raus:
            hinweise.append(
                f"Konvoi „{k.get('name') or '?'}“: {kg.ausserhalb_text(raus, gebiet)} "
                "Die Route lässt sich erst wieder berechnen, wenn diese Punkte im Gebiet liegen."
            )
    return hinweise


async def _gebiet_pruefen(db: AsyncSession, org_id, zeilen: dict[str, list[dict]]) -> list[str]:
    """Wie ``convoys._gebiet_pruefen``, nicht streng: nicht bestimmbar = nicht geprüft."""
    if not zeilen["convoys"]:
        return []
    try:
        gebiet = await kg.gebiet_fuer_org(db, org_id)
    except kg.KartengebietUnbekannt as exc:
        logger.info("Kartengebiet für %s nicht bestimmbar, Wiederherstellung ungeprüft: %s", org_id, exc)
        return []
    return [] if gebiet is None else gebiet_hinweise(gebiet, zeilen)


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
    heute (wieder) oder sie steht nicht im Punkt. ``InzwischenGeaendert``: ein Ziel ist
    gleichzeitig verschwunden. ``ValueError``: Format unbekannt oder der Punkt passt nicht
    zum heutigen Schema.
    """
    # Nach einem Rollback sind die ORM-Objekte abgelaufen; was danach gebraucht wird, vorher merken.
    org_id, admin_id, admin_email = org.id, admin.id, admin.email
    konvois, fahrzeuge = _ids(konvois), _ids(fahrzeuge)

    try:
        # Gleichzeitige Läufe derselben Organisation nacheinander.
        await db.execute(
            select(Organization.id).where(Organization.id == org_id).with_for_update(key_share=True)
        )
        punkt, stand = await _stand(db, org_id, punkt_id)
        betroffen = {
            s for k in stand.get("convoys", [])
            if uuid.UUID(str(k["id"])) in konvois and (s := stamm_im_punkt(k)) is not None
        } | _ids(
            cv["convoy_id"] for cv in stand.get("convoy_vehicles", [])
            if uuid.UUID(str(cv["vehicle_id"])) in fahrzeuge
        )
        await gruppen.sperren_alle(db, betroffen)
        heute = await heute_lesen(db, org_id, stand=stand)
        plan = planen(stand, heute, konvois=konvois, fahrzeuge=fahrzeuge, admin_id=admin_id)
        plan.hinweise.extend(await _gebiet_pruefen(db, org_id, plan.zeilen))
        for k in plan.zeilen["convoys"]:
            plan.hinweise.append(
                f"Konvoi „{k.get('name') or '?'}“ hat einen neuen Lese-Link; der frühere gilt nicht mehr."
            )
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
                    # Der alte Lese-Link wurde mit dem Konvoi widerrufen (Kopf der Datei).
                    werte["share_token"] = uuid.uuid4()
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
        zustand = _sqlstate(fehler) if isinstance(fehler, IntegrityError) else None
        if zustand == _FREMDSCHLUESSEL:
            raise InzwischenGeaendert() from fehler
        if zustand != _EINDEUTIG:
            raise ValueError(
                "Der Wiederherstellungspunkt passt nicht zum heutigen Stand der Datenbank; "
                "es wurde nichts zurückgeholt."
            ) from fehler
        # Jemand war schneller. Welche Auswahl es inzwischen gibt, sagt der neue Stand.
        jetzt = await heute_lesen(db, org_id)
        schon_da = (konvois & jetzt.konvoi_ids) | (fahrzeuge & jetzt.fahrzeug_ids)
        raise NichtMehrFehlend(schon_da or (konvois | fahrzeuge)) from fehler
    except BaseException:
        # Auch Abbruch (CancelledError) und Unerwartetes: die Sperre sofort freigeben.
        await db.rollback()
        raise

    for k in plan.zeilen["convoys"]:
        if (stamm := stamm_im_punkt(k)) is not None:
            gruppen.merken(str(k["id"]), str(stamm))

    return Ergebnis(
        konvois=len(plan.zeilen["convoys"]),
        fahrzeuge=len(plan.zeilen["vehicles"]),
        hinweise=plan.hinweise,
    )


# ---------------------------------------------------------------------------
# Manuelle Punkte und der nächtliche Lauf
# ---------------------------------------------------------------------------

LAUF_SCHLUESSEL = "wiederherstellung.letzter_lauf"
SPERRE = knoten.sperrschluessel("wiederherstellung")
TAKT_S = 600


async def manuelle_heute(db: AsyncSession, org_id, jetzt: datetime | None = None) -> int:
    """Manuelle Punkte der Organisation seit Mitternacht (Ortszeit)."""
    ab = tagesbeginn(jetzt or datetime.now(timezone.utc))
    return await db.scalar(
        select(func.count()).select_from(Wiederherstellungspunkt).where(
            Wiederherstellungspunkt.organization_id == org_id,
            Wiederherstellungspunkt.anlass == "manuell",
            Wiederherstellungspunkt.erstellt_at >= ab,
        )
    ) or 0


async def nachtlauf(db: AsyncSession, jetzt: datetime) -> int:
    """Ab 02:30 Ortszeit einmal je Kalendertag: je Organisation ein Punkt, danach aufräumen.

    Gibt die Zahl neuer Punkte zurück. Jede Organisation in eigener Sitzung — scheitert eine,
    kommen die übrigen trotzdem dran. Der Merker wird erst am Ende gesetzt: Bricht der Lauf ab,
    holt ihn der nächste Durchgang nach, und unveränderte Organisationen legen dabei nichts an.
    """
    merker = await db.get(SystemSetting, LAUF_SCHLUESSEL)
    if not nacht_faellig(jetzt, merker.value if merker is not None else None):
        return 0

    org_ids = (await db.execute(
        select(Organization.id).where(Organization.is_demo.is_(False)).order_by(Organization.created_at)
    )).scalars().all()
    neu = 0
    for org_id in org_ids:
        try:
            async with AsyncSessionLocal() as sitzung:
                org = await sitzung.get(Organization, org_id)
                if org is None or org.is_demo:
                    continue
                _, ist_neu = await punkt_anlegen(sitzung, org, anlass="zeitplan", von=None)
                await sitzung.commit()
                neu += int(ist_neu)
        except Exception:
            logger.exception("Wiederherstellungspunkt für Organisation %s gescheitert", org_id)

    geloescht = await alte_loeschen(db, tage=settings.retention_wiederherstellung_days)
    tag = jetzt.astimezone(ORTSZEIT).date().isoformat()
    merker = await db.get(SystemSetting, LAUF_SCHLUESSEL)
    if merker is None:
        db.add(SystemSetting(key=LAUF_SCHLUESSEL, value=tag))
    else:
        merker.value = tag
    await db.commit()
    logger.info("Wiederherstellungspunkte: %d neu, %d alte gelöscht", neu, geloescht)
    return neu


async def nachtlauf_gesperrt() -> int | None:
    """``nachtlauf`` unter der Sperre im Cluster. ``None``: ein anderer Knoten ist dran."""
    async with engine.connect() as conn:
        if not await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": SPERRE}):
            return None
        try:
            async with AsyncSessionLocal() as db:
                return await nachtlauf(db, datetime.now(timezone.utc))
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": SPERRE})


async def nacht_loop() -> None:
    """Alle zehn Minuten nachsehen, ob der nächtliche Lauf dran ist."""
    while True:
        try:
            await nachtlauf_gesperrt()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Nächtlicher Lauf der Wiederherstellungspunkte: unerwarteter Fehler")
        await asyncio.sleep(TAKT_S)
