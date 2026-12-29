"""Zeitplan der Wegpunkte: Ankunft, Abfahrt und die feste Abfahrtszeit.

Ein Halt ist auf zwei Arten festgelegt: über seine Dauer (``hold_duration_min``)
oder über seine Abfahrtszeit (``abfahrt_fest``, Migration 0099) — „weiter um
07:00“ bleibt 07:00, auch wenn der Verband später ankommt. Die Haltezeit folgt
dann aus der Ankunft und wird hier in ``hold_duration_min`` geschrieben, damit
Halte-Empfehlung, Ausdrucke und Links weiter nur dieses eine Feld lesen.

Kommt der Verband erst nach der festen Abfahrt an, ist die Haltezeit 0 und er
fährt mit der Ankunft weiter. Erkennbar ist das an
``planned_departure > abfahrt_fest``.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy
from app.models.geplante_teilung import GeplanteTeilung
from app.models.route import Route
from app.models.waypoint import Waypoint
from app.services import faehre, schedule, waypoint_order
from app.services import geometry as geo_svc
from app.services import route_steps

Coords = tuple[float, float]


def ortszeit(wert: datetime) -> datetime:
    """Die eingegebene Uhrzeit ohne Zone (Migrationen 0029/0030)."""
    return wert.replace(tzinfo=None)


def tage_verschoben(alt: datetime | None, neu: datetime | None) -> int:
    """Um wie viele Tage eine feste Abfahrt mit dem Abmarsch mitwandert.

    Derselbe Kalendertag: keiner, nur die Uhrzeit wurde geändert. Sonst auf
    ganze Tage gerundet — von 22:00 auf 01:00 ist drei Stunden später, nicht
    ein Marschtag.
    """
    if alt is None or neu is None:
        return 0
    alt, neu = ortszeit(alt), ortszeit(neu)
    if alt.date() == neu.date():
        return 0
    return round((neu - alt) / timedelta(days=1))


def setzen(
    punkte: Sequence[tuple[Any, Coords]],
    abmarsch: datetime,
    route_coords: Sequence[Sequence[float]],
    distance_m: float,
    reisezeit_s: float,
    faehren: list[dict] | None,
    *,
    anweisungen: Sequence[dict] | None = None,
    fruehestens: dict[Any, datetime] | None = None,
) -> None:
    """Ankunft, Abfahrt und abgeleitete Haltezeit in die Wegpunkte schreiben.

    *punkte* in Fahrtreihenfolge mit ihrer Lage; *reisezeit_s* mit Überfahrten.
    Jedes Teilstück bekommt den Anteil der Fahrzeit, der seinem Anteil an der
    ganzen Strecke entspricht. *fruehestens* siehe ``schedule.calculate_schedule``.
    """
    if not punkte or not route_coords:
        return
    kumuliert = waypoint_order.staende(route_coords, punkte, anweisungen)
    if faehren:
        # Die Überfahrt gehört in das Teilstück, das über die Fähre führt.
        lenkzeit_s = max(0.0, reisezeit_s - faehre.dauer_gesamt_s(faehren))
        abschnitte = faehre.Zeitachse(distance_m, lenkzeit_s, faehren).abschnittszeiten(kumuliert)
    else:
        strecken = [max(0.0, b - a) for a, b in zip([0.0, *kumuliert], kumuliert)]
        abschnitte = schedule.split_duration_by_distance(reisezeit_s, strecken, distance_m)
    wegpunkte = [wp for wp, _ in punkte]
    for wp, zeile in zip(
        wegpunkte, schedule.calculate_schedule(wegpunkte, ortszeit(abmarsch), abschnitte, fruehestens)
    ):
        wp.planned_arrival = zeile["planned_arrival"]
        wp.planned_departure = zeile["planned_departure"]
        if wp.abfahrt_fest is not None:
            wp.hold_duration_min = round((wp.planned_departure - wp.planned_arrival).total_seconds() / 60)
        if fruehestens is None:
            continue
        spaeteste = fruehestens.get(wp.id) if wp.abfahrt_fest is None else None
        wp.wartezeit_min = (
            round(max(0.0, (spaeteste - wp.planned_arrival).total_seconds()) / 60) if spaeteste else 0
        )


async def nachziehen(db: AsyncSession, convoy_id: uuid.UUID) -> None:
    """Den Zeitplan neu rechnen, mit geplanten Teilungen den der ganzen Familie.

    Eine Gruppe fährt am Teilungspunkt mit dem Stamm los, und der Stamm wartet am
    Treffpunkt auf sie: Stamm, dann je Gruppe sie und wieder der Stamm. Nach dem
    Teilungspunkt geordnet, weil eine spätere Gruppe auf eine frühere gewartet haben kann.
    """
    await db.flush()
    plaene = (await db.execute(
        select(GeplanteTeilung, Waypoint)
        .join(Waypoint, Waypoint.id == GeplanteTeilung.wegpunkt_id)
        .where(GeplanteTeilung.stamm_id == func.coalesce(
            select(GeplanteTeilung.stamm_id).where(GeplanteTeilung.gruppe_id == convoy_id).scalar_subquery(),
            convoy_id,
        ))
        .order_by(Waypoint.order_index, GeplanteTeilung.id)
    )).all()
    if not plaene:
        await _ein_konvoi(db, convoy_id, await _wartet(db, convoy_id))
        return
    stamm_id = plaene[0][0].stamm_id
    fruehestens: dict[uuid.UUID, datetime] = {}
    await _ein_konvoi(db, stamm_id, fruehestens)
    for plan, teilungspunkt in plaene:
        if plan.geteilt_at is None:
            await _abmarsch_der_gruppe(db, plan.gruppe_id, teilungspunkt.planned_departure)
        an = await _ein_konvoi(db, plan.gruppe_id, await _wartet(db, plan.gruppe_id))
        if plan.treffpunkt_id is not None and an is not None:
            fruehestens[plan.treffpunkt_id] = max(an, fruehestens.get(plan.treffpunkt_id, an))
            await _ein_konvoi(db, stamm_id, fruehestens)


async def _wartet(db: AsyncSession, convoy_id: uuid.UUID) -> dict[uuid.UUID, datetime] | None:
    """``None`` für eine geteilte Gruppe: An den gemeinsamen Punkten hat sie mit dem Stamm auf eine
    andere gewartet, und das steht nur noch als Wartezeit an ihren Kopien. Sonst wartet niemand."""
    return {} if await db.scalar(select(Convoy.geteilt_at).where(Convoy.id == convoy_id)) is None else None


async def _abmarsch_der_gruppe(db: AsyncSession, gruppe_id: uuid.UUID, wann: datetime | None) -> None:
    if wann is None:
        # Sonst fände die nächste Startzeit keinen Tag, von dem aus feste Abfahrten mitwandern.
        return
    gruppe = await db.get(Convoy, gruppe_id)
    if tage := tage_verschoben(gruppe.start_time, wann):
        for wp in await db.scalars(select(Waypoint).where(
            Waypoint.convoy_id == gruppe_id, Waypoint.abfahrt_fest.is_not(None)
        )):
            wp.abfahrt_fest += timedelta(days=tage)
    gruppe.start_time = wann


async def _ein_konvoi(
    db: AsyncSession, convoy_id: uuid.UUID, fruehestens: dict[uuid.UUID, datetime] | None = None
) -> datetime | None:
    """Den Zeitplan an der gespeicherten Route neu rechnen, ohne neu zu routen. Die Ankunft am Ziel.

    Nach einer geänderten Haltezeit, Abfahrt oder Abmarschzeit. Wegpunkte, die
    noch in keiner Berechnung waren, bleiben außen vor: Sie liegen nicht auf
    dieser Route. Der Aufrufer schreibt fest.
    """
    await db.flush()
    abmarsch = await db.scalar(select(Convoy.start_time).where(Convoy.id == convoy_id))
    route = await db.scalar(select(Route).where(Route.convoy_id == convoy_id))
    if abmarsch is None or route is None or not route.distance_m or route.duration_s is None:
        return None
    linie = geo_svc.linestring_to_geojson(route.geometry) if route.geometry is not None else None
    wegpunkte = (await db.scalars(
        select(Waypoint).where(Waypoint.convoy_id == convoy_id).order_by(Waypoint.order_index)
    )).all()
    berechnet = [wp for wp in wegpunkte if wp.planned_arrival is not None]
    # Ohne Abmarschzeit gerechnet hat noch keiner eine Ankunft.
    if not berechnet:
        berechnet = [wp for wp in wegpunkte if not wp.pending_placement]
    punkte = []
    for wp in berechnet:
        c = geo_svc.waypoint_coords(wp)
        if c["lat"] is not None and c["lon"] is not None:
            punkte.append((wp, (c["lat"], c["lon"])))
    setzen(punkte, abmarsch, (linie or {}).get("coordinates") or [],
           route.distance_m, route.duration_s, route.faehren,
           anweisungen=route.instructions, fruehestens=fruehestens)
    return schedule.destination_arrival(ortszeit(abmarsch), route.duration_s, [wp for wp, _ in punkte])


def durchfahrtszeit(
    convoy: Convoy, route: Route, coords: list[list[float]]
) -> Callable[[float], datetime] | None:
    """Wann die Spitze bei Meter *m* der Linie ist: Fahrzeit bis dort plus die Halte davor.

    Ortszeit ohne Zone; ``None`` ohne Abmarschzeit. *convoy* mit geladenen Wegpunkten."""
    if convoy.start_time is None or not route.distance_m:
        return None
    abmarsch = ortszeit(convoy.start_time)
    faehren = route.faehren or []
    achse = faehre.Zeitachse(
        route.distance_m, max(0.0, (route.duration_s or 0) - faehre.dauer_gesamt_s(faehren)), faehren,
    )
    linie_m = route_steps.cumulative_m(coords)[-1]
    faktor = route.distance_m / linie_m if linie_m else 1.0
    halte = []
    for wp in sorted(convoy.waypoints, key=lambda w: w.order_index):
        c = geo_svc.waypoint_coords(wp)
        if c["lat"] is not None and c["lon"] is not None:
            halte.append((wp, (c["lat"], c["lon"])))
    staende = waypoint_order.staende(coords, halte, route.instructions)
    pausen = [(stand, (wp.hold_duration_min or 0) + (wp.wartezeit_min or 0)) for stand, (wp, _) in zip(staende, halte)]

    def zeit(m: float) -> datetime:
        weg = m * faktor
        return abmarsch + timedelta(
            seconds=achse.reisezeit(weg), minutes=sum(p for stand, p in pausen if stand <= weg)
        )

    return zeit
