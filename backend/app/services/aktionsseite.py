"""Was eine öffentliche Aktionsseite zeigen darf — und was nicht.

Die Aktionsseite zeigt Konvois einer Organisation öffentlich: zum Teilen, für
die Presse, für einen Bildschirm bei einer Veranstaltung. Drei Regeln machen
das vertretbar, und alle drei gelten **hier**, nicht im Browser und nicht in
der Anwendung, die die Seite ausliefert (Convoyplan-EventTracker):

1. **Verzögert.** Ausgeliefert wird nur, was mindestens ``delay_minutes`` alt
   ist (Untergrenze 60, auch in der Datenbank erzwungen). Ein Filter beim
   Empfänger wäre einer, den jeder mit den Entwicklertools aushebelt — und die
   Echtzeitposition eines beladenen Lkw ist genau das, was nicht hinaus soll.
2. **Geparkt, sobald der Konvoi steht.** Die Verzögerung schützt einen
   fahrenden Konvoi. Einen parkenden nicht: Steht er um 20 Uhr auf einem
   Autohof, zeigte die Seite ab 22 Uhr den Parkplatz metergenau, die ganze
   Nacht. Steht er also zum verzögerten Zeitpunkt, erscheint er an einer
   Stelle seiner Route 10 bis 25 km vor oder hinter dem Halt, und die
   gefahrene Linie endet davor. Was dazwischen fehlt, ergänzt ``luecke`` aus
   der geplanten Route, ohne Abstecher zu geplanten Halten. Schon auf dem Weg dorthin und noch eine
   Strecke danach gilt er als haltend — die Verzögerung lässt dafür in die
   Zukunft schauen. Sonst verriete die letzte genaue Position vor der Pause
   oder die erste danach den Halt. Ohne Route bleibt es beim groben Raster;
   ohne Daten gilt er als stehend — im Zweifel grob.
3. **Nur, was ausdrücklich freigegeben ist.** Ein Punkt je Konvoi, keine
   Fahrzeuge, Rufnamen, Telefonnummern, Stärken, Betriebsstoffe oder Alarme,
   kein interner Konvoiname, keine Kennung aus der Datenbank. Die Liste steht
   als Schema in ``api/routes/aktionsseite.py`` und wird von
   ``tests/test_aktionsseite_felder.py`` festgehalten.

Dazu: Ein Konvoi **in Planung** ist noch nicht losgefahren. Seine Fahrzeuge
senden zum Teil schon, stehen aber auf dem Hof — hinaus geht davon nichts, auch
nicht, nachdem er aktiv geschaltet ist (``Convoy.aktiv_seit``).

Die Entscheidungen sind reine Funktionen ohne Datenbank und Uhr;
``nutzlast`` setzt sie mit den Daten zusammen.
"""
import asyncio
import hashlib
import hmac
import math
import uuid
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, Point
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.config import settings
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPost,
    VehiclePositionTrail,
)
from app.models.route import Route
from app.models.waypoint import Waypoint
from app.services import geometry as geo_svc
from app.services import ueberfahrt as ueberfahrt_svc
from app.services import ueberfahrt_lauf
from app.services.positionsverlauf import abstand_m

MIN_VERZOEGERUNG_MIN = 60
MAX_VERZOEGERUNG_MIN = 360

# Ab wann ein Konvoi als stehend gilt: so lange innerhalb des Radius.
STEHEN_AB = timedelta(minutes=20)
STEHEN_RADIUS_M = 300.0
# Rasterweite der Vergröberung in Breitengrad (0,1° ≈ 11 km).
RASTER_GRAD = 0.1
# Die Linie endet so weit vor einem Halt, dass sie ihn nicht verrät.
LINIE_ABSTAND_ZUM_HALT_M = 10_000.0
# Am genau gezeigten Ziel (``ziel_genau``) endet sie so weit vor *diesem* Punkt,
# egal wo im Umkreis die Lkw stehen. Größer als ``ANKUNFT_RADIUS_M``, sonst
# könnte das Ende neben dem echten Halt liegen.
LINIE_ABSTAND_ZUM_STERN_M = 4_000.0
# Ziel erreicht, wenn der Konvoi so nah am Ziel ist (``rahmen``, ``_am_ziel``).
ANKUNFT_RADIUS_M = 3_000.0
# Ein Fahrzeug, allen voran die Spitze, vertritt den Konvoi, solange seine
# letzte Position nicht deutlich älter ist als die frischeste im Konvoi.
SPITZE_TOLERANZ = timedelta(minutes=15)
# Abgehängt: Mehr als die Hälfte der anderen ist auf der Route so viel weiter.
# Wer so lange nicht mehr gesendet hat oder so weit neben der Route steht,
# zählt dabei nicht mit.
ABGEHAENGT_M = 10_000.0
ABGEHAENGT_ALTER = timedelta(hours=2)
# Wie weit zurück die Linie reicht. Eine Fahrt dauert Tage, nicht Wochen.
VERLAUF_FENSTER = timedelta(days=14)
# Douglas-Peucker in Grad (~50 m) — genug für eine Übersichtskarte.
LINIE_TOLERANZ_GRAD = 0.0005
# Wo ein haltender Konvoi erscheint: so weit vor oder hinter dem Halt, auf
# seiner Route. Fest je Halt, nicht je Abruf — ein Versatz, der sich ändert,
# ließe sich herausmitteln. Je Halt des Konvois, nicht des Fahrzeugs, das ihn
# gerade vertritt (``gemeinsamer_stand``).
PARKEN_MIN_M = 10_000.0
PARKEN_MAX_M = 25_000.0
# Schutzbereich um einen Halt: Wer darin ist, gilt als haltend — auf der
# Anfahrt schon, nach der Abfahrt noch. Der Radius ist je Halt und Richtung
# ein anderer, sonst läge der Halt genau einen bekannten Abstand hinter der
# ersten genauen Position nach der Pause.
SCHUTZ_MIN_M = 12_000.0
SCHUTZ_MAX_M = 30_000.0
# Fahrzeuge, die gleichzeitig so nah beieinander stehen, halten gemeinsam. Klein
# gegen ``PARKEN_MIN_M``: Der Parkplatz rechnet ab dem ersten von ihnen.
GEMEINSAM_M = 2_000.0
# Das Stück geplanter Route zwischen Linie und Parkplatz (``luecke``): nur, wo
# die Linie auf der Route endet, und nie mehr als so viel davon.
LUECKE_NAEHE_M = 2_000.0
LUECKE_MAX_M = 60_000.0
# Abstecher (Abfahrt, Autohof, zurück) werden abgeschnitten, der Rest so grob
# vereinfacht, dass auch ein Rastplatz an der Fahrbahn verschwindet.
LUECKE_SCHRITT_M = 250.0
LUECKE_ABSTECHER_M = 20_000.0
LUECKE_TOLERANZ_M = 250.0
# Funkloch: Der Verlauf hat einen Punkt je Minute, bei 90 km/h also alle
# 1,5 km. Erst ab hier fehlt sichtbar ein Stück Straße.
LOCH_AB_M = 5_000.0
# Ist die geplante Route so viel länger als die Luftlinie, ist der Konvoi
# vermutlich anders gefahren.
LOCH_UMWEG = 2.5
# Ein Loch füllt, wer an beiden Enden vorbeikam: so nah, so weit vor oder
# hinter dem gezeigten Fahrzeug, und mit so viel Unterschied zwischen den
# Enden. Der muss unter ``STEHEN_AB`` bleiben, sonst wird aus einem Halt des
# einen eine Fahrt des anderen.
ANSCHLUSS_NAEHE_M = 2_000.0
ANSCHLUSS_ABSTAND = timedelta(minutes=30)
ANSCHLUSS_DRIFT = timedelta(minutes=10)
# Passt die Zeit nicht, zeigt der Weg der anderen noch die Straße (``_spur``):
# so lange vor und nach dem Loch. Ist einer noch nicht hindurch, darf ihm bis
# zu dessen Ende so viel fehlen.
SPUR_FENSTER = timedelta(hours=2)
SPUR_REST_M = 40_000.0


@dataclass(frozen=True)
class Punkt:
    t: datetime
    lat: float
    lon: float


@dataclass
class Kandidat:
    """Ein Fahrzeug des Konvois mit seinem Verlauf bis zur Stichzeit."""

    spitze: bool
    reihenfolge: int
    punkte: list[Punkt] = field(default_factory=list)
    # „An Bord" von Hand (``services/ueberfahrt.py``).
    ueberfahrt: dict | None = None


def stichzeit(jetzt: datetime, verzoegerung_min: int) -> datetime:
    """Der Zeitpunkt, bis zu dem die Seite Daten zeigt."""
    return jetzt - timedelta(minutes=max(verzoegerung_min, MIN_VERZOEGERUNG_MIN))


def bis(punkte: list[Punkt], stich: datetime) -> list[Punkt]:
    """Nur Punkte bis zur Stichzeit, zeitlich sortiert."""
    return sorted((p for p in punkte if p.t <= stich), key=lambda p: p.t)


def _nicht_abgebogen(kandidaten: list[Kandidat], route: "Strecke | None") -> list[Kandidat]:
    """Ohne die Fahrzeuge, die die Route verlassen haben, während andere ihr folgten.

    Teilt sich der Konvoi, zeigt die Seite den Teil, der zum Ziel fährt. Biegen
    mehr ab, als weiterfahren, ist es eine Umleitung, und alle bleiben — bis
    einer das Ende der Route erreicht (nicht bei einer Rundfahrt, dort ist es
    der Start). Wer der Route weiter gefolgt ist, zählt auch, wenn er seither
    schweigt oder am Ziel Orte abseits von ihr anfährt."""
    if route is None or len(kandidaten) < 2:
        return kandidaten

    def daneben(p: Punkt) -> float:
        return route.linie.distance(route.meter(p.lat, p.lon))

    # Wann und wo jeder zuletzt auf der Route war; wer es nie war, an ihrem Anfang.
    zuletzt: dict[int, tuple[datetime, float]] = {}
    for i, k in enumerate(kandidaten):
        p = next((p for p in reversed(k.punkte) if daneben(p) <= LUECKE_NAEHE_M), None)
        zuletzt[i] = (p.t, route.entlang(p.lat, p.lon)) if p else (k.punkte[0].t, 0.0)
    # Zwei Punkte hintereinander, einer allein ist ein Ausreißer.
    ab = {
        i for i in zuletzt
        if all(daneben(p) > ABGEHAENGT_M for p in kandidaten[i].punkte[-2:])
    }
    laenge = route.linie.length
    rundfahrt = abstand_m(*route.bei(0.0), *route.bei(laenge)) <= ANKUNFT_RADIUS_M
    da = set() if rundfahrt else {j for j, (_, m) in zuletzt.items() if laenge - m <= ABGEHAENGT_M}
    raus = []
    for i, k in enumerate(kandidaten):
        if i in ab:
            t, m = zuletzt[i]
            weiter = {j for j, (tj, mj) in zuletzt.items() if tj > t and mj - m > ABGEHAENGT_M}
            if weiter & da or len(weiter) >= len(ab - weiter):
                continue
        raus.append(k)
    return raus


def _nicht_abgehaengt(kandidaten: list[Kandidat], route: "Strecke | None") -> list[Kandidat]:
    """Ohne die Fahrzeuge, denen die meisten anderen weit voraus sind.

    Auch ein Vorausfahrendes, das gerade schweigt, zählt: Es ist nicht
    zurückgefahren, und die Seite soll es ebenso wenig."""
    if route is None or len(kandidaten) < 2:
        return kandidaten
    frischeste = max(k.punkte[-1].t for k in kandidaten)
    ort = {}
    for i, k in enumerate(kandidaten):
        p = k.punkte[-1]
        if (
            frischeste - p.t <= ABGEHAENGT_ALTER
            and route.linie.distance(route.meter(p.lat, p.lon)) <= ABGEHAENGT_M
        ):
            ort[i] = route.entlang(p.lat, p.lon)
    raus = []
    for i, k in enumerate(kandidaten):
        voraus = sum(m - ort[i] > ABGEHAENGT_M for m in ort.values()) if i in ort else 0
        if voraus * 2 <= len(ort) - 1:
            raus.append(k)
    return raus


def vertreter(kandidaten: list[Kandidat], route: "Strecke | None" = None) -> Kandidat | None:
    """Das Fahrzeug, das den Konvoi auf der Karte vertritt.

    Das Spitzenfahrzeug, solange es frisch meldet; fällt es aus, das vorderste
    der Marschfolge, das frisch meldet — nicht das zuletzt sendende, das wäre
    jede Minute ein anderes. Mit ``route``
    keines, das abgehängt ist: Meldet sich die Spitze weit hinter den anderen
    zurück, führe der Konvoi auf der Seite sonst rückwärts. Und keines, das
    abgebogen ist, während andere zum Ziel fuhren."""
    mit_daten = _nicht_abgebogen([k for k in kandidaten if k.punkte], route)
    mit_daten = _nicht_abgehaengt(mit_daten, route)
    if not mit_daten:
        return None
    frischeste = max(k.punkte[-1].t for k in mit_daten)
    frisch = [k for k in mit_daten if frischeste - k.punkte[-1].t <= SPITZE_TOLERANZ]
    return min(frisch, key=lambda k: (not k.spitze, k.reihenfolge))


def _vorbei(punkte: list[Punkt], p: Punkt) -> tuple[timedelta, float] | None:
    """Wann und wo in ``punkte`` ein Fahrzeug an ``p`` vorbeikam.

    Zeitabstand (positiv: später) und Stelle als Index mit Nachkommastelle.
    Zwischen zwei Punkten zählt die Verbindung, denn auch dieses Fahrzeug kann
    Lücken haben; nicht aber über eine Funkstille, die ein Halt sein kann."""
    von = max(bisect_left(punkte, p.t - ANSCHLUSS_ABSTAND, key=lambda q: q.t) - 1, 0)
    bis_ = bisect_right(punkte, p.t + ANSCHLUSS_ABSTAND, key=lambda q: q.t)
    kos = math.cos(math.radians(p.lat))

    def meter(q: Punkt) -> tuple[float, float]:
        return (q.lon - p.lon) * _M_JE_GRAD * kos, (q.lat - p.lat) * _M_JE_GRAD

    nah: dict[int, list[tuple[float, float, datetime]]] = {}
    for i in range(von, min(bis_, len(punkte) - 1)):
        a, b = punkte[i], punkte[i + 1]
        (ax, ay), (bx, by) = meter(a), meter(b)
        dx, dy = bx - ax, by - ay
        laenge = math.hypot(dx, dy)
        f = min(max(-(ax * dx + ay * dy) / laenge**2, 0.0), 1.0) if laenge else 0.0
        still = b.t - a.t >= STEHEN_AB
        # Eine lange Verbindung schneidet Kurven, die Straße liegt daneben.
        naehe = ANSCHLUSS_NAEHE_M if still else max(ANSCHLUSS_NAEHE_M, laenge / 4)
        for g in (0.0, 1.0) if still else (f,):
            d, t = math.hypot(ax + g * dx, ay + g * dy), a.t + g * (b.t - a.t)
            if d <= naehe and abs(t - p.t) <= ANSCHLUSS_ABSTAND:
                nah.setdefault(i, []).append((d, i + g, t))
    if not nah:
        return None
    # Die Zeit vom zeitlich nächsten Mal, die Stelle vom nächsten Punkt dieser
    # Vorbeifahrt: So bleibt ein gemeinsamer Halt erhalten, und die Linie
    # läuft nicht erst ein Stück zurück.
    i, t = min(((i, t) for i, xs in nah.items() for _, _, t in xs), key=lambda x: abs(x[1] - p.t))
    erster = letzter = i
    while erster - 1 in nah:
        erster -= 1
    while letzter + 1 in nah:
        letzter += 1
    stelle = min(x for j in range(erster, letzter + 1) for x in nah[j])[1]
    return t - p.t, stelle


def _im_loch(punkte: list[Punkt], a: Punkt, b: Punkt) -> tuple[list[Punkt], timedelta] | None:
    """Was ein anderes Fahrzeug zwischen ``a`` und ``b`` meldete, auf die Zeit
    des gezeigten umgerechnet, und sein Zeitabstand. ``None``: fuhr nicht mit."""
    am_anfang, am_ende = _vorbei(punkte, a), _vorbei(punkte, b)
    if am_anfang is None or am_ende is None:
        return None
    abstand, von = am_anfang
    if abs(am_ende[0] - abstand) > ANSCHLUSS_DRIFT:
        return None
    # Verschoben, nicht gestaucht: Ein Halt behält seine Dauer.
    return [
        Punkt(min(max(p.t - abstand, a.t), b.t), p.lat, p.lon)
        for p in punkte[math.floor(von) + 1 : math.ceil(am_ende[1])]
    ], abstand


def _fehlt(punkte: list[Punkt]) -> float:
    """Meter Luftlinie in Löchern."""
    d = (abstand_m(a.lat, a.lon, b.lat, b.lon) for a, b in zip(punkte, punkte[1:]))
    return sum(x for x in d if x > LOCH_AB_M)


def auffuellen(punkte: list[Punkt], andere: list[list[Punkt]]) -> list[Punkt]:
    """``punkte`` mit den Verläufen der ``andere`` in den Funklöchern.

    Alles muss schon bis zur Stichzeit gekürzt sein. Ein Loch, das dann noch
    offen ist, hat kein Ende und bleibt eines: Wo der Konvoi gerade ist,
    entscheidet allein das Fahrzeug, das ihn vertritt."""
    raus = punkte[:1]
    for a, b in zip(punkte, punkte[1:]):
        if abstand_m(a.lat, a.lon, b.lat, b.lon) > LOCH_AB_M:
            wahl = None
            for i, verlauf in enumerate(andere):
                stueck = _im_loch(verlauf, a, b)
                if stueck is None or not stueck[0]:
                    continue
                rang = (_fehlt([a, *stueck[0], b]), abs(stueck[1]))
                if rang[0] < _fehlt([a, b]) and (wahl is None or rang < wahl[0]):
                    wahl = rang, i, stueck[0]
            if wahl is not None:
                _, i, stueck = wahl
                # Was auch ihm fehlt, hat vielleicht ein drittes.
                raus += auffuellen([a, *stueck, b], andere[:i] + andere[i + 1 :])[1:]
                continue
        raus.append(b)
    return raus


def steht(punkte: list[Punkt], stich: datetime) -> bool:
    """Ob der Konvoi zur Stichzeit steht — allein aus dem, was bis dahin war.

    Ohne Daten seit ``STEHEN_AB`` gilt er als stehend: Ein Handy, das nichts
    mehr sendet, liegt oft in einem geparkten Fahrzeug."""
    if not punkte:
        return True
    letzter = punkte[-1]
    if stich - letzter.t >= STEHEN_AB:
        return True
    seit = letzter.t
    for p in reversed(punkte):
        if abstand_m(p.lat, p.lon, letzter.lat, letzter.lon) > STEHEN_RADIUS_M:
            break
        seit = p.t
    return stich - seit >= STEHEN_AB


@dataclass(frozen=True)
class Halt:
    """Ein Halt im Verlauf: Punkte ``anfang`` bis ``ende`` am selben Ort."""

    anfang: int
    ende: int
    lat: float
    lon: float


@dataclass(frozen=True)
class Stand:
    """Wann und wo ein Fahrzeug hielt — über den ganzen Konvoi vergleichbar."""

    ab: datetime
    bis: datetime
    lat: float
    lon: float


def halte(punkte: list[Punkt], datenende: datetime) -> list[Halt]:
    """Alle Halte im Verlauf.

    Ein Halt sind ``STEHEN_AB`` im Umkreis von ``STEHEN_RADIUS_M`` — oder eine
    Funkstille von mindestens ``STEHEN_AB``, auch am Ende bis ``datenende``."""
    gefunden = []
    i = 0
    while i < len(punkte):
        a = punkte[i]
        j = i
        while (
            j + 1 < len(punkte)
            and abstand_m(punkte[j + 1].lat, punkte[j + 1].lon, a.lat, a.lon) <= STEHEN_RADIUS_M
        ):
            j += 1
        still = (punkte[j + 1].t if j + 1 < len(punkte) else datenende) - punkte[j].t
        if punkte[j].t - a.t >= STEHEN_AB or still >= STEHEN_AB:
            gefunden.append(Halt(i, j, a.lat, a.lon))
        i = j + 1
    return gefunden


def _stand(punkte: list[Punkt], halt: Halt, datenende: datetime) -> Stand:
    danach = punkte[halt.ende + 1].t if halt.ende + 1 < len(punkte) else datenende
    return Stand(punkte[halt.anfang].t, danach, halt.lat, halt.lon)


def gemeinsamer_stand(stand: Stand, alle: list[Stand]) -> Stand:
    """Der früheste Stand unter denen, die mit ``stand`` gemeinsam halten:
    gleichzeitig und in der Nähe, auch über Fahrzeuge dazwischen.

    An ihm hängt der Versatz. Hinge er am Fahrzeug, das den Konvoi gerade
    vertritt, spränge der Parkplatz bei jedem Wechsel — und zwei Plätze für
    denselben Halt grenzen ihn ein."""
    gruppe, offen = [stand], [s for s in alle if s != stand]
    for a in gruppe:  # wächst beim Durchlaufen
        nah = [
            s for s in offen
            if s.ab <= a.bis and a.ab <= s.bis and abstand_m(s.lat, s.lon, a.lat, a.lon) <= GEMEINSAM_M
        ]
        gruppe += nah
        offen = [s for s in offen if s not in nah]
    return min(gruppe, key=lambda s: (s.ab, s.lat, s.lon))


def _zufall(schluessel: bytes, halt_t: datetime) -> tuple[float, float, float, float]:
    """Vier feste Zahlen in [0, 1) je Halt: geheim, aber bei jedem Abruf gleich."""
    d = hmac.new(schluessel, halt_t.isoformat().encode(), hashlib.sha256).digest()
    return tuple(int.from_bytes(d[k : k + 4], "big") / 2**32 for k in (0, 4, 8, 12))


def schutzbereich(
    punkte: list[Punkt], halt: Halt, seit: datetime, schluessel: bytes
) -> tuple[datetime, datetime | None]:
    """Von wann bis wann der Konvoi wegen dieses Halts als haltend gilt.

    Ab dem ersten Punkt im Anfahrtsradius bis vor den ersten außerhalb des
    Abfahrtsradius; ``None``, solange er den noch nicht verlassen hat.
    ``seit`` ist der Beginn des gemeinsamen Stands."""
    _, _, u_an, u_ab = _zufall(schluessel, seit)
    r_an = SCHUTZ_MIN_M + u_an * (SCHUTZ_MAX_M - SCHUTZ_MIN_M)
    r_ab = SCHUTZ_MIN_M + u_ab * (SCHUTZ_MAX_M - SCHUTZ_MIN_M)
    von = halt.anfang
    while von > 0 and abstand_m(punkte[von - 1].lat, punkte[von - 1].lon, halt.lat, halt.lon) < r_an:
        von -= 1
    bis_ = halt.ende + 1
    while bis_ < len(punkte) and abstand_m(punkte[bis_].lat, punkte[bis_].lon, halt.lat, halt.lon) < r_ab:
        bis_ += 1
    return punkte[von].t, (punkte[bis_].t if bis_ < len(punkte) else None)


# ── Route ──────────────────────────────────────────────────────────────────

_M_JE_GRAD = 111_320.0


@dataclass(frozen=True)
class Strecke:
    """Die geplante Route in einer ebenen Näherung (Meter), zum Messen entlang.

    Ein Maßstab für die ganze Route: Auf 1 500 km Nord-Süd sind das ein paar
    Prozent Fehler — für einen absichtlich ungenauen Parkplatz egal."""

    linie: LineString
    kos: float

    def meter(self, lat: float, lon: float) -> Point:
        return Point(lon * _M_JE_GRAD * self.kos, lat * _M_JE_GRAD)

    def entlang(self, lat: float, lon: float) -> float:
        return self.linie.project(self.meter(lat, lon))

    def bei(self, m: float) -> tuple[float, float]:
        p = self.linie.interpolate(max(0.0, min(m, self.linie.length)))
        return p.y / _M_JE_GRAD, p.x / (_M_JE_GRAD * self.kos)

    def weiteste(self, lat: float, lon: float) -> float:
        """Luftlinie bis zum entferntesten Punkt der Route, in Metern."""
        return self.linie.hausdorff_distance(self.meter(lat, lon))


def strecke(koordinaten: list[tuple[float, float]]) -> Strecke | None:
    """Aus [lon, lat]-Paaren; ``None`` ohne brauchbare Route."""
    if len(koordinaten) < 2:
        return None
    lats = [lat for _, lat in koordinaten]
    kos = max(math.cos(math.radians((min(lats) + max(lats)) / 2)), 0.2)
    linie = LineString([(lon * _M_JE_GRAD * kos, lat * _M_JE_GRAD) for lon, lat in koordinaten])
    return Strecke(linie, kos) if linie.length > 0 else None


def parkplatz(
    halt_lat: float, halt_lon: float, route: Strecke | None, u_weit: float, u_richtung: float
) -> tuple[float, float, float]:
    """Wo der haltende Konvoi erscheint, und wie weit das entlang der Route
    vom Halt weg ist (Meter, vorwärts positiv).

    Ohne Route die Mitte der Rasterzelle. Läge der Platz hinter dem Anfang
    oder dem Ende der Route, geht es in die andere Richtung."""
    if route is None:
        lat, lon = vergroebern(halt_lat, halt_lon)
        return lat, lon, 0.0
    s_halt = route.entlang(halt_lat, halt_lon)
    weit = PARKEN_MIN_M + u_weit * (PARKEN_MAX_M - PARKEN_MIN_M)
    versatz = weit if u_richtung < 0.5 else -weit
    if not 0 <= s_halt + versatz <= route.linie.length:
        versatz = -versatz
    s = max(0.0, min(s_halt + versatz, route.linie.length))
    lat, lon = route.bei(s)
    return round(lat, 4), round(lon, 4), s - s_halt


def _parkplatz_von(
    hg: "Haltung", route: Strecke | None, schluessel: bytes
) -> tuple[float, float, float]:
    u_weit, u_richtung, _, _ = _zufall(schluessel, hg.gemeinsam.ab)
    return parkplatz(hg.gemeinsam.lat, hg.gemeinsam.lon, route, u_weit, u_richtung)


def vergroebern(lat: float, lon: float) -> tuple[float, float]:
    """Auf die Mitte einer Rasterzelle legen.

    Fest gerastert statt verrauscht: Ein Zufallsversatz ließe sich über viele
    Abrufe herausmitteln, eine feste Zelle nicht."""
    zlat = (math.floor(lat / RASTER_GRAD) + 0.5) * RASTER_GRAD
    schritt_lon = RASTER_GRAD / max(math.cos(math.radians(zlat)), 0.2)
    zlon = (math.floor(lon / schritt_lon) + 0.5) * schritt_lon
    return round(zlat, 4), round(zlon, 4)


def linie_ende(
    punkte: list[Punkt],
    halt: tuple[float, float] | None,
    meiden: list[tuple[float, float]] = (),
    route: Strecke | None = None,
    route_bis: float | None = None,
) -> int:
    """Wie viele der Punkte die Linie trägt.

    Hält der Konvoi, endet sie ``LINIE_ABSTAND_ZUM_HALT_M`` vor dem Halt und
    vor jedem Punkt aus ``meiden`` (dem Parkplatz) — und, mit Route, vor der
    Stelle ``route_bis`` entlang der Route, damit sie nicht über einen
    Parkplatz hinter dem Halt hinausreicht."""
    if halt is None or not punkte:
        return len(punkte)
    sperren = [halt, *meiden]
    ende = len(punkte)
    while ende and (
        any(
            abstand_m(punkte[ende - 1].lat, punkte[ende - 1].lon, *q) < LINIE_ABSTAND_ZUM_HALT_M
            for q in sperren
        )
        or (
            route is not None
            and route_bis is not None
            and route.entlang(punkte[ende - 1].lat, punkte[ende - 1].lon)
            > route_bis - LINIE_ABSTAND_ZUM_HALT_M
        )
    ):
        ende -= 1
    return ende


def linie(
    punkte: list[Punkt],
    halt: tuple[float, float] | None,
    meiden: list[tuple[float, float]] = (),
    route: Strecke | None = None,
    route_bis: float | None = None,
) -> list[list[float]]:
    """Gefahrene Strecke als [lon, lat]-Liste, vereinfacht, gekürzt nach
    ``linie_ende``."""
    return linie_mit_loechern(punkte[: linie_ende(punkte, halt, meiden, route, route_bis)])[0]


def linie_mit_loechern(punkte: list[Punkt]) -> tuple[list[list[float]], list[int]]:
    """Die vereinfachte Linie, und nach welchen ihrer Punkte Positionen fehlen.

    Stückweise vereinfacht, damit beide Ränder eines Lochs stehen bleiben."""
    if len(punkte) < 2:
        return [], []
    stuecke = [[punkte[0]]]
    for a, b in zip(punkte, punkte[1:]):
        if abstand_m(a.lat, a.lon, b.lat, b.lon) > LOCH_AB_M:
            stuecke.append([])
        stuecke[-1].append(b)
    raus: list[list[float]] = []
    nach: list[int] = []
    for stueck in stuecke:
        if raus:
            nach.append(len(raus) - 1)
        koordinaten = [(p.lon, p.lat) for p in stueck]
        if len(koordinaten) > 1:
            koordinaten = LineString(koordinaten).simplify(LINIE_TOLERANZ_GRAD).coords
        raus += [[round(x, 5), round(y, 5)] for x, y in koordinaten]
    return raus, nach


def _ohne_abstecher(punkte: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Umwege abschneiden, die fast an dieselbe Stelle zurückführen.

    ``punkte`` in Metern, im Abstand ``LUECKE_SCHRITT_M`` entlang der Route.
    Wo der Weg mindestens dreimal so lang ist wie die Luftlinie, geht es
    geradeaus weiter — auch durch Serpentinen, das ist der Preis."""
    raus = [punkte[0]]
    i = 0
    while i < len(punkte) - 1:
        weiter = i + 1
        for j in range(min(len(punkte) - 1, i + int(LUECKE_ABSTECHER_M / LUECKE_SCHRITT_M)), i + 1, -1):
            if math.dist(punkte[i], punkte[j]) * 3 <= (j - i) * LUECKE_SCHRITT_M:
                weiter = j
                break
        raus.append(punkte[weiter])
        i = weiter
    return raus


def luecke(
    linie_letzter: list[float], platz: tuple[float, float], route: Strecke | None
) -> list[list[float]]:
    """Die geplante Route vom Ende der Linie bis zum Parkplatz, [lon, lat].

    Damit die Strecke während der Pause nicht abgeschnitten aussieht. Gerechnet
    nur aus dem, was ohnehin öffentlich ist (Linienende ``[lon, lat]``,
    Parkplatz ``(lat, lon)``), und der Route: Der Halt geht hier absichtlich
    nicht ein — auch ob das Stück fehlt, sagt nichts über ihn.

    Geplante Halte sind Wegpunkte, die Route fährt dort ab und zurück. Dieser
    Zacken zeigte den Autohof; ``_ohne_abstecher`` und die grobe Vereinfachung
    nehmen ihn heraus. Führt die Route einen Umweg durch einen Ort, statt
    umzukehren, bleibt der sichtbar."""
    return _routenstueck(linie_letzter, [platz[1], platz[0]], route, LUECKE_MAX_M)


def zum_stern(
    linie_letzter: list[float], stern: tuple[float, float], route: Strecke | None
) -> list[list[float]]:
    """Vom Ende der Linie zum genau gezeigten Ziel, [lon, lat].

    Wie ``luecke`` nur aus Öffentlichem. Das letzte Stück ist eine Gerade und
    nicht die Route: Die endet oft am Lager, nicht am Zielpunkt. Fehlen davor
    mehr Positionen (Funkloch), führt die Route bis an den Umkreis; passt sie
    nicht, bleibt es leer."""
    lon, lat = linie_letzter
    ziel = [stern[1], stern[0]]
    if abstand_m(lat, lon, *stern) <= LINIE_ABSTAND_ZUM_HALT_M:
        return [linie_letzter, ziel]
    if route is None:
        return []
    m = route.entlang(lat, lon)
    ende = min(route.linie.length, m + LUECKE_MAX_M)
    rand = None
    while m < ende and abstand_m(*route.bei(m), *stern) > LINIE_ABSTAND_ZUM_STERN_M:
        rand = route.bei(m)
        m += LUECKE_SCHRITT_M
    if rand is None or m >= ende:
        return []
    stueck = _routenstueck(
        linie_letzter, [round(rand[1], 4), round(rand[0], 4)], route, LUECKE_MAX_M
    )
    return [*stueck, ziel] if stueck else []


def _spur(
    a: Punkt, b: Punkt, verlaeufe: list[list[Punkt]], stich: datetime, jetzt: datetime
) -> Strecke | None:
    """Der Weg, den ein anderes Fahrzeug zwischen ``a`` und ``b`` nahm.

    Nur die Straße, keine Zeiten — anders als bei ``auffuellen`` darf der
    Abstand sich also geändert haben. Vor allem darf es noch unterwegs sein:
    Kommt die Spitze aus dem Funkloch zurück, hat dahinter noch keiner diese
    Stelle erreicht, und die Linie wäre so lange eine Gerade. Dann reicht der
    Weg bis zu ihm. ``verlaeufe`` gehen bis ``jetzt``; was nach ``stich`` liegt,
    sagt nur, ob es einen Halt anfährt. Dann zeigte das Ende des Stücks ihn."""
    luftlinie = abstand_m(a.lat, a.lon, b.lat, b.lon)
    wahl = None
    for verlauf in verlaeufe:
        fenster = [p for p in verlauf if p.t >= a.t - SPUR_FENSTER]
        punkte = [p for p in fenster if p.t <= min(stich, b.t + SPUR_FENSTER)]
        weg = strecke([(p.lon, p.lat) for p in punkte])
        if weg is None or weg.linie.distance(weg.meter(a.lat, a.lon)) > LUECKE_NAEHE_M:
            continue
        if weg.linie.distance(weg.meter(b.lat, b.lon)) > LUECKE_NAEHE_M:
            letzter = punkte[-1]
            rest = abstand_m(letzter.lat, letzter.lon, b.lat, b.lon)
            if rest > min(SPUR_REST_M, luftlinie * 2 / 3) or any(
                fenster[h.ende].t >= letzter.t
                and abstand_m(h.lat, h.lon, letzter.lat, letzter.lon) <= SCHUTZ_MAX_M
                for h in halte(fenster, jetzt)
            ):
                continue
            punkte = [*punkte, b]
            weg = strecke([(p.lon, p.lat) for p in punkte])
        # Nur was in diesem Loch fehlt, nicht was davor oder danach fehlte.
        von, bis_ = weg.entlang(a.lat, a.lon), weg.entlang(b.lat, b.lon)
        fehlt = _fehlt([a, *(p for p in punkte if von < weg.entlang(p.lat, p.lon) < bis_), b])
        if fehlt < luftlinie and (wahl is None or fehlt < wahl[0]):
            wahl = fehlt, weg
            if not fehlt:
                break
    return wahl[1] if wahl else None


def loecher(
    trail: list[list[float]],
    nach: list[int],
    route: Strecke | None,
    spuren: list[Strecke | None] = (),
) -> list[dict]:
    """Zu jedem Funkloch das Stück Straße, statt einer Geraden.

    ``after`` ist der Punkt der Linie davor. Zuerst der Weg eines anderen
    Fahrzeugs (``spuren``, je Loch einer), sonst die geplante Route; beide
    geglättet und ohne Abstecher wie bei ``luecke``. Ein Loch fehlt, wo nichts
    passt oder es ohnehin gerade verläuft; dann bleibt die Linie, wie sie ist."""
    raus = []
    for n, i in enumerate(nach):
        a, b = trail[i], trail[i + 1]
        hoechstens = LOCH_UMWEG * abstand_m(a[1], a[0], b[1], b[0])
        stueck = _routenstueck(a, b, spuren[n] if spuren else None, hoechstens)
        if not stueck:
            stueck = _routenstueck(a, b, route, hoechstens)
        if len(stueck) > 2:
            raus.append({"after": i, "route": stueck})
    return raus


def _routenstueck(
    a: list[float], b: list[float], route: Strecke | None, hoechstens_m: float
) -> list[list[float]]:
    """Die Route von ``a`` nach ``b`` ([lon, lat]), geglättet und ohne
    Abstecher; leer, wenn einer nicht an ihr liegt oder sie rückwärts liefe."""
    if route is None:
        return []
    (lon, lat), (bis_lon, bis_lat) = a, b
    von, bis_ = route.entlang(lat, lon), route.entlang(bis_lat, bis_lon)
    if not 0 < bis_ - von <= hoechstens_m:
        return []
    if any(route.linie.distance(route.meter(y, x)) > LUECKE_NAEHE_M for x, y in (a, b)):
        return []
    schritte = int((bis_ - von) / LUECKE_SCHRITT_M)
    meter = [
        route.linie.interpolate(von + i * LUECKE_SCHRITT_M).coords[0] for i in range(schritte + 1)
    ]
    ende = route.meter(bis_lat, bis_lon).coords[0]
    glatt = LineString([*_ohne_abstecher(meter), ende]).simplify(LUECKE_TOLERANZ_M)
    mitte = [
        [round(x / (_M_JE_GRAD * route.kos), 4), round(y / _M_JE_GRAD, 4)]
        for x, y in list(glatt.coords)[1:-1]
    ]
    return [[lon, lat], *mitte, [bis_lon, bis_lat]]


def strecke_km(punkte: list[Punkt]) -> float:
    gesamt = sum(
        abstand_m(a.lat, a.lon, b.lat, b.lon) for a, b in zip(punkte, punkte[1:])
    )
    return round(gesamt / 1000, 1)


@dataclass(frozen=True)
class Haltung:
    """Ein Halt des Vertreters mit dem, was für den ganzen Konvoi gilt."""

    halt: Halt
    gemeinsam: Stand
    von: datetime
    bis: datetime | None  # ``None``: Schutzbereich noch nicht verlassen


def haltungen(
    punkte: list[Punkt],
    staende: list[Stand],
    datenende: datetime,
    schluessel: bytes,
    ergaenzt: set[Punkt] = frozenset(),
) -> list[Haltung]:
    raus = []
    for h in halte(punkte, datenende):
        eigener = _stand(punkte, h, datenende)
        if punkte[h.anfang] in ergaenzt:
            # Seine Zeit ist umgerechnet (``auffuellen``) und hinge am Fahrzeug,
            # das gerade vertritt. Es gilt der echte Stand an diesem Ort.
            eigener = min(
                (s for s in staende
                 if abstand_m(s.lat, s.lon, h.lat, h.lon) <= STEHEN_RADIUS_M
                 and abs(s.ab - eigener.ab) <= ANSCHLUSS_ABSTAND),
                key=lambda s: abs(s.ab - eigener.ab), default=eigener,
            )
        g = gemeinsamer_stand(eigener, staende)
        raus.append(Haltung(h, g, *schutzbereich(punkte, h, g.ab, schluessel)))
    return raus


@dataclass(frozen=True)
class Lage:
    """Was zur Stichzeit über einen Konvoi entschieden ist.

    ``konvoi`` macht daraus die Antwort, die Beiträge richten sich danach —
    beides aus derselben Rechnung, damit ein Foto nie mehr zeigt als die
    Karte daneben."""

    punkte: list[Punkt]  # des Vertreters, bis zur Stichzeit, Löcher aufgefüllt
    alle: list[Punkt]  # des Vertreters, bis jetzt (Indizes von ``halt``)
    angekommen: bool
    halt: Halt | None = None
    lat: float = 0.0  # Parkplatz, nur mit ``halt``
    lon: float = 0.0
    versatz: float = 0.0
    linie_bis: int = 0  # so viele aus ``punkte`` trägt die Linie
    haltungen: list[Haltung] = field(default_factory=list)  # alle, bis jetzt
    stern: tuple[float, float] | None = None  # genau gezeigtes Ziel (``Rahmen``)
    weg_ab: float | None = None  # nur bei einer Rundfahrt (``_weg_ab``)
    am_stern: bool = False  # hält am genau gezeigten Ziel, die Linie führt hin


def _weg_ab(
    ziel: tuple[float, float] | None,
    route: Strecke | None,
    start: tuple[float, float] | None,
) -> float | None:
    """Wie weit vom Ziel ein Konvoi gewesen sein muss, um dort anzukommen.

    ``None``: Das Ziel liegt nicht am Start, jede Stelle dort zählt. Bei einer
    Rundfahrt ist es der halbe Weg bis zum fernsten Punkt der Route — die
    Anfahrt zum Hof ist noch keine Rückkehr. Ohne Route sagt der geplante
    Startpunkt, ob es eine ist; dann zählt schon, wer den Umkreis verließ."""
    anfang = route.bei(0.0) if route is not None else start
    if ziel is None or anfang is None or abstand_m(*anfang, *ziel) > ANKUNFT_RADIUS_M:
        return None
    return max(ANKUNFT_RADIUS_M, route.weiteste(*ziel) / 2) if route is not None else ANKUNFT_RADIUS_M


def _am_ziel(
    lat: float,
    lon: float,
    bisher: list[Punkt],
    ziel: tuple[float, float] | None,
    weg_ab: float | None,
) -> bool:
    """Ob der Konvoi an dieser Stelle angekommen ist.

    Bei einer Rundfahrt (``weg_ab``) liegt das Ziel am Start: Dort zählt es erst,
    wenn er laut ``bisher`` schon weg war — sonst hieße es bei der Abfahrt
    „angekommen". Zwei Punkte hintereinander, einer allein ist ein Ausreißer."""
    if ziel is None or abstand_m(lat, lon, *ziel) > ANKUNFT_RADIUS_M:
        return False
    if weg_ab is None:
        return True
    fern = [abstand_m(p.lat, p.lon, *ziel) > weg_ab for p in bisher]
    return any(x and y for x, y in zip(fern, fern[1:]))


def lage(
    kandidaten: list[Kandidat],
    stich: datetime,
    ziel: tuple[float, float] | None,
    *,
    jetzt: datetime | None = None,
    route: Strecke | None = None,
    schluessel: bytes = b"",
    fuer: Kandidat | None = None,
    stern: tuple[float, float] | None = None,
    start: tuple[float, float] | None = None,
) -> Lage | None:
    """Die Entscheidungen hinter ``konvoi``; ``None`` ohne jede Position.

    ``fuer`` ist einer der ``kandidaten`` und vertritt den Konvoi statt des
    zuletzt sendenden (Bilanz); die Halte kommen weiter von allen.

    ``stern`` ist das genau gezeigte Ziel: Wer dort angekommen ist und steht,
    erscheint an ihm statt in der Mitte der Rasterzelle. Verraten wird damit
    nichts — der Punkt ist öffentlich, der echte Halt geht weiter nicht hinaus.

    ``start`` ist der geplante Startpunkt; gebraucht wird er nur ohne ``route``."""
    jetzt = jetzt or stich
    gekuerzt = [Kandidat(k.spitze, k.reihenfolge, bis(k.punkte, stich)) for k in kandidaten]
    v = vertreter(gekuerzt, route) if fuer is None else gekuerzt[kandidaten.index(fuer)]
    if v is None or not v.punkte:
        return None
    eigene = set(v.punkte)
    punkte = auffuellen(v.punkte, [k.punkte for k in gekuerzt if k is not v and k.punkte])
    ergaenzt = set(punkte) - eigene
    alle = punkte + [p for p in bis(kandidaten[gekuerzt.index(v)].punkte, jetzt) if p.t > stich]
    letzter = punkte[-1]
    weg_ab = _weg_ab(ziel, route, start)
    angekommen = _am_ziel(letzter.lat, letzter.lon, punkte, ziel, weg_ab)

    staende = [
        _stand(p, h, jetzt)
        for p in (bis(k.punkte, jetzt) for k in kandidaten)
        for h in halte(p, jetzt)
    ]
    alle_h = haltungen(alle, staende, jetzt, schluessel, ergaenzt)
    hg = next((x for x in alle_h if x.von <= stich and (x.bis is None or stich < x.bis)), None)
    # Was der Verlauf bis zur Stichzeit allein sagt, gilt weiter — auch wenn
    # die Punkte danach (noch) keinen Halt ergeben.
    if hg is None and steht(punkte, stich):
        alle = punkte
        alle_h = haltungen(alle, staende, jetzt, schluessel, ergaenzt)
        # Der letzte Halt, nicht der letzte Punkt: Beim Rangieren kommt alle
        # paar Minuten einer dazu, und der Parkplatz spränge mit.
        if alle_h and alle_h[-1].halt.ende == len(alle) - 1:
            hg = alle_h[-1]
        else:
            h = Halt(len(punkte) - 1, len(punkte) - 1, letzter.lat, letzter.lon)
            hg = Haltung(h, _stand(alle, h, jetzt), letzter.t, None)

    if hg is None:
        return Lage(
            punkte, alle, angekommen, linie_bis=len(punkte), haltungen=alle_h, stern=stern, weg_ab=weg_ab
        )

    aktuell = hg.halt
    s_halt = route.entlang(aktuell.lat, aktuell.lon) if route else None
    if angekommen:
        # Am Ziel kein Versatz die Route zurück: Die Lagerhalle steht nicht
        # auf der Seite, ein Parkplatz 20 km davor wäre aber falsch.
        lat, lon = stern or vergroebern(hg.gemeinsam.lat, hg.gemeinsam.lon)
        versatz = 0.0
    else:
        lat, lon, versatz = _parkplatz_von(hg, route, schluessel)
        if route is not None:
            # Ab dem eigenen Halt gemessen, nicht ab dem gemeinsamen Stand.
            versatz += route.entlang(hg.gemeinsam.lat, hg.gemeinsam.lon) - s_halt
    # Nur bis zum Halt: Nach der Abfahrt zeigte die Linie sonst die genaue
    # Spitze, während der Konvoi noch als haltend gilt.
    ende = linie_ende(
        punkte[: aktuell.anfang + 1],
        (aktuell.lat, aktuell.lon),
        [(lat, lon)],
        route,
        None if s_halt is None else s_halt + min(versatz, 0.0),
    )
    # Der Halt selbst muss am Ziel liegen: Gilt noch der Schutzbereich einer
    # Rast kurz davor, bleibt die Linie vor ihr stehen.
    am_stern = stern is not None and angekommen and _am_ziel(
        aktuell.lat, aktuell.lon, alle[: aktuell.anfang + 1], ziel, weg_ab
    )
    if am_stern:
        ende = min(len(punkte), aktuell.anfang + 1)
        while ende and (
            abstand_m(punkte[ende - 1].lat, punkte[ende - 1].lon, *stern) <= LINIE_ABSTAND_ZUM_STERN_M
        ):
            ende -= 1
    return Lage(
        punkte, alle, angekommen, aktuell, lat, lon, versatz, ende, alle_h, stern, weg_ab, am_stern
    )


def konvoi(
    kandidaten: list[Kandidat],
    stich: datetime,
    ziel: tuple[float, float] | None,
    *,
    jetzt: datetime | None = None,
    route: Strecke | None = None,
    schluessel: bytes = b"",
    lg: Lage | None = None,
) -> dict:
    """Öffentlicher Stand eines Konvois (ohne Namen, die setzt der Aufrufer).

    Die Kandidaten dürfen Punkte bis ``jetzt`` tragen. Was danach kam, sagt
    nur, ob der Konvoi zur Stichzeit schon auf einen Halt zufährt; hinaus geht
    davon allein der Parkplatz dieses Halts, nie eine Position in Fahrt."""
    lg = lg or lage(kandidaten, stich, ziel, jetzt=jetzt, route=route, schluessel=schluessel)
    if lg is None:
        return {"status": "vor_abfahrt", "position": None, "trail": [], "holes": [], "gap": [], "driven_km": 0.0}
    letzter = lg.punkte[-1]
    gezeigt = lg.punkte[: lg.linie_bis]
    trail, nach = linie_mit_loechern(gezeigt)
    ende = jetzt or stich
    verlaeufe = [bis(k.punkte, ende) for k in kandidaten] if nach else []
    # Dieselben Löcher in derselben Reihenfolge wie ``nach``.
    spuren = [
        _spur(p, q, verlaeufe, stich, ende)
        for p, q in zip(gezeigt, gezeigt[1:])
        if abstand_m(p.lat, p.lon, q.lat, q.lon) > LOCH_AB_M
    ] if nach else []
    if lg.halt is None:
        return {
            "status": "angekommen" if lg.angekommen else "unterwegs",
            "position": {
                "lat": round(letzter.lat, 5),
                "lon": round(letzter.lon, 5),
                "coarse": False,
                "at": letzter.t,
            },
            "trail": trail,
            "holes": loecher(trail, nach, route, spuren),
            "gap": [],
            "driven_km": strecke_km(lg.punkte),
        }
    # Am Ziel nur zum genau gezeigten Punkt: Sonst führte das Stück zur Lagerhalle.
    if not trail:
        gap = []
    elif lg.am_stern:
        gap = zum_stern(trail[-1], lg.stern, route)
    else:
        gap = [] if lg.angekommen else luecke(trail[-1], (lg.lat, lg.lon), route)
    gefahren = strecke_km(lg.alle[: lg.halt.anfang + 1]) + lg.versatz / 1000
    return {
        "status": "angekommen" if lg.angekommen else "pause",
        "position": {"lat": lg.lat, "lon": lg.lon, "coarse": True, "at": letzter.t},
        "trail": trail,
        "holes": loecher(trail, nach, route, spuren),
        "gap": gap,
        # Ganze Kilometer, passend zum Parkplatz — der genaue Stand verriete
        # mit der Gesamtlänge der Route die Stelle des Halts.
        "driven_km": float(max(round(gefahren), 0)),
    }


def auf_der_faehre(
    stand: dict,
    kandidaten: list[Kandidat],
    ueberfahrten: list[ueberfahrt_svc.Ueberfahrt],
    stich: datetime,
    route: Strecke | None,
) -> dict:
    """Der Stand eines Konvois, der zur Stichzeit an Bord war.

    Am Hafen verstummt gilt er als haltend und stünde stundenlang auf einem
    Parkplatz davor. Stattdessen steht er dort, wo Fähre oder Autozug nach
    Fahrplan war (``services/ueberfahrt.py``) — gerechnet nur mit Punkten bis zur
    Stichzeit. ``status`` bleibt ``pause`` für einen EventTracker, der ``ferry``
    nicht kennt. Fotos vom Hafen hält ``beitrag_sichtbar`` weiter zurück."""
    if stand["status"] != "pause" or not ueberfahrten:
        return stand
    kurz = [Kandidat(k.spitze, k.reihenfolge, bis(k.punkte, stich), k.ueberfahrt) for k in kandidaten]
    v = vertreter(kurz, route)
    if v is None or not v.punkte:
        return stand
    p = v.punkte[-1]
    st = ueberfahrt_svc.stand(ueberfahrten, ueberfahrt_svc.Fix(p.t, p.lat, p.lon), v.ueberfahrt, stich)
    # Überfällig heißt, dass niemand weiß, wo er ist: dann wieder die Pause.
    if st is None or not st.geschaetzt or st.ueberfaellig:
        return stand
    ue = next(u for u in ueberfahrten if u.nr == st.nr)
    lat, lon = (round(x, 4) for x in ue.linie.bei(st.anteil))
    trail = stand["trail"]
    return {
        **stand,
        "position": {"lat": lat, "lon": lon, "coarse": True, "at": stich},
        "gap": _routenstueck(trail[-1], [lon, lat], route, math.inf) if trail else [],
        "ferry": ue.art,
    }


# ── Beiträge (Fotos von unterwegs) ─────────────────────────────────────────
#
# Plan: docs/superpowers/plans/2026-10-13-fotos-auf-der-aktionsseite.md, § 4.
# Ein Foto ist eine Position, auch ohne Koordinate: Ortsschild, Rastplatz,
# Kirchturm. Es darf deshalb nie mehr zeigen als die Karte daneben — es kommt
# an dieselbe Stelle wie der Konvoi zu seiner Zeit, und es erscheint erst,
# wenn die Linie bis dorthin reicht.

# So nah muss ein Verlaufspunkt am Zeitpunkt des Beitrags liegen, damit er
# eine Position bekommt. Weiter weg wäre geraten.
BEITRAG_NAEHE = timedelta(minutes=15)


def halt_bei(lg: Lage, t: datetime) -> Haltung | None:
    """Der Halt, in dessen Schutzbereich ``t`` fällt."""
    return next(
        (x for x in lg.haltungen if x.von <= t and (x.bis is None or t < x.bis)), None
    )


def stelle_zur_zeit(punkte: list[Punkt], t: datetime) -> tuple[float, float] | None:
    """Wo das Fahrzeug zu ``t`` war, zwischen zwei Punkten anteilig. None ohne
    Punkt in ``BEITRAG_NAEHE``. Kennt keinen Schutz für Halte."""
    davor = [p for p in punkte if p.t <= t and t - p.t <= BEITRAG_NAEHE]
    danach = [p for p in punkte if p.t > t and p.t - t <= BEITRAG_NAEHE]
    if davor and danach:
        p0, p1 = davor[-1], danach[0]
        f = (t - p0.t) / (p1.t - p0.t)
        lat, lon = p0.lat + f * (p1.lat - p0.lat), p0.lon + f * (p1.lon - p0.lon)
    elif davor or danach:
        p = davor[-1] if davor else danach[0]
        lat, lon = p.lat, p.lon
    else:
        return None
    return round(lat, 5), round(lon, 5)


def _halt_am_ziel(lg: Lage, hg: Haltung, ziel: tuple[float, float] | None) -> bool:
    h = hg.halt
    return _am_ziel(h.lat, h.lon, lg.alle[: h.anfang + 1], ziel, lg.weg_ab)


def beitrag_am_ziel(lg: Lage, t: datetime, ziel: tuple[float, float] | None) -> bool:
    """Ob ein Beitrag vom Zeitpunkt ``t`` am Ziel entstand (für die Bilanz)."""
    hg = halt_bei(lg, t)
    return hg is not None and _halt_am_ziel(lg, hg, ziel)


def beitrag_position(
    kandidaten: list[Kandidat],
    t: datetime,
    stich: datetime,
    ziel: tuple[float, float] | None,
    *,
    jetzt: datetime,
    route: Strecke | None = None,
    schluessel: bytes = b"",
    lg: "Lage | None" = None,
) -> dict | None:
    """Wo ein Beitrag vom Zeitpunkt ``t`` auf der Karte liegt.

    Aus dem Verlauf, nie aus dem Foto: EXIF ist frei setzbar. Fällt ``t`` in
    den Schutzbereich eines Halts, liegt er auf dessen Parkplatz — derselben
    Stelle, an der der Konvoi in dieser Zeit zu sehen war. Sonst dazwischen,
    wo der Konvoi zu ``t`` war. Ohne Verlaufspunkt in ``BEITRAG_NAEHE``
    keine Position: im Zweifel nicht auf die Karte.

    ``lg`` ist die schon berechnete ``lage()`` — für viele Beiträge eines
    Konvois muss sie nicht jedes Mal neu entstehen."""
    lg = lg or lage(kandidaten, stich, ziel, jetzt=jetzt, route=route, schluessel=schluessel)
    if lg is None:
        return None
    alle = lg.alle
    im_halt = halt_bei(lg, t)
    if im_halt is not None:
        if _halt_am_ziel(lg, im_halt, ziel):
            lat, lon = lg.stern or vergroebern(im_halt.gemeinsam.lat, im_halt.gemeinsam.lon)
        else:
            lat, lon, _ = _parkplatz_von(im_halt, route, schluessel)
        return {"lat": lat, "lon": lon, "coarse": True}

    wo = stelle_zur_zeit(alle, t)
    return wo and {"lat": wo[0], "lon": wo[1], "coarse": False}


def beitrag_sichtbar(
    kandidaten: list[Kandidat],
    t: datetime,
    stich: datetime,
    ziel: tuple[float, float] | None,
    *,
    jetzt: datetime,
    route: Strecke | None = None,
    schluessel: bytes = b"",
    ab: datetime | None = None,
    lg: "Lage | None" = None,
) -> bool:
    """Ob ein freigegebener Beitrag vom Zeitpunkt ``t`` hinausgeht.

    1. Nicht vor der Stichzeit — dieselbe Verzögerung wie die Positionen.
    2. Nicht vor ``ab``, dem späteren Termin der Presse (nie früher).
    3. Nicht, solange der Konvoi noch im Schutzbereich des Halts ist, an dem
       das Foto entstand: Das Foto vom Autohof erscheint erst, wenn er auf
       der Seite wieder fährt. Ausnahme ist das Ziel, wenn er angekommen ist —
       die Übergabe ist das Foto, auf das alle warten, und der Ort steht
       vergröbert ohnehin da.
    4. Hält er gerade irgendwo, nur was die Linie schon zeigt. Sonst stünde
       ein Foto hinter dem Ende der Linie und verriete, wie weit er ist.
    """
    if t > stich or (ab is not None and jetzt < ab):
        return False
    lg = lg or lage(kandidaten, stich, ziel, jetzt=jetzt, route=route, schluessel=schluessel)
    if lg is None:
        return False
    im_halt = halt_bei(lg, t)
    if im_halt is not None and (im_halt.bis is None or stich < im_halt.bis):
        return lg.angekommen and lg.halt == im_halt.halt
    if lg.halt is None:
        return True
    if lg.linie_bis == 0:
        return False
    return t <= lg.punkte[lg.linie_bis - 1].t


# ── Zusammensetzen ────────────────────────────────────────────────────────


def ist_aktiv(tracker: PublicTracker, jetzt: datetime) -> bool:
    return tracker.enabled and (tracker.valid_until is None or tracker.valid_until > jetzt)


async def verlauf_ab(
    db: AsyncSession, convoy_id: uuid.UUID, stich: datetime,
    fenster: timedelta | None = VERLAUF_FENSTER,
) -> datetime | None:
    """Ab wann der Verlauf zählt; None in Planung, dann zählt keiner. Ohne
    ``fenster`` die ganze Fahrt (Bilanz)."""
    status, aktiv_seit = (
        await db.execute(select(Convoy.status, Convoy.aktiv_seit).where(Convoy.id == convoy_id))
    ).one()
    if status == "planning":
        return None
    if fenster is None:
        return aktiv_seit or datetime.min.replace(tzinfo=timezone.utc)
    fruehestens = stich - fenster
    return fruehestens if aktiv_seit is None else max(fruehestens, aktiv_seit)


async def verlauf_des_vertreters(
    db: AsyncSession, convoy_id: uuid.UUID, jetzt: datetime
) -> list[tuple[datetime, float, float]]:
    """Zeit, Breite und Länge des Fahrzeugs, das ``vertreter`` aus
    ``_kandidaten`` wählte — ohne die Verläufe der übrigen zu laden (zwei Wochen
    und dreißig Fahrzeuge sind Hunderttausende Zeilen). Rohe Zeilen, damit der
    Aufrufer ``Punkt`` abseits der Event-Loop bauen kann."""
    ab = await verlauf_ab(db, convoy_id, jetzt)
    if ab is None:
        return []

    def im_fenster(tabelle, fahrzeug):
        return (
            tabelle.convoy_id == convoy_id,
            tabelle.vehicle_id == fahrzeug,
            tabelle.recorded_at.between(ab, jetzt),
        )

    verlauf = aliased(VehiclePositionTrail)

    letzter = (
        select(func.max(verlauf.recorded_at))
        .where(*im_fenster(verlauf, ConvoyVehicle.vehicle_id))
        .correlate(ConvoyVehicle)
        .scalar_subquery()
    )
    # ``vertreter`` sieht meist nur auf den letzten Punkt (sonst siehe unten).
    fahrzeuge = [
        (z.vehicle_id, Kandidat(
            spitze=z.sonderfunktion == "spitzenführer", reihenfolge=z.position,
            punkte=[Punkt(z.recorded_at, z.lat, z.lon)] if z.recorded_at else [],
        ))
        for z in await db.execute(
            select(
                ConvoyVehicle.vehicle_id, ConvoyVehicle.sonderfunktion, ConvoyVehicle.position,
                VehiclePositionTrail.recorded_at, VehiclePositionTrail.lat, VehiclePositionTrail.lon,
            )
            .outerjoin(VehiclePositionTrail, and_(
                VehiclePositionTrail.convoy_id == convoy_id,
                VehiclePositionTrail.vehicle_id == ConvoyVehicle.vehicle_id,
                VehiclePositionTrail.recorded_at == letzter,
            ))
            .where(ConvoyVehicle.convoy_id == convoy_id)
        )
    ]
    geometrie = (
        await db.execute(select(Route.geometry).where(Route.convoy_id == convoy_id))
    ).scalar_one_or_none()
    route = _strecke(geometrie)

    async def ganz(fahrzeug: uuid.UUID) -> list[tuple[datetime, float, float]]:
        return [
            tuple(z)
            for z in await db.execute(
                select(
                    VehiclePositionTrail.recorded_at, VehiclePositionTrail.lat,
                    VehiclePositionTrail.lon,
                )
                .where(*im_fenster(VehiclePositionTrail, fahrzeug))
                .order_by(VehiclePositionTrail.recorded_at)
            )
        ]

    # Wo ein Fahrzeug abseits der Route sie verließ (``_nicht_abgebogen``), sagt
    # erst sein Verlauf. Gebraucht nur, wenn eines weit genug weg ist.
    abseits = {
        vid: route.linie.distance(route.meter(k.punkte[-1].lat, k.punkte[-1].lon))
        for vid, k in fahrzeuge if k.punkte
    } if route is not None else {}
    if any(d > ABGEHAENGT_M for d in abseits.values()):
        rohe = {vid: await ganz(vid) for vid, d in abseits.items() if d > LUECKE_NAEHE_M}
    else:
        rohe = {}

    def waehlen() -> Kandidat | None:
        for vid, k in fahrzeuge:
            if vid in rohe:
                k.punkte = [Punkt(*z) for z in rohe[vid]]
        return vertreter([k for _, k in fahrzeuge], route)

    v = await asyncio.to_thread(waehlen)
    if v is None:
        return []
    fahrzeug = next(vid for vid, k in fahrzeuge if k is v)
    return rohe[fahrzeug] if fahrzeug in rohe else await ganz(fahrzeug)


async def _kandidaten(
    db: AsyncSession, convoy_id: uuid.UUID, stich: datetime, jetzt: datetime
) -> list[Kandidat]:
    fahrzeuge = (
        await db.execute(select(ConvoyVehicle).where(ConvoyVehicle.convoy_id == convoy_id))
    ).scalars().all()
    fruehestens = await verlauf_ab(db, convoy_id, stich)
    # In Planung ohne Punkte, aber mit den Fahrzeugen: Ihre Zahl ist öffentlich.
    zeilen = [] if fruehestens is None else (
        await db.execute(
            select(VehiclePositionTrail)
            .where(
                VehiclePositionTrail.convoy_id == convoy_id,
                # Bis jetzt, nicht bis zur Stichzeit: Was danach kam, sagt
                # ``konvoi``, ob ein Halt bevorsteht.
                VehiclePositionTrail.recorded_at <= jetzt,
                VehiclePositionTrail.recorded_at >= fruehestens,
            )
            .order_by(VehiclePositionTrail.recorded_at)
        )
    ).scalars().all()
    je_fahrzeug: dict[uuid.UUID, list[Punkt]] = {}
    for z in zeilen:
        je_fahrzeug.setdefault(z.vehicle_id, []).append(Punkt(z.recorded_at, z.lat, z.lon))
    return [
        Kandidat(
            spitze=cv.sonderfunktion == "spitzenführer",
            reihenfolge=cv.position,
            punkte=bis(je_fahrzeug.get(cv.vehicle_id, []), jetzt),
            ueberfahrt=cv.ueberfahrt,
        )
        for cv in fahrzeuge
    ]


async def _ziel(db: AsyncSession, convoy_id: uuid.UUID) -> tuple[float, float] | None:
    """Das Ziel aus der Planung, ohne es der letzte Wegpunkt."""
    geplant = geo_svc.wkb_to_point(
        (
            await db.execute(select(Convoy.end_point).where(Convoy.id == convoy_id))
        ).scalar_one_or_none()
    )
    if geplant is not None:
        return geplant["lat"], geplant["lon"]
    letzter = (
        await db.execute(
            select(Waypoint)
            .where(Waypoint.convoy_id == convoy_id)
            .order_by(Waypoint.order_index.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if letzter is None:
        return None
    c = geo_svc.waypoint_coords(letzter)
    if c["lat"] is None:
        return None
    return c["lat"], c["lon"]


def _strecke(geometrie) -> Strecke | None:
    if geometrie is None:
        return None
    return strecke(list(to_shape(geometrie).coords))


def _schluessel(tracker_id: uuid.UUID, convoy_id: uuid.UUID) -> bytes:
    """Geheim je Seite und Konvoi: Wer den Versatz eines Halts kennt, kennt
    damit weder den nächsten noch den einer anderen Seite."""
    return hmac.new(
        settings.jwt_secret.encode(),
        f"aktionsseite-parken:{tracker_id}:{convoy_id}".encode(),
        hashlib.sha256,
    ).digest()


# Höchstens so viele Beiträge je Konvoi in der Antwort, neueste zuerst.
BEITRAEGE_JE_KONVOI = 100


def _bild(f) -> dict:
    return {"id": f.public_id, "width": f.width, "height": f.height}


def beitrag_oeffentlich(p: PublicTrackerPost, pos: dict | None) -> dict:
    """Ein Beitrag, wie er hinausgeht: ohne Absender, Prüfer und Telegram-Text."""
    return {
        "id": p.public_id,
        "at": p.taken_at,
        "position": {"lat": pos["lat"], "lon": pos["lon"]} if pos else None,
        "coarse": bool(pos and pos["coarse"]),
        "text": p.text_public,
        # Am Link-Beitrag ist das Bild die Vorschau des Dienstes, am
        # Video-Beitrag sein Standbild — kein Foto von unterwegs: Es geht
        # nur zusammen mit Link oder Video hinaus (§ 11.2, § 15).
        "photos": [] if (p.link_url or p.video) else [_bild(f) for f in p.photos],
        "link": {
            "url": p.link_url, "dienst": p.link_dienst,
            "vorschau": _bild(p.photos[0]) if p.photos else None,
        } if p.link_url else None,
        "video": {
            "id": p.video.public_id, "width": p.video.width, "height": p.video.height,
            "seconds": p.video.seconds, "sound": p.video.sound, "poster": _bild(p.photos[0]),
        } if p.video and p.photos else None,
    }


def zeiten_fuer_sichtbarkeit(p: PublicTrackerPost) -> tuple[datetime, ...]:
    """Alle Zeitpunkte, für die ``beitrag_sichtbar`` gelten muss.

    Am Foto-Link nennt das Telefon die Aufnahmezeit, und die kann falsch sein:
    Ein Foto vom jetzigen Halt mit der Zeit von mittags erschiene sofort. Deshalb
    muss dort auch der Eingang am Server sichtbar sein — und überall, wo die
    Presse den Ort geändert hat, denn auch das setzt eine andere Zeit."""
    if p.quelle == "foto_link" or p.ort_quelle == "presse":
        return p.taken_at, p.created_at
    return (p.taken_at,)


async def _beitraege(
    db: AsyncSession,
    tracker_id: uuid.UUID,
    convoy_id: uuid.UUID,
    kandidaten: list[Kandidat],
    stich: datetime,
    ziel: tuple[float, float] | None,
    *,
    jetzt: datetime,
    route: Strecke | None,
    schluessel: bytes,
    stern: tuple[float, float] | None,
    start: tuple[float, float] | None,
) -> list[dict]:
    """Die freigegebenen Beiträge, die nach § 4.2 hinausgehen dürfen.

    Nur ``text_public`` und die öffentlichen Kennungen — Absender, Prüfer und
    die Bildunterschrift aus Telegram bleiben drinnen."""
    posts = (await db.execute(
        select(PublicTrackerPost)
        .where(
            PublicTrackerPost.tracker_id == tracker_id,
            PublicTrackerPost.convoy_id == convoy_id,
            PublicTrackerPost.status == "freigegeben",
            PublicTrackerPost.taken_at <= stich,
        )
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .order_by(PublicTrackerPost.taken_at.desc())
    )).scalars().all()
    if not posts:
        return []
    lg = lage(
        kandidaten, stich, ziel, jetzt=jetzt, route=route, schluessel=schluessel, stern=stern, start=start
    )
    raus = []
    for p in posts:
        if not (p.photos or p.link_url or p.video) or not all(
            beitrag_sichtbar(
                kandidaten, t, stich, ziel, jetzt=jetzt, route=route,
                schluessel=schluessel, ab=p.not_before, lg=lg,
            )
            for t in zeiten_fuer_sichtbarkeit(p)
        ):
            continue
        pos = beitrag_position(
            kandidaten, p.taken_at, stich, ziel, jetzt=jetzt, route=route,
            schluessel=schluessel, lg=lg,
        )
        raus.append(beitrag_oeffentlich(p, pos))
        if len(raus) >= BEITRAEGE_JE_KONVOI:
            break
    return raus


@dataclass(frozen=True)
class Rahmen:
    """Was neben den Positionen über einen Konvoi der Seite bekannt ist."""

    ziel: tuple[float, float] | None
    strecke: Strecke | None
    distance_m: int | None
    schluessel: bytes
    # Das Ziel, wenn es genau auf der Karte steht (``ziel_genau``), für ``lage``.
    stern: tuple[float, float] | None
    start: tuple[float, float] | None  # aus der Planung


async def rahmen(db: AsyncSession, tracker: PublicTracker, tc: PublicTrackerConvoy) -> Rahmen:
    # Der eigene Zielpunkt schlägt die Planung — auch für „angekommen":
    # Wer nur bis zur Fähre plant, ist dort nicht am Ziel.
    if tc.destination_lat is not None and tc.destination_lon is not None:
        ziel = (tc.destination_lat, tc.destination_lon)
    else:
        ziel = await _ziel(db, tc.convoy_id)
    route = (
        await db.execute(
            select(Route.distance_m, Route.geometry).where(Route.convoy_id == tc.convoy_id)
        )
    ).one_or_none()
    start = geo_svc.wkb_to_point(
        (await db.execute(select(Convoy.start_point).where(Convoy.id == tc.convoy_id))).scalar_one_or_none()
    )
    return Rahmen(
        ziel, _strecke(route.geometry if route else None),
        route.distance_m if route else None, _schluessel(tracker.id, tc.convoy_id),
        ziel_genau(tracker, tc), (start["lat"], start["lon"]) if start else None,
    )


def ziel_genau(tracker: PublicTracker, tc: PublicTrackerConvoy) -> tuple[float, float] | None:
    """Der Zielpunkt, wenn er genau hinausgeht.

    Nur, wenn jemand ihn eigens für diese Seite gesetzt hat: Das Ziel aus der
    Planung ist oft das Lager, und der Haken gilt für alle Konvois der Seite."""
    if not (tracker.show_destination and tracker.destination_exact):
        return None
    if tc.destination_lat is None or tc.destination_lon is None:
        return None
    return round(tc.destination_lat, 5), round(tc.destination_lon, 5)


def ziel_oeffentlich(
    tracker: PublicTracker, tc: PublicTrackerConvoy, ziel: tuple[float, float] | None
) -> dict | None:
    """Der Zielpunkt, wie er hinausgeht: gar nicht, vergröbert oder genau."""
    if not tracker.show_destination or ziel is None:
        return None
    lat, lon = ziel_genau(tracker, tc) or vergroebern(*ziel)
    return {"lat": lat, "lon": lon}


async def nutzlast(db: AsyncSession, tracker: PublicTracker, jetzt: datetime | None = None) -> dict:
    """Die öffentliche Antwort einer Aktionsseite."""
    jetzt = jetzt or datetime.now(timezone.utc)
    if tracker.bilanz_freigegeben_at is not None:
        # Hier, nicht oben: ``aktionsseite_bilanz`` rechnet mit diesem Modul.
        from app.services import aktionsseite_bilanz

        return await aktionsseite_bilanz.nutzlast(db, tracker, jetzt)
    stich = stichzeit(jetzt, tracker.delay_minutes)
    konvois = []
    for nr, tc in enumerate(tracker.convoys, start=1):
        r = await rahmen(db, tracker, tc)
        ziel, strecke_, schluessel = r.ziel, r.strecke, r.schluessel
        kandidaten = await _kandidaten(db, tc.convoy_id, stich, jetzt)
        lg = lage(
            kandidaten, stich, ziel, jetzt=jetzt, route=strecke_, schluessel=schluessel,
            stern=r.stern, start=r.start,
        )
        stand = konvoi(
            kandidaten, stich, ziel, jetzt=jetzt, route=strecke_, schluessel=schluessel, lg=lg
        )
        if stand["status"] == "pause":
            stand = auf_der_faehre(
                stand, kandidaten, await ueberfahrt_lauf.laden(db, tc.convoy_id), stich, strecke_
            )
        beitraege = await _beitraege(
            db, tracker.id, tc.convoy_id, kandidaten, stich, ziel,
            jetzt=jetzt, route=strecke_, schluessel=schluessel, stern=r.stern, start=r.start,
        )
        konvois.append(
            {
                # Laufende Nummer statt Datenbank-Kennung: die verrät nichts
                # und bleibt stabil, solange die Reihenfolge bleibt.
                "key": str(nr),
                "name": tc.display_name,
                "destination": tc.destination_label,
                "destination_point": ziel_oeffentlich(tracker, tc, ziel),
                "color": tc.color,
                "total_km": round(r.distance_m / 1000, 1) if r.distance_m else None,
                # Eingeplant, nicht gerade unterwegs: Die Zahl ändert sich mit
                # der Planung, nicht mit einem Ausfall auf der Strecke.
                "vehicles": len(kandidaten),
                "ferry": None,
                **stand,
                "countries": [],
                "posts": beitraege,
            }
        )
    return {
        "title": tracker.title,
        "subtitle": tracker.subtitle,
        "facts": tracker.facts,
        "theme": tracker.theme,
        "delay_minutes": max(tracker.delay_minutes, MIN_VERZOEGERUNG_MIN),
        "as_of": stich,
        "generated_at": jetzt,
        "valid_until": tracker.valid_until,
        "convoys": konvois,
        "bilanz": None,
    }
