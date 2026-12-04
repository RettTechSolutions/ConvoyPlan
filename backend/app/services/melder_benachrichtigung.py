"""Den Melder per Mail über den Stand seiner Meldung informieren.

Wer etwas meldet, soll erfahren, was daraus wird. Gemailt wird nur vom
Hosting-Server: Bei ihm kommen auch die weitergeleiteten Meldungen der selbst
gehosteten Instanzen an, samt Adresse des Melders. Selbst gehostet sendet
nichts — dort sichtet niemand für den Hersteller.

**Vormerken statt sofort senden.** Eine Änderung im Portal setzt nur
``benachrichtigung_faellig_at`` (jetzt + ``WARTEZEIT``). Gesendet wird später
der dann aktuelle Stand, und nur, wenn er vom zuletzt gemailten abweicht. Wer
sich verklickt und zurückstellt, löst so eine Mail aus oder gar keine, nicht
drei.

**Was zählt** (``relevanter_stand``): ein Status aus ``MELDEN_BEI`` und die
Antwort an den Melder. ``neu`` und ``gesichtet`` sagen dem Melder nichts; die
interne Notiz und die Priorität gehen ihn nichts an und sind deshalb gar nicht
erst Teil des Stands.

**Fehler sind kein Ausfall.** Fehlt SMTP oder ist der Server weg, bleibt die
Mail vorgemerkt und wird erneut versucht, nach ``FRIST`` aufgegeben. Eine
gesperrte (Rückläufer) oder sicher unzustellbare Adresse wird nicht wiederholt.
"""

import hashlib
import logging
from datetime import datetime, timedelta


from app.models.feedback import (
    STATUS_ABGELEHNT,
    STATUS_DUPLIKAT,
    STATUS_ERLEDIGT,
    STATUS_GEPLANT,
    STATUS_IN_ARBEIT,
    FeedbackReport,
)
from app.services import betriebsart

logger = logging.getLogger(__name__)

MELDEN_BEI = (STATUS_GEPLANT, STATUS_IN_ARBEIT, STATUS_ERLEDIGT, STATUS_ABGELEHNT, STATUS_DUPLIKAT)
WARTEZEIT = timedelta(minutes=5)
FRIST = timedelta(days=7)
INTERVALL_SEKUNDEN = 60
STAPEL = 20

UNZUSTELLBAR = "unzustellbar"
GESPERRT = "gesperrt"
AUFGEGEBEN = "aufgegeben"


def _antwort(antwort: str | None) -> str:
    return (antwort or "").strip()


def relevanter_stand(status: str, antwort: str | None) -> str | None:
    """Was der Melder wissen soll, als Vergleichswert — ``None``: nichts."""
    teil_status = status if status in MELDEN_BEI else "-"
    text = _antwort(antwort)
    teil_antwort = hashlib.sha256(text.encode()).hexdigest()[:16] if text else "-"
    if teil_status == "-" and teil_antwort == "-":
        return None
    return f"{teil_status}:{teil_antwort}"


def _darf(bericht: FeedbackReport) -> bool:
    return betriebsart.ist_hosting() and bericht.benachrichtigen is not False and bool(bericht.reporter_email)


def vormerken(bericht: FeedbackReport, jetzt: datetime) -> None:
    """Nach einer Änderung im Portal: Mail vormerken oder eine Vormerkung aufheben."""
    stand = relevanter_stand(bericht.status, bericht.antwort)
    if _darf(bericht) and stand is not None and stand != bericht.benachrichtigt_stand:
        bericht.benachrichtigung_faellig_at = jetzt + WARTEZEIT
        bericht.benachrichtigung_fehler = None
    else:
        bericht.benachrichtigung_faellig_at = None


def zustand(bericht: FeedbackReport) -> str:
    """Für das Portal: was mit der Benachrichtigung ist."""
    if not betriebsart.ist_hosting():
        return "aus"
    if bericht.benachrichtigen is False:
        return "abbestellt"
    if not bericht.reporter_email:
        return "keine_adresse"
    if bericht.benachrichtigung_faellig_at is not None:
        return "vorgemerkt"
    if bericht.benachrichtigung_fehler:
        return bericht.benachrichtigung_fehler
    if bericht.benachrichtigt_at is not None:
        return "gesendet"
    return "keine"
