"""Fahrtaufzeichnung: die gefahrene Strecke je Fahrzeug, pro Konvoi zuschaltbar.

Neben der geplanten Route (zur Fahrt eingefroren) soll sich zeigen lassen,
was tatsächlich gefahren wurde — als Karte, GPX und Fahrtbericht. Aufgezeichnet
wird nur, wenn ``convoys.fahrt_aufzeichnen`` an ist und der Konvoi läuft
(``ortungsgeraet.LAUFEND``) oder gerade erst abgeschlossen wurde: Bündel eines
Trackers kommen nach dem Abschluss an, tragen aber Fix-Zeiten davor.

Dieser Teil ist rein, ohne Datenbank und ohne Uhr: ``annehmen`` sagt, ob ein
Punkt überhaupt gespeichert werden darf, ``noetig``, ob er nach der
Ausdünnung bleibt. Anders als beim Positionsverlauf (``positionsverlauf``)
zählt hier die **Gerätezeit** des Fixes; ein verspäteter Punkt (Zeit nicht
nach dem letzten gespeicherten) wird nie weggedünnt, sonst gingen nachgereichte
Tracker-Fixes verloren.

Der Datenbankteil darunter (``aufzeichnen``) wird an **jeder** Stelle gerufen,
die ``VehiclePosition`` schreibt — heute vier: Fahrer-Link (``track.py``), REST
und WebSocket der angemeldeten Ansicht (``tracking.py``) und das Ortungsgerät
(``geraete.py``, je Fix mit seiner GNSS-Zeit). ``tests/test_positionsverlauf.py``
prüft das am Quelltext. Beim ersten Punkt eines Konvois friert ``plan_einfrieren``
die geltende Route ein: verglichen wird mit dem Plan zur Fahrt, nicht mit einer
später neu berechneten Route.
"""
import asyncio
import math
import time
import uuid
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.convoy import Convoy
from app.models.fahrtaufzeichnung import FahrtPlan, FahrtPunkt
from app.models.route import Route
from app.models.zusammenfuehrung import GruppenFahrt, Zusammenfuehrung
from app.models.vehicle import Vehicle
from app.models.waypoint import Waypoint
from app.services import geometry as geo_svc
from app.services import knoten
from app.services.ortungsgeraet import LAUFEND
from app.services.positionsverlauf import abstand_m

# Ausdünnung
MIN_ABSTAND_M = 50
KURS_GRAD = 25
KURS_AB_M = 15
STAND_S = 300
MIN_S = 5

# Abweichung von der Plan-Route
ABWEICHUNG_M = 300
ABWEICHUNG_MIN_M = 1000

# Halte und Lücken
HALT_S = 300
HALT_RADIUS_M = 150
HALT_WEGPUNKT_M = 500
LUECKE_S = 600

# Nachlauf nach „abgeschlossen", in dem noch Punkte mit älterer Zeit gelten
NACHLAUF = timedelta(hours=24)

Punkt = tuple[datetime, float, float]


def annehmen(
    status: str,
    schalter: bool,
    abgeschlossen_at: datetime | None,
    t: datetime,
    jetzt: datetime,
) -> bool:
    """Ob ein Fix mit der Zeit ``t`` aufgezeichnet werden darf."""
    if not schalter:
        return False
    if status in LAUFEND:
        return True
    if abgeschlossen_at is None:
        return False
    return t < abgeschlossen_at and jetzt - abgeschlossen_at <= NACHLAUF


def _peilung(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Anfangskurs des Großkreises in Grad (0–360)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360


def noetig(
    vorletzter: Punkt | None,
    letzter: Punkt | None,
    t: datetime,
    lat: float,
    lon: float,
) -> bool:
    """Ob ein neuer Punkt in die Aufzeichnung gehört."""
    if letzter is None:
        return True
    lt, llat, llon = letzter
    if t <= lt:
        return True  # verspätet: nachgereichte Fixes nie ausdünnen
    vergangen = (t - lt).total_seconds()
    if vergangen < MIN_S:
        return False
    abstand = abstand_m(llat, llon, lat, lon)
    if abstand >= MIN_ABSTAND_M:
        return True
    if vorletzter is not None and abstand >= KURS_AB_M:
        _, vlat, vlon = vorletzter
        alt = _peilung(vlat, vlon, llat, llon)
        neu = _peilung(llat, llon, lat, lon)
        diff = abs(alt - neu) % 360
        if min(diff, 360 - diff) >= KURS_GRAD:
            return True
    return vergangen >= STAND_S


# ── Datenbank ──────────────────────────────────────────────────────────────

# Status und Schalter ändern sich selten, gefragt wird mit jeder Position. Ein
# Konvoi mit ausgeschaltetem Schalter kostet so nur diesen Blick in den Speicher.
# Eine Minute veraltet ist harmlos; ``update_convoy`` leert ihn beim Umschalten.
_ZUSTAND_TTL_S = 60.0
_zustand: dict[uuid.UUID, tuple[tuple[str, bool, datetime | None], float]] = {}


def vergessen() -> None:
    """Zwischenspeicher leeren — nach Umschalten oder Statuswechsel eines Konvois."""
    _zustand.clear()


# Der Schalter beim Fahrer: Frame ``fahrt_aufzeichnung`` beim Umschalten (``convoys.py``) und
# als Anfangsstand bei jedem Verbindungsaufbau mit Gerätekennung (``track.py``). Ohne den
# Anfangsstand behielte die Begleit-App nach einem Funkloch, was sie vorher wusste.
#
# Beide Stellen senden nur unter dieser Sperre je Konvoi. Der Anfangsstand liest den Schalter
# frisch aus der Datenbank und schickt ihn, ohne dass dazwischen ein Umschalt-Frame
# hinausgeht. Schaltet die Führung genau dann um, kommt ihr Frame also **nach** dem
# Anfangsstand an und überschreibt ihn — nie umgekehrt. Das reicht, weil die Verbindung schon
# im ``tracking_manager`` steht, bevor gelesen wird: Ein Umschalten danach erreicht sie, eines
# davor hat der Lesende schon in der Datenbank. Prozesslokal wie der ``tracking_manager``
# selbst, dessen Frames auch nur die Verbindungen dieses Prozesses erreichen.
_schalter_sperren: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def schalter_sperre(convoy_id: str) -> asyncio.Lock:
    """Die Sperre für den Schalterstand eines Konvois (``str(convoy_id)``).

    Schwach gehalten: Sie lebt, solange jemand sie hält, und ein Konvoi ohne offene Verbindung
    belegt keinen Speicher."""
    sperre = _schalter_sperren.get(convoy_id)
    if sperre is None:
        sperre = asyncio.Lock()
        _schalter_sperren[convoy_id] = sperre
    return sperre


def schalter_frame(an: bool) -> dict:
    """Was die Begleit-App über den Schalter erfährt — beim Umschalten wie beim Verbinden."""
    return {"type": "fahrt_aufzeichnung", "an": bool(an)}


async def _konvoi_zustand(
    db: AsyncSession, convoy_id: uuid.UUID
) -> tuple[str, bool, datetime | None] | None:
    cached = _zustand.get(convoy_id)
    if cached is not None and time.monotonic() - cached[1] < _ZUSTAND_TTL_S:
        return cached[0]
    zeile = (
        await db.execute(
            select(Convoy.status, Convoy.fahrt_aufzeichnen, Convoy.abgeschlossen_at)
            .where(Convoy.id == convoy_id)
        )
    ).first()
    if zeile is None:
        return None
    zustand = (zeile[0], bool(zeile[1]), zeile[2])
    _zustand[convoy_id] = (zustand, time.monotonic())
    return zustand


async def plan_einfrieren(db: AsyncSession, convoy_id: uuid.UUID, gueltig_ab: datetime) -> bool:
    """Die aktuelle Route samt Wegpunkten als Plan zur Fahrt ablegen.

    False ohne Route (oder ohne Linie) — dann legt die nächste Berechnung den
    ersten Plan an. Committet nicht."""
    route = (
        await db.execute(select(Route).where(Route.convoy_id == convoy_id))
    ).scalar_one_or_none()
    if route is None or route.geometry is None:
        return False
    geojson = geo_svc.linestring_to_geojson(route.geometry)
    if geojson is None:
        return False
    wegpunkte = []
    for wp in (
        await db.execute(
            select(Waypoint).where(Waypoint.convoy_id == convoy_id).order_by(Waypoint.order_index)
        )
    ).scalars():
        c = geo_svc.waypoint_coords(wp)
        if c["lat"] is None or c["lon"] is None:
            continue
        wegpunkte.append({
            "name": wp.name, "type": wp.type, "lat": c["lat"], "lon": c["lon"],
            "order_index": wp.order_index,
        })
    await db.execute(
        insert(FahrtPlan).values(
            convoy_id=convoy_id,
            gueltig_ab=gueltig_ab,
            # Über JSON gereicht: shapely liefert Tupel, gespeichert werden Listen.
            geojson={"type": geojson["type"], "coordinates": [list(p) for p in geojson["coordinates"]]},
            distance_m=route.distance_m,
            duration_s=route.duration_s,
            wegpunkte=wegpunkte,
        )
    )
    return True


async def umgeplant(db: AsyncSession, convoy: Convoy) -> bool:
    """Neue Plan-Fassung nach einer Berechnung, solange der Konvoi fährt.

    Nur bei eingeschaltetem Schalter und Status in ``LAUFEND``, und nur, wenn
    die Fahrt schon begonnen hat: ein Plan oder ein Punkt existiert. Ohne beides
    ist es die Berechnung vor dem ersten Punkt; hatte der erste Punkt keine Route
    (kein Plan), legt diese Berechnung den ersten Plan an. Nach dem Abschluss
    entsteht nichts mehr — der Vergleich bleibt beim Plan zur Fahrt. Committet
    nicht."""
    if not convoy.fahrt_aufzeichnen or convoy.status not in LAUFEND:
        return False
    # Dieselbe Sperre wie beim ersten Punkt in ``aufzeichnen``: kein zweiter erster Plan.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:k)"),
        {"k": knoten.sperrschluessel(f"fahrtplan:{convoy.id}")},
    )
    plan = (
        await db.execute(select(FahrtPlan.id).where(FahrtPlan.convoy_id == convoy.id).limit(1))
    ).first()
    if plan is None:
        punkt = (
            await db.execute(select(FahrtPunkt.id).where(FahrtPunkt.convoy_id == convoy.id).limit(1))
        ).first()
        if punkt is None:
            return False
    return await plan_einfrieren(db, convoy.id, datetime.now(timezone.utc))


async def _erster_punkt_des_konvois(db: AsyncSession, convoy_id: uuid.UUID) -> bool:
    """Weder Punkt noch Plan: dann gehört zu diesem Punkt der Plan zur Fahrt.

    Unter einer Sperre je Konvoi bis zum Ende der Transaktion: Kommen die ersten
    Punkte zweier Fahrzeuge gleichzeitig, sieht der zweite den Plan des ersten,
    statt einen zweiten anzulegen."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:k)"),
        {"k": knoten.sperrschluessel(f"fahrtplan:{convoy_id}")},
    )
    punkt = (
        await db.execute(select(FahrtPunkt.id).where(FahrtPunkt.convoy_id == convoy_id).limit(1))
    ).first()
    if punkt is not None:
        return False
    plan = (
        await db.execute(select(FahrtPlan.id).where(FahrtPlan.convoy_id == convoy_id).limit(1))
    ).first()
    return plan is None


async def aufzeichnen(
    db: AsyncSession,
    convoy_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    lat: float,
    lon: float,
    *,
    jetzt: datetime | None = None,
    quelle: str | None = None,
) -> bool:
    """Punkt aufzeichnen, falls der Konvoi aufzeichnet (``annehmen``) und der
    Punkt nach der Ausdünnung bleibt (``noetig``). ``jetzt`` ist die Zeit des
    Punktes (GNSS-Zeit beim Tracker), sonst die Serverzeit. Committet nicht —
    das tut der Aufrufer zusammen mit der Live-Position."""
    uhr = datetime.now(timezone.utc)
    t = jetzt or uhr
    zustand = await _konvoi_zustand(db, convoy_id)
    if zustand is None or not annehmen(*zustand, t, uhr):
        return False
    letzte = (
        await db.execute(
            select(FahrtPunkt.recorded_at, FahrtPunkt.lat, FahrtPunkt.lon)
            .where(FahrtPunkt.convoy_id == convoy_id, FahrtPunkt.vehicle_id == vehicle_id)
            .order_by(FahrtPunkt.recorded_at.desc())
            .limit(2)
        )
    ).all()
    letzter = tuple(letzte[0]) if letzte else None
    vorletzter = tuple(letzte[1]) if len(letzte) > 1 else None
    if not noetig(vorletzter, letzter, t, lat, lon):
        return False
    # Nur der erste Punkt eines Fahrzeugs kann der erste des Konvois sein —
    # so kostet die Frage nach dem Plan nicht jeden Punkt zwei Abfragen.
    if letzter is None and await _erster_punkt_des_konvois(db, convoy_id):
        await plan_einfrieren(db, convoy_id, t)
    name = (await db.execute(select(Vehicle.name).where(Vehicle.id == vehicle_id))).scalar_one_or_none()
    # ON CONFLICT: ein wiederholtes Tracker-Bündel (Antwort verloren) trägt
    # dieselben Fix-Zeiten — ``noetig`` lässt sie als „verspätet" durch, der
    # eindeutige Index hält sie draußen.
    ergebnis = await db.execute(
        pg_insert(FahrtPunkt).values(
            id=uuid.uuid4(),
            convoy_id=convoy_id,
            vehicle_id=vehicle_id,
            # Das Fahrzeug hat (noch) keine eigene Farbe; die Spalte hält Platz.
            fahrzeug_name=name or "",
            fahrzeug_farbe=None,
            recorded_at=t,
            lat=lat,
            lon=lon,
            quelle=quelle,
        ).on_conflict_do_nothing()
    )
    return bool(ergebnis.rowcount)


class SpurPunkt(NamedTuple):
    """Ein aufgezeichneter Punkt ohne ORM-Ballast (bei 150 000 Punkten zählt es)."""

    recorded_at: datetime
    lat: float
    lon: float
    quelle: str | None


@dataclass
class FahrzeugSpur:
    """Die Punkte eines Fahrzeugs, nach Zeit sortiert, mit Name und Farbe von der Zeile."""

    vehicle_id: uuid.UUID | None
    name: str
    farbe: str | None
    punkte: list[SpurPunkt] = field(default_factory=list)


@dataclass
class FahrtDaten:
    aufzeichnen: bool
    plaene: list[FahrtPlan]
    spuren: list[FahrzeugSpur]
    # Wann ein Fahrzeug in einer Gruppe fuhr und jetzt wieder hier ist: von, bis, Name der Gruppe.
    in_gruppe: dict[uuid.UUID, list[tuple[datetime, datetime, str]]] = field(default_factory=dict)


async def daten_laden(db: AsyncSession, convoy_id: uuid.UUID) -> FahrtDaten:
    """Alle Punkte und Pläne eines Konvois, je Fahrzeug gruppiert.

    Name und Farbe kommen aus der Punktzeile, nicht aus dem Fahrzeug: wurde es
    nach dem Marsch aus dem Pool gelöscht (``vehicle_id`` NULL), bleibt die Fahrt
    lesbar. Gelöschte Fahrzeuge ohne Kennung werden nach Namen zusammengefasst.
    Nur die gebrauchten Spalten, als Tupel."""
    schalter = (
        await db.execute(select(Convoy.fahrt_aufzeichnen).where(Convoy.id == convoy_id))
    ).scalar_one_or_none()
    plaene = list(
        (
            await db.execute(
                select(FahrtPlan).where(FahrtPlan.convoy_id == convoy_id).order_by(FahrtPlan.gueltig_ab)
            )
        ).scalars()
    )
    spuren: dict[object, FahrzeugSpur] = {}
    zeilen = await db.stream(
        select(
            FahrtPunkt.vehicle_id, FahrtPunkt.fahrzeug_name, FahrtPunkt.fahrzeug_farbe,
            FahrtPunkt.recorded_at, FahrtPunkt.lat, FahrtPunkt.lon, FahrtPunkt.quelle,
        )
        .where(FahrtPunkt.convoy_id == convoy_id)
        .order_by(FahrtPunkt.recorded_at)
    )
    async for vid, name, farbe, t, lat, lon, quelle in zeilen:
        schluessel = vid if vid is not None else ("name", name)
        spur = spuren.get(schluessel)
        if spur is None:
            spur = spuren[schluessel] = FahrzeugSpur(vid, name, farbe)
        spur.punkte.append(SpurPunkt(t, lat, lon, quelle))
    in_gruppe: dict[uuid.UUID, list[tuple[datetime, datetime, str]]] = {}
    for vid, von, bis, name in await db.execute(
        select(GruppenFahrt.vehicle_id, GruppenFahrt.von, GruppenFahrt.bis, Convoy.name)
        .join(Zusammenfuehrung, Zusammenfuehrung.id == GruppenFahrt.zusammenfuehrung_id)
        .join(Convoy, Convoy.id == GruppenFahrt.gruppe_id)
        .where(Zusammenfuehrung.stamm_id == convoy_id, GruppenFahrt.vehicle_id.is_not(None))
    ):
        in_gruppe.setdefault(vid, []).append((von, bis, name))
    return FahrtDaten(bool(schalter), plaene, list(spuren.values()), in_gruppe)
