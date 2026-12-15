"""Meldezeit: Wann wurde eine Meldung abgegeben, nicht wann kam sie an.

Eine Meldung aus dem Funkloch kommt Minuten nach ihrer Abgabe an, und zwei
Geräte am selben Fahrzeug liefern ihre Meldungen in beliebiger Reihenfolge. Die
App stempelt jede Meldung mit ihrem Alter (``alter_ms``, Millisekunden seit der
Abgabe auf dem Gerät). Der Server rechnet daraus den Zeitpunkt der Abgabe und
verwirft eine Meldung, die älter ist als der gespeicherte Stand.

Ohne Feld gilt die Meldung als eben abgegeben — so verhalten sich ältere Apps
und der Browser-Fahrer-Link wie bisher.
"""

from datetime import datetime, timedelta

# Ein Tag: Was länger auf dem Gerät lag, ist keine Meldung mehr, sondern ein
# Fehler (falsche Uhr, falsch gerechnet).
MAX_ALTER_MS = 86_400_000


def abgegeben(raw: dict, jetzt: datetime) -> datetime | None:
    """Der Zeitpunkt der Abgabe: ``jetzt - alter_ms``; ``None``, wenn der Wert ungültig ist.

    Nur ein **fehlendes** Feld heißt „jetzt". Ein vorhandenes ``None``, ein
    Text, eine Kommazahl und ein ``bool`` (in Python ein ``int``) sind ungültig.
    """
    if "alter_ms" not in raw:
        return jetzt
    alter = raw["alter_ms"]
    if isinstance(alter, bool) or not isinstance(alter, int):
        return None
    if alter < 0 or alter > MAX_ALTER_MS:
        return None
    return jetzt - timedelta(milliseconds=alter)


def ueberholt(abgegeben: datetime, stand: datetime | None) -> bool:
    """Ist die Meldung älter als der gespeicherte Stand? Gleich alt gilt noch."""
    return stand is not None and abgegeben < stand
