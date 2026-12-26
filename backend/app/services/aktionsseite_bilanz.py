"""Bilanz der Aktionsseite: was nach der Rückkehr öffentlich stehen bleibt.

Eine Aktionsseite lebt vom Positionsverlauf, und den löscht die Retention nach
45 Tagen. Die Bilanz ist die Fassung, die ein Org-Admin geprüft und freigegeben
hat: gespeichert an Seite, Konvoi und Beitrag, unabhängig vom Verlauf. Spec:
``docs/superpowers/specs/2026-12-26-bilanz-der-aktionsseite-design.md``.

Hinaus gehen nur Summen je Konvoi und gesamt — nichts je Fahrzeug, keine Halte,
keine Zeiten. Aus Lenk- und Pausenzeiten ließe sich auf einzelne Fahrer
schließen.

Dieser erste Teil ist rein, ohne Datenbank und ohne Uhr.
"""
import math
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from shapely.geometry import LineString, Point, shape

from app.services import kartengebiet as kg
from app.services.aktionsseite import Punkt, strecke_km
from app.services.positionsverlauf import abstand_m

BERLIN = ZoneInfo("Europe/Berlin")
# Die Umrisse von Geofabrik ragen über die Grenze: Wer an ihr entlangfährt, wäre
# sonst im Nachbarland gewesen.
LAND_AB_M = 25_000
RUNDEN_KM = 10
# Rund 100 m — genug, um Länder zu zählen, und es spart den größten Teil der Punkte.
_LINIE_TOLERANZ_GRAD = 0.001


def kilometer(verlauf: list[Punkt], fahrt: list[Punkt]) -> int:
    """Gefahrene Kilometer aus der vollständigeren der beiden Quellen, gerundet.

    Der größere Wert, weil jede für sich erst unterwegs begonnen haben kann:
    der Verlauf mit der Aktionsseite, die Fahrtaufzeichnung mit ihrem Schalter."""
    km = max(strecke_km(verlauf), strecke_km(fahrt))
    return round(km / RUNDEN_KM) * RUNDEN_KM


def _teile(g) -> list[LineString]:
    if isinstance(g, LineString):
        return [] if g.is_empty else [g]
    return [t for x in getattr(g, "geoms", ()) for t in _teile(x)]


def _meter(linie: LineString) -> float:
    c = list(linie.coords)
    return math.fsum(abstand_m(a[1], a[0], b[1], b[0]) for a, b in zip(c, c[1:]))


def laender(punkte: list[Punkt], umrisse: list[kg.Land]) -> list[str]:
    """Durchfahrene Länder in der Reihenfolge der Durchfahrt."""
    if len({(p.lat, p.lon) for p in punkte}) < 2:
        return []
    linie = LineString([(p.lon, p.lat) for p in punkte]).simplify(_LINIE_TOLERANZ_GRAD)
    gefunden = []
    for land in umrisse:
        geom = kg.speicherform(land.geometrie)
        if geom is None:
            continue
        teile = _teile(linie.intersection(shape(geom)))
        if sum(_meter(t) for t in teile) >= LAND_AB_M:
            erster = min(linie.project(Point(t.coords[i])) for t in teile for i in (0, -1))
            gefunden.append((erster, land.name))
    return [name for _, name in sorted(gefunden)]


def tage(punkte: Iterable[Punkt]) -> int:
    """Kalendertage in deutscher Ortszeit, erster und letzter mitgezählt."""
    zeiten = [p.t for p in punkte]
    if not zeiten:
        return 0
    return (max(zeiten).astimezone(BERLIN).date() - min(zeiten).astimezone(BERLIN).date()).days + 1


def gesamt(konvois: list[dict]) -> dict:
    """Die Summen über alle Konvois.

    Kilometer mal Fahrzeugzahl, nicht die Summe der Aufzeichnungen: Es sendet
    nicht jeder Lkw. Die Seite schreibt deshalb „rund“ davor."""
    return {
        "km": sum(k["km"] * k["fahrzeuge"] for k in konvois),
        "fahrzeuge": sum(k["fahrzeuge"] for k in konvois),
        "konvois": len(konvois),
        "laender": list(dict.fromkeys(land for k in konvois for land in k["laender"])),
    }
