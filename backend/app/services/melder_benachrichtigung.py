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

**Je Bestandteil, was neu ist** (``zu_melden``): ein Status aus ``MELDEN_BEI``,
der noch nicht gemailt wurde, oder eine Antwort, die noch nicht gemailt wurde.
Ein Status, der ``MELDEN_BEI`` verlässt, oder eine gelöschte Antwort sind nichts
Neues — sonst bekäme der Melder dieselbe Antwort nach „zurück auf gesichtet"
noch einmal.

**Eine Adresse, ein Empfänger.** ``/api/feedback/eingang`` ist offen; was dort
als ``reporter_email`` ankommt, ist eine Behauptung. ``einzelne_adresse`` lässt
nur genau eine nackte Adresse durch, sonst schriebe die Mail des Herstellers an
eine Liste, die ein Fremder zusammengestellt hat. Demo-Konten haben keine echte
Adresse und bekommen nichts.

**Keine Sperre über SMTP, ein Commit je Mail.** Eine fällige Zeile wird gesperrt,
beansprucht (``benachrichtigung_faellig_at`` rückt um ``ANSPRUCH`` vor) und
sofort festgeschrieben; erst dann geht die Mail hinaus, und ihr Ergebnis wird
für sich festgeschrieben. Ein hängender Mailserver hält so keine Speicherung im
Portal auf, und ein Neustart mitten im Stapel (Nightly deployt mehrmals täglich)
schickt nichts doppelt. Der Anspruch ist zugleich die Pause bis zum nächsten
Versuch.

**Fehler sind kein Ausfall.** Fehlt SMTP oder ist der Server weg, bleibt die
Mail vorgemerkt und wird erneut versucht, nach ``FRIST`` ab der Vormerkung
aufgegeben. Eine gesperrte (Rückläufer) oder sicher unzustellbare Adresse wird
nicht wiederholt.
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from email.utils import parseaddr
from datetime import datetime, timedelta, timezone

import aiosmtplib
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import AsyncSessionLocal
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
ANSPRUCH = timedelta(minutes=10)
FRIST = timedelta(days=7)
INTERVALL_SEKUNDEN = 60
STAPEL = 20

UNZUSTELLBAR = "unzustellbar"
GESPERRT = "gesperrt"
AUFGEGEBEN = "aufgegeben"
_GESENDET = "gesendet"
_FEHLER = "fehler"

_KEIN_TEIL = "-"
_VERBOTEN_IN_ADRESSE = set(",;<>\"()[]\\ \t\r\n")


def _antwort(antwort: str | None) -> str:
    return (antwort or "").strip()


def relevanter_stand(status: str, antwort: str | None) -> str | None:
    """Was der Melder wissen soll, als Vergleichswert — ``None``: nichts."""
    teil_status = status if status in MELDEN_BEI else _KEIN_TEIL
    text = _antwort(antwort)
    teil_antwort = hashlib.sha256(text.encode()).hexdigest()[:16] if text else _KEIN_TEIL
    if teil_status == _KEIN_TEIL and teil_antwort == _KEIN_TEIL:
        return None
    return f"{teil_status}:{teil_antwort}"


def zu_melden(status: str, antwort: str | None, letzter: str | None) -> str | None:
    """Der neue Stand, wenn es dem Melder etwas Neues zu sagen gibt — sonst ``None``.

    Verglichen wird je Bestandteil mit dem zuletzt gemailten Stand. Was dort
    stand und jetzt fehlt (Status zurück auf gesichtet, Antwort gelöscht), bleibt
    im Stand stehen: Der Melder hat es schon, und kommt es zurück, ist es nicht neu.
    """
    jetzt = relevanter_stand(status, antwort)
    if jetzt is None:
        return None
    s_neu, h_neu = jetzt.split(":", 1)
    s_alt, h_alt = (letzter or f"{_KEIN_TEIL}:{_KEIN_TEIL}").split(":", 1)
    status_neu = s_neu != _KEIN_TEIL and s_neu != s_alt
    antwort_neu = h_neu != _KEIN_TEIL and h_neu != h_alt
    if not (status_neu or antwort_neu):
        return None
    return f"{s_neu if s_neu != _KEIN_TEIL else s_alt}:{h_neu if h_neu != _KEIN_TEIL else h_alt}"


def einzelne_adresse(adresse: str | None) -> bool:
    """Genau eine nackte Adresse — kein Name, keine Liste, keine Kopfzeile."""
    if not adresse or any(zeichen in _VERBOTEN_IN_ADRESSE for zeichen in adresse):
        return False
    lokal, _, domain = adresse.partition("@")
    if not lokal or not domain or "@" in domain:
        return False
    return parseaddr(adresse) == ("", adresse)


def _darf(bericht: FeedbackReport) -> bool:
    return (
        betriebsart.ist_hosting()
        and bericht.benachrichtigen is not False
        and not bericht.is_demo
        and bool(bericht.reporter_email)
    )


def vormerken(bericht: FeedbackReport, jetzt: datetime) -> None:
    """Nach einer Änderung im Portal: Mail vormerken oder eine Vormerkung aufheben."""
    if _darf(bericht) and zu_melden(bericht.status, bericht.antwort, bericht.benachrichtigt_stand) is not None:
        # FRIST läuft ab der ersten offenen Vormerkung. Ist schon eine offen (etwa
        # während einer Mailserver-Störung), verlängert ein weiteres Speichern sie
        # nicht; nach dem Aufgeben (faellig leer) beginnt sie neu.
        if bericht.benachrichtigung_faellig_at is None or bericht.benachrichtigung_vorgemerkt_at is None:
            bericht.benachrichtigung_vorgemerkt_at = jetzt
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
    if bericht.is_demo or not bericht.reporter_email:
        return "keine_adresse"
    if bericht.benachrichtigung_faellig_at is not None:
        return "vorgemerkt"
    if bericht.benachrichtigung_fehler:
        return bericht.benachrichtigung_fehler
    if bericht.benachrichtigt_at is not None:
        return "gesendet"
    return "keine"


@dataclass(frozen=True)
class _Mail:
    """Was eine Mail braucht — festgehalten, bevor die Zeile wieder frei ist."""

    bericht_id: object
    empfaenger: str
    name: str | None
    titel: str
    kennung: str
    status: str | None
    antwort: str | None
    gemeldet_am: datetime | None


def _dauerhaft_abgelehnt(exc: Exception) -> bool:
    """Lehnt der Mailserver den Empfänger mit 5xx ab, ändert eine Woche Warten
    nichts daran (RFC 5321, 4.2.1). 4xx (Postfach voll, Greylisting) ist
    vorübergehend und wird wiederholt; ebenso alles, was nicht am Empfänger
    liegt — Anmeldung, Verbindung, Absender —, denn das behebt der Betreiber.
    """
    fehler = exc.recipients if isinstance(exc, aiosmtplib.SMTPRecipientsRefused) else [exc]
    return bool(fehler) and all(500 <= f.code < 600 for f in fehler)


async def _zustellen(db: AsyncSession, mail: _Mail) -> str:
    """Die Mail verschicken. Ergebnis: gesendet, unzustellbar, gesperrt oder fehler."""
    # Über das Modul, damit Tests den Versand stellen können.
    from app.services import email as email_svc
    from app.services import email_plausibel

    try:
        if not (await email_plausibel.zustellbar(mail.empfaenger)).ok:
            return UNZUSTELLBAR
        await email_svc.send_feedback_status_email(
            db, mail.empfaenger, mail.name, mail.titel, mail.kennung, mail.status, mail.antwort, mail.gemeldet_am
        )
    except email_svc.AdresseGesperrt:
        await db.rollback()
        return GESPERRT
    except (aiosmtplib.SMTPRecipientsRefused, aiosmtplib.SMTPRecipientRefused) as exc:
        await db.rollback()
        if _dauerhaft_abgelehnt(exc):
            logger.info("Melder zu Meldung %s abgelehnt (%s) — nicht wiederholt", mail.bericht_id, exc)
            return UNZUSTELLBAR
        logger.info("Benachrichtigung zu Meldung %s nicht verschickt (%s) — später erneut", mail.bericht_id, exc)
        return _FEHLER
    except Exception as exc:
        # Auch ein Datenbankfehler beim Lesen der Einstellungen landet hier —
        # danach ist die Transaktion unbrauchbar, deshalb zurückrollen.
        await db.rollback()
        logger.info("Benachrichtigung zu Meldung %s nicht verschickt (%s) — später erneut", mail.bericht_id, exc)
        return _FEHLER
    return _GESENDET


async def _senden_ergebnis_schreiben(
    db: AsyncSession, mail: _Mail, anspruch: datetime, neuer_stand: str, ergebnis: str, jetzt: datetime
) -> None:
    """Das Ergebnis einer Mail für sich festschreiben."""
    bericht = (
        await db.execute(select(FeedbackReport).where(FeedbackReport.id == mail.bericht_id).with_for_update())
    ).scalar_one_or_none()
    if bericht is None:
        # Inzwischen gelöscht.
        await db.commit()
        return
    # Hat jemand im Portal inzwischen neu vorgemerkt, bleibt diese Vormerkung.
    unveraendert = bericht.benachrichtigung_faellig_at == anspruch
    if ergebnis == _GESENDET:
        bericht.benachrichtigt_stand = neuer_stand
        bericht.benachrichtigt_at = jetzt
        bericht.benachrichtigung_fehler = None
        if unveraendert:
            bericht.benachrichtigung_faellig_at = None
    elif ergebnis in (UNZUSTELLBAR, GESPERRT):
        bericht.benachrichtigung_fehler = ergebnis
        if unveraendert:
            bericht.benachrichtigung_faellig_at = None
    elif unveraendert and jetzt - (bericht.benachrichtigung_vorgemerkt_at or anspruch) > FRIST:
        bericht.benachrichtigung_fehler = AUFGEGEBEN
        bericht.benachrichtigung_faellig_at = None
        logger.warning("Benachrichtigung zu Meldung %s nach %s aufgegeben", bericht.id, FRIST)
    # Sonst bleibt der Anspruch stehen: die Pause bis zum nächsten Versuch.
    await db.commit()


async def versenden_faellige(db: AsyncSession, *, jetzt: datetime | None = None) -> int:
    """Fällige Benachrichtigungen verschicken, eine nach der anderen. Gibt die Zahl der Mails zurück.

    ``SKIP LOCKED`` beim Beanspruchen: Laufen mehrere Backends, nimmt jedes andere
    Zeilen, und keine Mail geht doppelt hinaus.
    """
    if not betriebsart.ist_hosting():
        return 0
    jetzt = jetzt or datetime.now(timezone.utc)
    gesendet = 0
    for _ in range(STAPEL):
        bericht = (
            await db.execute(
                select(FeedbackReport)
                .where(FeedbackReport.benachrichtigung_faellig_at <= jetzt)
                .order_by(FeedbackReport.benachrichtigung_faellig_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if bericht is None:
            break

        neuer_stand = zu_melden(bericht.status, bericht.antwort, bericht.benachrichtigt_stand)
        if not _darf(bericht) or neuer_stand is None:
            # Inzwischen zurückgestellt, abbestellt oder schon so gemailt.
            bericht.benachrichtigung_faellig_at = None
            await db.commit()
            continue
        if not einzelne_adresse(bericht.reporter_email):
            bericht.benachrichtigung_fehler = UNZUSTELLBAR
            bericht.benachrichtigung_faellig_at = None
            await db.commit()
            continue

        mail = _Mail(
            bericht_id=bericht.id,
            empfaenger=bericht.reporter_email,
            name=bericht.reporter_name,
            titel=bericht.title,
            kennung=str(bericht.id)[:8],
            status=bericht.status if bericht.status in MELDEN_BEI else None,
            antwort=_antwort(bericht.antwort) or None,
            gemeldet_am=bericht.created_at,
        )
        anspruch = jetzt + ANSPRUCH
        bericht.benachrichtigung_faellig_at = anspruch
        await db.commit()

        ergebnis = await _zustellen(db, mail)
        await _senden_ergebnis_schreiben(db, mail, anspruch, neuer_stand, ergebnis, jetzt)
        if ergebnis == _GESENDET:
            gesendet += 1
    return gesendet


async def benachrichtigung_loop() -> None:
    """Hintergrundschleife aus dem App-Lifespan. Schläft zuerst."""
    while True:
        await asyncio.sleep(INTERVALL_SEKUNDEN)
        if not betriebsart.ist_hosting():
            continue
        try:
            async with AsyncSessionLocal() as db:
                await versenden_faellige(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Benachrichtigung der Melder fehlgeschlagen — nächster Versuch in %ss", INTERVALL_SEKUNDEN)
