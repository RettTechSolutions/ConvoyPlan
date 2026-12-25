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

from app.services.aktionsseite import BEITRAG_NAEHE, VERLAUF_FENSTER, Punkt
from app.services.positionsverlauf import abstand_m

# So nah muss die Strecke am GPS des Fotos vorbeiführen. Weiter weg war es
# nicht unterwegs, oder die Angabe taugt nichts.
GPS_NAEHE_M = 2_000.0
# So weit darf ein Foto aus der Zukunft kommen (Rundung, Uhr während der Fahrt
# gestellt), ohne dass die Angabe als falsch gilt.
UHR_TOLERANZ_S = 120


class FotoZeitFehler(ValueError):
    """Das Foto kann nicht von unterwegs sein; der Text ist für den Fahrer."""


def _vorbeifahrten(punkte: list[Punkt], gps: tuple[float, float]) -> list[Punkt]:
    """Je Vorbeifahrt an ``gps`` der nächste Punkt.

    Eine Vorbeifahrt sind aufeinanderfolgende Punkte in ``GPS_NAEHE_M``. Ohne
    diese Trennung gewänne auf einer doppelt befahrenen Straße, wessen Punkt
    zufällig ein paar Meter näher liegt."""
    gefunden: list[Punkt] = []
    beste = None  # Abstand des nächsten Punkts der laufenden Vorbeifahrt
    for p in punkte:
        d = abstand_m(p.lat, p.lon, *gps)
        if not d <= GPS_NAEHE_M:
            beste = None
        elif beste is None:
            gefunden.append(p)
            beste = d
        elif d < beste:
            gefunden[-1] = p
            beste = d
    return gefunden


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
        if aufnahme is None:
            return vorbei[-1].t, "gps"
        return min(vorbei, key=lambda p: abs(p.t - aufnahme)).t, "gps"
    if aufnahme is not None and any(abs(p.t - aufnahme) <= BEITRAG_NAEHE for p in unterwegs):
        return aufnahme, "aufnahme"
    # Auch wenn der Verlauf nur noch fehlt (Tracker liefert nach): kein Fehler,
    # die Presse sieht „aus Sendezeit" und prüft.
    return jetzt, "eingang"
