"""Foto-Link: an welchen Zeitpunkt der gefahrenen Strecke ein Foto gehört.

Alles läuft auf **einen Zeitpunkt** hinaus (``taken_at``): Den Ort bestimmt
daraus ``aktionsseite.beitrag_position`` wie bei jedem anderen Beitrag, mit
denselben Regeln für Halte und Verzögerung. GPS und Alter des Fotos kommen vom
Telefon und sind frei setzbar; sie wählen nur, wo im Verlauf nachgesehen wird.
Die Koordinate wird nicht weitergereicht und steht in keinem Fehlertext.

Der Browser schickt das **Alter** beim Senden, keine Uhrzeit: Eine falsch
gestellte Telefonuhr hebt sich so auf.

Spec: docs/superpowers/specs/2026-12-25-foto-link-design.md, „Ort und Zeit".
Reine Funktion ohne Datenbank und Uhr.
"""
import math
from datetime import datetime, timedelta
from typing import Literal

from app.services.aktionsseite import (
    BEITRAG_NAEHE,
    STEHEN_RADIUS_M,
    VERLAUF_FENSTER,
    Punkt,
    stelle_zur_zeit,
)
from app.services.positionsverlauf import abstand_m

# So nah muss die Strecke am GPS des Fotos vorbeiführen. Weiter weg war es
# nicht unterwegs, oder die Angabe taugt nichts.
GPS_NAEHE_M = 2_000.0
# So weit darf ein Foto aus der Zukunft kommen (Rundung, Uhr während der Fahrt
# gestellt), ohne dass die Angabe als falsch gilt.
UHR_TOLERANZ_S = 120
# Dichter braucht die Karte zum Ort wählen nicht; im Stand fällt so fast alles weg.
WEG_ABSTAND_M = 100.0


class FotoZeitFehler(ValueError):
    """Das Foto kann nicht von unterwegs sein; der Text ist für den Fahrer."""


def _vorbeifahrten(
    punkte: list[Punkt], gps: tuple[float, float]
) -> list[list[tuple[float, Punkt]]]:
    """Je Vorbeifahrt an ``gps`` ihre Punkte mit Abstand.

    Eine Vorbeifahrt sind aufeinanderfolgende Punkte in ``GPS_NAEHE_M``. Ohne
    diese Trennung gewänne auf einer doppelt befahrenen Straße, wessen Punkt
    zufällig ein paar Meter näher liegt."""
    gefunden: list[list[tuple[float, Punkt]]] = []
    laufend = False
    for p in punkte:
        d = abstand_m(p.lat, p.lon, *gps)
        if not d <= GPS_NAEHE_M:
            laufend = False
            continue
        if not laufend:
            gefunden.append([])
            laufend = True
        gefunden[-1].append((d, p))
    return gefunden


def _stelle(vorbei: list[list[tuple[float, Punkt]]], aufnahme: datetime | None) -> Punkt:
    """Der Punkt, an den ein Foto mit GPS gehört.

    Ohne Aufnahmezeit der räumlich nächste der letzten Vorbeifahrt. Mit ihr
    entscheidet die Zeit, und zwar über **alle** Punkte: Ein Halt ist eine
    einzige Vorbeifahrt über Stunden, deren nächster Fix zufällig irgendwann
    liegt. Innerhalb der Vorbeifahrt zählt die Zeit nur unter den Punkten, die
    räumlich so gut wie der nächste sind (``STEHEN_RADIUS_M``, die Streuung im
    Stand) — in Fahrt bleibt es beim GPS, auch wenn die Uhr etwas abweicht."""
    if aufnahme is None:
        return min(vorbei[-1], key=lambda e: e[0])[1]

    def abweichung(eintrag: tuple[float, Punkt]) -> timedelta:
        return abs(eintrag[1].t - aufnahme)

    fahrt = min(vorbei, key=lambda v: min(map(abweichung, v)))
    grenze = min(d for d, _ in fahrt) + STEHEN_RADIUS_M
    return min((e for e in fahrt if e[0] <= grenze), key=abweichung)[1]


def ort_bestimmen(
    punkte: list[Punkt],
    jetzt: datetime,
    *,
    alter_s: float | None,
    gps: tuple[float, float] | None,
    aktiv_seit: datetime | None,
) -> tuple[datetime, Literal["gps", "aufnahme", "eingang"]]:
    """Zeitpunkt an der Strecke und woher er stammt.

    Erst GPS, dann die Aufnahmezeit, sonst der Eingang. Wirft
    ``FotoZeitFehler``, wenn das Alter sagt, dass das Foto nicht von unterwegs
    ist — auch dann, wenn das GPS an der Strecke läge: Das Foto vom Hof soll
    nicht mitten auf der Strecke liegen."""
    aufnahme = None
    # NaN kommt durch eine Zahlenprüfung im Formular und gilt als keine Angabe.
    if alter_s is not None and not math.isnan(alter_s):
        # In Sekunden prüfen: Ein absurd großes Alter sprengte ``timedelta``.
        if alter_s < -UHR_TOLERANZ_S:
            raise FotoZeitFehler(
                "Die Uhrzeit des Fotos liegt in der Zukunft. Bitte die Uhr am Telefon prüfen."
            )
        if alter_s > VERLAUF_FENSTER.total_seconds():
            raise FotoZeitFehler("Das Foto ist zu alt für diese Karte.")
        aufnahme = jetzt - timedelta(seconds=max(alter_s, 0))
        if aktiv_seit is not None and aufnahme < aktiv_seit:
            raise FotoZeitFehler(
                "Das Foto ist von vor der Abfahrt. Hier gehen nur Fotos von unterwegs."
            )

    # Derselbe Ausschnitt, den die Karte kennt: nichts vom Hof, nichts Uraltes.
    ab = jetzt - VERLAUF_FENSTER
    if aktiv_seit is not None:
        ab = max(ab, aktiv_seit)
    unterwegs = sorted((p for p in punkte if ab <= p.t <= jetzt), key=lambda p: p.t)

    if gps is not None and (vorbei := _vorbeifahrten(unterwegs, gps)):
        return _stelle(vorbei, aufnahme).t, "gps"
    if aufnahme is not None and any(abs(p.t - aufnahme) <= BEITRAG_NAEHE for p in unterwegs):
        return aufnahme, "aufnahme"
    # Auch wenn der Verlauf nur noch fehlt (Tracker liefert nach): kein Fehler,
    # die Presse sieht „aus Sendezeit" und prüft.
    return jetzt, "eingang"


def anderer_weg(
    eigener: list[Punkt], andere: list[list[Punkt]], gps: tuple[float, float], *, von_hand: bool
) -> int | None:
    """Welcher der ``andere`` an ``gps`` vorbeiführt, wenn es nicht der eigene ist.

    Der Foto-Link gilt nach dem Teilen weiter, ein Foto der Gruppe kommt also über den
    des Stamms. Auf gemeinsamer Strecke bleibt es beim eigenen Konvoi. Von Hand gewählt
    wurde auf einer gezeichneten Linie: Dann gilt die nächste, auch wenn die eigene in
    ``GPS_NAEHE_M`` liegt."""
    def naehe(punkte: list[Punkt]) -> float:
        return min((abstand_m(p.lat, p.lon, *gps) for p in punkte), default=math.inf)

    eigene = naehe(eigener)
    if eigene <= (STEHEN_RADIUS_M if von_hand else GPS_NAEHE_M):
        return None
    d, i = min(((naehe(w), i) for i, w in enumerate(andere)), default=(math.inf, 0))
    return i if d <= GPS_NAEHE_M and d + STEHEN_RADIUS_M < eigene else None


def weg_und_stelle(
    punkte: list[Punkt], jetzt: datetime, alter_s: float
) -> tuple[list[tuple[float, float]], tuple[float, float] | None]:
    """Für die Karte des Fahrers: die gefahrene Strecke bis jetzt und wo der Konvoi
    war, als das Foto entstand, je Breite und Länge.

    ``punkte`` der Zeit nach. Die Stelle ist die, an die ``ort_bestimmen`` ein
    Foto ohne GPS legt; None, wo es sie dort auch nicht gäbe."""
    weg: list[tuple[float, float]] = []
    for p in punkte:
        if not weg or abstand_m(*weg[-1], p.lat, p.lon) >= WEG_ABSTAND_M:
            weg.append((round(p.lat, 5), round(p.lon, 5)))
    # Das Ende ist die Stelle, an der gerade fotografiert wird.
    if punkte and (ende := (round(punkte[-1].lat, 5), round(punkte[-1].lon, 5))) != weg[-1]:
        weg.append(ende)
    if not -UHR_TOLERANZ_S <= alter_s <= VERLAUF_FENSTER.total_seconds():
        return weg, None
    return weg, stelle_zur_zeit(punkte, jetzt - timedelta(seconds=max(alter_s, 0)))
