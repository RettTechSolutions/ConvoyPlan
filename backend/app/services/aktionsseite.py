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

Und: Ein **geteilter** Konvoi zeigt einen gemeinsamen Halt an einem Ort, auf der
Seite des Stamms wie auf der seiner Gruppen (``Herkunft``).

Die Entscheidungen sind reine Funktionen ohne Datenbank und Uhr;
``nutzlast`` setzt sie mit den Daten zusammen.
"""
import asyncio
import hashlib
import hmac
import math
import uuid
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, Point
from sqlalchemy import and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.config import settings
from app.models.convoy import Convoy, ConvoyVehicle
from app.models.geplante_teilung import GeplanteTeilung
from app.models.public_tracker import (
    PublicTracker,
    PublicTrackerConvoy,
    PublicTrackerPost,
    VehiclePositionTrail,
)
from app.models.route import Route
from app.models.waypoint import Waypoint
from app.models.zusammenfuehrung import Zusammenfuehrung
from app.services import geometry as geo_svc
from app.services import ueberfahrt as ueberfahrt_svc
from app.services import gruppen_fahrten, ueberfahrt_lauf
from app.services.gruppen_fahrten import UMGEZOGEN
from app.services.positionsverlauf import abstand_m

MIN_VERZOEGERUNG_MIN = 60
MAX_KONVOIS = 10  # je Seite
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
# Am ungefähr gezeigten Ziel endet die Straße durch ein Funkloch so weit vor der
# Mitte des Rasterfelds: 10 km vor jedem Halt darin, denn die Ecke ist bis 8 km weg.
LOCH_ABSTAND_ZUM_RASTER_M = 18_000.0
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
# So weit zurück gilt beim Kürzen der Linie die Stelle entlang der Route: etwas mehr,
# als sie vor dem Halt enden kann. Auf dem Rückweg liegt sonst alles hinter dem Halt
# „weiter vorn“ auf der Route, und der ganze Hinweg fiele weg.
ROUTE_BIS_GILT_M = 1.2 * (PARKEN_MAX_M + LINIE_ABSTAND_ZUM_HALT_M)
# Wie lange nach der Abfahrt Linie und Fotos einen gemeinsamen Halt höchstens
# aussparen, weil Fahrzeuge einer anderen Gruppe noch dort stehen. Gedeckelt, sonst
# hielte ein Telefon, das dort verstummt ist, beides für immer zurück.
FREMDER_HALT_HOECHSTENS = timedelta(hours=24)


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
    # Seit wann das Fahrzeug in seinem Konvoi ist; ``None``: seit dem Start im Stamm.
    umgezogen: datetime | None = None
    # Nur bei Verwandten: Ihr Konvoi steht auf derselben Seite.
    auf_seite: bool = False
    # Schon aus der Gruppe zurück: Es füllt Löcher und zählt, vertritt sie aber nicht.
    nur_fuellen: bool = False
    # Wo es wirklich war, wenn ``punkte`` etwas anderes sind (``ohne_abstecher_der_gruppe``).
    # Daran hängen die gemeinsamen Halte: Sie müssen in jedem Eintrag dieselben sein.
    echt: list[Punkt] | None = None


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
    if not ort:
        return kandidaten  # alle abseits der Route: Es gibt kein Voraus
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
    mit_daten = [k for k in kandidaten if k.punkte and not k.nur_fuellen]
    # Sendete keines der Gebliebenen je, verschwände sonst die Linie der Gruppe.
    mit_daten = _nicht_abgebogen(mit_daten or [k for k in kandidaten if k.punkte], route)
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
    gefahren = 0.0
    while ende and (
        any(
            abstand_m(punkte[ende - 1].lat, punkte[ende - 1].lon, *q) < LINIE_ABSTAND_ZUM_HALT_M
            for q in sperren
        )
        or (
            route is not None
            and route_bis is not None
            and gefahren <= ROUTE_BIS_GILT_M
            and route.entlang(punkte[ende - 1].lat, punkte[ende - 1].lon)
            > route_bis - LINIE_ABSTAND_ZUM_HALT_M
        )
    ):
        ende -= 1
        if ende:
            a, b = punkte[ende - 1], punkte[ende]
            gefahren += abstand_m(a.lat, a.lon, b.lat, b.lon)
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


def bis_ans_ziel(
    linie_letzter: list[float], platz: tuple[float, float], abstand: float, wege: list[Strecke | None]
) -> list[list[float]]:
    """Die Straße durch ein Funkloch, das erst am Ziel endet, [lon, lat].

    Die Linie endet vor dem Ziel, das hintere Ende des Lochs fällt damit weg und
    ``loecher`` sieht es nicht. Der erste passende der ``wege`` gilt. Wo das Stück
    aufhört, hängt nur am gezeigten Ort ``platz``, nie am Halt: Der ließe sich
    sonst aus dem Ende zurückrechnen."""
    lon, lat = linie_letzter
    hoechstens = LOCH_UMWEG * abstand_m(lat, lon, *platz)
    for weg in wege:
        if weg is None:
            continue
        m = weg.entlang(lat, lon)
        ende = min(weg.linie.length, m + hoechstens)
        rand = None
        while m < ende and abstand_m(*weg.bei(m), *platz) > abstand:
            rand = weg.bei(m)
            m += LUECKE_SCHRITT_M
        if rand is None or m >= ende:
            continue
        stueck = _routenstueck(linie_letzter, [round(rand[1], 4), round(rand[0], 4)], weg, hoechstens)
        if stueck:
            return stueck
    return []


def _spur(
    a: Punkt, b: Punkt, verlaeufe: list[list[Punkt]], stich: datetime, jetzt: datetime,
    *, nur_ganz: bool = False,
) -> Strecke | None:
    """Der Weg, den ein anderes Fahrzeug zwischen ``a`` und ``b`` nahm.

    Nur die Straße, keine Zeiten — anders als bei ``auffuellen`` darf der
    Abstand sich also geändert haben. Vor allem darf es noch unterwegs sein:
    Kommt die Spitze aus dem Funkloch zurück, hat dahinter noch keiner diese
    Stelle erreicht, und die Linie wäre so lange eine Gerade. Dann reicht der
    Weg bis zu ihm. ``verlaeufe`` gehen bis ``jetzt``; was nach ``stich`` liegt,
    sagt nur, ob es einen Halt anfährt. Dann zeigte das Ende des Stücks ihn.

    ``nur_ganz``: nur Fahrzeuge, die ``b`` erreicht haben. Ist ``b`` der Halt am
    Ziel, wiese die Gerade dorthin sonst auf ihn."""
    luftlinie = abstand_m(a.lat, a.lon, b.lat, b.lon)
    wahl = None
    for verlauf in verlaeufe:
        fenster = [p for p in verlauf if p.t >= a.t - SPUR_FENSTER]
        punkte = [p for p in fenster if p.t <= min(stich, b.t + SPUR_FENSTER)]
        weg = strecke([(p.lon, p.lat) for p in punkte])
        if weg is None or weg.linie.distance(weg.meter(a.lat, a.lon)) > LUECKE_NAEHE_M:
            continue
        if weg.linie.distance(weg.meter(b.lat, b.lon)) > LUECKE_NAEHE_M:
            if nur_ganz:
                continue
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


@dataclass(frozen=True)
class Zweig:
    """Route und Ziel eines Konvois der Familie; der Stamm hat kein ``geteilt_at``."""

    geteilt_at: datetime | None
    route: Strecke | None
    # Sein Ziel, soweit es für diese Seite zählt (``_familie``), und wie bei ``Rahmen``.
    ziel: tuple[float, float] | None = None
    weg_ab: float | None = None
    stern: tuple[float, float] | None = None
    ziel_oeffentlich: bool = False
    # Ab hier zählt das Ziel nicht mehr.
    ziel_bis: datetime | None = None
    # Nach dem Zusammenführen hat der Stamm eine andere Route und ein anderes Ziel. Ein
    # Halt nimmt, was bei seinem Beginn galt, sonst spränge er.
    gueltig_ab: datetime | None = None
    gueltig_bis: datetime | None = None


@dataclass(frozen=True)
class Herkunft:
    """Die Familie eines geteilten Konvois, für den Stamm wie für seine Gruppen.

    Zwei Orte für denselben Halt grenzten ihn ein. Wo ein Halt steht, hängt deshalb
    nur an ihm und der Familie (``route_fuer``, ``ziel_am``), nie an dem Konvoi oder
    dem Fahrzeug, das ihn zeigt: Ein Umzug ändert daran nichts. Ein Halt von vor dem
    Teilen bleibt so, wo ihn der Stamm zeigte. Der Schlüssel ist immer der des
    Stamms, auch danach."""

    zweige: list[Zweig]  # der Stamm zuerst, dann nach ``geteilt_at``
    # Der eigene Zielpunkt, soweit er öffentlich ist (``ziel_oeffentlich``).
    ankunft: tuple[float, float] | None
    # Die Fahrzeuge der übrigen Familie. Sie vertreten nie; für Halte zählt ihr
    # ganzer Verlauf, zum Füllen von Löchern nur der gemeinsame Teil.
    andere: list[Kandidat]

    def _damals(self, g: Stand) -> list[Zweig]:
        return [
            z for z in self.zweige
            if (z.geteilt_at is None or z.geteilt_at <= g.ab)
            and (z.gueltig_ab is None or z.gueltig_ab <= g.ab)
            and (z.gueltig_bis is None or g.ab < z.gueltig_bis)
        ]

    def route_fuer(self, g: Stand) -> Strecke | None:
        """Die des Stamms, wenn der Halt an ihr liegt, sonst die nächste. ``None`` nur,
        wenn es gar keine gibt: Das Raster enthielte den Halt, die Route nicht."""
        def abstand(z: Zweig) -> float:
            return z.route.linie.distance(z.route.meter(g.lat, g.lon))

        mit = [z for z in self._damals(g) if z.route is not None]
        if mit and mit[0].geteilt_at is None and abstand(mit[0]) <= LUECKE_NAEHE_M:
            return mit[0].route
        return min(mit, key=abstand).route if mit else None

    def ziel_am(self, g: Stand, bisher: list[Punkt]) -> Zweig | None:
        """Wessen Ziel der Halt ist. Ist er für einen „angekommen“, steht er auch bei
        den anderen dort."""
        return next((
            z for z in self._damals(g)
            if (z.ziel_bis is None or g.ab < z.ziel_bis) and _am_ziel(g.lat, g.lon, bisher, z.ziel, z.weg_ab)
        ), None)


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
class Platz:
    """Wo ein Halt gezeigt wird, und die Route, an der er dabei gemessen ist."""

    lat: float
    lon: float
    versatz: float
    route: Strecke | None
    am_ziel: bool
    stern: tuple[float, float] | None = None  # das genau gezeigte Ziel, an dem er steht
    # Das Ziel, das bei der Ankunft galt, wenn inzwischen ein anderes gilt.
    altes_ziel: tuple[float, float] | None = None


def _platz(
    hg: Haltung,
    bisher: list[Punkt],
    route: Strecke | None,
    schluessel: bytes,
    am_ziel: bool,
    stern: tuple[float, float] | None,
    herkunft: Herkunft | None,
) -> Platz:
    """``bisher``: der Verlauf bis zum Halt; ``route``, ``am_ziel`` und ``stern`` sind
    die eigenen und gelten nur für einen ungeteilten Konvoi."""
    altes_ziel = None
    if herkunft is not None:
        route = herkunft.route_fuer(hg.gemeinsam)
        zweig = herkunft.ziel_am(hg.gemeinsam, bisher)
        if zweig is None and am_ziel and herkunft.ankunft is not None:
            # Beim Teilen schon am eigenen Ziel. Der Punkt ist ohnehin öffentlich und
            # hängt nicht am Halt, ist also kein zweiter Versatz.
            return Platz(*herkunft.ankunft, 0.0, route, True, stern)
        am_ziel, stern = zweig is not None, zweig and zweig.stern
        altes_ziel = zweig.ziel if zweig is not None and zweig.gueltig_bis is not None else None
    if am_ziel:
        # Am Ziel kein Versatz die Route zurück: Die Lagerhalle steht nicht
        # auf der Seite, ein Parkplatz 20 km davor wäre aber falsch.
        return Platz(*(stern or vergroebern(hg.gemeinsam.lat, hg.gemeinsam.lon)), 0.0, route, True, stern, altes_ziel)
    return Platz(*_parkplatz_von(hg, route, schluessel), route, False)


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
    platz: Platz | None = None  # nur mit ``halt``
    herkunft: Herkunft | None = None
    # Verläufe der übrigen Familie, soweit sie Löcher füllen dürfen.
    fueller: list[list[Punkt]] = field(default_factory=list)
    # Verlassene Halte, an denen andere aus der Familie noch stehen.
    besetzt: list[Haltung] = field(default_factory=list)
    # Wo diese anderen gerade stehen.
    fremd: list[Haltung] = field(default_factory=list)
    am_stern: bool = False  # hält am genau gezeigten Ziel, die Linie führt hin
    war_da: bool = False  # stand schon am Ziel (``_war_am_ziel``), auch wenn er inzwischen weg ist
    # Nur wenn er das Ziel verlassen hat, aber noch in dessen Schutzbereich ist: der letzte
    # Punkt dort. ``angekommen`` gilt so lange weiter.
    verlassen: datetime | None = None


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


def _war_am_ziel(
    punkte: list[Punkt], stich: datetime, ziel: tuple[float, float] | None, weg_ab: float | None
) -> bool:
    """Ob der Konvoi bis zur Stichzeit ``STEHEN_AB`` am Stück am Ziel war.

    Der ganze Umkreis zählt, nicht ein einzelner Halt: Beim Verteilen fahren die Lkw
    von Stelle zu Stelle. Wer nur durchfährt, war nicht da. Ein einzelner Punkt außerhalb
    ist ein Ausreißer. Rundfahrt wie bei ``_am_ziel``."""
    if ziel is None:
        return False
    weit = [abstand_m(p.lat, p.lon, *ziel) for p in punkte]
    war_weg = weg_ab is None
    seit = None
    for i, (p, d) in enumerate(zip(punkte, weit)):
        war_weg = war_weg or (i > 0 and min(d, weit[i - 1]) > weg_ab)
        if d <= ANKUNFT_RADIUS_M:
            seit = seit or (p.t if war_weg else None)
        elif i == 0 or i + 1 == len(weit) or weit[i + 1] > ANKUNFT_RADIUS_M:
            seit = None
        bis_ = punkte[i + 1].t if i + 1 < len(punkte) else stich
        if seit is not None and bis_ - seit >= STEHEN_AB:
            return True
    return False


def _verlassen(alle: list[Punkt], halt: Halt, stich: datetime, ziel: tuple[float, float]) -> datetime:
    """Der letzte Punkt am Ziel, ehe er nach diesem Halt dort wegfuhr."""
    da = alle[halt.anfang].t
    for p in alle[halt.anfang:]:
        if p.t > stich or abstand_m(p.lat, p.lon, *ziel) > ANKUNFT_RADIUS_M:
            break
        da = p.t
    return da


def _gemeinsam_gefahren(v: Kandidat, andere: list[Kandidat], stich: datetime) -> list[list[Punkt]]:
    """Die Verläufe der ``andere`` bis zur Stichzeit und nur, solange sie mit ``v``
    in einem Konvoi fuhren — bis der erste von beiden umzog."""
    raus = []
    for k in andere:
        umzuege = [t for t in (v.umgezogen, k.umgezogen) if t is not None]
        if umzuege and (punkte := [p for p in bis(k.punkte, stich) if p.t < min(umzuege)]):
            raus.append(punkte)
    return raus


def _noch_besetzt(
    eigene: list[Haltung],
    alle: list[Punkt],
    herkunft: Herkunft,
    staende: list[Stand],
    stich: datetime,
    jetzt: datetime,
    schluessel: bytes,
) -> tuple[list[Haltung], list[Haltung]]:
    """Wo andere aus der Familie noch stehen, und welche dieser Halte der Vertreter
    schon verlassen hat.

    Ihr Eintrag parkt daneben, und die Linie dieses hier liefe durch den Autohof. Nur
    wessen Konvoi auf derselben Seite steht: Sonst zeigt niemand den Halt, und ein
    Verlauf, den dort keiner mehr schreibt, hielte Linie und Fotos zurück. Nicht an
    einem öffentlichen Ziel."""
    def geheim(h: Haltung, punkte: list[Punkt]) -> bool:
        ziel = herkunft.ziel_am(h.gemeinsam, punkte[: h.halt.anfang + 1])
        return ziel is None or not ziel.ziel_oeffentlich

    # Ohne das Ende: Kamen zwei in derselben Minute an, ist es je nach Fahrzeug ein anderes.
    def beginn(h: Haltung) -> tuple[datetime, float, float]:
        return h.gemeinsam.ab, h.gemeinsam.lat, h.gemeinsam.lon

    fremd = [
        h for p in (bis(k.punkte, jetzt) for k in herkunft.andere if k.auf_seite)
        for h in haltungen(p, staende, jetzt, schluessel)
        if h.von <= stich and (h.bis is None or stich < h.bis) and geheim(h, p)
    ]
    besetzt = {beginn(h) for h in fremd}
    return [
        h for h in eigene
        if h.bis is not None and h.bis <= stich < h.bis + FREMDER_HALT_HOECHSTENS
        and beginn(h) in besetzt and geheim(h, alle)
    ], fremd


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
    herkunft: Herkunft | None = None,
) -> Lage | None:
    """Die Entscheidungen hinter ``konvoi``; ``None`` ohne jede Position.

    ``fuer`` ist einer der ``kandidaten`` und vertritt den Konvoi statt des
    zuletzt sendenden (Bilanz); die Halte kommen weiter von allen.

    ``stern`` ist das genau gezeigte Ziel: Wer dort angekommen ist und steht,
    erscheint an ihm statt in der Mitte der Rasterzelle. Verraten wird damit
    nichts — der Punkt ist öffentlich, der echte Halt geht weiter nicht hinaus.

    ``start`` ist der geplante Startpunkt; gebraucht wird er nur ohne ``route``.

    ``herkunft`` gehört zu jedem geteilten Konvoi (``rahmen``). ``konvoi`` und die
    Beiträge lesen sie aus der ``Lage``, die sie deshalb bekommen müssen."""
    jetzt = jetzt or stich
    gekuerzt = [replace(k, punkte=bis(k.punkte, stich)) for k in kandidaten]
    v = vertreter(gekuerzt, route) if fuer is None else gekuerzt[kandidaten.index(fuer)]
    if v is None or not v.punkte:
        return None
    eigene = set(v.punkte)
    andere = [bis(k.punkte, jetzt) for k in herkunft.andere] if herkunft else []
    fueller = _gemeinsam_gefahren(v, herkunft.andere, stich) if herkunft else []
    # Was Zurückgekehrte vor der Teilung sendeten, füllt weiter Löcher.
    fueller += [
        gemeinsam for k in gekuerzt if k.echt is not None and k.umgezogen is not None and not k.nur_fuellen
        and (gemeinsam := [p for p in bis(k.echt, stich) if p.t < k.umgezogen])
    ]
    punkte = auffuellen(v.punkte, [k.punkte for k in gekuerzt if k is not v and k.punkte] + fueller)
    ergaenzt = set(punkte) - eigene
    alle = punkte + [p for p in bis(kandidaten[gekuerzt.index(v)].punkte, jetzt) if p.t > stich]
    letzter = punkte[-1]
    weg_ab = _weg_ab(ziel, route, start)
    angekommen = _am_ziel(letzter.lat, letzter.lon, punkte, ziel, weg_ab)

    staende = [
        _stand(p, h, jetzt)
        for p in [*(bis(k.echt or k.punkte, jetzt) for k in kandidaten), *andere]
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

    # Vom Ziel weg, aber noch in dessen Schutzbereich: Es gilt weiter der Halt dort. Als
    # Pause spränge er auf einen Parkplatz, neben den Fotos, die am Ziel liegen. Auf der
    # Anfahrt (Halt nach der Stichzeit) ist er noch nicht da.
    verlassen = None
    if not angekommen and hg is not None and alle[hg.halt.anfang].t <= stich and _am_ziel(
        hg.halt.lat, hg.halt.lon, alle[: hg.halt.anfang + 1], ziel, weg_ab
    ):
        angekommen, verlassen = True, _verlassen(alle, hg.halt, stich, ziel)

    besetzt, fremd = (
        _noch_besetzt(alle_h, alle, herkunft, staende, stich, jetzt, schluessel) if herkunft else ([], [])
    )
    dazu = {
        "haltungen": alle_h, "stern": stern, "weg_ab": weg_ab, "herkunft": herkunft, "fueller": fueller,
        "besetzt": besetzt, "fremd": fremd, "verlassen": verlassen,
        "war_da": angekommen or _war_am_ziel(punkte, stich, ziel, weg_ab),
    }
    if hg is None:
        return Lage(punkte, alle, angekommen, linie_bis=len(punkte), **dazu)

    aktuell = hg.halt
    platz = _platz(hg, punkte, route, schluessel, angekommen, stern, herkunft)
    s_halt = platz.route.entlang(aktuell.lat, aktuell.lon) if platz.route else None
    # Nach der Ankunft geteilt gilt für den Halt die Route des Stamms. Liegt er weit
    # neben ihr, läge ihre nächste Stelle am Abzweig, und die Linie endete dort.
    if platz.am_ziel and s_halt is not None and (
        platz.route.linie.distance(platz.route.meter(aktuell.lat, aktuell.lon)) > LINIE_ABSTAND_ZUM_HALT_M
    ):
        s_halt = None
    versatz = platz.versatz
    if not platz.am_ziel and s_halt is not None:
        # Ab dem eigenen Halt gemessen, nicht ab dem gemeinsamen Stand.
        versatz += platz.route.entlang(hg.gemeinsam.lat, hg.gemeinsam.lon) - s_halt
    # Nur bis zum Halt: Nach der Abfahrt zeigte die Linie sonst die genaue
    # Spitze, während der Konvoi noch als haltend gilt.
    ende = linie_ende(
        punkte[: aktuell.anfang + 1],
        (aktuell.lat, aktuell.lon),
        [(platz.lat, platz.lon)],
        platz.route,
        None if s_halt is None else s_halt + min(versatz, 0.0),
    )
    # Der Halt selbst muss am Ziel liegen: Gilt noch der Schutzbereich einer
    # Rast kurz davor, bleibt die Linie vor ihr stehen. In einer geteilten Familie
    # zählt das Ziel, an dem der Halt gezeigt wird — in jedem Eintrag dasselbe.
    am_stern = platz.stern is not None and (
        _am_ziel(aktuell.lat, aktuell.lon, alle[: aktuell.anfang + 1], ziel, weg_ab)
        if herkunft is None
        else abstand_m(aktuell.lat, aktuell.lon, *platz.stern) <= ANKUNFT_RADIUS_M
    )
    if am_stern:
        ende = min(len(punkte), aktuell.anfang + 1)
        while ende and (
            abstand_m(punkte[ende - 1].lat, punkte[ende - 1].lon, *platz.stern) <= LINIE_ABSTAND_ZUM_STERN_M
        ):
            ende -= 1
    return Lage(
        punkte, alle, angekommen, aktuell, platz.lat, platz.lon, versatz, ende,
        platz=platz, am_stern=am_stern, **dazu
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
        return {"status": "vor_abfahrt", "position": None, "trail": [], "holes": [], "gap": [], "returning": False,
                "driven_km": 0.0}
    letzter = lg.punkte[-1]
    # War am Ziel und ist wieder weg. ``status`` bleibt, was es ist, für einen
    # EventTracker, der das Feld nicht kennt.
    zurueck = lg.war_da and not lg.angekommen
    gezeigt = [p for p in lg.punkte[: lg.linie_bis] if not any(h.von <= p.t < h.bis for h in lg.besetzt)]
    trail, nach = linie_mit_loechern(gezeigt)
    ende = jetzt or stich
    verlaeufe = [*(bis(k.punkte, ende) for k in kandidaten), *lg.fueller] if nach else []
    # Dieselben Löcher in derselben Reihenfolge wie ``nach``.
    spuren = [
        # Wo andere noch stehen, gilt nur die geplante Route: Der Weg zeigte den Halt.
        None if any(p.t < h.von and h.bis <= q.t for h in lg.besetzt)
        else _spur(p, q, verlaeufe, stich, ende)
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
            "returning": zurueck,
            "driven_km": strecke_km(lg.punkte),
        }
    loch = loecher(trail, nach, route, spuren)

    def zum_punkt() -> list[list[float]]:
        return zum_stern(trail[-1], lg.platz.stern, lg.platz.route) if trail and lg.am_stern else []

    if trail and lg.platz.am_ziel and not zum_punkt() and lg.linie_bis < len(lg.punkte):
        a, b = gezeigt[-1], lg.punkte[lg.linie_bis]
        if abstand_m(a.lat, a.lon, b.lat, b.lon) > LOCH_AB_M:
            frei = not any(a.t < h.von and h.bis <= b.t for h in lg.besetzt)
            verlaeufe = [*(bis(k.punkte, ende) for k in kandidaten), *lg.fueller]
            stueck = bis_ans_ziel(
                trail[-1], (lg.lat, lg.lon),
                LINIE_ABSTAND_ZUM_STERN_M if lg.am_stern else LOCH_ABSTAND_ZUM_RASTER_M,
                [_spur(a, b, verlaeufe, stich, ende, nur_ganz=True) if frei else None, lg.platz.route, route],
            )
            if stueck:
                # Als Loch, nicht als ``gap``: Dort ist er gefahren.
                if len(stueck) > 2:
                    loch.append({"after": len(trail) - 1, "route": stueck})
                trail = [*trail, stueck[-1]]
    # Am Ziel nur zum genau gezeigten Punkt: Sonst führte das Stück zur Lagerhalle.
    if not trail:
        gap = []
    elif lg.am_stern:
        gap = zum_punkt()
    else:
        gap = [] if lg.angekommen or lg.platz.am_ziel else luecke(trail[-1], (lg.lat, lg.lon), lg.platz.route)
    gefahren = strecke_km(lg.alle[: lg.halt.anfang + 1]) + lg.versatz / 1000
    return {
        "status": "angekommen" if lg.angekommen else "pause",
        "position": {"lat": lg.lat, "lon": lg.lon, "coarse": True, "at": letzter.t},
        "trail": trail,
        "holes": loch,
        "gap": gap,
        "returning": zurueck,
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
    if not ueberfahrten:
        return stand
    kurz = [replace(k, punkte=bis(k.punkte, stich)) for k in kandidaten]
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
        # „Angekommen“ noch aus dem Schutzbereich des Ziels: An Bord ist er wieder weg.
        "status": "pause",
        "returning": stand["returning"] or stand["status"] == "angekommen",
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
        platz = _platz(
            im_halt, alle[: im_halt.halt.anfang + 1], route, schluessel,
            _halt_am_ziel(lg, im_halt, ziel), lg.stern, lg.herkunft,
        )
        return {"lat": platz.lat, "lon": platz.lon, "coarse": True}

    wo = stelle_zur_zeit(alle, t)
    return wo and {"lat": wo[0], "lon": wo[1], "coarse": False}


def auf_der_linie(lg: Lage, t: datetime) -> bool:
    """Ob die Linie schon über den Punkt zu ``t`` hinaus gezeichnet ist."""
    return lg.linie_bis > 0 and t <= lg.punkte[lg.linie_bis - 1].t


def gewaehlter_ort(p: PublicTrackerPost, lg: Lage) -> dict | None:
    """Die von der Presse gewählte Stelle, auch nahe einem Halt: Sie liegt auf der
    Straße, und genau hinaus geht sie erst, wenn die Linie dort schon steht. Sonst
    None, dann gilt ``beitrag_position``. Ein gewählter Halt hat keine Stelle.

    Fiel der Konvoi, auf dessen Weg sie liegt, von der Seite, gilt sie nicht mehr."""
    o = p.ort_position
    if not o or o["bei"] != (str(p.gezeigt_bei) if p.gezeigt_bei else None) or not auf_der_linie(lg, p.taken_at):
        return None
    return {"lat": o["lat"], "lon": o["lon"], "coarse": False}


def _bei_verwandten(lg: Lage, t: datetime, stich: datetime) -> bool:
    """Ob ``t`` an einem Halt liegt, an dem andere der Familie noch stehen, ohne dass es
    für den Vertreter einer war — er hielt dort zu kurz. Das Foto läge genau dort."""
    if stich >= t + FREMDER_HALT_HOECHSTENS or not any(h.von <= t for h in lg.fremd):
        return False
    wo = stelle_zur_zeit(lg.alle, t)
    return wo is not None and any(
        h.von <= t and abstand_m(wo[0], wo[1], h.gemeinsam.lat, h.gemeinsam.lon) <= SCHUTZ_MIN_M for h in lg.fremd
    )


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
       vergröbert ohnehin da. Fährt er wieder, gilt sie nur für Fotos bis dahin.
    4. Hält er gerade irgendwo, nur was die Linie schon zeigt. Sonst stünde
       ein Foto hinter dem Ende der Linie und verriete, wie weit er ist.
    5. Nicht, solange am selben Halt noch eine andere Gruppe des geteilten
       Konvois steht, höchstens aber ``FREMDER_HALT_HOECHSTENS``.
    """
    if t > stich or (ab is not None and jetzt < ab):
        return False
    lg = lg or lage(kandidaten, stich, ziel, jetzt=jetzt, route=route, schluessel=schluessel)
    if lg is None:
        return False
    im_halt = halt_bei(lg, t)
    if im_halt is not None and (im_halt.bis is None or stich < im_halt.bis):
        # Nach dem Zusammenführen gilt ein neues Ziel, die Übergabe am alten bleibt eine.
        da = lg.angekommen and (lg.verlassen is None or t <= lg.verlassen) or (
            lg.halt is not None and lg.platz.altes_ziel is not None
            and abstand_m(lg.punkte[-1].lat, lg.punkte[-1].lon, *lg.platz.altes_ziel) <= ANKUNFT_RADIUS_M
        )
        return da and lg.halt == im_halt.halt
    if im_halt in lg.besetzt or _bei_verwandten(lg, t, stich):
        return False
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
    if await gruppen_fahrten.laden(db, convoy_id) is not None:
        geometrie = await db.scalar(select(Route.geometry).where(Route.convoy_id == convoy_id))
        ende = await db.scalar(select(Convoy.zusammengefuehrt_at).where(Convoy.id == convoy_id))
        kandidaten = await _kandidaten(db, convoy_id, _eingefroren(jetzt, ende), jetzt)
        v = await asyncio.to_thread(lambda: vertreter(kandidaten, _strecke(geometrie)))
        return [(p.t, p.lat, p.lon) for p in v.punkte] if v else []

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


def _wieder_dabei(eigene: list[Punkt], im_stamm: list[list[Punkt]], ab: datetime) -> datetime | None:
    """Wann ein Rückkehrer nach ``ab`` den Stamm wirklich eingeholt hatte.

    Zusammengeführt wird auch, während die Gruppe noch weit weg ist; vertritt sie den
    Konvoi gleich, spränge er zu ihr. Schweigen alle anderen, zählt er sofort."""
    for p in eigene:
        if p.t < ab:
            continue
        letzte = [
            spur[n - 1] for spur in im_stamm
            if (n := bisect_right(spur, p.t, key=lambda q: q.t)) and p.t - spur[n - 1].t <= ABGEHAENGT_ALTER
        ]
        if not letzte or any(abstand_m(p.lat, p.lon, q.lat, q.lon) <= ABGEHAENGT_M for q in letzte):
            return p.t
    return None


def ohne_abstecher_der_gruppe(
    kandidaten: list[Kandidat], abwesend: list[list[tuple[datetime, datetime]]]
) -> list[Kandidat]:
    """Die Fahrzeuge des Stamms, ohne was Zurückgekehrte in ihrer Gruppe fuhren.

    ``abwesend`` je Kandidat, der Zeit nach. Bis er wieder dabei ist, gilt der Weg eines,
    das solange im Stamm blieb — auch vor der Teilung, denn geteilt wird oft erst lange nach
    dem Abzweig. Blieb keines oder sendete keines, fehlt nur die Zeit in der Gruppe."""
    def weg(i: int, ende: datetime | None, ohne: frozenset[int] = frozenset()) -> list[Punkt]:
        eigene = [p for p in kandidaten[i].punkte if ende is None or p.t < ende]
        fort = [(a, b) for a, b in abwesend[i] if ende is None or b <= ende]
        if not fort:
            return eigene
        von, zurueck = fort[-1]
        da = {
            j: replace(k, punkte=[p for p in k.punkte if von <= p.t < zurueck])
            for j, k in enumerate(kandidaten)
            if j != i and j not in ohne and all(b <= von or zurueck <= a for a, b in abwesend[j])
        }
        v = vertreter(list(da.values()))
        if v is None:
            # Schwiegen sie, solange er fort war, gilt ihr Weg bis dahin: Seiner davor kann
            # schon der Abstecher sein, geteilt wird oft erst lange nach dem Abzweig.
            da = {j: replace(k, punkte=[p for p in kandidaten[j].punkte if p.t < zurueck]) for j, k in da.items()}
            v = vertreter(list(da.values()))
        if v is None:
            return [p for p in eigene if p.t < von or p.t >= zurueck]
        wieder = _wieder_dabei(eigene, [kandidaten[j].punkte for j in da], zurueck)
        anderer = next(j for j, k in da.items() if k is v)
        if wieder is None:
            # ``ende`` wird hier nicht kleiner; ohne ``ohne`` riefen sich zwei gegenseitig.
            return weg(anderer, ende, ohne | {i})
        # Er kann inzwischen selbst abgebogen sein; bis zur Rückkehr war er es nicht.
        return [
            *weg(anderer, wieder), *(p for p in eigene if p.t >= wieder),
        ]

    return [
        replace(k, punkte=weg(i, None), echt=k.punkte) if abwesend[i] else k
        for i, k in enumerate(kandidaten)
    ]


async def _kandidaten_mit_rueckkehr(
    db: AsyncSession, familie: gruppen_fahrten.Familie, convoy_id: uuid.UUID, stich: datetime,
    ab: datetime | None, jetzt: datetime,
) -> list[Kandidat]:
    """In der Reihenfolge von ``Familie.rollen``."""
    rollen = familie.rollen(convoy_id, stich)
    je = await _spuren(db, familie, [r.mitglied.id for r in rollen], ab, jetzt)
    kandidaten = []
    for r in rollen:
        punkte = je.get(r.mitglied.id, [])
        kandidaten.append(Kandidat(
            r.spitze, r.reihenfolge,
            punkte if r.zurueck_seit is None else [p for p in punkte if p.t < r.zurueck_seit],
            r.mitglied.ueberfahrt, r.mitglied.getrennt_ab, nur_fuellen=r.zurueck_seit is not None, echt=punkte,
        ))
    if convoy_id != familie.stamm_id:
        return kandidaten
    return ohne_abstecher_der_gruppe(
        kandidaten, [[(f.von, f.bis) for f in r.mitglied.fahrten] for r in rollen]
    )


async def _spuren(
    db: AsyncSession, familie: gruppen_fahrten.Familie, fahrzeuge: list[uuid.UUID],
    ab: datetime | None, jetzt: datetime,
) -> dict[uuid.UUID, list[Punkt]]:
    je: dict[uuid.UUID, list[Punkt]] = {}
    if ab is not None:
        for v, t, lat, lon in await db.execute(
            gruppen_fahrten.spuren(VehiclePositionTrail, familie.konvois, fahrzeuge, ab, jetzt)
        ):
            je.setdefault(v, []).append(Punkt(t, lat, lon))
    return je


async def _kandidaten(
    db: AsyncSession, convoy_id: uuid.UUID, stich: datetime, jetzt: datetime
) -> list[Kandidat]:
    if (familie := await gruppen_fahrten.laden(db, convoy_id)) is not None:
        ab = await verlauf_ab(db, convoy_id, stich)
        return await _kandidaten_mit_rueckkehr(db, familie, convoy_id, stich, ab, jetzt)
    fahrzeuge = (
        await db.execute(
            select(ConvoyVehicle, UMGEZOGEN)
            .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
            .where(ConvoyVehicle.convoy_id == convoy_id)
        )
    ).all()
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
            umgezogen=umgezogen,
        )
        for cv, umgezogen in fahrzeuge
    ]


def _eingefroren(stich: datetime, zusammengefuehrt: datetime | None) -> datetime:
    """Bis wann ein Eintrag weiterläuft: Eine zusammengeführte Gruppe bleibt, wie die Seite
    sie in diesem Moment zeigte."""
    if zusammengefuehrt is None or stich < zusammengefuehrt:
        return stich
    return zusammengefuehrt - timedelta(microseconds=1)


async def _ziel(db: AsyncSession, convoy_id: uuid.UUID) -> tuple[float, float] | None:
    """Das Ziel aus der Planung, ohne es der letzte Wegpunkt.

    Eine geplante Gruppe endet am Treffpunkt mit dem Stamm; ihr Ziel ist ein Wegpunkt davor."""
    eigenes = await db.scalar(
        select(Waypoint).join(GeplanteTeilung, GeplanteTeilung.ziel_wegpunkt_id == Waypoint.id)
        .where(GeplanteTeilung.gruppe_id == convoy_id)
    )
    if eigenes is not None and (c := geo_svc.waypoint_coords(eigenes))["lat"] is not None:
        return c["lat"], c["lon"]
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


def _schluessel(tracker_id: uuid.UUID, stamm_id: uuid.UUID) -> bytes:
    """Geheim je Seite und Stamm: Wer den Versatz eines Halts kennt, kennt
    damit weder den nächsten noch den einer anderen Seite."""
    return hmac.new(
        settings.jwt_secret.encode(),
        f"aktionsseite-parken:{tracker_id}:{stamm_id}".encode(),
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


class Rueckkehr(NamedTuple):
    stamm_id: uuid.UUID
    wann: datetime


async def rueckkehrer(db: AsyncSession, tracker_id: uuid.UUID) -> dict[uuid.UUID, Rueckkehr]:
    """Die zusammengeführten Gruppen dieser Seite, deren Stamm auch auf ihr steht."""
    auf_seite = select(PublicTrackerConvoy.convoy_id).where(PublicTrackerConvoy.tracker_id == tracker_id)
    return {
        z.id: Rueckkehr(z.parent_convoy_id, z.zusammengefuehrt_at)
        for z in await db.execute(
            select(Convoy.id, Convoy.parent_convoy_id, Convoy.zusammengefuehrt_at).where(
                Convoy.id.in_(auf_seite), Convoy.parent_convoy_id.in_(auf_seite),
                Convoy.zusammengefuehrt_at.is_not(None),
            )
        )
    }


def eintrag_des_beitrags(p: PublicTrackerPost, zurueck: dict[uuid.UUID, Rueckkehr]) -> uuid.UUID:
    """Bei welchem Konvoi ein Beitrag steht. Hat die Presse ihn umgelegt, dort. Foto-Link, Gruppe und Nummer einer
    zusammengeführten Gruppe gelten weiter; was danach entstand, zeigt der Stamm.

    Beim Zeigen entschieden, nicht beim Anlegen: So gelten Tagesgrenzen und Alben weiter
    je Zugang, und ein geänderter Ort oder „Rückgängig“ wirkt auch auf alte Beiträge."""
    return p.gezeigt_bei or _stamm_ab(p.convoy_id, p.taken_at, zurueck)


def _stamm_ab(convoy_id: uuid.UUID, t: datetime, zurueck: dict[uuid.UUID, Rueckkehr]) -> uuid.UUID:
    r = zurueck.get(convoy_id)
    return r.stamm_id if r is not None and t >= r.wann else convoy_id


async def _umgelegte(db: AsyncSession, tracker_id: uuid.UUID) -> list[PublicTrackerPost]:
    return list((await db.execute(select(PublicTrackerPost).where(
        PublicTrackerPost.tracker_id == tracker_id, PublicTrackerPost.status == "freigegeben",
        PublicTrackerPost.gezeigt_bei.is_not(None),
    ))).scalars())


async def _beitraege(
    db: AsyncSession,
    tracker_id: uuid.UUID,
    convoy_id: uuid.UUID,
    zurueck: dict[uuid.UUID, Rueckkehr],
    kandidaten: list[Kandidat],
    stich: datetime,
    ziel: tuple[float, float] | None,
    *,
    jetzt: datetime,
    route: Strecke | None,
    schluessel: bytes,
    lg: Lage | None,
) -> list[dict]:
    """Die freigegebenen Beiträge, die nach § 4.2 hinausgehen dürfen.

    Nur ``text_public`` und die öffentlichen Kennungen — Absender, Prüfer und
    die Bildunterschrift aus Telegram bleiben drinnen."""
    posts = (await db.execute(
        select(PublicTrackerPost)
        .where(
            PublicTrackerPost.tracker_id == tracker_id,
            func.coalesce(PublicTrackerPost.gezeigt_bei, PublicTrackerPost.convoy_id).in_(
                [convoy_id, *(g for g, r in zurueck.items() if r.stamm_id == convoy_id)]
            ),
            PublicTrackerPost.status == "freigegeben",
            PublicTrackerPost.taken_at <= stich,
        )
        .options(selectinload(PublicTrackerPost.photos), selectinload(PublicTrackerPost.video))
        .order_by(PublicTrackerPost.taken_at.desc())
    )).scalars().all()
    posts = [p for p in posts if eintrag_des_beitrags(p, zurueck) == convoy_id]
    if not posts or lg is None:
        return []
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
        pos = gewaehlter_ort(p, lg) or beitrag_position(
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
    herkunft: Herkunft | None = None  # nur bei einem geteilten Konvoi
    # Der Zielpunkt, wie er hinausgeht (``ziel_oeffentlich``).
    zielpunkt: dict | None = None
    # Die Gruppe ist zur Stichzeit wieder im Stamm.
    zusammengefuehrt: datetime | None = None


@dataclass(frozen=True)
class _Eintrag:
    """Ein Eintrag der Seite mit dem Zielpunkt, der vor einer Zusammenführung galt."""

    convoy_id: uuid.UUID
    destination_lat: float | None
    destination_lon: float | None


def _eintrag_damals(tc: PublicTrackerConvoy, tracker_id: uuid.UUID, z) -> _Eintrag:
    """Nimmt der Admin den eigenen Zielpunkt heraus, ist auch der alte weg."""
    eigener = (z.seiten or {}).get(str(tracker_id), [tc.destination_lat, tc.destination_lon])
    if tc.destination_lat is None or tc.destination_lon is None:
        eigener = [None, None]
    return _Eintrag(tc.convoy_id, *eigener)


def _ziel_damals(eintrag: _Eintrag | None, z) -> tuple[float, float] | None:
    if eintrag is not None and eintrag.destination_lat is not None:
        return eintrag.destination_lat, eintrag.destination_lon
    return (z.ziel_lat, z.ziel_lon) if z.ziel_lat is not None else None


async def _zusammenfuehrungen(db: AsyncSession, stamm_id: uuid.UUID) -> list:
    """Die Stände des Stamms vor jeder Zusammenführung, der Zeit nach."""
    return list(await db.execute(
        select(
            Zusammenfuehrung.wann, Zusammenfuehrung.ziel_lat, Zusammenfuehrung.ziel_lon,
            Zusammenfuehrung.route, Zusammenfuehrung.distance_m, Zusammenfuehrung.vorher["seiten"].label("seiten"),
        ).where(Zusammenfuehrung.stamm_id == stamm_id).order_by(Zusammenfuehrung.wann)
    ))


async def ziel_der_seite(db: AsyncSession, tc: PublicTrackerConvoy) -> tuple[float, float] | None:
    # Der eigene Zielpunkt schlägt die Planung — auch für „angekommen":
    # Wer nur bis zur Fähre plant, ist dort nicht am Ziel.
    if tc.destination_lat is not None and tc.destination_lon is not None:
        return tc.destination_lat, tc.destination_lon
    return await _ziel(db, tc.convoy_id)


async def _route(db: AsyncSession, convoy_id: uuid.UUID) -> tuple[Strecke | None, int | None]:
    zeile = (
        await db.execute(select(Route.geometry, Route.distance_m).where(Route.convoy_id == convoy_id))
    ).one_or_none()
    return (_strecke(zeile.geometry), zeile.distance_m) if zeile else (None, None)


def _punkt(wkb) -> tuple[float, float] | None:
    c = geo_svc.wkb_to_point(wkb)
    return (c["lat"], c["lon"]) if c else None


async def rahmen(
    db: AsyncSession, tracker: PublicTracker, tc: PublicTrackerConvoy, stich: datetime, jetzt: datetime
) -> Rahmen:
    ziel = await ziel_der_seite(db, tc)
    route, distance_m = await _route(db, tc.convoy_id)
    # Der Stamm aus der Datenbank, nicht aus der Tabelle in ``gruppen``: Wäre die
    # nach einem Neustart leer, bekäme ein gemeinsamer Halt einen zweiten Versatz.
    kind = aliased(Convoy)
    z = (await db.execute(
        select(
            Convoy.start_point, Convoy.parent_convoy_id, Convoy.geteilt_at, Convoy.zusammengefuehrt_at,
            exists().where(kind.parent_convoy_id == Convoy.id, kind.geteilt_at.is_not(None)).label("hat_gruppen"),
        ).where(Convoy.id == tc.convoy_id)
    )).one()
    ist_gruppe = z.parent_convoy_id is not None and z.geteilt_at is not None
    stamm_id = z.parent_convoy_id if ist_gruppe else tc.convoy_id
    r = Rahmen(
        ziel, route, distance_m, _schluessel(tracker.id, stamm_id), ziel_genau(tracker, tc), _punkt(z.start_point),
        zielpunkt=ziel_oeffentlich(tracker, tc, ziel),
    )
    if not (ist_gruppe or z.hat_gruppen):
        return r
    alte = await _zusammenfuehrungen(db, stamm_id)
    if ist_gruppe:
        if z.zusammengefuehrt_at is not None and z.zusammengefuehrt_at <= stich:
            r = replace(r, zusammengefuehrt=z.zusammengefuehrt_at)
    elif (alt := next((x for x in alte if x.wann > stich), None)) is not None:
        # Die Seite ist noch nicht so weit: Es gilt, was vor dem Zusammenführen galt.
        eintrag = _eintrag_damals(tc, tracker.id, alt)
        ziel = _ziel_damals(eintrag, alt)
        r = replace(
            r, ziel=ziel, strecke=_strecke(alt.route), distance_m=alt.distance_m,
            stern=ziel_genau(tracker, eintrag), zielpunkt=ziel_oeffentlich(tracker, eintrag, ziel),
        )
    return replace(r, herkunft=await _familie(
        db, tracker, tc, stamm_id, r, _eingefroren(stich, r.zusammengefuehrt), jetzt, alte
    ))


async def _familie(
    db: AsyncSession, tracker: PublicTracker, tc: PublicTrackerConvoy, stamm_id: uuid.UUID,
    r: Rahmen, stich: datetime, jetzt: datetime, alte: list,
) -> Herkunft:
    zeilen = (await db.execute(
        select(Convoy.id, Convoy.geteilt_at, Convoy.start_point, Route.geometry, PublicTrackerConvoy)
        .outerjoin(Route, Route.convoy_id == Convoy.id)
        .outerjoin(PublicTrackerConvoy, and_(
            PublicTrackerConvoy.convoy_id == Convoy.id, PublicTrackerConvoy.tracker_id == tracker.id,
        ))
        .where((Convoy.id == stamm_id) | (Convoy.parent_convoy_id == stamm_id) & Convoy.geteilt_at.is_not(None))
        .order_by(Convoy.id != stamm_id, Convoy.geteilt_at, Convoy.id)
    )).all()
    erste = min((z.geteilt_at for z in zeilen if z.id != stamm_id), default=None)
    zweige = []
    for z in zeilen:
        eintrag, route = z.PublicTrackerConvoy, _strecke(z.geometry)
        # Das Ziel eines Konvois, den die Seite nicht zeigt, zählt nicht: Dort stünde
        # ein Halt sonst im Raster statt am Parkplatz. Nur vor dem Teilen gab es allein
        # den Stamm, und so zeigte ihn die Seite womöglich schon.
        ziel = None
        if eintrag is not None:
            ziel = await ziel_der_seite(db, eintrag)
        elif z.id == stamm_id:
            ziel = await _ziel(db, stamm_id)
        if z.id == stamm_id:
            ab = None
            for x in alte:
                damals = _eintrag_damals(eintrag, tracker.id, x) if eintrag else None
                altes_ziel, alte_route = _ziel_damals(damals, x), _strecke(x.route)
                zweige.append(Zweig(
                    None, alte_route, altes_ziel, _weg_ab(altes_ziel, alte_route, _punkt(z.start_point)),
                    ziel_genau(tracker, damals) if damals else None,
                    damals is not None and ziel_oeffentlich(tracker, damals, altes_ziel) is not None,
                    None if damals else erste, ab, x.wann,
                ))
                ab = x.wann
        zweige.append(Zweig(
            None if z.id == stamm_id else z.geteilt_at, route, ziel, _weg_ab(ziel, route, _punkt(z.start_point)),
            ziel_genau(tracker, eintrag) if eintrag else None,
            eintrag is not None and ziel_oeffentlich(tracker, eintrag, ziel) is not None,
            erste if eintrag is None else None,
            alte[-1].wann if z.id == stamm_id and alte else None,
        ))
    ankunft = r.zielpunkt
    return Herkunft(
        zweige, (ankunft["lat"], ankunft["lon"]) if ankunft else None,
        await _verwandte(
            db, tc.convoy_id, stich, jetzt,
            {z.id for z in zeilen if z.id != tc.convoy_id},
            {z.id for z in zeilen if z.PublicTrackerConvoy is not None},
        ),
    )


async def _verwandte(
    db: AsyncSession, convoy_id: uuid.UUID, stich: datetime, jetzt: datetime,
    uebrige: set[uuid.UUID], auf_seite: set[uuid.UUID],
) -> list[Kandidat]:
    """Die Fahrzeuge der übrigen Familie mit ihrem Verlauf.

    Jedes aus dem Konvoi, in dem es heute steht: Dorthin ist sein Verlauf kopiert.
    Ab wann er zählt, sagt ``convoy_id`` — auch für eine Gruppe, die wieder in
    Planung ist, denn der gemeinsame Halt war vorher."""
    ab = await verlauf_ab(db, convoy_id, stich)
    if ab is None:
        return []
    if (familie := await gruppen_fahrten.laden(db, convoy_id)) is not None:
        andere = familie.uebrige(convoy_id, stich)
        je = await _spuren(db, familie, [x.id for x, _ in andere], ab, jetzt)
        return [
            Kandidat(False, 0, je[x.id], umgezogen=x.getrennt_ab, auf_seite=konvoi_id in auf_seite)
            for x, konvoi_id in andere if x.id in je
        ]
    je_fahrzeug: dict[uuid.UUID, Kandidat] = {}
    for vid, konvoi_id, umgezogen, t, lat, lon in await db.execute(
        select(
            ConvoyVehicle.vehicle_id, ConvoyVehicle.convoy_id, UMGEZOGEN,
            VehiclePositionTrail.recorded_at, VehiclePositionTrail.lat, VehiclePositionTrail.lon,
        )
        .join(Convoy, Convoy.id == ConvoyVehicle.convoy_id)
        .join(VehiclePositionTrail, and_(
            VehiclePositionTrail.convoy_id == ConvoyVehicle.convoy_id,
            VehiclePositionTrail.vehicle_id == ConvoyVehicle.vehicle_id,
        ))
        .where(ConvoyVehicle.convoy_id.in_(uebrige), VehiclePositionTrail.recorded_at.between(ab, jetzt))
        .order_by(VehiclePositionTrail.recorded_at)
    ):
        k = je_fahrzeug.setdefault(vid, Kandidat(
            False, 0, umgezogen=umgezogen, auf_seite=konvoi_id in auf_seite,
        ))
        k.punkte.append(Punkt(t, lat, lon))
    return list(je_fahrzeug.values())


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


@dataclass(frozen=True)
class Ansicht:
    """Alles, woraus ein Eintrag der Seite entsteht."""

    r: Rahmen
    kandidaten: list[Kandidat]
    # Bis wann dieser Eintrag läuft (``_eingefroren``); sonst die Stichzeit der Seite.
    stich: datetime

    def wie(self, jetzt: datetime) -> dict:
        return {"jetzt": jetzt, "route": self.r.strecke, "schluessel": self.r.schluessel}

    def lagen(self, stich: datetime, jetzt: datetime) -> tuple[Lage | None, Lage | None]:
        """Die Lage für Karte und Linie und die für Beiträge, gerechnet zur ``stich`` der Seite.

        Zwei nur bei einer zusammengeführten Gruppe: Die Karte bleibt stehen, die Lkw
        fahren aber weiter, und mit ihnen endet der Schutz der Halte, an denen Fotos hängen."""
        def rechnen(t: datetime) -> Lage | None:
            return lage(
                self.kandidaten, t, self.r.ziel, stern=self.r.stern, start=self.r.start,
                herkunft=self.r.herkunft, **self.wie(jetzt),
            )

        lg = rechnen(self.stich)
        if lg is None or self.stich == stich:
            return lg, lg
        heute = rechnen(stich)
        besetzt = {h.gemeinsam.ab for h in heute.besetzt} if heute else set()
        return replace(lg, besetzt=[h for h in lg.besetzt if h.gemeinsam.ab in besetzt]), heute


async def ansicht(
    db: AsyncSession, tracker: PublicTracker, tc: PublicTrackerConvoy, stich: datetime, jetzt: datetime
) -> Ansicht:
    r = await rahmen(db, tracker, tc, stich, jetzt)
    laeuft_bis = _eingefroren(stich, r.zusammengefuehrt)
    return Ansicht(r, await _kandidaten(db, tc.convoy_id, laeuft_bis, jetzt), laeuft_bis)


async def nutzlast(db: AsyncSession, tracker: PublicTracker, jetzt: datetime | None = None) -> dict:
    """Die öffentliche Antwort einer Aktionsseite."""
    jetzt = jetzt or datetime.now(timezone.utc)
    if tracker.bilanz_freigegeben_at is not None:
        # Hier, nicht oben: ``aktionsseite_bilanz`` rechnet mit diesem Modul.
        from app.services import aktionsseite_bilanz

        return await aktionsseite_bilanz.nutzlast(db, tracker, jetzt)
    stich = stichzeit(jetzt, tracker.delay_minutes)
    zurueck = await rueckkehrer(db, tracker.id)
    umgelegt = await _umgelegte(db, tracker.id)
    zurueckgehalten: set[str] = set()
    # Eine geplante Gruppe erst, wenn die Seite so weit ist wie die Teilung: Vorher
    # verriete ihr Eintrag, was geplant ist.
    noch_nicht = set(await db.scalars(select(GeplanteTeilung.gruppe_id).where(
        GeplanteTeilung.gruppe_id.in_([tc.convoy_id for tc in tracker.convoys]),
        GeplanteTeilung.geteilt_at.is_(None) | (GeplanteTeilung.geteilt_at > stich),
    )))
    konvois = []
    for nr, tc in enumerate(tracker.convoys, start=1):
        if tc.convoy_id in noch_nicht:
            continue
        an = await ansicht(db, tracker, tc, stich, jetzt)
        r, kandidaten = an.r, an.kandidaten
        lg, lg_beitraege = an.lagen(stich, jetzt)
        stand = konvoi(kandidaten, an.stich, r.ziel, lg=lg, **an.wie(jetzt))
        if r.zusammengefuehrt is not None:
            # Ein EventTracker, der ``merged`` nicht kennt, zeigt die Pause.
            stand = {**stand, "status": "pause", "returning": False} if stand["position"] else stand
        elif stand["status"] == "pause" or (lg is not None and lg.verlassen is not None):
            stand = auf_der_faehre(
                stand, kandidaten, await ueberfahrt_lauf.laden(db, tc.convoy_id), stich, r.strecke
            )
        beitraege = await _beitraege(
            db, tracker.id, tc.convoy_id, zurueck, kandidaten, stich, r.ziel, lg=lg_beitraege, **an.wie(jetzt),
        )
        # Bei einem anderen Konvoi gezeigt, entstanden aber womöglich am jetzigen Halt
        # von diesem: Auch dessen Schutz gilt weiter, sonst käme das Foto früher hinaus.
        zurueckgehalten |= {
            p.public_id for p in umgelegt
            if lg_beitraege is not None and _stamm_ab(p.convoy_id, p.created_at, zurueck) == tc.convoy_id
            and not beitrag_sichtbar(kandidaten, p.created_at, stich, r.ziel, lg=lg_beitraege, **an.wie(jetzt))
        }
        konvois.append(
            {
                # Laufende Nummer statt Datenbank-Kennung: die verrät nichts
                # und bleibt stabil, solange die Reihenfolge bleibt.
                "key": str(nr),
                "name": tc.display_name,
                "destination": tc.destination_label,
                "destination_point": r.zielpunkt,
                "color": tc.color,
                "total_km": round(r.distance_m / 1000, 1) if r.distance_m else None,
                # Eingeplant, nicht gerade unterwegs: Die Zahl ändert sich mit
                # der Planung, nicht mit einem Ausfall auf der Strecke.
                "vehicles": len(kandidaten),
                "ferry": None,
                "merged": r.zusammengefuehrt is not None,
                **stand,
                "countries": [],
                "posts": beitraege,
            }
        )
    for k in konvois:
        k["posts"] = [p for p in k["posts"] if p["id"] not in zurueckgehalten]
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
