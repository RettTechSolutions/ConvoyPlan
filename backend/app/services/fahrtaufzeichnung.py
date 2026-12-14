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
"""
import math
from datetime import datetime, timedelta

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
