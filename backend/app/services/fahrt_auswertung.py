"""Auswertung einer aufgezeichneten Fahrt: Abweichungen, Halte, Lücken.

Rein, ohne Datenbank: Bericht und Karte rechnen beim Abruf, gespeichert wird nichts
(Spec „Abweichungen (für Bericht und Karte)"). Die Schwellen stehen in
``fahrtaufzeichnung``.

Planlinien können Länder durchqueren; deshalb keine Projektion in ein einziges
metrisches System. Der Abstand ist der Haversine-Abstand zwischen dem Punkt und
seinem Fußpunkt auf der Linie (Fußpunkt in Grad bestimmt) — bei 300 m genau genug.
"""

from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime
from math import hypot

from shapely import STRtree
from shapely.geometry import LineString, Point

from app.services import route_steps as route_steps_svc
from app.services.fahrtaufzeichnung import (
    FahrtDaten,
    FahrzeugSpur,
    ABWEICHUNG_M,
    ABWEICHUNG_MIN_M,
    HALT_RADIUS_M,
    HALT_S,
    HALT_WEGPUNKT_M,
    LUECKE_S,
)
from app.services.fuel import haversine_m


@dataclass(frozen=True)
class Punkt:
    t: datetime
    lat: float
    lon: float
    quelle: str | None = None


@dataclass(frozen=True)
class Plan:
    gueltig_ab: datetime
    coords: list[tuple[float, float]]  # (lon, lat)
    wegpunkte: list[dict] = field(default_factory=list)  # name, lat, lon


@dataclass(frozen=True)
class Abweichung:
    beginn: datetime
    ende: datetime
    max_abstand_m: float
    km_plan: float | None


@dataclass(frozen=True)
class Halt:
    beginn: datetime
    dauer_s: int
    lat: float
    lon: float
    wegpunkt: str | None


@dataclass(frozen=True)
class Luecke:
    beginn: datetime
    ende: datetime


def plaene_aus(daten: FahrtDaten) -> list[Plan]:
    """Die gespeicherten Plan-Fassungen als Auswertungs-Eingabe (eine Stelle für Antwort, GPX, PDF)."""
    return [
        Plan(
            gueltig_ab=p.gueltig_ab,
            coords=[(c[0], c[1]) for c in p.geojson.get("coordinates", [])],
            wegpunkte=p.wegpunkte or [],
        )
        for p in daten.plaene
    ]


def punkte_aus(spur: FahrzeugSpur) -> list[Punkt]:
    return [Punkt(z.recorded_at, z.lat, z.lon, z.quelle) for z in spur.punkte]


def plan_zur_zeit(plaene: list[Plan], t: datetime) -> Plan | None:
    """Die letzte Fassung, die zu ``t`` schon galt; davor die erste."""
    if not plaene:
        return None
    sortiert = sorted(plaene, key=lambda p: p.gueltig_ab)
    gueltig = [p for p in sortiert if p.gueltig_ab <= t]
    return gueltig[-1] if gueltig else sortiert[0]


class _Linie:
    """Eine Planfassung als shapely-Linie, einmal gebaut: Abstand und Kilometer."""

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.linie = LineString([c[:2] for c in plan.coords]) if len(plan.coords) >= 2 else None
        if self.linie is not None:
            xy = list(self.linie.coords)
            self.grad = [0.0]
            for (x1, y1), (x2, y2) in zip(xy, xy[1:]):
                self.grad.append(self.grad[-1] + hypot(x2 - x1, y2 - y1))
            self.meter = route_steps_svc.cumulative_m([list(c) for c in plan.coords])
            # Ein Punkt kostet sonst eine Projektion auf die ganze Linie (O(Stützpunkte));
            # der Baum findet das nächste Segment, projiziert wird nur darauf.
            self.segmente = [LineString([a, b]) for a, b in zip(xy, xy[1:])]
            self.baum = STRtree(self.segmente)

    def abstand_m(self, p: Punkt) -> float | None:
        if self.linie is None:
            return None
        punkt = Point(p.lon, p.lat)
        seg = self.segmente[int(self.baum.query_nearest(punkt)[0])]
        fuss = seg.interpolate(seg.project(punkt))
        return haversine_m(p.lon, p.lat, fuss.x, fuss.y)

    def km(self, p: Punkt) -> float:
        """Kilometer entlang der Planlinie bis zur Projektion von ``p``."""
        d = self.linie.project(Point(p.lon, p.lat))
        i = max(0, min(bisect_right(self.grad, d) - 1, len(self.grad) - 2))
        seg = self.grad[i + 1] - self.grad[i]
        f = (d - self.grad[i]) / seg if seg else 0.0
        return (self.meter[i] + f * (self.meter[i + 1] - self.meter[i])) / 1000


def _sortiert(punkte: list[Punkt]) -> list[Punkt]:
    return sorted(punkte, key=lambda p: p.t)


def _luecke(a: Punkt, b: Punkt) -> bool:
    return (b.t - a.t).total_seconds() > LUECKE_S


def _strecke(a: Punkt, b: Punkt) -> float:
    return haversine_m(a.lon, a.lat, b.lon, b.lat)


def vorbereiten(plaene: list[Plan]) -> dict[int, "_Linie"]:
    """Die Planlinien einmal bauen (shapely-Linie und Baum sind der teure Teil) und
    für mehrere Fahrzeuge an ``abweichungen(linien=…)`` reichen."""
    return {id(p): _Linie(p) for p in plaene}


def abweichungen(
    punkte: list[Punkt], plaene: list[Plan], linien: dict[int, "_Linie"] | None = None
) -> list[Abweichung]:
    """Abschnitte weiter als ``ABWEICHUNG_M`` von der Planung, länger als ``ABWEICHUNG_MIN_M``.

    Jeder Punkt wird mit der Fassung gemessen, die zu seiner Zeit galt. Eine Lücke
    beendet den Abschnitt. ``linien`` aus ``vorbereiten(plaene)`` spart bei mehreren
    Fahrzeugen den Neubau.
    """
    if linien is None:
        linien = vorbereiten(plaene)
    ergebnis: list[Abweichung] = []
    lauf: list[tuple[Punkt, float, _Linie]] = []

    def abschliessen() -> None:
        if len(lauf) >= 2:
            laenge = sum(_strecke(a[0], b[0]) for a, b in zip(lauf, lauf[1:]))
            if laenge >= ABWEICHUNG_MIN_M:
                erster, _, linie = lauf[0]
                ergebnis.append(
                    Abweichung(
                        beginn=erster.t,
                        ende=lauf[-1][0].t,
                        max_abstand_m=max(a for _, a, _ in lauf),
                        km_plan=linie.km(erster),
                    )
                )
        lauf.clear()

    vorher: Punkt | None = None
    for p in _sortiert(punkte):
        if vorher is not None and _luecke(vorher, p):
            abschliessen()
        vorher = p
        plan = plan_zur_zeit(plaene, p.t)
        linie = linien[id(plan)] if plan is not None else None
        abstand = linie.abstand_m(p) if linie is not None else None
        if abstand is not None and abstand > ABWEICHUNG_M:
            lauf.append((p, abstand, linie))
        else:
            abschliessen()
    abschliessen()
    return ergebnis


def _naechster_wegpunkt(plan: Plan | None, lat: float, lon: float) -> str | None:
    if plan is None:
        return None
    bester: tuple[float, str | None] | None = None
    for w in plan.wegpunkte:
        d = haversine_m(lon, lat, w["lon"], w["lat"])
        if bester is None or d < bester[0]:
            bester = (d, w.get("name"))
    if bester is not None and bester[0] <= HALT_WEGPUNKT_M:
        return bester[1]
    return None


def halte(punkte: list[Punkt], plaene: list[Plan]) -> list[Halt]:
    """Stillstand: mindestens ``HALT_S`` innerhalb ``HALT_RADIUS_M`` um den ersten Punkt."""
    pts = _sortiert(punkte)
    ergebnis: list[Halt] = []
    i = 0
    while i < len(pts):
        j = i
        while j + 1 < len(pts) and _strecke(pts[i], pts[j + 1]) <= HALT_RADIUS_M:
            j += 1
        dauer = (pts[j].t - pts[i].t).total_seconds()
        if dauer >= HALT_S:
            erster = pts[i]
            ergebnis.append(
                Halt(
                    beginn=erster.t,
                    dauer_s=int(dauer),
                    lat=erster.lat,
                    lon=erster.lon,
                    wegpunkt=_naechster_wegpunkt(plan_zur_zeit(plaene, erster.t), erster.lat, erster.lon),
                )
            )
            i = j + 1
        else:
            i += 1
    return ergebnis


def luecken(punkte: list[Punkt]) -> list[Luecke]:
    """Zeiträume über ``LUECKE_S`` ohne Punkt — „keine Daten", nie überbrückt."""
    pts = _sortiert(punkte)
    return [Luecke(a.t, b.t) for a, b in zip(pts, pts[1:]) if _luecke(a, b)]


def strecke_m(punkte: list[Punkt]) -> float:
    """Gefahrene Strecke; über Lücken hinweg wird nichts gezählt."""
    pts = _sortiert(punkte)
    return sum(_strecke(a, b) for a, b in zip(pts, pts[1:]) if not _luecke(a, b))
