"""Tracking auf Fähre und Autozug: wer ist an Bord, seit wann, und wo ungefähr.

Auf See und im Autozug kommt kein GPS an. Die Fahrzeuge blieben am Hafen stehen,
und ein Schiff in Fahrt löste „Funkstille" aus. Hier entsteht stattdessen eine
**Schätzung**: die Fährlinie der Route entlang, gleichmäßig zwischen Abfahrt und
Ankunft. Sie wird nie gespeichert und überall als Schätzung gezeigt.

Wo die Überfahrten liegen, sagt ``routes.faehren`` (``services/faehre.py``;
GraphHopper führt auch Autozüge, ``route=shuttle_train``, als Fähre). Name, Art
und Fahrplan trägt die Planung ein (``convoys.ueberfahrten``), zugeordnet über
die beiden Häfen — eine neu berechnete Route verliert sie nicht.

An Bord ist ein Fahrzeug (``stand``):

- **von Hand**, wenn die Führung es sagt (``convoy_vehicles.ueberfahrt``) — in
  beide Richtungen: „nicht an Bord" schlägt die Automatik;
- **automatisch**, wenn es zuletzt am Abfahrtshafen war, die Abfahrt vorbei ist
  und es seit ``SCHWEIGEN_S`` schweigt, oder wenn seine Position auf See liegt.

**Eine echte Position gewinnt immer.** Eine am Hafen nach der Abfahrtszeit heißt:
Das Schiff fuhr später. Eine auf See rückt Abfahrt und Ankunft zurecht. Eine an
Land dahinter beendet die Überfahrt, auch eine von Hand eingetragene.

Ohne Datenbank und ohne Uhr, geprüft von ``tests/test_ueberfahrt.py``. Uhrzeiten
stehen gespeichert als deutsche Ortszeit, gerechnet wird mit Zeitzone.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from shapely.geometry import LineString, Point

from app.services.faehre import _kumuliert
from app.services.fuel import haversine_m

ORTSZEIT = ZoneInfo("Europe/Berlin")

ARTEN = ("faehre", "autozug")
HAEFEN = ("lat", "lon", "ziel_lat", "ziel_lon")

# Kürzere Überfahrten sind vorbei, bevor eine Schätzung hülfe.
MIN_DAUER_S = 600
# So lange ohne Position, bis geschätzt wird — vor der Funkstille (3 min).
SCHWEIGEN_S = 120
# So nah am Anleger gilt ein Fahrzeug als am Hafen (Wartespuren, Verladung).
HAFEN_M = 3000.0
# So weit hinter dem Beginn der Überfahrt zählt ein Wegpunkt noch als Halt davor.
AM_ANLEGER_M = 1000.0
# Schiffe fahren nicht auf der Linie aus der Karte.
SEE_M = 10_000.0
# So nah an der Landstrecke der Route ist es keine Position auf See.
LAND_M = 500.0
# Eine Position auf See lange vor der Abfahrt gehört nicht zu dieser Überfahrt.
SEE_VOR_ABFAHRT = timedelta(hours=6)
UEBERFAELLIG_S = 900
NACHLAUF = timedelta(hours=12)
# Dieselbe Überfahrt nach einer neuen Route: beide Häfen so nah beieinander.
GLEICHER_HAFEN_M = 5000.0


@dataclass(frozen=True)
class Fix:
    t: datetime
    lat: float
    lon: float


class Linie:
    """Eine Linie ``[[lon, lat], …]`` zum Messen entlang, in Metern."""

    def __init__(self, coords: list[list[float]]):
        self.coords = coords
        self._cum = _kumuliert(coords)
        self.laenge_m = self._cum[-1] if coords else 0.0
        self._grad = LineString([c[:2] for c in coords])

    def naeher_als(self, lat: float, lon: float, m: float) -> bool:
        # Der Abstand in Grad, gestaucht, ist nie zu groß: ein schneller Ausschluss,
        # denn die Landstrecke hat Tausende Punkte und jedes Fahrzeug fragt.
        if self._grad.distance(Point(lon, lat)) * math.cos(math.radians(lat)) * 111_195 > m:
            return False
        return self.lot(lat, lon)[1] <= m

    def lot(self, lat: float, lon: float) -> tuple[float, float]:
        """Anteil (0–1) der nächsten Stelle und ihr Abstand in Metern."""
        bestes = (0.0, math.inf)
        kos = math.cos(math.radians(lat))
        for i in range(len(self.coords) - 1):
            (ax, ay), (bx, by) = self.coords[i][:2], self.coords[i + 1][:2]
            vx, vy = (bx - ax) * kos, by - ay
            len2 = vx * vx + vy * vy
            t = max(0.0, min(1.0, ((lon - ax) * kos * vx + (lat - ay) * vy) / len2)) if len2 else 0.0
            dx, dy = (lon - ax - (bx - ax) * t) * kos, lat - ay - (by - ay) * t
            d = math.hypot(dx, dy) * 111_195
            if d < bestes[1]:
                m = self._cum[i] + (self._cum[i + 1] - self._cum[i]) * t
                bestes = (m / self.laenge_m if self.laenge_m else 0.0, d)
        return bestes

    def bei(self, anteil: float) -> tuple[float, float]:
        """``(lat, lon)`` an diesem Anteil."""
        ziel = max(0.0, min(1.0, anteil)) * self.laenge_m
        for i in range(1, len(self.coords)):
            if self._cum[i] >= ziel or i == len(self.coords) - 1:
                stueck = self._cum[i] - self._cum[i - 1]
                t = min(1.0, (ziel - self._cum[i - 1]) / stueck) if stueck else 0.0
                (ax, ay), (bx, by) = self.coords[i - 1][:2], self.coords[i][:2]
                return ay + (by - ay) * t, ax + (bx - ax) * t
        return self.coords[0][1], self.coords[0][0]


def _teil(coords: list[list[float]], cum: list[float], von_m: float, bis_m: float) -> list[list[float]]:
    # ``von_m``/``bis_m`` sind gerundete Stützpunkte derselben Linie.
    return [c for c, m in zip(coords, cum) if von_m - 1 <= m <= bis_m + 1]


@dataclass
class Ueberfahrt:
    nr: int
    faehre: dict[str, Any]
    linie: Linie
    # Die Route ohne ihre Überfahrten, für „fährt an der Küste entlang".
    land: list[Linie]
    dauer_s: int
    ab: datetime | None = None
    ab_quelle: str | None = None  # eingetragen | zeitplan
    art: str = "faehre"
    name: str | None = None
    schiff: str | None = None
    mmsi: str | None = None
    # Wie eingetragen, Ortszeit ohne Zone.
    ab_eingetragen: str | None = None
    an_eingetragen: str | None = None


@dataclass(frozen=True)
class Stand:
    nr: int
    ab: datetime
    an: datetime
    anteil: float
    quelle: str  # automatisch | manuell
    geschaetzt: bool
    ueberfaellig: bool


def ortszeit(wert: str | datetime | None) -> datetime | None:
    """Eine gespeicherte Ortszeit als Zeitpunkt; Unlesbares ist keine Angabe."""
    if wert is None:
        return None
    try:
        t = datetime.fromisoformat(wert) if isinstance(wert, str) else wert
    except ValueError:
        return None
    return t.replace(tzinfo=ORTSZEIT)


def gleich(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Ob zwei Einträge dieselbe Überfahrt meinen — beide Häfen, in dieser Richtung."""
    try:
        return (
            haversine_m(a["lon"], a["lat"], b["lon"], b["lat"]) <= GLEICHER_HAFEN_M
            and haversine_m(a["ziel_lon"], a["ziel_lat"], b["ziel_lon"], b["ziel_lat"]) <= GLEICHER_HAFEN_M
        )
    except (KeyError, TypeError):
        return False


def zuordnen(faehren: Iterable[dict], angaben: Iterable[dict] | None) -> list[dict | None]:
    """Zu jeder Überfahrt der Route ihre Angaben; jede wird einmal vergeben."""
    frei = list(angaben or [])
    out: list[dict | None] = []
    for f in faehren:
        treffer = next((a for a in frei if gleich(f, a)), None)
        if treffer is not None:
            frei.remove(treffer)
        out.append(treffer)
    return out


def aufbauen(
    faehren: list[dict] | None,
    coords: list[list[float]],
    angaben: list[dict] | None,
    zeit: Callable[[float], datetime] | None,
) -> list[Ueberfahrt]:
    """Die Überfahrten einer Route mit ihren Angaben.

    *zeit* nennt die geplante Durchfahrt bei Meter *m* (``zeitplan.durchfahrtszeit``)
    und gilt, solange niemand eine Abfahrt eingetragen hat."""
    if not faehren or len(coords) < 2:
        return []
    cum = _kumuliert(coords)
    land, pos = [], 0.0
    for f in [*sorted(faehren, key=lambda f: f["von_m"]), {"von_m": cum[-1], "bis_m": cum[-1]}]:
        stueck = _teil(coords, cum, pos, f["von_m"])
        if len(stueck) > 1:
            land.append(Linie(stueck))
        pos = f["bis_m"]
    out = []
    for nr, (f, a) in enumerate(zip(faehren, zuordnen(faehren, angaben))):
        see = _teil(coords, cum, f["von_m"], f["bis_m"])
        if len(see) < 2:
            continue
        a = a or {}
        ab, an = ortszeit(a.get("ab")), ortszeit(a.get("an"))
        dauer = int((an - ab).total_seconds()) if ab and an and an > ab else int(f["dauer_s"])
        quelle = "eingetragen" if ab else None
        if ab is None and an is not None:
            ab, quelle = an - timedelta(seconds=dauer), "eingetragen"
        if ab is None and zeit is not None:
            # Ein Halt am Hafen liegt selten genau am Anfang der Fährlinie: ein Stück
            # dahinter fragen und diese Fahrzeit wieder abziehen, sonst fehlte er.
            laenge = f["bis_m"] - f["von_m"]
            dahinter = min(AM_ANLEGER_M, laenge / 10)
            ab = ortszeit(zeit(f["von_m"] + dahinter) - timedelta(seconds=f["dauer_s"] * dahinter / laenge))
            quelle = "zeitplan" if ab else None
        out.append(Ueberfahrt(
            nr=nr, faehre=f, linie=Linie(see), land=land, dauer_s=dauer, ab=ab, ab_quelle=quelle,
            art=a.get("art") if a.get("art") in ARTEN else "faehre",
            name=a.get("name"), schiff=a.get("schiff"), mmsi=a.get("mmsi"),
            ab_eingetragen=a.get("ab"), an_eingetragen=a.get("an"),
        ))
    return out


def _am_ziel(ue: Ueberfahrt, fix: Fix) -> bool:
    f = ue.faehre
    zum_ziel = haversine_m(fix.lon, fix.lat, f["ziel_lon"], f["ziel_lat"])
    return zum_ziel <= min(HAFEN_M, ue.linie.laenge_m / 3)


def _am_start(ue: Ueberfahrt, fix: Fix) -> bool:
    f = ue.faehre
    return not _am_ziel(ue, fix) and haversine_m(fix.lon, fix.lat, f["lon"], f["lat"]) <= HAFEN_M


def _auf_see(ue: Ueberfahrt, fix: Fix) -> float | None:
    """Anteil der Überfahrt, wenn die Position auf See liegt."""
    if _am_ziel(ue, fix) or _am_start(ue, fix):
        return None
    anteil, abstand = ue.linie.lot(fix.lat, fix.lon)
    if abstand > min(SEE_M, max(HAFEN_M, ue.linie.laenge_m / 4)) or not 0 < anteil < 1:
        return None
    if ue.ab is not None and fix.t < ue.ab - SEE_VOR_ABFAHRT:
        return None
    if any(stueck.naeher_als(fix.lat, fix.lon, LAND_M) for stueck in ue.land):
        return None
    return anteil


def _an_bord(ue: Ueberfahrt, fix: Fix | None, hand: dict | None, jetzt: datetime) -> Stand | None:
    dauer = timedelta(seconds=ue.dauer_s)
    ab = ue.ab
    if hand is not None:
        if not hand.get("an_bord"):
            return None
        ab = ortszeit(hand.get("ab")) or ab
    elif ue.dauer_s < MIN_DAUER_S:
        return None
    schweigt = fix is None or (jetzt - fix.t).total_seconds() >= SCHWEIGEN_S
    see = _auf_see(ue, fix) if fix is not None else None
    if see is not None:
        ab = fix.t - see * dauer
    elif fix is not None and _am_start(ue, fix):
        if hand is None and not schweigt:
            return None
        ab = max(ab, fix.t) if ab is not None else None
    elif hand is None:
        return None
    elif fix is not None and ab is not None and fix.t > ab:
        return None  # an Land, nach der Abfahrt: angekommen
    if ab is None or (hand is None and jetzt < ab):
        return None
    an = ab + dauer
    if jetzt > an + NACHLAUF:
        return None
    return Stand(
        nr=ue.nr, ab=ab, an=an,
        anteil=max(0.0, min(1.0, (jetzt - ab) / dauer)) if ue.dauer_s > 0 else 1.0,
        quelle="automatisch" if hand is None else "manuell",
        geschaetzt=schweigt,
        ueberfaellig=(jetzt - an).total_seconds() >= UEBERFAELLIG_S,
    )


def stand(
    ueberfahrten: list[Ueberfahrt], fix: Fix | None, hand: dict | None, jetzt: datetime
) -> Stand | None:
    """Auf welcher Überfahrt das Fahrzeug ist — ``None``: auf keiner.

    Von hinten nach vorn: Wer eine spätere Überfahrt hinter sich hat, ist nicht
    mehr auf einer früheren, auch wenn deren Hafen derselbe ist (Rückfahrt)."""
    for ue in reversed(ueberfahrten):
        eigene = hand if hand and gleich(ue.faehre, hand) else None
        treffer = _an_bord(ue, fix, eigene, jetzt)
        if treffer is not None:
            return treffer
        if eigene is None and fix is not None and ue.ab is not None and fix.t >= ue.ab and _am_ziel(ue, fix):
            return None
    return None
