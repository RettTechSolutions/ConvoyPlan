"""Rastplätze zu den empfohlenen Halten — ohne Datenbank und Netz.

Die Halte-Empfehlung (`fuel.halteplan`) sagt, **wann** ein Halt fällig ist; sie
legt ihn an einen Punkt auf der Strecke, wo meist kein Großfahrzeug stehen kann.
Hier kommen dazu bis zu `MAX_JE_HALT` Rastplätze aus dem gepflegten Datensatz:

- **Früher ist zulässig, später nie.** Gesucht wird nur auf den `VORLAUF_KM`
  Kilometern *vor* dem fälligen Punkt. Ein Halt hinter ihm überschritte, was die
  Empfehlung gerade ausgerechnet hat (WOLKE, Lenkzeit).
- **An der Strecke**: höchstens `KORRIDOR_M` von der Linie (ein Autohof liegt oft
  ein, zwei Kilometer neben der Anschlussstelle).
- **Erreichbar in Fahrtrichtung.** Eine Rastanlage an der Autobahn liegt an einer
  Seite; trägt der Eintrag `fahrtrichtung_grad`, muss die Route dort in diese
  Richtung fahren (± `RICHTUNG_TOLERANZ_GRAD`). Ohne Angabe gilt er beidseitig.
- **Passt der Verband?** Eine bekannte `max_laenge_m` unter dem längsten Fahrzeug
  schließt aus. Die Lkw-Stellplätze nur bewerten (`reicht`), nicht ausschließen:
  nicht jedes Fahrzeug eines Verbands braucht einen Lkw-Stellplatz, und wie viele
  es sind, weiß nur die Führung. Was reicht, steht vorn.

Was der Mensch daraus übernimmt, wird ein gewöhnlicher geplanter Halt (Frontend,
„Hier halten") — die Empfehlung rechnet danach mit ihm wie mit jedem anderen.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field

from app.services.fuel import haversine_m

KORRIDOR_M = 3000.0
VORLAUF_KM = 30.0
MAX_JE_HALT = 3
RICHTUNG_TOLERANZ_GRAD = 60.0


@dataclass(frozen=True)
class Platz:
    id: str
    name: str
    lat: float
    lon: float
    art: str = "parkplatz"
    stellplaetze_lkw: int | None = None
    max_laenge_m: float | None = None
    fahrtrichtung_grad: int | None = None
    richtung: str | None = None
    versorgung: tuple[str, ...] = field(default_factory=tuple)
    hinweis: str | None = None
    quelle: str = "redaktion"
    quelle_sid: bool = False  # Daten aus dem SID von Toll Collect: Quelle nennen


def peilung(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Anfangskurs von 1 nach 2 in Grad (0 = Nord, 90 = Ost)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def winkelabstand(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return 360 - d if d > 180 else d


class Strecke:
    """Die Route als Linie mit Kilometrierung; Koordinaten wie GeoJSON ([lon, lat])."""

    def __init__(self, coords: list[list[float]]):
        self.coords = coords
        self.km_m = [0.0]
        for i in range(len(coords) - 1):
            self.km_m.append(self.km_m[-1] + haversine_m(*coords[i][:2], *coords[i + 1][:2]))

    @property
    def laenge_m(self) -> float:
        return self.km_m[-1]

    def projektion(self, lat: float, lon: float, von_m: float, bis_m: float) -> tuple[float, float, int] | None:
        """Nächster Punkt der Linie zwischen *von_m* und *bis_m*: (Meter entlang, Abstand, Segment).

        Je Segment eben gerechnet, mit der Länge um den Breitengrad gestaucht —
        genau genug für einen Korridor von Kilometern."""
        if len(self.coords) < 2 or bis_m < von_m:
            return None
        start = max(0, bisect.bisect_right(self.km_m, von_m) - 1)
        ende = min(len(self.coords) - 1, bisect.bisect_left(self.km_m, bis_m) + 1)
        k = math.cos(math.radians(lat))
        best: tuple[float, float, int] | None = None
        for i in range(start, ende):
            lon1, lat1 = self.coords[i][:2]
            lon2, lat2 = self.coords[i + 1][:2]
            dx, dy = (lon2 - lon1) * k, lat2 - lat1
            denom = dx * dx + dy * dy
            t = 0.0 if denom == 0 else max(0.0, min(1.0, (((lon - lon1) * k) * dx + (lat - lat1) * dy) / denom))
            along = self.km_m[i] + t * (self.km_m[i + 1] - self.km_m[i])
            if along < von_m or along > bis_m:
                along = min(max(along, von_m), bis_m)
                if not (self.km_m[i] <= along <= self.km_m[i + 1]):
                    continue
                seg = self.km_m[i + 1] - self.km_m[i]
                t = 0.0 if seg == 0 else (along - self.km_m[i]) / seg
            plon, plat = lon1 + t * (lon2 - lon1), lat1 + t * (lat2 - lat1)
            d = haversine_m(lon, lat, plon, plat)
            if best is None or d < best[1]:
                best = (along, d, i)
        return best

    def kurs(self, segment: int) -> float | None:
        lon1, lat1 = self.coords[segment][:2]
        lon2, lat2 = self.coords[segment + 1][:2]
        if (lon1, lat1) == (lon2, lat2):
            return None
        return peilung(lon1, lat1, lon2, lat2)


def _reicht(p: Platz, fahrzeuge: int) -> bool | None:
    if p.stellplaetze_lkw is None or fahrzeuge <= 0:
        return None
    return p.stellplaetze_lkw >= fahrzeuge


def fuer_halt(
    strecke: Strecke, stop_km: float, plaetze: list[Platz], fahrzeuge: int, laengster_m: float | None = None,
) -> list[dict]:
    """Bis zu `MAX_JE_HALT` Rastplätze vor dem fälligen Punkt *stop_km*."""
    bis_m = min(stop_km * 1000, strecke.laenge_m)
    von_m = max(0.0, bis_m - VORLAUF_KM * 1000)
    if not strecke.coords:
        return []
    # Vorfilter: die Strecke ist nie kürzer als die Luftlinie, also liegt alles im
    # Korridor des Fensters innerhalb Vorlauf + Korridor um den fälligen Punkt.
    i = min(len(strecke.coords) - 1, bisect.bisect_left(strecke.km_m, bis_m))
    ziel_lon, ziel_lat = strecke.coords[i][:2]
    reichweite = VORLAUF_KM * 1000 + KORRIDOR_M + (strecke.km_m[i] - bis_m)
    treffer = []
    for p in plaetze:
        if haversine_m(p.lon, p.lat, ziel_lon, ziel_lat) > reichweite:
            continue
        if p.max_laenge_m is not None and laengster_m is not None and p.max_laenge_m < laengster_m:
            continue
        proj = strecke.projektion(p.lat, p.lon, von_m, bis_m)
        if proj is None or proj[1] > KORRIDOR_M:
            continue
        along, abstand, seg = proj
        if p.fahrtrichtung_grad is not None:
            kurs = strecke.kurs(seg)
            if kurs is not None and winkelabstand(kurs, p.fahrtrichtung_grad) > RICHTUNG_TOLERANZ_GRAD:
                continue
        treffer.append({
            "id": p.id, "name": p.name, "art": p.art, "lat": p.lat, "lon": p.lon,
            "km": round(along / 1000, 1), "vor_km": round((bis_m - along) / 1000, 1),
            "abstand_m": round(abstand), "stellplaetze_lkw": p.stellplaetze_lkw,
            "reicht": _reicht(p, fahrzeuge), "richtung": p.richtung,
            "versorgung": list(p.versorgung), "hinweis": p.hinweis, "quelle": p.quelle,
            "quelle_sid": p.quelle_sid,
        })
    treffer.sort(key=lambda t: (t["reicht"] is False, t["vor_km"], t["abstand_m"]))
    return treffer[:MAX_JE_HALT]


def bbox(coords: list[list[float]], rand_m: float = KORRIDOR_M) -> tuple[float, float, float, float] | None:
    """(min_lat, min_lon, max_lat, max_lon) der Route samt Korridor — zum Laden aus der Datenbank."""
    if not coords:
        return None
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    dlat = rand_m / 111_320
    dlon = rand_m / (111_320 * max(0.01, math.cos(math.radians(max(abs(min(lats)), abs(max(lats)))))))
    return min(lats) - dlat, min(lons) - dlon, max(lats) + dlat, max(lons) + dlon


def anhaengen(halte: list[dict], coords: list[list[float]], plaetze: list[Platz], fahrzeuge: int,
              laengster_m: float | None = None) -> None:
    """Jedem Halt (aus `fuel.halteplan`) seine Rastplätze als `rastplaetze` mitgeben."""
    if not halte:
        return
    strecke = Strecke(coords) if plaetze else None
    for h in halte:
        h["rastplaetze"] = (
            fuer_halt(strecke, h["stop_km"], plaetze, fahrzeuge, laengster_m) if strecke else []
        )
