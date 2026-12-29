"""Einen Konvoi teilen und Fahrzeuge zwischen Stamm und Gruppen verschieben.

Eine Gruppe ist ein Unterkonvoi mit ``geteilt_at`` (``services/gruppen.py``). Was am
Fahrzeug hängt (Status, Stärke, Betriebsstoff, Quittung, Position), zieht mit ihm um.
Verlauf und Fahrtaufzeichnung werden dagegen **kopiert**: Der Stamm braucht sie weiter
für Funklöcher und gemeinsame Halte.

``teilen`` und ``verschieben`` committen nicht. Sie sperren immer in derselben
Reihenfolge — erst den Stamm, dann die Zuordnungen nach Fahrzeug-ID —, wie jeder Weg,
der eine Zuordnung anlegt (``gruppen.sperren``). Nach dem Commit gehört ``nachziehen``
gerufen: Zwischenspeicher, die sonst eine Minute lang den alten Stand sähen.
"""

import asyncio
import copy
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone

import shapely
from geoalchemy2.shape import to_shape
from sqlalchemy import delete, exists, func, inspect, literal, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.models.convoy import Convoy, ConvoyVehicle
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.models.public_tracker import PublicTracker, PublicTrackerConvoy, VehiclePositionTrail
from app.models.route import Route
from app.models.vehicle_position import VehiclePosition
from app.models.waypoint import Waypoint
from app.services import fahrtaufzeichnung, gruppen, positionsverlauf
from app.services import geometry as geo_svc
from app.services.aktionsseite import MAX_KONVOIS, Strecke, strecke
from app.services.waypoint_order import is_pending, visiting_order

# Weiter weg ist ein Fahrzeug abgebogen; seine nächste Stelle auf der Route sagt dann
# nichts mehr. Es zählt die letzte, an der es noch auf ihr fuhr.
ABSEITS_M = 10_000.0
AUF_DER_ROUTE_M = 2_000.0

SPITZE = "spitzenführer"

ZIEL_UNGEFAEHR = (
    "Das Ziel der neuen Gruppe steht auf der Aktionsseite nur ungefähr. "
    "Soll es genau erscheinen, setze dort einen eigenen Zielpunkt."
)

# Was die Gruppe nicht vom Stamm übernimmt. Eine Ausschlussliste, damit eine neue
# Spalte von selbst mitkommt.
NICHT_UEBERNOMMEN = frozenset({
    "id", "name", "end_point", "ziel_zufahrt_ausnahme", "share_token", "created_at",
    "parent_convoy_id", "geteilt_at", "zusammengefuehrt_at", "marschfolge_vorher",
    "auto_aktivieren", "auto_teilen",
})


class Abgelehnt(Exception):
    """Teilen oder Verschieben geht so nicht; ``status`` ist der HTTP-Status."""

    def __init__(self, status: int, grund: str) -> None:
        self.status, self.grund = status, grund
        super().__init__(grund)


@dataclass(frozen=True)
class SeitenEintrag:
    """Wie die neue Gruppe auf einer Aktionsseite steht."""

    tracker_id: uuid.UUID
    display_name: str
    destination_label: str | None = None
    color: str | None = None


@dataclass
class Ergebnis:
    konvoi_id: uuid.UUID
    hinweise: list[str] = field(default_factory=list)
    seiten: list[PublicTracker] = field(default_factory=list)  # auf denen die Gruppe jetzt steht


# ── Vorauswahl der gemeinsamen Wegpunkte ───────────────────────────────────


def _stelle(linie: Strecke, spur: Sequence[tuple[float, float]]) -> float | None:
    """Wie weit ein Fahrzeug auf der Route kam; ``spur`` endet mit seiner Position."""
    if not spur:
        return None
    if linie.linie.distance(linie.meter(*spur[-1])) <= ABSEITS_M:
        return linie.entlang(*spur[-1])
    for lat, lon in reversed(spur[:-1]):
        # ``dwithin`` nutzt den Index der vorbereiteten Linie: Ein nachträglich
        # geteilter Konvoi hat Tausende Punkte abseits von ihr.
        if shapely.dwithin(linie.linie, linie.meter(lat, lon), AUF_DER_ROUTE_M):
            return linie.entlang(lat, lon)
    return None


def gemeinsame_wegpunkte(
    linie: Strecke | None,
    wegpunkte: Sequence[tuple[uuid.UUID, float, float]],
    positionen: Sequence[Sequence[tuple[float, float]]],
) -> list[uuid.UUID]:
    """Die Wegpunkte, an denen alle diese Fahrzeuge schon vorbei sind.

    ``wegpunkte`` als (Kennung, lat, lon) in Fahrtfolge, ``positionen`` je Fahrzeug
    seine Punkte bis zur aktuellen Position. Fahrzeuge ohne Stelle auf der Route
    zählen nicht mit."""
    if linie is None:
        return []
    shapely.prepare(linie.linie)
    stellen = [s for spur in positionen if (s := _stelle(linie, spur)) is not None]
    if not stellen:
        return []
    hinterste = min(stellen)
    ergebnis, bisher = [], 0.0
    for kennung, lat, lon in wegpunkte:
        # Monoton wie ``cumulative_along_route``: Wo die Route ein Stück doppelt fährt,
        # läge ein Halt der Rückfahrt sonst auf der Hinfahrt.
        bisher = max(bisher, linie.entlang(lat, lon))
        if bisher <= hinterste:
            ergebnis.append(kennung)
    return ergebnis


async def _routenpunkte(db: AsyncSession, convoy_id: uuid.UUID) -> list[tuple[float, float]]:
    geometrie = await db.scalar(select(Route.geometry).where(Route.convoy_id == convoy_id))
    return [] if geometrie is None else list(to_shape(geometrie).coords)


def _lage(wp: Waypoint) -> tuple[float, float] | None:
    c = geo_svc.waypoint_coords(wp)
    return None if c["lat"] is None else (c["lat"], c["lon"])


async def _wegpunkte(db: AsyncSession, convoy_id: uuid.UUID, route: list[tuple[float, float]]) -> list[Waypoint]:
    """In Fahrtfolge. Ein noch nicht einsortierter Vorschlag steht an seiner Stelle auf der
    Route des Stamms: Die Gruppe hat noch keine, an der er sich einordnen ließe."""
    wps = list((await db.scalars(
        select(Waypoint).where(Waypoint.convoy_id == convoy_id).order_by(Waypoint.order_index)
    )).all())
    if route and any(is_pending(w) for w in wps):
        return await asyncio.to_thread(visiting_order, wps, _lage, route)
    return wps


async def _spur(db: AsyncSession, convoy_id: uuid.UUID, pos: VehiclePosition) -> list[tuple[float, float]]:
    """Alle bekannten Punkte des Fahrzeugs bis zu seiner Position, aus Verlauf und
    Fahrtaufzeichnung — jede der beiden gibt es nur für manche Konvois."""
    punkte = []
    for tabelle in (VehiclePositionTrail, FahrtPunkt):
        punkte += (await db.execute(
            select(tabelle.recorded_at, tabelle.lat, tabelle.lon).where(
                tabelle.convoy_id == convoy_id, tabelle.vehicle_id == pos.vehicle_id,
                tabelle.recorded_at <= pos.recorded_at,
            )
        )).all()
    punkte.sort(key=lambda p: p[0])
    return [(lat, lon) for _, lat, lon in punkte] + [(pos.lat, pos.lon)]


async def vorauswahl(db: AsyncSession, convoy_id: uuid.UUID, vehicle_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    positionen = (await db.scalars(
        select(VehiclePosition).where(
            VehiclePosition.convoy_id == convoy_id, VehiclePosition.vehicle_id.in_(vehicle_ids)
        )
    )).all()
    route = await _routenpunkte(db, convoy_id)
    linie = strecke(route)
    if linie is None or not positionen:
        return []
    spuren = []
    for pos in positionen:
        abseits = linie.linie.distance(linie.meter(pos.lat, pos.lon)) > ABSEITS_M
        spuren.append(await _spur(db, convoy_id, pos) if abseits else [(pos.lat, pos.lon)])
    wegpunkte = [
        (w.id, *lage) for w in await _wegpunkte(db, convoy_id, route) if (lage := _lage(w)) is not None
    ]
    return await asyncio.to_thread(gemeinsame_wegpunkte, linie, wegpunkte, spuren)


# ── Bausteine der Transaktion ──────────────────────────────────────────────


async def _zuordnungen(db: AsyncSession, *convoy_ids: uuid.UUID):
    """Die Zuordnungen dieser Konvois, gesperrt. Als Spalten, nicht als Objekte: Beim
    Umzug ändert sich ihr Primärschlüssel."""
    return (await db.execute(
        select(
            ConvoyVehicle.convoy_id, ConvoyVehicle.vehicle_id, ConvoyVehicle.position,
            ConvoyVehicle.sonderfunktion,
        )
        .where(ConvoyVehicle.convoy_id.in_(convoy_ids))
        .order_by(ConvoyVehicle.vehicle_id)
        .with_for_update()
    )).all()


def _nach_marschfolge(zeilen) -> list:
    return sorted(zeilen, key=lambda z: (z.position, z.vehicle_id))


async def _nummerieren(db: AsyncSession, convoy_id: uuid.UUID, zeilen) -> None:
    for nr, z in enumerate(zeilen):
        await db.execute(
            update(ConvoyVehicle)
            .where(ConvoyVehicle.convoy_id == convoy_id, ConvoyVehicle.vehicle_id == z.vehicle_id)
            .values(position=nr)
            .execution_options(synchronize_session=False)
        )


async def _kopieren(db: AsyncSession, modell, von: uuid.UUID, nach: uuid.UUID, *bedingung, ohne=(), **neu) -> None:
    """Zeilen von ``von`` nach ``nach``; was dort schon steht, bleibt."""
    spalten = [c for c in modell.__table__.c if c.name not in ("convoy_id", *ohne)]
    await db.execute(
        pg_insert(modell.__table__)
        .from_select(
            ["convoy_id", *neu, *(c.name for c in spalten)],
            select(literal(nach), *neu.values(), *spalten).where(modell.convoy_id == von, *bedingung),
        )
        .on_conflict_do_nothing()
    )


async def _umziehen(
    db: AsyncSession, von: uuid.UUID, nach: uuid.UUID, fahrzeuge: list[uuid.UUID], wann: datetime,
    *, fahrt: bool = True,
) -> None:
    """Ohne ``fahrt`` bleibt die Fahrtaufzeichnung liegen: Kommt eine Gruppe zurück, steht
    ihr Abstecher nur in ihrem Bericht. Den Verlauf braucht der Stamm trotzdem."""
    ohne_abgleich = {"synchronize_session": False}
    await db.execute(
        update(ConvoyVehicle)
        .where(ConvoyVehicle.convoy_id == von, ConvoyVehicle.vehicle_id.in_(fahrzeuge))
        .values(convoy_id=nach, umgezogen_at=wann)
        .execution_options(**ohne_abgleich)
    )

    # Wer aus einem Konvoi genommen wird, lässt seine Position dort liegen. Kommt er
    # später zurück, stünden zwei da — die jüngere gilt.
    andere = aliased(VehiclePosition)

    def gegenstueck(konvoi, *bedingung):
        return exists().where(
            andere.convoy_id == konvoi, andere.vehicle_id == VehiclePosition.vehicle_id, *bedingung
        )

    for loeschen in (
        (VehiclePosition.convoy_id == nach, gegenstueck(von, andere.recorded_at >= VehiclePosition.recorded_at)),
        (VehiclePosition.convoy_id == von, gegenstueck(nach)),
    ):
        await db.execute(
            delete(VehiclePosition)
            .where(VehiclePosition.vehicle_id.in_(fahrzeuge), *loeschen)
            .execution_options(**ohne_abgleich)
        )
    await db.execute(
        update(VehiclePosition)
        .where(VehiclePosition.convoy_id == von, VehiclePosition.vehicle_id.in_(fahrzeuge))
        .values(convoy_id=nach)
        .execution_options(**ohne_abgleich)
    )

    await _kopieren(db, VehiclePositionTrail, von, nach, VehiclePositionTrail.vehicle_id.in_(fahrzeuge))
    if not fahrt:
        return
    await _kopieren(
        db, FahrtPunkt, von, nach, FahrtPunkt.vehicle_id.in_(fahrzeuge),
        ohne=("id",), id=func.gen_random_uuid(),
    )
    if not await db.scalar(select(exists().where(FahrtPlan.convoy_id == nach))):
        await _kopieren(db, FahrtPlan, von, nach, ohne=("id",), id=func.gen_random_uuid())


async def _bilanz_pruefen(db: AsyncSession, *convoy_ids: uuid.UUID, aendern: bool = False) -> None:
    """Mit freigegebener Bilanz zählte ein umziehendes Fahrzeug doppelt. Die Seiten
    bleiben bis zum Commit gesperrt, damit keine dazwischen freigegeben wird — mit
    ``aendern`` gleich zum Schreiben, denn eine lesende Sperre zu verschärfen kann im
    Deadlock enden."""
    seiten = (await db.execute(
        select(PublicTracker.title, PublicTracker.bilanz_freigegeben_at)
        .where(PublicTracker.id.in_(
            select(PublicTrackerConvoy.tracker_id).where(PublicTrackerConvoy.convoy_id.in_(convoy_ids))
        ))
        .order_by(PublicTracker.id)
        .with_for_update(read=not aendern, key_share=aendern)
    )).all()
    for titel, freigegeben in seiten:
        if freigegeben is not None:
            raise Abgelehnt(409, bilanz_grund(titel))


def bilanz_grund(titel: str) -> str:
    return f"Die Bilanz der Aktionsseite „{titel}“ ist freigegeben – bitte erst die Bilanz zurücknehmen."


def seite_gesperrt(seite: PublicTracker) -> str | None:
    """Warum auf diese Seite keine neue Gruppe kann; ``seite.convoys`` ist geladen."""
    if seite.bilanz_freigegeben_at is not None:
        return bilanz_grund(seite.title)
    if len(seite.convoys) >= MAX_KONVOIS:
        return f"Auf der Aktionsseite „{seite.title}“ stehen schon zehn Konvois – mehr gehen nicht."
    return None


async def seiten(db: AsyncSession, convoy_id: uuid.UUID, org_id: uuid.UUID) -> list[PublicTracker]:
    """Die Aktionsseiten der Organisation, auf denen dieser Konvoi steht."""
    return list(await db.scalars(
        select(PublicTracker)
        .where(
            PublicTracker.organization_id == org_id,
            exists().where(
                PublicTrackerConvoy.tracker_id == PublicTracker.id, PublicTrackerConvoy.convoy_id == convoy_id
            ),
        )
        .options(selectinload(PublicTracker.convoys))
        .order_by(PublicTracker.created_at.desc())
        # Beim Teilen erst nach der Sperre gelesen: Es zählt der Stand von jetzt.
        .execution_options(populate_existing=True)
    ))


async def _seiten_waehlen(
    db: AsyncSession, stamm: Convoy, eintraege: Sequence[SeitenEintrag]
) -> list[tuple[PublicTracker, SeitenEintrag]]:
    if not eintraege:
        return []
    vorhanden = {t.id: t for t in await seiten(db, stamm.id, stamm.organization_id)}
    gewaehlt = []
    for e in eintraege:
        t = vorhanden.get(e.tracker_id)
        if t is None:
            raise Abgelehnt(409, "Der Konvoi steht nicht mehr auf der gewählten Aktionsseite – bitte neu laden.")
        if (grund := seite_gesperrt(t)) is not None:
            raise Abgelehnt(409, grund)
        gewaehlt.append((t, e))
    return gewaehlt


def _ohne_spitze(name: str, vorher, nachher) -> list[str]:
    if any(z.sonderfunktion == SPITZE for z in vorher) and not any(z.sonderfunktion == SPITZE for z in nachher):
        return [f"„{name}“ hat keinen Spitzenführer mehr."]
    return []


# ── Teilen ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Aufbruch:
    """Wer geht, wer bleibt und auf welche Aktionsseiten die Gruppe kommt; alles gesperrt."""

    gehen: list
    bleiben: list
    auf_seiten: list

    @property
    def marschfolge(self) -> list[str]:
        return [str(z.vehicle_id) for z in _nach_marschfolge([*self.gehen, *self.bleiben])]


async def aufbruch_pruefen(
    db: AsyncSession, stamm: Convoy, gewaehlt: set[uuid.UUID], aktionsseiten: Sequence[SeitenEintrag]
) -> Aufbruch:
    await _bilanz_pruefen(db, stamm.id, aendern=bool(aktionsseiten))
    auf_seiten = await _seiten_waehlen(db, stamm, aktionsseiten)

    alle = _nach_marschfolge(await _zuordnungen(db, stamm.id))
    if not gewaehlt <= {z.vehicle_id for z in alle}:
        raise Abgelehnt(409, "Ein gewähltes Fahrzeug steht nicht mehr in diesem Konvoi – bitte neu laden.")
    gehen = [z for z in alle if z.vehicle_id in gewaehlt]
    bleiben = [z for z in alle if z.vehicle_id not in gewaehlt]
    if not bleiben:
        raise Abgelehnt(422, "Mindestens ein Fahrzeug muss im Konvoi bleiben.")
    return Aufbruch(gehen, bleiben, auf_seiten)


async def losfahren(
    db: AsyncSession, stamm: Convoy, gruppe_id: uuid.UUID, a: Aufbruch, wann: datetime
) -> Ergebnis:
    """Die Fahrzeuge in die schon angelegte Gruppe."""
    await _umziehen(db, stamm.id, gruppe_id, [z.vehicle_id for z in a.gehen], wann)
    await _nummerieren(db, stamm.id, a.bleiben)
    await _nummerieren(db, gruppe_id, a.gehen)
    hinweise = _ohne_spitze(stamm.name, [*a.gehen, *a.bleiben], a.bleiben)
    if any(seite.destination_exact for seite, _ in a.auf_seiten):
        hinweise.append(ZIEL_UNGEFAEHR)
    for seite, e in a.auf_seiten:
        # Ohne eigenen Zielpunkt: Der ginge mit ``destination_exact`` metergenau hinaus, und das
        # Ziel aus dem Dialog ist oft das Lager. Es gilt trotzdem, als Ziel der Planung.
        seite.convoys.append(PublicTrackerConvoy(
            convoy_id=gruppe_id, display_name=e.display_name, destination_label=e.destination_label,
            color=e.color,
            position=max(c.position for c in seite.convoys) + 1,
        ))
    await db.flush()
    return Ergebnis(gruppe_id, hinweise, [t for t, _ in a.auf_seiten])


async def teilen(
    db: AsyncSession,
    convoy_id: uuid.UUID,
    *,
    name: str,
    ziel: tuple[float, float],
    vehicle_ids: Sequence[uuid.UUID],
    wegpunkt_ids: Sequence[uuid.UUID],
    aktionsseiten: Sequence[SeitenEintrag] = (),
) -> Ergebnis:
    """Die Fahrzeuge in eine neue Gruppe des Konvois. ``Abgelehnt``, wenn es nicht geht.

    Mit ``aktionsseiten`` steht die Gruppe danach neben dem Stamm auf diesen Seiten. Ob
    der Handelnde das darf, prüft der Aufrufer."""
    gewaehlt = set(vehicle_ids)
    if not gewaehlt:
        raise Abgelehnt(422, "Bitte mindestens ein Fahrzeug für die neue Gruppe wählen.")
    if await gruppen.sperren(db, convoy_id) is None:
        raise Abgelehnt(404, "Konvoi nicht gefunden")
    # Erst unter der Sperre gelesen zählt: Ein zweiter Klick hat bis hier gewartet.
    stamm = (await db.scalars(
        select(Convoy).where(Convoy.id == convoy_id).execution_options(populate_existing=True)
    )).one_or_none()
    if stamm is None:
        raise Abgelehnt(404, "Konvoi nicht gefunden")
    if stamm.parent_convoy_id is not None and stamm.geteilt_at is not None:
        raise Abgelehnt(409, "Eine Gruppe lässt sich nicht noch einmal teilen – bitte den ursprünglichen Konvoi teilen.")
    if stamm.status == "completed":
        raise Abgelehnt(409, "Der Konvoi ist abgeschlossen und lässt sich nicht mehr teilen.")
    aufbruch = await aufbruch_pruefen(db, stamm, gewaehlt, aktionsseiten)
    wegpunkte = [
        w for w in await _wegpunkte(db, stamm.id, await _routenpunkte(db, stamm.id)) if w.id in set(wegpunkt_ids)
    ]
    if len(wegpunkte) != len(set(wegpunkt_ids)):
        raise Abgelehnt(409, "Ein gewählter Wegpunkt gehört nicht mehr zu diesem Konvoi – bitte neu laden.")

    # Erst nach allen Sperren: ``now()`` der Datenbank ist der Beginn der Transaktion, und die
    # Meldungen, auf die sie wartete, kamen danach.
    wann = datetime.now(timezone.utc)
    gruppe = Convoy(
        id=uuid.uuid4(), name=name, end_point=geo_svc.point_to_wkt(*ziel),
        parent_convoy_id=stamm.id, geteilt_at=wann,
        marschfolge_vorher=aufbruch.marschfolge,
        **{
            a.key: copy.deepcopy(getattr(stamm, a.key))
            for a in inspect(Convoy).column_attrs if a.key not in NICHT_UEBERNOMMEN
        },
    )
    db.add(gruppe)
    await db.flush()
    for nr, w in enumerate(wegpunkte):
        werte = {a.key: getattr(w, a.key) for a in inspect(Waypoint).column_attrs}
        db.add(Waypoint(**{
            **werte, "id": uuid.uuid4(), "convoy_id": gruppe.id, "order_index": nr, "pending_placement": False,
        }))
    await db.flush()

    return await losfahren(db, stamm, gruppe.id, aufbruch, wann)


# ── Verschieben ───────────────────────────────────────────────────────────


async def verschieben(db: AsyncSession, von: uuid.UUID, vehicle_id: uuid.UUID, nach: uuid.UUID) -> Ergebnis:
    """Ein Fahrzeug in einen anderen Konvoi derselben Familie, ans Ende der Marschfolge."""
    if await gruppen.sperren(db, von) is None:
        raise Abgelehnt(404, "Konvoi nicht gefunden")
    if nach not in await gruppen.familie(db, von):
        raise Abgelehnt(404, "Der Zielkonvoi gehört nicht zu dieser Teilung.")
    if nach == von:
        raise Abgelehnt(409, "Das Fahrzeug steht schon in diesem Konvoi.")
    konvois = {
        z.id: z for z in await db.execute(select(Convoy.id, Convoy.name, Convoy.status).where(Convoy.id.in_([von, nach])))
    }
    if len(konvois) != 2:
        raise Abgelehnt(404, "Konvoi nicht gefunden")
    for k in konvois.values():
        if k.status == "completed":
            raise Abgelehnt(409, f"„{k.name}“ ist abgeschlossen – bitte erst wieder aktivieren.")
    await _bilanz_pruefen(db, von, nach)

    zeilen = _nach_marschfolge(await _zuordnungen(db, von, nach))
    quelle = [z for z in zeilen if z.convoy_id == von]
    ziel = [z for z in zeilen if z.convoy_id == nach]
    fahrzeug = [z for z in quelle if z.vehicle_id == vehicle_id]
    if not fahrzeug:
        raise Abgelehnt(409, "Das Fahrzeug steht nicht mehr in diesem Konvoi – bitte neu laden.")
    rest = [z for z in quelle if z.vehicle_id != vehicle_id]

    await _umziehen(db, von, nach, [vehicle_id], datetime.now(timezone.utc))
    await _nummerieren(db, von, rest)
    await _nummerieren(db, nach, ziel + fahrzeug)
    hinweise = _ohne_spitze(konvois[von].name, quelle, rest)
    if fahrzeug[0].sonderfunktion == SPITZE and any(z.sonderfunktion == SPITZE for z in ziel):
        hinweise.append(f"„{konvois[nach].name}“ hat jetzt mehr als einen Spitzenführer.")
    return Ergebnis(nach, hinweise)


def nachziehen(gruppe: uuid.UUID | None = None, stamm: uuid.UUID | None = None) -> None:
    """Nach dem Commit: was im Speicher von der Zuordnung abhängt."""
    if gruppe is not None and stamm is not None:
        gruppen.merken(str(gruppe), str(stamm))
    fahrtaufzeichnung.vergessen()
    positionsverlauf.vergessen()
